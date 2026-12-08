# Análise do YouTube (`cli.py analytics`)

Módulo **somente leitura** para coletar métricas do seu canal (vídeos longos e Shorts) e gerar relatórios práticos em português. Nunca publica, edita ou apaga nada no canal.

## 1. Configurar no Google Cloud (uma única vez)

1. Acesse o [Google Cloud Console](https://console.cloud.google.com/) e selecione ou crie um projeto.
2. Em **APIs e serviços → Biblioteca**, ative as duas APIs:
   - **YouTube Data API v3**
   - **YouTube Analytics API**
3. Em **APIs e serviços → Tela de permissão OAuth**:
   - Escolha **Externo** (ou Interno, se usar Google Workspace).
   - Preencha nome do app e e-mails obrigatórios.
   - Adicione seu próprio e-mail do canal em **Usuários de teste** enquanto o app estiver em modo de teste.
   - Em **Escopos**, adicione apenas os escopos de leitura:
     - `https://www.googleapis.com/auth/youtube.readonly`
     - `https://www.googleapis.com/auth/yt-analytics.readonly`
4. Em **APIs e serviços → Credenciais → Criar credenciais → ID do cliente OAuth**:
   - Tipo de aplicativo: **App para computador** (*Desktop app*).
   - Baixe o JSON gerado pelo Google.
5. Salve esse arquivo no projeto como:

   ```text
   config/youtube_oauth.local.json
   ```

> Arquivos `*.local.json` e `tokens/` ficam fora do controle de versão. Nunca compartilhe nem faça commit das suas credenciais ou tokens.

## 2. Conectar sua conta

```bat
python cli.py analytics login
```

- Abre o navegador usando OAuth 2.0 com PKCE e callback local em `127.0.0.1`.
- Solicita apenas permissão de leitura (`youtube.readonly` e `yt-analytics.readonly`).
- Salva o token em `tokens/youtube.local.json` com renovação automática pelo refresh token.

Para verificar a conexão e o canal ativo:

```bat
python cli.py analytics status
```

## 3. Coletar métricas do canal

```bat
python cli.py analytics coletar --dias 90
```

O comando consulta:
- **YouTube Data API v3**: dados do canal, lista paginada de uploads e detalhes/estatísticas dos vídeos em lotes.
- **YouTube Analytics API v2**: `views`, `estimatedMinutesWatched`, `averageViewDuration`, `averageViewPercentage`, `likes`, `comments`, `shares` e `subscribersGained`, por vídeo e por dia.

Classificação automática:
- **Short**: duração `<= 3 min` e formato vertical, **ou** tag `#shorts` no título/descrição/tags.
- **Longo**: demais vídeos.

Os arquivos são gravados em `~/.video_editor/analytics/`:
- `coleta-<data_hora>.json`: foto da coleta atual.
- `consolidado.json`: histórico consolidado de vídeos e dias.

## 4. Gerar o relatório

```bat
python cli.py analytics relatorio
python cli.py analytics relatorio --formato json
```

Sempre grava `relatorio-<data>.md` em `~/.video_editor/analytics/` com:
- 3 conclusões objetivas sustentadas apenas pelos números coletados;
- Comparativo **Shorts x Vídeos Longos** (views, retenção média, inscritos por 1.000 views, engajamento);
- **Ranking por views** e **ranking por retenção média**;
- **Melhor dia da semana e faixa de horário** de publicação (em UTC-3);
- Lista de vídeos **acima e abaixo da mediana** do canal.

## 5. Curva de retenção cruzada com a produção

```bat
python cli.py analytics retencao --mapa meu-video=VIDEO_ID
python cli.py analytics retencao --mapa meu-video=VIDEO_ID --formato json
python cli.py analytics retencao --mapa-json mapa.json --editados "D:\Videos\Editados"
```

- `--mapa nome=videoId` liga o **nome da produção** (o mesmo de
  `Videos/Editados/<versão>/<nome>-producao.json`) ao ID do vídeo no YouTube. Pode repetir.
- `--mapa-json` aceita `{"nome": "videoId"}` ou
  `[{"nome": "nome", "video_id": "videoId"}]`; os `--mapa` vencem o arquivo.
- `--editados` muda a raiz onde o comando procura `<nome>-producao.json`
  (padrão: `~/Videos/Editados`).
- `--dias` é a janela da Analytics API (padrão: 365).
- `--formato md|json` controla o que sai no terminal. O `.md` é sempre gravado.

O comando consulta a Analytics API com `dimensions=elapsedVideoTimeRatio` e
`metrics=audienceWatchRatio,relativeRetentionPerformance`
(`filters=video==<id>`), usa a duração da Data API para converter a razão em segundos
e grava a curva em `~/.video_editor/analytics/retencao/<video_id>.json` (com a data
da coleta). Se a API recusar a consulta, o erro fica registrado nesse mesmo JSON e o
comando avisa sem interromper os outros vídeos. Nenhum token é lido ou impresso.

Sobre a curva:

- **Quedas**: variações de 5 s mais negativas que o normal do próprio vídeo
  (`mediana - 2 desvios`), ignorando os primeiros 30 s. Janelas vizinhas viram uma
  queda só.
- **Platôs bons**: trechos de 10 s ou mais que seguram ou sobem a retenção
  (replay), também depois dos primeiros 30 s.

O relatório `retencao-<nome>.md` traz a curva resumida a cada 10%, as quedas e os
platôs com o contexto do vídeo final: capítulo, imagem/card na tela e há quanto tempo
terminou a última, zoom, emenda e o texto falado do `.srt` ao lado do final. Com 3+
vídeos, uma seção **Padrões** resume o que se repete (por exemplo, "quedas ocorrem em
média N s depois da última imagem").

O cruzamento é opcional e somente leitura: sem o `producao.json` (ou sem o `.srt`),
o relatório mostra a curva e avisa que o contexto não foi encontrado. Zoom e emenda
vêm do export do job; quando o cache/snapshot não existe, aparecem como "sem dados"
em vez de um palpite.
