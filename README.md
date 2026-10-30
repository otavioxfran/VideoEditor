# 🎬 VideoEditor

> **Local, AI-powered rough-cut video editor for talking-head videos, podcasts, and video essays. Zero cloud costs, 100% privacy-first.**

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Tests](https://img.shields.io/badge/tests-159%20passed-brightgreen.svg)]()
[![Docker Ready](https://img.shields.io/badge/docker-ready-blue.svg)]()
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

---

## 💡 The Problem

Creators spend hours manually trimming silences, false starts, and retakes (*"No, let me restart that sentence..."*). Existing SaaS tools (Descript, Riverside, AutoCut) charge expensive monthly subscriptions and require uploading gigabytes of raw, confidential video to the cloud.

**VideoEditor** runs entirely on your local machine. It uses local Whisper speech recognition and Voice Activity Detection (VAD) to analyze your recording, identify mistakes/retakes, assemble a virtual timeline, and export frame-accurate cuts via FFmpeg at zero cost.

---

## ✨ Features

- 🎙️ **100% Offline & Free:** Powered by `faster-whisper` (CTranslate2) and local acoustic VAD. No API keys, no subscriptions.
- ✂️ **Automatic Retake & Stumble Detection:** Understands speech patterns and automatically proposes safe cut boundaries.
- ⚡ **Zero-Wait Virtual Preview:** Play cut video instantly in your browser without waiting for rendering.
- 🎯 **Frame-Accurate Cuts:** Generates lossless FFmpeg filter graphs (`-/filter_complex`) and exports MP4 + synchronized SRT subtitles.
- 🐳 **Docker-Ready:** One-command deployment via Docker Compose with volume-mounted media storage.
- 🧪 **Engineering Rigor:** Built with FastAPI, Pydantic, full type-hints, and **210 automated tests**.

![VideoEditor Studio UI](docs/screenshot.png)

---

## 🚀 Quick Start

### Option 1: Docker (Recommended)

```bash
git clone https://github.com/otavioxfran/VideoEditor.git
cd VideoEditor

# Place your raw video files in the ./videos directory
mkdir -p videos jobs

# Start the Studio Web UI
docker compose up -d
```
Open [http://localhost:8765](http://localhost:8765) in your browser.

---

### Option 2: Local Python CLI

**Prerequisites:** Python 3.11+ and [FFmpeg](https://ffmpeg.org/) installed in your PATH.

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Download Whisper weights (runs once, cached locally)
python cli.py download-model --model large-v3-turbo

# 3. Launch the Studio UI
python cli.py studio

# Or process a video directly from your terminal:
python cli.py process "./videos/my_recording.mp4" --automatic --render-now
```

---

## 🛠️ Architecture

```mermaid
flowchart LR
    A["Raw Video (MP4/MOV/MKV)"] --> B["Acoustic Analysis & VAD"]
    A --> C["Local Whisper Transcription"]
    B & C --> D["Cut Policy & Retake Detector"]
    D --> E["Virtual Timeline Engine"]
    E --> F["FastAPI Studio Web UI"]
    E --> G["FFmpeg Filter Complex Renderer"]
    G --> H["Clean MP4 + Synced SRT"]
```

---

## 🧪 Running Tests

```bash
pytest -ra
# 159 passed in ~2 minutes
```

---

## 📄 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
