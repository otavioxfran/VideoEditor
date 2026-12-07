"""Pacote de publicação: monta e valida o que colar no YouTube Studio.

Nada aqui envia arquivos para o YouTube nem usa a rede: o comando só organiza
vídeo, legenda, thumb, textos e um checklist, aplicando as regras públicas da
plataforma.
"""
from .core import montar, status

__all__ = ['montar', 'status']
