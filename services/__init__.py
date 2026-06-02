"""Service layer for VidSage.

Contains the building blocks of the extraction pipeline:
    - transcript:       fetch YouTube captions
    - whisper_service:  audio download + Whisper transcription fallback
    - extractor:        LLM-based note/summary extraction
"""
