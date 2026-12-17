# Montagem por roteiro (`python -m video_editor.montagem`)

A montagem por roteiro substitui a pilha de regras locais por quatro camadas:
a transcrição literal já gerada pelo CrisperWhisper em `editorial/verbatim.json`,
a decisão editorial lendo a fala inteira, o corte no silêncio real com pausa
variável e a conferência contra a transcrição do vídeo final.

## Uso

```bat
python -m video_editor.montagem preparar JOB [--mapa arquivo.txt]
python -m video_editor.montagem decidir JOB [--mapa arquivo.txt] [--modelo M]
python -m video_editor.montagem aplicar JOB [--decisao arquivo.json] [--seco]
python -m video_editor.montagem conferir JOB --final-fala arquivo.json
```

Todas as opções aceitam `--jobs-dir PASTA` para trabalhar numa cópia de jobs.
As mensagens são em português do Brasil.

- `preparar` lê `editorial/verbatim.json` e escreve `editorial/montagem-roteiro.md`
  com as regras editoriais, o mapa mental opcional, os grupos de takes candidatos
  e as frases numeradas. Frases com repetição interna de 1–4 palavras ou com
  palavra interrompida (`corte`) mostram também as palavras numeradas
  (`12.1`, `12.2`…), para permitir cortar só um pedaço com `de`/`ate`.
  Também calcula os alertas automáticos, grava `editorial/montagem-alertas.json`
  e imprime um resumo por tipo no fim.
- `decidir` calcula os mesmos alertas (gravando `editorial/montagem-alertas.json`),
  monta o mesmo texto como prompt, chama a função pública
  `video_editor.editorial.opencode_cli.gerar(prompt, modelo=..., timeout=..., executor=...)`
  e pede só JSON. A resposta é validada contra as frases e gravada em
  `editorial/montagem-decisao.json`; se o OpenCode falhar ou responder algo que
  não é JSON, o comando termina com erro claro e não grava decisão inventada.
- `aplicar` lê a decisão (ou `--decisao ARQUIVO`), planeja os cortes com o áudio
  de `audio/extracted_16k.wav`, restaura toda a mídia (`action: restore`, 0 →
  duração) e aplica os cortes novos via `editing.mutate`, com rótulo
  `montagem: <motivo>`. Antes grava a cópia do edit anterior em
  `editorial/montagem-edit-anterior.json`. Trechos `protected` do edit nunca
  são cortados: um corte que os tocaria é dividido/recortado. `--seco` imprime
  o plano (`mm:ss.s–mm:ss.s motivo · texto removido`) sem gravar nada.
- `conferir` compara as palavras que deveriam ficar segundo a decisão com a
  transcrição literal do vídeo final (`--final-fala`, objeto com `palavras` ou
  lista `{w,s,e}`) e imprime/salva `editorial/montagem-conferencia.md`.

Sem decisão existente, `aplicar` orienta rodar `preparar` ou `decidir`.

## Formato da decisão

```json
{"versao": 1, "fonte": "claude|deepseek|manual",
 "cortar": [{"frase": 12, "motivo": "take repetido (fica a 14)"},
            {"frase": 13, "de": 1, "ate": 5, "motivo": "falso começo"}],
 "pausas": [{"depois_da_frase": 20, "tipo": "piada"}],
 "notas": "texto livre"}
```

Toda frase não listada em `cortar` fica. `de`/`ate` são índices de palavra
dentro da frase, 1-based e inclusivos. `pausas.tipo` é `piada` (0,70 s antes
da frase seguinte) ou `respiro` (0,45 s). `validar_decisao` rejeita frase
inexistente, `de > ate`, índice fora da frase, par `de`/`ate` incompleto e tipo
de pausa inválido.

## Regras editoriais

As regras vão no roteiro e no prompt: take repetido fica na última tentativa
completa (ou na melhor completa); falso começo sai só no trecho abandonado;
frase cortada não retomada sai se não fizer falta; muleta isolada sai e `né?`
final fica; piada, tangente e xingamento ficam; comentário de bastidor sai;
informação do mapa mental dita uma única vez nunca é cortada.

## Alertas

`alertas.calcular(palavras, frases, outras=None)` devolve `{id_da_frase: [alertas]}`
com `{"tipo": ..., "texto": ...}` em português. O roteiro e o prompt mostram
cada alerta como `   ⚠ <texto>` logo abaixo da frase; o cabeçalho explica os
alertas e lembra a regra 8. Os tipos são:

Antes de comparar, os tokens passam por uma normalização comum: minúsculas, sem
acento, sem pontuação nas bordas e divididos em `"`, `:` e `—` (assim
`assim:"Ah,` vira `assim` + `ah`). Números por extenso viram algarismos com
`verbatim.normalizar_numeros`, algarismos perdem `.`/`,`/espaço (`4 .650` →
`4650`) e números casam pelo prefixo significativo (`quatro mil` casa com
`4.650`); `%` e "por cento" são iguais. Equivalências faladas são tratadas como
o mesmo token: `pro` = `para o`, `pra` = `para`, `pros` = `para os`, `pras` =
`para as`, `tá` = `está`, `tô` = `estou`, `porque` = `por que` = `por quê`,
`cê` = `você`, `num` = `não`. Junção ou separação de palavras vizinhas (`no
bank` × `nubank`) é comparada pela concatenação de 1–2 tokens. Muletas
(`é`, `hã`, `ah`, `hum`, `né`) e palavras funcionais de até 3 letras (`e`, `ó`,
`só`, `são`, `tá`, artigos, preposições e pronomes curtos) não geram alerta,
exceto palavra com `corte` (termina em `-`), que sempre conta.

- `abandono`: frase com até 5 palavras de fala (sem `evento`), sem pontuação final
  `.?!…`, seguida de silêncio de pelo menos 1,5 s até a próxima palavra de fala
  (eventos no meio não contam), ou frase com palavra marcada `corte`.
- `retomada`: frase seguinte (ou até 2 adiante, dentro de 30 s) começa repetindo
  pelo menos 2 palavras iniciais da frase atual, ou a atual é prefixo da seguinte
  com pelo menos 2 palavras.
- `divergencia`: com transcrições alternativas em `outras` (sem contar
  `pretendido`), a palavra do verbatim não tem correspondente em nenhuma delas
  dentro de `[s - 0,3, e + 0,3]`. Havendo duas ou mais alternativas, elas também
  precisam concordar entre si na normalização; aí o alerta é único:
  `"dois" — whisper e cohere ouviram "12"`. Com uma alternativa só, vale o
  formato com o que ela ouviu: `"Praze" não aparece em whisper (ouviu: "Frase")`.
- `confianca`: palavra de fala com probabilidade `p < 0,35`, quando o verbatim
  traz `p`.
- `pretendido`: com uma transcrição de nome `pretendido` em `outras`, palavras
  consecutivas do verbatim que não têm correspondente nela são agrupadas num
  trecho (`trecho "todo mundo tem um tio" some na versão pretendida`). O alerta
  só aparece quando o trecho tem pelo menos 2 palavras não ignoradas ou quando
  alguma palavra sumida não aparece em nenhuma fonte alternativa (como um
  tropeço do tipo `Praze`). Ficam suprimidos os alertas `pretendido` de uma
  frase que é o take posterior de uma `retomada` (a frase anterior, até 2 frases
  antes e 30 s, recomeça igual ou é prefixo desta): o pretendido ficou com o
  primeiro take, e a regra editorial manda ficar o último.

Cada tipo tem no máximo 3 alertas detalhados por frase; o resto vira um alerta
`+N` daquele tipo (por exemplo, `+2`).

Fontes opcionais lidas do job por `preparar` e `decidir`: `transcript.json`
(`segments[].words[]` → `whisper`), `editorial/verbatim-pretendido.json`
(`palavras` → `pretendido`) e `editorial/segunda-opiniao.json` (`palavras` e
`modelo` → nome do modelo ou `segunda-opiniao`). O resultado também é gravado em
`editorial/montagem-alertas.json` (`{"versao": 1, "fontes": [...], "alertas": ...}`).

## Corte no silêncio real (`bordas.py`)

A voz real de cada palavra é medida em quadros de 10 ms pela união do Silero
VAD (`faster_whisper.vad.get_speech_timestamps`) com a energia RMS
(`tropecos.audio.energia`) acima de `percentil 90 da fala - 35 dB`. O fim real
de A avança a partir de `A.e` enquanto houver voz (máximo 0,35 s e nunca além
do início da próxima palavra transcrita); o começo real de B recua do mesmo
jeito a partir de `B.s`.

- Palavra evento entre duas removidas sai junto.
- Antes da primeira mantida e depois da última, corta até a borda da mídia
  deixando `PAUSA_BORDA` (0,18 s) de respiro.
- Para trecho removido entre mantidas A e B e para silêncio interno maior que
  o alvo: a pausa alvo vem da pontuação de A (vírgula/sem pontuação 0,18 s;
  ponto 0,32 s; `?`/`!` 0,38 s) ou de `pausas` (`respiro` 0,45 s, `piada`
  0,70 s). Silêncio original menor que o alvo fica como está; o corte preserva
  ~40% depois do fim real de A e ~60% antes do começo real de B, e desliza as
  bordas para o quadro de menor energia numa janela de ±30 ms, sem invadir a
  voz de A nem a de B. Fala grudada corta no vale e registra `grudado` no
  motivo.
- Cortes que se tocam (< 20 ms) são unidos; sobras de mídia mantida < 80 ms
  entre dois cortes viram um único corte.

As constantes ficam no topo de `bordas.py`, cada uma comentada.

## Conferência (`conferencia.py`)

`conferir(palavras_decididas, palavras_final)` normaliza as palavras
(minúsculas, sem acento/pontuação), ignora números por extenso × algarismo,
`pra`/`para`, `tá`/`está` e muletas isoladas (`hã`, `hum`, `é`…), e usa
`difflib.SequenceMatcher` para devolver `faltando` (com tempo final aproximado
do vizinho), `sobrando`, `trocadas`, `taxa_acerto` e um `markdown` curto.

## Organização e limitações

- `video_editor/montagem/frases.py`: agrupamento em frases, normalização,
  `candidatos_take` e detecção de repetição interna.
- `alertas.py`: alertas automáticos de abandono, retomada, divergência de
  transcrições, baixa confiança e palavra ausente na versão pretendida.
- `roteiro.py`: roteiro, validação, extração de JSON e chamada ao OpenCode.
- `bordas.py`: máscara de voz (VAD + energia), pausas variáveis e intervalos.
- `aplicar.py`: backup, restauração, aplicação via `editing.mutate` e `--seco`.
- `conferencia.py`: comparação com a transcrição final e markdown.
- `__main__.py`: CLI.

Limitações: depende de `editorial/verbatim.json` e do áudio extraído existentes;
o VAD usa o modelo ONNX local do `faster-whisper` (sem rede); a conferência
depende de uma transcrição final no formato `{w,s,e}` e compara texto
normalizado, não intenção; trechos `protected` são respeitados recortando o
plano antes de aplicar, não alterando o próprio `editing.mutate`.
