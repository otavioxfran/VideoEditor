# Reels verticais

Gera reels 1080x1920 (MP4 H.264/AAC) a partir da câmera de uma gravação já processada.
O comando lê o `edit.json`/`transcript.json` do job, aplica os cortes do editor, segue o
rosto, desenha o gancho e legenda com a palavra falada em verde.

## Uso

```bat
python cli.py reels examples\reels-spec.example.json
python cli.py reels meu-spec.json --only R01 R03
python cli.py reels meu-spec.json --out C:\Users\User\Videos\Editados\Reels
```

Saída padrão: `%USERPROFILE%\Videos\Editados\Reels`. Cada reel vira `<id>.mp4`.
`--only` aceita vários ids (ou `R01,R02`).

## Formato do SPEC

```json
{
  "jobs": "C:/Dev/video-editor/jobs",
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
- `molde`: `A` (fundo desfocado + rosto), `B` (rosto cheio + barra de progresso) ou
  `C` (painel preto + gancho grande + rosto quadrado). Padrão: `A`.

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
