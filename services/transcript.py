"""Transcript retrieval via the YouTube Transcript API.

Responsible for pulling existing captions for a video. When no captions
are available, callers should fall back to :mod:`services.whisper_service`.
"""

import re

from youtube_transcript_api import YouTubeTranscriptApi


# Matches the 11-character video id in the common YouTube URL forms:
#   https://www.youtube.com/watch?v=<id>
#   https://youtu.be/<id>
#   https://www.youtube.com/shorts/<id>
#   https://www.youtube.com/embed/<id>
#   https://www.youtube.com/live/<id>
_VIDEO_ID_PATTERNS = [
    re.compile(r"(?:v=|/v/)([0-9A-Za-z_-]{11})"),
    re.compile(r"youtu\.be/([0-9A-Za-z_-]{11})"),
    re.compile(r"/shorts/([0-9A-Za-z_-]{11})"),
    re.compile(r"/embed/([0-9A-Za-z_-]{11})"),
    re.compile(r"/live/([0-9A-Za-z_-]{11})"),
]


def get_video_id(video_url):
    """Extract the YouTube video id from a URL.

    Supports the standard ``watch?v=``, shortened ``youtu.be/``,
    ``shorts/``, ``embed/`` and ``live/`` URL forms. Returns the 11-char
    id, or ``None`` if no id could be parsed.
    """
    if not video_url:
        return None

    candidate = video_url.strip()

    # A bare id was passed in directly.
    if re.fullmatch(r"[0-9A-Za-z_-]{11}", candidate):
        return candidate

    for pattern in _VIDEO_ID_PATTERNS:
        match = pattern.search(candidate)
        if match:
            return match.group(1)

    return None


# Preferred caption languages for the retry pass. 'a.en' targets
# auto-generated English captions, which many long videos have even when
# manual captions are missing.
_FALLBACK_LANGUAGES = ["en", "en-US", "en-GB", "a.en"]


def _fetch_segments(video_id, languages=None):
    """Return transcript segments as a list of dicts for a video id.

    Normalizes across youtube-transcript-api versions: the modern API is
    instance-based (``YouTubeTranscriptApi().fetch(...)`` returning objects
    with ``.text``/``.start``/``.duration``), while older releases expose
    the classmethod ``YouTubeTranscriptApi.get_transcript(...)`` returning
    plain dicts. When ``languages`` is given it's passed through so the
    caller can prefer specific (incl. auto-generated) caption tracks.
    """
    # Modern (>=1.0) instance API.
    if hasattr(YouTubeTranscriptApi, "fetch"):
        api = YouTubeTranscriptApi()
        fetched = api.fetch(video_id, languages=languages) if languages else api.fetch(video_id)
        segments = []
        for snippet in fetched:
            if isinstance(snippet, dict):
                segments.append(snippet)
            else:
                segments.append(
                    {
                        "text": snippet.text,
                        "start": snippet.start,
                        "duration": snippet.duration,
                    }
                )
        return segments

    # Legacy (<1.0) classmethod API.
    if languages:
        return YouTubeTranscriptApi.get_transcript(video_id, languages=languages)
    return YouTubeTranscriptApi.get_transcript(video_id)


def get_youtube_transcript(url):
    """Fetch the transcript for a YouTube video.

    Returns a dict of the form::

        {
            "video_id": str | None,
            "transcript_text": str,
            "segments": [{"text": str, "start": float, "duration": float}],
            "error": None | str,
        }

    Errors (invalid URL, no captions, private/unavailable video) are
    reported via the ``error`` key rather than raised.
    """
    result = {
        "video_id": None,
        "transcript_text": "",
        "segments": [],
        "error": None,
    }

    video_id = get_video_id(url)
    if not video_id:
        result["error"] = "Could not extract a video id from the provided URL."
        return result

    result["video_id"] = video_id

    try:
        raw_segments = _fetch_segments(video_id)
    except Exception:  # noqa: BLE001 - first attempt failed; try harder below
        # Retry with explicit language preferences, including auto-generated
        # English captions ('a.en'), before giving up to the Whisper path.
        try:
            raw_segments = _fetch_segments(video_id, languages=_FALLBACK_LANGUAGES)
        except Exception as exc:  # noqa: BLE001 - surface the failure gracefully
            result["error"] = f"{type(exc).__name__}: {exc}"
            return result

    segments = [
        {
            "text": seg.get("text", ""),
            "start": float(seg.get("start", 0.0)),
            "duration": float(seg.get("duration", 0.0)),
        }
        for seg in raw_segments
    ]

    result["segments"] = segments
    result["transcript_text"] = " ".join(
        seg["text"] for seg in segments if seg["text"]
    ).strip()

    return result


def fetch_transcript(video_url):
    """Fetch the transcript for a YouTube video as plain text.

    Returns the transcript text, or ``None`` if captions are unavailable.
    """
    result = get_youtube_transcript(video_url)
    if result["error"]:
        return None
    return result["transcript_text"]


def fetch_transcript_with_timestamps(video_url):
    """Fetch the transcript as a list of timestamped segments.

    Returns the segment list (``text``, ``start``, ``duration``), or
    ``None`` if captions are unavailable.
    """
    result = get_youtube_transcript(video_url)
    if result["error"]:
        return None
    return result["segments"]


if __name__ == "__main__":
    result = get_youtube_transcript("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    print(result["transcript_text"][:200])
