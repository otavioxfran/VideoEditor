# Acabamento do vídeo final (`cli.py acabar`)

Fecha o vídeo em **um só encode**: coloca o gancho, o flash, o cartão e desfaz o
espelho de um trecho, monta a trilha final (gancho + voz masterizada + whooshes)
e grava o vídeo, a legenda e os capítulos. É o antigo `private/fase1/acabamento.py`
como comando geral, dirigido por um SPEC.

## Como usar

```bash
python cli.py acabar examples/acabamento-spec.example.json
python cli.py acabar SPEC.json --only namorada-ia --out C:/temp/acabamento
```

| Opção | Para quê |
|---|---|
| `--only NOME ...` | Acaba só estes vídeos (aceita vírgula também). Sem a opção, roda todos. |
| `--out PASTA` | Pasta de saída (padrão: `~/Videos/Editados/v2`). |

Saída por vídeo, em `<out>/`:

- `<nome>-final.mp4`: vídeo final;
- `<nome>.srt`: legenda do export deslocada pela duração do gancho;
- `<nome>-capitulos.txt`: capítulos do YouTube, com 0:00 em 0:00 e os demais
  deslocados pelo gancho.

## O SPEC

```json
{
  "jobs": "C:/Dev/video-editor/jobs",
  "videos": [
    {
      "nome": "namorada-ia",
      "job": "79e0e17182fd4f0ba25b7e27581c405d",
      "gancho": [[797.15, 802.10]],
      "cartao": "C:/Dev/video-editor/private/fase1/card.mov",
      "desespelhar": [],
      "capitulos": [{"t": 0.0, "titulo": "Introdução"}],
      "whoosh": true
    }
  ]
}
```

- `jobs`: raiz dos jobs. Sem ele, vale `JOBS_DIR` (padrão `jobs/` do projeto).
  Caminhos relativos são resolvidos a partir da pasta do SPEC.
- `nome`: nome dos arquivos de saída (letras, números, `_` e `-`).
- `job`: id da pasta em `jobs/`.
- `gancho`: trechos do vídeo **bruto** (transcrição) que tocam primeiro. Podem
  ser vários; cada um ganha um fade branco de 0,12 s no fim.
- `cartao`: arquivo com o cartão animado (com alfa) ou `null`. Fica no canto
  inferior esquerdo, começando 1,5 s depois do início do vídeo principal. A
  duração é medida no próprio arquivo.
- `desespelhar`: trechos do vídeo **bruto** que estão espelhados (webcam em tela
  cheia mostrando texto/livro). São desvirados com `hflip` no mesmo encode da
  cabeça.
- `capitulos`: marcas no tempo **bruto** `{"t": segundos, "titulo": "..."}`.
  São convertidas pelos cortes do `edit.json` e deslocadas pelo gancho.
- `whoosh`: `true` (padrão) liga o whoosh na troca do gancho para o vídeo e nas
  trocas de cena; `false` desliga todos.

Todos os tempos do SPEC são **brutos**; o comando converte pela timeline do
export usado. Os trechos de `gancho` e `desespelhar` precisam estar dentro da
duração da gravação, e os de `desespelhar` não podem se sobrepor.

## O que o comando faz

1. Lê o `edit.json` e usa o **último export completo** (`state: complete`). Se
   esse export for de uma revisão antiga, recusa com uma mensagem clara e pede
   para exportar a revisão atual.
2. Em paralelo, sem decodificar o vídeo inteiro: masteriza o áudio no perfil
   `natural` (alvo -14 LUFS) e detecta as trocas de cena do export.
3. Monta a trilha final em numpy: pedaços do gancho (com fade-out de 80 ms),
   voz masterizada com o ganho que compensa o limiter e os whooshes.
4. Recodifica só a cabeça (gancho + flash + cartão, até o primeiro keyframe
   depois do cartão) com os parâmetros do encoder do export
   (`encoding.encoder_args` e `exact_timescale`). O resto do export entra por
   cópia pelo concat demuxer, a partir de um keyframe.
5. Se algum trecho de desespelho terminar depois desse corte, o comando usa
   **ilhas de desespelho** (descritas abaixo) para não recodificar do zero até
   o fim do trecho.
6. Vários vídeos rodam em paralelo, com uma linha de log por vídeo e o tempo de
   cada etapa (preparo, cabeça, mux, total).

## Ilhas de desespelho

Quando há `desespelhar` depois do corte da cabeça (por exemplo, nos minutos
finais de um vídeo longo), o comando evita recodificar todo o miolo inalterado:

- **Cabeça + ilhas**: a cabeça cobre apenas gancho + flash + cartão até o 1º
  keyframe seguinte. Cada grupo de trechos de `desespelhar` (trechos separados
  por menos de `MIN_COPIA` = 2 s são fundidos; trechos colados na cabeça são
  absorvidos por ela) vira uma ilha recodificada do keyframe **anterior** ao
  início até o keyframe **posterior** ao fim.
- **Alinhamento com B-frames**: cabeça e ilhas são gravadas em GOP fechado
  (`-flags +cgop`), com o mesmo `timescale` do export (`exact_timescale`), os
  mesmos parâmetros (`encoding.encoder_args`) e `-bf` igual ao atraso de DTS
  medido nos keyframes do export. Na montagem final pelo concat demuxer
  (`ffconcat version 1.0`), cada trecho copiado usa `inpoint` no keyframe
  inicial, `outpoint` meio quadro antes do DTS do keyframe da ilha (para não
  vazar pacotes do próximo GOP) e `duration` explícita por segmento.
- **Verificação e fallback automático**: logo após o mux, o comando confere se
  o arquivo final tem o nº de quadros exato esperado e duração dentro de ±1
  quadro (ou se o export tiver timescale inexato / VFR). Se divergir ou falhar,
  registra um aviso no log e refaz automaticamente pelo caminho antigo
  (recodificando desde 0 até após o último desespelho).

## Requisitos e limites

- FFmpeg/ffprobe no PATH. Usa NVENC quando o export usou e o driver responde;
  senão cai para `libx264`.
- O export precisa ter áudio (o master sai dele).
- A legenda é a do export (`exports/<id>/subtitles.srt`); se ela não existir, o
  comando não cria uma.
- O cartão é sempre colocado a 1,5 s do início do vídeo principal e no canto
  inferior esquerdo, como na cadeia antiga.
- O comando só lê `jobs/` e a gravação; escreve apenas em `--out`.

## Imagens com relevância e cards de dado (`imagens` na produção)

Na etapa `imagens` do `produzir` (executada após o `acabar`), o sistema combina
**menções com pontuação de relevância** (`video_editor/finishing/relevancia.py`)
e **cards de dado** extraídos das frases faladas (`video_editor/finishing/cartoes.py`):

- **Nota de relevância (0 a 1)**: avalia cada menção considerando nome próprio
  (maiúsculas no `editorial/verbatim.json` do CrisperWhisper ou múltiplas
  palavras capitalizadas fora de `library.COMMON`), presença do nome inteiro no
  título/descrição do Wikimedia Commons, categoria (`marca`/`empresa`/`logo`,
  `lugar`, `produto`, `organizacao` valem mais; `pessoa` sempre vai para revisão;
  termos genéricos recebem nota `0`), repetição no vídeo (`2+` ocorrências) e,
  opcionalmente, similaridade CLIP caso `open_clip` e o modelo local
  `hf-hub:hiaac-nlp/CAPIVARA` já estejam no cache (sem downloads).
  - `nota >= 0,7` (e não é pessoa): pode entrar no modo automático.
  - `0,4 <= nota < 0,7` (ou pessoa): vai para `para_revisar`.
  - `< 0,4` ou termo genérico: vai para `descartadas`, com motivo.
- **Cards de dado**: identificam frases faladas com porcentagem, dinheiro ou
  `mil`/`milhões`/`bilhões` com unidade, geram PNG `1920×1080` com fundo preto
  (número grande, rótulo de até 6 palavras tiradas só da fala e linha de fonte
  opcional em cinza) e entram como camada `IMAGE_MODES` (`contain`) por 2,5 a 4 s.
  Se o SPEC informar `fontes_roteiro` (JSON `[{"numero", "texto", "fonte"}]`),
  o card exibe a fonte correspondente; sem casamento, sai sem linha de fonte.
- **Política e densidade**: no máximo 1 imagem ou card a cada 35 s (configurável),
  nada antes do fim do cartão de abertura nem sobre outra camada, e prioridade
  `card de dado > logo/marca > lugar`. Modos `auto`, `revisar` e `nao` continuam
  iguais.
- **Saídas**: além do vídeo final, grava `<nome>-imagens.json` com `aplicadas`,
  `para_revisar` e `descartadas` (tempo no final, menção, frase, nota, motivo,
  arquivo e crédito) e a folha de contato `<nome>-imagens.jpg` para os itens
  aplicados e para revisar.
