"""Produção de ponta a ponta: do bruto ao final, retomável."""
from .spec import (
    ETAPAS,
    ProducaoSpec,
    SpecError,
    VideoProducao,
    assinatura_spec,
    load_spec,
)

__all__ = [
    'ETAPAS',
    'ProducaoSpec',
    'SpecError',
    'VideoProducao',
    'assinatura_spec',
    'load_spec',
]
