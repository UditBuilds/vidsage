<div align="center">

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white)
![Groq](https://img.shields.io/badge/Groq-LLaMA%203.3%20%2B%20Whisper-F55036?logo=groq&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-22c55e)

# VidSage 🧠

**Extract organized notes, timestamps, and action items from any YouTube video or audio file — powered by Groq LLaMA + Whisper.**

</div>

---

## ✨ Features

- 🎥 **YouTube & file support** — paste any YouTube URL (`watch`, `youtu.be`, `shorts`) or upload an `mp4`, `mp3`, `wav`, `m4a`, or `webm` file.
- 📝 **Caption-first, Whisper fallback** — uses existing YouTube captions when available, and automatically falls back to Groq Whisper transcription when they aren't.
- 🤖 **AI-structured notes** — Groq LLaMA 3.3 turns raw transcripts into a clean title, multi-paragraph summary, topic-grouped key notes, timestamps, and action items.
- ⏱️ **Clickable timestamps** — jump straight to the moment on YouTube (`?t=` deep links).
- 🎯 **Difficulty & read-time** — every extraction is tagged with a difficulty level and an estimated read time.
- 📄 **Export anywhere** — download polished **PDF** (fpdf2) or **Markdown** versions of your notes.
- 🗂️ **History** — every extraction is saved to a local SQLite database and browsable from the History page.
- 🌑 **Modern dark UI** — responsive, SaaS-grade interface with tabs, drag-and-drop upload, accordions, a timeline, and toast notifications.

---

## 🛠️ Tech Stack

| Component       | Technology                                            |
| --------------- | ----------------------------------------------------- |
| **Backend**     | [Flask](https://flask.palletsprojects.com/) (Python)  |
| **AI / LLM**    | [Groq](https://groq.com/) — LLaMA 3.3 70B Versatile   |
| **Transcription** | YouTube Transcript API · Groq Whisper Large v3 · yt-dlp |
| **Database**    | SQLite (built-in `sqlite3`)                           |
| **Export**      | fpdf2 (PDF) · native Markdown                          |
| **Frontend**    | HTML5 · CSS3 (Inter) · vanilla JavaScript             |

---

## 🚀 Getting Started

### Prerequisites

- **Python 3.10+**
- A **Groq API key** — get one free at [console.groq.com/keys](https://console.groq.com/keys)
- **FFmpeg** installed and on your `PATH` (required by `yt-dlp` for audio extraction)

### Installation

```bash
# 1. Clone the repository
git clone https://github.com/your-username/vidsage.git
cd vidsage

# 2. Create and activate a virtual environment
python -m venv venv

#    macOS / Linux
source venv/bin/activate
#    Windows (PowerShell)
venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment variables
cp .env.example .env        # Windows: copy .env.example .env
#    then open .env and add your GROQ_API_KEY
```

### Running

```bash
python app.py
```

Then open **http://localhost:5000** in your browser. 🎉

---

## ⚙️ How It Works

```
┌──────────────────────┐     ┌──────────────────────┐     ┌──────────────────────┐     ┌──────────────────────┐
│  YouTube URL /        │     │   Transcript          │     │    LLM Processing     │     │   Structured Notes    │
│  Audio File           │ ──▶ │   Extraction          │ ──▶ │    (Groq LLaMA 3.3)   │ ──▶ │   Summary · Notes ·   │
│                       │     │   Captions / Whisper  │     │                       │     │   Timestamps · Tasks  │
└──────────────────────┘     └──────────────────────┘     └──────────────────────┘     └──────────────────────┘
        Step 1                       Step 2                        Step 3                        Step 4
```

1. **Input** — the user submits a YouTube link or uploads a media file.
2. **Transcript Extraction** — VidSage pulls existing captions, or downloads the audio with `yt-dlp` and transcribes it via Groq Whisper.
3. **LLM Processing** — the transcript is chunked (if long) and sent to Groq LLaMA, which returns strict JSON notes.
4. **Structured Notes** — results are saved to SQLite and rendered as an interactive page, exportable to PDF or Markdown.

---

## 📁 Project Structure

```
vidsage/
├── app.py                  # Flask app: routes, pipeline wiring, PDF/MD export
├── config.py               # Loads env vars (Groq key, models, paths) via dotenv
├── requirements.txt        # Python dependencies
├── .env.example            # Template for environment variables
├── .gitignore
│
├── services/
│   ├── __init__.py
│   ├── transcript.py       # Fetch YouTube captions (with ID parsing)
│   ├── whisper_service.py  # yt-dlp audio download + Groq Whisper transcription
│   └── extractor.py        # Groq LLaMA note extraction (chunking, JSON parsing)
│
├── models/
│   ├── __init__.py
│   └── extraction.py       # Extraction dataclass + SQLite schema & CRUD
│
├── static/
│   ├── css/style.css       # Dark, modern design system
│   └── js/main.js          # Tabs, drag-drop, accordions, toasts, copy
│
└── templates/
    ├── index.html          # Landing page: hero + extraction form
    └── result.html         # Notes view: summary, notes, timeline, actions
```

---

## 🔐 Environment Variables

Configure these in your `.env` file (see [`.env.example`](.env.example)):

| Variable             | Required | Default                     | Description                                     |
| -------------------- | :------: | --------------------------- | ----------------------------------------------- |
| `GROQ_API_KEY`       |    ✅    | —                           | Your Groq API key for LLM + Whisper             |
| `GROQ_LLM_MODEL`     |    ❌    | `llama-3.3-70b-versatile`   | Groq chat model used for note extraction        |
| `GROQ_WHISPER_MODEL` |    ❌    | `whisper-large-v3`          | Groq Whisper model used for transcription       |
| `SECRET_KEY`         |    ❌    | `dev-secret-key-change-me`  | Flask secret key (used for flash messages)      |
| `DATABASE_PATH`      |    ❌    | `vidsage.db`                | SQLite database file location                   |
| `TEMP_DIR`           |    ❌    | `tmp`                       | Directory for temporary downloaded/upload files |
| `FLASK_DEBUG`        |    ❌    | `True`                      | Enable Flask debug mode (`True`/`False`)        |

---

## 📜 License

This project is licensed under the **MIT License** — see below.

```
MIT License

Copyright (c) 2026 VidSage

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

<div align="center">

**Built with ⚡ Groq · Made for learners, researchers, and busy people.**

</div>
