# Visão: gestos e rosto na auditoria e nas sugestões de corte

O editor olha a fala. Um criador que para no meio de uma frase e coça o nariz por dois
segundos deixa no material um trecho que o corte certo remove inteiro — a frase sem fim
e o gesto —, mas nada na transcrição mostra isso. Este módulo amostra a **imagem** da
gravação, transforma a detecção de rosto em sinais e usa esses sinais em dois lugares:

- na auditoria do vídeo final, numa seção própria (`## 7. Gestos`), para revisão humana;
- nas sugestões de corte de `editorial/gestos.json`, que alimentam a prévia única.

Nada é cortado automaticamente. O gesto só propõe; quem decide é a prévia.

## Sinais (`video_editor/visao/sinais.py`)

A gravação é lida a **4 quadros por segundo** (960x540), uma decodificação só, e cada
amostra vira uma detecção de rosto. O resultado fica cacheado por fonte em
`jobs/<id>/visual/gestos.json` (o mesmo padrão de cache de `analysis/framing.py`), com a
chave calculada a partir da identidade da fonte, do backend e da taxa/tamanho da amostra.
`--refazer` ignora o cache.

Dois backends atrás da mesma interface (`coletar` → amostras, `trechos_de` → sinais):

### `yunet` (sempre disponível)

Usa o mesmo `config/models/face_detection_yunet_2023mar.onnx` dos outros módulos. Cada
amostra guarda a caixa do rosto, a confiança e os cinco pontos (olhos, nariz, boca).

| Sinal | Como é medido |
|---|---|
| rosto sumiu | some a caixa com o criador em quadro antes (e normalmente depois) |
| confiança baixa | a caixa continua, mas a confiança cai em relação à mediana do próprio vídeo (piso 0,6, teto 0,8) |
| rosto encoberto | a caixa continua, mas os cinco pontos somem, saem da caixa ou colapsam (mão na frente) |
| cabeça virada | yaw pelos cinco pontos (`(nariz − meio dos olhos) / distância dos olhos`), como em `private/leitura/pose.py`, reimplementado aqui |
| movimento brusco | salto do centro da caixa entre duas amostras consecutivas |
| saiu do quadro | centro da caixa na margem do quadro |

Só **mudanças** contam: um sinal de estado exige uma amostra normal antes e outra depois.
Uma detecção globalmente fraca (webcam minúscula, criador sempre de perfil) não vira um
único trecho do vídeo inteiro.

O YuNet vê o rosto, não a mão: um gesto de mão sem mexer a cabeça pode passar batido por
este backend. Ele é o padrão porque não depende de nada além do OpenCV já instalado.

### `mediapipe` (opcional)

Só entra quando **as duas** condições valem:

1. `import mediapipe` funciona no venv principal;
2. `config/models/face_landmarker.task` e `config/models/hand_landmarker.task` existem.

Aí ele usa os blendshapes para `eyeBlinkLeft/Right` e `jawOpen` e os pontos das mãos para
detectar:

| Sinal | Como é medido |
|---|---|
| mão no rosto | qualquer ponto da mão dentro da caixa do rosto ampliada em 25% |
| piscada longa | `eyeBlinkLeft` e `eyeBlinkRight` > 0,6 por pelo menos 0,4 s |
| bocejo | `jawOpen` > 0,5 por pelo menos 0,6 s |

Sem o pacote ou sem os modelos, o backend cai no `yunet` e registra o motivo no log. Nada é
instalado nem baixado por este módulo.

Cada trecho sai como `{inicio, fim, duracao, tipo, detalhe, camera}`. `camera` é verdadeiro
quando o criador aparece em quadro perto do trecho (não é uma cena só de tela); a auditoria
usa isso para descartar o que não é gesto de quem está na câmera.

## Junção com a fala (`video_editor/tropecos/gestos.py`)

A função pura `juntar(trechos, palavras, timeline)` recebe os trechos de sinal, as palavras
da gravação (transcrição literal `editorial/verbatim.json`, ou `transcript.json`) e a
timeline da edição:

1. as palavras viram frases (pontuação final ou pausa ≥ 0,35 s); ruídos marcados pelo
   transcritor (`[lipsmack]`, eventos) não são fala;
2. uma frase é **sem fim** quando a última palavra não termina em `.?!…` e a frase é
   seguida de pausa ≥ 1 s **ou** de um recomeço (as três primeiras palavras se repetem na
   frase seguinte);
3. o gesto conta quando dura ≥ 0,6 s, está em cena câmera e começa na frase ou até 2,5 s
   depois dela — antes da primeira palavra da frase seguinte. Um gesto no meio da pausa que
   a frase travada deixou é exatamente o caso;
4. o corte proposto vai do **início da frase sem fim ao fim do gesto**, aparado no fim do
   trecho mantido pela edição e **sempre antes da primeira palavra da frase seguinte**.

O resultado é gravado em `jobs/<id>/editorial/gestos.json`:

```json
{
  "schema": 1,
  "job_id": "<id>",
  "revisao": 12,
  "backend": "yunet",
  "estado": "ok",
  "fonte_palavras": "editorial/verbatim.json",
  "sugestoes": [
    {
      "inicio": 12.5,
      "fim": 15.2,
      "sinais": ["cabeça virada"],
      "frase": "texto da frase que ficou sem fim",
      "motivo": "Frase sem fim (pausa de 2.3 s) com gesto de 1.8 s (...): ...",
      "final_inicio": 18.1,
      "final_fim": 20.8
    }
  ],
  "resumo": {"trechos": 41, "sugestoes": 1, "segundos": 2.7, "sinais": {"rosto encoberto": 3}}
}
```

Quando a medição não roda, o arquivo é gravado com `estado` diferente de `ok` e
`sugestoes: []`, para a prévia saber que não há nada a mostrar.

## CLI

```
python cli.py visao <job_id> [--backend yunet|mediapipe] [--refazer] [--jobs-dir PASTA]
```

Calcula os sinais (ou reusa o cache), grava `editorial/gestos.json` e mostra o resumo:

```
Visão (yunet): 41 trecho(s) com sinal, 1 sugestão(ões) de corte (nada aplicado).
- 0:12.5–0:15.2 (2.7 s) [cabeça virada] "texto da frase sem fim"
Arquivo: .../editorial/gestos.json
```

`--jobs-dir` existe para conferência numa cópia do job: só o cache e o JSON de sugestões
são gravados nessa cópia (nunca na pasta original dos jobs).

## Auditoria

`cli.py auditar` ganhou a etapa `gestos` (dá para pular com `--pular gestos`). Ela mede os
sinais na **gravação** do job, reaproveita o cache e traz cada trecho para o **tempo do
FINAL** usando a timeline do export e o gancho. Trechos cujo meio cai num corte da edição
não aparecem; os demais entram na seção `## 7. Gestos` com tempo final, tipo, duração e
detalhe.

A triagem é a mesma da VE-T20 (`status`/`motivo`):

- `descartado` — gesto fora de cena câmera ou mais curto que o mínimo (0,6 s);
- `confirmado` — gesto do criador em cena câmera.

## Juiz opcional (`video_editor/visao/juiz.py`)

`julgar(quadros, pergunta)` devolve `{"ok": bool, "motivo"}`. O backend padrão é `nenhum`:
nunca depende de modelo. O backend `smolvlm` roda o
`HuggingFaceTB/SmolVLM2-500M-Video-Instruct` num subprocesso do venv do CrisperWhisper
(`C:\Dev\video-editor\.venv-crisper\Scripts\python.exe`) **somente** se o modelo já estiver
no cache local do Hugging Face; senão volta para `nenhum`, sem baixar nada. O subprocesso
usa a mesma trava global de um modelo pesado por vez de `video_editor/verbatim/__init__.py`.
Hoje o juiz não decide nenhum corte: é uma segunda opinião para quem quiser experimentar.

## Testes

`tests/test_visao.py` monta séries sintéticas de detecção (sem vídeo), injeta um detector
falso, cobre cache por fonte/backend, a escolha de backend, o juiz `nenhum` e a junção
gesto + frase — inclusive que o corte nunca pega palavra da frase seguinte.
