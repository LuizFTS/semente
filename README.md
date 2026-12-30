<div align="center">

<img src="desktop/build/appicon.png" width="96" alt="Semente">

# Semente

**Transforme pregações e vídeos longos em Shorts verticais, com prévia fiel e edição antes de renderizar.**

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

O fluxo tem quatro passos: **baixar → transcrever → escolher os trechos → conferir e renderizar**. Na aba **Edição**, cada corte já aparece como vai sair. Se estiver bom, um clique renderiza; se não, você corrige só o que precisa.

A escolha dos trechos funciona com o Google Gemini, com uma **IA local** ou **sem IA nenhuma**.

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

### Seleção de trechos
- **Prompt ajustado para pregações da Palavra:** prioriza unidade de sentido completa (gancho forte e conclusão clara), fidelidade ao contexto bíblico/teológico, bordas limpas em pontuação final e metadados edificantes (título, motivo, descrição e hashtags).
- **IA local ou remota:** qualquer servidor **compatível com a API da OpenAI** (Ollama, LM Studio, llama.cpp) ou o **Google Gemini**.
- **Sem IA:** um seletor offline pontua as frases da transcrição e sugere os trechos sem usar a rede. Ele também assume quando a IA falha.
- **Resiliência:** transcrições longas são divididas em blocos com sobreposição, respostas JSON são validadas e tentadas novamente automaticamente em caso de erro.
- **Modo manual:** escolha diretamente início e fim, ou crie um corte a partir de uma frase da transcrição.

### Estúdio de edição
- **Prévia fiel:** enquadramento, zoom, legendas, cor e fades aparecem ao vivo. As legendas são desenhadas pela mesma biblioteca do vídeo final (`libass`).
- **Bordas e trechos:** arraste o início e o fim, remova um pedaço do meio ou restaure o que foi removido.
- **Remover pausas:** encurta os silêncios longos com um clique, medindo o áudio (sem IA).
- **Legendas:** corrija palavras, mova, divida, junte ou oculte blocos.
- **Enquadramento:** arraste o quadro sobre o vídeo onde o automático errou. Suas correções são mantidas quando o automático é refeito.
- **Aviso de pregador fora do quadro**, com botão para remover o trecho.
- **Por corte:** estilo da legenda, cor, volume e normalização, título, descrição e hashtags.
- **Quadro exato** gera o quadro atual pelo FFmpeg, e **Prova** renderiza uma versão leve do corte inteiro.
- **Desfazer e refazer**, com tudo salvo automaticamente.

### Projetos
- Cada vídeo analisado vira um projeto em `~/.semente/projects/`, com transcrição, cortes e edições. Reabra pela lista **Projetos recentes**.
- O vídeo de um projeto não expira com o cache: ele fica no computador até você apagar o projeto.
- As mudanças feitas em **Configurações** ficam em `~/.semente/settings.json` e valem mais que o `.env`.

### Renderização rápida (FFmpeg + libass + GPU)
- **Motor direto FFmpeg + `libass`:** substitui o loop frame a frame do MoviePy (mantido como fallback opcional) por filtros nativos em C.
- **Auto-detecção de encoder H.264:** testa automaticamente `h264_nvenc` (NVIDIA), `h264_qsv` (Intel QuickSync) e `h264_amf` (AMD), com fallback para `libx264`.
- **Progresso real e cancelamento:** leitura direta via `-progress pipe:1`.

### Acompanhamento inteligente do pregador
Rastreamento horizontal com OpenCV, nesta ordem:
1. **Rosto:** detector neural YuNet, incluído no projeto.
2. **Corpo inteiro em pé** (`HOGDescriptor`): mantém o foco quando o pregador olha para a Bíblia ou em planos mais abertos.
3. **Movimento horizontal** (`absdiff`): útil em câmera fixa contra parede clara ou palco.

Se o YuNet não puder ser carregado, os classificadores Haar (rosto de frente e de perfil) assumem. O rastreamento rejeita outliers por mediana e suaviza o movimento sem atraso.

### Acabamento editorial e ajuste de cor
- **Snap automático de bordas:** evita cortar palavras no meio e busca pontuação final próxima antes de encerrar o corte.
- **Respiro e fades suaves:** `pad_start`, `pad_end`, `audio_fade_in`, `audio_fade_out` e `video_fade_out` eliminam cortes secos.
- **Zoom dinâmico sutil:** aproximação contínua (`1.0x -> 1.06x`) opcional.
- **Barra de progresso opcional:** barra fina no rodapé acompanhando a duração do Short.
- **Color grading e nitidez (antes das legendas):**
  - Presets: `none` (Original), `clean` (Limpo — padrão), `warm` (Quente), `crisp` (Definido), `soft_light` (Anti-estouro) e `custom`.
  - Filtros FFmpeg: `hqdn3d` (redução leve de ruído), `curves` (proteção de altas luzes contra paredes brancas/LEDs estourados), `eq` (brilho, contraste e gamma), `hue` (saturação), `colorbalance` (temperatura) e `unsharp` (nitidez).
  - Como são aplicados antes do `libass`, as legendas mantêm cores puras e máxima nitidez.

### Legendas animadas
- Palavra a palavra em `.ass` (`libass`) com animação **pop/escala**, sombra suave, fonte customizável (inclui `Anton` embutida) e **caixa de destaque (`pill`) opcional** com contraste automático de texto.
- **Prévia 9:16 ao vivo** na aba **Configurações**, animando palavras e refletindo cores, posição, tamanho, barra de progresso e ajustes de imagem em tempo real.

### Cache unificado (2 dias)
- Vídeos baixados, transcrições e propostas da IA ficam em `~/.cache/miscoshorts/` (configurável por `SEMENTE_CACHE_DIR` ou `MISCOSHORTS_CACHE_DIR`). A validade padrão é de **2 dias** (`CACHE_TTL_DAYS`), com limpeza automática do que expirou. Vídeos de projetos salvos são preservados.
- Se uma chamada de rede ou de IA falhar, repetir a ação reutiliza o vídeo e a transcrição em cache.

---

## Arquitetura

```mermaid
flowchart LR
    UI["Desktop Semente<br/>Wails v2 (Go) + Angular 22"] <-->|"NDJSON (stdin/stdout)"| BR["engine/interfaces/bridge.py"]
    BR --> AN["Análise<br/>download, transcrição, escolha dos trechos"]
    AN --> PL["Plano de edição<br/>engine/edit/"]
    UI <-->|"você corrige"| PL
    PL --> FF["FFmpeg + libass + GPU<br/>engine/render/"]
    FF --> OUT["output/*.mp4 + *.json"]
```

O **plano de edição** é um JSON com tudo o que define o corte: trechos, enquadramento, legendas, cor e áudio. A análise o preenche, você corrige no estúdio, e o render só executa. Todos os tempos são do vídeo original, então mudar o início do corte não desloca as legendas nem o enquadramento. O app e a CLI usam o mesmo caminho.

---

## Estrutura de pastas

```text
.
├── pyproject.toml
├── requirements.txt
├── .env.example
├── output/                          # Vídeos e metadados gerados (ignorado pelo git)
├── docs/ROADMAP.md
├── scripts/                         # Atalhos legados (maker.py, gui.py, cutvideo.py)
├── tests/                           # Testes do engine
├── engine/                          # Engine Python
│   ├── core/
│   │   ├── config.py                # Settings, SubtitleStyle, VideoGrade e .env
│   │   ├── user_settings.py         # Configurações alteradas no app
│   │   ├── projects.py              # Projetos salvos em disco
│   │   ├── cache.py                 # Cache com validade
│   │   └── timeparse.py             # Leitura e formatação de tempos
│   ├── media/
│   │   ├── download.py              # yt-dlp + cache de vídeo
│   │   ├── probe.py                 # Dimensões, fps e duração do vídeo
│   │   ├── transcribe.py            # faster-whisper, openai-whisper, whisper-server
│   │   ├── framing.py               # Enquadramento automático e avisos
│   │   ├── smartcrop.py             # Detecção e suavização
│   │   ├── waveform.py              # Forma de onda e silêncios
│   │   └── srt.py                   # Leitura de SRT
│   ├── ai/
│   │   ├── llm.py                   # Prompt para pregações, Gemini/OpenAI, cache
│   │   ├── heuristic.py             # Escolha de trechos sem IA
│   │   └── clips.py                 # Leitura, validação e ordenação
│   ├── edit/
│   │   ├── plan.py                  # Plano de edição
│   │   └── planner.py               # Proposta → plano (bordas, legendas, enquadramento)
│   ├── render/
│   │   ├── ffmpeg_render.py         # Render do plano, quadro exato e prova
│   │   ├── ass.py                   # Legendas .ass animadas
│   │   ├── color_grade.py           # Presets e filtros de cor, luz e nitidez
│   │   ├── captions.py              # Agrupamento e edição com sincronia de palavras
│   │   ├── subtitles.py             # Render Pillow (fallback MoviePy)
│   │   └── moviepy_render.py        # Fallback legado
│   ├── interfaces/
│   │   ├── bridge.py                # Bridge NDJSON para Wails/Go
│   │   ├── cli.py                   # Linha de comando
│   │   └── tk_gui.py                # Interface Tkinter legada
│   └── assets/                      # Fonte Anton e modelo YuNet
└── desktop/                         # Aplicativo Wails (Go + Angular 22)
    ├── main.go                      # Janela e frontend embutido
    ├── app.go                       # Bindings Go, diálogos nativos e servidor de mídia
    ├── bridge.go                    # Ciclo de vida do processo Python
    ├── build/                       # Ícones e binários
    └── frontend/src/app/
        ├── core/                    # Modelos, BridgeService e utilitários
        ├── shared/components/       # Componentes reutilizados
        └── features/                # source, proposals, editor, transcript, settings
```

---

## Pré-requisitos

### Para o engine Python / CLI
- **Python 3.10+**
- **FFmpeg** e **ffprobe** no `PATH` (recomendado build completo com `libass` / filtro `ass`)
- Opcional: um servidor de IA local compatível com a API da OpenAI (Ollama, LM Studio, llama.cpp) ou uma chave do **Google Gemini**. Sem nenhum dos dois, use o modo sem IA.

### Adicional para compilar o app desktop (Wails + Angular)
- **Go 1.26+**
- **Node.js 22.22.3+, 24.15+ ou 26+** e `npm`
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

Copie o exemplo e preencha só o que precisar:

```powershell
copy .env.example .env
```

A configuração da IA também pode ser feita depois, no próprio app.

### 3. Compilar o aplicativo desktop (`semente.exe`)

```powershell
cd desktop
wails build
```

O executável será gerado em `desktop/build/bin/semente.exe`. Ele usa o engine e o `.venv` desta pasta, então não funciona se for movido para fora do projeto.

### 4. Configurar a IA

Em **Configurações → Inteligência Artificial**, escolha uma opção:

- **IA local:** informe o endereço do servidor e o modelo. Os botões preenchem o endereço padrão de cada programa, e **Testar conexão** confirma se o servidor responde.

  | Programa | Endereço |
  |---|---|
  | Ollama | `http://localhost:11434/v1` |
  | LM Studio | `http://localhost:1234/v1` |
  | llama.cpp (`llama-server`) | `http://localhost:8080/v1` |

- **Gemini:** informe a chave de API.
- **Sem IA:** nada a configurar.

Na CLI, use o `.env`:

```env
CEREBRO_BACKEND=openai
OPENAI_BASE_URL=http://localhost:11434/v1
OPENAI_MODEL=nome-do-modelo
```

Se o modelo local tiver pouco contexto, diminua `MAX_TRANSCRIPT_CHARS`.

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

Fluxo no app:
1. Em **Origem**, informe a URL do YouTube ou selecione um arquivo local. Em cultos longos, ative **Período da mensagem**.
2. Clique em **Transcrever e analisar**.
3. Em **Edição**, assista à prévia de cada corte. Está bom? Clique em **Renderizar**.
4. Se algo não ficou bom, corrija ali mesmo e renderize.

Quando precisar:
- **Propostas:** lista dos trechos com nota e motivo, para marcar, ajustar ou adicionar cortes. **Renderizar direto** pula a prévia.
- **Transcrição:** corrige o texto do vídeo inteiro. As correções chegam às legendas.
- **Configurações:** IA, Whisper e o visual padrão de todos os cortes.

Atalhos da aba **Edição**:

| Tecla | Ação |
|---|---|
| `Espaço` | Reproduzir ou pausar |
| `I` / `O` | Marcar o início ou o fim do corte na posição atual |
| `←` / `→` | Voltar ou avançar 1 segundo (com `Shift`, cerca de 1 quadro) |
| `Home` | Ir para o início |
| `Delete` | Remover o trecho selecionado na linha do tempo |
| `Esc` | Limpar a seleção |
| `Ctrl+Z` / `Ctrl+Y` | Desfazer ou refazer |

### Linha de comando (CLI)

```powershell
semente "https://www.youtube.com/watch?v=VIDEO_ID"
semente video.mp4 --range-start 45:00 --range-end 1:35:00 -n 4
semente video.mp4 --start 12:00 --end 13:05 --grade soft_light
semente video.mp4 --whisper-model small --lang pt --encoder auto -y
semente video.mp4 --backend none -n 3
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
| `CEREBRO_BACKEND` | `gemini` | `gemini`, `openai` (Ollama, LM Studio, llama.cpp) ou `none` (sem IA) |
| `GEMINI_API_KEY` | - | Chave da API Gemini (`GOOGLE_API_KEY` também é aceita) |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Modelo Gemini |
| `OPENAI_BASE_URL` | `http://localhost:11434/v1` | Endpoint compatível com OpenAI |
| `OPENAI_MODEL` | `qwen3:30b` | Nome do modelo no servidor local/remoto |
| `OPENAI_API_KEY` | `none` | Chave, se exigida pelo servidor |
| `MAX_TRANSCRIPT_CHARS` | `400000` (Gemini) / `10000` (OpenAI) | Limite de caracteres por bloco |

### Transcrição, cache e projetos
| Variável | Padrão | Descrição |
|---|---|---|
| `WHISPER_ENGINE` | `openai-whisper` | `faster-whisper` ou `openai-whisper` |
| `WHISPER_MODEL` | `base` | `tiny`, `base`, `small`, `medium`, `large-v3`, `turbo` |
| `WHISPER_LANGUAGE` | auto | Idioma falado (ex.: `pt`) |
| `USE_WHISPER_API` | `false` | Usa servidor `whisper.cpp` |
| `WHISPER_API_URL` | `http://localhost:9191/inference` | Endpoint do `whisper-server` |
| `SEMENTE_CACHE_DIR` | `~/.cache/miscoshorts` | Pasta de cache (`MISCOSHORTS_CACHE_DIR` como fallback) |
| `CACHE_TTL_DAYS` | `2` | Validade em dias do cache de vídeo, transcrição e IA |
| `SEMENTE_DATA_DIR` | `~/.semente` | Pasta dos projetos e das configurações do app |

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

Cada execução salva em `output/` (a pasta pode ser trocada em **Origem**):
- `<título do corte>.mp4`: vídeo vertical pronto para upload.
- `<título do corte>.json`: título, descrição, hashtags, motivo, nota e tempos do trecho.
- `<título do vídeo>-transcricao.txt`: origem e transcrição completa, atualizada quando você edita na aba **Transcrição**.

Um vídeo já renderizado não é sobrescrito: o próximo com o mesmo título recebe um número no fim. A exceção é a CLI com `-o`, que grava exatamente no arquivo informado.

---

## Solução de problemas

- **Erro de FFmpeg / `ass` não encontrado:** instale um build completo do FFmpeg (ex.: Gyan.FFmpeg full build no Windows) com suporte a `libass` e confirme com `ffmpeg -filters`.
- **Transcrição lenta na CPU:** troque `WHISPER_MODEL` para `small` (ou `tiny`/`base`) e defina `WHISPER_LANGUAGE=pt`.
- **A IA local não responde:** use **Testar conexão** em **Configurações**. O servidor precisa estar rodando, e o endereço costuma terminar em `/v1`.
- **O vídeo não toca na prévia:** formatos que o WebView2 não abre são convertidos para uma cópia leve só do trecho. O render continua usando o original.
- **Timeout na API do Gemini:** o timeout é de 120s para evitar travamento infinito. Basta clicar em **Transcrever e analisar** novamente: o vídeo e a transcrição já ficam em cache por 2 dias.
- **Ícone antigo na barra de tarefas (Windows):** feche eventuais executáveis `-dev.exe` antigos e abra `desktop/build/bin/semente.exe` (ou reinicie `wails dev`).

---

## Desenvolvimento

```powershell
pip install -e ".[dev,smartcrop]"
ruff check engine tests
pytest

cd desktop/frontend
npm install
npm test
npm run build

cd ..
go vet ./...
go test ./...
```

Os testes não usam seus projetos nem o seu cache. Os comandos `go` precisam do frontend compilado, porque o app o embute. O CI roda tudo isso a cada push na `main` e em cada pull request.

O que já foi feito e o que vem depois está em [docs/ROADMAP.md](docs/ROADMAP.md).

---

## Créditos e licença

O motor base evoluiu a partir do projeto original open source [miscoshorts-ai](https://github.com/JoaquinRuiz/miscoshorts-ai) de **Joaquín Ruiz**.

Distribuído sob [licença MIT](LICENSE). Componentes de terceiros mantêm as próprias licenças:
- Fonte Anton: [SIL Open Font License](engine/assets/fonts/OFL.txt).
- Detector de rosto YuNet: [MIT](engine/assets/models/YUNET-LICENSE.txt).
- [JASSUB](https://github.com/ThaUnknown/jassub) (`libass` no navegador), instalado pelo npm e embutido no app compilado: código sob MIT; as bibliotecas compiladas nele têm licenças próprias, incluindo LGPL 2.1. Confira os termos antes de distribuir o executável.
