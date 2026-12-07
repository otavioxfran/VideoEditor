"""`python cli.py acabar SPEC.json [--only NOME ...] [--out PASTA]`."""
from .core import run as run_acabamento


def run(spec_path, only=None, out=None):
    return run_acabamento(spec_path, only=only, out=out)
