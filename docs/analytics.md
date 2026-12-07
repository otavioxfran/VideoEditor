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
