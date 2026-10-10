# Edições experimentais com cortes reais

No editor de uma gravação preparada, **Criar edição experimental local** cria um
job separado. A análise e a exportação rodam automaticamente. Por padrão o
processamento é local; a política 3 permite Gemini com autorização textual explícita,
conforme [CONTEXTUAL_EDITING.md](CONTEXTUAL_EDITING.md). Áudio e vídeo ficam no PC.
O modo padrão permanece `standard`.
Para uma gravação nova, marque **Gerar edição experimental com cortes locais** no
Studio e clique em **Editar automaticamente**. Essa escolha vem desmarcada. A assistência textual pode ser autorizada também
na avaliação, com consentimento próprio do novo job.

O job novo copia os arquivos preparados e registra novas identidades para o áudio.
Checkpoints antigos sem identidade do mono têm esse derivado reconstruído a partir
do PCM validado, somente no job novo. O original, a edição anterior e seu histórico
permanecem preservados. Cortes anteriores compõem a baseline da cópia; marcadores e
intervalos protegidos são mantidos.

## Decisões locais

O perfil de fundo é calculado por canal em janelas sem fala no Silero e sem palavras
transcritas. Usa referências de baixa energia ao longo da gravação, comparando
distribuição espectral, energia, picos e tons. Ruído colorido e hum de baixa frequência
podem corresponder ao fundo; não precisam ter espectro de ruído branco.

Respirações e transientes detectados deixam margens de 180 ms. Tons em primeiro plano
e música tonal ficam preservados; sem perfil suficiente, não há autorização acústica.
Os canais nativos são analisados mesmo que a média mono cancele um som. Essas medidas
são heurísticas, não garantia de reconhecer qualquer respiração ou música.

As propostas ficam limitadas aos trechos acusticamente verificados. O encurtamento
preserva pelo menos o alvo local de 650 ms a 1,2 s. Quando há som ou respiração protegida
no meio da pausa, ela pode permanecer mais longa. Não há meta de duração total.

Um reinício local exige sinal explícito de abandono ou recomeço, palavras confiáveis
e substituição literal comprovada. Repetir a frase, por si só, não autoriza remoção.
Informação exclusiva, números diferentes, negações e pausas expressivas permanecem.
Limites finais dos frames, tomada substituta e emenda visual são verificados antes
da aplicação. Há orçamento de 48 verificações visuais por análise; propostas novas
além desse orçamento permanecem para revisão.

## Comparação e restauração

O editor e as exportações exibem **Edição experimental**. Use **Ver original** para
comparar, **Restaurar** para desfazer um corte específico e **Desfazer** para voltar
à baseline copiada. **Abrir edição anterior** leva ao job preservado.
Em **Exportações**, **Assistir MP4 exportado** abre o arquivo final com áudio e
microfades; o preview virtual continua disponível para comparação com o raw.
O MP4 concluído também aparece diretamente em **Sua edição pronta**, com player
próprio. **Ver emenda no MP4** posiciona a reprodução dois segundos antes de cada
corte aplicado. **Comparar com o original** abre o player da gravação. Os dois
players pausam um ao outro, evitando áudio duplicado. Depois de alterar cortes,
o vídeo anterior é identificado explicitamente até uma exportação atual terminar.

Cada corte aplicado registra classe, limites finais, motivo, texto antes/depois e
posição da emenda no vídeo exportado. Sem corte elegível, o relatório mostra
**Nenhum corte seguro encontrado**. Um MP4 sem cortes não valida uma nova classe.

## Avaliação humana por classe

A avaliação exige o MP4 concluído da edição atual e assistir integralmente com áudio.
O formulário pede rótulos apenas dos cortes aplicados, além de naturalidade, perdas
de sentido/palavras truncadas, erros restantes e tempo de correção. Nenhuma aprovação
humana é gerada pelo sistema.

Para habilitar uma classe por padrão, exigem-se cinco gravações distintas aprovadas
da política vigente, nenhuma perda grave ou palavra truncada, naturalidade >=4/5,
e pelo menos cinco cortes intactos dessa classe julgados corretos em três gravações
distintas. Cortes restaurados parcialmente não provam a decisão original. Duplicatas
de fonte não aumentam a amostra. Classes sem exemplos suficientes ficam em avaliação.
Alterar o motor, a edição, a fonte ou a exportação invalida os registros correspondentes.

## Interface adicionada

- `AutomaticOptions.mode`: `standard` (padrão) ou `evaluation`.
- `POST /api/jobs/{id}/automatic/evaluation`, com `expected_revision`: cria o job
  separado e inicia a edição experimental local com exportação.
- `automatic_report.json`: inclui `mode`, `applied_cuts`, `background_profile`,
  `result` (`cuts_applied` ou `no_safe_cuts`) e mensagem de resultado.
- Aceitação inclui os cortes avaliados e `classes` com exemplos, vídeos e liberação
  por classe. Exportações mantêm seu modo no snapshot e nos metadados.

Os cinco arquivos atuais são a amostra de calibração. Naturalidade e generalização
em gravações novas continuam dependendo de avaliação real.

## Primeira entrega real

`2026-09-26 23-02-28.mp4`: cinco pequenos cortes de pausa, 1,7167 s removidos;
saída de 597,6833 s em 1920x1080/60 fps. Análise + exportação: 110,63 s, sem
contabilizar cópia e verificação SHA-256 dos arquivos grandes. Reinícios sem
evidência suficiente permaneceram. Nenhuma nota de naturalidade foi atribuída.

Original e JSONs da baseline tiveram hashes iguais antes/depois. O áudio completo
do MP4 decodificou sem erro, o SRT correspondeu à timeline do snapshot e nenhum
dos cinco cortes sobrepôs palavras transcritas. Isso não prova que o ASR reconheceu
todas as palavras nem substitui assistir ao vídeo.

Resultado: `scratch/evaluation-first.json`; verificações: `scratch/evaluation-first-checks.json`.
## Cinco versões exportadas na amostra de calibração

| Gravação de 2026-09-26 | Cortes de pausa | Segundos removidos | Análise + exportação original |
| --- | ---: | ---: | ---: |
| 23-02-28 | 5 | 1,72 | 110,63 s |
| 22-44-37 | 17 | 21,58 | 207,39 s |
| 22-22-22 | 13 | 7,68 | 247,20 s |
| 21-53-36 | 23 | 12,28 | 449,34 s |
| 21-22-22 | 40 | 18,15 | 502,53 s |

Total: 98 cortes, 61,42 s removidos. Todos são encurtamentos de pausas; nenhum
reinício local teve evidência suficiente para remoção automática nesta amostra.
Os tempos usam preparação já existente e excluem cópia e verificação dos originais;
não representam o processamento completo de um vídeo novo.

A suíte completa passou com 116 testes. Os cinco originais e JSONs das edições
anteriores permaneceram idênticos por SHA-256. As verificações dos MP4s/SRTs
incluem decodificação integral de áudio, timestamps, resolução, correspondência das
legendas à timeline e ausência de sobreposição com palavras transcritas preservadas.
Naturalidade ainda sem avaliação humana; classes padrão continuam sem liberação.

Execuções e tempos: `scratch/evaluation-first.json` e
`scratch/evaluation-other-four.json`. Conferência vigente após reiniciar o Studio:
`scratch/evaluation-current-status.json` e `scratch/evaluation-final-checks.json`.
