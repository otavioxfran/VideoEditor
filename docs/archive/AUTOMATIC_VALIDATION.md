# Validação da edição automática — 7 de outubro de 2026

Implementação e contratos: [AUTOMATIC_EDITING.md](AUTOMATIC_EDITING.md).

## Evidência técnica

A suite final passou em **103 testes (77,91 segundos)**, incluindo as regressões de
origem temporal da análise visual e proteção da tomada substituta após alinhamento
aos frames. O aviso existente de depreciação do TestClient não causou falhas.

Os testes exercitam palavras após alinhamento aos frames, referências editoriais
separadas, restauração parcial, concorrência com edição humana, redução do lote em
falta de memória, consentimento textual, propostas inválidas, pausas expressivas,
números/negações, emenda temporária, retomada e exportação imutável.
Integrações reais do FFmpeg verificam vídeo, pulsos de áudio e SRT, MOV com offsets,
MKV variável, áudio após o último frame, batches de render e NVENC/NVDEC.

Na interface, criação e abertura de jobs, corte/desfazer em workspace de teste,
escuta contextual e escuta da emenda sem salvar foram exercitados no navegador.
Nenhuma avaliação humana foi preenchida pelo agente.

## PC e calibração

Ryzen 7 2700, aproximadamente 16 GB de RAM, RTX 2060 de 6 GB. Temporários no D.
Whisper small com int8_float16; medium local disponível para frases duvidosas.
Uma tarefa pesada por vez, com análise leve de áudio na CPU em paralelo ao ASR.

| Lote ASR | Tempo de 60 s de áudio | Concordância com lote 1 | Números/negações iguais | Escolhido |
| --- | ---: | ---: | --- | --- |
| 1 | 3,938 s | 100% | Sim | Sim |
| 2 | 2,219 s | 90,17% | Não | Não |
| 4 | 1,984 s | 90,17% | Não | Não |
| 8 | 1,938 s | 90,17% | Não | Não |

A comparação mede consistência, não acurácia contra transcrição humana.
Os lotes maiores não passaram no mesmo critério de qualidade.
No ensaio de exportação de 60 s em 1080p60, a decodificação por GPU reduziu
12,52 s para 8,53 s. Não se extrapola esse ganho para todas as fontes.

## Gravações reais

O primeiro benchmark técnico processou cinco arquivos de D:\Videos e confirmou
SHA-256 do original igual antes/depois. Dados completos em
`scratch/automatic-benchmark/report.json`.

| Gravação de 26/09 | Duração | Preparação | Fluxo até MP4/SRT | RAM do processo, pico | VRAM observada, pico |
| --- | ---: | ---: | ---: | ---: | ---: |
| 23-02-28 | 9 min 59 s | 40,61 s | 130,67 s | 862 MiB | 1835 MiB |
| 22-44-37 | 13 min 27 s | 60,99 s | 195,55 s | 1142 MiB | 1812 MiB |
| 22-22-22 | 19 min 31 s | 109,23 s | 300,61 s | 1310 MiB | 2069 MiB |
| 21-53-36 | 28 min 11 s | 146,78 s | 438,88 s | 1492 MiB | 1691 MiB |
| 21-22-22 | 28 min 50 s | 183,84 s | 501,52 s | 2173 MiB | 2868 MiB |

Esses tempos pertencem ao primeiro ensaio, anterior aos últimos ajustes e à
ativação de NVDEC. Os pesos medium ficaram disponíveis durante o quinto caso.
Não representam um benchmark novo da versão final congelada. Os mesmos cinco
jobs receberam relatórios atualizados e exportações compatíveis com NVDEC.

Os cinco casos mantiveram todos os candidatos: nenhum corte novo foi aplicado
automaticamente nesta amostra. Isso demonstra a conclusão técnica do fluxo,
mas não demonstra remoção correta de retakes nem naturalidade de edição.
Os MP4/SRT estão no Studio e a revisão opcional mostra os candidatos preservados.

A gravação `Criacao de criativo.mp4`, de **35 min 26 s**, concluiu uma nova execução
completa em **389,94 s (6 min 30 s)**, em 1280x720 e 29,97 fps. A preparação levou
302,34 s, incluindo 195,94 s de ASR/refinamento e 93,73 s de proxy; a exportação
levou 86,31 s. Foram observados picos de 2034 MiB de RAM do processo e 2893 MiB de
VRAM. SHA-256 do raw permaneceu igual. O medium revisitou 20 frases e substituiu
13 transcrições conforme os critérios de confiança, sem referência humana de ASR.
Dados: `scratch/automatic-benchmark-long/report.json`.

Os últimos ajustes de proteção editorial ocorreram durante esse benchmark, sem
alterar a transcrição ou o render. O relatório de execução foi preservado em
`scratch/automatic-benchmark-long/execution-automatic-report.json`; depois a análise
editorial foi renovada com a versão vigente, reutilizando a exportação compatível.
Esse sexto arquivo amplia o ensaio de desempenho, sem ser aprovação de naturalidade.

Na verificação final por API, os seis jobs estavam concluídos, com relatório da
política vigente e MP4/SRT acessíveis. Todos reutilizaram a exportação compatível
na última reavaliação e indicaram decodificação por GPU. Nenhum corte novo foi
aplicado nessa amostra. Evidência: `scratch/automatic-final-check.json`.

## Aceitação ainda pendente

Zero avaliações humanas reais registradas. As classes novas permanecem bloqueadas
até cinco avaliações distintas da versão vigente, sem perdas graves de sentido ou
palavras truncadas e com naturalidade de pelo menos 4/5. A avaliação exige o MP4
concluído correspondente à edição atual e assistir integralmente com áudio.

Os arquivos existentes já apareceram no histórico do projeto. Não são apresentados
como cinco vídeos inéditos ou holdout independente. A pasta fornecida não contém
uma gravação de 60 minutos; esse alvo de desempenho permanece sem medição.
Gemini é opcional e não está configurado; nenhum texto foi enviado a um provider.

## Etapa posterior: cortes reais em avaliação

O resultado sem cortes acima é o registro histórico da primeira execução padrão.
A etapa experimental posterior produziu cinco versões separadas com 98 cortes de
pausa, preservando esses jobs e os originais. Ver [resultados e limitações](AUTOMATIC_EVALUATION.md).
A liberação atual funciona por classe, com exemplos corretos em três gravações,
além das cinco avaliações válidas. Nenhuma aprovação humana foi gerada.
