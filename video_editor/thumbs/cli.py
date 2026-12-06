"""`python cli.py thumbs frames|render`."""
import sys

from . import frames, render
from .spec import SpecError, load_spec


def run_frames(video, out=None, fps=2.0, mirror=False, n=24):
    try:
        resultado = frames.run_frames(video, out=out, fps=fps, mirror=mirror, n=n)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f'Erro: {exc}', file=sys.stderr)
        return 1
    print(
        f'{resultado["total"]} quadro(s) com rosto; '
        f'{len(resultado["melhores"])} melhor(es) em {resultado["out"]}'
    )
    print(f'Folha: {resultado["folha"]}')
    print(f'Notas: {resultado["notas"]}')
    return 0


def run_render(spec_path, out=None):
    try:
        spec = load_spec(spec_path)
        resultado = render.render_spec(spec, out_dir=out)
    except (SpecError, OSError, RuntimeError, ValueError) as exc:
        print(f'Erro: {exc}', file=sys.stderr)
        return 1
    for aviso in resultado['warnings']:
        print(f'Aviso: {aviso}', file=sys.stderr)
    print(f'{len(resultado["resultados"])} thumb(s) em {resultado["out"]}')
    print(f'Folha: {resultado["folha"]}')
    return 0
