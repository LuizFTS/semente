<div align="center">

<img src="desktop/build/appicon.png" width="96" alt="Semente">

# Semente

**Turn sermons and long videos into vertical Shorts, with a faithful preview and editing before you render.**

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

The flow has four steps: **download → transcribe → pick clips → check and render**. The **Edição** (editing) tab already shows each clip the way it will come out. If it looks good, one click renders it; if not, you fix only what needs fixing.

Clips can be picked by a **local AI**, by an **external AI** (Google Gemini, OpenAI or Anthropic), or with **no AI at all**.

The interface is in Brazilian Portuguese, so this guide keeps the names shown on screen.

---

## Key Features

### Input and Time-Range Slicing
- **YouTube or local files:** supports any URL handled by `yt-dlp` as well as local videos (`.mp4`, `.mkv`, `.mov`, `.avi`, `.webm`). If YouTube refuses the download (error 403, for example), the app tries up to 4 different ways, warns if quality drops below 720p, and stops immediately with an explanation if the video is private or removed.
- **Optional message time range:** for 2-hour services, set start and end times (`hh:mm:ss` masked input, e.g. `00:45:00` to `01:35:00`) so only the sermon audio is transcribed and analyzed. Output timestamps remain aligned with the original video.

### Transcription and Inline Editing
- **3 supported engines:** `faster-whisper` (recommended default), `openai-whisper`, or a `whisper.cpp` server (`WHISPER_API_URL`).
- **CPU and music-friendly tuning:** auto-detects CUDA/CPU, uses up to 12 CPU threads, and sets `beam_size=1` with `condition_on_previous_text=False` on CPU to avoid stalls on worship/background music.
- **Stage-by-stage progress:** reports model load, audio extraction, VAD speech detection, percentage, elapsed time, and live text snippets, with real cancellation support.
- **Inline transcript editor:** fix spelling or add missing words directly in the **Transcrição** (transcript) tab, with a toggle to show only segments inside the selected clip.
  - Same word count: preserves exact original word timestamps (zero timing drift).
  - Words added or removed: proportionally redistributes word timings inside the segment.
  - Edits are saved automatically in the project and in the `.txt` output.

### Clip Selection
- **The whole message is graded:** the AI separates every passage with a complete idea, then grades each one from 0 to 10 on hook, completeness, message, impact, and clarity. The app computes the average, with more weight on hook and completeness.
- **Automatic quantity:** every passage that averages at least the minimum score (8.5, adjustable in Origem) with no criterion below 7 becomes a proposal. The rest stay under **Outros trechos avaliados** (other graded passages) with their grades and can be added with one click.
- **Local or remote AI:** any **OpenAI-compatible** server (Ollama, LM Studio, llama.cpp), or the **Google Gemini**, **OpenAI** and **Anthropic** APIs.
- **No AI:** an offline picker separates and grades passages without using the network, on hook, completeness, message, and clarity (impact requires understanding the text). It also takes over when the AI fails, without losing the transcript.
- **Resilience:** long transcripts are split into overlapping chunks with per-chunk progress, JSON responses are validated and retried on error, truncated responses are requested again with more room, and cancelling stops generation immediately. If the AI gets the duration wrong, the clip's end moves to the most suitable complete sentence.
- **Manual mode:** pick start and end times directly, or create a clip from a sentence in the transcript.

### Editing Studio
- **Faithful preview:** framing, zoom, captions, color, and fades are shown live. Captions are drawn by the same library used in the final video (`libass`).
- **Edges and segments:** drag the start and end, remove a piece from the middle, or restore what was removed.
- **Pause removal:** shortens long silences in one click by measuring the audio (no AI).
- **Captions:** fix words, or move, split, merge, and hide blocks.
- **Framing:** drag the frame over the video where the automatic framing got it wrong. Your corrections are kept when the automatic framing runs again.
- **Speaker out of frame warning**, with a button to remove that segment.
- **Millisecond precision:** zoom the timeline with `Ctrl` + mouse wheel, drag the edges of a removed part, or click it to type exact times. In the final video, sound is cut at the chosen millisecond and the picture at the nearest frame.
- **Pause length:** the button next to **Remover pausas** (remove pauses) sets, in milliseconds, how long a silence must be to be removed and how much of it stays.
- **Pauses in several clips at once:** **Pausas dos N marcados** removes long silences from every selected clip.
- **Per clip:** caption style, color, volume and loudness normalization (on by default), title, description, and comma-separated hashtags, up to 500 characters.
- **Quadro exato** (exact frame) renders the current frame with FFmpeg, and **Prova** (proof) renders a light version of the whole clip.
- **Undo and redo**, with everything saved automatically.

### Translation and Dubbing
- **Videos in another language:** in the **Idioma** (language) tab of the editor, each clip can have translated captions, a dubbed voice, or both. Target languages: Portuguese, Spanish, English, French, Italian, and German.
- **Review before rendering:** every sentence is shown next to its original. Changing a text redoes only that sentence's voice, and text you wrote is never rewritten.
- **Voice in step with the speech:** each dubbed sentence starts with the original one. If it is too long, the AI shortens the text and the voice speeds up to 1.3x at most. If it still doesn't fit, the app says so and that clip is not rendered.
- **Original sound** muted or kept low behind the dub.
- **Two voice engines:** Gemini TTS or a local server compatible with OpenAI's `POST /v1/audio/speech`.
- **Title, description, and hashtags** are translated too.

### Projects
- Every analysis starts by creating a project: a folder in `~/.semente/projects/` with the whole video, the transcript, the suggested clips, and your edits in JSON. Everything is saved automatically.
- **Queue:** add more videos while one is being transcribed. One video is downloaded at a time, in parallel with the transcription, and you can keep editing and rendering. Finished ones join the list without interrupting you.
- **Name:** the pencil next to a project renames it. Leaving it blank brings the video title back.
- **Resume:** if the analysis stops halfway, **Continuar** (continue) picks up where it stopped.
- **Export and import:** **Exportar** creates a `.semente` file with the whole project, video included. **Importar projeto** opens it on another computer. API keys are not included.
- **Local files:** the video is **moved** into the project folder. Deleting the project returns it to its original folder.
- Projects never expire: they stay on the computer until you delete them, and the list shows how much space each one takes.
- Changes made in **Configurações** (settings) are stored in `~/.semente/settings.json` and take precedence over `.env`.

### Publish to YouTube
- **All at once:** every rendered clip shows up in the **Publicar** (publish) tab with its title, description, and hashtags. Set the dates, review, and send them all with one click. They stay private on YouTube until their scheduled time.
- **Dates in bulk:** pick a start date, weekdays, and times, and the app spreads the selected videos over the free slots. Each date can still be changed by hand.
- **Disclosures:** paid promotion, made for kids, and AI-generated content. Dubbed clips require you to choose the AI one.
- **Uploads that continue:** if the connection drops or the app closes, the upload resumes where it stopped, without duplicating the video.
- **Drive folder (optional):** with Google Drive for desktop, each video is copied to `year/month/day` of its publication date.
- **Connection:** done once per channel, with free Google Cloud credentials. The steps are in the tab itself. Keys are stored in `~/.semente/publish/`, encrypted by Windows.
- **Limits:** the API allows 100 uploads per day per Google Cloud project, and YouTube has its own limit per channel. The queue pauses when either is reached.

### Fast Rendering (FFmpeg + libass + GPU)
- **Direct FFmpeg + `libass` pipeline:** replaces MoviePy's Python frame loop (kept as an optional fallback) with native C filters.
- **Automatic H.264 GPU encoder detection:** probes `h264_nvenc` (NVIDIA), `h264_qsv` (Intel QuickSync), and `h264_amf` (AMD), falling back cleanly to `libx264`.
- **Real progress and cancellation:** reads `-progress pipe:1` in real time.

### Smart Framing
Horizontal speaker tracking with OpenCV, in this order:
1. **Face:** YuNet neural detector, bundled with the project.
2. **Full standing person** (`HOGDescriptor`): keeps framing steady when the speaker looks down at a Bible or in wider shots.
3. **Horizontal motion** (`absdiff`): handles static-camera stage shots against bright walls.

If YuNet cannot be loaded, the Haar classifiers (frontal and profile face) take over. Tracking rejects outliers with a median filter and smooths movement without lag.

### Editorial Polish and Color Grading
- **Automatic word/punctuation boundary snapping:** avoids cutting mid-word and extends to nearby sentence endings.
- **Breathing room and smooth fades:** configurable `pad_start`, `pad_end`, `audio_fade_in`, `audio_fade_out`, and `video_fade_out` remove abrupt endings.
- **Subtle dynamic zoom:** optional gentle zoom-in (`1.0x -> 1.06x`) across the clip.
- **Optional progress bar:** thin bottom progress bar using the subtitle highlight color.
- **Color grading and sharpness (applied before subtitles):**
  - Presets: `none` (Original), `clean` (default natural studio), `warm` (cinematic warmth), `crisp` (extra sharpness), `soft_light` (highlight recovery for bright walls/LEDs), and `custom`.
  - FFmpeg filter chain: `hqdn3d` (light denoise), `curves` (highlight roll-off), `eq` (brightness, contrast, gamma), `hue` (saturation), `colorbalance` (warmth), and `unsharp` (luma sharpening).
  - Running color filters prior to `libass` keeps caption colors pure and sharp.

### Animated Subtitles
- Word-by-word `.ass` subtitles (`libass`) with **pop/scale animation**, soft drop shadow, custom fonts (bundled `Anton` by default), and optional active-word **highlight pill** with automatic contrast.
- **Live 9:16 preview** in **Configurações**, cycling words and reflecting colors, position, size, progress bar, and image adjustments immediately.

- **In sync with the voice:** word times are adjusted to the sound, and a new block starts at every pause, every 1.5 s, or when the text does not fit on one line. The configured word count is the maximum per block.

### Command-Line Cache (2 Days)
- In the app, everything lives in the project. On the command line, downloaded videos, transcripts, and AI clip proposals are cached in `~/.cache/miscoshorts/` (override with `SEMENTE_CACHE_DIR` or `MISCOSHORTS_CACHE_DIR`). The default lifetime is **2 days** (`CACHE_TTL_DAYS`), with automatic cleanup of expired files. Videos used by saved projects are kept.
- If a network or AI call fails, retrying reuses the cached video and transcript.

---

## Architecture

```mermaid
flowchart LR
    UI["Semente Desktop<br/>Wails v2 (Go) + Angular 22"] <-->|"NDJSON (stdin/stdout)"| BR["engine/interfaces/bridge.py"]
    BR --> AN["Analysis<br/>download, transcription, clip selection"]
    AN --> PL["Edit plan<br/>engine/edit/"]
    UI <-->|"your corrections"| PL
    PL --> FF["FFmpeg + libass + GPU<br/>engine/render/"]
    FF --> OUT["output/*.mp4 + *.json"]
```

The **edit plan** is a JSON document with everything that defines a clip: segments, framing, captions, color, and audio. The analysis fills it in, you correct it in the studio, and the renderer only executes it. All times refer to the source video, so moving a clip's start never shifts captions or framing. The app and the CLI share the same path.

---

## Project Layout

```text
.
├── pyproject.toml
├── requirements.txt
├── .env.example
├── output/                          # Generated videos and metadata (gitignored)
├── docs/ROADMAP.md                  # In Portuguese
├── installer/                       # Windows installer (build.py, semente.iss)
├── scripts/                         # Legacy launchers (maker.py, gui.py, cutvideo.py)
├── tests/                           # Engine tests
├── engine/                          # Python engine
│   ├── core/
│   │   ├── config.py                # Settings, SubtitleStyle, VideoGrade, .env
│   │   ├── languages.py             # Translation languages
│   │   ├── user_settings.py         # Settings changed in the app
│   │   ├── projects.py              # Projects saved on disk
│   │   ├── package.py               # Project export and import (.semente)
│   │   ├── cache.py                 # Cache with expiry
│   │   └── timeparse.py             # Time parsing and formatting
│   ├── media/
│   │   ├── download.py              # yt-dlp + video cache
│   │   ├── probe.py                 # Video dimensions, fps, and duration
│   │   ├── transcribe.py            # faster-whisper, openai-whisper, whisper-server
│   │   ├── align.py                 # Adjusts word times to the sound
│   │   ├── framing.py               # Automatic framing and warnings
│   │   ├── smartcrop.py             # Detection and smoothing
│   │   ├── waveform.py              # Waveform and silences
│   │   ├── tts.py                   # Voices: local server and Gemini
│   │   ├── dub.py                   # Sentence audio and the dub track
│   │   └── srt.py                   # SRT parser
│   ├── ai/
│   │   ├── llm.py                   # Sermon prompt, Gemini/OpenAI/Anthropic backends, cache
│   │   ├── translate.py             # Translates and shortens sentences
│   │   ├── heuristic.py             # Clip selection without AI
│   │   └── clips.py                 # Parsing, validation, ranking
│   ├── edit/
│   │   ├── plan.py                  # Edit plan
│   │   ├── sentences.py             # Sentences of a clip
│   │   ├── dubbing.py               # Fits voices in time, translated captions
│   │   ├── localize.py              # Translates and dubs whatever a clip is missing
│   │   └── planner.py               # Proposal → plan (edges, captions, framing)
│   ├── render/
│   │   ├── ffmpeg_render.py         # Plan renderer, exact frame, and proof
│   │   ├── ass.py                   # Animated .ass subtitles
│   │   ├── color_grade.py           # Color, light, and sharpness presets and filters
│   │   ├── captions.py              # Caption grouping and word-synced editing
│   │   ├── subtitles.py             # Pillow captions (MoviePy fallback)
│   │   └── moviepy_render.py        # Legacy MoviePy fallback
│   ├── publish/
│   │   ├── publisher.py             # Video list and upload queue
│   │   ├── youtube.py               # Channel connection and resumable upload
│   │   ├── archive.py               # Copy to year/month/day
│   │   └── vault.py                 # Encrypted keys
│   ├── interfaces/
│   │   ├── analysis_queue.py        # Queue of analyses
│   │   ├── bridge.py                # NDJSON bridge for Wails/Go
│   │   ├── cli.py                   # Command-line interface
│   │   └── tk_gui.py                # Legacy Tkinter GUI
│   └── assets/                      # Anton font and YuNet model
└── desktop/                         # Wails desktop app (Go + Angular 22)
    ├── main.go                      # Window and embedded frontend
    ├── app.go                       # Go bindings, native dialogs, and media server
    ├── bridge.go                    # Python process manager
    ├── updater.go                   # Automatic updates
    ├── build/                       # Icons and binaries
    └── frontend/src/app/
        ├── core/                    # Models, BridgeService, utilities
        ├── shared/components/       # Reused components
        └── features/                # source, proposals, editor, transcript, settings
```

---

## Install the App (Windows)

1. Download `Semente-Instalador-X.exe` from the [releases](https://github.com/LuizFTS/semente/releases/latest) page.
2. Run it and follow the steps. It needs no administrator rights and brings Python, FFmpeg, and everything else.

The installer is not digitally signed, so Windows may show "Windows protected your PC". Click **More info → Run anyway**.

- **Updates:** when it opens, the app looks for a new version, downloads it in the background, and shows a notice with a **Reiniciar e atualizar** (restart and update) button. Nothing is installed until you click.
- **Finished videos:** go to `Videos\Semente`, which can be changed in **Origem**.
- **First transcription:** downloads the Whisper model, so it takes longer.
- **Settings:** everything is done inside the app. The `.env` file described below is only for running from source.

The next sections are for running or changing the project from source.

---

## Prerequisites

### Python Engine / CLI
- **Python 3.10+**
- **FFmpeg** and **ffprobe** on your `PATH` (full build with `libass` / `ass` filter recommended)
- **[Deno](https://deno.com)** on your `PATH`, used by `yt-dlp` to download from YouTube
- Optional: a local AI server compatible with the OpenAI API (Ollama, LM Studio, llama.cpp) or a **Google Gemini**, **OpenAI** or **Anthropic** API key. With none of them, use the no-AI mode.

### Additional for Building the Desktop App (Wails + Angular)
- **Go 1.26+**
- **Node.js 22.22.3+, 24.15+ or 26+** and `npm`
- **Wails CLI v2:**
  ```powershell
  go install github.com/wailsapp/wails/v2/cmd/wails@latest
  ```
- On Windows, WebView2 is preinstalled on Windows 10/11.

---

## Installation from Source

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

Copy the example and fill in only what you need:

```powershell
copy .env.example .env
```

The AI can also be configured later, inside the app.

### 3. Build the Desktop Executable (`semente.exe`)

```powershell
cd desktop
wails build
```

The executable is built at `desktop/build/bin/semente.exe`. It uses the engine and the `.venv` in this folder, so it does not work if moved out of the project, and it does not update itself. To create an installer, see [Development](#development).

### 4. Configure the AI

In **Configurações → Inteligência Artificial**, pick one option:

- **IA local** (local AI): enter the server address (with or without `/v1`) and the model. The shortcuts fill in each program's default address, and **Testar conexão** (test connection) checks that the server answers. Other servers work too, even ones that do not list models, as long as they accept `POST /v1/chat/completions` in the OpenAI format.

  | Program | Address |
  |---|---|
  | Ollama | `http://localhost:11434/v1` |
  | LM Studio | `http://localhost:1234/v1` |
  | llama.cpp (`llama-server`) | `http://localhost:8080/v1` |

- **IA externa (via API)** (external AI): pick the provider (Google Gemini, OpenAI or Anthropic) and enter its API key. Each provider keeps its own key and model. With OpenAI and Anthropic, **Testar conexão** also fills in the models of your account. The provider charges for usage.
- **Sem IA** (no AI): nothing to configure.

For the CLI, use `.env`:

```env
CEREBRO_BACKEND=openai
OPENAI_BASE_URL=http://localhost:11434/v1
OPENAI_MODEL=model-name
```

For an external AI, set `CEREBRO_BACKEND` to `gemini`, `openai-cloud` or `anthropic`, with the matching key (see the variables below).

The transcript is sent in chunks of 10,000 characters, about 5,000 tokens each, one request at a time. If your model's context is smaller than 8,000 tokens, lower `MAX_TRANSCRIPT_CHARS`. Cancelling an analysis closes the connection, so the server can stop generating.

### 5. Voice Setup (optional)

To dub, open **Configurações → Voz e tradução** (voice and translation), pick the language and the voice engine, and click **Testar voz** (test voice):

- **Gemini:** uses the same API key as the AI. Dubbing consumes your quota.
- **Servidor local** (local server): enter the address. The server must accept `POST /v1/audio/speech` in the OpenAI format and return WAV. If it also answers `GET /v1/voices`, the app lists the voices; otherwise type the voice name.

Translating needs an AI (local or external). With **Sem IA**, the app can only dub sentences that already have text.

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

Workflow in the app:
1. In **Origem** (source), enter a YouTube URL or pick a local file. For long services, enable **Período da mensagem** (message time range).
2. Click **Transcrever e analisar** (transcribe and analyze).
3. In **Edição** (editing), watch each clip's preview. Looks good? Click **Renderizar** (render).
4. If something is off, fix it right there and render.

To translate a video:
1. In **Origem**, choose the **Idioma do vídeo** (video language), or **Automático**, before analyzing. The wrong language ruins the transcript.
2. In **Edição → Idioma**, pick **Traduzidas** (translated captions), **Dublado** (dubbed), or both, and click **Traduzir e dublar**. If a sentence is too long or too short, use **Dividir** (split) or **Juntar com a próxima** (join with the next one) on it. On the timeline, each translated sentence is a bar: drag it to change its timing.
3. Check the sentences, listen to the preview, and render. **Usar nos cortes marcados** copies the choices to the other selected clips; whatever is missing is translated and dubbed before rendering.

When you need them:
- **Propostas** (proposals): the list of clips with score and reason, to select, adjust, or add clips. **Renderizar direto** skips the preview.
- **Transcrição** (transcript): fixes the text of the whole video. Corrections reach the captions.
- **Configurações** (settings): AI, Whisper, and the default look of every clip.

Shortcuts in the **Edição** tab:

| Key | Action |
|---|---|
| `Space` | Play or pause |
| `I` / `O` | Set the clip's start or end at the current position |
| `←` / `→` | Go back or forward 1 second (with `Shift`, about 1 frame; with `Ctrl`, 1 millisecond) |
| `Home` | Go to the start |
| `Delete` | Remove the segment selected on the timeline |
| `Esc` | Clear the selection |
| `Ctrl+Z` / `Ctrl+Y` | Undo or redo |

### Command Line (CLI)

```powershell
semente "https://www.youtube.com/watch?v=VIDEO_ID"
semente video.mp4 --range-start 45:00 --range-end 1:35:00 -n 4
semente video.mp4 --start 12:00 --end 13:05 --grade soft_light
semente video.mp4 --whisper-model small --lang pt --encoder auto -y
semente video.mp4 --min-score 8.0
semente video.mp4 --backend none -n 3
semente --help
```

By default, the CLI selects every passage that reaches the minimum score (`--min-score`, default `8.5`). Use `-n N` (`--count N`) to keep only the top `N` regardless of score.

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
| `CEREBRO_BACKEND` | `gemini` | `openai` (local: Ollama, LM Studio, llama.cpp), `gemini`, `openai-cloud` (OpenAI's API), `anthropic`, or `none` (no AI) |
| `GEMINI_API_KEY` | - | Gemini API key (`GOOGLE_API_KEY` is also accepted) |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model |
| `OPENAI_BASE_URL` | `http://localhost:11434/v1` | OpenAI-compatible base URL |
| `OPENAI_MODEL` | `qwen3:30b` | Model name exposed by your server |
| `OPENAI_API_KEY` | `none` | API key if required by the server |
| `OPENAI_CLOUD_API_KEY` | - | OpenAI API key |
| `OPENAI_CLOUD_MODEL` | `gpt-6.2-sol` | OpenAI model |
| `ANTHROPIC_API_KEY` | - | Anthropic API key |
| `ANTHROPIC_MODEL` | `claude-opus-5-6` | Anthropic model |
| `MIN_CLIP_SCORE` | `8.5` | Minimum score for a clip to be suggested, 0 to 10 |
| `MAX_TRANSCRIPT_CHARS` | `400000` (external) / `10000` (local) | Max characters per chunk |

### Translation and Voice (app only)
| Variable | Default | Description |
|---|---|---|
| `TRANSLATE_LANGUAGE` | `pt-BR` | Target language: `pt-BR`, `es`, `en`, `fr`, `it`, or `de` |
| `TTS_BACKEND` | `gemini` | `gemini` or `server` (local server) |
| `GEMINI_TTS_MODEL` / `GEMINI_TTS_VOICE` | `gemini-3.8-flash-tts` / `Charon` | Gemini model and voice (uses `GEMINI_API_KEY`) |
| `TTS_BASE_URL` | `http://127.0.0.1:8085/v1` | Voice server address |
| `TTS_MODEL` / `TTS_VOICE` | - | Server model and voice (empty = automatic) |
| `TTS_API_KEY` | `none` | Key, if the server requires one |

### Transcription, Cache, and Projects
| Variable | Default | Description |
|---|---|---|
| `WHISPER_ENGINE` | `faster-whisper`, if installed | `faster-whisper` or `openai-whisper` |
| `WHISPER_MODEL` | `base` | `tiny`, `base`, `small`, `medium`, `large-v3`, `turbo` |
| `WHISPER_LANGUAGE` | auto | Spoken language (e.g. `pt`, `en`) |
| `USE_WHISPER_API` | `false` | Use a `whisper.cpp` server |
| `WHISPER_API_URL` | `http://localhost:9191/inference` | `whisper-server` endpoint |
| `SEMENTE_CACHE_DIR` | `~/.cache/miscoshorts` | Cache directory (`MISCOSHORTS_CACHE_DIR` fallback) |
| `CACHE_TTL_DAYS` | `2` | TTL in days for the command-line cache (projects never expire) |
| `SEMENTE_DATA_DIR` | `~/.semente` | Folder for projects and app settings |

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
| `SUBTITLE_POP_SCALE` | `1.12` | Animation strength: size the word starts at (`1` to `1.5`) |
| `SUBTITLE_POP_MS` | `130` | Animation length in milliseconds (`40` to `600`) |
| `SUBTITLE_SHADOW` | `true` | Soft drop shadow |
| `SUBTITLE_PILL` | `false` | Rounded highlight badge behind the active word |

---

## Output Files

Every run saves into `output/`, or `Videos\Semente` in the installed app (the folder can be changed in **Origem**):
- `<clip title>.mp4`: vertical Short ready to upload.
- `<clip title>.json`: title, description, hashtags, reason, score, and timestamps.
- `<video title>-transcricao.txt`: source and full transcript, updated when you edit it in the **Transcrição** tab.

A rendered video is not overwritten: the next one with the same title gets a number at the end. The exception is the CLI with `-o`, which writes exactly to the file you name.

---

## Troubleshooting

- **FFmpeg / missing `ass` filter:** install a full FFmpeg build (e.g. Gyan.FFmpeg full build on Windows) compiled with `libass` and verify with `ffmpeg -filters`.
- **Slow transcription on CPU:** switch `WHISPER_MODEL` to `small` (or `tiny`/`base`) and set `WHISPER_LANGUAGE=pt`.
- **The local AI does not answer:** use **Testar conexão** in **Configurações**. The server must be running, and the address usually ends in `/v1`. The test fixes an address that lacks `/v1` or ends in `/chat/completions` by itself.
- **The video does not play in the preview:** formats WebView2 cannot open are converted into a light copy of just that part. Rendering still uses the original.
- **The transcript of an English video makes no sense:** the language was fixed to Portuguese. Choose the **Idioma do vídeo** in **Origem** and analyze again.
- **“Não cabe: encurte” (doesn't fit: shorten) on a dubbed sentence:** shorten its text in the **Idioma** tab or extend the end of the clip.
- **Gemini API timeout:** requests time out cleanly after 120s instead of hanging forever. Click **Continuar** on the project: its video and transcript are already stored there.
- **Old Wails taskbar icon on Windows:** close any previously running `*-dev.exe` binary and launch `desktop/build/bin/semente.exe` (or restart `wails dev`).

---

## Development

```powershell
pip install -e ".[dev,smartcrop]"
ruff check engine tests installer
pytest

cd desktop/frontend
npm install
npm test
npm run build

cd ..
go vet ./...
go test ./...
```

Tests never touch your projects or your cache. The `go` commands need the built frontend, because the app embeds it. CI runs all of this on every pull request.

### Publishing a Version

Every commit on `main` becomes a new version: GitHub Actions tests it, builds the installers, and publishes them in [Releases](https://github.com/LuizFTS/semente/releases). Commits that only change documentation publish nothing.

- **Version number:** `X.Y` comes from `engine/__init__.py`, and the last number grows by itself with every release.
- **Update size:** installed copies download only what changes between versions. The full installer is downloaded again only when `installer/runtime.json` or `installer/requirements.txt` change (Python, FFmpeg, Deno, and libraries).
- **YouTube downloads stopped working?** Every release ships the latest `yt-dlp`. Start the **Release** workflow with the **Run workflow** button; no commit is needed.
- **The repository must be public** for installed copies to find updates.

To build the installers on your computer (they go to `dist/release/`):

```powershell
python installer/build.py --version 0.3.0
```

What is done and what comes next is in [docs/ROADMAP.md](docs/ROADMAP.md) (in Portuguese).

---

## Credits and License

Developed by **Luiz Tosta**. The core engine evolved from the open-source [miscoshorts-ai](https://github.com/JoaquinRuiz/miscoshorts-ai) project by **Joaquín Ruiz**.

Licensed under the [MIT License](LICENSE). Third-party components keep their own licenses:
- Anton font: [SIL Open Font License](engine/assets/fonts/OFL.txt).
- YuNet face detector: [MIT](engine/assets/models/YUNET-LICENSE.txt).
- [JASSUB](https://github.com/ThaUnknown/jassub) (`libass` in the browser), installed from npm and embedded in the built app: MIT code; the libraries compiled into it have their own licenses, including LGPL 2.1. The full list of what the installer contains is in [installer/licenses/TERCEIROS.txt](installer/licenses/TERCEIROS.txt) (in Portuguese).
