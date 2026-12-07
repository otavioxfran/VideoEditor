"""Acabamento do vídeo final (gancho, cartão, desespelho e capítulos) por SPEC.

O comando é `python cli.py acabar SPEC.json`; a implementação fica em `core.py` e
as validações do SPEC em `spec.py`.
"""
from .core import AcabamentoError, executar_video, run
from .spec import DEFAULT_OUT, SpecError, load_spec

__all__ = [
    'AcabamentoError',
    'DEFAULT_OUT',
    'SpecError',
    'executar_video',
    'load_spec',
    'run',
]
