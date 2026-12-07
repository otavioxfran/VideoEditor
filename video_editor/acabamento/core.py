"""Acabamento do vídeo final: gancho, cartão, desespelho e capítulos em um só encode.

Lê o último export completo da revisão atual de um job, monta a trilha final em
numpy (gancho + voz + whooshes) e recodifica apenas a cabeça do vídeo (gancho +
flash + cartão), copiando o resto pelo concat demuxer. Os trechos de desespelho
são aplicados nessa mesma cabeça, então nenhuma reexportação esquece o espelho.
"""
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from video_editor import encoding, media
from video_editor.export import chapters
from video_editor.finishing import audio, scene_sound, sound
from video_editor.timeline import build_timeline, source_to_output

from .spec import DEFAULT_OUT, SpecError, load_spec

SR = 48000
INICIO_CARTAO = 1.5  # s depois do início do vídeo principal (o gancho vem antes)
FLASH = 0.35  # fade branco no começo do vídeo principal
VOL_GANCHO, VOL_CENA = 0.5, scene_sound.DEFAULT_VOLUME
FADE_GANCHO = 0.08  # fade-out de cada pedaço do gancho, em segundos
JANELA_KEYFRAME = 12.0  # s procurados depois do ponto pedido

_LOG_LOCK = threading.Lock()

_TIMESTAMP_SRT = re.compile(r'(\d{2}):(\d{2}):(\d{2}),(\d{3})')


class AcabamentoError(RuntimeError):
    """O acabamento não pode continuar (mensagem em português)."""


def _log(nome, mensagem):
    with _LOG_LOCK:
        print(f'[{nome}] {mensagem}', flush=True)


def _ler_json(path, descricao):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise AcabamentoError(f'{descricao} não encontrado: {path}') from None
    except (OSError, ValueError) as exc:
        raise AcabamentoError(f'não foi possível ler {descricao} ({path}): {exc}') from None


def ler_job(jobs_root, job_id):
    """job.json + edit.json do job; nada é escrito em jobs/."""
    pasta = Path(jobs_root) / job_id
    if not pasta.is_dir():
        raise AcabamentoError(f'job {job_id!r} não encontrado em {jobs_root}.')
    job = _ler_json(pasta / 'job.json', 'job.json')
    edit = _ler_json(pasta / 'edit.json', 'edit.json')
    if 'revision' not in edit:
        raise AcabamentoError(f'{job_id}: edit.json sem "revision".')
    media_info = job.get('media') or {}
    if not media_info.get('duration'):
        raise AcabamentoError(f'{job_id}: job sem duração de mídia preparada.')
    return pasta, job, edit


def timeline_do_job(job, edit):
    return build_timeline(
        job['media']['duration'], edit.get('cuts', ()), job['media'].get('fps')
    )


def exports_completos(job_dir):
    """Exports com state=complete e video.mp4, do mais antigo para o mais novo."""
    pasta = Path(job_dir) / 'exports'
    if not pasta.is_dir():
        return []
    encontrados = []
    for directory in pasta.iterdir():
        if not directory.is_dir():
            continue
        video = directory / 'video.mp4'
        metadata = directory / 'export.json'
        if not (video.is_file() and metadata.is_file()):
            continue
        try:
            meta = json.loads(metadata.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if meta.get('state') != 'complete':
            continue
        encontrados.append(
            dict(directory=directory, video=video, meta=meta,
                 mtime=video.stat().st_mtime, nome=directory.name)
        )
    return sorted(encontrados, key=lambda item: (item['mtime'], item['nome']))


def _snapshot_export(item):
    snapshot = item['directory'] / 'snapshot.json'
    if not snapshot.is_file():
        return {}
    try:
        return json.loads(snapshot.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _revisao_export(item):
    meta = item['meta']
    if 'revision' in meta:
        return meta['revision']
    return _snapshot_export(item).get('revision')


def escolher_export(job_dir, revision, nome=None):
    """Último export completo; recusa se ele for de uma revisão antiga."""
    rotulo = f'{nome}: ' if nome else ''
    completos = exports_completos(job_dir)
    if not completos:
        raise AcabamentoError(
            f'{rotulo}nenhum export completo encontrado; a edição está na revisão '
            f'{revision}. Exporte essa revisão antes de acabar.'
        )
    ultimo = completos[-1]
    revisao = _revisao_export(ultimo)
    if revisao != revision:
        raise AcabamentoError(
            f'{rotulo}o último export é da revisão {revisao}, mas a edição está na '
            f'revisão {revision}. Exporte a revisão atual antes de acabar.'
        )
    return ultimo


def validar_trechos(nome, trechos, duracao, rotulo):
    for index, (inicio, fim) in enumerate(trechos, 1):
        if fim > float(duracao) + 1e-6:
            raise AcabamentoError(
                f'{nome}: trecho {index} de {rotulo} termina em {fim:.3f} s, '
                f'além da gravação ({float(duracao):.3f} s).'
            )


def trechos_para_export(timeline, trechos):
    """Tempo bruto (transcrição) -> tempo do vídeo exportado."""
    return [
        (float(source_to_output(timeline, inicio)), float(source_to_output(timeline, fim)))
        for inicio, fim in trechos
    ]


def _segundos_texto(texto):
    partes = [int(parte) for parte in texto.split(':')]
    return sum(valor * 60 ** indice for indice, valor in enumerate(reversed(partes)))


def capitulos_deslocados(marcas, timeline, gancho):
    """Converte as marcas do bruto e desloca os capítulos pelo gancho.

    O 0:00 continua 0:00. Os demais usam o mesmo arredondamento do `cli.py
    capitulos` e depois somam o gancho, como no `finalizar.py`.
    """
    itens = []
    for marca in marcas:
        if isinstance(marca, dict):
            itens.append({'t': marca['t'], 'titulo': marca['titulo']})
        else:
            itens.append({'t': marca.t, 'titulo': marca.titulo})
    convertidos = chapters.converter(itens, timeline)
    linhas = []
    for capitulo in convertidos:
        inteiro = _segundos_texto(chapters.formatar_tempo(capitulo['t']))
        tempo = chapters.formatar_tempo(inteiro + float(gancho)) if inteiro else '0:00'
        linhas.append(f'{tempo} {capitulo["titulo"]}')
    return linhas


def ponto_de_corte(duracao_cartao, desespelhos, keyframes):
    """Primeiro keyframe em que a cópia pode começar.

    Sem cartão, a cabeça só precisa cobrir o flash. Com desespelho depois do
    cartão, a cabeça se estende até o primeiro keyframe após o último trecho.
    """
    alvo = (
        INICIO_CARTAO + float(duracao_cartao) + 0.1
        if duracao_cartao is not None
        else FLASH + 0.1
    )
    if desespelhos:
        alvo = max(alvo, max(float(fim) for _, fim in desespelhos))
    for tempo in sorted(float(item) for item in keyframes):
        if tempo >= alvo - 1e-6:
            return tempo
    raise AcabamentoError(
        f'não há keyframe no export depois de {alvo:.3f} s; não é possível copiar o resto.'
    )


def texto_concat(cabeca, src, corte):
    """Lista do concat demuxer: cabeça recodificada + cauda copiada do export."""
    return '\n'.join([
        f"file '{Path(cabeca).resolve().as_posix()}'",
        f"file '{Path(src).resolve().as_posix()}'",
        f'inpoint {float(corte):.6f}',
        '',
    ])


def _clock(segundos):
    milissegundos = int(round(float(segundos) * 1000))
    horas, milissegundos = divmod(milissegundos, 3_600_000)
    minutos, milissegundos = divmod(milissegundos, 60_000)
    segundos, milissegundos = divmod(milissegundos, 1000)
    return f'{horas:02d}:{minutos:02d}:{segundos:02d},{milissegundos:03d}'


def deslocar_srt(texto, delta):
    """Soma `delta` segundos a todos os tempos de um SRT."""
    if not delta:
        return texto

    def trocar(match):
        atual = _segundos_texto(
            f'{match.group(1)}:{match.group(2)}:{match.group(3)}'
        ) + int(match.group(4)) / 1000
        return _clock(atual + float(delta))

    return _TIMESTAMP_SRT.sub(trocar, texto)


def recortar_intervalos(intervalos, inicio, fim):
    """Parte de `intervalos` que cai dentro de [inicio, fim]."""
    resultado = []
    for left, right in intervalos:
        left, right = max(float(left), float(inicio)), min(float(right), float(fim))
        if right > left:
            resultado.append((left, right))
    return resultado


def filtro_hflip(intervalos, base=0.0):
    """Filtros hflip com enable entre os tempos (relativos a `base`)."""
    partes = []
    for inicio, fim in intervalos:
        inicio, fim = float(inicio) - float(base), float(fim) - float(base)
        if fim <= inicio:
            continue
        partes.append(
            f"hflip=enable='between(t\\,{inicio:.6f}\\,{fim:.6f})'"
        )
    return partes


def montar_trilha(voz, saida, efeito=None, tempos=(), sr=SR, fade=FADE_GANCHO):
    """Gancho + voz + whooshes, montados em numpy (estéreo intercalado ao gravar)."""
    voz = np.asarray(voz, dtype=np.float32)
    if voz.ndim != 2 or voz.shape[1] != 2:
        raise ValueError('a voz precisa ser uma matriz (amostras, 2 canais).')
    partes = []
    for inicio, fim in saida:
        left = max(0, int(round(float(inicio) * sr)))
        right = min(len(voz), int(round(float(fim) * sr)))
        pedaco = voz[left:right].copy()
        n = min(int(round(fade * sr)), len(pedaco))
        if n > 0:
            pedaco[-n:] *= np.linspace(1, 0, n, dtype=np.float32)[:, None]
        partes.append(pedaco)
    quantidade = sum(len(pedaco) for pedaco in partes)
    trilha = np.concatenate(partes + [voz]) if partes else voz.copy()
    if efeito is not None and len(efeito) and tempos:
        efeito = np.asarray(efeito, dtype=np.float32)
        for tempo, volume in tempos:
            inicio = quantidade + int(round(float(tempo) * sr))
            if inicio >= len(trilha):
                continue
            fim = min(inicio + len(efeito), len(trilha))
            trilha[inicio:fim] += efeito[: fim - inicio] * float(volume)
    np.clip(trilha, -1, 1, out=trilha)
    return trilha.astype(np.float32)


def _pcm(path, extra=()):
    comando = [
        media.binary('ffmpeg'), '-nostdin', '-v', 'error', '-i', str(path), *extra,
        '-ac', '2', '-ar', str(SR), '-f', 'f32le', '-',
    ]
    resultado = subprocess.run(comando, capture_output=True)
    if resultado.returncode:
        raise AcabamentoError(
            'falha ao decodificar áudio: '
            + resultado.stderr.decode('utf-8', errors='replace')[-2000:]
        )
    amostras = np.frombuffer(resultado.stdout, np.float32)
    if amostras.size % 2:
        amostras = amostras[:-1]
    if not amostras.size:
        raise AcabamentoError(f'áudio vazio: {path}')
    return amostras.reshape(-1, 2)


def _medir_loudness(path):
    resultado = subprocess.run(
        [media.binary('ffmpeg'), '-nostdin', '-hide_banner', '-i', str(path),
         '-af', 'ebur128', '-f', 'null', '-'],
        capture_output=True, text=True, encoding='utf-8', errors='replace',
    )
    valores = re.findall(r'I:\s+(-?[\d.]+) LUFS', resultado.stderr)
    if not valores:
        raise AcabamentoError(
            'não foi possível medir o loudness do master de áudio.'
        )
    return float(valores[-1])


def preparar_fonte(src, tmp, whoosh=True):
    """Master de áudio (perfil natural) e trocas de cena em paralelo."""
    wav = Path(tmp) / 'master.wav'
    with ThreadPoolExecutor(2) as executor:
        futuro_audio = executor.submit(
            audio.master, src, wav, profile='natural', options={'target_lufs': -14}
        )
        futuro_cenas = executor.submit(
            lambda: scene_sound.selecionar_whooshes(
                scene_sound.detectar_trocas(src)
            ) if whoosh else []
        )
        futuro_audio.result()
        cenas = futuro_cenas.result()
    # O limiter do master come ~1 dB; mede o que saiu e compensa na trilha.
    ganho = round(-14.0 - _medir_loudness(wav), 2)
    return wav, cenas, ganho


def montar_audio(wav, ganho, saida, whoosh, tempos, destino):
    voz = _pcm(
        wav,
        ['-af', f'volume={ganho}dB,alimiter=limit=0.84:attack=3:release=60:level=false'],
    )
    efeito = _pcm(whoosh) if whoosh is not None and tempos else None
    trilha = montar_trilha(voz, saida, efeito, tempos)
    trilha.tofile(destino)


def _executar(comando, mensagem):
    resultado = subprocess.run(
        comando, capture_output=True, text=True, encoding='utf-8', errors='replace'
    )
    if resultado.returncode:
        raise AcabamentoError(
            f'{mensagem}: {(resultado.stderr or "").strip()[-3000:]}'
        )


def _keyframes_apos(src, tempo):
    inicio = max(0.0, float(tempo) - 0.01)
    fim = float(tempo) + JANELA_KEYFRAME
    try:
        saida = media.run([
            'ffprobe', '-v', 'error', '-select_streams', 'v',
            '-skip_frame', 'nokey', '-show_entries', 'frame=pts_time',
            '-read_intervals', f'{inicio:.3f}%{fim:.3f}', '-of', 'csv=p=0', str(src),
        ])
    except RuntimeError as exc:
        raise AcabamentoError(f'falha ao procurar keyframes em {src}: {exc}') from None
    tempos = []
    for linha in saida.split():
        try:
            valor = float(linha.split(',')[0].strip())
        except ValueError:
            continue
        if valor >= float(tempo) - 1e-6:
            tempos.append(valor)
    return tempos


def duracao_cartao(path):
    if not Path(path).is_file():
        raise AcabamentoError(f'cartão não encontrado: {path}')
    try:
        saida = media.run([
            'ffprobe', '-v', 'error', '-show_entries', 'format=duration',
            '-of', 'csv=p=0', str(path),
        ])
        valor = float(saida.strip().splitlines()[0])
    except (RuntimeError, ValueError, IndexError):
        raise AcabamentoError(f'não foi possível medir a duração do cartão: {path}') from None
    if not math.isfinite(valor) or valor <= 0:
        raise AcabamentoError(f'cartão com duração inválida: {path}')
    return valor


def _codec(meta):
    pedido = meta.get('actual_codec') or 'h264_nvenc'
    if encoding.encoder_available(pedido):
        return pedido
    return encoding.pick_encoder()


def encode_cabeca(src, info, saida, desespelhos, corte, cartao, dur_cartao,
                  destino, codigo, config):
    """Recodifica gancho + flash + cartão (e os desespelhos) em um só encode."""
    entradas, filtros = [], []
    for inicio, fim in saida:
        duracao = fim - inicio
        entradas += ['-ss', f'{inicio:.6f}', '-t', f'{duracao:.6f}', '-i', str(src)]
    entradas += ['-t', f'{float(corte):.6f}', '-i', str(src)]
    if cartao:
        entradas += ['-i', str(cartao)]
    principal = len(saida)
    cartao_indice = principal + 1

    for indice, (inicio, fim) in enumerate(saida):
        duracao = fim - inicio
        espelho = filtro_hflip(
            recortar_intervalos(desespelhos, inicio, fim), base=inicio
        )
        espelho = ''.join(',' + item for item in espelho)
        filtros.append(
            f'[{indice}:v]setpts=PTS-STARTPTS,format=yuv420p{espelho},'
            f'fade=out:st={max(0.0, duracao - 0.12):.3f}:d=0.12:c=white[gv{indice}]'
        )
    espelho = filtro_hflip(recortar_intervalos(desespelhos, 0, corte))
    espelho = ''.join(',' + item for item in espelho)
    filtros.append(
        f'[{principal}:v]format=yuv420p{espelho},fade=in:st=0:d={FLASH}:c=white[mv0]'
    )
    if cartao:
        filtros.append(f'[{cartao_indice}:v]setpts=PTS+{INICIO_CARTAO}/TB[card]')
        filtros.append(
            '[mv0][card]overlay=x=40:y=H-h-40:eof_action=pass:format=auto,'
            'format=yuv420p[mv]'
        )
    else:
        filtros.append('[mv0]format=yuv420p[mv]')

    if saida:
        filtros.append(
            ''.join(f'[gv{indice}]' for indice in range(len(saida)))
            + f'[mv]concat=n={len(saida) + 1}:v=1:a=0,fps={float(info["fps"]):.9f}[v]'
        )
        rotulo = '[v]'
    else:
        rotulo = '[mv]'

    _executar([
        media.binary('ffmpeg'), '-nostdin', '-v', 'error', '-y', *entradas,
        '-filter_complex', ';'.join(filtros), '-map', rotulo,
        *encoding.encoder_args(codigo, config, info), '-pix_fmt', 'yuv420p',
        '-video_track_timescale', str(encoding.exact_timescale(info['fps'])),
        '-an', str(destino),
    ], 'falha ao recodificar a cabeça')


def mux_final(destino, cabeca, src, corte, trilha, info):
    parcial = Path(destino).with_name(f'.{Path(destino).stem}.tmp.mp4')
    if float(corte) < float(info['duration']) - 1e-6:
        lista = Path(cabeca).with_name('lista.txt')
        lista.write_text(texto_concat(cabeca, src, corte), encoding='utf-8')
        entrada = ['-f', 'concat', '-safe', '0', '-i', str(lista)]
    else:
        entrada = ['-i', str(cabeca)]
    try:
        _executar([
            media.binary('ffmpeg'), '-nostdin', '-v', 'error', '-y', *entrada,
            '-f', 'f32le', '-ar', str(SR), '-ac', '2', '-i', str(trilha),
            '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'aac',
            '-b:a', '192k', '-shortest', '-movflags', '+faststart', str(parcial),
        ], 'falha ao montar o vídeo final')
        parcial.replace(destino)
    except Exception:
        parcial.unlink(missing_ok=True)
        raise
    return Path(destino)


def escrever_legenda(src, destino, nome, gancho):
    origem = Path(src).parent / 'subtitles.srt'
    if not origem.is_file():
        return None
    alvo = Path(destino) / f'{nome}.srt'
    if gancho > 0:
        texto = origem.read_text(encoding='utf-8-sig')
        alvo.write_text(deslocar_srt(texto, gancho), encoding='utf-8')
    else:
        alvo.write_bytes(origem.read_bytes())
    return alvo


def escrever_capitulos(destino, marcas, timeline, gancho, nome):
    linhas = capitulos_deslocados(marcas, timeline, gancho)
    alvo = Path(destino) / f'{nome}-capitulos.txt'
    alvo.write_text('\n'.join(linhas) + ('\n' if linhas else ''), encoding='utf-8')
    return alvo


def executar_video(spec, video, destino):
    """Acaba um vídeo do SPEC e devolve um resumo com os tempos de cada etapa."""
    nome = video.nome
    t0 = time.monotonic()
    job_dir, job, edit = ler_job(spec.jobs_dir(), video.job)
    revisao = int(edit['revision'])
    timeline = timeline_do_job(job, edit)
    duracao_bruta = float(job['media']['duration'])
    validar_trechos(nome, video.gancho, duracao_bruta, 'gancho')
    validar_trechos(nome, video.desespelhar, duracao_bruta, 'desespelhar')

    export = escolher_export(job_dir, revisao, nome=nome)
    src = export['video']
    saida = trechos_para_export(timeline, video.gancho)
    duracao_gancho = sum(fim - inicio for inicio, fim in saida)
    desespelhos = trechos_para_export(timeline, video.desespelhar)
    _log(
        nome,
        f'export da revisão {revisao}: {src} '
        f'(gancho {duracao_gancho:.2f} s, desespelho {sum(f - i for i, f in desespelhos):.2f} s)',
    )

    info = media.probe(src)
    cartao = spec.caminho_cartao(video)
    dur_cartao = duracao_cartao(cartao) if cartao else None
    if cartao and INICIO_CARTAO + dur_cartao > float(info['duration']) + 1e-6:
        raise AcabamentoError(
            f'{nome}: o cartão termina depois do fim do export '
            f'({INICIO_CARTAO + dur_cartao:.2f} s > {info["duration"]:.2f} s).'
        )
    alvo = (
        INICIO_CARTAO + dur_cartao + 0.1 if cartao else FLASH + 0.1
    )
    alvo = max(alvo, max((fim for _, fim in desespelhos), default=0.0))
    corte = ponto_de_corte(dur_cartao, desespelhos, _keyframes_apos(src, alvo))
    if corte >= float(info['duration']) - 1e-6:
        raise AcabamentoError(
            f'{nome}: o ponto de cópia ({corte:.3f} s) chega ao fim do export; '
            'não sobra vídeo para copiar.'
        )

    destino_pasta = Path(destino)
    destino_pasta.mkdir(parents=True, exist_ok=True)
    final = destino_pasta / f'{nome}-final.mp4'
    with tempfile.TemporaryDirectory(prefix=f'.{nome}-', dir=destino_pasta) as tmp:
        tmp = Path(tmp)
        wav, cenas, ganho = preparar_fonte(src, tmp, whoosh=video.whoosh)
        t1 = time.monotonic()
        tempos = []
        whoosh = None
        if video.whoosh:
            whoosh = sound.effect_file('whoosh', tmp)
            tempos = [(0.0, VOL_GANCHO)] + [
                (item['whoosh_t'], VOL_CENA)
                for item in cenas if item['whoosh_t'] > 1.0
            ]
        trilha = tmp / 'trilha.f32'
        montar_audio(wav, ganho, saida, whoosh, tempos, trilha)
        cabeca = tmp / 'cabeca.mp4'
        encode_cabeca(
            src, info, saida, desespelhos, corte, cartao, dur_cartao,
            cabeca, _codec(export['meta']), _snapshot_export(export).get('config') or {},
        )
        t2 = time.monotonic()
        mux_final(final, cabeca, src, corte, trilha, info)
        t3 = time.monotonic()

    escrever_legenda(src, destino_pasta, nome, duracao_gancho)
    escrever_capitulos(destino_pasta, video.capitulos, timeline, duracao_gancho, nome)
    resultado = dict(
        nome=nome,
        video=str(final),
        revision=revisao,
        fonte=str(src),
        gancho_s=round(duracao_gancho, 3),
        desespelho_s=round(sum(fim - inicio for inicio, fim in desespelhos), 3),
        corte_s=round(corte, 3),
        duracao_s=round(float(media.probe(final)['duration']), 3),
        ganho_db=ganho,
        whooshes=len(tempos),
        preparo_s=round(t1 - t0, 1),
        cabeca_s=round(t2 - t1, 1),
        mux_s=round(t3 - t2, 1),
        total_s=round(t3 - t0, 1),
    )
    _log(
        nome,
        f'final {resultado["duracao_s"]:.3f} s em {resultado["total_s"]:.1f} s '
        f'(preparo {resultado["preparo_s"]:.1f} s, cabeça {resultado["cabeca_s"]:.1f} s, '
        f'mux {resultado["mux_s"]:.1f} s; {resultado["whooshes"]} whoosh(es))',
    )
    return resultado


def run(spec_path, only=None, out=None):
    """`python cli.py acabar SPEC.json [--only NOME ...] [--out PASTA]`."""
    try:
        spec = load_spec(spec_path)
        videos = spec.select(only)
    except SpecError as exc:
        print(f'Erro: {exc}', file=sys.stderr)
        return 2

    destino = (Path(out).expanduser() if out else DEFAULT_OUT).resolve()
    try:
        destino.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f'Erro: não foi possível criar a pasta de saída {destino}: {exc}', file=sys.stderr)
        return 1

    trabalhadores = min(len(videos), max(1, os.cpu_count() or 1))
    resultados, erros = [], []
    with ThreadPoolExecutor(max_workers=trabalhadores) as executor:
        futuros = {
            executor.submit(executar_video, spec, video, destino): video
            for video in videos
        }
        for futuro in as_completed(futuros):
            video = futuros[futuro]
            try:
                resultados.append(futuro.result())
            except Exception as exc:
                erros.append((video.nome, exc))
                _log(video.nome, f'erro: {exc}')
    resultados.sort(key=lambda item: [video.nome for video in videos].index(item['nome']))

    if resultados:
        total = sum(item['duracao_s'] for item in resultados)
        print(
            f'{len(resultados)} vídeo(s) acabado(s), {total:.1f} s no total, em {destino}'
        )
    if erros:
        print(f'{len(erros)} vídeo(s) falharam: ' + ', '.join(nome for nome, _ in erros),
              file=sys.stderr)
        return 1
    return 0
