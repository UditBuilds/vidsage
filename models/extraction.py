"""Extraction model and SQLite persistence.

Defines the data structure for a single video extraction and the helper
functions used to create the schema and read/write records.
"""

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from config import Config


SCHEMA = """
CREATE TABLE IF NOT EXISTS extractions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    video_url    TEXT NOT NULL,
    title        TEXT,
    summary      TEXT,
    notes        TEXT,
    timestamps   TEXT,
    action_items TEXT,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""


@dataclass
class Extraction:
    """In-memory representation of a stored extraction record."""

    video_url: str
    title: Optional[str] = None
    summary: Optional[str] = None
    notes: Optional[str] = None
    timestamps: Optional[str] = None
    action_items: Optional[str] = None
    id: Optional[int] = None
    created_at: Optional[datetime] = field(default=None)


def get_connection():
    """Open a SQLite connection with row access by column name."""
    conn = sqlite3.connect(Config.DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Create the database schema if it does not yet exist."""
    conn = get_connection()
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def _serialize(value):
    """Serialize list/dict fields to a JSON string for storage.

    Plain strings (and None) are passed through unchanged so callers may
    supply either pre-formatted text or structured data.
    """
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _deserialize(value):
    """Best-effort decode of a stored JSON string.

    Returns the parsed object when the value is valid JSON, otherwise the
    original string (e.g. plain text that was stored as-is).
    """
    if value is None:
        return None
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return value


def _row_to_extraction(row):
    """Map a sqlite3.Row onto an Extraction instance."""
    return Extraction(
        id=row["id"],
        video_url=row["video_url"],
        title=row["title"],
        summary=row["summary"],
        notes=row["notes"],
        timestamps=_deserialize(row["timestamps"]),
        action_items=_deserialize(row["action_items"]),
        created_at=row["created_at"],
    )


def save_extraction(extraction):
    """Persist an Extraction and return its new row id.

    ``timestamps`` and ``action_items`` are stored as JSON strings.
    """
    conn = get_connection()
    try:
        cursor = conn.execute(
            """
            INSERT INTO extractions
                (video_url, title, summary, notes, timestamps, action_items)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                extraction.video_url,
                extraction.title,
                extraction.summary,
                extraction.notes,
                _serialize(extraction.timestamps),
                _serialize(extraction.action_items),
            ),
        )
        conn.commit()
        extraction.id = cursor.lastrowid
        return cursor.lastrowid
    finally:
        conn.close()


def get_extraction(extraction_id):
    """Load a single extraction by id, or None if not found."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM extractions WHERE id = ?",
            (extraction_id,),
        ).fetchone()
        return _row_to_extraction(row) if row else None
    finally:
        conn.close()


def list_extractions(limit=20):
    """Return extractions, most recent first, capped at ``limit``."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM extractions ORDER BY created_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [_row_to_extraction(row) for row in rows]
    finally:
        conn.close()
