# Aba Publicar

**Por quê:** publicar 20 cortes em dias e horários diferentes exige repetir, vídeo por vídeo, o envio ao Drive, o envio ao YouTube, a cópia dos textos, as declarações e o agendamento. O Semente já tem quase todos esses dados.

## O que muda para quem usa

- Cada corte renderizado entra na aba **Publicar** com título, descrição e hashtags. Um botão traz os que já estavam na pasta de saída.
- As datas são definidas na hora: uma a uma, ou em lote (data inicial, dias da semana e horários). Horários já ocupados são pulados, e horários passados ou repetidos geram aviso.
- Declarações: promoção paga "não", infantil "não", IA "não". Corte dublado exige escolher a de IA.
- Uma conferência final e um clique enviam tudo, em fila, como privado e agendado.
- Com uma pasta do Drive escolhida, o vídeo é copiado para `ano/mês/dia` da **data de publicação** assim que ela é definida. Se a data mudar antes do envio, a cópia muda de pasta.
- Vários canais, cada um com o próprio acesso do Google.

## Fora da primeira versão

Mudar a data ou apagar depois do envio (exigiria permissão para editar e apagar vídeos), miniaturas, playlists e outras redes.

## Abordagens consideradas

1. **Envio direto pela API do YouTube, Drive como cópia local (escolhida).** Elimina todos os passos repetidos.
2. Só pastas automáticas e botões de copiar. Mais simples, mas o envio e o agendamento continuam manuais.
3. Automatizar o navegador no YouTube Studio. Quebra a cada mudança do site e põe a conta em risco.

## Regras

- **Nunca duplicar:** o endereço da sessão de envio é salvo antes do primeiro byte, e uma retomada pergunta ao YouTube o que já chegou. Se a sessão expirar depois do último byte, o app pede para conferir no Studio em vez de reenviar.
- **Nunca publicar na hora por engano:** `privacyStatus` é sempre `private`, e o horário é conferido antes e durante o envio. O YouTube publica na hora quando a data já passou.
- **Queda de internet:** tenta de novo sozinho. Limite diário ou acesso revogado: pausa a fila e diz o motivo.
- **Segredos:** chave do cliente, acesso ao canal e sessão de envio são cifrados pelo Windows (DPAPI), ficam em `~/.semente/publish/` e nunca vão para a tela, o log ou o projeto exportado.
- **Permissões pedidas:** enviar vídeos (`youtube.upload`) e ler o nome do canal (`youtube.readonly`).
- **Drive:** só move a cópia que o próprio app criou. Pastas de ano, mês e dia já existentes são reaproveitadas ("01", "1", "01 - Janeiro", "Janeiro").

## Partes

| Arquivo | Papel |
|---|---|
| `engine/publish/vault.py` | Cifrar e decifrar segredos |
| `engine/publish/youtube.py` | Conexão do canal e envio retomável |
| `engine/publish/archive.py` | Pasta do dia e cópia |
| `engine/publish/publisher.py` | Lista, validação e fila de envio |
| `features/publish/publish-view.ts` | A aba |
| `core/utils/publish.ts` | Distribuição de horários e avisos |
