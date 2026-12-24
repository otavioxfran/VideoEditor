# 🎬 VideoEditor

> **A local editor for talking-head videos.** It removes silences, stumbles and repeated takes
> on your own computer, leaves the doubtful decisions for you to review, and turns the same
> recording into vertical reels.

[![CI](https://github.com/otavioxfran/VideoEditor/actions/workflows/ci.yml/badge.svg)](https://github.com/otavioxfran/VideoEditor/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Em português:** a interface é em português do Brasil e a transcrição vem configurada para
português. Veja [Como usar (pt-BR)](#-como-usar-pt-br) mais abaixo.

![VideoEditor Studio](docs/screenshot.png)

---

## What it does

You record yourself talking. VideoEditor transcribes the recording locally with Whisper,
finds the dead air, the stumbles and the takes you repeated, and builds a virtual cut you
can watch instantly in the browser. It only cuts on its own what is safe (silence, an
empty chair, an exact retake); anything that might remove real content becomes a decision
for you, with the evidence next to it. When you are done, it exports a clean MP4 + SRT
subtitles, ready to finish in CapCut, Premiere or any other editor.

- 🔒 **Runs on your computer.** Video and audio never leave it. Your original file is
  never modified. The few optional features that use the network are
  [listed below](#-what-leaves-your-computer).
- ✂️ **Few decisions, not hundreds.** A 20-minute recording usually leaves around ten
  things to review: repeated takes ("the last one stays"), an empty chair, a false start.
- 🎞️ **Review on a timeline.** Waveform, cuts, pending decisions, zoom, keyboard shortcuts.
- 📤 **Finish elsewhere.** MP4 + SRT + a list of markers for your editor of choice.
- 📱 **Vertical reels (command line).** Describe the reel in a JSON file and get a 1080x1920
  MP4 with face tracking, word-by-word captions, scenes, big numbers and music.
- 🤖 **Optional AI notes.** If you set it up, the *text* of the transcript (not the audio or
  video) is sent to the AI you chose, for editorial suggestions. It is off by default.

## Beyond the rough cut

The Studio covers the cut. The rest of the pipeline is on the command line, and each command
has its own guide (in Portuguese):

| Command | What it does | Guide |
|---|---|---|
| `reels` | Vertical reels from a JSON spec: scenes, comparisons, memes, captions, music | [reels](docs/reels.md) |
| `reels-contexto` | Finds free pictures and clips (Pexels, Wikimedia Commons), with credits | [reels](docs/reels.md) |
| `tropecos` | Finds speech stumbles and checks by ear that no word was lost | [tropecos](docs/tropecos.md) |
| `acabar` | Final video in one encode: hook, mastered voice, whooshes, subtitles, chapters | [acabamento](docs/acabamento.md) |
| `produzir` | Runs the whole chain, from recording to final video, and can be resumed | [producao](docs/producao.md) |
| `auditar` | Report on the final video: splices, speech, frames, on-screen text | [auditoria](docs/auditoria.md) |
| `previa` | One local page with a before/after clip for each pending decision | [previa](docs/previa.md) |
| `thumbs` | Picks the best frames and renders 1280x720 thumbnails | [thumbs](docs/thumbs.md) |
| `publicacao` | Builds and validates the YouTube package. It never uploads | [publicacao](docs/publicacao.md) |
| `analytics` | Read-only YouTube metrics and retention reports | [analytics](docs/analytics.md) |

Ready-made specs are in [`examples/`](examples).

## 🔐 What leaves your computer

Nothing, unless you use one of these:

| Feature | What is sent | Where |
|---|---|---|
| Editorial suggestions | transcript text and, if it exists, your `PERSONA.md` | OpenCode or Google Gemini, whichever you set up |
| `reels-contexto` | your search words | Pexels and Wikimedia Commons |
| Picture search in a reel (`"busca"`) | your search words | Serper (Google Images) |
| `analytics` | read-only requests about your own channel | YouTube |
| Speech models | nothing about your videos, only the download | Hugging Face |

## Status

This is a young project used daily by its author. On Windows it installs like any other
program; on macOS and Linux it runs from the source code.

| | Works | Notes |
|---|---|---|
| Windows + NVIDIA GPU | ✅ best experience | Installer; NVENC export; 10 min of audio transcribed in ~40 s on an RTX 2060 |
| Windows without GPU | ✅ slower | Installer ("sem placa NVIDIA" option); transcription on the CPU |
| Linux | ✅ from source | CPU or NVIDIA |
| macOS | ⚠️ untested | From source, CPU only |
| Docker | ✅ for trying it out | CPU only in the provided image |

---

## 💾 Windows: install

1. Download **`VideoEditor-Setup-x.y.z.exe`** from the latest
   [release](https://github.com/otavioxfran/VideoEditor/releases/latest).
2. Run it. It installs for your user only (no administrator password) and brings its own
   Python and FFmpeg; nothing else is needed. Keep "Completa" if you have an NVIDIA card.
3. Open **VideoEditor** from the Start menu. The Studio opens in your browser and, the first
   time, offers to download the speech model (~1.5 GB, once).

To close it, use **Configurações → Encerrar o estúdio** or the Start menu entry **Encerrar o
VideoEditor**. Your cuts stay in `%LOCALAPPDATA%\VideoEditor`, also after uninstalling.

> **"Windows protected your PC"?** The installer is not code-signed yet, so SmartScreen warns
> the first time. Click **More info → Run anyway**. The `.exe` is built by GitHub Actions
> from this repository ([workflow](.github/workflows/release-windows.yml)).

---

## 🚀 Quick start (from source)

**You need:** Python 3.11+, [FFmpeg](https://ffmpeg.org/download.html) in your PATH, and
about 2 GB free for the speech model. An NVIDIA GPU is optional but much faster.

```bash
git clone https://github.com/otavioxfran/VideoEditor.git
cd VideoEditor
pip install -r requirements.txt

# Download the speech model once (~1.5 GB)
python cli.py download-model --model large-v3-turbo

# Open the Studio (it lists ./videos by default; you can pick any file or folder in it)
python cli.py studio
```

The Studio opens at <http://127.0.0.1:8765>. On the first run it checks FFmpeg, your
graphics card and the speech model, and offers to download the model with a progress bar
(without an NVIDIA card it picks a lighter model). Click **Novo corte → Escolher vídeo no
computador…**, pick any recording, then review the decisions and export.

On Windows you can also double-click `start-studio.cmd`. The folder listed in the Studio
can be changed in **Configurações → Pasta de vídeos**. When installed in a read-only
program folder, cuts and settings go to `%LOCALAPPDATA%\VideoEditor`;
`VIDEOEDITOR_DATA_DIR` overrides it.

### Docker

```bash
mkdir -p videos jobs        # put your recordings in ./videos
docker compose up -d        # then open http://localhost:8765
```

The image runs on the CPU, so transcription is slow on long videos. It is a good way to try
the tool; for daily use, run it locally.

### Command line

```bash
python cli.py process "./videos/my_recording.mp4" --automatic --render-now
python cli.py report JOB_ID      # naturalness metrics of the current cut
```

---

## 🇧🇷 Como usar (pt-BR)

**No Windows, sem instalar mais nada:**

1. Baixe o **`VideoEditor-Setup-x.y.z.exe`** na página da
   [última versão](https://github.com/otavioxfran/VideoEditor/releases/latest).
2. Abra o arquivo e siga o instalador (não pede senha de administrador). Se tiver placa
   NVIDIA, deixe a opção **Completa**.
   - Se aparecer **"O Windows protegeu o computador"**, clique em **Mais informações →
     Executar assim mesmo**. O aviso aparece porque o instalador ainda não tem assinatura
     digital.
3. Abra o **VideoEditor** pelo menu Iniciar. O navegador abre o Studio.
4. Na primeira vez, clique em **Baixar** para trazer o modelo de transcrição (~1,5 GB, uma
   vez só).
5. Clique em **Novo corte → Escolher vídeo no computador…**, revise as poucas decisões que
   aparecerem e clique em **Exportar MP4 + SRT**.
6. Para fechar: **Configurações → Encerrar o estúdio** (ou **Encerrar o VideoEditor** no menu
   Iniciar).

**Pelo código-fonte** (Windows, Linux ou macOS): instale o
[Python 3.11+](https://www.python.org/downloads/) e o [FFmpeg](https://ffmpeg.org/download.html),
baixe este projeto, rode `pip install -r requirements.txt` e abra com `start-studio.cmd`
(Windows) ou `python cli.py studio`.

Quer que a lista mostre outra pasta? **Configurações → Pasta de vídeos → Trocar pasta…**.
As opções avançadas (modelo, edição experimental, briefing) ficam escondidas até você ligar
**Configurações → Interface → Mostrar opções avançadas**.

Quer que a assistência editorial conheça o seu estilo? Copie `PERSONA.example.md` para
`PERSONA.md` e escreva sobre o seu canal. Esse arquivo fica só no seu computador.

### Acabamento

O sistema cuida do corte, da transcrição e do som; o acabamento visual (imagens, cards,
textos, takes que o sistema não pega) é feito à mão no CapCut. O `acabar` entrega:

- o MP4 cortado, com a voz masterizada para o YouTube (−14 LUFS, perfil natural);
- um whoosh baixinho nas trocas de cena (para usar o seu, ponha `whoosh.wav` em
  `config/sounds.local/`);
- o SRT com os tempos certos e os capítulos.

Linha de comando: `python cli.py finish audio --help` e `python cli.py finish whoosh --help`.

### Reels verticais

```bash
python cli.py reels meu-spec.json --out pasta-de-saida
```

O SPEC é um JSON com a gravação, os trechos e as cenas; comece por
[`examples/reels-spec.example.json`](examples/reels-spec.example.json) e veja todos os
recursos em [`docs/reels.md`](docs/reels.md). As músicas são por sua conta: o projeto não traz
nenhuma, e você precisa ter o direito de usar as que colocar.

---

## 🛠️ How it works

```mermaid
flowchart LR
    A["Raw video (MP4/MOV/MKV)"] --> B["Acoustic analysis"]
    A --> C["Local Whisper transcription"]
    A --> V["Visual presence (empty chair)"]
    B & C & V --> D["Cut policy: silence, stumbles, repeated takes"]
    D --> E["Virtual timeline + review queue"]
    E --> F["Studio (browser)"]
    E --> G["FFmpeg renderer"]
    G --> H["MP4 + SRT + markers"]
```

The interface follows [`ui/DESIGN.md`](ui/DESIGN.md).

## 🧪 Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

## 🗺️ Roadmap

- Code-signed installer (no SmartScreen warning) and a macOS package.
- Transcription language selector and an English interface.
- Reels and finishing inside the Studio, not only on the command line.

## 🤝 Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[code of conduct](CODE_OF_CONDUCT.md). Security issues: see [SECURITY.md](SECURITY.md).

## 📄 License

[MIT](LICENSE). Third-party components and their licenses are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
