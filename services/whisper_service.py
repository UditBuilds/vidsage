"""Whisper-based transcription fallback.

Used when a video has no available captions. Downloads the audio track
with yt-dlp and transcribes it through Groq's Whisper endpoint.
"""

import os
import shutil
import subprocess

import yt_dlp
from yt_dlp.utils import DownloadError
from groq import Groq

from config import Config


# Groq's audio transcription endpoint rejects files larger than 25 MB.
MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024

# When a downloaded/local file is still over the limit, split it into
# chunks of this many seconds (20 minutes) and transcribe each part.
SEGMENT_SECONDS = 20 * 60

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

    # Encode to low bitrate mono mp3 so multi-hour videos stay small:
    # 24 kbps mono is ~10 MB/hour. Videos under ~2.5 hours fit within the
    # 25 MB limit; longer ones fall back to the split logic below.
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
                "preferredquality": "24",  # 24 kbps
            }
        ],
        "postprocessor_args": [
            "-ac", "1",  # mono channel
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


def _transcribe_one(audio_path, client):
    """Send a single audio file to Groq Whisper and return the response."""
    with open(audio_path, "rb") as audio_file:
        return client.audio.transcriptions.create(
            file=(os.path.basename(audio_path), audio_file.read()),
            model=Config.GROQ_WHISPER_MODEL,
            response_format="verbose_json",
        )


def _parse_response(response, time_offset=0.0):
    """Normalize a Whisper response into ``(text, segments)``.

    ``time_offset`` is added to each segment's start so chunk timestamps
    become absolute when several chunks are stitched together.
    """
    text = (getattr(response, "text", "") or "").strip()

    segments = []
    for seg in getattr(response, "segments", None) or []:
        # verbose_json segments may be dicts or objects depending on SDK.
        if isinstance(seg, dict):
            start = float(seg.get("start", 0.0))
            end = float(seg.get("end", 0.0))
            seg_text = (seg.get("text", "") or "").strip()
        else:
            start = float(getattr(seg, "start", 0.0))
            end = float(getattr(seg, "end", 0.0))
            seg_text = (getattr(seg, "text", "") or "").strip()
        segments.append(
            {
                "text": seg_text,
                "start": start + time_offset,
                "duration": end - start,
            }
        )
    return text, segments


def _split_audio(audio_path, output_dir, segment_seconds=SEGMENT_SECONDS):
    """Split an audio file into fixed-length chunks using ffmpeg.

    Returns the sorted list of chunk file paths. Requires ffmpeg.
    """
    base = os.path.splitext(os.path.basename(audio_path))[0]
    pattern = os.path.join(output_dir, f"{base}_chunk_%03d.mp3")

    # ffmpeg -i input.mp3 -f segment -segment_time 1200 -c copy chunk_%03d.mp3
    cmd = [
        "ffmpeg", "-y",
        "-i", audio_path,
        "-f", "segment",
        "-segment_time", str(segment_seconds),
        "-c", "copy",
        pattern,
    ]
    subprocess.run(cmd, check=True, capture_output=True)

    prefix = f"{base}_chunk_"
    chunks = sorted(
        os.path.join(output_dir, name)
        for name in os.listdir(output_dir)
        if name.startswith(prefix) and name.endswith(".mp3")
    )
    return chunks


def _transcribe_path(audio_path, output_dir, client):
    """Transcribe a local audio file, splitting it if it's over the limit.

    Returns ``(text, segments)``. Files under Groq's 25 MB limit are sent
    directly; larger files are split into ``SEGMENT_SECONDS`` chunks, each
    transcribed separately, with segments merged into one timeline. All
    temporary chunk files are removed afterwards.
    """
    size = os.path.getsize(audio_path)
    if size <= MAX_FILE_SIZE_BYTES:
        return _parse_response(_transcribe_one(audio_path, client))

    # Oversized: splitting needs ffmpeg.
    if not _ffmpeg_available():
        raise FFmpegNotFoundError(FFMPEG_ERROR_MESSAGE)

    os.makedirs(output_dir, exist_ok=True)
    chunk_paths = _split_audio(audio_path, output_dir)
    if not chunk_paths:
        raise ValueError(
            f"Audio file is {size / (1024 * 1024):.1f} MB and could not be "
            "split for transcription."
        )

    texts = []
    all_segments = []
    try:
        for index, chunk in enumerate(chunk_paths):
            text, segments = _parse_response(
                _transcribe_one(chunk, client),
                time_offset=index * SEGMENT_SECONDS,
            )
            if text:
                texts.append(text)
            all_segments.extend(segments)
    finally:
        # Clean up every chunk we created.
        for chunk in chunk_paths:
            try:
                os.remove(chunk)
            except OSError:
                pass

    return " ".join(texts).strip(), all_segments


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
    # Temporary chunk files (from splitting) are written here.
    chunk_dir = Config.TEMP_DIR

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

        client = Groq(api_key=Config.GROQ_API_KEY)
        text, segments = _transcribe_path(audio_path, chunk_dir, client)
        result["transcript_text"] = text
        result["segments"] = segments
        return result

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


def transcribe_video(video_url):
    """Download and transcribe a YouTube video in one step.

    Thin wrapper around :func:`transcribe_audio` for URL sources.
    """
    return transcribe_audio(video_url)
