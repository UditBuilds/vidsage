"""Application configuration.

Loads environment variables from a local .env file and exposes them
through the Config class consumed by the Flask app.
"""

import os

from dotenv import load_dotenv

load_dotenv()


class Config:
    """Central configuration for the VidSage application."""

    # Secret key used by Flask for session signing, etc.
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-change-me")

    # Groq API credentials for LLM-based extraction and Whisper transcription.
    GROQ_API_KEY = os.getenv("GROQ_API_KEY")

    # Default Groq models (override via .env if desired).
    GROQ_LLM_MODEL = os.getenv("GROQ_LLM_MODEL", "llama-3.3-70b-versatile")
    GROQ_WHISPER_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3")

    # SQLite database location.
    DATABASE_PATH = os.getenv("DATABASE_PATH", "vidsage.db")

    # Directory for temporary downloaded audio files.
    TEMP_DIR = os.getenv("TEMP_DIR", "tmp")

    # Flask debug toggle.
    DEBUG = os.getenv("FLASK_DEBUG", "True").lower() in ("true", "1", "yes")
