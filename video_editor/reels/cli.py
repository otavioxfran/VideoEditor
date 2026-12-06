"""`python cli.py reels SPEC.json [--only R01 R02] [--out PASTA]`."""
import sys
from pathlib import Path

from .render import render_all
from .spec import SpecError, load_spec


def run(spec_path, only=None, out=None):
    try:
        spec = load_spec(spec_path)
        reels = spec.select(only)
    except SpecError as exc:
        print(f'Erro: {exc}', file=sys.stderr)
        return 2

    destino = Path(out).expanduser() if out else None
    try:
        out_dir, resultados = render_all(spec, reels, destino)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f'Erro: {exc}', file=sys.stderr)
        return 1

    total = sum(item['duration'] for item in resultados)
    print(f'{len(resultados)} reel(s), {total:.1f}s no total, em {out_dir}')
    return 0
