# VideoEditor · Minimal V1

Editor local de talking head para Windows. Raw, áudio, Whisper, VAD, corte mecânico,
preview virtual, MP4 e SRT ficam na máquina. Custo obrigatório: **R$ 0**.

## Iniciar

Requer Python 3.11 e FFmpeg/FFprobe no PATH. Aceita gravações MP4, MOV e MKV.
Mídias incompatíveis com o navegador recebem um proxy; o MP4 final usa o vídeo original.
O renderer usa a opção `-/filter_complex` para ler o grafo de um arquivo; use FFmpeg moderno.
A instalação validada usa o build `N-126039-g6bbc22dc09-20260810`.

```powershell
python -m pip install -r requirements.txt
# Uma vez, apenas se os pesos ainda não estiverem no cache local:
python cli.py download-model --model small
python cli.py studio
```

Também é possível abrir `start-studio.cmd`. CUDA requer cuBLAS/cuDNN compatíveis com
CTranslate2; a instalação existente foi validada na RTX 2060 de 6 GB.
O fallback para CPU `int8` acontece somente em falhas reconhecidas de GPU.
É possível escolher CPU no Studio.

O download explícito busca somente pesos gratuitos. A preparação usa `local_files_only=True`:
com o modelo instalado, Whisper não consulta a rede. Falta de pesos aparece como erro de preparação.

No Studio: escolha a gravação → **Editar automaticamente** → acompanhe preparação,
análise e exportação de MP4 + SRT. **Só preparar** mantém o fluxo manual.
O relatório informa cortes, dúvidas preservadas e permite registrar a avaliação humana.
Retakes, autocorreções e pausas com ruído ambiente são propostas revisáveis até cinco
avaliações humanas válidas do motor vigente; nenhum teste automático simula essa aprovação.
Mesmo após a aprovação, cortes novos exigem evidência acústica/lexical, contexto e limites seguros.
Pausas expressivas, música e casos incertos permanecem preservados.

Veja [AUTOMATIC_EDITING.md](AUTOMATIC_EDITING.md) para execução, medição e limites de validação.
O original fica disponível durante a preparação. O rough cut virtual não exige renderização.
Corte/restaure trechos na transcrição ou por intervalo, ouça sugestões com contexto, pressione
**M** para marcar e use **Desfazer**. Exporte **MP4 + SRT** ao terminar.
Retakes ambíguos ficam preservados. Silêncios exigem confirmação acústica e VAD local;
sons baixos ficam para revisão, com um limiar adicional de -65 dB nos canais do raw para cortes automáticos.

Os controles nativos do vídeo mostram o tempo do original; o scrubber abaixo usa o tempo virtual.
Os limites de corte são ajustados aos frames no backend, igualmente para preview, MP4 e SRT.
Se outra aba editar a mesma revisão, a API responde `409` e a tela carrega o estado atualizado.
Exportações não substituem o preview automaticamente. Elas exibem `current`, `stale` ou estado de tarefa.

## Jobs e CLI

Fontes padrão: `D:\Videos`, somente leitura. Workspace padrão: `jobs` deste projeto.
`SOURCE_VIDEOS_DIR` e `JOBS_DIR` podem definir outros diretórios antes de iniciar.
Execute uma instância local de servidor por workspace, com um único worker de tarefas pesadas.
Feche o Studio antes de executar `process` ou `export` pela CLI no mesmo workspace;
o lock bloqueia uma segunda instância para evitar disputa por GPU e recuperação indevida de tarefas.

```powershell
python cli.py list-videos
python cli.py process "D:\Videos\video.mp4"
python cli.py process "D:\Videos\video.mp4" --automatic
python cli.py calibrate "D:\Videos\video.mp4" --seconds 60
python cli.py process "D:\Videos\video.mp4" --render-now
python cli.py process "D:\Videos\video.mp4" --device cpu --compute-type int8
python cli.py migrate JOB_ID
python cli.py export JOB_ID --revision 3
```

IDs são únicos. Jobs novos referenciam a fonte sem copiar gigabytes. Fonte ausente/alterada
interrompe a operação; não há substituição por basename. Mutações são atômicas e exigem revisão.
Após interrupção, o Studio oferece **Retomar preparação** e reutiliza checkpoints compatíveis.
Exportação interrompida requer uma nova solicitação; arquivos parciais não são publicados.

Jobs antigos aparecem na biblioteca como legados. **Migrar para Minimal V1** grava o formato
novo ao lado, preservando arquivos antigos, overrides humanos e marcadores na origem.
Cortes automáticos antigos passam a sugestões revisáveis; não são aprovados pela migração.
MP4s antigos ficam identificados como históricos de compatibilidade desconhecida.
Jobs iniciais sem mtime só migram se o raw corresponder por SHA-256 à cópia explicitamente registrada.
Palavras antigas de duração zero fazem o SRT usar timestamps de segmento nesses trechos.

## Assistência editorial opcional

O padrão é **Copiar/Baixar prompt** e importar a resposta JSON do seu LLM.
Briefings e notas não alteram decisões. Claims precisam de trecho literal da transcrição;
começam em `NEEDS_VERIFICATION`. `SUPPORTED`/`CONTRADICTED` exigem URL, evidência e confirmação humana.
Fontes digitadas são identificadas como manuais, nunca como páginas recuperadas automaticamente.
Pesquisa abre o navegador; não há crawler nem RAG obrigatório.

Para automação opcional:

1. Instale `requirements-editorial.txt`.
2. Copie `config/editorial_provider.example.json` para `config/editorial_provider.local.json`.
3. Configure uma chave Gemini de projeto **sem faturamento**, confirme o tier gratuito e habilite o provider.
4. No editor, autorize explicitamente o envio textual e escolha a tarefa.

O arquivo local com a chave está ignorado pelo Git. Não há detecção de API keys do ambiente,
provider alternativo nem fallback pago. A API não consegue determinar o faturamento de uma chave:
confirme essa condição na conta antes de habilitá-la. Sem configuração, offline, timeout ou quota,
o prompt manual continua disponível e a edição/exportação permanece funcional.
Somente texto pode sair; vídeo/áudio nunca são enviados.

Títulos requerem briefing prévio. Retakes são enviados em lotes de até 20 candidatos ambíguos.
A disponibilidade do Free Tier depende do Google; seus termos permitem uso dos textos para
melhorar produtos. Confira os [preços](https://ai.google.dev/gemini-api/docs/pricing) e
[limites](https://ai.google.dev/gemini-api/docs/rate-limits) antes de ativar.

## Testes e validação

```powershell
python -m pip install -r requirements-dev.txt
python -B -m pytest -q
```

O padrão executa `tests/minimal`, inteiramente isolado de jobs de trabalho.
FFmpeg valida sincronização com flashes/pulsos, SRT, snapshots e exportações concorrentes.
Exports com muitos cortes usam lotes de até 24 intervalos, com vídeo codificado uma vez
e áudio PCM intermediário antes de uma única codificação AAC. Os intermediários são retirados
depois da validação; falhas permanecem identificadas como exportações incompletas.
Node, quando instalado, executa o contrato do player; isso não substitui testes de browser.
Testes antigos e runners históricos continuam preservados, fora da suíte padrão.
Alguns acessam jobs reais; não execute a suíte histórica indiscriminadamente.

Veja `MINIMAL_V1_IMPLEMENTATION.md` para evidências e critérios de aceitação ainda pendentes.
O smoke opcional `python -B scripts/validate_minimal_scale.py --duration 3600 --cuts 600`
usa mídia sintética de baixa resolução em diretório temporário, sem tocar jobs de trabalho.
Os motores antigos só serão removidos depois da revisão de cinco vídeos reais consecutivos.
