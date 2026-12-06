# Whoosh nas trocas de cena (`cli.py finish whoosh`)

Em vídeos gravados em mapa mental (OBS), a câmera virtual alterna entre nós do mapa ou corta para a webcam em tela cheia. O subcomando `finish whoosh` detecta essas trocas diretamente no vídeo exportado e aplica um *whoosh* sutil por baixo da voz.

## Como usar

Para apenas listar os tempos detectados sem gerar arquivo:

```bash
python cli.py finish whoosh VIDEO.mp4 --dry-run
```

Para gerar o vídeo final com os efeitos mixados (copiando o stream de vídeo sem reencodar):

```bash
python cli.py finish whoosh VIDEO.mp4 --out SAIDA.mp4 --volume 0.25
```

- `--out`: caminho do MP4 de saída (obrigatório sem `--dry-run`).
- `--dry-run`: mostra as trocas selecionadas, o instante de início do whoosh e a intensidade do movimento.
- `--volume`: ganho do efeito relativo à voz (padrão: `0.25`). A voz original não sofre redução de ganho (`normalize=0`).

## Regras de detecção e mixagem

- O vídeo é amostrado via FFmpeg em ~5 quadros/s, escala de cinza `160x90`.
- Uma troca é registrada quando a diferença média entre quadros ultrapassa o limiar de movimento (`12.0`) após pelo menos `1,0 s` com a tela parada.
- Trocas separadas por menos de `1,5 s` são unidas em uma única transição.
- No máximo **1 whoosh a cada `4,0 s`** é aplicado; se houver mais trocas nesse intervalo, permanece a de maior movimento.
- Cada whoosh começa `0,15 s` antes da troca e usa `sound.effect_file('whoosh', ...)` (personalizável colocando `whoosh.wav` ou `.mp3` em `config/sounds.local/`).
