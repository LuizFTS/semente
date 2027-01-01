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

A escolha dos trechos funciona com uma **IA local**, com uma **IA externa** (Google Gemini, OpenAI ou Anthropic) ou **sem IA nenhuma**.

---

## Principais recursos

### Entrada e recorte de período
- **YouTube ou arquivo local:** aceita qualquer URL suportada pelo `yt-dlp` ou vídeos locais (`.mp4`, `.mkv`, `.mov`, `.avi`, `.webm`). Se o YouTube recusar o download (erro 403, por exemplo), o app tenta até 4 formas diferentes, avisa se a qualidade cair abaixo de 720p e para na hora com explicação se o vídeo for privado ou removido.
- **Período da mensagem (opcional):** em cultos de 2 horas, defina início e fim (máscara `hh:mm:ss`, ex.: `00:45:00` até `01:35:00`) para transcrever e analisar apenas o período da pregação. Os tempos finais permanecem alinhados ao vídeo original.

### Transcrição e edição inline
- **3 engines suportados:** `faster-whisper` (padrão recomendado), `openai-whisper` ou servidor `whisper.cpp` (`WHISPER_API_URL`).
- **Otimização para CPU e áudio com música:** detecção automática de CUDA/CPU, até 12 threads na CPU, `beam_size=1` e `condition_on_previous_text=False` na CPU para evitar travamentos em trechos com louvor ou música de fundo.
- **Progresso detalhado por etapa:** carregamento do modelo, extração de áudio, detecção de fala (VAD), porcentagem, tempo e trecho sendo transcrito em tempo real, com suporte a cancelamento.
- **Editor inline de transcrição:** corrija ortografia ou adicione palavras faltantes diretamente na aba **Transcrição**, com filtro pelo trecho selecionado.
  - Mesma contagem de palavras: preserva exatamente os timestamps originais de cada palavra.
  - Adição/remoção de palavras: redistribui os tempos proporcionalmente no segmento.
  - As alterações são salvas sozinhas no projeto e no arquivo `.txt`.

### Seleção de trechos
- **A mensagem inteira é avaliada:** a IA separa todos os trechos com ideia completa e depois dá nota de 0 a 10 a cada um em gancho, sentido completo, mensagem, impacto e clareza. O app calcula a média, com peso maior para gancho e sentido completo.
- **Quantidade automática:** todo trecho com média a partir da nota mínima (8,5, ajustável em Origem) e nenhum critério abaixo de 7 vira proposta. Os demais ficam em **Outros trechos avaliados**, com as notas, e podem ser adicionados com um clique.
- **IA local ou remota:** qualquer servidor **compatível com a API da OpenAI** (Ollama, LM Studio, llama.cpp), ou as APIs do **Google Gemini**, da **OpenAI** e da **Anthropic**.
- **Sem IA:** um seletor offline separa e pontua os trechos sem usar a rede, em gancho, sentido completo, mensagem e clareza (impacto exige entender o texto). Ele também assume quando a IA falha, sem perder a transcrição.
- **Resiliência:** transcrições longas são divididas em blocos com sobreposição e progresso por bloco, respostas JSON são validadas e tentadas novamente em caso de erro, respostas cortadas são pedidas de novo com mais espaço e cancelar interrompe a geração na hora. Se a IA errar a duração, o fim do corte vai para a frase completa mais adequada.
- **Modo manual:** escolha diretamente início e fim, ou crie um corte a partir de uma frase da transcrição.

### Estúdio de edição
- **Prévia fiel:** enquadramento, zoom, legendas, cor e fades aparecem ao vivo. As legendas são desenhadas pela mesma biblioteca do vídeo final (`libass`).
- **Bordas e trechos:** arraste o início e o fim, remova um pedaço do meio ou restaure o que foi removido.
- **Remover pausas:** encurta os silêncios longos com um clique, medindo o áudio (sem IA).
- **Legendas:** corrija palavras, mova, divida, junte ou oculte blocos.
- **Enquadramento:** arraste o quadro sobre o vídeo onde o automático errou. Suas correções são mantidas quando o automático é refeito.
- **Aviso de pregador fora do quadro**, com botão para remover o trecho.
- **Precisão de milissegundos:** aproxime a linha do tempo com `Ctrl` + roda do mouse, arraste as bordas do que foi removido ou clique nele para digitar os tempos exatos. No vídeo final, o som é cortado no milissegundo escolhido e a imagem, no quadro mais próximo.
- **Tamanho das pausas:** o botão ao lado de **Remover pausas** define, em milissegundos, a partir de quanto um silêncio é removido e quanto dele fica.
- **Pausas de vários cortes de uma vez:** o botão **Pausas dos N marcados** tira os silêncios longos de todos os cortes marcados.
- **Por corte:** estilo da legenda, cor, volume e normalização (já vem ligada), título, descrição e hashtags separadas por vírgula, até 500 caracteres.
- **Quadro exato** gera o quadro atual pelo FFmpeg, e **Prova** renderiza uma versão leve do corte inteiro.
- **Desfazer e refazer**, com tudo salvo automaticamente.

### Tradução e dublagem
- **Vídeo em outro idioma:** na aba **Idioma** da edição, cada corte pode sair com legendas traduzidas, com voz dublada ou com os dois. Idiomas de destino: português, espanhol, inglês, francês, italiano e alemão.
- **Você revisa antes de renderizar:** cada frase aparece com o original ao lado. Mudar um texto refaz só a voz daquela frase, e um texto seu nunca é reescrito.
- **Voz no tempo da fala:** cada frase dublada começa junto com a original. Se ficar longa, a IA encurta o texto e a voz acelera no máximo 1,3x. Se ainda não couber, o app avisa e aquele corte não é renderizado.
- **Som original** mudo ou baixo, por trás da dublagem.
- **Duas opções de voz:** Gemini TTS ou um servidor local compatível com `POST /v1/audio/speech` da OpenAI.
- **Título, descrição e hashtags** também são traduzidos.

### Projetos
- Toda análise começa criando um projeto: uma pasta em `~/.semente/projects/` com o vídeo inteiro, a transcrição, os cortes sugeridos e as suas edições em JSON. Tudo é salvo sozinho.
- **Fila:** adicione outros vídeos enquanto um é transcrito. Um vídeo é baixado por vez, em paralelo com a transcrição, e você continua editando e renderizando. O que fica pronto entra na lista sem interromper seu trabalho.
- **Nome:** o lápis ao lado do projeto muda o nome dele. Deixar em branco traz de volta o título do vídeo.
- **Retomar:** se a análise parar no meio, **Continuar** segue de onde ela parou.
- **Exportar e importar:** **Exportar** gera um arquivo `.semente` com o projeto inteiro, vídeo incluído. **Importar projeto** o abre em outro computador. As chaves de API não vão no arquivo.
- **Arquivo local:** o vídeo é **movido** para a pasta do projeto. Ao apagar o projeto, ele volta para a pasta de origem.
- Projetos não expiram: ficam no computador até você apagá-los, e a lista mostra quanto espaço cada um ocupa.
- As mudanças feitas em **Configurações** ficam em `~/.semente/settings.json` e valem mais que o `.env`.

### Publicar no YouTube
- **Tudo de uma vez:** cada corte renderizado entra na aba **Publicar** com título, descrição e hashtags. Você define as datas, confere e envia todos com um clique. Eles ficam privados no YouTube até a hora programada.
- **Datas em lote:** escolha a data inicial, os dias da semana e os horários, e o app distribui os vídeos marcados nos horários livres. Cada data pode ser ajustada à mão.
- **Declarações:** promoção paga, conteúdo para crianças e conteúdo gerado por IA. Em cortes dublados, você precisa escolher a de IA.
- **Envio que continua:** se a internet cair ou o app fechar, o envio segue de onde parou, sem duplicar o vídeo.
- **Pasta do Drive (opcional):** com o Google Drive para computador, cada vídeo é copiado para `ano/mês/dia` da data de publicação.
- **Conexão:** é feita uma vez por canal, com um acesso gratuito do Google Cloud. O passo a passo está na própria aba. As chaves ficam em `~/.semente/publish/`, cifradas pelo Windows.
- **Limites:** a API permite 100 envios por dia por projeto do Google Cloud, e o YouTube tem um limite próprio por canal. Ao atingir um deles, a fila pausa.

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

- **Sincronia com a voz:** os tempos das palavras são ajustados ao som, e um bloco novo começa a cada pausa, a cada 1,5 s ou quando o texto não cabe em uma linha. O número de palavras configurado é o máximo por bloco.

### Cache da linha de comando (2 dias)
- No app, tudo fica no projeto. Na linha de comando, vídeos baixados, transcrições e propostas da IA ficam em `~/.cache/miscoshorts/` (configurável por `SEMENTE_CACHE_DIR` ou `MISCOSHORTS_CACHE_DIR`). A validade padrão é de **2 dias** (`CACHE_TTL_DAYS`), com limpeza automática do que expirou. Vídeos de projetos salvos são preservados.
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
├── installer/                       # Instalador do Windows (build.py, semente.iss)
├── scripts/                         # Atalhos legados (maker.py, gui.py, cutvideo.py)
├── tests/                           # Testes do engine
├── engine/                          # Engine Python
│   ├── core/
│   │   ├── config.py                # Settings, SubtitleStyle, VideoGrade e .env
│   │   ├── languages.py             # Idiomas de tradução
│   │   ├── user_settings.py         # Configurações alteradas no app
│   │   ├── projects.py              # Projetos salvos em disco
│   │   ├── package.py               # Exportar e importar projetos (.semente)
│   │   ├── cache.py                 # Cache com validade
│   │   └── timeparse.py             # Leitura e formatação de tempos
│   ├── media/
│   │   ├── download.py              # yt-dlp + cache de vídeo
│   │   ├── probe.py                 # Dimensões, fps e duração do vídeo
│   │   ├── transcribe.py            # faster-whisper, openai-whisper, whisper-server
│   │   ├── align.py                 # Ajusta os tempos das palavras ao som
│   │   ├── framing.py               # Enquadramento automático e avisos
│   │   ├── smartcrop.py             # Detecção e suavização
│   │   ├── waveform.py              # Forma de onda e silêncios
│   │   ├── tts.py                   # Voz: servidor local e Gemini
│   │   ├── dub.py                   # Áudio das frases e faixa dublada
│   │   └── srt.py                   # Leitura de SRT
│   ├── ai/
│   │   ├── llm.py                   # Prompt para pregações, Gemini/OpenAI/Anthropic, cache
│   │   ├── translate.py             # Tradução e encurtamento das frases
│   │   ├── heuristic.py             # Escolha de trechos sem IA
│   │   └── clips.py                 # Leitura, validação e ordenação
│   ├── edit/
│   │   ├── plan.py                  # Plano de edição
│   │   ├── sentences.py             # Frases do corte
│   │   ├── dubbing.py               # Encaixe das vozes no tempo e legendas traduzidas
│   │   ├── localize.py              # Traduz e dubla o que falta em cada corte
│   │   └── planner.py               # Proposta → plano (bordas, legendas, enquadramento)
│   ├── render/
│   │   ├── ffmpeg_render.py         # Render do plano, quadro exato e prova
│   │   ├── ass.py                   # Legendas .ass animadas
│   │   ├── color_grade.py           # Presets e filtros de cor, luz e nitidez
│   │   ├── captions.py              # Agrupamento e edição com sincronia de palavras
│   │   ├── subtitles.py             # Render Pillow (fallback MoviePy)
│   │   └── moviepy_render.py        # Fallback legado
│   ├── publish/
│   │   ├── publisher.py             # Lista de vídeos e fila de envio
│   │   ├── youtube.py               # Conexão do canal e envio retomável
│   │   ├── archive.py               # Cópia em ano/mês/dia
│   │   └── vault.py                 # Chaves cifradas
│   ├── interfaces/
│   │   ├── analysis_queue.py        # Fila de análises
│   │   ├── bridge.py                # Bridge NDJSON para Wails/Go
│   │   ├── cli.py                   # Linha de comando
│   │   └── tk_gui.py                # Interface Tkinter legada
│   └── assets/                      # Fonte Anton e modelo YuNet
└── desktop/                         # Aplicativo Wails (Go + Angular 22)
    ├── main.go                      # Janela e frontend embutido
    ├── app.go                       # Bindings Go, diálogos nativos e servidor de mídia
    ├── bridge.go                    # Ciclo de vida do processo Python
    ├── updater.go                   # Atualização automática
    ├── build/                       # Ícones e binários
    └── frontend/src/app/
        ├── core/                    # Modelos, BridgeService e utilitários
        ├── shared/components/       # Componentes reutilizados
        └── features/                # source, proposals, editor, transcript, settings
```

---

## Instalar o aplicativo (Windows)

1. Baixe o `Semente-Instalador-X.exe` na página de [versões](https://github.com/LuizFTS/semente/releases/latest).
2. Execute e siga os passos. Não pede administrador e já traz Python, FFmpeg e tudo o mais.

O instalador não tem assinatura digital, então o Windows pode mostrar "O Windows protegeu o computador". Clique em **Mais informações → Executar assim mesmo**.

- **Atualizações:** ao abrir, o app procura uma versão nova, baixa em segundo plano e mostra um aviso com o botão **Reiniciar e atualizar**. Nada é instalado sem o seu clique.
- **Vídeos prontos:** vão para a pasta `Vídeos\Semente`, que pode ser trocada em **Origem**.
- **Primeira transcrição:** baixa o modelo do Whisper, então demora mais.
- **Configurações:** tudo é feito dentro do app. O arquivo `.env` descrito abaixo só vale para quem roda a partir do código.

As próximas seções são para rodar ou modificar o projeto a partir do código.

---

## Pré-requisitos

### Para o engine Python / CLI
- **Python 3.10+**
- **FFmpeg** e **ffprobe** no `PATH` (recomendado build completo com `libass` / filtro `ass`)
- **[Deno](https://deno.com)** no `PATH`, usado pelo `yt-dlp` para baixar do YouTube
- Opcional: um servidor de IA local compatível com a API da OpenAI (Ollama, LM Studio, llama.cpp) ou uma chave de API do **Google Gemini**, da **OpenAI** ou da **Anthropic**. Sem nenhum deles, use o modo sem IA.

### Adicional para compilar o app desktop (Wails + Angular)
- **Go 1.26+**
- **Node.js 22.22.3+, 24.15+ ou 26+** e `npm`
- **Wails CLI v2:**
  ```powershell
  go install github.com/wailsapp/wails/v2/cmd/wails@latest
  ```
- No Windows, o runtime WebView2 já vem integrado no Windows 10/11.

---

## Instalação a partir do código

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

O executável será gerado em `desktop/build/bin/semente.exe`. Ele usa o engine e o `.venv` desta pasta, então não funciona se for movido para fora do projeto, e não se atualiza sozinho. Para gerar um instalador, veja [Desenvolvimento](#desenvolvimento).

### 4. Configurar a IA

Em **Configurações → Inteligência Artificial**, escolha uma opção:

- **IA local:** informe o endereço do servidor (com ou sem `/v1`) e o modelo. Os botões preenchem o endereço padrão de cada programa, e **Testar conexão** confirma se o servidor responde. Outros servidores também funcionam, mesmo os que não listam modelos: basta aceitarem `POST /v1/chat/completions` no formato da OpenAI.

  | Programa | Endereço |
  |---|---|
  | Ollama | `http://localhost:11434/v1` |
  | LM Studio | `http://localhost:1234/v1` |
  | llama.cpp (`llama-server`) | `http://localhost:8080/v1` |

- **IA externa (via API):** escolha o provedor (Google Gemini, OpenAI ou Anthropic) e informe a chave de API. Cada provedor guarda a própria chave e o próprio modelo. Com OpenAI e Anthropic, **Testar conexão** também preenche a lista de modelos da sua conta. O uso é cobrado pelo provedor.
- **Sem IA:** nada a configurar.

Na CLI, use o `.env`:

```env
CEREBRO_BACKEND=openai
OPENAI_BASE_URL=http://localhost:11434/v1
OPENAI_MODEL=nome-do-modelo
```

Para uma IA externa, use `CEREBRO_BACKEND=gemini`, `openai-cloud` ou `anthropic`, com a chave correspondente (veja [Variáveis de ambiente](#variáveis-de-ambiente)).

Na IA local, a transcrição vai em blocos de 10.000 letras, cerca de 5 mil tokens cada um, um pedido por vez. Se o contexto do modelo for menor que 8 mil tokens, diminua `MAX_TRANSCRIPT_CHARS`. Cancelar a análise fecha a conexão, para o servidor parar de gerar.

### 5. Configurar a voz (opcional)

Para dublar, abra **Configurações → Voz e tradução**, escolha o idioma e quem gera a voz, e clique em **Testar voz**:

- **Gemini:** usa a mesma chave de API da IA. A dublagem consome a sua cota.
- **Servidor local:** informe o endereço. O servidor precisa aceitar `POST /v1/audio/speech` no formato da OpenAI e devolver WAV. Se ele também responder em `GET /v1/voices`, o app mostra a lista de vozes; senão, digite o nome da voz.

Traduzir precisa de uma IA (local ou externa). Com **Sem IA**, o app só dubla frases que já têm texto.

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

Para traduzir um vídeo:
1. Em **Origem**, escolha o **Idioma do vídeo** (ou **Automático**) antes de analisar. O idioma errado estraga a transcrição.
2. Em **Edição → Idioma**, marque **Traduzidas**, **Dublado** ou os dois e clique em **Traduzir e dublar**. Se uma frase ficou longa ou picada, use **Dividir** ou **Juntar com a próxima** nela. Na linha do tempo, cada frase traduzida é uma barra: arraste-a para mudar o tempo.
3. Confira as frases, ouça a prévia e renderize. **Usar nos cortes marcados** repete as escolhas nos outros cortes; o que faltar é traduzido e dublado antes do render.

Quando precisar:
- **Propostas:** lista dos trechos com nota e motivo, para marcar, ajustar ou adicionar cortes. **Renderizar direto** pula a prévia.
- **Transcrição:** corrige o texto do vídeo inteiro. As correções chegam às legendas.
- **Configurações:** IA, Whisper e o visual padrão de todos os cortes.

Atalhos da aba **Edição**:

| Tecla | Ação |
|---|---|
| `Espaço` | Reproduzir ou pausar |
| `I` / `O` | Marcar o início ou o fim do corte na posição atual |
| `←` / `→` | Voltar ou avançar 1 segundo (com `Shift`, cerca de 1 quadro; com `Ctrl`, 1 milissegundo) |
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
semente video.mp4 --min-score 8.0
semente video.mp4 --backend none -n 3
semente --help
```

Por padrão, a CLI seleciona todos os trechos que alcançam a nota mínima (`--min-score`, padrão `8.5`). Use `-n N` (`--count N`) para pegar apenas os N melhores, independente da nota.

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
| `CEREBRO_BACKEND` | `gemini` | `openai` (local: Ollama, LM Studio, llama.cpp), `gemini`, `openai-cloud` (API da OpenAI), `anthropic` ou `none` (sem IA) |
| `GEMINI_API_KEY` | - | Chave da API Gemini (`GOOGLE_API_KEY` também é aceita) |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Modelo Gemini |
| `OPENAI_BASE_URL` | `http://localhost:11434/v1` | Endpoint compatível com OpenAI |
| `OPENAI_MODEL` | `qwen3:30b` | Nome do modelo no servidor local/remoto |
| `OPENAI_API_KEY` | `none` | Chave, se exigida pelo servidor |
| `OPENAI_CLOUD_API_KEY` | - | Chave da API da OpenAI |
| `OPENAI_CLOUD_MODEL` | `gpt-6.2-sol` | Modelo da OpenAI |
| `ANTHROPIC_API_KEY` | - | Chave da API da Anthropic |
| `ANTHROPIC_MODEL` | `claude-opus-5-6` | Modelo da Anthropic |
| `MIN_CLIP_SCORE` | `8.5` | Nota mínima para um trecho ser sugerido, de 0 a 10 |
| `MAX_TRANSCRIPT_CHARS` | `400000` (externa) / `10000` (local) | Limite de caracteres por bloco |

### Tradução e voz (só no app)
| Variável | Padrão | Descrição |
|---|---|---|
| `TRANSLATE_LANGUAGE` | `pt-BR` | Idioma de destino: `pt-BR`, `es`, `en`, `fr`, `it` ou `de` |
| `TTS_BACKEND` | `gemini` | `gemini` ou `server` (servidor local) |
| `GEMINI_TTS_MODEL` / `GEMINI_TTS_VOICE` | `gemini-3.8-flash-tts` / `Charon` | Modelo e voz do Gemini (usa `GEMINI_API_KEY`) |
| `TTS_BASE_URL` | `http://127.0.0.1:8085/v1` | Endereço do servidor de voz |
| `TTS_MODEL` / `TTS_VOICE` | - | Modelo e voz do servidor (vazio = automático) |
| `TTS_API_KEY` | `none` | Chave, se o servidor pedir |

### Transcrição, cache e projetos
| Variável | Padrão | Descrição |
|---|---|---|
| `WHISPER_ENGINE` | `faster-whisper`, se instalado | `faster-whisper` ou `openai-whisper` |
| `WHISPER_MODEL` | `base` | `tiny`, `base`, `small`, `medium`, `large-v3`, `turbo` |
| `WHISPER_LANGUAGE` | auto | Idioma falado (ex.: `pt`) |
| `USE_WHISPER_API` | `false` | Usa servidor `whisper.cpp` |
| `WHISPER_API_URL` | `http://localhost:9191/inference` | Endpoint do `whisper-server` |
| `SEMENTE_CACHE_DIR` | `~/.cache/miscoshorts` | Pasta de cache (`MISCOSHORTS_CACHE_DIR` como fallback) |
| `CACHE_TTL_DAYS` | `2` | Validade em dias do cache da linha de comando (projetos não expiram) |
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
| `SUBTITLE_POP_SCALE` | `1.12` | Intensidade da animação: tamanho inicial da palavra (`1` a `1.5`) |
| `SUBTITLE_POP_MS` | `130` | Duração da animação em milissegundos (`40` a `600`) |
| `SUBTITLE_SHADOW` | `true` | Sombra suave |
| `SUBTITLE_PILL` | `false` | Caixa de destaque atrás da palavra ativa |

---

## Arquivos gerados

Cada execução salva em `output/`, ou em `Vídeos\Semente` no app instalado (a pasta pode ser trocada em **Origem**):
- `<título do corte>.mp4`: vídeo vertical pronto para upload.
- `<título do corte>.json`: título, descrição, hashtags, motivo, nota e tempos do trecho.
- `<título do vídeo>-transcricao.txt`: origem e transcrição completa, atualizada quando você edita na aba **Transcrição**.

Um vídeo já renderizado não é sobrescrito: o próximo com o mesmo título recebe um número no fim. A exceção é a CLI com `-o`, que grava exatamente no arquivo informado.

---

## Solução de problemas

- **Erro de FFmpeg / `ass` não encontrado:** instale um build completo do FFmpeg (ex.: Gyan.FFmpeg full build no Windows) com suporte a `libass` e confirme com `ffmpeg -filters`.
- **Transcrição lenta na CPU:** troque `WHISPER_MODEL` para `small` (ou `tiny`/`base`) e defina `WHISPER_LANGUAGE=pt`.
- **A IA local não responde:** use **Testar conexão** em **Configurações**. O servidor precisa estar rodando, e o endereço costuma terminar em `/v1`. O teste corrige sozinho um endereço sem `/v1` ou com `/chat/completions` no fim.
- **A transcrição de um vídeo em inglês saiu sem sentido:** o idioma estava fixo em português. Escolha o **Idioma do vídeo** em **Origem** e analise de novo.
- **“Não cabe: encurte” em uma frase dublada:** diminua o texto dela na aba **Idioma** ou estenda o fim do corte.
- **O vídeo não toca na prévia:** formatos que o WebView2 não abre são convertidos para uma cópia leve só do trecho. O render continua usando o original.
- **Timeout na API do Gemini:** o timeout é de 120s para evitar travamento infinito. Clique em **Continuar** no projeto: o vídeo e a transcrição já estão guardados nele.
- **Ícone antigo na barra de tarefas (Windows):** feche eventuais executáveis `-dev.exe` antigos e abra `desktop/build/bin/semente.exe` (ou reinicie `wails dev`).

---

## Desenvolvimento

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

Os testes não usam seus projetos nem o seu cache. Os comandos `go` precisam do frontend compilado, porque o app o embute. O CI roda tudo isso em cada pull request.

### Publicar uma versão

Cada commit na `main` vira uma versão nova: o GitHub Actions testa, gera os instaladores e publica em [Releases](https://github.com/LuizFTS/semente/releases). Commits que só mudam documentação não publicam nada.

- **Número da versão:** `X.Y` vem de `engine/__init__.py`, e o último número cresce sozinho a cada publicação.
- **Tamanho da atualização:** quem já tem o app baixa só o que muda entre versões. O instalador completo só é baixado de novo quando mudam `installer/runtime.json` ou `installer/requirements.txt` (Python, FFmpeg, Deno e bibliotecas).
- **YouTube parou de baixar?** Cada publicação leva o `yt-dlp` mais recente. Rode o workflow **Release** pelo botão **Run workflow**, sem precisar de commit.
- **O repositório precisa ser público** para os apps instalados encontrarem as atualizações.

Para gerar os instaladores no seu computador (ficam em `dist/release/`):

```powershell
python installer/build.py --version 0.3.0
```

O que já foi feito e o que vem depois está em [docs/ROADMAP.md](docs/ROADMAP.md).

---

## Créditos e licença

Desenvolvido por **Luiz Tosta**. O motor base evoluiu a partir do projeto original open source [miscoshorts-ai](https://github.com/JoaquinRuiz/miscoshorts-ai) de **Joaquín Ruiz**.

Distribuído sob [licença MIT](LICENSE). Componentes de terceiros mantêm as próprias licenças:
- Fonte Anton: [SIL Open Font License](engine/assets/fonts/OFL.txt).
- Detector de rosto YuNet: [MIT](engine/assets/models/YUNET-LICENSE.txt).
- [JASSUB](https://github.com/ThaUnknown/jassub) (`libass` no navegador), instalado pelo npm e embutido no app compilado: código sob MIT; as bibliotecas compiladas nele têm licenças próprias, incluindo LGPL 2.1. A lista completa do que vai no instalador está em [installer/licenses/TERCEIROS.txt](installer/licenses/TERCEIROS.txt).
