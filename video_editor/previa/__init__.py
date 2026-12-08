"""Prévia única: todas as decisões humanas de uma produção num HTML local.

Fluxo curto:

    python cli.py previa montar SPEC.json [--only nome]
    python cli.py previa aplicar SPEC.json --video nome --itens 1,3,5-8 [--desfazer 2]

`montar` lê as fontes de cada vídeo (tropeços, sugestões editoriais, gestos,
imagens/cards/textos, zoom de ênfase, auditoria e cor), recorta um clipe curto de
antes/depois e escreve `<out>/previa/previa.html`. `aplicar` usa os números da
página para cortar/restaurar pela API de edição e mover imagens no plano.
"""
import json
import threading
from pathlib import Path

from video_editor import encoding, storage

from .aplicar import PreviaErro, aplicar, expandir_numeros
from .coleta import coletar
from . import clipes, pagina

__all__ = [
    'PreviaErro', 'aplicar', 'coletar', 'expandir_numeros', 'montar',
    'montar_spec', 'montar_video', 'reconstruir_pagina',
]

_PAGINA_TRAVA = threading.Lock()
# Alertas e a decisão de cor são texto/imagem; não têm trecho para renderizar.
SEM_CLIPE = frozenset({'auditoria', 'cor'})


def _ler_json(caminho):
    try:
        with open(caminho, encoding='utf-8') as arquivo:
            return json.load(arquivo)
    except (OSError, ValueError, TypeError):
        return None


def _relativo(caminho, base):
    import os
    try:
        return Path(os.path.relpath(str(caminho), str(base))).as_posix()
    except ValueError:
        return str(caminho)


def _gerar_cor(item, dados_video, jobs_dir, previa_dir, log):
    if item.get('tipo') != 'cor':
        return
    job_id = dados_video.get('job')
    if not job_id:
        return
    try:
        from video_editor.acabamento import cor
        destino = Path(previa_dir) / 'cor-previa.jpg'
        resultado = cor.gerar_previa(job_id, jobs_dir=jobs_dir, out=str(destino))
        arquivo = resultado.get('arquivo') or destino
        item['dados']['imagem'] = str(arquivo)
        item['miniatura'] = _relativo(arquivo, previa_dir)
    except Exception as erro:  # a imagem A/B é uma ajuda; sem ela a página segue
        log(f"  cor: não foi possível gerar a prévia A/B ({erro})")
        item['dados']['imagem'] = None


def _preparar_itens(dados_video, previa_dir, sem_clipes, log):
    if sem_clipes:
        for item in dados_video.get('itens') or []:
            item['clipe'] = None
            item.setdefault('miniatura', None)
        return
    codec = encoding.pick_encoder()
    for item in dados_video.get('itens') or []:
        if item.get('tipo') in SEM_CLIPE:
            item['clipe'] = None
            item.setdefault('miniatura', None)
            continue
        try:
            caminhos = clipes.preparar(
                item,
                origem=dados_video.get('origem'),
                final=dados_video.get('final'),
                keeps=dados_video.get('keeps') or [],
                duracao=dados_video.get('duracao') or 0.0,
                duracao_final=dados_video.get('duracao_final'),
                previa_dir=previa_dir,
                codec=codec,
                log=log,
            )
            item.update(caminhos)
        except Exception as erro:
            item['clipe'] = None
            item.setdefault('miniatura', None)
            log(f"  item #{item.get('n')} ({item.get('tipo')}): sem clipe ({erro})")


def montar_video(spec, video, *, destino=None, origem_out=None, jobs_dir=None,
                 sem_clipes=False, ordem=0, log=print):
    """Coleta e renderiza a prévia de um vídeo; grava `<nome>-itens.json`."""
    origem_out = Path(origem_out or spec.caminho_out()).resolve()
    destino = Path(destino or origem_out).resolve()
    previa_dir = destino / 'previa'
    previa_dir.mkdir(parents=True, exist_ok=True)
    dados = coletar(spec, video, out=origem_out, jobs_dir=jobs_dir)
    dados['ordem'] = int(ordem)
    # as fontes que não existiam continuam sendo só diagnóstico; a página avisa.
    for item in dados.get('itens') or []:
        _gerar_cor(item, dados, jobs_dir, previa_dir, log)
    _preparar_itens(dados, previa_dir, sem_clipes, log)
    dados['criado_em'] = storage.now()
    caminho = previa_dir / f"{video.nome}-itens.json"
    temporario = caminho.with_name('.' + caminho.name + '.tmp')
    temporario.write_text(
        json.dumps(dados, ensure_ascii=False, indent=2), encoding='utf-8'
    )
    temporario.replace(caminho)
    return dados


def reconstruir_pagina(previa_dir, spec_path='SPEC.json'):
    """Junta os `*-itens.json` da pasta e reescreve `itens.json` + `previa.html`."""
    previa_dir = Path(previa_dir)
    videos = []
    for caminho in sorted(previa_dir.glob('*-itens.json')):
        dados = _ler_json(caminho)
        if isinstance(dados, dict) and dados.get('nome'):
            videos.append(dados)
    videos.sort(key=lambda video: (video.get('ordem', 0), video.get('nome', '')))
    agregado = dict(
        schema=1, spec=str(spec_path), criado_em=storage.now(),
        out=str(previa_dir.parent), videos={video['nome']: video for video in videos},
    )
    itens_path = previa_dir / 'itens.json'
    itens_path.write_text(
        json.dumps(agregado, ensure_ascii=False, indent=2), encoding='utf-8'
    )
    with _PAGINA_TRAVA:
        html_path = pagina.escrever_pagina(
            previa_dir / 'previa.html', agregado, spec_path=str(spec_path)
        )
    total = sum(len(video.get('itens') or []) for video in videos)
    por_tipo = {}
    for video in videos:
        for item in video.get('itens') or []:
            por_tipo[item.get('tipo')] = por_tipo.get(item.get('tipo'), 0) + 1
    return dict(
        html=str(html_path), itens=str(itens_path), videos=len(videos),
        total=total, por_tipo=por_tipo,
    )


def montar_spec(spec, only=None, *, destino=None, origem_out=None, jobs_dir=None,
                sem_clipes=False, spec_path='SPEC.json', log=print):
    origem_out = Path(origem_out or spec.caminho_out()).resolve()
    destino = Path(destino or origem_out).resolve()
    previa_dir = destino / 'previa'
    previa_dir.mkdir(parents=True, exist_ok=True)
    # Uma produção tem uma prévia só: não deixa item de um vídeo removido para trás.
    for antigo in previa_dir.glob('*-itens.json'):
        antigo.unlink(missing_ok=True)
    for ordem, video in enumerate(spec.select(only)):
        log(f'[{video.nome}] prévia: coletando decisões')
        dados = montar_video(
            spec, video, destino=destino, origem_out=origem_out,
            jobs_dir=jobs_dir, sem_clipes=sem_clipes, ordem=ordem, log=log,
        )
        log(f"[{video.nome}] prévia: {len(dados.get('itens') or [])} item(ns)")
    return reconstruir_pagina(previa_dir, spec_path=spec_path)


def montar(spec_path, only=None, *, out=None, jobs_dir=None, sem_clipes=False,
           log=print):
    """`python cli.py previa montar SPEC.json`."""
    from video_editor.producao.spec import load_spec

    spec = load_spec(spec_path)
    origem_out = spec.caminho_out()
    destino = Path(out).expanduser().resolve() if out else origem_out
    return montar_spec(
        spec, only, destino=destino, origem_out=origem_out,
        jobs_dir=Path(jobs_dir).expanduser().resolve() if jobs_dir else None,
        sem_clipes=sem_clipes, spec_path=str(Path(spec_path).resolve()), log=log,
    )
