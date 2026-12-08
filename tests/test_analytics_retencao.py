import json
import subprocess
import sys
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

import pytest

from video_editor.analytics.cli import montar_mapa, run_retencao
from video_editor.analytics.client import YouTubeClient
from video_editor.analytics.errors import AnalyticsError
from video_editor.analytics.retencao import (
    analisar_padroes,
    analisar_retencao,
    carregar_producao,
    coletar_retencao,
    contexto_no_tempo,
    detectar_platos,
    detectar_quedas,
)

VIDEO_ID = 'AbCdEfGhIj1'
AGORA = datetime(2026, 12, 7, 15, 0, 0, tzinfo=timezone.utc)


class FakeTokenManager:
    def get_access_token(self, force_refresh=False):
        return 'ya29.TOKEN_NAO_DEVE_VAZAR'


class FakeTransport:
    """Resposta da Analytics API com a curva de retenção e a duração da Data API."""

    def __init__(self, rows=None, erro_metricas=False):
        self.rows = rows if rows is not None else [
            {'elapsedVideoTimeRatio': 0.0, 'audienceWatchRatio': 1.0,
             'relativeRetentionPerformance': 1.0},
            {'elapsedVideoTimeRatio': 0.25, 'audienceWatchRatio': 0.9,
             'relativeRetentionPerformance': 1.1},
            {'elapsedVideoTimeRatio': 0.5, 'audienceWatchRatio': 0.78,
             'relativeRetentionPerformance': 0.9},
            {'elapsedVideoTimeRatio': 0.75, 'audienceWatchRatio': 0.8,
             'relativeRetentionPerformance': 1.0},
            {'elapsedVideoTimeRatio': 1.0, 'audienceWatchRatio': 0.7,
             'relativeRetentionPerformance': 0.8},
        ]
        self.erro_metricas = erro_metricas
        self.calls = []

    def __call__(self, method, url, headers=None, data=None, timeout=30):
        self.calls.append({'method': method, 'url': url, 'headers': headers or {}})
        parsed = urllib.parse.urlparse(url)
        if parsed.path.endswith('/videos'):
            return 200, json.dumps({'items': [{
                'id': VIDEO_ID,
                'snippet': {'title': 'Vídeo de teste'},
                'contentDetails': {'duration': 'PT8M20S'},
            }]}).encode('utf-8')
        if parsed.path.endswith('/reports'):
            if self.erro_metricas:
                return 400, json.dumps({'error': {
                    'code': 400,
                    'message': 'Unknown metric: audienceWatchRatio',
                    'errors': [{'reason': 'badRequest',
                                'message': 'Unknown metric: audienceWatchRatio'}],
                }}).encode('utf-8')
            headers_ = ['elapsedVideoTimeRatio', 'audienceWatchRatio',
                        'relativeRetentionPerformance']
            return 200, json.dumps({
                'kind': 'youtubeAnalytics#resultTable',
                'columnHeaders': [{'name': nome} for nome in headers_],
                'rows': [[row['elapsedVideoTimeRatio'], row['audienceWatchRatio'],
                          row['relativeRetentionPerformance']]
                         for row in self.rows],
            }).encode('utf-8')
        return 404, b'{"error": {"message": "Not Found"}}'


def _cliente(transport):
    return YouTubeClient(FakeTokenManager(), http_request=transport)


def test_cliente_consulta_curva_com_dimensao_metricas_e_filtro():
    transport = FakeTransport()
    rows = _cliente(transport).get_video_retention(
        VIDEO_ID, '2026-01-01', '2026-12-01'
    )
    assert len(rows) == 5
    assert rows[0]['audienceWatchRatio'] == 1.0

    chamada = transport.calls[-1]
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(chamada['url']).query)
    assert qs['ids'] == ['channel==MINE']
    assert qs['dimensions'] == ['elapsedVideoTimeRatio']
    assert qs['metrics'] == ['audienceWatchRatio,relativeRetentionPerformance']
    assert qs['filters'] == [f'video=={VIDEO_ID}']
    assert 'maxResults' not in qs
    assert 'startIndex' not in qs
    # O token vai só no cabeçalho e nunca no relatório/JSON.
    assert chamada['headers']['Authorization'].startswith('Bearer ')


def test_coleta_converte_razao_em_segundos_e_grava_json(tmp_path):
    transport = FakeTransport()
    out_dir = tmp_path / 'retencao'
    payload = coletar_retencao(
        _cliente(transport), VIDEO_ID, dias=30, out_dir=out_dir, now_fn=lambda: AGORA,
    )

    assert payload['erro'] is None
    assert payload['duracao_s'] == 500
    assert payload['periodo']['start_date'] == '2026-11-07'
    assert payload['periodo']['end_date'] == '2026-12-07'
    assert payload['curva'][2]['segundos'] == 250.0
    # Ordenada pela razão, mesmo que a API devolva fora de ordem.
    assert [p['ratio'] for p in payload['curva']] == [0.0, 0.25, 0.5, 0.75, 1.0]

    arquivo = out_dir / f'{VIDEO_ID}.json'
    assert arquivo.is_file()
    texto = arquivo.read_text(encoding='utf-8')
    assert '2026-12-07' in texto
    assert 'ya29.' not in texto
    assert 'TOKEN_NAO_DEVE_VAZAR' not in texto


def _curva_sintetica(duracao=600):
    """Queda de 8 p.p. entre 50% e 55%, platô de 55% a 75%, cauda lenta depois."""
    pontos = []
    for indice in range(101):
        ratio = indice / 100.0
        if ratio <= 0.50:
            retencao = 1.0
        elif ratio <= 0.55:
            retencao = 1.0 - 0.08 * ((ratio - 0.50) / 0.05)
        elif ratio <= 0.75:
            retencao = 0.92
        else:
            retencao = 0.92 - 0.02 * ((ratio - 0.75) / 0.25)
        pontos.append({
            'ratio': ratio,
            'segundos': round(ratio * duracao, 3),
            'retencao': retencao,
            'relativa': None,
        })
    return pontos


def test_deteccao_de_quedas_e_platos_em_curva_sintetica():
    curva = _curva_sintetica(600)
    quedas = detectar_quedas(curva, 600)
    assert len(quedas) == 1
    queda = quedas[0]
    assert 295 <= queda['inicio'] <= 305
    assert 325 <= queda['fim'] <= 335
    assert queda['queda_pp'] >= 7.0

    platos = detectar_platos(curva, 600)
    assert platos
    assert any(330 <= item['inicio'] <= 340 and item['fim'] >= 440 for item in platos)
    assert all(item['duracao_s'] >= 10 for item in platos)


def _escrever_producao(raiz, nome, imagens=None, capitulos=None, srt=None):
    raiz.mkdir(parents=True, exist_ok=True)
    final = raiz / f'{nome}-final.mp4'
    final.write_bytes(b'')
    capitulos_path = raiz / f'{nome}-capitulos.txt'
    if capitulos is None:
        capitulos = '0:00 Abertura\n1:00 O ponto\n2:00 Fechamento\n'
    capitulos_path.write_text(capitulos, encoding='utf-8')
    srt_path = raiz / f'{nome}.srt'
    if srt is None:
        srt = (
            '1\n'
            '00:00:58,000 --> 00:01:05,000\n'
            'Aqui entra o exemplo prático.\n\n'
            '2\n'
            '00:01:35,000 --> 00:01:42,000\n'
            'E agora o fechamento da ideia.\n'
        )
    srt_path.write_text(srt, encoding='utf-8')
    estado = {
        'schema': 1,
        'nome': nome,
        'etapas': {
            'acabar': {
                'status': 'ok',
                'resultado': {'duracao_s': 300, 'srt': True, 'capitulos': True},
                'artefatos': {
                    'final': str(final),
                    'srt': str(srt_path),
                    'capitulos': str(capitulos_path),
                },
            },
            'imagens': {
                'status': 'ok',
                'resultado': {
                    'aplicadas': len(imagens or []),
                    'imagens': imagens or [],
                },
            },
        },
    }
    caminho = raiz / f'{nome}-producao.json'
    caminho.write_text(json.dumps(estado, ensure_ascii=False), encoding='utf-8')
    return caminho


def test_cruzamento_com_producao_capitulos_imagens_e_srt(tmp_path):
    imagens = [{'kind': 'overlay', 'inicio': 55.0, 'fim': 75.0,
                'termo': 'grafico', 'arquivo': 'grafico.png'}]
    caminho = _escrever_producao(tmp_path / 'editados', 'meu-video', imagens=imagens)
    producao = carregar_producao(caminho)

    assert producao['nome'] == 'meu-video'
    assert producao['duracao_s'] == 300
    assert [item['titulo'] for item in producao['capitulos']] == [
        'Abertura', 'O ponto', 'Fechamento',
    ]

    # Em 1:05 a imagem está na tela e a fala do SRT está ativa.
    contexto = contexto_no_tempo(producao, 65.0)
    assert contexto['capitulo']['titulo'] == 'O ponto'
    assert contexto['imagem_na_tela'] is True
    assert contexto['imagens'][0]['termo'] == 'grafico'
    assert contexto['fala'] == 'Aqui entra o exemplo prático.'
    assert contexto['zoom'] is None
    assert contexto['emenda'] is None

    # Em 1:40 a última imagem terminou há 25 s e há outra fala.
    contexto = contexto_no_tempo(producao, 100.0)
    assert contexto['imagem_na_tela'] is False
    assert contexto['desde_ultima_imagem_s'] == 25.0
    assert contexto['fala'] == 'E agora o fechamento da ideia.'


def test_metrica_recusada_fica_registrada_sem_quebrar_o_lote(tmp_path):
    transport = FakeTransport(erro_metricas=True)
    out_dir = tmp_path / 'retencao'
    payload = coletar_retencao(
        _cliente(transport), VIDEO_ID, out_dir=out_dir, now_fn=lambda: AGORA,
    )

    assert payload['erro']
    assert 'audienceWatchRatio' in payload['erro']
    arquivo = out_dir / f'{VIDEO_ID}.json'
    salvo = json.loads(arquivo.read_text(encoding='utf-8'))
    assert salvo['erro'] == payload['erro']
    assert salvo['curva'] == []
    with pytest.raises(AnalyticsError, match='recusada'):
        analisar_retencao(payload)


class FakeClient:
    def __init__(self, curvas):
        self.curvas = curvas

    def get_videos(self, video_ids):
        return [{
            'id': video_ids[0],
            'snippet': {'title': f'Vídeo {video_ids[0]}'},
            'contentDetails': {'duration': 'PT10M'},
        }]

    def get_video_retention(self, video_id, start_date, end_date):
        return self.curvas[video_id]


def test_cli_retencao_grava_md_json_e_padroes_com_tres_videos(tmp_path, capsys):
    raiz = tmp_path / 'editados'
    curvas = {}
    mapas = []
    imagens = [{'kind': 'overlay', 'inicio': 100.0, 'fim': 200.0,
                'termo': 'slide', 'arquivo': 'slide.png'}]
    for indice, video_id in enumerate(['VideoAAA111', 'VideoBBB222', 'VideoCCC333'], 1):
        nome = f'video-{indice}'
        _escrever_producao(
            raiz / 'v1', nome, imagens=imagens,
            capitulos='0:00 Abertura\n5:00 O ponto\n9:00 Fechamento\n',
        )
        mapas.append(f'{nome}={video_id}')
        curvas[video_id] = [
            {'elapsedVideoTimeRatio': ponto['ratio'],
             'audienceWatchRatio': ponto['retencao'],
             'relativeRetentionPerformance': 1.0}
            for ponto in _curva_sintetica(600)
        ]

    codigo = run_retencao(
        mapas=mapas,
        formato='json',
        out=str(tmp_path / 'analytics'),
        editados=str(raiz),
        client=FakeClient(curvas),
        now_fn=lambda: AGORA,
    )
    assert codigo == 0
    saida = capsys.readouterr()
    dados = json.loads(saida.out)
    assert len(dados['videos']) == 3
    assert dados['padroes']
    assert any('depois da última imagem' in item for item in dados['padroes'])
    assert dados['videos'][0]['quedas'][0]['capitulo']['titulo'] == 'O ponto'
    assert dados['videos'][0]['quedas'][0]['imagem_na_tela'] is False
    assert dados['videos'][0]['quedas'][0]['desde_ultima_imagem_s'] >= 100.0

    for indice in (1, 2, 3):
        relatorio = tmp_path / 'analytics' / f'retencao-video-{indice}.md'
        assert relatorio.is_file()
        texto = relatorio.read_text(encoding='utf-8')
        assert '## Curva resumida' in texto
        assert '## Quedas' in texto
        assert '## Padrões' in texto
        assert 'Quedas ocorrem em média' in texto


def test_montar_mapa_aceita_json_e_cli_vence(tmp_path):
    arquivo = tmp_path / 'mapa.json'
    arquivo.write_text(json.dumps({'a': 'AAA', 'b': 'BBB'}), encoding='utf-8')
    mapa = montar_mapa(['b=CCC'], mapa_json=str(arquivo))
    assert mapa == {'a': 'AAA', 'b': 'CCC'}

    with pytest.raises(AnalyticsError, match='--mapa inválido'):
        montar_mapa(['sem-igual'])

    with pytest.raises(AnalyticsError, match='ao menos um vínculo'):
        montar_mapa([], None)


def test_analisar_padroes_exige_tres_videos():
    analise = {
        'quedas': [{
            'queda_pp': 8.0,
            'imagem_na_tela': False,
            'desde_ultima_imagem_s': 70.0,
        }],
        'platos': [],
    }
    assert analisar_padroes([analise, analise]) == []
    padroes = analisar_padroes([analise, analise, analise])
    assert any('70 s depois da última imagem' in item for item in padroes)


def test_cli_analytics_help_lista_retencao():
    raiz = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, str(raiz / 'cli.py'), 'analytics', '--help'],
        cwd=str(raiz),
        capture_output=True,
        text=True,
        encoding='utf-8',
    )
    assert proc.returncode == 0
    assert 'retencao' in proc.stdout
