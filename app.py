"""VidSage - Video Note Extractor.

Main Flask application. Wires the full pipeline together:
transcript (YouTube captions) -> Whisper fallback -> LLM extraction ->
persistence -> rendered result.
"""

import json
import os
import re
from datetime import datetime

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    render_template_string,
    request,
    url_for,
    Response,
)
from werkzeug.utils import secure_filename
from fpdf import FPDF
from fpdf.enums import XPos, YPos

from config import Config
from services.transcript import get_youtube_transcript
from services.whisper_service import transcribe_audio
from services.extractor import extract_notes
from models.extraction import (
    init_db,
    save_extraction,
    get_extraction,
    list_extractions,
    Extraction,
)


# Upload constraints (mirror Groq's 25 MB Whisper limit).
ALLOWED_EXTENSIONS = {"mp4", "mp3", "wav", "m4a", "webm"}
MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024


app = Flask(__name__)
app.config.from_object(Config)
app.secret_key = Config.SECRET_KEY

# Ensure the upload/temp directory exists and the DB schema is in place.
os.makedirs(Config.TEMP_DIR, exist_ok=True)
init_db()


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _is_youtube_url(url):
    """Return True if the URL points at YouTube."""
    return bool(url) and ("youtube.com" in url or "youtu.be" in url)


def _allowed_file(filename):
    """Return True if the filename has an accepted media extension."""
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def _file_size(file_storage):
    """Return the size in bytes of an uploaded werkzeug FileStorage."""
    file_storage.stream.seek(0, os.SEEK_END)
    size = file_storage.stream.tell()
    file_storage.stream.seek(0)
    return size


def _slugify(text, default="vidsage-notes"):
    """Produce a filesystem-safe slug from a title."""
    if not text:
        return default
    slug = re.sub(r"[^\w\s-]", "", text).strip().lower()
    slug = re.sub(r"[\s_-]+", "-", slug)
    return slug or default


def _video_id_from_url(url):
    """Extract an 11-char YouTube video id from a stored URL, if present."""
    if not url:
        return None
    match = re.search(
        r"(?:v=|/v/|youtu\.be/|/shorts/|/embed/|/live/)([0-9A-Za-z_-]{11})",
        url,
    )
    return match.group(1) if match else None


@app.template_filter("timeago")
def timeago(value):
    """Render a SQLite timestamp string as a relative 'time ago' label."""
    from datetime import datetime, timezone

    if not value:
        return ""
    if isinstance(value, str):
        parsed = None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
            try:
                parsed = datetime.strptime(value, fmt)
                break
            except ValueError:
                continue
        if parsed is None:
            return value
    else:
        parsed = value

    # SQLite CURRENT_TIMESTAMP is UTC.
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    seconds = (now - parsed).total_seconds()
    if seconds < 0:
        seconds = 0

    if seconds < 60:
        return "just now"
    minutes = seconds / 60
    if minutes < 60:
        n = int(minutes)
        return f"{n} min{'s' if n != 1 else ''} ago"
    hours = minutes / 60
    if hours < 24:
        n = int(hours)
        return f"{n} hour{'s' if n != 1 else ''} ago"
    days = hours / 24
    if days < 30:
        n = int(days)
        return f"{n} day{'s' if n != 1 else ''} ago"
    months = days / 30
    if months < 12:
        n = int(months)
        return f"{n} month{'s' if n != 1 else ''} ago"
    n = int(days / 365)
    return f"{n} year{'s' if n != 1 else ''} ago"


def _build_extraction(video_url, data):
    """Map extractor output (a dict) onto an Extraction instance.

    ``key_notes``, ``difficulty_level`` and ``estimated_read_time`` are
    packed into the ``notes`` text column as a JSON payload so nothing is
    lost without altering the database schema. ``timestamps`` and
    ``action_items`` are stored via the model's own JSON serialization.
    """
    notes_payload = {
        "key_notes": data.get("key_notes", []),
        "difficulty_level": data.get("difficulty_level", ""),
        "estimated_read_time": data.get("estimated_read_time", ""),
    }
    return Extraction(
        video_url=video_url,
        title=data.get("title") or "Untitled video",
        summary=data.get("summary", ""),
        notes=json.dumps(notes_payload, ensure_ascii=False),
        timestamps=data.get("timestamps", []),
        action_items=data.get("action_items", []),
    )


def _unpack_notes(extraction):
    """Decode the JSON payload stored in ``extraction.notes``.

    Returns ``(key_notes, difficulty_level, estimated_read_time)`` with
    safe fallbacks if the column is empty or not JSON.
    """
    try:
        payload = json.loads(extraction.notes) if extraction.notes else {}
    except (json.JSONDecodeError, TypeError):
        payload = {}
    return (
        payload.get("key_notes", []),
        payload.get("difficulty_level", ""),
        payload.get("estimated_read_time", ""),
    )


# --------------------------------------------------------------------------- #
# Routes
# --------------------------------------------------------------------------- #

@app.route("/")
def index():
    """Landing page with the submission form and recent extractions."""
    recent_extractions = list_extractions(limit=5)
    return render_template("index.html", recent_extractions=recent_extractions)


@app.route("/extract", methods=["POST"])
def extract():
    """Run the full extraction pipeline for a URL or uploaded file."""
    video_url = (request.form.get("video_url") or "").strip()
    upload = request.files.get("video_file")
    has_file = upload is not None and upload.filename != ""

    # --- Validate inputs ------------------------------------------------- #
    if not video_url and not has_file:
        flash("Please provide a YouTube URL or upload a media file.", "error")
        return redirect(url_for("index"))

    if video_url and not _is_youtube_url(video_url):
        flash("That doesn't look like a YouTube URL.", "error")
        return redirect(url_for("index"))

    saved_path = None
    if has_file:
        if not _allowed_file(upload.filename):
            flash(
                "Unsupported file type. Allowed: "
                + ", ".join(sorted(ALLOWED_EXTENSIONS)),
                "error",
            )
            return redirect(url_for("index"))
        if _file_size(upload) > MAX_FILE_SIZE_BYTES:
            flash("File is too large (max 25 MB).", "error")
            return redirect(url_for("index"))

        filename = secure_filename(upload.filename)
        saved_path = os.path.join(Config.TEMP_DIR, filename)
        upload.save(saved_path)

    # --- Pipeline -------------------------------------------------------- #
    try:
        transcript_data = None

        # Step 1: obtain a transcript.
        if has_file:
            # Uploaded media always goes through Whisper.
            transcript_data = transcribe_audio(saved_path)
        else:
            transcript_data = get_youtube_transcript(video_url)
            # Fall back to Whisper if captions are unavailable.
            if transcript_data.get("error"):
                transcript_data = transcribe_audio(video_url)

        # Step 2: bail out if we still have no usable transcript.
        if not transcript_data or transcript_data.get("error"):
            reason = (transcript_data or {}).get("error", "unknown error")
            # If the failure was due to missing ffmpeg, give actionable advice.
            if "ffmpeg" in str(reason).lower():
                flash(
                    "This video has no captions. Install FFmpeg to enable "
                    "audio processing.",
                    "error",
                )
            else:
                flash(f"Could not get a transcript: {reason}", "error")
            return redirect(url_for("index"))

        # Step 3: extract structured notes.
        notes = extract_notes(transcript_data)
        if notes.get("error"):
            flash(f"Note extraction failed: {notes['error']}", "error")
            return redirect(url_for("index"))

        # Step 4: persist.
        source = video_url if video_url else (upload.filename if has_file else "")
        extraction = _build_extraction(source, notes)
        new_id = save_extraction(extraction)

    finally:
        # Step (cleanup): always remove the uploaded temp file.
        if saved_path and os.path.exists(saved_path):
            try:
                os.remove(saved_path)
            except OSError:
                pass

    # Step 5: show the result.
    return redirect(url_for("result", extraction_id=new_id))


@app.route("/result/<int:extraction_id>")
def result(extraction_id):
    """Display a stored extraction."""
    extraction = get_extraction(extraction_id)
    if extraction is None:
        abort(404, description="Extraction not found.")

    key_notes, difficulty_level, read_time = _unpack_notes(extraction)
    return render_template(
        "result.html",
        result=extraction,
        key_notes=key_notes,
        difficulty_level=difficulty_level,
        read_time=read_time,
        video_id=_video_id_from_url(extraction.video_url),
    )


@app.route("/history")
def history():
    """Show the most recent extractions."""
    extractions = list_extractions(limit=20)
    return render_template_string(HISTORY_TEMPLATE, extractions=extractions)


@app.route("/download/<int:extraction_id>")
def download(extraction_id):
    """Export an extraction as a downloadable Markdown file."""
    extraction = get_extraction(extraction_id)
    if extraction is None:
        abort(404, description="Extraction not found.")

    key_notes, difficulty_level, read_time = _unpack_notes(extraction)
    markdown = _render_markdown(extraction, key_notes, difficulty_level, read_time)

    filename = f"{_slugify(extraction.title)}.md"
    return Response(
        markdown,
        mimetype="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _render_markdown(extraction, key_notes, difficulty_level, read_time):
    """Build a clean Markdown document from an extraction."""
    lines = [f"# {extraction.title or 'Untitled video'}", ""]

    if extraction.video_url:
        lines.append(f"**Source:** {extraction.video_url}")
    if difficulty_level:
        lines.append(f"**Difficulty:** {difficulty_level}")
    if read_time:
        lines.append(f"**Read time:** {read_time}")
    lines.append("")

    lines.append(f"**Summary:** {extraction.summary or ''}")
    lines.append("")

    if key_notes:
        lines.append("## Key Notes")
        lines.append("")
        for note in key_notes:
            topic = note.get("topic", "") if isinstance(note, dict) else str(note)
            if topic:
                lines.append(f"### {topic}")
            for point in (note.get("points", []) if isinstance(note, dict) else []):
                lines.append(f"- {point}")
            lines.append("")

    timestamps = extraction.timestamps or []
    if timestamps:
        lines.append("## Timestamps")
        lines.append("")
        for ts in timestamps:
            if isinstance(ts, dict):
                lines.append(f"- **{ts.get('time', '')}** — {ts.get('label', '')}")
            else:
                lines.append(f"- {ts}")
        lines.append("")

    action_items = extraction.action_items or []
    if action_items:
        lines.append("## Action Items")
        lines.append("")
        for item in action_items:
            lines.append(f"- {item}")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


# --------------------------------------------------------------------------- #
# PDF export
# --------------------------------------------------------------------------- #

# Brand palette (R, G, B).
_PDF_DARK = (26, 26, 46)        # #1a1a2e header band
_PDF_PURPLE = (108, 99, 255)    # #6c63ff accents / headings
_PDF_TEAL = (0, 212, 170)       # #00d4aa timestamps
_PDF_BODY = (40, 40, 50)        # near-black body text
_PDF_MUTED = (120, 120, 128)    # metadata / footer

# Map common unicode punctuation to latin-1-safe equivalents so the
# built-in Helvetica core font (latin-1 only) never chokes on LLM output.
_PDF_REPLACEMENTS = {
    "—": "-", "–": "-", "’": "'", "‘": "'",
    "“": '"', "”": '"', "…": "...", "•": "-",
    " ": " ", "→": "->",
}


def _pdf_safe(text):
    """Return text encodable by the latin-1 core fonts."""
    if text is None:
        return ""
    s = str(text)
    for src, dst in _PDF_REPLACEMENTS.items():
        s = s.replace(src, dst)
    return s.encode("latin-1", "replace").decode("latin-1")


class VidSagePDF(FPDF):
    """FPDF subclass with a branded header (page 1) and running footer."""

    def __init__(self, doc_title):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.doc_title = _pdf_safe(doc_title or "Untitled video")
        self.set_auto_page_break(auto=True, margin=20)
        self.set_title(self.doc_title)

    def header(self):
        if self.page_no() == 1:
            # Dark header band.
            self.set_fill_color(*_PDF_DARK)
            self.rect(0, 0, self.w, 34, style="F")

            # "VidSage" logo text — large, purple.
            self.set_xy(self.l_margin, 7)
            self.set_text_color(*_PDF_PURPLE)
            self.set_font("Helvetica", "B", 24)
            self.cell(0, 10, "VidSage", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

            # Video title — light, below the logo.
            self.set_x(self.l_margin)
            self.set_text_color(230, 230, 240)
            self.set_font("Helvetica", "", 12)
            self.multi_cell(self.epw, 6, self.doc_title)

            self.set_y(42)
        else:
            self.set_y(16)

    def footer(self):
        self.set_y(-15)
        self.set_draw_color(*_PDF_MUTED)
        self.set_line_width(0.2)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(1)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(*_PDF_MUTED)
        self.cell(self.epw / 2, 8, "Generated by VidSage")
        self.cell(
            self.epw / 2,
            8,
            f"Page {self.page_no()}",
            align="R",
        )

    def section_heading(self, text):
        """Render a purple section heading with an accent rule."""
        if self.get_y() > self.h - 40:
            self.add_page()
        self.ln(3)
        self.set_font("Helvetica", "B", 14)
        self.set_text_color(*_PDF_PURPLE)
        self.cell(0, 8, _pdf_safe(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_draw_color(*_PDF_PURPLE)
        self.set_line_width(0.4)
        self.line(self.l_margin, self.get_y(), self.l_margin + 24, self.get_y())
        self.ln(3)

    def body_text(self, text):
        self.set_font("Helvetica", "", 11)
        self.set_text_color(*_PDF_BODY)
        self.multi_cell(self.epw, 6, _pdf_safe(text))
        self.ln(1)


def _build_pdf(extraction, key_notes, difficulty_level, read_time):
    """Render an extraction into PDF bytes."""
    pdf = VidSagePDF(extraction.title)
    pdf.add_page()

    # --- Metadata row --------------------------------------------------- #
    date_str = ""
    if extraction.created_at:
        date_str = str(extraction.created_at).split(" ")[0]
    if not date_str:
        date_str = datetime.now().strftime("%Y-%m-%d")

    meta_parts = []
    if difficulty_level:
        meta_parts.append(f"Difficulty: {difficulty_level}")
    if read_time:
        meta_parts.append(read_time)
    meta_parts.append(date_str)

    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(*_PDF_MUTED)
    pdf.cell(
        0,
        6,
        _pdf_safe("   |   ".join(meta_parts)),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    # Divider line.
    pdf.ln(2)
    pdf.set_draw_color(*_PDF_PURPLE)
    pdf.set_line_width(0.3)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(4)

    # --- Summary -------------------------------------------------------- #
    pdf.section_heading("Summary")
    if extraction.summary:
        for para in str(extraction.summary).split("\n\n"):
            if para.strip():
                pdf.body_text(para.strip())
    else:
        pdf.body_text("No summary available.")

    # --- Key Notes ------------------------------------------------------ #
    pdf.section_heading("Key Notes")
    if key_notes:
        for note in key_notes:
            topic = note.get("topic", "") if isinstance(note, dict) else str(note)
            points = note.get("points", []) if isinstance(note, dict) else []
            if topic:
                pdf.set_font("Helvetica", "B", 11.5)
                pdf.set_text_color(*_PDF_BODY)
                pdf.multi_cell(pdf.epw, 6, _pdf_safe(topic))
            pdf.set_font("Helvetica", "", 11)
            pdf.set_text_color(*_PDF_BODY)
            for point in points:
                pdf.set_x(pdf.l_margin + 4)
                pdf.multi_cell(pdf.epw - 4, 6, _pdf_safe(f"-  {point}"))
            pdf.ln(2)
    else:
        pdf.body_text("No notes available.")

    # --- Timestamps (two columns: time | label) ------------------------- #
    pdf.section_heading("Timestamps")
    timestamps = extraction.timestamps or []
    if timestamps:
        time_col_w = 24
        for ts in timestamps:
            if isinstance(ts, dict):
                time_val = ts.get("time", "")
                label_val = ts.get("label", "")
            else:
                time_val, label_val = "", str(ts)

            if pdf.get_y() > pdf.h - 30:
                pdf.add_page()

            # Anchor both columns to the same baseline using explicit
            # positioning so wrapped labels never push the time column.
            x0 = pdf.l_margin
            y0 = pdf.get_y()

            # Column 1: time (teal, bold).
            pdf.set_xy(x0, y0)
            pdf.set_font("Helvetica", "B", 10.5)
            pdf.set_text_color(*_PDF_TEAL)
            pdf.cell(time_col_w, 6, _pdf_safe(time_val))

            # Column 2: label (body, wraps within the remaining width).
            pdf.set_xy(x0 + time_col_w, y0)
            pdf.set_font("Helvetica", "", 10.5)
            pdf.set_text_color(*_PDF_BODY)
            pdf.multi_cell(
                pdf.epw - time_col_w,
                6,
                _pdf_safe(label_val),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
    else:
        pdf.body_text("No timestamps available.")

    # --- Action Items (numbered) ---------------------------------------- #
    pdf.section_heading("Action Items")
    action_items = extraction.action_items or []
    if action_items:
        pdf.set_font("Helvetica", "", 11)
        pdf.set_text_color(*_PDF_BODY)
        for i, item in enumerate(action_items, start=1):
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(pdf.epw, 6, _pdf_safe(f"{i}.  {item}"))
            pdf.ln(0.5)
    else:
        pdf.body_text("No action items.")

    # fpdf2 returns a bytearray; normalize to bytes for the Response.
    return bytes(pdf.output())


@app.route("/download-pdf/<int:extraction_id>")
def download_pdf(extraction_id):
    """Export an extraction as a downloadable PDF."""
    extraction = get_extraction(extraction_id)
    if extraction is None:
        abort(404, description="Extraction not found.")

    key_notes, difficulty_level, read_time = _unpack_notes(extraction)
    pdf_bytes = _build_pdf(extraction, key_notes, difficulty_level, read_time)

    filename = f"{_slugify(extraction.title)}.pdf"
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# Inline template for the history page (kept here per spec).
HISTORY_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>History — VidSage</title>
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="{{ url_for('static', filename='css/style.css') }}">
</head>
<body>
    <nav class="navbar">
        <div class="container">
            <a href="{{ url_for('index') }}" class="brand">
                <span class="dot"></span>Vid<span class="accent">Sage</span>
            </a>
            <div class="nav-links">
                <a href="{{ url_for('index') }}" class="nav-link">Home</a>
            </div>
        </div>
    </nav>

    <main>
        <section class="section-block">
            <div class="container">
                <div class="section-head">
                    <h2>Extraction history</h2>
                    <a href="{{ url_for('index') }}">+ New extraction</a>
                </div>

                {% if extractions %}
                <div style="display:grid; gap:1rem;">
                    {% for e in extractions %}
                    <a class="card recent-card" style="flex:none; display:block;" href="{{ url_for('result', extraction_id=e.id) }}">
                        <div class="rc-title">{{ e.title or "Untitled video" }}</div>
                        <div class="rc-url">{{ e.video_url }}</div>
                        <div class="rc-time">{{ e.created_at | timeago }}</div>
                    </a>
                    {% endfor %}
                </div>
                {% else %}
                <div class="card empty">No extractions yet. <a style="color:var(--primary)" href="{{ url_for('index') }}">Create your first →</a></div>
                {% endif %}
            </div>
        </section>
    </main>

    <footer class="footer">
        <div class="container">VidSage · Turn videos into knowledge</div>
    </footer>
</body>
</html>
"""


@app.route("/health")
def health():
    """Lightweight health check for deployment/monitoring."""
    return {"status": "ok", "version": "1.0.0"}


@app.errorhandler(404)
def not_found(e):
    """Render the branded 404 page."""
    return render_template("404.html"), 404


if __name__ == "__main__":
    app.run(debug=True, port=5000)
