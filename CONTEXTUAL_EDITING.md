# Edição automática com contexto · política 3

No Studio, **Configurar análise de contexto · Gemini gratuito** salva a chave
localmente em `config/editorial_provider.local.json`, ignorado pelo Git. O campo
é protegido e limpo após salvar; consultas retornam apenas estado, modelo e presença
de configuração, nunca a chave. A pessoa confirma projeto sem faturamento, uso do
texto no gratuito e autorização textual. A escolha preenche o consentimento de
novos vídeos; cada job preserva seu próprio `send_text`. Clientes que omitem essa
opção continuam locais. Configurar a chave não envia nenhuma gravação.

O modelo inicial é `gemini-2.5-flash`. Há timeout de 30 s por chamada, sem retries
ocultos do SDK e no máximo uma repetição para erros transitórios 5xx. Quota,
credenciais, respostas inválidas e internet indisponível não ativam fallback pago.
O SDK é opcional; `requirements-editorial.txt` instala a dependência isolada.

## Decisões e limites

O texto é dividido em unidades de até 18 palavras usando pontuação e intervalos
de fala, sem depender dos segmentos do Whisper. Grupos sobrepostos de oito unidades
com passo quatro dão contexto a todos os pares adjacentes. Grupos são pacotes de
análise: não são intervalos de corte. Capítulos seguem a ordem original, com
janelas de 120 s e texto sem timestamps precisos explicitamente identificado.

A assistência roda em lotes de até oito itens/60 mil caracteres, sem teto de 160
candidatos. Uma primeira passagem registra resumos de todos os capítulos e
proteções para preparação de piada, punchline, callback e pausa expressiva. A
proteção inclui 1,2 s depois de cada unidade marcada. O áudio permanece local.

`contextual_restart` é uma classe separada. Pode reconhecer reformulações, mas
exige declaração explícita de abandono, ausência de repetição intencional/perda
de informação, tomada posterior e mapeamento de todas as palavras removidas para
palavras da tomada mantida. Os IDs devem existir e formar spans contíguos, em ordem.
Cada tentativa precisa de justificativa. Referências inválidas ou incompletas ficam.

O validador local preserva diferenças de números (incluindo centenas por extenso),
negações, nomes identificados conservadoramente, posse, tempo e quantificadores.
Palavras removidas e mantidas continuam exigindo probabilidade ASR >=0,9. Esses
controles são conservadores; não constituem uma prova formal de equivalência de
paráfrases. A avaliação humana real continua necessária para calibrar a classe.

Propostas sobrepostas são escolhidas individualmente; não há união de seus limites.
Informações sem correspondência, palavras sem tempo confiável, proteções humanas
e editoriais e tomada substituta também removida impedem aplicação. Limites finais
em frames são checados depois de qualquer ajuste.

Nos trechos candidatos de baixa confiança, o `medium` local pode refinar o ASR.
Não baixa pesos implicitamente nem altera uma transcrição com decisões anteriores.
Um journal recuperável vincula os dois documentos da atualização, impedindo que uma
interrupção ou edição humana faça a retomada sobrescrever alterações incompatíveis.
Propostas/caches são vinculados à transcrição e à política atualizadas.

As emendas usam pequenas sequências de até três frames de cada lado. Quando há salto
visual alto, testam limites interiores de até dois frames, preservando integralmente
as palavras autorizadas e todos os trechos mantidos. Não há teto de 48 verificações.
Isso mede diferença visual; não reconhece emoções nem garante gestos naturais.

## Conferência e entrega

Uma segunda passagem compara as emendas, a sequência mantida, o texto original de
cada capítulo e o mapa global. Exige um veredito para cada corte. Rejeições restauram
a proposta antes do commit e do render. Uma restauração aciona uma nova conferência;
se a conferência não estabilizar ou ficar indisponível, reinícios contextuais ficam.
Vereditos da IA nunca são registrados como aprovação humana.

O processamento apresenta preparação, análise de tomadas, validação, conferência
da sequência e exportação. O relatório inclui `contextual`, `contextual_refinement`,
`sequence_audit`, `contextual_applied`, `contextual_result` e `editorial_delivery`.
Sem assistência válida, mostra **Assistência editorial indisponível; limpeza local
concluída**. Sem reinício elegível após análise válida, mostra **Nenhum reinício
contextual seguro encontrado**. Corte de pausa não valida reinício contextual.

No editor, **Por que os trechos foram mantidos** apresenta razões e audição dos
grupos preservados. MP4 e SRT são exportados somente após as decisões finais.
O original, restauração e históricos permanecem disponíveis.

## Retomada e compatibilidade

Checkpoints e caches vinculam fonte, configuração, transcrição, edição, política,
prompts e modelo. A retomada automática usa apenas requests novos compatíveis e
sem alterações humanas. Após commit, reutiliza o relatório e a exportação atual.
Requests antigos sem identidade suficiente ou alterados continuam interrompidos
para retomada explícita. Nenhuma gravação antiga é migrada ou refeita implicitamente.

`POST /api/jobs/{id}/automatic/evaluation` aceita `expected_revision` e `send_text`
(booleano estrito, padrão falso). Cria uma versão separada, com consentimento próprio.
`GET/POST /api/editorial/settings` consultam/salvam a configuração local. Chaves e
erros de SDK não entram em respostas, caches, relatórios ou logs.

O gate tem liberação própria para `contextual_restart`: cinco gravações distintas
aprovadas da política vigente, naturalidade >=4/5, zero erro grave e pelo menos cinco
cortes intactos corretos em três fontes. Os cinco vídeos atuais são calibração,
sem aprovação humana fabricada ou alegação de generalização para gravações novas.

## Execução de calibração em 8 de outubro de 2026

Foram criados cinco jobs separados, mantendo os resultados anteriores. A configuração
editorial ainda estava sem chave, autorização e habilitação salvas: todas as execuções
concluíram pelo fallback local. Nenhum texto foi enviado ao Gemini e nenhum corte
`contextual_restart` foi aplicado. Estes resultados não validam essa classe.

| Gravação de 2026-09-26 | Cortes de pausa | Segundos removidos | Análise (s) | Exportação (s) | Total medido (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 23-02-28 | 6 | 1,68 | 68,05 | 305,48 | 390,51 |
| 22-44-37 | 16 | 22,18 | 38,44 | 267,20 | 310,67 |
| 22-22-22 | 12 | 7,00 | 47,83 | 341,47 | 395,97 |
| 21-53-36 | 23 | 12,22 | 51,91 | 517,69 | 579,67 |
| 21-22-22 | 40 | 18,15 | 93,27 | 616,00 | 735,59 |

São 97 cortes e 61,23 s removidos. Os tempos usam preparação reutilizada e não
representam transcrição completa de um vídeo novo. A exportação utiliza NVENC;
esta medição não demonstra ganho sobre as versões anteriores.

Os manifests estão em `scratch/contextual-first.json` e
`scratch/contextual-other-four.json`; a checagem independente está em
`scratch/contextual-final-checks.json`. O primeiro original foi comparado por SHA256;
os outros quatro por tamanho, mtime e inode. Os documentos dos jobs anteriores
foram comparados por SHA256. Não há avaliação humana de naturalidade registrada.

A implementação passou pela suíte de 140 testes e, após os ajustes finais,
por 69 testes direcionados de contexto, execução automática e avaliação. Houve
sobreposição entre essas rodadas; não são 209 testes distintos. A integração
contextual foi exercitada com respostas simuladas, incluindo quota indisponível,
restauração e retomada. A execução com o provider real depende da configuração
salva no Studio e ainda precisa ser verificada em gravações reais.
