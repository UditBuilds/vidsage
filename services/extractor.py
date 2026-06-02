"""Note extraction via Groq LLM.

Takes a transcript (the dict shape returned by :mod:`services.transcript`
or :mod:`services.whisper_service`) and produces structured study notes:
a title, summary, key notes, key timestamps, action items, difficulty
level, and an estimated read time.
"""

import json
import time

from groq import Groq

try:  # RateLimitError location can vary across groq SDK versions.
    from groq import RateLimitError
except ImportError:  # pragma: no cover - defensive fallback
    RateLimitError = None

from config import Config


# Transcripts longer than this many characters are split and processed in
# chunks, then merged back together. A larger chunk size means fewer Groq
# API calls for long videos, which helps avoid rate limits.
MAX_CHARS = 20000

# Hard cap on the number of chunks (and therefore API calls) for a single
# extraction. Very long videos (2-3+ hours) are sampled down to this many
# evenly-spaced chunks instead of being processed in full.
MAX_CHUNKS = 6

# Seconds to pause between consecutive chunk API calls, to stay under
# Groq's request-rate limits.
CHUNK_DELAY_SECONDS = 2

# Seconds to wait before retrying once after a rate-limit (429) error.
RATE_LIMIT_BACKOFF_SECONDS = 10

# Rough heading break used when slicing the transcript into chunks so we
# avoid cutting in the middle of a sentence where possible.
CHUNK_OVERLAP_SEARCH = 500


def format_seconds(seconds):
    """Convert a number of seconds into a readable timestamp.

    Examples::

        format_seconds(93.5)  -> "1:33"
        format_seconds(3661)  -> "1:01:01"
        format_seconds(0)     -> "0:00"
    """
    try:
        total = int(float(seconds))
    except (TypeError, ValueError):
        total = 0
    if total < 0:
        total = 0

    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)

    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _format_segments(segments):
    """Render segments as ``[timestamp] text`` lines for the prompt.

    Returns an empty string when no usable segments are present.
    """
    if not segments:
        return ""

    lines = []
    for seg in segments:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        stamp = format_seconds(seg.get("start", 0.0))
        lines.append(f"[{stamp}] {text}")
    return "\n".join(lines)


# The JSON contract we ask the model to follow, shared across prompts.
_JSON_SCHEMA = """{
  "title": "Clear topic/title of the video",
  "summary": "2-3 paragraph summary of the entire content",
  "key_notes": [
    {"topic": "Topic heading", "points": ["point 1", "point 2", "point 3"]}
  ],
  "timestamps": [
    {"time": "0:00", "label": "What happens at this moment"}
  ],
  "action_items": ["actionable takeaway 1", "actionable takeaway 2"],
  "difficulty_level": "Beginner / Intermediate / Advanced",
  "estimated_read_time": "X min read"
}"""


def build_prompt(transcript_text, strict=False, is_chunk=False, part=None, total=None):
    """Construct the system/user messages for note extraction.

    Returns a list of chat messages. When ``strict`` is True an extra,
    blunter instruction is added for the JSON-repair retry. When
    ``is_chunk`` is True the prompt notes that this is one part of a
    larger transcript.
    """
    system = (
        "You are an expert study-notes assistant. You read video "
        "transcripts and produce clean, structured, accurate notes. "
        "You always respond with a single valid JSON object and nothing "
        "else — no markdown, no code fences, no commentary."
    )

    chunk_note = ""
    if is_chunk and part and total:
        chunk_note = (
            f"\n\nNOTE: This is part {part} of {total} of a longer "
            "transcript. Extract notes for THIS part only; the parts will "
            "be merged later."
        )

    strict_note = ""
    if strict:
        strict_note = (
            "\n\nIMPORTANT: Your previous response was not valid JSON. "
            "Return ONLY the raw JSON object. Do not include backticks, the "
            "word 'json', explanations, or any text before or after the "
            "object. It must be parseable by json.loads()."
        )

    user = (
        "Analyze the following video transcript and extract structured "
        "notes. Return ONLY a JSON object with EXACTLY this structure:\n\n"
        f"{_JSON_SCHEMA}\n\n"
        "Rules:\n"
        "- 'summary' must be 2-3 paragraphs.\n"
        "- 'key_notes' should group related points under clear topic "
        "headings.\n"
        "- 'timestamps' should use the [m:ss] markers present in the "
        "transcript (if any) and highlight the most important moments.\n"
        "- 'action_items' must be concrete, actionable takeaways.\n"
        "- 'difficulty_level' must be one of Beginner, Intermediate, or "
        "Advanced.\n"
        "- 'estimated_read_time' like '4 min read'.\n"
        f"{chunk_note}{strict_note}\n\n"
        "TRANSCRIPT:\n"
        f"{transcript_text}"
    )

    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def _chunk_text(text, max_chars=MAX_CHARS):
    """Split ``text`` into chunks of at most ``max_chars`` characters.

    Tries to break on a newline or sentence boundary near the limit to
    avoid splitting mid-sentence.
    """
    if len(text) <= max_chars:
        return [text]

    chunks = []
    start = 0
    length = len(text)

    while start < length:
        end = min(start + max_chars, length)
        if end < length:
            # Look back for a clean break point (newline, then period).
            window_start = max(start, end - CHUNK_OVERLAP_SEARCH)
            break_at = text.rfind("\n", window_start, end)
            if break_at == -1:
                break_at = text.rfind(". ", window_start, end)
                if break_at != -1:
                    break_at += 1  # keep the period with the first chunk
            if break_at != -1 and break_at > start:
                end = break_at

        chunks.append(text[start:end].strip())
        start = end

    return [c for c in chunks if c]


def _sample_chunks(chunks, max_chunks=MAX_CHUNKS):
    """Reduce a long chunk list to at most ``max_chunks`` even samples.

    Always keeps the first and last chunk, and spaces the remaining picks
    evenly across the transcript so the beginning, middle sections, and end
    are all represented. This caps the number of API calls for very long
    videos instead of processing every chunk.
    """
    n = len(chunks)
    if n <= max_chunks:
        return chunks

    # Evenly spaced indices from 0..n-1, inclusive of both endpoints.
    indices = [round(i * (n - 1) / (max_chunks - 1)) for i in range(max_chunks)]

    # Rounding can produce duplicates; de-duplicate while preserving order.
    seen = set()
    sampled = []
    for idx in indices:
        if idx not in seen:
            seen.add(idx)
            sampled.append(chunks[idx])
    return sampled


def _strip_to_json(content):
    """Best-effort extraction of a JSON object from a model response.

    Removes markdown fences and any text outside the outermost braces.
    """
    if not content:
        return ""
    text = content.strip()

    # Strip ```json ... ``` or ``` ... ``` fences.
    if text.startswith("```"):
        text = text.strip("`")
        # Drop a leading language hint like "json\n".
        newline = text.find("\n")
        if newline != -1 and text[:newline].strip().lower() in ("json", ""):
            text = text[newline + 1 :]

    # Trim to the outermost { ... }.
    first = text.find("{")
    last = text.rfind("}")
    if first != -1 and last != -1 and last > first:
        text = text[first : last + 1]

    return text.strip()


def _is_rate_limit_error(exc):
    """Return True if the exception represents a Groq rate-limit (429)."""
    if RateLimitError is not None and isinstance(exc, RateLimitError):
        return True
    if getattr(exc, "status_code", None) == 429:
        return True
    text = str(exc).lower()
    return "429" in text or "rate limit" in text or "rate_limit" in text


def _create_completion(messages, client):
    """Issue a single Groq chat completion request."""
    return client.chat.completions.create(
        model=Config.GROQ_LLM_MODEL,
        messages=messages,
        temperature=0.3,
        response_format={"type": "json_object"},
    )


def _call_groq(messages, client):
    """Send a chat completion request to Groq and return the raw content.

    On a rate-limit (429) error, waits ``RATE_LIMIT_BACKOFF_SECONDS`` and
    retries once before letting the error propagate.
    """
    try:
        response = _create_completion(messages, client)
    except Exception as exc:  # noqa: BLE001
        if not _is_rate_limit_error(exc):
            raise
        # Exponential-style backoff: pause, then retry exactly once.
        time.sleep(RATE_LIMIT_BACKOFF_SECONDS)
        response = _create_completion(messages, client)
    return response.choices[0].message.content


def _extract_single(transcript_text, client, is_chunk=False, part=None, total=None):
    """Extract notes from a single block of transcript text.

    Calls Groq, parses the JSON, and retries once with a stricter prompt
    if parsing fails. Raises ``ValueError`` if both attempts fail.
    """
    messages = build_prompt(
        transcript_text, is_chunk=is_chunk, part=part, total=total
    )
    content = _call_groq(messages, client)

    try:
        return json.loads(_strip_to_json(content))
    except (json.JSONDecodeError, TypeError):
        pass

    # Retry once with a stricter instruction.
    strict_messages = build_prompt(
        transcript_text, strict=True, is_chunk=is_chunk, part=part, total=total
    )
    content = _call_groq(strict_messages, client)
    try:
        return json.loads(_strip_to_json(content))
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError(f"Model did not return valid JSON: {exc}") from exc


def _merge_results(parts):
    """Merge per-chunk result dicts into a single combined result.

    Concatenates lists, joins summaries, and keeps the first non-empty
    scalar fields. A second Groq pass could refine this, but a structural
    merge keeps the function dependency-light and deterministic.
    """
    merged = {
        "title": "",
        "summary": "",
        "key_notes": [],
        "timestamps": [],
        "action_items": [],
        "difficulty_level": "",
        "estimated_read_time": "",
    }

    summaries = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        if not merged["title"] and part.get("title"):
            merged["title"] = part["title"]
        if part.get("summary"):
            summaries.append(part["summary"].strip())
        if isinstance(part.get("key_notes"), list):
            merged["key_notes"].extend(part["key_notes"])
        if isinstance(part.get("timestamps"), list):
            merged["timestamps"].extend(part["timestamps"])
        if isinstance(part.get("action_items"), list):
            merged["action_items"].extend(part["action_items"])
        if not merged["difficulty_level"] and part.get("difficulty_level"):
            merged["difficulty_level"] = part["difficulty_level"]

    merged["summary"] = "\n\n".join(summaries)

    # De-duplicate action items while preserving order.
    seen = set()
    deduped = []
    for item in merged["action_items"]:
        key = item.strip().lower() if isinstance(item, str) else str(item)
        if key not in seen:
            seen.add(key)
            deduped.append(item)
    merged["action_items"] = deduped

    # Recompute read time from the merged summary length (~200 wpm).
    words = len(merged["summary"].split())
    merged["estimated_read_time"] = f"{max(1, round(words / 200))} min read"

    return merged


def _error_result(message):
    """Return a graceful, schema-shaped error dict."""
    return {
        "title": "",
        "summary": "",
        "key_notes": [],
        "timestamps": [],
        "action_items": [],
        "difficulty_level": "",
        "estimated_read_time": "",
        "error": message,
    }


def extract_notes(transcript_data):
    """Extract structured notes from a transcript dict.

    ``transcript_data`` is the dict returned by
    :func:`services.transcript.get_youtube_transcript` or
    :func:`services.whisper_service.transcribe_audio`::

        {
            "video_id": str,
            "transcript_text": str,
            "segments": [...],
            "error": None | str,
        }

    Returns the parsed notes dict following the documented schema, or a
    schema-shaped dict with an ``error`` key on failure.
    """
    if not isinstance(transcript_data, dict):
        return _error_result("transcript_data must be a dict.")

    if transcript_data.get("error"):
        return _error_result(
            f"Upstream transcript error: {transcript_data['error']}"
        )

    # Prefer timestamped segments (richer prompt); fall back to plain text.
    segment_text = _format_segments(transcript_data.get("segments"))
    transcript_text = segment_text or (transcript_data.get("transcript_text") or "")
    transcript_text = transcript_text.strip()

    if not transcript_text:
        return _error_result("Transcript is empty; nothing to extract.")

    if not Config.GROQ_API_KEY:
        return _error_result("GROQ_API_KEY is not configured.")

    try:
        client = Groq(api_key=Config.GROQ_API_KEY)
    except Exception as exc:  # noqa: BLE001
        return _error_result(f"Failed to initialize Groq client: {exc}")

    try:
        chunks = _chunk_text(transcript_text)
        if len(chunks) == 1:
            return _extract_single(chunks[0], client)

        # Cap very long videos to a bounded number of evenly-sampled chunks
        # so we don't fire dozens of API calls and trip the rate limit.
        chunks = _sample_chunks(chunks)

        total = len(chunks)
        parts = []
        for i, chunk in enumerate(chunks):
            parts.append(
                _extract_single(
                    chunk, client, is_chunk=True, part=i + 1, total=total
                )
            )
            # Pause between consecutive calls (but not after the last one)
            # to stay within Groq's request-rate limits.
            if i < total - 1:
                time.sleep(CHUNK_DELAY_SECONDS)

        return _merge_results(parts)
    except ValueError as exc:
        # JSON parsing failed even after the stricter retry.
        return _error_result(str(exc))
    except Exception as exc:  # noqa: BLE001 - surface API/network failures
        return _error_result(f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    sample = {
        "video_id": "demo",
        "transcript_text": (
            "Welcome everyone. Today we are going to learn about Python "
            "decorators. A decorator is a function that takes another "
            "function and extends its behavior without modifying it. "
            "First, we will cover functions as first-class objects. Then "
            "we will write our first decorator. Finally, we will look at "
            "real-world use cases like logging, timing, and caching. "
            "Remember to practice by writing your own decorator after this."
        ),
        "segments": [
            {"text": "Welcome everyone.", "start": 0.0, "duration": 3.0},
            {"text": "Today we learn about decorators.", "start": 3.0, "duration": 4.0},
            {"text": "A decorator extends a function.", "start": 7.0, "duration": 5.0},
            {"text": "Real-world use cases: logging, timing.", "start": 93.5, "duration": 5.0},
        ],
        "error": None,
    }

    print("format_seconds(93.5) =", format_seconds(93.5))
    print("format_seconds(3661) =", format_seconds(3661))
    print("-" * 50)

    result = extract_notes(sample)
    print(json.dumps(result, indent=2, ensure_ascii=False))
