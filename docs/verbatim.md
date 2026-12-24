# Transcrição literal com CrisperWhisper

O Whisper (`faster-whisper`, `large-v3-turbo`) "limpa" a fala: junta dois takes da mesma frase,
some com recomeços e palavras cortadas. O **CrisperWhisper 2.0** transcreve de forma literal e
marca o que ficou pela metade (palavra cortada termina em `-`). A auditoria usa essa transcrição
quando o ambiente separado está disponível; sem ele, cai para o Whisper de sempre.

O venv principal **não** tem torch e **não** importa `crisperwhisper`. Todo o trabalho pesado
roda num subprocesso (`video_editor/verbatim/worker.py`) apontado para o venv separado.

## Instalação do venv separado (uv)

Na raiz do projeto:

```
uv venv .venv-crisper --python 3.11
uv pip install --python .venv-crisper/Scripts/python.exe torch --index-url https://download.pytorch.org/whl/cu124
uv pip install --python .venv-crisper/Scripts/python.exe "crisperwhisper[transformers]>=2.1.0"
```

O caminho padrão procurado é `.venv-crisper\Scripts\python.exe`, dentro da pasta do projeto
(primeiro no worktree, depois no projeto principal). Para apontar outro lugar, defina
`CRISPER_PYTHON` com o caminho do `python.exe`. O `.venv-crisper/` fica no `.gitignore`.

## Modelos

O modelo é escolhido por nome, carregado **uma vez por processo** e reaproveitado entre janelas
e arquivos:

| Nome | Uso |
|---|---|
| `turbo` | padrão; melhor equilíbrio em PT-BR |
| `small` | mais rápido, menos preciso |
| `medium` | intermediário |
| `large` | mais lento e mais preciso |

Só o `turbo` está em cache neste computador. Não baixe outros modelos sem necessidade.

## Tempos medidos

Máquina: RTX 2060, torch 2.6 + cu124, `crisperwhisper` 2.1.0 (backend `transformers`).

- 24 s de áudio, modelo `turbo`: ~9 s de transcrição (medida do contrato).
- 60 s de fala sintética em PT-BR (voz Maria do Windows, gerada com `System.Speech`):
  **126 palavras em 43,3 s** no total da chamada, incluindo a carga do modelo no processo novo.
- A carga do modelo domina chamadas curtas (o contrato mede ~100 s para carregar). Para vários
  arquivos, uma única chamada ao worker reaproveita o modelo.

Áudio longo é fatiado em janelas de ~30 s com ~2 s de sobreposição, cortando num ponto de
silêncio quando existe. Na sobreposição, cada palavra fica na janela em que está mais longe da
borda, então nada aparece duplicado.

## Formato de `verbatim.json`

`video_editor/verbatim/garantir(jobs, job_id, modelo='turbo')` grava (ou reaproveita)
`jobs/<id>/editorial/verbatim.json`:

```json
{"versao": 1, "modelo": "turbo", "fonte": "<caminho da mídia>", "fonte_tamanho": 0,
 "fonte_mtime": 0.0,
 "palavras": [{"w": "gesto-", "s": 10.34, "e": 10.80, "corte": true, "evento": false}],
 "texto": "..."}
```

Os tempos são segundos da mídia de origem do job. O cache vale enquanto tamanho, mtime da mídia
e modelo forem os mesmos; `--refazer` ignora o cache.

Palavras no formato de cada item:

- `w`: texto literal (pode terminar em `-` quando a palavra foi cortada);
- `s` / `e`: início e fim em segundos;
- `corte`: termina em hífen (fala abandonada no meio);
- `evento`: é uma etiqueta entre colchetes, como `[laughter]` ou `[uh]`.

## Uso

```
python cli.py verbatim JOB_ID [--modelo turbo] [--refazer]
python cli.py auditar NOME_DO_VIDEO
```

O subcomando `verbatim` imprime quantas palavras, quantos cortes (`-`) e o tempo gasto. A
auditoria anota no cabeçalho do relatório qual transcritor foi usado e, quando o Crisper está
disponível, acrescenta a seção **"Voz sem palavra (vídeo inteiro)"**: trechos com energia de voz
e nenhuma palavra transcrita em qualquer ponto do final (≥ 0,6 s, até 30 linhas).

## Transcrições extras

Além do verbatim literal, a montagem gera dois arquivos opcionais em `editorial/` para
alimentar os alertas automáticos do roteiro:

- `verbatim-pretendido.json`: o mesmo CrisperWhisper `turbo`, mas com `modo="intended"`.
  A versão pretendida apaga sozinha take abandonado, falso começo e muletas como "Ale, ah";
  o que some em relação ao verbatim literal é um bom sinal de tropeço (alertas `pretendido`).
- `segunda-opiniao.json`: transcrição com o **Cohere Transcribe 2**
  (`CohereLabs/cohere-transcribe-2.0`, `modelo: "cohere-transcribe-2.0"`), que costuma
  ouvir melhor palavras que o Crisper erra. A divergência entre as duas transcrições vira
  alertas `divergencia`.

Os dois workers rodam no mesmo `.venv-crisper`, um de cada vez na GPU. O custo medido é de
cerca de **4 minutos cada** num vídeo de 12 minutos na RTX 2060 (o Cohere ocupa cerca de
**4 GB de VRAM**). O cache reaproveita cada arquivo enquanto versão, fonte, tamanho, mtime e
modelo/modo não mudarem; `--refazer` ignora o cache. Se um dos motores falhar, o outro continua
e a falha é registrada no log, sem derrubar a montagem.

Os comandos `preparar` e `decidir` da montagem chamam `verbatim.garantir_extras` antes de montar
o roteiro; use `--sem-extras` para pular essa etapa. Para gerar só os arquivos:

```
python -m video_editor.montagem extras JOB [--refazer]
```

## Licença

- Os pesos do CrisperWhisper estão sob a **"Nyra Health Non-Commercial Research License"**.
  Uso comercial exige uma licença da Nyra Health.
- O código do projeto é **MIT**.

Referência: <https://github.com/nyrahealth/CrisperWhisper>
