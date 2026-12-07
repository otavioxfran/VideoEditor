# Auditoria do vídeo final (`cli.py auditar`)

Roda a auditoria completa de um vídeo **final** e grava **um relatório em Markdown**. O comando só relata: não corta nada, não mexe em `jobs/` nem nos vídeos e não checa fatos na web. Quem decide o que corrigir é você (ou o Claude) lendo o relatório.

## Como usar

```bash
python cli.py auditar namorada-ia
```

- `namorada-ia` vira `~/Videos/Editados/v2/namorada-ia-final.mp4` (a pasta muda com a variável `VIDEO_EDITOR_FINAIS`). Também aceita um `job_id`, e nesse caso o vídeo vem de `--video`.
- O job sai de `private/fase1` (os dicionários `VIDEOS`/`GANCHOS`, lidos sem executar o arquivo). Sem esse mapa, vale o único job cujo export cabe na duração do final. Para forçar um job, use `--job ID`.
- O export usado é o mais novo que esteja completo e cuja duração caiba no final. A diferença de duração é o gancho, então todos os tempos do relatório estão no tempo **do final**. Se o `edit.json` já estiver numa revisão mais nova que a do final, o relatório avisa.

Opções:

| Opção | Para quê |
|---|---|
| `--out PASTA` | Onde gravar (padrão: `<pasta do vídeo>/auditoria/`) |
| `--pular frames visual emendas fala ocr removida` | Pula etapas (para uma passada rápida) |
| `--tiras` | Grava também a tira com os 6 quadros antes e os 6 depois de cada emenda |
| `--video`, `--job` | Informam o vídeo ou o job à mão |

Saída: `<nome>-auditoria.md`, mais dois caches que a próxima rodada reaproveita se o vídeo não mudar: `<nome>-fala.json` (a transcrição do final) e `<nome>-ocr*.tsv` (o OCR).

## O que o relatório traz

1. **Alarmes visuais**: flash (um ou dois quadros fora), imagem congelada (≥ 0,5 s com o quadro inteiro parado), webcam parada (≥ 0,3 s no quadrado da webcam), preto, pulo de rosto numa emenda e trecho curtíssimo (keep com menos de 0,25 s).
2. **Emendas**: corte que pega palavra no meio, emenda atropelada (menos de 0,12 s de pausa somando os dois lados) e buraco (mais de 0,75 s). Tudo medido na energia do áudio original.
3. **Fala final**: o áudio do final é transcrito de novo com o Whisper large-v3-turbo em modo literal. Daí saem frases repetidas (a mesma sequência de 4 ou mais palavras dita duas vezes em até 90 s), sobras de frase (frase curta que termina no ar ou que recomeça logo depois), tropeços de palavra (como "eu eu", "tra trabalho", muleta ou palavra esticada) e som sem palavra junto de uma emenda.
4. **Números fala × tela**: um número que entra na tela (OCR) e um número falado perto dele que são parecidos mas diferentes, como 82% no card e "setenta e dois" na fala.
5. **Texto espelhado**: nos segundos com a webcam em tela cheia, o quadro é virado e passa de novo pelo OCR. Se só a versão virada lê palavras reais, há texto espelhado na tela.
6. **Fala removida ≥ 1 s**: cortes com pelo menos 3 palavras da transcrição de referência, para conferir se alguma piada boa ficou de fora.

Checagem de fatos e risco jurídico ou de plataforma continuam manuais.

## Requisitos

- FFmpeg no PATH.
- Whisper `large-v3-turbo` já baixado (`python cli.py download-model large-v3-turbo`). Roda offline, com GPU se houver.
- OCR do Windows em pt-BR: `video_editor/auditoria/ocr.ps1`, chamado pelo `powershell.exe` 5.1, gratuito e offline. Fora do Windows, as seções 4 e 5 aparecem como "não rodou".
- Modelo de rosto YuNet em `config/models/face_detection_yunet_2023mar.onnx` (para pulo de rosto e webcam em tela cheia).

## Testes

`tests/test_auditoria.py` usa dados e vídeo sintéticos e não acessa a rede. Os testes que chamam FFmpeg ou o OCR levam `@pytest.mark.slow`.
