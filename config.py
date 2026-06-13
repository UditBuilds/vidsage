"""Application configuration.

Loads environment variables from a local .env file and exposes them
through the Config class consumed by the Flask app.
"""

import os

from dotenv import load_dotenv

load_dotenv()

# Absolute path to this project's directory, so file locations resolve the
# same way regardless of the process's working directory (e.g. under
# gunicorn in production).
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


class Config:
    """Central configuration for the VidSage application."""

    # Secret key used by Flask for session signing, etc.
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-change-me")

    # Groq API credentials for LLM-based extraction and Whisper transcription.
    GROQ_API_KEY = os.getenv("GROQ_API_KEY")

    # Default Groq models (override via .env if desired).
    GROQ_LLM_MODEL = os.getenv("GROQ_LLM_MODEL", "llama-3.3-70b-versatile")
    GROQ_WHISPER_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3")

    # SQLite database location (absolute path by default for production).
    DATABASE_PATH = os.environ.get(
        "DATABASE_PATH",
        os.path.join(BASE_DIR, "vidsage.db"),
    )

    # Directory for temporary downloaded audio files (absolute by default).
    TEMP_DIR = os.environ.get(
        "TEMP_DIR",
        os.path.join(BASE_DIR, "tmp"),
    )

    # Flask debug toggle.
    DEBUG = os.getenv("FLASK_DEBUG", "True").lower() in ("true", "1", "yes")
