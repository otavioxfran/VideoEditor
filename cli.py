"""CLI and HTTP share the same job, preparation and export services."""
import argparse
import sys
import threading
import webbrowser
from pathlib import Path
from video_editor.settings import SERVER_HOST, SERVER_PORT
from video_editor.models import PrepareConfig
from video_editor.server.app import app


def serve(open_browser=True, job_id=None):
    url = f'http://{SERVER_HOST}:{SERVER_PORT}/' + (f'editor.html?job_id={job_id}' if job_id else '')
    print(url)
    if open_browser:
        threading.Timer(1, lambda: webbrowser.open(url)).start()
    import uvicorn
    uvicorn.run(app, host=SERVER_HOST, port=SERVER_PORT, workers=1)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='VideoEditor local — Minimal V1')
    sub = parser.add_subparsers(dest='command', required=True)
    studio = sub.add_parser('studio')
    studio.add_argument('--no-browser', action='store_true')
    sub.add_parser('list-videos')
    download = sub.add_parser('download-model', help='Baixa somente pesos gratuitos do Whisper, sem enviar mídia')
    download.add_argument('--model',default='large-v3-turbo',choices=['tiny','base','small','medium','large-v3-turbo','large-v3'])
    process = sub.add_parser('process')
    process.add_argument('video', help='Caminho explícito da gravação MP4, MOV ou MKV')
    process.add_argument('--model', default='large-v3-turbo', choices=['tiny', 'base', 'small', 'medium', 'large-v3-turbo', 'large-v3'])
    process.add_argument('--device', default='cuda', choices=['cuda', 'cpu'])
    process.add_argument('--compute-type', default='int8_float16', choices=['int8_float16', 'int8', 'float16', 'float32'])
    process.add_argument('--render-now', action='store_true')
    process.add_argument('--no-browser', action='store_true')
    process.add_argument('--automatic',action='store_true',help='Limpa e exporta MP4 + SRT automaticamente')
    process.add_argument('--evaluation','--experimental',action='store_true',help='Aplica cortes locais experimentais (retakes, falsos começos e pausas)')
    process.add_argument('--send-text',action='store_true',help='Autoriza somente texto ao Gemini gratuito configurado')
    calibrate = sub.add_parser('calibrate',help='Mede lotes de transcrição no seu PC sem editar o raw')
    calibrate.add_argument('video')
    calibrate.add_argument('--seconds',type=float,default=60)
    calibrate.add_argument('--model',default='large-v3-turbo',help='modelo a calibrar (o que os jobs usam)')
    migrate = sub.add_parser('migrate')
    migrate.add_argument('job_id')
    export = sub.add_parser('export')
    export.add_argument('job_id')
    export.add_argument('--revision', type=int, required=True)
    report = sub.add_parser('report', help='Métricas de naturalidade da edição atual, somente leitura')
    report.add_argument('job_id')
    report.add_argument('--json', action='store_true')
    ledger = sub.add_parser('ledger', help='Registro de decisões humanas e replay da política atual')
    ledger_sub = ledger.add_subparsers(dest='ledger_command', required=True)
    ledger_sub.add_parser('build')
    ledger_replay = ledger_sub.add_parser('replay')
    ledger_replay.add_argument('--json', action='store_true')
    glossary = sub.add_parser('glossary', help='Glossário de nomes: OCR dos slides e correção conservadora')
    glossary_sub = glossary.add_subparsers(dest='glossary_command', required=True)
    glossary_scan = glossary_sub.add_parser('scan')
    glossary_scan.add_argument('job_id')
    glossary_apply = glossary_sub.add_parser('apply')
    glossary_apply.add_argument('job_id')
    glossary_apply.add_argument('--dry-run', action='store_true')
    voice = sub.add_parser('voice', help='Detector de voz de fundo (locutor diferente do criador)')
    voice_sub = voice.add_subparsers(dest='voice_command', required=True)
    voice_scan = voice_sub.add_parser('scan')
    voice_scan.add_argument('job_id')
    voice_scan.add_argument('--json', action='store_true')
    finish = sub.add_parser('finish', help='Acabamento: overlays, cards, tarjas, CapCut e render')
    finish_sub = finish.add_subparsers(dest='finish_command', required=True)
    finish_render = finish_sub.add_parser('render')
    finish_render.add_argument('job_id')
    finish_render.add_argument('--plan', required=True)
    finish_render.add_argument('--base')
    finish_render.add_argument('--output')
    audio_group = finish_render.add_mutually_exclusive_group()
    audio_group.add_argument('--master-audio', action='store_true')
    audio_group.add_argument('--no-master-audio', action='store_true')
    finish_capcut = finish_sub.add_parser('capcut')
    finish_capcut.add_argument('job_id')
    finish_capcut.add_argument('--plan', required=True)
    finish_capcut.add_argument('--template', required=True)
    finish_capcut.add_argument('--target')
    finish_capcut.add_argument('--name')
    finish_fetch = finish_sub.add_parser('fetch-images')
    finish_fetch.add_argument('--query', action='append', required=True)
    finish_fetch.add_argument('--out')
    finish_audio = finish_sub.add_parser('audio', help='Analisar e masterizar áudio de voz')
    audio_sub = finish_audio.add_subparsers(dest='audio_command', required=True)
    audio_analyze = audio_sub.add_parser('analyze')
    audio_analyze.add_argument('video')
    audio_analyze.add_argument('--json', action='store_true')
    audio_master = audio_sub.add_parser('master')
    audio_master.add_argument('video')
    audio_master.add_argument('--output', required=True)
    audio_master.add_argument('--target', type=float, default=-14)
    audio_master.add_argument('--denoise', choices=('auto', 'on', 'off'), default=None)
    audio_master.add_argument('--profile', choices=('voz', 'natural'), default='voz',
                              help='voz: EQ + compressor; natural: preserva a voz gravada, só retoque leve')
    finish_suggest = finish_sub.add_parser('suggest')
    finish_suggest.add_argument('job_id')
    finish_suggest.add_argument('--export')
    finish_review = finish_sub.add_parser('review')
    finish_review.add_argument('job_id')
    finish_decide = finish_sub.add_parser('decide')
    finish_decide.add_argument('job_id')
    finish_decide.add_argument('item_id')
    finish_decide.add_argument('action', choices=('accept', 'reject'))
    finish_plan = finish_sub.add_parser('plan')
    finish_plan.add_argument('job_id')
    finish_plan.add_argument('--out')
    finish_plan.add_argument('--accept-all', action='store_true')
    finish_describe = finish_sub.add_parser('describe')
    finish_describe.add_argument('job_id')
    finish_library = finish_sub.add_parser('library')
    library_sub = finish_library.add_subparsers(dest='library_command', required=True)
    library_expand = library_sub.add_parser('expand')
    library_expand.add_argument('job_id')
    library_expand.add_argument('--dry-run', action='store_true')
    finish_whoosh = finish_sub.add_parser(
        'whoosh',
        help='Detecta trocas de cena no vídeo exportado e mixa whoosh por baixo da voz',
    )
    finish_whoosh.add_argument('video', help='Caminho do vídeo exportado')
    finish_whoosh.add_argument('--out', help='Caminho do vídeo de saída com whoosh')
    finish_whoosh.add_argument(
        '--dry-run', action='store_true',
        help='Apenas lista os tempos detectados sem gerar vídeo',
    )
    finish_whoosh.add_argument(
        '--volume', type=float, default=0.25,
        help='Volume do whoosh relativo à voz (padrão: 0.25)',
    )
    capitulos = sub.add_parser(
        'capitulos',
        help='Converte marcas do vídeo bruto em capítulos do YouTube',
    )
    capitulos.add_argument('job_id')
    capitulos.add_argument(
        'marcas',
        help='Arquivo JSON com [{"t": segundos, "titulo": "..."}]',
    )
    capitulos.add_argument('--revision', type=int, default=None)
    reels = sub.add_parser('reels', help='Reels verticais 1080x1920 a partir de um SPEC JSON')
    reels.add_argument('spec', help='Caminho do SPEC.json com gravações e reels')
    reels.add_argument('--only', nargs='+', metavar='ID', help='Renderiza somente estes reels')
    reels.add_argument('--out', help='Pasta de saída (padrão: ~/Videos/Editados/Reels)')
    thumbs = sub.add_parser('thumbs', help='Thumbnails 1280x720: frames pontuados ou render de um SPEC')
    thumbs_sub = thumbs.add_subparsers(dest='thumbs_command', required=True)
    thumbs_frames = thumbs_sub.add_parser('frames', help='Extrai, pontua e grava os melhores quadros')
    thumbs_frames.add_argument('video', help='Caminho do vídeo (MP4, MOV ou MKV)')
    thumbs_frames.add_argument('--out', help='Pasta de saída (padrão: ~/Videos/Editados/Thumbs/frames)')
    thumbs_frames.add_argument('--fps', type=float, default=2.0, help='Quadros por segundo analisados (padrão: 2)')
    thumbs_frames.add_argument('--espelhar', action='store_true', help='Espelha os quadros na horizontal')
    thumbs_frames.add_argument('--n', type=int, default=24, help='Número máximo de melhores quadros (padrão: 24)')
    thumbs_render = thumbs_sub.add_parser('render', help='Renderiza as thumbs de um SPEC JSON')
    thumbs_render.add_argument('spec', help='Caminho do SPEC.json com a lista de thumbs')
    thumbs_render.add_argument('--out', help='Pasta de saída (padrão: ~/Videos/Editados/Thumbs)')
    auditar = sub.add_parser(
        'auditar',
        help='Auditoria completa de um vídeo final (frames, emendas, fala, OCR); só gera relatório',
    )
    auditar.add_argument('alvo', help='Nome do vídeo (ex.: namorada-ia -> v2/namorada-ia-final.mp4) ou job_id')
    auditar.add_argument('--video', help='Caminho do vídeo final (padrão: ~/Videos/Editados/v2/<nome>-final.mp4)')
    auditar.add_argument('--job', help='job_id que gerou o vídeo (padrão: deduzido)')
    auditar.add_argument('--out', help='Pasta do relatório (padrão: <pasta do vídeo>/auditoria)')
    auditar.add_argument('--pular', nargs='+', default=[], metavar='ETAPA',
                         choices=['frames', 'visual', 'emendas', 'fala', 'ocr', 'removida', 'gestos'],
                         help='Etapas a pular: frames visual emendas fala ocr removida gestos')
    auditar.add_argument('--tiras', action='store_true',
                         help='Grava também a tira de 12 quadros de cada emenda na pasta do relatório')
    verbatim_parser = sub.add_parser(
        'verbatim',
        help='Transcrição literal (CrisperWhisper) da mídia de origem de um job',
    )
    verbatim_parser.add_argument('job_id')
    verbatim_parser.add_argument('--modelo', default='turbo', choices=['turbo', 'small', 'medium', 'large'],
                                 help='Modelo do CrisperWhisper (padrão: turbo)')
    verbatim_parser.add_argument('--refazer', action='store_true',
                                 help='Ignora o cache e transcreve de novo')
    visao = sub.add_parser(
        'visao',
        help='Gestos e rosto na gravação (YuNet ou MediaPipe); sugere cortes sem aplicar',
    )
    visao.add_argument('job_id')
    visao.add_argument('--backend', choices=['yunet', 'mediapipe'], default='yunet',
                       help='Backend da visão (padrão: yunet; mediapipe cai no yunet sem os modelos)')
    visao.add_argument('--refazer', action='store_true',
                       help='Ignora o cache e amostra a gravação de novo')
    visao.add_argument('--jobs-dir', default=None,
                       help='Pasta de jobs alternativa (grava só o cache e as sugestões nela)')
    editorial = sub.add_parser(
        'editorial',
        help='Sugestões de ideia repetida, digressão e fala fora do roteiro; nunca corta',
    )
    editorial.add_argument('job_id')
    editorial.add_argument('--roteiro',
                           help='Roteiro planejado em texto ou JSON do Creator OS (blocos/tópicos)')
    editorial.add_argument('--refazer', action='store_true',
                           help='Ignora o cache e analisa de novo')
    analytics = sub.add_parser(
        'analytics',
        help='Análise somente leitura de desempenho do canal no YouTube',
    )
    analytics_sub = analytics.add_subparsers(dest='analytics_command', required=True)
    analytics_sub.add_parser('login', help='Autentica no YouTube (OAuth somente leitura)')
    analytics_sub.add_parser('status', help='Mostra se está conectado e qual canal está ativo')
    analytics_coletar = analytics_sub.add_parser(
        'coletar',
        help='Coleta métricas dos vídeos e salva em ~/.video_editor/analytics/',
    )
    analytics_coletar.add_argument(
        '--dias', type=int, default=90,
        help='Janela de dias para coletar no YouTube Analytics (padrão: 90)',
    )
    analytics_coletar.add_argument(
        '--out',
        help='Pasta de saída (padrão: ~/.video_editor/analytics)',
    )
    analytics_relatorio = analytics_sub.add_parser(
        'relatorio',
        help='Gera relatório com rankings, Shorts x longos e conclusões objetivas',
    )
    analytics_relatorio.add_argument(
        '--formato', choices=('md', 'json'), default='md',
        help='Formato exibido no terminal (sempre grava relatorio-<data>.md)',
    )
    analytics_relatorio.add_argument(
        '--out',
        help='Pasta com consolidado.json (padrão: ~/.video_editor/analytics)',
    )
    analytics_retencao = analytics_sub.add_parser(
        'retencao',
        help='Curva de retenção do vídeo cruzada com o que estava na tela',
    )
    analytics_retencao.add_argument(
        '--mapa', action='append', metavar='NOME=VIDEO_ID', default=[],
        help='Liga o nome da produção ao ID do vídeo no YouTube (pode repetir)',
    )
    analytics_retencao.add_argument(
        '--mapa-json',
        help='JSON {nome: videoId} ou lista [{"nome": ..., "video_id": ...}]',
    )
    analytics_retencao.add_argument(
        '--formato', choices=('md', 'json'), default='md',
        help='Formato exibido no terminal (sempre grava retencao-<nome>.md)',
    )
    analytics_retencao.add_argument(
        '--out',
        help='Pasta de dados e relatórios (padrão: ~/.video_editor/analytics)',
    )
    analytics_retencao.add_argument(
        '--editados',
        help='Pasta das produções (padrão: ~/Videos/Editados)',
    )
    analytics_retencao.add_argument(
        '--dias', type=int, default=365,
        help='Janela de dias da curva no YouTube Analytics (padrão: 365)',
    )
    desempenho = sub.add_parser(
        'desempenho',
        help='Onde o tempo vai: métricas por etapa do último run de cada job',
    )
    desempenho.add_argument('job_id', nargs='?', help='Job específico (padrão: os mais recentes)')
    desempenho.add_argument('--ultimos', type=int, default=None,
                            help='Mostrar somente os N jobs mais recentes (padrão: todos)')
    desempenho.add_argument('--json', action='store_true')
    tropecos = sub.add_parser(
        'tropecos',
        help='Planeja cortes de tropeços de fala; --aplicar aplica só os verificados',
    )
    tropecos.add_argument('job_id')
    tropecos.add_argument('--aplicar', action='store_true',
                          help='Aplica os cortes aceitos pela verificação por áudio')
    tropecos.add_argument('--revisao', type=int, default=None,
                          help='Recusa se o edit.json não estiver nesta revisão')
    tropecos.add_argument('--modelo', default='large-v3-turbo',
                          help='Modelo Whisper da transcrição literal (padrão: large-v3-turbo)')
    tropecos.add_argument('--dispositivo', default='cuda', choices=['cuda', 'cpu'],
                          help='Dispositivo do Whisper; cuda cai para cpu se não subir')
    tropecos.add_argument('--jobs-dir', default=None,
                          help='Pasta de jobs alternativa (plano de conferência, sem tocar em jobs/)')
    acabar = sub.add_parser(
        'acabar',
        help='Acabamento do vídeo final a partir de um SPEC JSON (gancho, cartão, desespelho)',
    )
    acabar.add_argument('spec', help='Caminho do SPEC.json com a lista de vídeos')
    acabar.add_argument('--only', nargs='+', metavar='NOME', help='Acaba somente estes vídeos')
    acabar.add_argument('--out', help='Pasta de saída (padrão: ~/Videos/Editados/v2)')
    cor_previa = sub.add_parser(
        'cor-previa',
        help='Gera JPG lado a lado (antes | depois) da correção leve de cor em 3 momentos',
    )
    cor_previa.add_argument('job_id', help='ID do job em jobs/')
    cor_previa.add_argument(
        '--segundos', type=float, default=3.0,
        help='Espaçamento mínimo em segundos entre os 3 momentos amostrados (padrão: 3)',
    )
    cor_previa.add_argument(
        '--out',
        help='Caminho do JPG de saída (padrão: <pasta atual>/<job_id>-cor-previa.jpg)',
    )
    cor_previa.add_argument(
        '--jobs-dir', default=None,
        help='Pasta de jobs alternativa (somente leitura; vence JOBS_DIR)',
    )
    texto_previa = sub.add_parser(
        'texto-previa',
        help='Gera PNG de prévia de estilo do texto animado com 3 amostras',
    )
    texto_previa.add_argument('--job', dest='job_id', default=None,
                              help='ID do job em jobs/ para escolher 3 textos reais de amostra')
    texto_previa.add_argument('--jobs-dir', default=None,
                              help='Pasta de jobs alternativa (somente leitura; vence JOBS_DIR)')
    texto_previa.add_argument('--out', default=None,
                              help='Caminho do PNG de saída (padrão: texto-previa.png na pasta atual)')
    texto_previa.add_argument('--texto', action='append', default=[],
                              help='Texto de amostra (pode repetir até 3 vezes)')
    texto_previa.add_argument('--fonte', default=None,
                              help='Caminho ou nome da fonte em negrito')
    produzir = sub.add_parser(
        'produzir',
        help='Da gravação à entrega: processa, tropeços, exporta, acaba, coloca imagens, audita e gera thumbs',
    )
    produzir.add_argument('spec', help='Caminho do SPEC.json com os vídeos da produção')
    produzir.add_argument('--only', nargs='+', metavar='NOME', help='Produz somente estes vídeos')
    produzir.add_argument('--out', help='Pasta de saída (padrão: o "out" do SPEC ou ~/Videos/Editados/v2)')
    produzir.add_argument('--ate', choices=['processar', 'tropecos', 'exportar', 'acabar', 'imagens', 'auditar', 'thumbs', 'previa'],
                          help='Para depois desta etapa (as seguintes não rodam; "previa" é opcional e roda no fim)')
    produzir.add_argument('--refazer', nargs='+', metavar='ETAPA',
                          choices=['processar', 'tropecos', 'exportar', 'acabar', 'imagens', 'auditar', 'thumbs', 'previa'],
                          help='Força estas etapas mesmo que já estejam concluídas')
    produzir.add_argument('--sem-tropecos', action='store_true',
                          help='Não planeja nem aplica os cortes de tropeços')
    produzir.add_argument('--jobs-dir', default=None,
                          help='Pasta de jobs alternativa (vence o "jobs" do SPEC)')
    publicacao = sub.add_parser(
        'publicacao',
        help='Monta e valida o pacote para colar no YouTube Studio (sem enviar nada)',
    )
    publicacao_sub = publicacao.add_subparsers(
        dest='publicacao_command', required=True,
    )
    publicacao_montar = publicacao_sub.add_parser(
        'montar',
        help='Gera <nome>-publicar/ com vídeo, legenda, thumb e campos prontos',
    )
    publicacao_montar.add_argument('spec', help='Caminho do SPEC.json da produção')
    publicacao_montar.add_argument('--only', nargs='+', metavar='NOME',
                                   help='Monta somente estes vídeos')
    publicacao_montar.add_argument('--out', help='Pasta de saída (padrão: o "out" do SPEC)')
    publicacao_status = publicacao_sub.add_parser(
        'status',
        help='Mostra o que falta em cada pacote, sem gerar nada',
    )
    publicacao_status.add_argument('spec', help='Caminho do SPEC.json da produção')
    publicacao_status.add_argument('--only', nargs='+', metavar='NOME',
                                   help='Confere somente estes vídeos')
    publicacao_status.add_argument('--out', help='Pasta de saída (padrão: o "out" do SPEC)')
    previa = sub.add_parser(
        'previa',
        help='Prévia única: todas as decisões num HTML local e aplicação por número',
    )
    previa_sub = previa.add_subparsers(dest='previa_command', required=True)
    previa_montar = previa_sub.add_parser(
        'montar',
        help='Coleta as decisões, gera os clipes antes/depois e escreve previa.html',
    )
    previa_montar.add_argument('spec', help='Caminho do SPEC.json da produção')
    previa_montar.add_argument('--only', nargs='+', metavar='NOME',
                               help='Monta somente estes vídeos')
    previa_montar.add_argument('--out', help='Pasta da prévia (padrão: o "out" do SPEC)')
    previa_montar.add_argument('--jobs-dir', default=None,
                               help='Pasta de jobs alternativa (somente leitura)')
    previa_montar.add_argument('--sem-clipes', action='store_true',
                               help='Só coleta e escreve a página, sem renderizar clipes')
    previa_aplicar = previa_sub.add_parser(
        'aplicar',
        help='Aplica as decisões aprovadas por número (e desfaz as listadas)',
    )
    previa_aplicar.add_argument('spec', help='Caminho do SPEC.json da produção')
    previa_aplicar.add_argument('--video', required=True, metavar='NOME',
                                help='Nome do vídeo no SPEC')
    previa_aplicar.add_argument('--itens', default=None, metavar='NÚMEROS',
                                help='Números aprovados, ex.: 1,3,5-8')
    previa_aplicar.add_argument('--desfazer', default=None, metavar='NÚMEROS',
                                help='Números já aplicados que devem ser desfeitos, ex.: 2')
    previa_aplicar.add_argument('--out', help='Pasta onde está a prévia (padrão: o "out" do SPEC)')
    previa_aplicar.add_argument('--jobs-dir', default=None,
                                help='Pasta de jobs alternativa')
    args = parser.parse_args()
    if args.command == 'analytics':
        from video_editor.analytics.cli import run as run_analytics
        raise SystemExit(run_analytics(args))
    if args.command == 'tropecos':
        from video_editor.tropecos.cli import TropecosErro, executar
        try:
            executar(args.job_id, aplicar=args.aplicar, revisao=args.revisao,
                     modelo=args.modelo, dispositivo=args.dispositivo,
                     jobs_dir=args.jobs_dir)
        except (TropecosErro, ValueError, FileNotFoundError, RuntimeError, OSError) as erro:
            print(erro, file=sys.stderr)
            sys.exit(1)
        return
    if args.command == 'visao':
        from video_editor.jobs import Jobs
        from video_editor.tropecos import gestos
        if args.jobs_dir:
            jobs_visao = Jobs(Path(args.jobs_dir).resolve(), app.state.jobs.source_dir)
        else:
            jobs_visao = app.state.jobs
        try:
            plano = gestos.sugerir(jobs_visao, args.job_id, backend=args.backend,
                                   refazer=args.refazer)
        except (ValueError, KeyError, FileNotFoundError, RuntimeError, OSError) as erro:
            print(f'Erro: {erro}', file=sys.stderr)
            sys.exit(1)
        print(gestos.texto_resumo(plano))
        print(f'Arquivo: {gestos.caminho(jobs_visao, args.job_id)}')
        return
    if args.command == 'acabar':
        from video_editor.acabamento.cli import run as run_acabamento
        raise SystemExit(run_acabamento(args.spec, only=args.only, out=args.out))
    if args.command == 'cor-previa':
        from video_editor.acabamento import cor
        try:
            res = cor.gerar_previa(
                args.job_id, segundos=args.segundos, jobs_dir=args.jobs_dir, out=args.out,
            )
        except (ValueError, FileNotFoundError, RuntimeError, OSError) as erro:
            print(f'Erro: {erro}', file=sys.stderr)
            sys.exit(1)
        print(f'Resumo: {res["correcao"]["resumo"]}')
        print(f'Filtro: {res["correcao"]["filtro"] or "(nenhum)"}')
        print(f'Prévia: {res["arquivo"]}')
        return
    if args.command == 'texto-previa':
        from video_editor.finishing import texto as texto_module
        try:
            res = texto_module.gerar_previa_estilo(
                destino=args.out,
                textos=args.texto or None,
                job_id=args.job_id,
                jobs_dir=args.jobs_dir,
                font=args.fonte,
            )
        except (ValueError, FileNotFoundError, RuntimeError, OSError) as erro:
            print(f'Erro: {erro}', file=sys.stderr)
            sys.exit(1)
        print(f'Prévia: {res["arquivo"]} ({res["tamanho"][0]}x{res["tamanho"][1]})')
        return
    if args.command == 'auditar':
        from video_editor.auditoria.resolver import AuditoriaErro
        from video_editor.auditoria.run import auditar as rodar_auditoria
        try:
            rodar_auditoria(args.alvo, out=args.out, video=args.video, job=args.job,
                            pular=set(args.pular), tiras=args.tiras)
        except AuditoriaErro as erro:
            parser.error(str(erro))
        return
    if args.command == 'verbatim':
        import time
        from video_editor import verbatim
        try:
            inicio = time.time()
            dado = verbatim.garantir(app.state.jobs, args.job_id, modelo=args.modelo,
                                     refazer=args.refazer)
        except (verbatim.VerbatimIndisponivel, FileNotFoundError, KeyError, ValueError, OSError) as erro:
            print(f'Erro: {erro}', file=sys.stderr)
            sys.exit(1)
        cortes = sum(1 for palavra in dado['palavras'] if palavra.get('corte'))
        print(f"verbatim: {len(dado['palavras'])} palavras, {cortes} cortes ('-'), "
              f"{time.time() - inicio:.1f} s")
        print(f"arquivo: {app.state.jobs.path(args.job_id, 'editorial/verbatim.json')}")
        return
    if args.command == 'reels':
        from video_editor.reels.cli import run as run_reels
        raise SystemExit(run_reels(args.spec, only=args.only, out=args.out))
    if args.command == 'thumbs':
        from video_editor.thumbs.cli import run_frames, run_render
        if args.thumbs_command == 'frames':
            raise SystemExit(run_frames(
                args.video, out=args.out, fps=args.fps,
                mirror=args.espelhar, n=args.n,
            ))
        raise SystemExit(run_render(args.spec, out=args.out))
    if args.command == 'desempenho':
        import json
        from video_editor import observabilidade
        valor = observabilidade.relatorio(
            app.state.jobs.root, job_id=args.job_id, ultimos=args.ultimos,
        )
        print(json.dumps(valor, ensure_ascii=False, indent=2)
              if args.json else observabilidade.texto(valor))
        return
    if args.command == 'previa':
        from video_editor import previa
        from video_editor.producao.spec import SpecError, load_spec
        try:
            if args.previa_command == 'montar':
                resultado = previa.montar(
                    args.spec, only=args.only, out=args.out,
                    jobs_dir=args.jobs_dir, sem_clipes=args.sem_clipes,
                )
                print(f"prévia: {resultado['total']} item(ns) em "
                      f"{resultado['videos']} vídeo(s)")
                for tipo, quantidade in sorted(resultado['por_tipo'].items()):
                    print(f'  {tipo}: {quantidade}')
                print(f"página: {resultado['html']}")
            else:
                spec = load_spec(args.spec)
                resultado = previa.aplicar(
                    spec, args.video, itens=args.itens, desfazer=args.desfazer,
                    out=args.out, jobs_dir=args.jobs_dir,
                )
                if resultado.get('aviso'):
                    print(f"Aviso: {resultado['aviso']}")
                print(f"prévia: {len(resultado['aprovados'])} aprovado(s), "
                      f"{len(resultado['desfeitos'])} desfeito(s)")
                for registro in resultado['registros']:
                    print(f"  #{registro.get('n')}: {registro.get('resultado')}")
                if resultado['etapas']:
                    print('Refaça: python cli.py produzir '
                          f'"{args.spec}" --only {args.video} --refazer '
                          + ' '.join(resultado['etapas']))
                else:
                    print('Nada precisa ser renderizado de novo.')
        except (previa.PreviaErro, SpecError, ValueError, OSError, RuntimeError) as erro:
            print(f'Erro: {erro}', file=sys.stderr)
            sys.exit(1)
        return
    jobs, worker = app.state.jobs, app.state.worker
    if args.command == 'studio':
        serve(not args.no_browser)
    elif args.command == 'list-videos':
        for source in jobs.sources():
            print(source['path'])
    elif args.command == 'download-model':
        from faster_whisper.utils import download_model
        print(download_model(args.model))
    elif args.command == 'report':
        import json
        from video_editor.learning import report as edit_report
        # Read-only: safe while the Studio is running, so no runtime lock.
        value = edit_report.build(jobs, args.job_id, app.state.exports)
        print(json.dumps(value, indent=2, ensure_ascii=False) if args.json else edit_report.text(value))
    elif args.command == 'migrate':
        print(jobs.migrate(args.job_id)['job_id'])
    elif args.command == 'editorial':
        from video_editor.editorial import sugestoes
        from video_editor.settings import LOCAL_CONFIG_DIR
        config = LOCAL_CONFIG_DIR / 'editorial_provider.local.json'
        try:
            job = jobs.info(args.job_id)
            transcript = jobs.read(args.job_id, 'transcript.json')
            duration = float((job.get('media') or {}).get('duration') or 0)
            if duration <= 0:
                raise ValueError('Job sem duração de mídia; prepare o job antes.')
            from video_editor.timeline import build_timeline
            edit = jobs.read(args.job_id, 'edit.json')
            timeline = build_timeline(duration, edit['cuts'], (job.get('media') or {}).get('fps'))
            keeps = [(k['source_start'], k['source_end']) for k in timeline['keeps']]
            value = sugestoes.analisar(
                jobs, args.job_id, transcript, duration, config,
                roteiro=args.roteiro, refazer=args.refazer, keeps=keeps,
            )
        except (ValueError, KeyError, OSError) as erro:
            print(f'Erro: {erro}', file=sys.stderr)
            sys.exit(1)
        print(f"editorial: {len(value['sugestoes'])} sugestão(ões); nenhum corte aplicado")
        for item in value['sugestoes']:
            print(
                f"- {item['inicio']:.2f}–{item['fim']:.2f}s {item['tipo']} "
                f"(confiança {item['confianca']:.2f}): {item['motivo'][:160]}"
            )
        print(f"arquivo: {sugestoes.caminho_saida(jobs, args.job_id)}")
    elif args.command == 'ledger':
        import json
        from video_editor.learning import decision_ledger
        if args.ledger_command == 'build':
            result = decision_ledger.build(jobs)
            print(
                f"{result['examples']} exemplo(s) de {result['jobs']} job(s) "
                f"gravados em {result['path']}"
            )
        else:
            try:
                examples = decision_ledger.load()
            except FileNotFoundError:
                parser.error('Rode python cli.py ledger build primeiro.')
            value = decision_ledger.replay(examples)
            print(
                json.dumps(value, ensure_ascii=False, indent=2)
                if args.json
                else decision_ledger.text(value)
            )
    elif args.command == 'glossary':
        from video_editor.analysis import glossary
        from video_editor.timeline import digest
        job = jobs.info(args.job_id)
        duration = float(job['media']['duration'])
        cache = jobs.path(args.job_id, 'visual/screen_terms.json')
        if args.glossary_command == 'scan':
            value = glossary.screen_terms(
                job['source']['path'], duration, cache_path=cache
            )
            print(
                f"OCR: {value['state']} "
                f"({value.get('frames', 0)} quadros; cache: {cache})"
            )
            print('Termos da tela:', ', '.join(value.get('terms') or []) or '(nenhum)')
            user = glossary.user_terms()
            if user:
                print('Glossário do usuário:', ', '.join(user))
            hints = glossary.hotwords(user + list(value.get('terms') or []))
            print('Hotwords:', hints or '(vazio)')
        else:
            transcript = jobs.read(args.job_id, 'transcript.json')
            terms = glossary.user_terms()
            if not terms:
                parser.error('Nenhum termo em config/glossary.local.json.')
            corrected, changes = glossary.correct(transcript, terms)
            rejected = glossary.skipped(transcript, terms)
            for change in changes:
                print(
                    f"{change['start']:.2f}-{change['end']:.2f}s "
                    f"{change['word_id']}: \"{change['before']}\" -> "
                    f"\"{change['after']}\" (termo: {change['term']})"
                )
            for item in rejected:
                print(
                    f"não aplicado (proteção): \"{item['text']}\" ~ "
                    f"\"{item['term']}\" (prob={item['probability']:.3f})"
                )
            if args.dry_run:
                print(f"{len(changes)} troca(s); dry-run, nada foi gravado.")
            else:
                backup = jobs.path(args.job_id, 'transcript.raw.json')
                if not backup.exists():
                    jobs.write(args.job_id, 'transcript.raw.json', transcript)
                jobs.write(args.job_id, 'transcript.json', corrected)
                edit_path = jobs.path(args.job_id, 'edit.json')
                if edit_path.exists():
                    edit = jobs.read(args.job_id, 'edit.json')
                    if edit.get('transcript_hash') != digest(corrected):
                        edit['transcript_hash'] = digest(corrected)
                        jobs.write(args.job_id, 'edit.json', edit)
                print(
                    f"{len(changes)} troca(s) gravada(s); backup: {backup}"
                )
    elif args.command == 'voice':
        import json
        from video_editor.analysis import voice_presence
        job = jobs.info(args.job_id)
        transcript = jobs.read(args.job_id, 'transcript.json')
        presence_path = jobs.path(args.job_id, 'visual/presence.json')
        presence = (
            jobs.read(args.job_id, 'visual/presence.json')
            if presence_path.exists()
            else None
        )
        value = voice_presence.analyze(
            jobs.path(args.job_id, 'audio/extracted_16k.wav'),
            transcript,
            float(job['media']['duration']),
            job['source'],
            presence=presence,
            cache_path=jobs.path(args.job_id, 'voice/voice_presence.json'),
        )
        print(
            json.dumps(value, ensure_ascii=False, indent=2)
            if args.json
            else voice_presence.text(value)
        )
    elif args.command == 'finish':
        import json
        from video_editor.finishing import assets, capcut, models
        from video_editor.finishing import render as finishing_render
        from video_editor.finishing import suggest
        if args.finish_command == 'audio':
            from video_editor.finishing import audio
            if args.audio_command == 'analyze':
                value = audio.analyze(args.video)
                print(
                    json.dumps(value, ensure_ascii=False, indent=2)
                    if args.json
                    else value['report']
                )
            else:
                opcoes = {'target_lufs': args.target}
                if args.denoise:
                    opcoes['denoise'] = args.denoise
                value = audio.master(args.video, args.output, profile=args.profile, options=opcoes)
                print(value['after_report'])
                print('Filtros aplicados:')
                for item in value['filters']:
                    print(f"- {item['filter']}: {item['reason']}")
        elif args.finish_command == 'fetch-images':
            from video_editor.settings import DATA_DIR
            out = Path(args.out) if args.out else DATA_DIR / 'scratch' / 'finishing-images'
            records = assets.fetch_images(args.query, out)
            print(f'{len(records)} imagem(ns) em {out}')
            for record in records:
                print(record['path'], record['license'])
        elif args.finish_command == 'library':
            from video_editor.finishing import library as library_module
            value = library_module.expand(jobs, args.job_id, dry_run=args.dry_run)
            print(json.dumps(value, ensure_ascii=False, indent=2))
        elif args.finish_command == 'whoosh':
            from video_editor.finishing import scene_sound
            if not args.dry_run and not args.out:
                parser.error('Informe --out SAIDA.mp4 ou use --dry-run.')
            try:
                scene_sound._validar_volume(args.volume)
                if args.dry_run:
                    trocas = scene_sound.selecionar_whooshes(
                        scene_sound.detectar_trocas(args.video)
                    )
                    if not trocas:
                        print('Nenhuma troca de cena detectada.')
                    else:
                        print(f'{len(trocas)} troca(s) selecionada(s) (dry-run):')
                        for item in trocas:
                            print(
                                f"- troca em {item['t']:.2f}s | "
                                f"whoosh em {item['whoosh_t']:.2f}s "
                                f"(movimento={item['movimento']:.1f})"
                            )
                else:
                    resultado = scene_sound.aplicar_whoosh(
                        args.video, args.out, volume=args.volume
                    )
                    print(json.dumps(resultado, ensure_ascii=False, indent=2))
            except (ValueError, FileNotFoundError, RuntimeError, OSError) as erro:
                print(erro, file=sys.stderr)
                sys.exit(1)
        elif args.finish_command == 'suggest':
            value = suggest.suggest(jobs, args.job_id, args.export)
            counts = {}
            for item in value['items']:
                counts[item['kind']] = counts.get(item['kind'], 0) + 1
            print(f"revisão {value['revision']}: {len(value['items'])} sugestão(ões)")
            for kind, count in sorted(counts.items()):
                print(f'- {kind}: {count}')
        elif args.finish_command == 'review':
            value = suggest.load_suggestions(jobs, args.job_id)
            print(f"revisão {value['revision']}: {len(value['items'])} sugestão(ões)")
            for index, item in enumerate(value['items'], 1):
                print(
                    f"{index}. [{item['start']:.2f}-{item['end']:.2f}] "
                    f"{item['kind']} | {item['reason']} | {item['status']}"
                    + (' | needs_text' if item.get('needs_text') else '')
                )
        elif args.finish_command == 'decide':
            value = suggest.load_suggestions(jobs, args.job_id)
            value = suggest.decide(jobs, args.job_id, dict(
                expected_revision=value['revision'], item_id=args.item_id,
                action=args.action,
            ))
            print(f"revisão {value['revision']}")
        elif args.finish_command == 'plan':
            value = suggest.build_plan(
                jobs, args.job_id, out=args.out, accept_all=args.accept_all
            )
            print(value['path'])
        elif args.finish_command == 'describe':
            value = suggest.describe(jobs, args.job_id)
            if value['text'].strip():
                print(value['text'])
            else:
                print('Descrição vazia: gere o briefing editorial (títulos, resumo e capítulos) '
                      'no Studio e aceite sugestões com créditos antes de descrever.')
        else:
            jobs.info(args.job_id)
            plan = models.load_plan(args.plan)
            if args.finish_command == 'render':
                master = True if args.master_audio else False if args.no_master_audio else None
                if args.base:
                    base = Path(args.base)
                else:
                    exports = jobs.path(args.job_id, 'exports')
                    candidates = []
                    if exports.is_dir():
                        for directory in exports.iterdir():
                            video = directory / 'video.mp4'
                            record = directory / 'export.json'
                            if not video.is_file():
                                continue
                            complete = True
                            if record.is_file():
                                try:
                                    complete = json.loads(
                                        record.read_text(encoding='utf-8')
                                    ).get('state') == 'complete'
                                except (OSError, ValueError):
                                    complete = False
                            if complete:
                                candidates.append(video)
                    if not candidates:
                        parser.error('Nenhum export completo; informe --base.')
                    base = max(candidates, key=lambda item: item.stat().st_mtime)
                output = Path(args.output) if args.output else base.with_name(base.stem + '-final.mp4')
                result = finishing_render.render(
                    base, plan, output, master_audio=master
                )
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                result = capcut.export_draft(
                    args.template, plan, target=args.target, name=args.name
                )
                print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.command == 'export':
        with jobs.runtime_lock():
            item = app.state.exports.request(args.job_id, args.revision)
            worker.queue.join()
            worker.close()
            print(app.state.exports.get(args.job_id, item['render_id']))
    elif args.command == 'calibrate':
        import tempfile
        from video_editor import media
        from video_editor.learning.performance import calibrate as measure, calibration_path
        from video_editor.safety import source_identity
        from video_editor.settings import DATA_DIR, LOCAL_CONFIG_DIR
        if not 5 <= args.seconds <= 300:
            parser.error('--seconds deve estar entre 5 e 300')
        source=Path(args.video).resolve()
        (DATA_DIR/'scratch').mkdir(exist_ok=True)
        with jobs.runtime_lock(),tempfile.TemporaryDirectory(prefix='asr-calibration-',dir=DATA_DIR/'scratch') as folder:
            identity = source_identity(source)
            info = media.probe(source)
            wav = Path(folder) / 'sample.wav'
            seek=['-ss',str(info['origin'])] if info['origin']>0 else []
            media.run(['ffmpeg','-nostdin','-y','-v','error',*seek,'-i',str(source),'-vn',
                       '-af','aresample=async=1:first_pts=0','-t',str(args.seconds),
                       '-ac','1','-ar','16000','-c:a','pcm_s16le',str(wav)])
            destino=calibration_path(LOCAL_CONFIG_DIR,args.model)
            result=measure(wav,identity,destino,model=args.model)
            print('Lote selecionado:',result['selected_batch_size'])
            print('Relatório:',destino)
        from video_editor.transcription import release_model
        release_model()
    elif args.command == 'process':
        if args.send_text and not args.automatic:
            parser.error('--send-text exige --automatic')
        config = PrepareConfig(model=args.model, device=args.device, compute_type=args.compute_type)
        with jobs.runtime_lock():
            if args.automatic and config.batch_size == 1:
                # Batch size calibrated on this PC for this model (cli.py calibrate --model); 1 if none.
                from video_editor.learning.performance import calibration_path, selected_batch
                from video_editor.settings import DATA_DIR, LOCAL_CONFIG_DIR
                config.batch_size=selected_batch(calibration_path(LOCAL_CONFIG_DIR,config.model),config.model)
            if args.automatic:
                config.refine_uncertain=True
            job = jobs.create(Path(args.video).resolve(), config.model_dump(), allow_external=True)
            if args.automatic:
                mode = 'evaluation' if args.evaluation else 'standard'
                app.state.automatic.request(job['job_id'],dict(send_text=args.send_text,export=True,mode=mode))
                worker.queue.join()
                worker.close()
                print(app.state.automatic.status(job['job_id']))
                return
            worker.submit(app.state.pipeline.prepare, job['job_id']).result()
            if args.render_now:
                item = app.state.exports.request(job['job_id'], 0)
                worker.queue.join()
                print(app.state.exports.get(job['job_id'], item['render_id']))
                worker.close()
        if not args.render_now:
            serve(not args.no_browser, job['job_id'])
    elif args.command == 'capitulos':
        from video_editor.export import chapters
        try:
            marcas = chapters.carregar_marcas(args.marcas)
            texto, avisos = chapters.gerar_capitulos(
                jobs, args.job_id, marcas, revision=args.revision
            )
        except (ValueError, FileNotFoundError, KeyError, OSError) as erro:
            print(erro, file=sys.stderr)
            sys.exit(1)
        for aviso in avisos:
            print(aviso, file=sys.stderr)
        print(texto)
    elif args.command == 'produzir':
        from video_editor.producao.cli import run as run_producao
        raise SystemExit(run_producao(
            args.spec, only=args.only, out=args.out, ate=args.ate,
            refazer=args.refazer, sem_tropecos=args.sem_tropecos,
            jobs_dir=args.jobs_dir,
        ))
    elif args.command == 'publicacao':
        from video_editor.publicacao.cli import run as run_publicacao
        raise SystemExit(run_publicacao(args))


if __name__ == '__main__':
    main()
