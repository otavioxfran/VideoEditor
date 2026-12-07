# Limpeza de tropeços (`cli.py tropecos`)

Planeja cortes dos tropeços de fala de um job e, opcionalmente, aplica na edição.
Cada corte proposto é **verificado por ouvido**: o áudio de saída é transcrito antes e
depois do corte, e o corte só é aceito se não perder nenhuma palavra da transcrição de
referência (`transcript.json`). Nos tipos que a transcrição literal já denuncia
(repetição, início cortado, muleta e palavra esticada), a verificação também exige
prova de que o corte removeu mesmo um tropeço (som a menos ou palavra fora da
referência). A transcrição literal engana no tempo; por isso ela só serve para achar
candidatos, nunca para decidir o corte.

## Uso

```bat
python cli.py tropecos JOB_ID
python cli.py tropecos JOB_ID --aplicar
python cli.py tropecos JOB_ID --aplicar --revisao 195
```

- `tropecos JOB_ID` só planeja: grava `jobs/<id>/editorial/tropecos.json` e imprime um
  resumo em português. Nada é alterado na edição.
- `--aplicar` aplica somente os cortes aceitos, via `editing.mutate`, com o rótulo
  `tropecos: <tipo>` e `expected_revision` em cada ação. Depois reaudita as emendas
  novas e devolve 0,1 s nas que ficaram atropeladas.
- `--revisao N` recusa quando o `edit.json` não está na revisão N. Ao aplicar um plano
  já gravado, a revisão do plano também precisa ser a revisão atual; se a edição mudou,
  rode o plano de novo.
- `--modelo` (padrão `large-v3-turbo`) e `--dispositivo` (`cuda` cai para `cpu` quando
  a GPU não sobe) controlam o Whisper da transcrição literal e da verificação.
- `--jobs-dir PASTA` aponta para uma pasta de jobs alternativa. Serve para conferir um
  plano em cópia, sem escrever em `jobs/`.

## O que é detectado

| Tipo | Regra |
| --- | --- |
| repetição | palavra ou par repetido em sequência (`eu eu`, `a gente a gente`); corta a primeira ocorrência |
| começo cortado | palavra que é prefixo da seguinte (`tra trabalho`); corta o fragmento |
| muleta | hesitação (`hã`, `hum`, `ahn`, `é` longo) |
| voz sem palavra | som dentro de um trecho mantido que a transcrição literal não cobre |
| palavra segurada | palavra de até 3 letras com mais de 0,7 s; mantém 0,18 s no início e 0,10 s no fim |
| voz entre palavras | folga de pelo menos 0,45 s com voz entre duas palavras da referência; deixa 0,12 s (0,18 s após fim de frase) |
| palavra esticada | palavra longa demais para o número de letras; corta uma das rajadas separadas |

Dígitos e `%` nunca entram num corte: são conteúdo (números, porcentagens, siglas).
Palavras longas não são tratadas como "seguradas". Trechos em `edit.json["protected"]`
não são cortados nem deslocados, inclusive pela devolução de 0,1 s nas emendas.

## Arquivos

- `jobs/<id>/editorial/tropecos.json` — plano: revisão, modelo, cada candidato com
  início/fim no bruto, tipo, texto, contexto, tempo final, aceito ou não, motivo,
  palavras perdidas e o que a verificação ouviu antes/depois.
- `jobs/<id>/editorial/tropecos-literal.json` — cache da transcrição literal (modelo e
  marca do áudio). Apagar força uma nova transcrição.

## Organização do código

- `video_editor/tropecos/deteccao.py` — regras puras de detecção (sem áudio ou Whisper).
- `video_editor/tropecos/audio.py` — leitura/extração do áudio, energia, máscara de voz
  e montagem do áudio de saída (trechos mantidos + fades).
- `video_editor/tropecos/verificacao.py` — decisão por ouvido; o transcritor é injetado,
  então os testes usam um transcritor falso.
- `video_editor/tropecos/aplicacao.py` — aplicação via `editing.mutate` e reaudição das
  emendas novas.
- `video_editor/tropecos/cli.py` — orquestração, cache, plano e resumo.
