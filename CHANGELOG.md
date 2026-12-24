# Changelog

O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e o projeto
usa [versionamento semântico](https://semver.org/lang/pt-BR/).

## [Não lançado]

## [2.0.0] — 2026-12-24

O VideoEditor deixou de ser só o corte bruto: a mesma gravação agora vira vídeo final, reels,
thumbnails e pacote de publicação.

### Adicionado
- **Reels verticais** (`reels`): 1080x1920 a partir de um SPEC em JSON, com rosto seguido,
  legenda palavra por palavra, cenas, comparações, memes, números gigantes, faixa de assunto e
  música que entra no drop. `reels-contexto` busca imagens e vídeos livres no Pexels e no
  Wikimedia Commons e guarda os créditos; `reels-sugerir` propõe cenas a partir da fala.
- **Limpeza de tropeços** (`tropecos`): acha repetições, recomeços e takes refeitos e confere
  por transcrição que nenhuma palavra se perdeu.
- **Transcrição literal** opcional com CrisperWhisper, num ambiente separado.
- **Montagem por roteiro** (`python -m video_editor.montagem`), com corte no silêncio real.
- **Acabamento** (`acabar`, `finish audio`, `finish whoosh`): um só encode, voz masterizada em
  −14 LUFS com perfil natural, whoosh discreto nas trocas de cena, legenda e capítulos.
- **Produção de ponta a ponta** (`produzir`), que retoma de onde parou.
- **Auditoria** do vídeo final (`auditar`) e **prévia única** (`previa`) com antes e depois de
  cada decisão.
- **Thumbnails** (`thumbs`), **capítulos** (`capitulos`) e **pacote de publicação**
  (`publicacao`), que nunca envia nada.
- **Análise do YouTube** (`analytics`), somente leitura, com curva de retenção.
- **Sugestões editoriais** por uma assinatura do OpenCode, além do Gemini.
- Sinais de rosto e gesto (`visao`), glossário de nomes, detector de voz de fundo, registro de
  decisões (`ledger`) e tempo gasto por etapa (`desempenho`).

### Alterado
- O export roda em lotes paralelos e usa o NVENC com um preset mais rápido.
- A lista de exports e as demais telas do Studio deixaram de conferir o disco milhares de vezes
  por chamada.
- O instalador do Windows passa a incluir as fontes dos reels.

### Corrigido
- A ausência na frente da câmera funciona em gravação de tela com a webcam num canto.
- Com o FFmpeg 8.0, reels e vídeo final saem com a duração exata.

## [1.2.0] — 2026-10-30

### Adicionado
- Instalador para Windows (`VideoEditor-Setup-*.exe`): instala por usuário, sem
  administrador, com Python e FFmpeg embutidos, atalho no menu Iniciar e componente opcional
  de aceleração NVIDIA. Gerado pelo GitHub Actions a cada release.
- **Configurações → Encerrar o estúdio** na versão instalada.
- Escolher qualquer vídeo do computador pelo diálogo nativo do sistema (**Novo corte →
  Escolher vídeo no computador…**) e trocar a pasta de vídeos nas Configurações.
- "O estúdio está pronto?": checagem de FFmpeg, placa de vídeo, modelo e espaço em disco,
  com download do modelo e barra de progresso na primeira vez. Sem placa NVIDIA, o modelo
  `small` é escolhido.
- Modo simples (padrão) que esconde edição experimental, avaliação, briefing e medição de
  tempo; **Configurações → Interface** liga o modo avançado.

### Mudado
- Instalado numa pasta somente leitura (ou com `VIDEOEDITOR_INSTALLED`), o editor guarda
  cortes, configurações e `PERSONA.md` em `%LOCALAPPDATA%\VideoEditor`.
  `VIDEOEDITOR_DATA_DIR` define outra pasta.

### Corrigido
- `start-studio.cmd` chama o `start-studio.local.cmd` pelo caminho completo (alguns Windows
  não executam comandos da pasta atual).

## [1.1.0] — 2026-10-30

### Adicionado
- Transcrição padrão com `large-v3-turbo` (mais precisa e tão rápida quanto o `small`).
- Detecção de tomadas repetidas inteiras ("a última fica"), sempre como sugestão, mostrando
  o conteúdo que só existe nas tomadas descartadas.
- Detecção de cadeira vazia (presença visual) com evidência em imagem.
- Ritmo mais natural: sobras de silêncio entre cortes somem e pausas expressivas variam.
- Relatório de naturalidade da edição: `python cli.py report JOB_ID`.
- Nova interface: Filmoteca com posters e pendências, editor com fila de decisões, timeline
  com waveform, zoom e seleção por arrasto, atalhos de teclado e painel "Finalizar para o
  CapCut" (MP4 + SRT + marcadores).
- Documentos da comunidade, CI e avisos de terceiros.

### Mudado
- O perfil do canal e o `PERSONA.md` passam a ser locais (fora do Git); veja
  `PERSONA.example.md`.
- O Docker publica a porta só em `127.0.0.1`.

### Removido
- Artefatos internos de pesquisa e avaliação.

## [1.0.0] — 2026-10-19

- Primeira versão.
