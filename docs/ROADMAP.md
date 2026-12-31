# Roadmap do Semente

Escrito em 29/12/2026. **Situação: fases 0, 1 e 2 implementadas, e o instalador da fase 5 também. O restante está em aberto.**

As seções 1 e 2 descrevem o projeto como ele era antes dessas fases. As medições foram feitas em um PC com encoder `h264_amf` e um vídeo real: EBD, 1080p a 60 fps, 1h29.

## 1. A ideia central

Hoje o fluxo é: baixar → transcrever → IA escolhe → renderizar. O que se propõe é um **estúdio de edição** entre a escolha e o render: o corte já aparece pronto, e você só corrige o que quiser.

O obstáculo é que hoje **o corte pronto não existe antes do render**. É dentro de `render_clip_ffmpeg` que o programa decide as bordas finais, o enquadramento e a quebra das legendas, e tudo é descartado quando o MP4 sai. Não há o que mostrar nem o que editar.

A mudança que viabiliza o resto é separar decidir de executar:

```text
HOJE     proposta ──► [ render: decide tudo + executa ] ──► mp4

NOVO     proposta ──► planejar ──► PLANO DE EDIÇÃO ──► renderizar ──► mp4
                                        ▲
                                        └── estúdio: você vê e corrige
```

O **plano de edição** é um JSON salvo em disco com tudo o que define o corte. A IA e os algoritmos preenchem, você altera, e o render obedece sem decidir nada.

## 2. O que encontrei

### O que já está bom e será reaproveitado

- As legendas saem de um arquivo `.ass`, que também pode ser desenhado na tela. Isso permite um preview fiel.
- O servidor de mídia em Go já entrega o vídeo original com avanço e retrocesso (`/source`).
- O rastreamento do pregador é um bom ponto de partida: no trecho testado, teve sinal em 29 de 31 amostras (22 por rosto ou corpo, 7 por movimento) e isolou o slide do canto.
- O motor em Python está bem dividido em módulos.

### Problemas que afetavam o estúdio

Todos os sete foram resolvidos nas fases 0 a 2.

| # | Problema | Evidência |
|---|---|---|
| 1 | **O render ignora seu ajuste manual de fim.** Com o "Ajuste fino às palavras" ligado, que é o padrão, ele reencaixa a borda na pontuação mais próxima. | No corte 1683,5 s → 1729,9 s, mover o fim para qualquer ponto entre −2 s e +1 s gerou o mesmo final: 1730,33 s. `ffmpeg_render.py:419` |
| 2 | **Edições se perdem.** Se você altera um trecho em Propostas e troca de aba ou renderiza sem clicar em "Aplicar alterações", a mudança some sem aviso. | `proposals-view.ts`, `app.ts` (`runRender`) |
| 3 | **Nada é salvo entre sessões.** Fechar o app perde propostas e configurações. | Não existe comando para salvar; o estado vive só na memória |
| 4 | **O cache expira em 2 dias.** O vídeo de 1,07 GB baixado em 24/12 já venceu: analisar a mesma URL hoje baixa tudo de novo. | `cache.py`, `download.py` |
| 5 | **Um render novo sobrescreve o anterior.** O nome padrão é sempre `short_con_subs.mp4`. | `app.go:378`, opção `-y` em `ffmpeg_render.py:514` |
| 6 | **Cancelar libera a tela antes da hora.** A tarefa ainda está rodando, e a próxima ação falha com "Já existe uma tarefa em andamento". | `bridge.py:486-489` |
| 7 | **Só roda uma tarefa por vez**, e a tela não recebe os tempos de cada palavra. O estúdio precisa das duas coisas. | `bridge.py` (`_run_job`, evento `analyzed`) |

### Outros problemas

Os itens 8, 9 e 12 foram resolvidos. O 10 também, exceto por testes das telas do app. O 11 melhorou (veja a fase 0), e o 13 foi resolvido pelo instalador (fase 5).

| # | Problema | Evidência |
|---|---|---|
| 8 | **O backend OpenAI/Ollama está quebrado no ambiente atual.** O pacote `openai` 3.x passou a usar `httpx2` e recusa o timeout que o código envia. O Gemini não é afetado. | `llm.py:126`; 3 testes falham com `TypeError` |
| 9 | **4 de 100 testes falham.** Três são do item 8; o quarto não considera o respiro automático nas bordas. | `pytest` |
| 10 | **O render principal e a bridge não têm nenhum teste.** O teste de render cobre apenas o MoviePy. Frontend e Go também não têm testes, e não há CI. | `tests/`, `.github/workflows` vazio |
| 11 | **O ajuste de cor consome a maior parte do render**, porque roda depois da ampliação para 1080×1920. | 8 s de vídeo: 7,3 s com cor, 2,3 s sem |
| 12 | **O zoom dinâmico anda em degraus**, não de forma contínua. | Teste com imagem parada: 4 saltos em 240 quadros, em vez de movimento constante |
| 13 | **O `.exe` só funciona dentro da pasta do projeto**, com o `.venv` ao lado. | `bridge.go` (`findProjectRoot`) |

### Um exemplo real do que o estúdio resolve

A IA propôs um corte de 1683,5 s a 1729,9 s. Por volta de 1708 s o pregador anda para a esquerda e **sai do quadro da câmera**: são cerca de 4 segundos em que o vídeo mostra só a parede. Hoje isso só se descobre depois do render. No estúdio, haveria um aviso na linha do tempo, e você poderia encerrar o corte antes (fase 2), remover só esse pedaço ou mostrar o slide no lugar (fase 3).

## 3. Arquitetura proposta

### Plano de edição

O formato em uso está em [engine/edit/plan.py](../engine/edit/plan.py). Este foi o esboço inicial, que inclui itens da fase 3 (`dividido`, `overlays`):

```jsonc
{
  "version": 1,
  "cuts": [{ "in": 1683.31, "out": 1707.80 }],   // vários itens = trechos removidos no meio
  "framing": {
    "mode": "seguir",                // seguir | fixo | dividido | fundo desfocado
    "keyframes": [{ "t": 1683.3, "x": 0.46, "zoom": 1.0, "origin": "auto" }]
  },
  "captions": { "style": {}, "blocks": [{ "words": [{ "t0": 1683.3, "t1": 1683.6, "text": "Deus" }] }] },
  "grade": {}, "audio": {}, "overlays": [],
  "meta": { "title": "", "description": "", "hashtags": [] },
  "warnings": [{ "type": "fora_do_quadro", "from": 1708.0, "to": 1712.0 }]
}
```

Duas regras sustentam o formato:

1. **Todos os tempos são do vídeo original.** Mudar o início do corte não desloca legendas nem enquadramento.
2. **Cada valor registra se veio do automático ou de você** (`origin`). Refazer o automático nunca apaga uma correção manual.

### Como o preview fica fiel

| Camada | No estúdio, ao vivo | No render final | Fidelidade |
|---|---|---|---|
| Vídeo e corte | `<video>` original movido pelos keyframes | filtro `crop` | Igual na posição |
| Legendas | JASSUB (libass no navegador) lendo o mesmo `.ass` | libass no FFmpeg | Praticamente idêntica |
| Cor | Aproximação na tela | filtros do FFmpeg | Aproximada |

Dois botões cobrem a diferença que sobra:

- **Quadro exato:** o FFmpeg gera o quadro atual com tudo aplicado, em cerca de 0,4 s.
- **Prova:** render leve do corte inteiro. Levou 12,5 s para um corte de 55 s.

Gerar a prova a cada alteração seria mais simples, mas imporia 5 s de espera por ajuste. Por isso ela fica como conferência, e não como preview principal.

### Projeto salvo

Cada vídeo analisado vira um projeto em disco, com transcrição, propostas e planos, salvo automaticamente. O vídeo de um projeto aberto não expira com o cache.

## 4. Fases

O esforço é o meu tempo estimado para escrever e testar. Não inclui a sua validação com vídeos reais, que deve ditar o ritmo.

| Fase | Entrega | Situação ou esforço | Depende de |
|---|---|---|---|
| 0 | Base confiável | Feita | — |
| 1 | Plano de edição e projetos salvos | Feita | 0 |
| 2 | Estúdio de edição | Feita | 1 |
| 3 | Edição avançada | ~40 min | 2 |
| 4 | Escolha de trechos melhor | ~30 min | 1 |
| 5 | Exportação e distribuição | Instalador feito; falta o resto | 2 |

### Fase 0: base confiável ✔

- [x] Corrigir o backend OpenAI/Ollama (item 8) e deixar todos os testes passando.
- [x] Cancelar só libera a tela quando a tarefa realmente parar (6).
- [x] Nome de saída a partir do título do corte, sem sobrescrever (5).
- [x] Salvar configurações (3).
- [x] Aplicar cor antes da ampliação (11).
- [x] Testes para o render FFmpeg e para a bridge, e CI no GitHub (10).

**Meta de velocidade atingida só em parte.** A meta era renderizar 8 s de vídeo em menos de 4 s. Com o zoom dinâmico desligado, leva 3,8 s; com ele ligado, que é o padrão, leva 5,6 s (antes eram 7,3 s). O zoom sem degraus (12) custa mais que o antigo.

### Fase 1: plano de edição e projetos ✔

- [x] Separar planejar de renderizar. O ajuste automático de bordas só acontece no planejamento (1).
- [x] Salvar, listar e reabrir projetos (3, 4).
- [x] Bridge com pedidos rápidos (quadro, legendas) independentes da tarefa pesada (análise, render), e com os tempos de cada palavra (7).
- [x] CLI usando o mesmo caminho do app.
- [x] JASSUB dentro do app e zoom sem degraus (12).

### Fase 2: estúdio de edição ✔

Aba **Edição**, entre Propostas e o render. A aba "Estúdio" passou a se chamar **Origem**, para não confundir.

- [x] **Bordas:** arrastar início e fim. O valor escolhido é respeitado.
- [x] **Legendas:** corrigir palavra, mover, juntar, dividir ou ocultar blocos, e mudar o estilo só naquele corte.
- [x] **Enquadramento:** arrastar o quadro sobre o vídeo ou voltar ao automático.
- [x] **Cor, áudio e metadados** por corte. Legenda e cor podem valer para todos os cortes ou só para um.
- [x] **Desfazer/refazer**, salvamento automático e atalhos.
- [x] **Guias da área coberta pelos botões** do Shorts.
- [x] **Aviso de pregador fora do quadro**, com botão para remover o trecho.
- [x] **Quadro exato** e **Prova**.

Mudança em relação à proposta: não existe o passo **Aprovar**. O corte abre pronto e um clique renderiza.

Antecipados das fases seguintes: remover pausas, volume normalizado e detector YuNet. Também entraram a escolha de trechos sem IA e a configuração do servidor de IA local.

### Fase 3: edição avançada

- [ ] **Cortar pelo texto:** apagar uma frase da transcrição remove o trecho do vídeo.
- [x] **Remover pausas** com um clique, medindo o silêncio no áudio.
- [ ] **Layout dividido:** pregador em cima, slide embaixo. O slide já é detectado, mas hoje só para ser evitado.
- [ ] **Título de abertura, logo da igreja e cartão de versículo.**
- [ ] **Modelos de estilo** salvos por igreja ou canal.
- [x] **Volume normalizado**, opcional em cada corte.
- [x] **Tradução e dublagem** por corte: legendas traduzidas e voz do Gemini ou de um servidor local, frase a frase, com revisão antes do render.

### Fase 4: escolha de trechos melhor

Vale a decisão 3: automatizar sem IA ou com a IA local. Os itens que dependem de IA só entram se fizerem falta.

- [ ] A IA escolhe **frases numeradas**, e não segundos. Isso elimina tempos inventados e frases cortadas.
- [ ] **Duas passagens:** a primeira levanta candidatos; a segunda critica gancho, conclusão e fidelidade bíblica, com nota explicada.
- [ ] **Imagem na nota:** penalizar trechos com o pregador fora do quadro.
- [ ] **Pedidos em linguagem natural** no estúdio: "deixe com 30 s", "comece no versículo", "3 opções de título".
- [x] **Detector de rosto YuNet** no lugar do Haar.
- [ ] Detecção de troca de câmera.
- [ ] **Prompt configurável** por tipo de conteúdo: pregação, estudo, podcast.

### Fase 5: exportação e distribuição

- [ ] Fila de render em segundo plano, para editar um corte enquanto outro renderiza.
- [ ] Formatos 1:1 e 16:9, `.srt` e capa.
- [x] Instalador que não dependa da pasta do projeto (13), com atualização automática a cada commit na `main`.
- [ ] Assinatura digital do instalador, para o Windows não mostrar o alerta de segurança.
- [ ] Aposentar MoviePy e a interface Tkinter, que tem 1.687 linhas e não terá o estúdio.
- [ ] Opcional: publicação direta no YouTube.

## 5. Riscos

| Risco | Como reduzir |
|---|---|
| A legenda no app difere do MP4 | Prova técnica na fase 1, antes de construir a tela. Alternativa: usar a Prova em 360p como preview |
| Vídeo longo trava ao navegar | Gerar uma cópia leve só do trecho em edição |
| Arquivos `.mkv` ou HEVC não abrem no app | A mesma cópia leve resolve; já existe algo parecido em `GeneratePreview` |
| O estúdio vira um editor completo e nunca fica pronto | A fase 2 só corrige o que o automático fez. Criação fica para a fase 3 |

## 6. Decisões

### Tomadas

| # | Pergunta | Decisão |
|---|---|---|
| 1 | O estúdio é obrigatório? | **Não.** Ele abre com o resultado pronto: está bom, renderiza |
| 2 | O app será distribuído? | **Sim**, por instalador no GitHub, com atualização automática |
| 3 | Como automatizar? | Sem IA ou com uma IA local, configurada por um endereço. Sem criar mais recursos que dependam de IA. **Exceção:** traduzir e dublar, que não existem sem IA, são opcionais e também funcionam com servidores locais |

### Em aberto

| # | Pergunta | Recomendação |
|---|---|---|
| 4 | O MoviePy e o Tkinter podem sair? | **Sim**, na fase 5. Até lá ficam congelados |
| 5 | Por quanto tempo guardar os vídeos dos projetos? | Até o projeto ser apagado, que é como funciona hoje. Falta mostrar o espaço ocupado |
| 6 | O que vem agora: fase 3, 4 ou 5? | **Fase 3**, começando pelo corte por texto e pelo layout dividido |
