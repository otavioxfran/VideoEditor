# Auditoria do vídeo final (`cli.py auditar`)

Roda a auditoria completa de um vídeo **final** e grava **um relatório em Markdown**. O comando só relata: não corta nada, não mexe em `jobs/` nem nos vídeos e não checa fatos na web. Quem decide o que corrigir é você lendo o relatório.

## Como usar

```bash
python cli.py auditar meu-video
```

- `meu-video` vira `~/Videos/Editados/v2/meu-video-final.mp4` (a pasta muda com a variável `VIDEO_EDITOR_FINAIS`). Também aceita um `job_id`, e nesse caso o vídeo vem de `--video`.
- Vale o único job cujo export cabe na duração do final. Para forçar um job, use `--job ID`.
- O export usado é o mais novo que esteja completo e cuja duração caiba no final. A diferença de duração é o gancho, então todos os tempos do relatório estão no tempo **do final**. Se o `edit.json` já estiver numa revisão mais nova que a do final, o relatório avisa.

Opções:

| Opção | Para quê |
|---|---|
| `--out PASTA` | Onde gravar (padrão: `<pasta do vídeo>/auditoria/`) |
| `--pular frames visual emendas fala ocr removida` | Pula etapas (para uma passada rápida) |
| `--tiras` | Grava a ficha de **todas** as emendas em `<nome>-emendas/` |
| `--fichas` | Grava a ficha só das emendas que cortaram fala ou têm alerta (a produção usa esta) |
| `--video`, `--job` | Informam o vídeo ou o job à mão |

Saída: `<nome>-auditoria.md`, `<nome>-auditoria.json` (a triagem item a item) e mais dois caches que a próxima rodada reaproveita se o vídeo não mudar: `<nome>-fala.json` (a transcrição do final) e `<nome>-ocr*.tsv` (o OCR).

## Fichas das emendas

Cada ficha é um JPEG de 1080 px de largura, feito para revisar no celular:

- 4 quadros antes da emenda (1 s, 0,5 s, 0,2 s e o último) e 4 depois (o primeiro, 0,2 s, 0,5 s e 1 s);
- a onda do áudio do final, 2 s de cada lado, com a emenda marcada em vermelho;
- o que se ouve antes, o que o corte tirou (em vermelho) e o que se ouve depois. As palavras vêm da
  transcrição literal da gravação (`editorial/verbatim.json`) ou, sem ela, do `transcript.json`;
- os alertas da emenda (palavra cortada, atropelada, buraco, pulo de rosto, trecho curtíssimo) no canto.

A pasta é limpa a cada rodada, então só ficam as fichas do final atual.

## O que o relatório traz

1. **Alarmes visuais**: flash (um ou dois quadros fora), imagem congelada (≥ 0,5 s com o quadro inteiro parado), webcam parada (≥ 0,3 s no quadrado da webcam), preto, pulo de rosto numa emenda e trecho curtíssimo (keep com menos de 0,25 s).
2. **Emendas**: corte que pega palavra no meio, emenda atropelada (menos de 0,12 s de pausa somando os dois lados) e buraco (mais de 0,75 s). Tudo medido na energia do áudio original.
3. **Fala final**: o áudio do final é transcrito de novo com o Whisper large-v3-turbo em modo literal. Daí saem frases repetidas (a mesma sequência de 4 ou mais palavras dita duas vezes em até 90 s), sobras de frase (frase curta que termina no ar ou que recomeça logo depois), tropeços de palavra (como "eu eu", "tra trabalho", muleta ou palavra esticada) e som sem palavra junto de uma emenda.
4. **Números fala × tela**: um número que entra na tela (OCR) e um número falado perto dele que são parecidos mas diferentes, como 82% no card e "setenta e dois" na fala.
5. **Texto espelhado**: nos segundos com a webcam em tela cheia, o quadro é virado e passa de novo pelo OCR. Se só a versão virada lê palavras reais, há texto espelhado na tela.
6. **Fala removida ≥ 1 s**: cortes com pelo menos 3 palavras da transcrição de referência, para conferir se alguma piada boa ficou de fora.

## Triagem automática (só o real vai para revisão)

Antes de montar o relatório, cada alerta passa por uma triagem que tenta explicá-lo. O item ganha
`status` (`confirmado`, `descartado` ou `incerto`) e um `motivo` curto. O resumo mostra, por
categoria, quantos ficaram **a revisar** (confirmados + incertos) e quantos foram **descartados**;
os descartados ficam recolhidos no fim de cada seção, com o motivo. O `<nome>-auditoria.json`
guarda todos os itens com `status` e `motivo` (é o que a prévia futura vai ler). A publicação conta
só os `a revisar`; uma auditoria antiga, sem o `.json`, continua contando como antes.

A triagem lê a gravação original — `jobs/<id>/editorial/verbatim.json` (literal, quando existe) ou
`transcript.json` (referência) — e o plano de enquadramento do export. Sem os dois, nada é
descartado e os itens ficam todos `incerto`, com aviso no log; a auditoria nunca quebra por causa
disso.

Regras gerais (nenhuma frase, tempo ou id de vídeo fica no código):

- **Repetição de palavra ou frase**: leva as duas ocorrências do final para o tempo da gravação.
  Se a gravação tem a sequência em um ponto só e não há emenda entre elas, é artefato do
  transcritor → `descartado`. Se há emenda entre as duas, a emenda juntou duas tentativas →
  `confirmado`. Se a gravação também repete, a repetição sobrou no final → `confirmado`.
- **Lista dita de propósito**: o mesmo começo com a palavra final diferente em cada ocorrência
  (duas ou mais) → `descartado`.
- **Ênfase (anadiplose)**: a primeira ocorrência fecha a frase e a segunda abre a seguinte, sem
  palavra cortada nem muleta entre elas → `descartado`.
- **Pulo de rosto**: o plano de enquadramento do export diz se a emenda troca 100%/110%; quando o
  plano não cobre a emenda, a altura do rosto é medida nos quadros antes e depois (YuNet). Uma
  razão perto da escala do punch-in (padrão 1,10 ± 0,04) é troca planejada → `descartado`.
- **Voz sem palavra**: se a gravação tem palavra cobrindo o trecho, o transcritor do final só a
  engoliu → `descartado`.
- **Número da tela × falado**: se o número da tela também aparece falado na janela de comparação,
  está tudo certo → `descartado`.
- **Emenda que “corta palavra”**: se o corte cai num silêncio da gravação, ou se nenhuma palavra
  saiu partida no final, → `descartado`; se o final tem a palavra cortada (marcada com `-` pelo
  transcritor literal), → `confirmado`.

O que nenhuma regra decide fica `incerto` e vai para a revisão junto com os confirmados.

Checagem de fatos e risco jurídico ou de plataforma continuam manuais.

## Requisitos

- FFmpeg no PATH.
- Whisper `large-v3-turbo` já baixado (`python cli.py download-model large-v3-turbo`). Roda offline, com GPU se houver.
- OCR do Windows em pt-BR: `video_editor/auditoria/ocr.ps1`, chamado pelo `powershell.exe` 5.1, gratuito e offline. Fora do Windows, as seções 4 e 5 aparecem como "não rodou".
- Modelo de rosto YuNet em `config/models/face_detection_yunet_2023mar.onnx` (para pulo de rosto e webcam em tela cheia).

## Testes

`tests/test_auditoria.py` usa dados e vídeo sintéticos e não acessa a rede. Os testes que chamam FFmpeg ou o OCR levam `@pytest.mark.slow`.
