"""Whisper-based transcription fallback.

Used when a video has no available captions. Downloads the audio track
with yt-dlp and transcribes it through Groq's Whisper endpoint.
"""

import os
import shutil

import yt_dlp
from yt_dlp.utils import DownloadError
from groq import Groq

from config import Config


# Groq's audio transcription endpoint rejects files larger than 25 MB.
MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024

# User-facing message returned when ffmpeg is unavailable.
FFMPEG_ERROR_MESSAGE = (
    "FFmpeg is not installed. Please install it to process audio files. "
    "YouTube videos with captions work without FFmpeg."
)


class FFmpegNotFoundError(RuntimeError):
    """Raised when ffmpeg/ffprobe is required but not available."""


def _ffmpeg_available():
    """Return True if both ffmpeg and ffprobe are discoverable on PATH."""
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _looks_like_url(source):
    """Return True if ``source`` looks like an http(s) URL."""
    return isinstance(source, str) and source.strip().lower().startswith(
        ("http://", "https://")
    )


def download_audio(video_url, output_dir=None):
    """Download a video's audio track as mp3 to ``output_dir``.

    Returns the path to the downloaded mp3 file.

    Raises :class:`FFmpegNotFoundError` if ffmpeg/ffprobe are missing, since
    the mp3 post-processing step depends on them.
    """
    output_dir = output_dir or Config.TEMP_DIR
    os.makedirs(output_dir, exist_ok=True)

    # Audio extraction requires ffmpeg; fail fast with a clear signal.
    if not _ffmpeg_available():
        raise FFmpegNotFoundError(FFMPEG_ERROR_MESSAGE)

    # yt-dlp substitutes the real video id into the %(id)s template; the
    # mp3 postprocessor rewrites the extension to .mp3.
    outtmpl = os.path.join(output_dir, "%(id)s.%(ext)s")

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "128",
            }
        ],
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(video_url, download=True)
    except DownloadError as exc:
        # yt-dlp surfaces missing ffmpeg/ffprobe as a DownloadError; detect
        # it and re-raise as our specific, friendly error.
        msg = str(exc).lower()
        if "ffmpeg" in msg or "ffprobe" in msg:
            raise FFmpegNotFoundError(FFMPEG_ERROR_MESSAGE) from exc
        raise

    return os.path.join(output_dir, f"{info['id']}.mp3")


def _transcribe_file(audio_path):
    """Send a local audio file to Groq Whisper and return the response.

    Raises ``ValueError`` if the file exceeds Groq's size limit.
    """
    size = os.path.getsize(audio_path)
    if size > MAX_FILE_SIZE_BYTES:
        raise ValueError(
            f"Audio file is {size / (1024 * 1024):.1f} MB, which exceeds "
            f"Groq's {MAX_FILE_SIZE_BYTES // (1024 * 1024)} MB limit."
        )

    client = Groq(api_key=Config.GROQ_API_KEY)

    with open(audio_path, "rb") as audio_file:
        return client.audio.transcriptions.create(
            file=(os.path.basename(audio_path), audio_file.read()),
            model=Config.GROQ_WHISPER_MODEL,
            response_format="verbose_json",
        )


def transcribe_audio(source):
    """Transcribe audio from a YouTube URL or a local file path.

    If ``source`` is a YouTube (http) URL, the audio is first downloaded
    to ``Config.TEMP_DIR`` via yt-dlp; downloaded temp files are removed
    afterwards. Local file paths are transcribed in place and left alone.

    Returns the same dict shape as
    :func:`services.transcript.get_youtube_transcript`::

        {
            "video_id": str | None,
            "transcript_text": str,
            "segments": [{"text": str, "start": float, "duration": float}],
            "error": None | str,
        }
    """
    result = {
        "video_id": None,
        "transcript_text": "",
        "segments": [],
        "error": None,
    }

    is_url = _looks_like_url(source)
    audio_path = None
    downloaded = False

    try:
        if is_url:
            audio_path = download_audio(source)
            downloaded = True
            # Filename is "<video_id>.mp3"; recover the id for the caller.
            result["video_id"] = os.path.splitext(os.path.basename(audio_path))[0]
        else:
            audio_path = source
            if not os.path.exists(audio_path):
                result["error"] = f"Audio file not found: {audio_path}"
                return result

        response = _transcribe_file(audio_path)

    except FFmpegNotFoundError:
        # Specific, friendly response when audio processing can't run.
        return {
            "error": FFMPEG_ERROR_MESSAGE,
            "transcript_text": "",
            "segments": [],
            "video_id": "",
        }

    except Exception as exc:  # noqa: BLE001 - surface any failure gracefully
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result

    finally:
        # Only clean up files we downloaded ourselves.
        if downloaded and audio_path and os.path.exists(audio_path):
            try:
                os.remove(audio_path)
            except OSError:
                pass

    result["transcript_text"] = (getattr(response, "text", "") or "").strip()

    segments = []
    for seg in getattr(response, "segments", None) or []:
        # verbose_json segments may be dicts or objects depending on SDK.
        if isinstance(seg, dict):
            segments.append(
                {
                    "text": (seg.get("text", "") or "").strip(),
                    "start": float(seg.get("start", 0.0)),
                    "duration": float(seg.get("end", 0.0))
                    - float(seg.get("start", 0.0)),
                }
            )
        else:
            start = float(getattr(seg, "start", 0.0))
            end = float(getattr(seg, "end", 0.0))
            segments.append(
                {
                    "text": (getattr(seg, "text", "") or "").strip(),
                    "start": start,
                    "duration": end - start,
                }
            )
    result["segments"] = segments

    return result


def transcribe_video(video_url):
    """Download and transcribe a YouTube video in one step.

    Thin wrapper around :func:`transcribe_audio` for URL sources.
    """
    return transcribe_audio(video_url)
