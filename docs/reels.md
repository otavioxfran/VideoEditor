# Reels verticais

Gera reels 1080x1920 (MP4 H.264/AAC) a partir da câmera de uma gravação já processada.
O comando lê o `edit.json`/`transcript.json` do job, aplica os cortes do editor, segue o
rosto, desenha o gancho e legenda com a palavra falada em verde.

## Uso

```bat
python cli.py reels examples\reels-spec.example.json
python cli.py reels meu-spec.json --only R01 R03
python cli.py reels meu-spec.json --out C:\caminho\Videos\Editados\Reels
```

Saída padrão: `%USERPROFILE%\Videos\Editados\Reels`. Cada reel vira `<id>.mp4`.
`--only` aceita vários ids (ou `R01,R02`).

## Formato do SPEC

```json
{
  "jobs": "C:/caminho/VideoEditor/jobs",
  "assinatura": "@canal",
  "gravacoes": {
    "nome": {
      "job": "id-do-job",
      "camera": "C:/caminho/camera.mp4",
      "offset": 0.15
    }
  },
  "reels": [
    {
      "id": "R01",
      "gravacao": "nome",
      "janelas": [[341.6, 382.6], [412.4, 466.8]],
      "gancho": ["LINHA DE CIMA", "linha de baixo"],
      "molde": "A"
    }
  ]
}
```

- `jobs`: pasta dos jobs (opcional; padrão é a pasta de jobs do VideoEditor).
  Caminhos relativos são resolvidos a partir do SPEC.
- `assinatura`: `@` do canal, opcional; aparece no rodapé e no molde C.
- `gravacoes.nome.job`: subpasta de `jobs` com `edit.json` e `transcript.json`.
- `gravacoes.nome.camera`: vídeo separado da câmera (não espelhado).
- `gravacoes.nome.offset`: segundos somados ao tempo da câmera
  (`tempo_da_camera = tempo_do_video - offset`).
- `janelas`: intervalos (em segundos) do vídeo principal; a ordem define a ordem do reel.
  Os cortes do `edit.json` são removidos de dentro de cada janela.
- `gancho`: 1 ou 2 linhas do texto de abertura.
- `molde`: um dos 10 moldes abaixo. Padrão: `A`.

| Molde | Nome | Enquadramento | Gancho | Legenda |
|---|---|---|---|---|
| `A` | desfocado | rosto 3:4 sobre o fundo desfocado | branco/verde com contorno no topo | 3 palavras, verde |
| `B` | cheio com barra | rosto em tela cheia + barra de progresso embaixo | pílulas verde e preta | 3 palavras, verde |
| `C` | painel | painel preto em cima, câmera quadrada embaixo | grande, alinhado à esquerda | 3 palavras, verde |
| `D` | cinema | quadro inteiro (16:9) no meio do fundo desfocado | centralizado com traço verde | 3 palavras, verde |
| `E` | close | rosto mais perto, tela cheia | caixas amarelas | 2 palavras na altura do peito, amarelo |
| `F` | moldura | câmera com borda preta sobre fundo verde-limão | manchete preta | 3 palavras, verde, sobre a câmera |
| `G` | jornal | papel claro em cima, câmera quadrada embaixo | manchete com serifa | 3 palavras, verde |
| `H` | pop | rosto perto, tela cheia | faixa vermelha | 1 palavra grande no meio, amarelo |
| `I` | minimal | rosto em tela cheia | pequeno no canto | 4 palavras em caixa escura |
| `J` | legendão | câmera quadrada em cima + barra, área preta embaixo | verde sob a câmera | 2 palavras gigantes |
| `K` | empilhado | rosto em tela cheia; a cada corte alterna normal e 15% mais perto | branco/verde com contorno no topo | empilhada: cada palavra entra com uma cor e a frase se monta em bloco; a palavra mais forte (número ou a mais longa) fica maior, numa linha só dela |
| `L` | dupla | em cima a imagem do reel (`"imagem"`, 1080x760, cortada para cobrir) ou, sem imagem, o plano aberto da câmera; embaixo o rosto | faixa vermelha no meio com o título (linha 2 em amarelo) | simples, embaixo do rosto |
| `M` | números | rosto em tela cheia | branco/verde com contorno no topo | simples; todo número falado aparece grande em amarelo ("1,5 TRILHÃO", "R$ 600", "82%"); anos sozinhos e números pequenos sem unidade ficam de fora |
| `N` | podcast | rosto em tela cheia, bem perto (layout dos cortes de podcast) | sem título na tela; só o @ no canto de cima | 2-3 palavras em Bahnschrift condensada (escala 80%), palavra falada em verde, logo abaixo do queixo |
| `O` | debate | plano aberto em cima (0-920), o rosto embaixo (1095-1920) | faixa grafite 920-1095, título branco com a palavra-chave em verde | sem legenda (o título faz o trabalho) |
| `P` | manchete | imagem do reel em cima (0-768; sem imagem, o plano aberto), o rosto embaixo (920-1920) | faixa clara 768-920, título preto com a palavra-chave em vermelho | sem legenda |
| `Q` | split | metade é o seu rosto, metade é a `"midia"` do reel (imagem ou vídeo); `"rosto": "cima"` (padrão: rosto 0-921, mídia 1090-1920) ou `"baixo"` (mídia 0-830, rosto 999-1920) | faixa vermelha de 169 px entre as duas, título branco com a palavra-chave em amarelo | sem legenda; o @ fica no topo |
| `R` | corte | cenas: `dividida` (rosto em cima 0–845, mídia 845–1920) ou `tela` (mídia cheia) | tarja vermelha no meio da emenda (só na `dividida`) | 1 palavra, y=690, cores em ciclo, entra com blur |
| `S` | comparação | cenas: `rosto`, `dividida` (mídia em cima, rosto embaixo), `comparacao` (dois monitores 16:9) ou `tela` | sem tarja; troca com whip pan horizontal | até 3 palavras, Bahnschrift condensada, destaque azul, y por cena |
| `T` | meme | cenas: `dividida` (rosto 0–960, mídia 960–1920), `rosto` ou `tela` | sem tarja; troca com clarão quente | 2 palavras, Segoe UI Black, destaque amarelo, y por cena; figurinhas |

Os moldes A–Q só enquadram a câmera e posicionam gancho e legenda. Imagem, card e cor
continuam sendo feitos à mão no CapCut. Os moldes R, S e T têm cenas e são descritos abaixo.

## Moldes R, S e T (cenas)

Nesses três moldes o reel é uma lista `cenas`, em segundos do reel já montado (a última cena
é estendida ou cortada para o fim do reel):

```json
{
  "id": "R01",
  "gravacao": "cam",
  "molde": "S",
  "janelas": [[341.6, 356.6]],
  "gancho": ["LINHA UM", "LINHA DOIS"],
  "cenas": [
    {"ate": 2.4, "tipo": "rosto"},
    {"ate": 5.0, "tipo": "comparacao",
     "midias": ["midias/a.jpg", "midias/b.jpg"],
     "rotulos": ["CANADÁ", "BRASIL"], "selos": ["5%", "27,91%"]},
    {"ate": 8.0, "tipo": "dividida", "midia": "midias/c.jpg"},
    {"ate": 99, "tipo": "tela", "midia": "midias/d.mp4",
     "zoom": [1.0, 1.15], "foco": [0.5, 0.4], "inicio": 12.5,
     "corte": [0.0, 0.08, 1.0, 0.92]}
  ],
  "figurinhas": [{"de": 3.0, "ate": 4.4, "midia": "midias/e.png"}],
  "gancho": {"midia": "midias/gancho.mp4", "inicio": 2.0,
             "texto": "TEU SALÁRIO EM 2026", "ate": 1.2, "foco": [0.5, 0.4]},
  "piada": 7.4,
  "musica": "../trilhas/x.wav",
  "musica_inicio": "auto",
  "musica_lu": 10
}
```

- `entrada` (R/S/T): `"soco"` (padrão quando não há `gancho` objeto) ou `"nenhuma"`.
  Em `"soco"` o reel abre no layout normal do molde, com a pessoa falando e a legenda
  desde a 1ª palavra; nos quadros 0–2 nada muda, o quadro 3 (0,10 s) tem zoom 1,16 com
  GaussianBlur sigma 7 em torno do rosto (`foco` opcional da `gravacao`, senão o centro),
  o quadro 4 zoom 1,10/sigma 3,5, o quadro 5 zoom 1,04/sigma 1 e do quadro 6 em diante
  volta ao normal. O soco incide sobre o quadro composto inteiro (inclusive legenda e
  `assinatura`, que borram junto). Em `"nenhuma"` o reel também abre direto no layout
  normal, sem soco.
- `gancho` (opcional em R/S/T) pode ser o objeto visual acima: de 0 até `ate` (0,6–2,0 s)
  a tela inteira mostra `midia` (vídeo em velocidade normal a partir de `inicio`, imagem
  com zoom 1,00→1,08 em torno de `foco`) e o `texto` em CAIXA ALTA gigante no centro
  (mesma fonte das legendas, até 2 linhas, largura ≤ 90%, contorno preto grosso, amarelo
  `#FFE600`, pop de escala 0,6→1,05→1,0 em 6 quadros). A voz continua tocando normalmente
  por baixo (não atrasa nada), a legenda palavra-a-palavra fica escondida durante o gancho
  e no fim dele há corte seco para a 1ª cena (com o whip do S ou o clarão do T). Quando o
  objeto é usado, `entrada` fica `"nenhuma"` por padrão (mas pode ser `"soco"` explícito).
  A lista antiga de 1–2 linhas continua valendo para os outros moldes e para R/S/T sem
  mídia.
- `piada` (segundos, opcional): momento em que começa a punchline. A música cai −14 dB de
  `piada − 0,5` até a palavra-chave (rampa de 120 ms), volta +3 dB acima do nível normal a
  partir de `piada + duração da palavra-chave` (ou +0,6 s se não souber) por 1,5 s e desce
  em 0,8 s. Sem `piada`, não há esse movimento.
- `tema` (opcional em R/S/T): `"oferta"`, `"manchete"`, `"nota"` ou `"zoeira"` troca o
  desenho da legenda, do destaque, da etiqueta e da tarja do R (em S, rótulos e selos da
  `comparacao` também usam a fonte e as cores do tema). Nome inválido ou `tema` fora de
  R/S/T é erro de SPEC. Sem `tema`, tudo fica exatamente como antes (inclusive a legenda
  em ASS). Com `tema`, a legenda é desenhada em PIL no compositor (sem eventos no ASS):
  mesmos grupos e tempos do molde (R 1, S 3, T 2 palavras), palavra falada com marca-texto
  na cor do tema crescendo da esquerda para a direita em 3 quadros, texto da ativa sem
  contorno na cor do tema, demais palavras brancas com contorno preto de 5 px, espaço
  entre palavras de 0,30 do tamanho, linha fixa (largura da caixa reservada), altura das
  maiúsculas ≥ 62 px reduzindo se passar de 88% da largura. Os assets são desenhados com
  supersampling 2x e cacheados em `video_editor/reels/temas.py`; fontes em
  `assets/fontes/` (Dela Gothic One, Archivo Black, Anton, Lilita One) e Courier New Bold
  (`courbd.ttf` do Windows); fonte ausente gera `ReelError` com o caminho. A `cor` do
  destaque é ignorada com tema.
  - `oferta` (cartaz de supermercado): Dela Gothic One no destaque/etiqueta/tarja e Archivo
    Black na legenda/`sub`, tudo em CAIXA ALTA; amarelo `#FFE100`, vermelho `#D40000`,
    preto `#0B0B0B` e branco. Legenda ativa com fundo amarelo e texto preto. Destaque:
    placa amarela, borda vermelha 12 px, cantos 18, texto vermelho (≤84% de W), sombra
    preta 30% deslocada (10,14), rotação +3°, `sub` branco em faixa vermelha colada embaixo
    com a mesma rotação; cai de −260 px em 5 quadros com quique até +18 px e volta, soma
    o tremor de ±6 px e sai em 3 quadros por opacidade. Etiqueta: etiqueta de preço amarela
    com ponta esquerda em seta, furinho vazado de borda vermelha 4 px, barbante curto
    `#8A6B3D` de 4 px e texto vermelho 46 px; balança ±4° amortecido em 14 quadros.
    Tarja: fita vermelha com as duas pontas recortadas em V, texto amarelo e trecho entre
    `*` branco.
  - `manchete`: Anton em tudo, CAIXA ALTA, laranja `#FF6A00`, preto e branco; cantos retos,
    sem rotação nem contorno nos blocos. Legenda ativa laranja com texto preto. Destaque:
    bloco preto com texto laranja (~200 px), `sub` preto em bloco branco sobrepondo 12 px
    a borda de baixo; o bloco abre da esquerda para a direita em 5 quadros e o texto sobe
    de dentro. Etiqueta: bloco preto com barra laranja de 10 px à esquerda e texto branco.
    Tarja: bloco laranja com texto preto e `*` branco.
  - `nota` (cupom fiscal): Courier New Bold no destaque/etiqueta/tarja e Archivo Black na
    legenda; papel `#FAFAF5`, tinta `#111111` e verde `#1B7F3B`. Legenda ativa com fundo
    papel e texto tinta. Destaque: papel com bordas de cima e de baixo serrilhadas (dentes
    16 px), linha tracejada, texto grande e `sub` pequeno à esquerda no mesmo papel, código
    de barras fino no rodapé, sombra suave e rotação −2°; imprime de cima para baixo em 8
    quadros com passos. Etiqueta: tira de papel com borda inferior serrilhada. Tarja: tira
    de papel com `- - -` nas pontas e `*` verde.
  - `zoeira`: Lilita One em tudo; caixa normal na legenda e etiqueta (como veio no texto),
    CAIXA ALTA no destaque/tarja; roxo `#6A1BFF`, amarelo `#FFC400`, branco e `#1B1030`.
    Legenda ativa com fundo roxo, texto branco, cantos 14 e pulo de 10 px da caixa ao
    entrar. Destaque: texto amarelo com contorno `#1B1030` 14 px e segundo contorno branco
    10 px por fora, rotação −4°, `sub` branco em pílula roxa; entrada elástica
    0→1,15→0,95→1 em 7 quadros. Etiqueta: adesivo branco com borda roxa 6 px, cantos 24 e
    rotação 3°. Tarja: pílula roxa com texto branco e `*` amarelo.
  - Em todos os temas a etiqueta nunca encosta na tarja do R nem na legenda do T: se a
    caixa encostar, desce até sobrar 14 px; tudo respeita a margem de 24 px e a saída do
    destaque continua em 3 quadros de opacidade.

- `cenas` é obrigatória em R/S/T e proibida nos outros moldes; `ate` precisa ser crescente.
- `dividida` e `tela` exigem `midia` (imagem ou vídeo em loop, sem áudio). `comparacao` exige
  duas `midias` e dois `rotulos`; `selos` é opcional (dois valores: vermelho e azul).
- `zoom: [início, fim]` e `foco: [x, y]` (0–1) ajustam o enquadramento da mídia na `tela`;
  `foco` também vale para vídeo (e para a mídia da `dividida`). `corte: [x0, y0, x1, y1]`
  (frações 0–1) remove barras pretas/letterbox antes do enquadramento; em `comparacao`,
  `cortes` aceita um recorte para cada mídia.
- Vídeo em `dividida`/`tela`: `inicio` (segundos, padrão 0) define o ponto de entrada do
  clipe. Ele toca em velocidade normal a 30 fps (24/25/60 fps são convertidos sem acelerar),
  volta ao `inicio` quando acaba antes da cena e é decodificado só no trecho, já
  redimensionado (aceita webm VP9/AV1 4K). Em `comparacao`, `inicios: [início1, início2]`
  define o ponto de cada mídia. Cenas seguidas de `dividida`/`tela` (ou intercaladas com
  `rosto`) com o MESMO arquivo sem `inicio` explícito continuam de onde o clipe parou no
  tempo do reel, como se o jogo seguisse rodando; com `inicio` explícito cada cena recomeça
  naquele ponto.
- `figurinhas` mostra uma imagem (com alfa, ou cantos arredondados e borda branca) entre `de`
  e `ate` segundos; entra em 6 quadros (escala 0→1,12→1,0) e sai em 4.
- `destaques` (opcional, R/S/T): lista de carimbos gigantes
  `{"de": s, "ate": s, "texto": "27,91%", "sub": "NO TEU LOMBO", "cor": "vermelho"}`.
  `cor` aceita `vermelho` (#FF2D2D), `amarelo` (#FFE600, padrão), `verde` (#39FF14) ou
  `branco`; `sub` é opcional. O `texto` sai em CAIXA ALTA na fonte das legendas do molde
  (até 230 px, reduzindo até caber em 86% da largura), contorno preto de 14 px + sombra,
  rotação de −5°; o `sub` fica abaixo, com 70 px, branco e contornado. Entra como carimbo
  (escala 1,7→0,94→1,0 nos quadros 0–4, tremor de ±6 px nos quadros 3–6) e some em 3
  quadros por opacidade no fim. Fica no centro da área de mídia da cena ativa (T: metade de
  baixo na `dividida`; R: centro da mídia na `dividida`; S: centro da tela) e, em cena
  `rosto`, 260 px acima da legenda do molde (abaixo do queixo, sem cobrir a boca). A
  legenda palavra-a-palavra continua aparecendo normalmente durante o destaque.
- `etiqueta` (opcional em cena `dividida` ou `tela`): pílula no canto superior esquerdo da
  área da mídia (margem 36 px), texto branco de 54 px na fonte das legendas, fundo preto
  com 75% de opacidade e cantos arredondados de 18 px; desliza da esquerda em 6 quadros.
  Em `comparacao` continuam valendo os `rotulos`.
- `assunto` (opcional em R/S/T, até 48 caracteres): faixa fixa no topo, em todas as
  cenas, dizendo do que o reel trata. CAIXA ALTA, 40 px na fonte da legenda sem itálico
  (Archivo Black de `assets/fontes`; reduz até 28 px e, se ainda passar, quebra em 2 linhas
  de 34 px), largura máxima de 88% de W, sempre centralizada, padding 26×14, cantos 10,
  sombra leve. Centro em y=150, já visível no quadro 0, sem animação, por cima de tudo
  (inclusive gancho/legenda/destaques) menos clarão e whip, e participa do soco de zoom.
  Sem tema: fundo `#FFFFFF` e texto `#0B0B0B`; `oferta`: fundo vermelho e texto amarelo;
  `manchete`: fundo laranja e texto preto; `nota`: papel com texto tinta; `zoeira`: roxo
  com texto branco. A etiqueta de cena que começa no topo da tela (mídia em y0=0, como
  `tela`) desce para y ≥ 215; se os rótulos da `comparacao` encostarem na faixa, o
  conjunto rótulo+selo desce o mínimo para sobrar 14 px.
- `legenda_do_audio: true` (opcional em R/S/T): em vez de usar os tempos do
  `transcript.json`, monta a voz final com os mesmos cortes, transcreve com
  faster-whisper `mobiuslabsgmbh/faster-whisper-large-v3-turbo` (CUDA float16; se falhar,
  CPU int8), `language='pt'`, `word_timestamps=True`,
  `condition_on_previous_text=False`, e usa essas palavras/tempos na legenda, nos
  destaques e em `piada` (inclusive em `reels-sugerir`). Tempos são normalizados
  (crescentes, sem sobreposição, mínimo 0,08 s por palavra) e `%`, `R$` e casas decimais
  são juntados ao número como no `collect_words`. O resultado bruto fica em cache por
  sha1 do conteúdo do áudio em `config/legendas-audio/<sha1>.json` (fora do git por
  `config/.gitignore`); `corrigir` é aplicado depois do cache e aceita chaves de uma ou
  mais palavras seguidas, como `"em bedien": "Embeddings"`.
- `prender_cortes: true` (opcional em R/S/T): ao renderizar, cada `ate` de cena (menos o
  da última) é movido para o início de palavra mais próximo dentro de ±0,35 s, sem criar
  cena com menos de 0,6 s.
- Arquivo de mídia ausente gera `ReelError` com o id do reel.

### Sugestões automáticas (R, S e T)

```bat
python cli.py reels-sugerir spec.json --only R01 [--chaves chaves.json]
```

Lê o `transcript.json` em cache do job (a mesma transcrição palavra-a-palavra usada pelo
render, sem transcrever de novo), aplica `janelas`, cortes do `edit.json`, `abertura` e
`corrigir`, e imprime um JSON com: (quando o reel tem `legenda_do_audio: true`, usa as
palavras transcritas da voz final, as mesmas do render).

- `palavras`: `[{"t": texto, "s": início, "e": fim}]` no tempo do reel;
- `destaques`: números falados (`5%`, `27,91%`, `5 por cento`, `R$ 3.000`, `3 mil`,
  `1 milhão`, e números por extenso seguidos de "por cento") normalizados no formato
  brasileiro (`27,91%`, `R$ 3 MIL`), cada um com `de` no início da palavra e `ate` em
  `de + 1,6` s, limitado a `próxima sugestão − 0,1` s;
- `figurinhas`: uma sugestão por chave de `chaves.json` (`{"canadá": "midias/canada.jpg"}`,
  comparação sem acento, sem caixa e com plural simples), com `de = início − 0,05` s,
  `ate = de + 1,4` s e `midia`;
- `cortes`: lista com os inícios de todas as palavras (para prender cortes de cena, em
  conjunto com `prender_cortes`).

Como cada molde compõe (tela 1080x1920):

- **R "corte"**: `dividida` = rosto 0–845 e mídia 845–1920; tarja vermelha #E30613 com borda
  preta de 6 px centrada em y=845 (1 linha ou 2, itálico, trecho entre `*asteriscos*` em
  amarelo). `tela` = mídia cheia com zoom contínuo 1,00→1,12; nos 5 últimos quadros acelera
  até 1,45 com desfoque crescente. Legenda de 1 palavra em y=690, cores em ciclo.
- **S "comparação"**: `rosto` = câmera cheia 9:16 (altura total de 1080 linhas), zoom
  1,00→1,04 e 1,06→1,10 nas cenas de rosto pares, ancorado no topo para não cortar o cabelo.
  `dividida` = mídia em cima (0–761), degradê de 90 px e rosto embaixo. `comparacao` = fundo
  #0B0C0E com vinheta, dois monitores 16:9 (telas em x 50–1030, y 230–781 e 945–1496;
  moldura #17191C de 14 px, cantos arredondados e pé fino): rótulo grande (Bahnschrift ~96,
  contorno 8) dentro da tela no canto superior esquerdo (margem 28 px) e selo (~60 px, caixa
  com cantos de 12 px, vermelho #C1121F e azul #1E88E5) dentro no canto superior direito;
  a fonte diminui se rótulo e selo não couberem lado a lado. A 2ª tela entra 8 quadros depois
  subindo 60 px com opacidade e o 2º selo dá um pop de escala. Legenda até 3 palavras,
  Bahnschrift condensada itálica, branca com a palavra falada em #2F9BFF, y: rosto 1500,
  dividida 806, comparacao 863, tela 900. Troca de cena: whip pan horizontal de 6 quadros.
- **T "meme"**: `dividida` = rosto 0–960, degradê de 60 px e mídia 960–1920. `rosto` =
  câmera cheia 9:16 com zoom 1,04→1,08, ancorado no topo. Legenda de 2 palavras, Segoe UI
  Black itálico, branca com a palavra falada em #FFE600, y: dividida 960, rosto 1500, tela
  1365. Figurinha (lado maior 460 px): na `dividida` centrada em y=1310 com pelo menos 40 px
  livres abaixo da legenda; nas outras cenas centrada em y=1250, subindo o mínimo necessário
  para nunca cobrir a legenda. Troca de cena: clarão quente de 8 quadros (#E8762B →
  #FFF6E0 no corte → laranja → nada, opacidade máxima 0,92).
- Em todos: assinatura pequena em y=1700 e mídia-imagem parada na `dividida` com zoom lento
  1,00→1,08. A câmera é cortada uma vez (1920x1080, 30 fps) e a voz extraída em WAV 48 kHz;
  os quadros são compostos em numpy/cv2 e enviados por pipe ao FFmpeg, com leitura e escrita
  em threads e cada imagem redimensionada uma vez para um master de zoom.
- A música de R/S/T usa as mesmas regras de mixagem descritas em "Música dos moldes R, S e T".

### Música dos moldes R, S e T

- A voz não recebe EQ nem compressão: só o ganho final único.
- A faixa toca em loop a partir de `musica_inicio`, com fade-in de 0,15 s e fade-out de 0,7 s
  no fim. A voz e a música processada (depois do sidechain e do filtro) são medidas só nos
  trechos de fala; o ganho da música é ajustado até a diferença ficar em `musica_lu` ± 0,7 dB
  (padrão `10`, aceita 6–30), estável entre faixas de densidades diferentes.
- `musica_inicio` aceita um número em segundos ou `"auto"` (padrão quando a música vem de
  pasta). No `"auto"`, a energia grave (30–150 Hz) é medida em blocos de 0,05 s (em dB):
  `alto` é o percentil 80 da faixa inteira; candidato `t` é o mais cedo cuja janela
  `[t, t+duração do reel]` tem média ≥ `alto − 3 dB`, pelo menos 85% dos blocos
  ≥ `alto − 8 dB` e média dos 1,0 s anteriores ≤ `alto − 8 dB` (pausa/build) — ou
  `t` no início da faixa. Sem candidato, usa o `t` de maior média sustentada na janela.
  Depois alinha ao ataque mais próximo (≤ 0,3 s), nunca deixando faltar a duração do reel
  até o fim da faixa. É determinístico e cacheia a análise por caminho+tamanho+mtime+
  versão do algoritmo em `config/musicas-cache.json` (uma faixa de 3 min é analisada em
  menos de 3 s). Ao re-renderizar um id que já tinha faixa no histórico, o `inicio`
  gravado a partir de `"auto"` é recalculado pelo algoritmo atual.
- Só na música: passa-alta de 35 Hz, sino largo de −5 dB em 2 kHz (Q 0,7), sidechain pela
  voz com queda de ~5 dB, ataque de 15 ms e release de 280 ms (sem bombear entre palavras) e
  uma queda extra de até 3 dB em 1–4 kHz só enquanto há fala (para vocais/faixas muito
  comprimidas). Em pausas ≥ 0,4 s a música sobe 3–5 dB acima do nível de fala (ataque 150 ms,
  soltura 250 ms, nunca durante fala). Com `piada`, a música ainda cai −14 dB antes da
  punchline e volta +3 dB por 1,5 s (desce em 0,8 s). A voz continua intocada: só ganho final.
- Ganho final único para −16 LUFS integrado, com pico real ≤ −1,5 dBTP (o ganho é reduzido
  se o pico exigir), em AAC 192 kbps. Com `REELS_STEMS=1` os stems `<id>-voz.wav` e
  `<id>-musica.wav` ficam na pasta de saída para auditoria.
- Créditos: ao renderizar um reel R/S/T, cada mídia usada (cenas, figurinhas e gancho) que
  tenha um `.fonte.txt` irmão entra em `<id>-creditos.txt`, ao lado do MP4, uma linha por
  crédito (deduplicado). Nos `.fonte.txt` com `título`, `autor` e `licença`, a linha fica
  `<título> — <autor>, <licença>`, pronta para colar na descrição.
- `musica` apontando para uma pasta, nos moldes R/S/T, faz rodízio: ordem embaralhada
  estável, sem repetir faixa até usar todas e sem repetir a do reel anterior, inclusive
  entre execuções. O histórico fica em `config/musicas-historico.json` (id do reel, faixa,
  início e se o início veio de `"auto"`); re-renderizar o mesmo id mantém a faixa, a menos
  que `musica` mude, e recalcula o início automático. São aceitos
  mp3, wav, m4a, flac, ogg e opus em subpastas; arquivos ilegíveis ou com menos de 10 s são
  ignorados com aviso. Os dois JSON novos ficam fora do git por `config/.gitignore`.

## Música de fundo

Coloque as músicas (mp3, wav, m4a, ogg, flac ou opus) em `config/sounds.local/musica/`; a
pasta não vai para o git e o editor não baixa nada. Use só faixa liberada (Biblioteca de Áudio
do YouTube, biblioteca do CapCut ou do Instagram) e, de preferência, instrumental.

- Com a pasta existindo, cada reel pega uma faixa. Nos moldes R/S/T o rodízio é o descrito
  em "Música dos moldes R, S e T" (embaralhado estável, histórico, `"auto"`); nos demais
  moldes segue a ordem do SPEC.
- `"musica"` no topo do SPEC: arquivo ou pasta para todos os reels; `false` desliga todos.
- `"musica"` dentro de um reel: arquivo ou pasta só dele; `false` desliga só ele.
- `"musica_db"` no topo: volume da faixa antes do ducking (padrão `-24`).

A faixa repete até o fim, entra em 0,6 s e sai em 1,5 s. Um `sidechaincompress` usa a voz como
chave: enquanto você fala a música abaixa ~10 dB e volta nas pausas.

## Como funciona

- O rosto é detectado com YuNet (`config/models/face_detection_yunet_2023mar.onnx`)
  cerca de 2 vezes por segundo dentro das janelas. O centro passa por mediana móvel e
  limite de velocidade, e o `crop` acompanha por um arquivo `sendcmd` gerado no render
  (um comando `crop x` a cada 0,5 s, com o centro já suavizado). Assim o filtro não
  cresce com a duração do reel, ao contrário de uma expressão aninhada.
  Sem rosto, usa o último centro conhecido e, no começo, o centro do quadro.
- As legendas são geradas em ASS com grupos de até 3 palavras; a palavra falada fica
  em `#C6F24E` e as demais em branco.
- O vídeo usa `h264_nvenc` quando disponível e cai para `libx264` sem NVENC.
- Jobs e câmera são somente leitura; nada é escrito fora da pasta de saída.

### Imagem do molde L

`"imagem"` dentro do reel aponta para um PNG/JPG (caminho relativo ao SPEC). Use o print da
manchete, o gráfico ou a fonte que você cita; o editor só posiciona, não busca nem cria imagens.

### Números divididos

O Whisper separa "82 %", "34 ,2" e "R $2"; as legendas de todos os moldes juntam esses pedaços
numa palavra só, e um "%" que perdeu o número num corte é descartado.

### Palavra-chave da faixa (moldes L, O e P)

Marque a palavra com asteriscos no gancho: `["SEU *CHEFE* MENTIU PRA VOCÊ", "NÃO FOI A IA..."]`.
Sem asteriscos, a palavra mais longa da primeira linha vira a palavra-chave. O título usa
Bahnschrift Bold e diminui sozinho até caber em 1000 px.

Os moldes N, O e P copiam a geometria de três cortes brasileiros medidos quadro a quadro;
só a fonte e as cores são nossas.

### Mídia do molde Q

`"midia"` aponta para uma imagem (png/jpg/webp) ou um vídeo (mp4/mov/mkv/webm/m4v/avi),
relativo ao SPEC. A imagem é cortada para cobrir a metade; o vídeo também, fica mudo e repete
até o fim do reel. O molde Q exige a mídia: sem ela o reel falha com uma mensagem clara, para
nunca sair com o seu rosto duas vezes. Quem escolhe a mídia é você; o editor não baixa nada.

### Busca automática de imagem (molde Q)

Sem `"midia"`, o reel pode ter `"busca": "cobra maçã"`. Na primeira renderização o editor busca no
Google Imagens pelo Serper, só com licença Creative Commons, bloqueia bancos
de imagem, sites de notícia e lojas, prefere a Wikimedia e salva até 3 imagens limpas em
`midias/<id>-1.jpg`, `-2`, `-3` (ao lado do SPEC), cada uma com um `.fonte.txt` dizendo de onde
veio. O reel usa a `-1`; para trocar, aponte `"midia": "midias/R21-2.jpg"`. As renderizações
seguintes reaproveitam o que já foi baixado, sem gastar outra busca.

A chave fica em `config/serper.local.json` (`{"api_key": "..."}`, fora do git) ou
no arquivo apontado por `VIDEO_EDITOR_SERPER_KEY_FILE`. Ela nunca aparece
em log ou mensagem. Creative Commons costuma pedir crédito: use o `.fonte.txt` na legenda do post.

### Motor de contexto (Pexels + Wikimedia Commons)

```bat
python cli.py reels-contexto plano.json --out pasta
```

O plano é uma lista de `{"id": "canada", "termos": ["Toronto street", "Toronto skyline"],
"tipo": "video"|"imagem"|"ambos", "min_s": 3}`. Também aceita o objeto
`{"itens": [...], "orientacao": "portrait"|"landscape"|"any"}`. Cada item pode ter
`"fonte": "pexels"|"commons"|"auto"` (padrão `auto`). A chave da API Pexels é lida de
`PEXELS_API_KEY` no ambiente ou da linha `PEXELS_API_KEY=` do `.env` na raiz do repositório
(UTF-8 com BOM, sem aspas/espaços). Sem chave, o motor só usa o Wikimedia Commons, como antes.

- **`auto`**: busca primeiro no Pexels e só cai no Wikimedia Commons quando o Pexels devolve
  menos de 2 candidatos. **`pexels`** usa só o Pexels; **`commons`** usa só o Commons.
- **Pexels**: `GET https://api.pexels.com/videos/search` (vídeos, `query`, `per_page=15`,
  `size=medium`, `orientation` quando pedida) e `GET https://api.pexels.com/v1/search`
  (imagens), com cabeçalho `Authorization: <chave>`. Uma requisição por vez, pelo menos 1 s
  entre chamadas à API; HTTP 429 respeita `Retry-After` (ou espera 30 s). Nos vídeos,
  escolhe em `video_files` o menor arquivo com altura ≥ 1080 se vertical / largura ≥ 1280 se
  horizontal, nunca 4K quando há HD. Nas imagens usa `src.large2x`. O download vem do CDN do
  Pexels sem pausa artificial e sem a chave.
- **Ordenação**: durações ≥ `min_s` primeiro, depois a ordem/relevância da API; vídeos com
  mais de 60 s são descartados quando há alternativas. No máximo 4 candidatos por item,
  priorizando 1 por termo antes de repetir um termo.
- **Créditos Pexels**: `.fonte.txt` com `título` (slug legível da URL), `página` (URL do
  Pexels), `autor` (`user.name`), `licença: Pexels License` e
  `licença_url: https://www.pexels.com/license/`; o crédito pronto fica
  `<título> — <autor> (Pexels)`.
- **Progresso**: uma linha em stderr por item (`contexto: <id>...`) e por download
  (`baixando <id>/<n> …`), sempre sem a chave.

No Wikimedia Commons (`generator=search`, namespace 6, `filetype:video`/`filetype:bitmap`)
o motor usa `User-Agent: video-search-script/1.0`, uma requisição por vez e pelo menos 3 s
entre elas, respeitando HTTP 429 + `Retry-After` (até 3 novas tentativas). Só entram CC0,
domínio público, CC BY e CC BY-SA; NC, ND, fair use e arquivos sem licença são rejeitados.

São baixados no máximo 4 candidatos por item em `pasta/<id>/<n>.<ext>` com `<n>.fonte.txt`
(título, página, autor, licença, URL da licença), preferindo vídeo ≥ 720p, duração ≥ `min_s`
e arquivo ≤ 150 MB (quando o original é maior usa a versão transcodificada 720p/480p do
Commons). Cada candidato ganha `<n>.jpg`: imagem reduzida ou, no vídeo, 3 quadros do melhor
trecho lado a lado. O melhor trecho de `min_s` segundos é o de maior movimento médio sem
corte de cena (diferença média > 40) e sem quadros pretos/brancos; o início sugerido fica em
`inicio`. A saída é `pasta/contexto.json` (por item, candidatos com caminho, tipo, largura ×
altura, duração, `inicio`, licença, autor e crédito pronto) e `pasta/folha.jpg` (grade com
todas as miniaturas rotuladas `id/n`).

### Abertura com a frase forte e legenda no molde Q

`"abertura": [início, fim]` toca primeiro um trecho de mais adiante na gravação (a frase mais
forte, ou a piada final) e só depois as `janelas`, como os cortes que começam pelo melhor
momento e fecham voltando nele. O trecho sai de uma segunda leitura da câmera, então pode ser
de qualquer ponto; ele entra inteiro, mesmo que cruze um corte do edit.

O molde Q agora tem legenda de 1–2 palavras (Bahnschrift, destaque amarelo) na base do rosto:
y 880 com o rosto em cima e y 1760 com o rosto embaixo, acima do @.

### Pergunta no final

`"pergunta": "Você aceitaria?"` põe um cartão "COMENTA AÍ" com a pergunta nos últimos 3 s
do reel, na metade sem o rosto (embaixo, ou em cima com `"rosto": "baixo"`). É o pedido de
comentário: sem comentário e compartilhamento, Instagram e TikTok não passam o reel do primeiro
grupo de teste. Use uma pergunta que divida opinião e que dê pra
responder numa palavra, e repita ela no fim da legenda do post.

### Estilo da copy

- `gancho`: afirmação em CAPS, curta (até ~40 caracteres), de preferência uma comparação absurda
  em cima de um fato do próprio corte. Nada de pergunta educada. Ex.: "O CHATGPT É UM
  PUXA-SACO PROFISSIONAL", "SEU FONE TEM 5 IMPOSTOS E NENHUM AMIGO".
- `abertura`: a primeira frase falada é uma ameaça ou promessa concreta pra quem assiste.
- `pergunta`: sempre, pra puxar comentário (sim/não ou chute de número).
- Duração alvo: 18–25 s, com a virada no fim.
- Legenda do post (IG/TikTok): só duas linhas, o título em CAPS com um emoji e a pergunta.
  Sem hashtag e sem "link na bio".
- Limite: a comparação é piada sobre um fato verdadeiro; nunca afirmar crime ou fato que o vídeo
  não sustenta.
