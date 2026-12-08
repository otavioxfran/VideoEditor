"""Clipes curtos de antes/depois para a prévia única.

O método é o mesmo que o revisor usava à mão: recorta os trechos da gravação
original com `trim` e junta com `concat` no FFmpeg, com NVENC quando existe e
`-cq 28`. Cada clipe recebe uma faixa de título com o número, o tipo e a duração
da mudança. Para camadas (imagem, card, texto, zoom) o clipe sai do vídeo final,
que é onde a camada já existe.
"""
import math
import os
import shutil
import subprocess
from pathlib import Path

from video_editor import encoding, media

CONTEXTO_S = 2.0
SEPARADOR_S = 0.45
LARGURA = 1280
ALTURA = 720
FPS = 30
TIPOS_CAMADA = frozenset({'imagem', 'card', 'texto', 'zoom'})


def _num(valor):
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return numero if math.isfinite(numero) else None


def janela(inicio, fim, duracao, contexto=CONTEXTO_S):
    """Trecho mostrado no clipe: a mudança mais `contexto` de cada lado."""
    duracao = float(duracao)
    inicio = max(0.0, float(inicio) - float(contexto))
    fim = min(duracao, float(fim) + float(contexto))
    if fim <= inicio:
        fim = min(duracao, inicio + 1.0)
    if fim <= inicio:
        inicio = max(0.0, fim - 1.0)
    return inicio, fim


def interseccoes(keeps, inicio, fim):
    """Partes de `keeps` que caem dentro de [inicio, fim], já recortadas."""
    partes = []
    for inicio_keep, fim_keep in keeps:
        esquerda = max(float(inicio), float(inicio_keep))
        direita = min(float(fim), float(fim_keep))
        if direita - esquerda > 0.01:
            partes.append((esquerda, direita))
    return partes


def aplicar_corte(keeps, inicio, fim):
    """Keeps atuais com o trecho removido (o que o clipe deve mostrar depois)."""
    resultado = []
    for inicio_keep, fim_keep in keeps:
        if fim_keep <= inicio or inicio_keep >= fim:
            resultado.append((float(inicio_keep), float(fim_keep)))
            continue
        if inicio_keep < inicio:
            resultado.append((float(inicio_keep), float(inicio)))
        if fim_keep > fim:
            resultado.append((float(fim), float(fim_keep)))
    return [(a, b) for a, b in resultado if b - a > 0.01]


def restaurar(keeps, inicio, fim, duracao=None):
    """Keeps atuais com o trecho devolvido (desfazer um corte já aplicado)."""
    partes = [(float(a), float(b)) for a, b in keeps]
    partes.append((float(inicio), float(fim)))
    partes.sort()
    resultado = []
    for a, b in partes:
        if duracao is not None:
            a, b = max(0.0, a), min(float(duracao), b)
        if b - a <= 0.01:
            continue
        if resultado and a <= resultado[-1][1] + 0.01:
            resultado[-1] = (resultado[-1][0], max(resultado[-1][1], b))
        else:
            resultado.append((a, b))
    return resultado


def segmentos_do_item(item, keeps, duracao):
    """Antes/depois em tempo de gravação e a janela que o clipe mostra."""
    inicio, fim = _num(item.get('inicio_fonte')), _num(item.get('fim_fonte'))
    if inicio is None or fim is None or fim <= inicio:
        raise ValueError(f"item {item.get('n')} sem trecho na gravação")
    if item.get('acao_padrao') == 'aplicar':
        # Já está aplicado: aprovar mantém o corte; desfazer devolve o trecho.
        antes = [(float(a), float(b)) for a, b in keeps]
        depois = restaurar(keeps, inicio, fim, duracao)
    else:
        antes = [(float(a), float(b)) for a, b in keeps]
        depois = aplicar_corte(keeps, inicio, fim)
    caixa = janela(inicio, fim, duracao)
    return interseccoes(antes, *caixa), interseccoes(depois, *caixa), caixa


def _codigo_video(codec):
    if 'nvenc' in str(codec):
        return ['-c:v', 'h264_nvenc', '-preset', 'p4', '-rc', 'vbr',
                '-cq', '28', '-b:v', '0', '-profile:v', 'high', '-pix_fmt', 'yuv420p']
    return ['-c:v', 'libx264', '-preset', 'fast', '-crf', '28', '-pix_fmt', 'yuv420p']


def _segundos(valor):
    return f'{max(0.0, float(valor)):.3f}'


def montar_comando_clipe(origem, antes, depois, destino, faixa, *, janela_exata=None,
                         codec=None, largura=LARGURA, altura=ALTURA, fps=FPS,
                         separador=SEPARADOR_S):
    """Monta o argv do FFmpeg de um clipe antes/depois (não executa nada).

    `antes` e `depois` são listas de (início, fim) no tempo da gravação. O clipe
    mostra os dois em sequência, com um respiro escuro entre eles quando os dois
    existem.
    """
    antes = [(float(a), float(b)) for a, b in antes if float(b) - float(a) > 0.01]
    depois = [(float(a), float(b)) for a, b in depois if float(b) - float(a) > 0.01]
    if not antes and not depois:
        raise ValueError('sem trecho para montar o clipe')
    codec = codec or encoding.pick_encoder()
    if janela_exata is None:
        todos = [ponto for par in (antes + depois) for ponto in par]
        janela_exata = (min(todos), max(todos))
    j0, j1 = float(janela_exata[0]), float(janela_exata[1])
    if j1 <= j0:
        raise ValueError('janela do clipe vazia')
    limite = j1 - j0
    usar_separador = bool(antes and depois and separador > 0)

    partes = []
    rotulos = []
    for indice, (a, b) in enumerate(antes + depois):
        inicio = min(max(0.0, a - j0), limite)
        fim = min(max(inicio + 0.01, b - j0), limite)
        if indice == len(antes) and usar_separador:
            # o separador entra na ordem do concat logo antes do primeiro "depois"
            partes.append(
                f'[2:v]trim=start=0:end={_segundos(separador)},setpts=PTS-STARTPTS,'
                f'scale={largura}:{altura}:force_original_aspect_ratio=decrease,'
                f'pad={largura}:{altura}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps}[vsep]'
            )
            partes.append(
                f'[3:a]atrim=start=0:end={_segundos(separador)},asetpts=PTS-STARTPTS[a_sep]'
            )
            rotulos.extend(['[vsep]', '[a_sep]'])
        partes.append(
            f'[0:v]trim=start={_segundos(inicio)}:end={_segundos(fim)},'
            f'setpts=PTS-STARTPTS,scale={largura}:{altura}:force_original_aspect_ratio=decrease,'
            f'pad={largura}:{altura}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps}[v{indice}]'
        )
        partes.append(
            f'[0:a]atrim=start={_segundos(inicio)}:end={_segundos(fim)},'
            f'asetpts=PTS-STARTPTS[a{indice}]'
        )
        rotulos.extend([f'[v{indice}]', f'[a{indice}]'])

    total = sum(b - a for a, b in antes) + sum(b - a for a, b in depois)
    if usar_separador:
        total += float(separador)
    partes.append(
        ''.join(rotulos) + f'concat=n={len(rotulos) // 2}:v=1:a=1[vc][ac]'
    )
    partes.append(f'[1:v]format=rgba,scale={largura}:-1[faixa]')
    partes.append('[vc][faixa]overlay=0:0:format=auto[vout]')

    comando = [
        media.binary('ffmpeg'), '-nostdin', '-y', '-v', 'error',
        '-ss', _segundos(j0), '-t', _segundos(limite), '-i', str(origem),
        '-loop', '1', '-framerate', str(fps), '-i', str(faixa),
    ]
    if usar_separador:
        comando += [
            '-f', 'lavfi', '-i',
            f'color=c=0x101014:s={largura}x{altura}:r={fps}:d={_segundos(separador)}',
            '-f', 'lavfi', '-i',
            f'anullsrc=r=48000:cl=stereo:d={_segundos(separador)}',
        ]
    comando += [
        '-filter_complex', ';'.join(partes),
        '-map', '[vout]', '-map', '[ac]',
        *_codigo_video(codec),
        '-c:a', 'aac', '-ar', '48000', '-b:a', '128k',
        '-movflags', '+faststart', '-t', _segundos(total),
        str(destino),
    ]
    return comando


def gerar_faixa(destino, texto, largura=LARGURA, altura=64):
    """PNG da faixa de título sobreposta no topo do clipe."""
    from PIL import Image, ImageDraw
    from video_editor.thumbs.draw import load_font

    imagem = Image.new('RGBA', (int(largura), int(altura)), (0, 0, 0, 0))
    desenho = ImageDraw.Draw(imagem)
    desenho.rectangle([0, 0, largura, altura], fill=(14, 14, 18, 232))
    desenho.rectangle([0, 0, 8, altura], fill=(198, 242, 78, 255))
    texto = str(texto or '')
    tamanho = 30
    fonte = load_font(tamanho, 'bold')
    while tamanho > 16 and desenho.textlength(texto, font=fonte) > largura - 40:
        tamanho -= 2
        fonte = load_font(tamanho, 'bold')
    if desenho.textlength(texto, font=fonte) > largura - 40:
        while texto and desenho.textlength(texto + '…', font=fonte) > largura - 40:
            texto = texto[:-1]
        texto += '…'
    desenho.text((22, max(8, (altura - tamanho) // 2 - 2)), texto,
                 fill=(244, 244, 245, 255), font=fonte)
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    imagem.save(destino)
    return destino


def executar(comando, *, codec, refazer=None):
    """Executa o FFmpeg; se o NVENC falhar, refaz com libx264."""
    resultado = subprocess.run(
        comando, capture_output=True, text=True, encoding='utf-8', errors='replace'
    )
    if resultado.returncode == 0:
        return comando
    if 'nvenc' in str(codec) and encoding.gpu_error(resultado):
        if refazer is None:
            raise RuntimeError(resultado.stderr[-4000:] or 'FFmpeg interrompido.')
        novo = refazer('libx264')
        resultado = subprocess.run(
            novo, capture_output=True, text=True, encoding='utf-8', errors='replace'
        )
        if resultado.returncode == 0:
            return novo
    raise RuntimeError(resultado.stderr[-4000:] or 'FFmpeg interrompido.')


def _relativo(caminho, base):
    try:
        return Path(os.path.relpath(str(caminho), str(base))).as_posix()
    except ValueError:
        return str(caminho)


def _extrair_quadro(video, tempo, destino):
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    comando = [
        media.binary('ffmpeg'), '-nostdin', '-y', '-v', 'error',
        '-ss', _segundos(tempo), '-i', str(video), '-frames:v', '1',
        '-vf', 'scale=640:-2', str(destino),
    ]
    try:
        subprocess.run(comando, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return destino if destino.is_file() else None


def _miniatura(item, dados, final, pasta, previa_dir):
    arquivo = (item.get('dados') or {}).get('arquivo')
    if arquivo and Path(str(arquivo)).is_file():
        origem = Path(str(arquivo))
        destino = Path(pasta) / f"{item['n']:04d}{origem.suffix.lower() or '.jpg'}"
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(origem, destino)
            return _relativo(destino, previa_dir)
        except OSError:
            return None
    if not final:
        return None
    inicio = _num(item.get('final_t'))
    if inicio is None:
        return None
    fim = _num(dados.get('fim')) or (inicio + 1.0)
    meio = (inicio + fim) / 2
    destino = Path(pasta) / f"{item['n']:04d}.jpg"
    achado = _extrair_quadro(final, meio, destino)
    return _relativo(achado, previa_dir) if achado else None


def preparar(item, *, origem, final, keeps, duracao, duracao_final=None,
             previa_dir, codec=None, log=print):
    """Renderiza o clipe (e a miniatura) de um item e devolve os caminhos relativos."""
    previa_dir = Path(previa_dir)
    clipes_dir = previa_dir / 'clipes'
    faixas_dir = previa_dir / 'faixas'
    miniaturas_dir = previa_dir / 'miniaturas'
    for pasta in (clipes_dir, faixas_dir, miniaturas_dir):
        pasta.mkdir(parents=True, exist_ok=True)
    codec = codec or encoding.pick_encoder()

    dados = item.get('dados') or {}
    tipo = item.get('tipo')
    if tipo in TIPOS_CAMADA:
        if not final:
            raise RuntimeError('o vídeo final não existe; não dá para mostrar a camada')
        inicio = _num(item.get('final_t'))
        if inicio is None:
            raise RuntimeError('camada sem tempo no vídeo final')
        fim = _num(dados.get('fim')) or (inicio + 3.0)
        limite = float(duracao_final or fim + CONTEXTO_S)
        caixa = janela(inicio, fim, limite)
        antes = [caixa]
        depois = []
        fonte = final
        mudanca = max(0.1, fim - inicio)
        titulo = f"#{item['n']} {tipo} ({mudanca:.1f} s) — trecho do final"
        janela_exata = caixa
    else:
        if not origem:
            raise RuntimeError('gravação original não encontrada')
        antes, depois, caixa = segmentos_do_item(item, keeps, duracao)
        fonte = origem
        inicio, fim = _num(item.get('inicio_fonte')), _num(item.get('fim_fonte'))
        mudanca = max(0.1, (fim or 0) - (inicio or 0))
        titulo = f"#{item['n']} {tipo} ({mudanca:.1f} s) — antes/depois"
        janela_exata = caixa

    faixa = gerar_faixa(faixas_dir / f"{item['n']:04d}.png", titulo)
    destino = clipes_dir / f"{item['n']:04d}-{tipo}.mp4"

    def comando(escolhido):
        return montar_comando_clipe(
            fonte, antes, depois, destino, faixa, janela_exata=janela_exata,
            codec=escolhido,
        )

    try:
        executar(comando(codec), codec=codec, refazer=comando)
    except Exception as erro:
        log(f"  clipe #{item['n']} ({tipo}): {erro}")
        raise
    miniatura = _miniatura(item, dados, final, miniaturas_dir, previa_dir)
    return dict(
        clipe=_relativo(destino, previa_dir),
        miniatura=miniatura,
    )
