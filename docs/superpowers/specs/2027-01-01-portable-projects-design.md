# Projetos completos, pausas em lote e legendas mais curtas

Aprovado em 01/01/2027. Objetivo: o trabalho nunca se perde, pode ir para outro computador e exige menos ajustes manuais.

## Decisões

1. **Projeto desde o início.** Criado ao clicar em "Transcrever e analisar", em `<dados>/projects/<id>/`: vídeo, `transcript.json`, `project.json` (sugestões e edições), dublagens e o cache de transcrição e notas da IA. Nada expira. Se a análise parar, a lista oferece "Continuar", que retoma do ponto já concluído.
2. **Vídeo dentro do projeto.** Downloads vão direto para a pasta. Um arquivo local é **movido** (escolha do usuário), só depois de confirmado que é um vídeo. Apagar o projeto devolve o arquivo à pasta original. Projetos antigos: o vídeo que estava no cache passa para o projeto ao abrir; um arquivo local de projeto antigo só é movido em uma nova análise.
3. **Exportar e importar.** Um arquivo `.semente` (zip) com tudo, sem chaves de API nem caminhos do computador. O estilo global em uso vai junto.
4. **Salvamento automático** de todo ajuste, inclusive correções da transcrição. O histórico do Ctrl+Z vale só com o app aberto.
5. **Remover pausas dos selecionados**, com progresso e desfazer por corte.
6. **Normalizar volume** já ligado nos cortes novos. Os existentes ficam como estão.
7. **Legendas.** Palavras alinhadas ao som; o bloco fecha com pausa acima de 0,3 s, 1,5 s de duração ou quando não cabe em uma linha. O número de palavras é o máximo. Legendas editadas à mão não mudam, e cortes traduzidos mantêm o tempo das palavras.
8. **Hashtags** separadas por vírgula, o máximo que couber em 500 caracteres, contando vírgulas e espaços.

## Fora do escopo

Nuvem, histórico do Ctrl+Z salvo em disco, remoção automática de pausas sem clique.

## Abordagens

- **Projeto em pasta e exportação em zip (escolhida):** reaproveita o que existe; o vídeo continua legível pelo FFmpeg e pelo preview.
- Um arquivo único sempre aberto: exigiria extrair gigabytes a cada abertura.
- Manter o vídeo no cache com prazo maior: não resolve exportação nem perda.
