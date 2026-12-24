<div align="center">

<img src="desktop/build/appicon.png" width="96" alt="Semente">

# Semente

**Transforme pregações e vídeos longos em Shorts verticais com legendas animadas, enquadramento inteligente e IA.**

[English](README.en.md) · **Português (BR)**

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square)
![Go + Wails v2](https://img.shields.io/badge/Desktop-Wails%20v2%20%2B%20Go-00ADD8?style=flat-square)
![Angular 22](https://img.shields.io/badge/Frontend-Angular%2022-DD0031?style=flat-square)
![FFmpeg + libass](https://img.shields.io/badge/Render-FFmpeg%20%2B%20libass-007808?style=flat-square)
![License: MIT](https://img.shields.io/badge/License-MIT-E5A93C?style=flat-square)

</div>

---

## Visão geral

O **Semente** é uma ferramenta desktop e CLI de código aberto para transformar cultos, pregações, estudos bíblicos e vídeos longos em **Shorts / Reels / TikToks verticais (9:16)** prontos para publicação.

O aplicativo combina uma interface desktop moderna em **Wails (Go) + Angular 22** com um motor em **Python + FFmpeg/libass** acelerado por GPU, focado em qualidade editorial, cortes sem final seco, legendas animadas palavra a palavra e acompanhamento contínuo do pregador.

---

## Principais recursos

### Entrada e recorte de período
- **YouTube ou arquivo local:** aceita qualquer URL suportada pelo `yt-dlp` ou vídeos locais (`.mp4`, `.mkv`, `.mov`, `.avi`, `.webm`).
- **Período da mensagem (opcional):** em cultos de 2 horas, defina início e fim (máscara `hh:mm:ss`, ex.: `00:45:00` até `01:35:00`) para transcrever e analisar apenas o período da pregação. Os tempos finais permanecem alinhados ao vídeo original.

### Transcrição e edição inline
- **3 engines suportados:** `faster-whisper` (padrão recomendado), `openai-whisper` ou servidor `whisper.cpp` (`WHISPER_API_URL`).
- **Otimização para CPU e áudio com música:** detecção automática de CUDA/CPU, até 12 threads na CPU, `beam_size=1` e `condition_on_previous_text=False` na CPU para evitar travamentos em trechos com louvor ou música de fundo.
- **Progresso detalhado por etapa:** carregamento do modelo, extração de áudio, detecção de fala (VAD), porcentagem, tempo e trecho sendo transcrito em tempo real, com suporte a cancelamento.
- **Editor inline de transcrição:** corrija ortografia ou adicione palavras faltantes diretamente na aba **Transcrição**, com filtro pelo trecho selecionado.
  - Mesma contagem de palavras: preserva exatamente os timestamps originais de cada palavra.
  - Adição/remoção de palavras: redistribui os tempos proporcionalmente no segmento.
  - Alterações são salvas imediatamente em memória, no arquivo `.txt` e no cache local.

### Seleção de trechos com IA
- **Prompt ajustado para pregações da Palavra:** prioriza unidade de sentido completa (gancho forte e conclusão clara), fidelidade ao contexto bíblico/teológico, bordas limpas em pontuação final e metadados edificantes (título, motivo, descrição e hashtags).
- **Backends suportados:** **Google Gemini** (`gemini-2.5-flash` com timeout HTTP de 120s) ou qualquer servidor **compatível com OpenAI** (Ollama, LM Studio, llama.cpp).
- **Resiliência:** transcrições longas são divididas em blocos com sobreposição, respostas JSON são validadas e tentadas novamente automaticamente em caso de erro.
- **Modo manual:** escolha diretamente início e fim sem consultar a IA.

### Renderização rápida (FFmpeg + libass + GPU)
- **Motor direto FFmpeg + `libass`:** substitui o loop frame a frame do MoviePy (mantido como fallback opcional) por filtros nativos em C.
- **Auto-detecção de encoder H.264:** testa automaticamente `h264_nvenc` (NVIDIA), `h264_qsv` (Intel QuickSync) e `h264_amf` (AMD), com fallback para `libx264`.
- **Progresso real e cancelamento:** leitura direta via `-progress pipe:1`.

### Acompanhamento inteligente do pregador
Rastreamento horizontal multi-sinal usando OpenCV 4:
1. **Rosto frontal** (`haarcascade_frontalface_default`).
2. **Rosto de perfil** (esquerda e direita espelhada).
3. **Corpo inteiro em pé** (`HOGDescriptor` — mantém o foco mesmo olhando para a Bíblia ou em planos mais abertos).
4. **Fallback de movimento horizontal** (`absdiff` — útil em câmera fixa contra parede clara/palco).

Inclui rejeição de outliers por mediana, suavização centrada sem atraso e `setpts=PTS-STARTPTS` antes do `crop` para manter sincronia exata de tempo.

### Acabamento editorial e ajuste de cor
- **Snap automático de bordas:** evita cortar palavras no meio e busca pontuação final próxima antes de encerrar o corte.
- **Respiro e fades suaves:** `pad_start`, `pad_end`, `audio_fade_in`, `audio_fade_out` e `video_fade_out` eliminam cortes secos.
- **Zoom dinâmico sutil:** aproximação contínua (`1.0x -> 1.06x`) opcional.
- **Barra de progresso opcional:** barra fina no rodapé acompanhando a duração do Short.
- **Color grading e nitidez (antes das legendas):**
  - Presets: `none` (Original), `clean` (Limpo — padrão), `warm` (Quente), `crisp` (Definido), `soft_light` (Anti-estouro) e `custom`.
  - Filtros FFmpeg: `hqdn3d` (redução leve de ruído), `curves` (proteção de altas luzes contra paredes brancas/LEDs estourados), `eq` (brilho, contraste, saturação e gamma), `colorbalance` (temperatura) e `unsharp` (nitidez).
  - Como são aplicados antes do `libass`, as legendas mantêm cores puras e máxima nitidez.

### Legendas animadas
- Palavra a palavra em `.ass` (`libass`) com animação **pop/escala**, sombra suave, fonte customizável (inclui `Anton` embutida) e **caixa de destaque (`pill`) opcional** com contraste automático de texto.
- **Prévia 9:16 ao vivo** na aba **Configurações**, animando palavras e refletindo cores, posição, tamanho, barra de progresso e ajustes de imagem em tempo real.

### Cache unificado (2 dias)
- Vídeos baixados, transcrições e propostas da IA ficam armazenados em `~/.cache/miscoshorts/` (configurável por `SEMENTE_CACHE_DIR` ou `MISCOSHORTS_CACHE_DIR`) com validade padrão de **2 dias** (`CACHE_TTL_DAYS`) e limpeza automática de arquivos expirados.
- Se uma chamada de rede/IA falhar, repetir a ação reutiliza imediatamente o vídeo e a transcrição em cache.

---

## Arquitetura

```mermaid
flowchart LR
    UI["Desktop Semente<br/>Wails v2 (Go) + Angular 22"] <-->|"NDJSON (stdin/stdout)"| BR["semente/interfaces/bridge.py"]
    BR --> PY["Engine Python<br/>core / media / ai"]
    PY --> FF["FFmpeg + libass + GPU<br/>semente/render/"]
    FF --> OUT["output/*.mp4 + *.json"]
```

---

## Estrutura de pastas

```text
.
├── pyproject.toml
├── requirements.txt
├── README.md
├── README.en.md
├── output/                          # Vídeos e metadados gerados (ignorado pelo git)
├── docs/
├── scripts/                         # Atalhos legados (maker.py, gui.py, cutvideo.py)
├── tests/                           # Testes unitários e de renderização
├── semente/                         # Engine Python
│   ├── __init__.py
│   ├── __main__.py
│   ├── core/
│   │   ├── config.py                # Settings, SubtitleStyle, VideoGrade e .env
│   │   ├── cache.py                 # Helpers de cache com TTL
│   │   └── timeparse.py             # Parse e formatação de tempos
│   ├── media/
│   │   ├── download.py              # yt-dlp + cache de vídeo
│   │   ├── transcribe.py            # faster-whisper, openai-whisper, whisper-server
│   │   ├── srt.py                   # Parser SRT
│   │   └── smartcrop.py             # Suavização e detecção de rosto
│   ├── ai/
│   │   ├── llm.py                   # Prompt para pregações, Gemini/OpenAI, cache
│   │   └── clips.py                 # Parse, validação e ranking
│   ├── render/
│   │   ├── ffmpeg_render.py         # Render principal (FFmpeg + GPU + tracking)
│   │   ├── ass.py                   # Gerador de legendas .ass animadas
│   │   ├── color_grade.py           # Presets e filtros de cor/iluminação/nitidez
│   │   ├── captions.py              # Agrupamento e edição com sync de palavras
│   │   ├── subtitles.py             # Render Pillow (fallback MoviePy)
│   │   └── moviepy_render.py        # Fallback legado
│   ├── interfaces/
│   │   ├── bridge.py                # Bridge NDJSON para Wails/Go
│   │   ├── cli.py                   # Interface de linha de comando
│   │   └── tk_gui.py                # Interface Tkinter legada
│   └── assets/fonts/                # Fonte Anton (SIL OFL)
└── desktop/                         # Aplicativo Wails (Go + Angular 22)
    ├── main.go                      # Janela frameless e embed do frontend
    ├── app.go                       # Bindings Go e diálogos nativos
    ├── bridge.go                    # Ciclo de vida do processo Python
    ├── wails.json
    ├── build/                       # Ícones (appicon.png, icon.ico) e binários
    └── frontend/src/app/
        ├── core/                    # Models, BridgeService e utilitários
        ├── shared/components/       # icon, titlebar, toggle, slider, stepper, time-input, toast, progress-dock
        └── features/                # studio, proposals, transcript, settings
```

---

## Pré-requisitos

### Para o engine Python / CLI
- **Python 3.10+**
- **FFmpeg** e **ffprobe** no `PATH` (recomendado build completo com `libass` / filtro `ass`)
- Chave de API do **Google Gemini** (`GEMINI_API_KEY`) ou servidor LLM local compatível com OpenAI (Ollama, LM Studio, llama.cpp)

### Adicional para compilar o app desktop (Wails + Angular)
- **Go 1.23+**
- **Node.js 20+** e `npm`
- **Wails CLI v2:**
  ```powershell
  go install github.com/wailsapp/wails/v2/cmd/wails@latest
  ```
- No Windows, o runtime WebView2 já vem integrado no Windows 10/11.

---

## Instalação

### 1. Engine Python

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[all]"
```

Extras disponíveis em `pyproject.toml`:
- `faster`: instala `faster-whisper` (recomendado para CPU).
- `smartcrop`: instala `opencv-python-headless` (rastreamento inteligente do pregador).
- `all`: instala ambos.
- `dev`: instala `pytest` e `ruff`.

### 2. Arquivo `.env`

Crie um arquivo `.env` na raiz do projeto:

```env
CEREBRO_BACKEND=gemini
GEMINI_API_KEY=sua_chave_aqui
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

### 3. Compilar o aplicativo desktop (`semente.exe`)

```powershell
cd desktop/frontend
npm install
npm run build

cd ..
wails build -s -m
```

O executável será gerado em `desktop/build/bin/semente.exe`.

---

## Como usar

### Aplicativo Desktop (Wails + Angular)

```powershell
.\desktop\build\bin\semente.exe
```

Ou em modo de desenvolvimento com hot reload:

```powershell
cd desktop
wails dev
```

Fluxo recomendado no app:
1. Na aba **Estúdio**, informe a URL do YouTube ou selecione um arquivo local.
2. Em cultos longos, ative **Período da mensagem** e informe início e fim (`hh:mm:ss`).
3. Clique em **Transcrever e analisar**.
4. Na aba **Propostas**, revise os trechos, notas e tempos.
5. Se necessário, abra a aba **Transcrição**, ative **Apenas trecho selecionado**, corrija ortografia ou palavras faltantes e clique em **Salvar correções**.
6. Em **Configurações**, ajuste legendas, acabamento e o preset de **Cor, iluminação e definição** com prévia 9:16 ao vivo.
7. Clique em **Renderizar**. Os arquivos `.mp4` e `.json` de metadados são salvos em `output/`.

### Linha de comando (CLI)

```powershell
semente "https://www.youtube.com/watch?v=VIDEO_ID"
semente video.mp4 --range-start 45:00 --range-end 1:35:00 -n 4
semente video.mp4 --start 12:00 --end 13:05 --grade soft_light
semente video.mp4 --whisper-model small --lang pt --encoder auto -y
semente --help
```

### Interface Tkinter legada

```powershell
semente-gui
# ou
python scripts/gui.py
```

---

## Variáveis de ambiente

### IA (LLM)
| Variável | Padrão | Descrição |
|---|---|---|
| `CEREBRO_BACKEND` | `gemini` | `gemini` ou `openai` (Ollama, LM Studio, llama.cpp) |
| `GEMINI_API_KEY` | - | Chave da API Gemini (`GOOGLE_API_KEY` também é aceita) |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Modelo Gemini |
| `OPENAI_BASE_URL` | `http://localhost:11434/v1` | Endpoint compatível com OpenAI |
| `OPENAI_MODEL` | `qwen3:30b` | Nome do modelo no servidor local/remoto |
| `OPENAI_API_KEY` | `none` | Chave, se exigida pelo servidor |
| `MAX_TRANSCRIPT_CHARS` | `400000` (Gemini) / `10000` (OpenAI) | Limite de caracteres por bloco |

### Transcrição e cache
| Variável | Padrão | Descrição |
|---|---|---|
| `WHISPER_ENGINE` | `openai-whisper` | `faster-whisper` ou `openai-whisper` |
| `WHISPER_MODEL` | `base` | `tiny`, `base`, `small`, `medium`, `large-v3`, `turbo` |
| `WHISPER_LANGUAGE` | auto | Idioma falado (ex.: `pt`) |
| `USE_WHISPER_API` | `false` | Usa servidor `whisper.cpp` |
| `WHISPER_API_URL` | `http://localhost:9191/inference` | Endpoint do `whisper-server` |
| `SEMENTE_CACHE_DIR` | `~/.cache/miscoshorts` | Pasta de cache (`MISCOSHORTS_CACHE_DIR` como fallback) |
| `CACHE_TTL_DAYS` | `2` | Validade em dias do cache de vídeo, transcrição e IA |

### Renderização, acabamento e cor
| Variável | Padrão | Descrição |
|---|---|---|
| `RENDER_ENGINE` | `ffmpeg` | `ffmpeg` (`libass`, recomendado) ou `moviepy` |
| `VIDEO_ENCODER` | `auto` | `auto`, `h264_nvenc`, `h264_qsv`, `h264_amf`, `libx264` |
| `CROP_MODE` | `auto` | `auto`, `smart` ou `center` |
| `SNAP_TO_WORDS` | `true` | Ajusta bordas do corte às palavras e pontuação |
| `CLIP_PAD_START` / `CLIP_PAD_END` | `0.15` / `0.45` | Respiro em segundos antes e depois da fala |
| `AUDIO_FADE_IN` / `AUDIO_FADE_OUT` | `0.08` / `0.45` | Fades suaves de áudio em segundos |
| `VIDEO_FADE_OUT` | `0.35` | Fade-out de vídeo em segundos |
| `DYNAMIC_ZOOM` | `true` | Zoom contínuo sutil (`1.0x -> 1.06x`) |
| `VIDEO_PROGRESS_BAR` | `false` | Barra de progresso fina no rodapé do Short |
| `VIDEO_GRADE_PRESET` | `clean` | `none`, `clean`, `warm`, `crisp`, `soft_light`, `custom` |
| `VIDEO_BRIGHTNESS` / `VIDEO_CONTRAST` | `0.0` / `1.05` | Brilho e contraste |
| `VIDEO_SATURATION` / `VIDEO_GAMMA` | `0.96` / `1.04` | Saturação e abertura de sombras/meios-tons |
| `VIDEO_SHARPNESS` / `VIDEO_WARMTH` | `0.45` / `0.0` | Nitidez e temperatura de cor |
| `VIDEO_DENOISE` | `true` | Redução leve de ruído antes da nitidez |
| `VIDEO_PROTECT_HIGHLIGHTS` | `true` | Roll-off suave de luzes estouradas |

### Legendas
| Variável | Padrão | Descrição |
|---|---|---|
| `SUBTITLE_FONT` | Anton embutida | Nome ou caminho `.ttf`/`.otf` |
| `SUBTITLE_WORDS` | `3` | Palavras exibidas por bloco |
| `SUBTITLE_SIZE` | `0.06` | Tamanho relativo à altura do vídeo |
| `SUBTITLE_POSITION` | `0.68` | Posição vertical (`0` topo, `1` base) |
| `SUBTITLE_COLOR` / `SUBTITLE_HIGHLIGHT` | `white` / `#FFD400` | Cor base e cor da palavra ativa |
| `SUBTITLE_STROKE_COLOR` | `black` | Cor do contorno |
| `SUBTITLE_UPPERCASE` | `true` | Texto em maiúsculas |
| `SUBTITLE_ANIMATE` | `true` | Animação pop/escala na palavra ativa |
| `SUBTITLE_SHADOW` | `true` | Sombra suave |
| `SUBTITLE_PILL` | `false` | Caixa de destaque atrás da palavra ativa |

---

## Arquivos gerados

Por padrão, cada execução salva em `output/`:
- `<nome>.mp4` (ou `<nome>_1.mp4`, `<nome>_2.mp4`...) — vídeo vertical pronto para upload.
- `<nome>.json` — título, descrição, hashtags, motivo, nota e tempos do trecho.
- `transcripcion_completa.txt` — URL/origem e transcrição completa (atualizada ao editar na aba **Transcrição**).

---

## Solução de problemas

- **Erro de FFmpeg / `ass` não encontrado:** instale um build completo do FFmpeg (ex.: Gyan.FFmpeg full build no Windows) com suporte a `libass` e confirme com `ffmpeg -filters`.
- **Transcrição lenta na CPU:** troque `WHISPER_MODEL` para `small` (ou `tiny`/`base`) e defina `WHISPER_LANGUAGE=pt`.
- **Timeout na API do Gemini:** o timeout é de 120s para evitar travamento infinito. Basta clicar em **Transcrever e analisar** novamente: o vídeo e a transcrição já ficam em cache por 2 dias.
- **Ícone antigo na barra de tarefas (Windows):** feche eventuais executáveis `-dev.exe` antigos e abra `desktop/build/bin/semente.exe` (ou reinicie `wails dev`).

---

## Créditos e licença

O motor base evoluiu a partir do projeto original open source [miscoshorts-ai](https://github.com/JoaquinRuiz/miscoshorts-ai) de **Joaquín Ruiz**.

Distribuído sob licença MIT. A fonte embutida Anton está licenciada sob [SIL Open Font License](semente/assets/fonts/OFL.txt).
