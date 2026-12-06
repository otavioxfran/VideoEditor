# Thumbnails

Dois comandos para thumbnails de 1280x720: escolher os melhores quadros de um vídeo e
renderizar thumbs com a pessoa recortada, texto e um objeto desenhado em código.

## Escolher quadros

```bat
python cli.py thumbs frames CAMERA.mp4 --out C:\temp\frames
python cli.py thumbs frames CAMERA.mp4 --fps 2 --n 24 --espelhar
```

- Lê o vídeo em streaming com FFmpeg (`rawvideo`): nenhum milhar de quadros é gravado no
  disco. Só os escolhidos são extraídos em resolução cheia.
- Cada quadro é pontuado pela confiança do rosto (YuNet), nitidez do rosto (variância do
  Laplaciano), tamanho do rosto e “expressão” (largura da boca em relação à distância
  entre os olhos).
- A escolha ordena pela nota e mantém pelo menos 15 s entre os quadros, até `--n`.
- `--fps` é a taxa de amostragem (padrão: 2). `--espelhar` aplica `hflip` nos quadros.
- Saída padrão: `%USERPROFILE%\Videos\Editados\Thumbs\frames`.

A pasta de saída recebe `melhor-01.jpg`, `melhor-02.jpg`…, `folha.jpg` (folha de contato
com os escolhidos) e `notas.json` (todas as amostras com nota, mais a lista final).

## Renderizar thumbs

```bat
python cli.py thumbs render examples\thumbs-spec.example.json
python cli.py thumbs render meu-spec.json --out C:\Users\User\Videos\Editados\Thumbs
```

Saída padrão: `%USERPROFILE%\Videos\Editados\Thumbs`. Cada item vira o arquivo de
`saida`; no fim também é gravada uma `folha.jpg` comparando todas as thumbs do SPEC.

### Formato do SPEC

```json
{
  "thumbs": [
    {
      "imagem": "C:/quadros/pessoa.png",
      "linhas": ["TEM", "PEGADINHA"],
      "layout": "pessoa-direita",
      "cor": "#C6F24E",
      "objeto": {
        "tipo": "notificacao",
        "titulo": "PAGAMENTO RECEBIDO",
        "valor": "R$ 1.000,00",
        "linha": "Entrou na sua conta",
        "quando": "agora"
      },
      "saida": "mesada-a.jpg"
    }
  ]
}
```

O arquivo também aceita uma lista JSON direta (`[ { ... }, { ... } ]`).

- `imagem`: caminho de uma foto (qualquer resolução e orientação; o EXIF é respeitado)
  **ou** um quadro de vídeo:
  ```json
  {"video": "C:/camera.mp4", "t": 12.5, "espelhar": true}
  ```
  Caminhos relativos são resolvidos a partir da pasta do SPEC.
- `linhas`: 1 ou 2 linhas. A primeira é branca; a segunda usa `cor`.
- `layout`: `pessoa-direita` (texto à esquerda) ou `pessoa-esquerda` (texto à direita).
- `cor`: cor da segunda linha, em hexadecimal `#RRGGBB` (padrão `#C6F24E`).
- `tema`: cor do fundo/brilho atrás da pessoa, em hexadecimal `#RRGGBB`. Se omitida,
  acompanha `cor`. Serve para manter a segunda linha verde e trocar só o clima da thumb
  (por exemplo, fundo vermelho no `6x1-a` do protótipo).
- `saida`: nome do arquivo, sem pastas (`.jpg`, `.jpeg` ou `.png`). Nomes repetidos no
  mesmo SPEC são recusados.
- `objeto.tipo`: `notificacao`, `calendario`, `chat` ou `nenhum`. **Todos os textos
  visíveis vêm do SPEC**; nada é fixo no código.

Campos de cada objeto:

| tipo | campos |
| --- | --- |
| `notificacao` | `titulo`, `valor`, `linha` (obrigatórios), `quando` (padrão `agora`) |
| `calendario` | `titulo`, `rodape` (obrigatórios), `dias` (7 textos), `livres` (índices 0–6, padrão `[6]`), `cor` do cabeçalho |
| `chat` | `nome`, `status`, `mensagens` (obrigatórios), `destaque` (opcional) |
| `nenhum` | — |

### Recorte e fallback

A pessoa é recortada com rembg (`u2net_human_seg`), mantendo só o maior componente da
máscara, com contorno branco e brilho na cor do tema. Se o rembg não estiver instalado
ou o recorte falhar, o render avisa e cai para o modo **sem recorte**: o quadro inteiro
entra como fundo, com um gradiente escuro no lado do texto para manter a leitura.

### Estilo

Fundo escuro com brilho radial e grão, texto em Segoe UI Black com contorno preto e
objeto girado com sombra. Tudo é desenhado localmente; nenhuma mídia sai do computador.
