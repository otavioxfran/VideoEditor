"""Subcomandos CLI para `python cli.py analytics ...`."""
import json
import sys
from pathlib import Path

from .client import YouTubeClient
from .collector import coletar
from .errors import AnalyticsError, redact_secrets
from .oauth import (
    READONLY_SCOPES,
    TokenManager,
    default_analytics_dir,
    default_client_config_path,
    default_token_path,
    load_tokens,
    login as oauth_login,
)
from .report import gerar_relatorio
from .retencao import (
    analisar_padroes,
    analisar_retencao,
    carregar_producao,
    coletar_retencao,
    default_retencao_dir,
    encontrar_producao,
    escrever_relatorio,
    render_markdown,
)


def _fmt_scopes(scopes):
    if isinstance(scopes, str):
        items = scopes.split()
    else:
        items = list(scopes or [])
    return ', '.join(items) if items else ', '.join(READONLY_SCOPES)


def run_login(client_config_path=None, token_path=None, http_request=None, browser_opener=None):
    """Executa login OAuth 2.0 no navegador e exibe resumo do canal conectado."""
    def _announce(url):
        print('Abrindo o navegador para autorização somente leitura no YouTube...')
        print(f'Se não abrir automaticamente, acesse:\n{url}')

    info = oauth_login(
        client_config_path=client_config_path,
        token_path=token_path,
        http_request=http_request,
        browser_opener=browser_opener,
        on_url=_announce,
    )
    print(f"Autenticação concluída. Token salvo em {info['token_path']}.")
    print(f"Escopos (somente leitura): {_fmt_scopes(info['escopos'])}")
    try:
        tm = TokenManager(
            client_config_path=client_config_path,
            token_path=token_path,
            http_request=http_request,
        )
        canal = YouTubeClient(tm, http_request=http_request).get_my_channel()
        titulo = (canal.get('snippet') or {}).get('title') or '(sem nome)'
        print(f"Canal conectado: {titulo} (ID: {canal.get('id')})")
    except AnalyticsError as exc:
        print(f'Aviso: login salvo, mas não foi possível consultar o canal agora: {exc}', file=sys.stderr)
    return 0


def run_status(client_config_path=None, token_path=None, http_request=None, clock=None):
    """Exibe estado da conexão OAuth e canal autenticado sem revelar tokens."""
    cfg_path = Path(client_config_path) if client_config_path is not None else default_client_config_path()
    tok_path = Path(token_path) if token_path is not None else default_token_path()
    tokens = load_tokens(tok_path)
    if not tokens:
        print('Status: não conectado ao YouTube.')
        if not cfg_path.is_file():
            print(f'Cliente OAuth ausente em {cfg_path} (veja docs/analytics.md).')
        else:
            print('Execute: python cli.py analytics login')
        return 0

    tm = TokenManager(
        client_config_path=cfg_path,
        token_path=tok_path,
        http_request=http_request,
        clock=clock,
    )
    canal = YouTubeClient(tm, http_request=http_request).get_my_channel()
    snippet = canal.get('snippet') or {}
    stats = canal.get('statistics') or {}
    print('Status: conectado (somente leitura)')
    print(f"Canal: {snippet.get('title') or '(sem nome)'} (ID: {canal.get('id')})")
    print(
        f"Inscritos: {stats.get('subscriberCount', '?')} | "
        f"Vídeos: {stats.get('videoCount', '?')}"
    )
    print(f"Escopos: {_fmt_scopes(tokens.get('scope'))}")
    print(
        'Renovação automática: '
        + ('ativa (refresh token presente)' if tokens.get('refresh_token') else 'indisponível')
    )
    return 0


def run_coletar(dias=90, out=None, client_config_path=None, token_path=None, http_request=None, clock=None):
    """Executa coleta da Data API + Analytics API e salva em ~/.video_editor/analytics/."""
    tm = TokenManager(
        client_config_path=client_config_path,
        token_path=token_path,
        http_request=http_request,
        clock=clock,
    )
    client = YouTubeClient(tm, http_request=http_request)
    res = coletar(client, dias=dias, out_dir=out)
    print(f"Canal: {res['canal']['titulo']} ({res['canal']['id']})")
    print(
        f"Período: {res['periodo']['start_date']} a {res['periodo']['end_date']} "
        f"({res['periodo']['dias']} dias)"
    )
    print(
        f"Coletados {res['total_videos']} vídeo(s) "
        f"({res['shorts']} Shorts, {res['longos']} longos) "
        f"e {res['total_dias']} dia(s) de histórico."
    )
    print(f"Coleta: {res['coleta_path']}")
    print(f"Consolidado: {res['consolidado_path']}")
    return 0


def run_relatorio(formato='md', out=None):
    """Gera o relatório em Markdown ou JSON a partir do consolidado."""
    res = gerar_relatorio(analytics_dir=out, formato=formato)
    if formato == 'json':
        print(json.dumps(res['analise'], ensure_ascii=False, indent=2))
    else:
        print(res['markdown'])
        print(f"Relatório gravado em: {res['arquivo_relatorio']}", file=sys.stderr)
    return 0


def _mapa_de_lista(itens):
    mapa = {}
    for item in itens or []:
        texto = str(item or '').strip()
        if not texto:
            continue
        if '=' not in texto:
            raise AnalyticsError(
                f'--mapa inválido: "{texto}". Use o formato nome=videoId '
                '(ex.: --mapa meu-video=abc123XYZ_).'
            )
        nome, video_id = texto.split('=', 1)
        nome, video_id = nome.strip(), video_id.strip()
        if not nome or not video_id:
            raise AnalyticsError(
                f'--mapa inválido: "{texto}". Informe os dois lados: nome=videoId.'
            )
        mapa[nome] = video_id
    return mapa


def _mapa_de_json(caminho):
    if not caminho:
        return {}
    path = Path(caminho).expanduser()
    try:
        dados = json.loads(path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        raise AnalyticsError(f'Arquivo de mapa não encontrado: {path}') from None
    except (OSError, ValueError) as exc:
        raise AnalyticsError(f'Não foi possível ler o mapa {path}: {exc}') from exc

    mapa = {}
    if isinstance(dados, dict):
        for nome, video_id in dados.items():
            nome, video_id = str(nome).strip(), str(video_id).strip()
            if nome and video_id:
                mapa[nome] = video_id
        return mapa
    if isinstance(dados, list):
        for item in dados:
            if not isinstance(item, dict):
                raise AnalyticsError(
                    f'Mapa inválido em {path}: cada item da lista precisa de "nome" e "video_id".'
                )
            nome = str(item.get('nome') or item.get('name') or '').strip()
            video_id = str(item.get('video_id') or item.get('videoId') or item.get('id') or '').strip()
            if not nome or not video_id:
                raise AnalyticsError(
                    f'Mapa inválido em {path}: item sem "nome" ou "video_id".'
                )
            mapa[nome] = video_id
        return mapa
    raise AnalyticsError(
        f'Mapa inválido em {path}: use um objeto {{"nome": "videoId"}} ou uma lista.'
    )


def montar_mapa(mapas=None, mapa_json=None):
    """Combina ``--mapa-json`` e ``--mapa`` repetido; o CLI vence o arquivo."""
    mapa = _mapa_de_json(mapa_json)
    mapa.update(_mapa_de_lista(mapas))
    if not mapa:
        raise AnalyticsError(
            'Informe ao menos um vínculo com --mapa nome=videoId '
            'ou um arquivo --mapa-json.'
        )
    return mapa


def run_retencao(
    mapas=None,
    mapa_json=None,
    formato='md',
    out=None,
    editados=None,
    dias=365,
    client_config_path=None,
    token_path=None,
    http_request=None,
    clock=None,
    client=None,
    now_fn=None,
):
    """Coleta a curva de cada vídeo, cruza com a produção e grava ``retencao-<nome>.md``."""
    mapa = montar_mapa(mapas, mapa_json)
    base_dir = Path(out) if out is not None else default_analytics_dir()
    retencao_dir = default_retencao_dir(base_dir)
    if client is None:
        tm = TokenManager(
            client_config_path=client_config_path,
            token_path=token_path,
            http_request=http_request,
            clock=clock,
        )
        client = YouTubeClient(tm, http_request=http_request)

    analises = []
    for nome, video_id in mapa.items():
        payload = coletar_retencao(
            client, video_id, dias=dias, out_dir=retencao_dir, now_fn=now_fn,
        )
        if payload.get('erro'):
            print(f'Aviso ({nome}): {payload["erro"]}', file=sys.stderr)
            continue

        avisos = []
        producao = None
        caminho = encontrar_producao(nome, editados)
        if caminho:
            try:
                producao = carregar_producao(caminho)
            except AnalyticsError as exc:
                avisos.append(str(exc))
        else:
            avisos.append(
                f'Produção "{nome}-producao.json" não encontrada; '
                'a curva segue sem o contexto do que estava na tela.'
            )
        analise = analisar_retencao(payload, producao=producao, nome=nome, avisos=avisos)
        analises.append(analise)

    if not analises:
        print(
            'Nenhuma curva de retenção pôde ser analisada. '
            'Veja os avisos acima (login, IDs e métricas da API).',
            file=sys.stderr,
        )
        return 1

    padroes = analisar_padroes(analises)
    for analise in analises:
        markdown = render_markdown(analise, padroes=padroes)
        destino = escrever_relatorio(analise['nome'], markdown, base_dir)
        if formato == 'md':
            print(markdown)
        print(f'Relatório gravado em: {destino}', file=sys.stderr)

    if formato == 'json':
        print(json.dumps(
            {'videos': analises, 'padroes': padroes},
            ensure_ascii=False,
            indent=2,
        ))
    return 0


def run(args):
    """Despacha subcomandos de `cli.py analytics` com tratamento seguro de erros."""
    try:
        cmd = args.analytics_command
        if cmd == 'login':
            return run_login()
        if cmd == 'status':
            return run_status()
        if cmd == 'coletar':
            return run_coletar(dias=args.dias, out=getattr(args, 'out', None))
        if cmd == 'relatorio':
            return run_relatorio(formato=args.formato, out=getattr(args, 'out', None))
        if cmd == 'retencao':
            return run_retencao(
                mapas=getattr(args, 'mapa', None),
                mapa_json=getattr(args, 'mapa_json', None),
                formato=args.formato,
                out=getattr(args, 'out', None),
                editados=getattr(args, 'editados', None),
                dias=getattr(args, 'dias', 365),
            )
        print(f'Subcomando analytics desconhecido: {cmd}', file=sys.stderr)
        return 2
    except AnalyticsError as exc:
        print(f'Erro: {redact_secrets(exc)}', file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f'Erro: {redact_secrets(exc)}', file=sys.stderr)
        return 1
