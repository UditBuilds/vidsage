<div align="center">

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.x-000000?logo=flask&logoColor=white)
![Groq](https://img.shields.io/badge/Groq-API-F55036?logo=groq&logoColor=white)
![Whisper](https://img.shields.io/badge/Whisper-Large%20V3-00A67E)
![License](https://img.shields.io/badge/License-MIT-22c55e)
![Last Commit](https://img.shields.io/github/last-commit/UditBuilds/vidsage)

# VidSage 🧠

**Extract organized notes, timestamps, and action items from any YouTube video or audio file — powered by Groq LLaMA 3.3-70B + Whisper. Handles videos up to 3+ hours.**

</div>

---

## ✨ Features

- 🎯 **YouTube URL → instant structured notes**
- 🎙️ **Audio/video file upload** (`mp3`, `mp4`, `wav`, `m4a`)
- 🧠 **AI-powered extraction** via Groq LLaMA 3.3-70B
- 📋 **Summary, Key Notes, Timestamps, Action Items**
- ⏱️ **Handles videos up to 3+ hours** (auto-chunking)
- 📄 **Export as PDF** (branded) **or Markdown**
- 🗂️ **Extraction history with search**
- 🎨 **Dark-themed professional UI**
- ⚡ **Fast** — Groq inference, not OpenAI

---

## 📸 Screenshots

### Homepage
![VidSage Homepage](docs/screenshots/homepage.png)

### Result Page
![VidSage Results](docs/screenshots/result.png)

### PDF Export
![VidSage PDF](docs/screenshots/pdf.png)

---

## 🛠️ Tech Stack

| Component             | Technology                |
| --------------------- | ------------------------- |
| **Backend**           | Flask (Python)            |
| **AI / LLM**          | Groq LLaMA 3.3-70B        |
| **Transcription**     | Groq Whisper Large V3     |
| **YouTube Captions**  | youtube-transcript-api    |
| **Audio Download**    | yt-dlp + FFmpeg           |
| **PDF Export**        | xhtml2pdf                 |
| **Database**          | SQLite                    |
| **Frontend**          | HTML, CSS, Vanilla JS     |

---

## 🚀 Getting Started

### Prerequisites

- **Python 3.10+**
- A **Groq API key** — free at [console.groq.com](https://console.groq.com/keys)
- **FFmpeg** installed and on your `PATH` (required by `yt-dlp` for audio download/splitting)
  - Windows: `winget install ffmpeg`
  - macOS: `brew install ffmpeg`
  - Linux: `sudo apt install ffmpeg`

### Installation

```bash
# 1. Clone the repository
git clone https://github.com/UditBuilds/vidsage.git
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
┌───────────────┐    ┌───────────────┐    ┌───────────────┐    ┌───────────────┐    ┌───────────────┐
│   Paste URL   │    │    Fetch      │    │  Groq LLaMA   │    │  Structured   │    │   Export as   │
│  or upload    │ ─▶ │  transcript   │ ─▶ │   processes   │ ─▶ │     notes     │ ─▶ │     PDF or    │
│ audio/video   │    │ captions or   │    │  (chunked for │    │   returned    │    │   Markdown    │
│               │    │   Whisper     │    │  long videos) │    │   instantly   │    │               │
└───────────────┘    └───────────────┘    └───────────────┘    └───────────────┘    └───────────────┘
     Step 1               Step 2                Step 3               Step 4               Step 5
```

1. **Paste a YouTube URL or upload an audio/video file.**
2. **VidSage fetches the transcript** — existing YouTube captions when available, otherwise audio is downloaded with `yt-dlp` and transcribed via Groq Whisper.
3. **Groq LLaMA processes the transcript** — long videos are automatically chunked to stay within rate/size limits, and the model returns strict JSON notes.
4. **Structured notes are returned instantly** — summary, key notes, timestamps, and action items, saved to SQLite.
5. **Export as PDF or Markdown.**

---

## 📁 Project Structure

```
vidsage/
├── app.py                  # Flask app: routes, pipeline wiring, PDF/MD export
├── config.py               # Loads env vars (Groq key, models, paths) via dotenv
├── demo_test.py            # Quick smoke test for core helpers
├── requirements.txt        # Python dependencies
├── .env.example            # Template for environment variables
├── .gitignore
│
├── services/
│   ├── __init__.py
│   ├── transcript.py       # Fetch YouTube captions (ID parsing + language retry)
│   ├── whisper_service.py  # yt-dlp audio download + Whisper (compress, split)
│   └── extractor.py        # Groq LLaMA note extraction (chunking, rate limits)
│
├── models/
│   ├── __init__.py
│   └── extraction.py       # Extraction dataclass + SQLite schema & CRUD
│
├── static/
│   ├── css/style.css       # Dark, modern design system
│   └── js/main.js          # Tabs, drag-drop, accordions, toasts, copy
│
├── templates/
│   ├── index.html          # Landing page: hero + extraction form
│   ├── result.html         # Notes view: summary, notes, timeline, actions
│   ├── pdf_template.html   # PDF export layout (xhtml2pdf)
│   └── 404.html            # Branded not-found page
│
└── docs/
    └── screenshots/        # README screenshots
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

## ⚠️ Limitations

- **Videos over 3 hours** may have reduced note coverage — the transcript is evenly sampled into chunks rather than processed in full, to stay within Groq's rate limits.
- **Videos without captions require FFmpeg** — audio is downloaded and transcribed via Whisper, which depends on FFmpeg being installed and on your `PATH`.
- **Requires an active Groq API key** — both note extraction and Whisper transcription run on Groq.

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
