"""VidSage - Video Note Extractor.

Main Flask application. Wires the full pipeline together:
transcript (YouTube captions) -> Whisper fallback -> LLM extraction ->
persistence -> rendered result.
"""

import io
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
            err = str(notes["error"]).lower()
            # Rate-limit / length failures get an actionable message.
            if (
                "429" in err
                or "rate limit" in err
                or "ratelimiterror" in err
                or "too long" in err
            ):
                flash(
                    "Video is too long to process fully. Try a video under "
                    "90 minutes for best results.",
                    "error",
                )
            else:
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
# PDF export (xhtml2pdf — pure-Python, no native dependencies)
# --------------------------------------------------------------------------- #

@app.route("/download-pdf/<int:extraction_id>")
def download_pdf(extraction_id):
    """Export an extraction as a downloadable PDF.

    The notes are rendered from the ``pdf_template.html`` template and
    converted to PDF with xhtml2pdf (pisa). The xhtml2pdf import is
    deferred to inside the route so the rest of the app keeps running even
    if the PDF engine is unavailable.
    """
    extraction = get_extraction(extraction_id)
    if extraction is None:
        abort(404, description="Extraction not found.")

    try:
        from xhtml2pdf import pisa
    except ImportError:
        abort(500, description="PDF engine (xhtml2pdf) is not installed.")

    # extraction.notes stores a JSON payload (key_notes + difficulty +
    # estimated read time); decode it for the template.
    if isinstance(extraction.notes, str):
        try:
            notes_data = json.loads(extraction.notes)
        except (json.JSONDecodeError, TypeError):
            notes_data = {}
    else:
        notes_data = extraction.notes or {}

    html_content = render_template(
        "pdf_template.html",
        extraction=extraction,
        notes_data=notes_data,
        generated_date=datetime.now().strftime("%B %d, %Y"),
    )

    buffer = io.BytesIO()
    status = pisa.CreatePDF(src=html_content, dest=buffer, encoding="utf-8")
    if status.err:
        abort(500, description="Failed to render PDF.")

    filename = f"vidsage-{extraction.id}.pdf"
    return Response(
        buffer.getvalue(),
        mimetype="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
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
