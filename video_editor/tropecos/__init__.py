"""Limpeza de tropeços de fala como comando (`cli.py tropecos`).

Planeja cortes de repetições, inícios cortados, muletas, voz sem palavra e palavras
esticadas; cada corte é verificado transcrevendo o áudio de saída antes e depois, e
só entra na edição se não perder nenhuma palavra da transcrição de referência.
"""
