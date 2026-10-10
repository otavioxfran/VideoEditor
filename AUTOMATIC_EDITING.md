# Edição automática de gravações

O motor contextual da política 3 está documentado em [CONTEXTUAL_EDITING.md](CONTEXTUAL_EDITING.md).

Medições e estado de aceitação: [AUTOMATIC_VALIDATION.md](AUTOMATIC_VALIDATION.md).

O novo fluxo de avaliação com cortes reais está documentado em
[AUTOMATIC_EVALUATION.md](AUTOMATIC_EVALUATION.md). Ele gera uma edição experimental
local em um job separado antes da liberação definitiva por classe.

No Studio, **Editar automaticamente** cria um job novo, prepara a gravação, avalia
cortes e exporta MP4 + SRT. O original e os jobs anteriores permanecem preservados.
**Só preparar** continua disponível. No editor, restaure um corte específico ou use
Desfazer; **Reavaliar e exportar esta edição** mantém as decisões humanas e renova o relatório.
Na avaliação, **Ouvir emenda sem salvar** reproduz uma timeline temporária calculada
pelo backend. Ao terminar, volta ao preview da edição atual. Uma exportação concluída
compatível é reutilizada ao reavaliar, evitando renderização repetida.

## Funcionamento e limites de qualidade

O fluxo combina palavras do Whisper, Silero VAD, nível do áudio nos canais originais,
ritmo local, sinais de entonação e comparação de duas imagens pequenas perto da emenda.
O contexto enviado ao provider considera também a persona do canal em `PERSONA.md`.
Essas são evidências limitadas: entonação e diferença de imagem são heurísticas,
não reconhecimento de emoção, compreensão de gestos ou garantia de qualidade humana.

O padrão só aplica classes previamente autorizadas. Repetições, falsos começos,
autocorreções e pausas com ruído ambiente ficam para avaliação enquanto não houver
cinco avaliações humanas válidas de gravações distintas e exemplos suficientes
de cortes corretos por classe. A pessoa deve avaliar os cortes aplicados e assistir
ao vídeo completo; registra rótulos, naturalidade,
erros graves, erros restantes e tempo de correção. Nenhuma aprovação é gerada pelo sistema.

Após cinco aprovações consecutivas da versão vigente, sem erros graves e com
naturalidade >=4/5, uma classe nova fica elegível se tiver ao menos cinco cortes
intactos julgados corretos em três gravações distintas. Retakes ainda exigem substituição
literal comprovada, palavras confiáveis, contexto editorial coerente, informação
preservada e tomada substituta mantida. Pausas adaptativas exigem confirmação nos
canais nativos, VAD sem fala no corte, compatibilidade com o perfil de fundo da
gravação e contexto não expressivo. O modo experimental aplica os mesmos controles
acústicos e de palavras em jobs separados, antes dessa liberação por classe.
Esses requisitos favorecem preservar conteúdo quando houver dúvida.
Uma autocorreção de um único termo também pode ser elegível quando a fala seguinte
retrata explicitamente o que foi dito e tem palavras confiáveis. Mudanças de números
sem retratação e mudanças de negação continuam preservadas.

O hash do motor, fonte, relatório e revisão vincula cada avaliação. Alterar o motor,
transcrição, fonte ou edição invalida a avaliação correspondente. Amostras do histórico
do projeto são identificadas como existentes, sem alegação de validação em holdout.

## Recursos e desempenho

Um worker executa tarefas pesadas. Whisper fica carregado entre jobs; troca de modelo
libera o anterior. A análise acústica roda na CPU junto da transcrição. O áudio é
decodificado uma vez em PCM de 48 kHz com canais preservados; desse checkpoint deriva
o WAV mono de 16 kHz usado no ASR. Exportações usam o PCM normalizado para preservar
offsets e evitar perda de priming. Esse arquivo adicional ocupa aproximadamente
1,04 GB por hora em estéreo. A validação usa tamanho/mtime/inode dos checkpoints.

MP4, MOV e MKV são aceitos quando o FFmpeg decodifica vídeo e áudio. A origem temporal
é o primeiro frame de vídeo. Offsets de áudio são mantidos, incluindo silêncio inicial.
Quando o áudio termina depois da imagem, o último frame é prolongado até o fim do áudio.
O proxy H.264/AAC tem até 1280 pixels de largura e frame rate constante; o render mantém
a resolução do vídeo original e a mesma grade temporal. Não há upscale para resolução maior.
O render tenta decodificação NVDEC junto da codificação NVENC. Incompatibilidade de
hardware retorna à decodificação por CPU, mantendo NVENC quando disponível. Um ensaio
de 60 segundos em 1080p/60 fps com duas emendas passou de 12,52 s para 8,53 s nesse PC;
isso é medição de uma amostra, sem extrapolação para gravações de uma hora.

```powershell
python cli.py process "D:\Videos\gravacao.mov" --automatic
python cli.py calibrate "D:\Videos\gravacao.mp4" --seconds 60
python -B scripts/benchmark_automatic.py --video "D:\Videos\gravacao.mp4"
```

A calibração mede lotes 1/2/4/8 no PC, verifica números/negações e concordância >=98%
com a referência, reserva 1 GiB de VRAM e verifica RAM observada. O mais rápido elegível
fica em `config/asr_calibration.local.json`, ignorado pelo Git. Sem calibração compatível,
o padrão é lote 1. Um erro de memória reduz o lote antes do fallback restrito para CPU.
Comparar transcrições entre modelos não comprova que a referência esteja correta.

O benchmark grava jobs isolados por padrão. `--workspace` permite escolher explicitamente
outro workspace. Registra resolução, duração real, tempo por etapa, pico observado de
RAM/VRAM e SHA-256 do raw antes/depois. Os alvos de 10/30/60 minutos só são demonstrados
quando existem arquivos dessas durações; não são substituídos por concatenação sintética.
Arquivos parciais e intermediários de operações interrompidas ficam identificados,
sem publicação como exportação concluída. Não há processamento simultâneo de dois
modelos ou de inferência e render, preservando margem de memória no PC de referência.

## Assistência opcional e credenciais

Nada é enviado por padrão. O checkbox da criação autoriza somente texto para aquele
job; essa escolha é persistida e mantida nas retomadas. O provider Gemini gratuito
existente exige configuração local e confirmação de chave sem faturamento. Não há
fallback pago. Falha, quota ou resposta inválida preserva candidatos e conclui o fluxo local.

O contexto textual cobre a transcrição inteira ou usa um briefing atual. Respostas
são armazenadas em cache por prompt, política e configuração não secreta do provider.
Decisões do LLM são propostas: nunca editam o estado diretamente. Conteúdo extenso
demais é preservado em vez de ser truncado silenciosamente.

O refinamento de frases com baixa confiança usa `medium` somente se os pesos estiverem
no cache local. O relatório distingue indisponibilidade de sucesso. Para instalar os
pesos gratuitamente, use o comando explícito `python cli.py download-model --model medium`.

## Contratos adicionados

- `POST /api/automatic-jobs`: fonte, configuração ASR e opções `send_text`/`export`.
- `GET /api/jobs/{id}/automatic`: progresso, relatório, desatualização e gate de aceitação.
- `POST /api/jobs/{id}/automatic`: iniciar/reavaliar/retomar com `expected_revision`.
- `POST /api/jobs/{id}/automatic/review`: avaliação humana explícita e métricas.
- `GET /api/jobs/{id}/audition?suggestion_id=...`: timeline hipotética para ouvir uma emenda, sem alterar a edição.
- Edição manual aceita `segment_ids` como alternativa a intervalo; todos os segmentos
  são alterados em um único commit/desfazer, preservando conteúdos entre referências separadas.

Novos documentos por job: `automatic.json`, `automatic_report.json`,
`human_acceptance.json`, `audio/render_pcm.wav`, contexto/cache editorial e proxy quando
necessário. A timeline de preview, MP4 e SRT continua sendo a única autoridade temporal.
