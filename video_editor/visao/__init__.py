"""Visão do criador: gestos e rosto para auditoria e sugestões de corte.

O sistema edita a fala; nada olhava o corpo. Um criador que para no meio da frase e
coça o nariz por dois segundos deixa no material um trecho que o corte certo remove
inteiro, e só a imagem mostra isso. Este pacote amostra a gravação, transforma a
detecção de rosto em ``sinais`` (``sinais.py``) e oferece um juiz opcional de quadros
(``juiz.py``). Nada é cortado automaticamente: os sinais viram sugestões em
``video_editor/tropecos/gestos.py``.
"""
