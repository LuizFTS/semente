<div align="center">

<img src="desktop/build/appicon.png" width="96" alt="Semente">

# Semente

**Turn sermons and long videos into vertical Shorts with animated subtitles, smart framing, and AI.**

**English** · [Português (BR)](README.md)

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square)
![Go + Wails v2](https://img.shields.io/badge/Desktop-Wails%20v2%20%2B%20Go-00ADD8?style=flat-square)
![Angular 22](https://img.shields.io/badge/Frontend-Angular%2022-DD0031?style=flat-square)
![FFmpeg + libass](https://img.shields.io/badge/Render-FFmpeg%20%2B%20libass-007808?style=flat-square)
![License: MIT](https://img.shields.io/badge/License-MIT-E5A93C?style=flat-square)

</div>

---

## Overview

**Semente** is an open-source desktop and CLI tool designed to turn church services, sermons, Bible studies, and long-form videos into ready-to-publish **vertical Shorts / Reels / TikToks (9:16)**.

It pairs a modern **Wails (Go) + Angular 22** desktop interface with a GPU-accelerated **Python + FFmpeg/libass** engine focused on editorial polish, smooth endings, word-by-word animated subtitles, and reliable speaker tracking.

---

## Key Features

### Input and Time-Range Slicing
- **YouTube or local files:** supports any URL handled by `yt-dlp` as well as local videos (`.mp4`, `.mkv`, `.mov`, `.avi`, `.webm`).
- **Optional message time range:** for 2-hour services, set start and end times (`hh:mm:ss` masked input, e.g. `00:45:00` to `01:35:00`) so only the sermon audio is transcribed and analyzed. Output timestamps remain aligned with the original video.

### Transcription and Inline Editing
- **3 supported engines:** `faster-whisper` (recommended default), `openai-whisper`, or a `whisper.cpp` server (`WHISPER_API_URL`).
- **CPU and music-friendly tuning:** auto-detects CUDA/CPU, uses up to 12 CPU threads, and sets `beam_size=1` with `condition_on_previous_text=False` on CPU to avoid stalls on worship/background music.
- **Stage-by-stage progress:** reports model load, audio extraction, VAD speech detection, percentage, elapsed time, and live text snippets, with real cancellation support.
- **Inline transcript editor:** fix spelling or add missing words directly in the **Transcript** tab, with a toggle to show only segments inside the selected clip.
  - Same word count: preserves exact original word timestamps (zero timing drift).
  - Words added or removed: proportionally redistributes word timings inside the segment.
  - Edits persist in memory, in the `.txt` output, and in the local cache.

### AI Clip Selection
- **Sermon-aware prompt:** prioritizes complete thoughts (strong opening hook and clear conclusion), theological/contextual fidelity, clean sentence-ending boundaries, and uplifting metadata (title, reason, description, and hashtags).
- **Supported backends:** **Google Gemini** (`gemini-2.5-flash` with a 120s HTTP timeout) or any **OpenAI-compatible** endpoint (Ollama, LM Studio, llama.cpp).
- **Resilience:** chunks long transcripts with overlap, validates JSON responses, and retries automatically on invalid outputs.
- **Manual mode:** pick start and end times directly without calling the LLM.

### Fast Rendering (FFmpeg + libass + GPU)
- **Direct FFmpeg + `libass` pipeline:** replaces MoviePy's Python frame loop (kept as an optional fallback) with native C filters.
- **Automatic H.264 GPU encoder detection:** probes `h264_nvenc` (NVIDIA), `h264_qsv` (Intel QuickSync), and `h264_amf` (AMD), falling back cleanly to `libx264`.
- **Real progress and cancellation:** reads `-progress pipe:1` in real time.

### Multi-Signal Smart Framing
Horizontal speaker tracking using OpenCV 4:
1. **Frontal face** (`haarcascade_frontalface_default`).
2. **Profile face** (left and horizontally mirrored right).
3. **Full standing person** (`HOGDescriptor` — keeps framing steady when looking down at a Bible or in wider shots).
4. **Horizontal motion fallback** (`absdiff` — handles static-camera stage shots against bright walls).

Includes 3-sample median outlier rejection, zero-lag centered smoothing, and `setpts=PTS-STARTPTS` before cropping to keep frame expressions synced.

### Editorial Polish and Color Grading
- **Automatic word/punctuation boundary snapping:** avoids cutting mid-word and extends to nearby sentence endings.
- **Breathing room and smooth fades:** configurable `pad_start`, `pad_end`, `audio_fade_in`, `audio_fade_out`, and `video_fade_out` remove abrupt endings.
- **Subtle dynamic zoom:** optional gentle zoom-in (`1.0x -> 1.06x`) across the clip.
- **Optional progress bar:** thin bottom progress bar using the subtitle highlight color.
- **Color grading and sharpness (applied before subtitles):**
  - Presets: `none` (Original), `clean` (default natural studio), `warm` (cinematic warmth), `crisp` (extra sharpness), `soft_light` (highlight recovery for bright walls/LEDs), and `custom`.
  - FFmpeg filter chain: `hqdn3d` (light denoise), `curves` (highlight roll-off), `eq` (brightness, contrast, saturation, gamma), `colorbalance` (warmth), and `unsharp` (luma sharpening).
  - Running color filters prior to `libass` keeps caption colors pure and sharp.

### Animated Subtitles
- Word-by-word `.ass` subtitles (`libass`) with **pop/scale animation**, soft drop shadow, custom fonts (bundled `Anton` by default), and optional active-word **highlight pill** with automatic contrast.
- **Live 9:16 preview** in **Settings**, cycling words and reflecting colors, position, size, progress bar, and image adjustments immediately.

### Unified 2-Day Disk Cache
- Downloaded videos, transcripts, and AI clip proposals are cached in `~/.cache/miscoshorts/` (override with `SEMENTE_CACHE_DIR` or `MISCOSHORTS_CACHE_DIR`) with a default **2-day TTL** (`CACHE_TTL_DAYS`) and automatic expiry cleanup.
- If a network or API call fails, retrying immediately reuses the cached video and transcript.

---

## Architecture

```mermaid
flowchart LR
    UI["Semente Desktop<br/>Wails v2 (Go) + Angular 22"] <-->|"NDJSON (stdin/stdout)"| BR["semente/interfaces/bridge.py"]
    BR --> PY["Python Engine<br/>core / media / ai"]
    PY --> FF["FFmpeg + libass + GPU<br/>semente/render/"]
    FF --> OUT["output/*.mp4 + *.json"]
```

---

## Project Layout

```text
.
├── pyproject.toml
├── requirements.txt
├── README.md
├── README.en.md
├── output/                          # Generated videos and metadata (gitignored)
├── docs/
├── scripts/                         # Legacy launchers (maker.py, gui.py, cutvideo.py)
├── tests/                           # Unit and render tests
├── semente/                         # Python engine
│   ├── __init__.py
│   ├── __main__.py
│   ├── core/
│   │   ├── config.py                # Settings, SubtitleStyle, VideoGrade, .env
│   │   ├── cache.py                 # TTL cache helpers
│   │   └── timeparse.py             # Time parsing and formatting
│   ├── media/
│   │   ├── download.py              # yt-dlp + video cache
│   │   ├── transcribe.py            # faster-whisper, openai-whisper, whisper-server
│   │   ├── srt.py                   # SRT parser
│   │   └── smartcrop.py             # Track smoothing and face helpers
│   ├── ai/
│   │   ├── llm.py                   # Sermon prompt, Gemini/OpenAI backends, cache
│   │   └── clips.py                 # Clip parsing, validation, ranking
│   ├── render/
│   │   ├── ffmpeg_render.py         # Primary FFmpeg + GPU + tracking renderer
│   │   ├── ass.py                   # Animated .ass subtitle generator
│   │   ├── color_grade.py           # Presets and color/lighting/sharpness filters
│   │   ├── captions.py              # Caption grouping and word-synced editing
│   │   ├── subtitles.py             # Pillow captions (MoviePy fallback)
│   │   └── moviepy_render.py        # Legacy MoviePy fallback
│   ├── interfaces/
│   │   ├── bridge.py                # NDJSON bridge for Wails/Go
│   │   ├── cli.py                   # Command-line interface
│   │   └── tk_gui.py                # Legacy Tkinter GUI
│   └── assets/fonts/                # Bundled Anton font (SIL OFL)
└── desktop/                         # Wails desktop app (Go + Angular 22)
    ├── main.go                      # Frameless window and embedded assets
    ├── app.go                       # Go bindings and native file dialogs
    ├── bridge.go                    # Python bridge process manager
    ├── wails.json
    ├── build/                       # Icons (appicon.png, icon.ico) and binaries
    └── frontend/src/app/
        ├── core/                    # Models, BridgeService, utilities
        ├── shared/components/       # icon, titlebar, toggle, slider, stepper, time-input, toast, progress-dock
        └── features/                # studio, proposals, transcript, settings
```

---

## Prerequisites

### Python Engine / CLI
- **Python 3.10+**
- **FFmpeg** and **ffprobe** on your `PATH` (full build with `libass` / `ass` filter recommended)
- A **Google Gemini API key** (`GEMINI_API_KEY`) or an OpenAI-compatible local LLM server (Ollama, LM Studio, llama.cpp)

### Additional for Building the Desktop App (Wails + Angular)
- **Go 1.23+**
- **Node.js 20+** and `npm`
- **Wails CLI v2:**
  ```powershell
  go install github.com/wailsapp/wails/v2/cmd/wails@latest
  ```
- On Windows, WebView2 is preinstalled on Windows 10/11.

---

## Installation

### 1. Python Engine

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[all]"
```

Optional extras defined in `pyproject.toml`:
- `faster`: installs `faster-whisper` (recommended for CPU).
- `smartcrop`: installs `opencv-python-headless` (multi-signal speaker tracking).
- `all`: installs both.
- `dev`: installs `pytest` and `ruff`.

### 2. Environment File (`.env`)

Create a `.env` file in the repository root:

```env
CEREBRO_BACKEND=gemini
GEMINI_API_KEY=your_api_key_here
GEMINI_MODEL=gemini-2.5-flash

WHISPER_ENGINE=faster-whisper
WHISPER_MODEL=small
WHISPER_LANGUAGE=pt

CROP_MODE=auto
RENDER_ENGINE=ffmpeg
VIDEO_ENCODER=auto
VIDEO_GRADE_PRESET=clean
CACHE_TTL_DAYS=2
```

### 3. Build the Desktop Executable (`semente.exe`)

```powershell
cd desktop/frontend
npm install
npm run build

cd ..
wails build -s -m
```

The executable is built at `desktop/build/bin/semente.exe`.

---

## Usage

### Desktop App (Wails + Angular)

```powershell
.\desktop\build\bin\semente.exe
```

Or in development mode with hot reload:

```powershell
cd desktop
wails dev
```

Recommended workflow:
1. In **Estúdio**, paste a YouTube URL or pick a local video file.
2. For long services, enable **Período da mensagem** and set start/end times (`hh:mm:ss`).
3. Click **Transcrever e analisar**.
4. Review proposals, scores, and timestamps in **Propostas**.
5. Optionally open **Transcrição**, toggle **Apenas trecho selecionado**, fix spelling or add missing words, and click **Salvar correções**.
6. In **Configurações**, tune subtitles, polish settings, and **Cor, iluminação e definição** using the live 9:16 preview.
7. Click **Renderizar**. Exported `.mp4` and `.json` metadata files are saved to `output/`.

### Command Line (CLI)

```powershell
semente "https://www.youtube.com/watch?v=VIDEO_ID"
semente video.mp4 --range-start 45:00 --range-end 1:35:00 -n 4
semente video.mp4 --start 12:00 --end 13:05 --grade soft_light
semente video.mp4 --whisper-model small --lang pt --encoder auto -y
semente --help
```

### Legacy Tkinter GUI

```powershell
semente-gui
# or
python scripts/gui.py
```

---

## Environment Variables

### AI (LLM)
| Variable | Default | Description |
|---|---|---|
| `CEREBRO_BACKEND` | `gemini` | `gemini` or `openai` (Ollama, LM Studio, llama.cpp) |
| `GEMINI_API_KEY` | - | Gemini API key (`GOOGLE_API_KEY` is also accepted) |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model |
| `OPENAI_BASE_URL` | `http://localhost:11434/v1` | OpenAI-compatible base URL |
| `OPENAI_MODEL` | `qwen3:30b` | Model name exposed by your server |
| `OPENAI_API_KEY` | `none` | API key if required by the server |
| `MAX_TRANSCRIPT_CHARS` | `400000` (Gemini) / `10000` (OpenAI) | Max characters per chunk |

### Transcription and Cache
| Variable | Default | Description |
|---|---|---|
| `WHISPER_ENGINE` | `openai-whisper` | `faster-whisper` or `openai-whisper` |
| `WHISPER_MODEL` | `base` | `tiny`, `base`, `small`, `medium`, `large-v3`, `turbo` |
| `WHISPER_LANGUAGE` | auto | Spoken language (e.g. `pt`, `en`) |
| `USE_WHISPER_API` | `false` | Use a `whisper.cpp` server |
| `WHISPER_API_URL` | `http://localhost:9191/inference` | `whisper-server` endpoint |
| `SEMENTE_CACHE_DIR` | `~/.cache/miscoshorts` | Cache directory (`MISCOSHORTS_CACHE_DIR` fallback) |
| `CACHE_TTL_DAYS` | `2` | TTL in days for video, transcript, and AI caches |

### Rendering, Polish, and Color Grading
| Variable | Default | Description |
|---|---|---|
| `RENDER_ENGINE` | `ffmpeg` | `ffmpeg` (`libass`, recommended) or `moviepy` |
| `VIDEO_ENCODER` | `auto` | `auto`, `h264_nvenc`, `h264_qsv`, `h264_amf`, `libx264` |
| `CROP_MODE` | `auto` | `auto`, `smart`, or `center` |
| `SNAP_TO_WORDS` | `true` | Snap clip bounds to words and sentence endings |
| `CLIP_PAD_START` / `CLIP_PAD_END` | `0.15` / `0.45` | Breathing room in seconds before/after speech |
| `AUDIO_FADE_IN` / `AUDIO_FADE_OUT` | `0.08` / `0.45` | Audio fades in seconds |
| `VIDEO_FADE_OUT` | `0.35` | Video fade-out in seconds |
| `DYNAMIC_ZOOM` | `true` | Subtle continuous zoom (`1.0x -> 1.06x`) |
| `VIDEO_PROGRESS_BAR` | `false` | Thin progress bar at the bottom edge |
| `VIDEO_GRADE_PRESET` | `clean` | `none`, `clean`, `warm`, `crisp`, `soft_light`, `custom` |
| `VIDEO_BRIGHTNESS` / `VIDEO_CONTRAST` | `0.0` / `1.05` | Brightness and contrast |
| `VIDEO_SATURATION` / `VIDEO_GAMMA` | `0.96` / `1.04` | Saturation and shadow/midtone lift |
| `VIDEO_SHARPNESS` / `VIDEO_WARMTH` | `0.45` / `0.0` | Sharpness and warm/cool balance |
| `VIDEO_DENOISE` | `true` | Light denoise before sharpening |
| `VIDEO_PROTECT_HIGHLIGHTS` | `true` | Soft highlight roll-off curve |

### Subtitles
| Variable | Default | Description |
|---|---|---|
| `SUBTITLE_FONT` | bundled Anton | Font name or `.ttf`/`.otf` path |
| `SUBTITLE_WORDS` | `3` | Words displayed per caption block |
| `SUBTITLE_SIZE` | `0.06` | Font size relative to video height |
| `SUBTITLE_POSITION` | `0.68` | Vertical position (`0` top, `1` bottom) |
| `SUBTITLE_COLOR` / `SUBTITLE_HIGHLIGHT` | `white` / `#FFD400` | Base and active-word colors |
| `SUBTITLE_STROKE_COLOR` | `black` | Outline color |
| `SUBTITLE_UPPERCASE` | `true` | Uppercase captions |
| `SUBTITLE_ANIMATE` | `true` | Pop/scale animation on the active word |
| `SUBTITLE_SHADOW` | `true` | Soft drop shadow |
| `SUBTITLE_PILL` | `false` | Rounded highlight badge behind the active word |

---

## Output Files

By default, every run saves into `output/`:
- `<name>.mp4` (or `<name>_1.mp4`, `<name>_2.mp4`...) — vertical Short ready to upload.
- `<name>.json` — title, description, hashtags, reason, score, and timestamps.
- `transcripcion_completa.txt` — source URL/path and full transcript (kept updated after inline edits).

---

## Troubleshooting

- **FFmpeg / missing `ass` filter:** install a full FFmpeg build (e.g. Gyan.FFmpeg full build on Windows) compiled with `libass` and verify with `ffmpeg -filters`.
- **Slow transcription on CPU:** switch `WHISPER_MODEL` to `small` (or `tiny`/`base`) and set `WHISPER_LANGUAGE=pt`.
- **Gemini API timeout:** requests time out cleanly after 120s instead of hanging forever. Re-run **Transcrever e analisar** to reuse the 2-day video and transcript cache immediately.
- **Old Wails taskbar icon on Windows:** close any previously running `*-dev.exe` binary and launch `desktop/build/bin/semente.exe` (or restart `wails dev`).

---

## Credits and License

The core engine evolved from the open-source [miscoshorts-ai](https://github.com/JoaquinRuiz/miscoshorts-ai) project by **Joaquín Ruiz**.

Licensed under the MIT License. The bundled Anton font is licensed under the [SIL Open Font License](semente/assets/fonts/OFL.txt).
