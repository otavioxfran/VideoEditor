"""`python cli.py produzir SPEC.json [opções]`."""
from .core import executar as executar_producao


def run(spec_path, only=None, out=None, ate=None, refazer=None,
        sem_tropecos=False, jobs_dir=None):
    return executar_producao(
        spec_path, only=only, out=out, ate=ate, refazer=refazer,
        sem_tropecos=sem_tropecos, jobs_dir=jobs_dir,
    )
