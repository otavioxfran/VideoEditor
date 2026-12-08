"""Gestos + fala: sugere cortes onde um gesto acompanha uma frase sem fim.

Entram os trechos com sinal de `video_editor.visao.sinais` (tempos da gravação), as
palavras da gravação e a timeline da edição. Uma sugestão só nasce quando um gesto de
pelo menos 0,6 s em cena câmera coincide com uma frase que não termina com pontuação e
é seguida de pausa longa (≥ 1 s) ou de um recomeço. O corte vai do início da frase sem
fim ao fim do gesto e nunca encosta na primeira palavra da frase seguinte.

Nada é cortado nem aplicado: o arquivo `jobs/<id>/editorial/gestos.json` alimenta a
prévia única (VE-T26). A junção é uma função pura sobre dicionários
(`juntar`), testável sem mídia.
"""
from video_editor import storage
from video_editor.timeline import build_timeline, digest, source_to_output
from video_editor.tropecos.deteccao import norm
from video_editor.visao import sinais

ARQUIVO = 'editorial/gestos.json'

MIN_GESTO = sinais.MIN_GESTO  # s: gesto mínimo para entrar numa sugestão
PAUSA_FRASE = .35     # s: pausa que separa duas frases mesmo sem pontuação
PAUSA_SEM_FIM = 1.0   # s: pausa depois da frase que denuncia o fim travado
ESPERA_GESTO = 2.5    # s: o gesto pode começar um pouco depois do fim da frase
MARGEM_FIM = .06      # s: folga antes da primeira palavra da frase seguinte
RECOMECO_PALAVRAS = 3  # palavras iniciais iguais que configuram recomeço
FIM_PONTUADO = '.!?…'


def palavras_de(dado):
    """Palavras da gravação ([{w,s,e}] ou [{text,start,end}]) em ordem, normalizadas."""
    if isinstance(dado, dict):
        bruto = dado.get('palavras') or []
        if not bruto:
            bruto = [palavra for segmento in dado.get('segments') or []
                     for palavra in segmento.get('words') or []]
    else:
        bruto = dado or []
    palavras = []
    for item in bruto:
        texto = str(item.get('w', item.get('text', ''))).strip()
        inicio = item.get('s', item.get('start'))
        fim = item.get('e', item.get('end'))
        if inicio is None or fim is None or not texto:
            continue
        if item.get('evento') or (texto.startswith('[') and texto.endswith(']')):
            continue  # ruído marcado pelo transcritor literal não é fala
        palavras.append(dict(texto=texto, inicio=float(inicio), fim=float(fim),
                             corte=bool(item.get('corte'))))
    return sorted(palavras, key=lambda palavra: (palavra['inicio'], palavra['fim']))


def _fim_pontuado(palavra):
    return str(palavra['texto']).rstrip()[-1:] in FIM_PONTUADO or palavra['corte']


def frases(palavras):
    """Frases da gravação: pontuação final ou pausa de pelo menos 0,35 s."""
    grupos, atual = [], []
    for i, palavra in enumerate(palavras):
        atual.append(i)
        proxima = palavras[i + 1] if i + 1 < len(palavras) else None
        pausa = proxima['inicio'] - palavra['fim'] if proxima else None
        if _fim_pontuado(palavra) or (pausa is not None and pausa >= PAUSA_FRASE):
            grupos.append(atual)
            atual = []
    if atual:
        grupos.append(atual)
    return [dict(inicio=palavras[grupo[0]]['inicio'], fim=palavras[grupo[-1]]['fim'],
                 texto=' '.join(palavras[k]['texto'] for k in grupo),
                 primeiro=grupo[0], ultimo=grupo[-1],
                 terminada=_fim_pontuado(palavras[grupo[-1]]))
            for grupo in grupos if grupo]


def _recomeco(palavras, frase, proxima):
    """A frase seguinte repete o começo da anterior: ele parou e recomeçou."""
    comeco = [norm(palavras[k]['texto']) for k in range(frase['primeiro'], frase['ultimo'] + 1)]
    seguinte = [norm(palavras[k]['texto']) for k in range(proxima['primeiro'],
                                                          proxima['ultimo'] + 1)]
    comum = 0
    while (comum < min(len(comeco), len(seguinte)) and comeco[comum]
           and comeco[comum] == seguinte[comum]):
        comum += 1
    return comum >= RECOMECO_PALAVRAS


def _sem_fim(palavras, grupos, indice):
    """Condição que fecha uma frase sem pontuação, ou None quando ela está completa."""
    frase = grupos[indice]
    if frase['terminada']:
        return None
    proxima = grupos[indice + 1] if indice + 1 < len(grupos) else None
    if proxima is None:
        return 'fim da gravação'
    pausa = proxima['inicio'] - frase['fim']
    if pausa >= PAUSA_SEM_FIM:
        return f'pausa de {pausa:.1f} s'
    if _recomeco(palavras, frase, proxima):
        return 'recomeço'
    return None


def _toca(frase, gesto, proxima):
    """O gesto cai na frase ou logo depois dela, antes da palavra seguinte."""
    inicio, fim = float(gesto['inicio']), float(gesto['fim'])
    if inicio > frase['fim'] + ESPERA_GESTO or fim < frase['inicio']:
        return False
    return proxima is None or inicio < float(proxima['inicio'])


def _keep_de(keeps, inicio):
    return next((keep for keep in keeps
                 if float(keep['source_start']) <= inicio < float(keep['source_end'])), None)


def juntar(trechos, palavras, timeline=None):
    """Sugestões `{inicio, fim, sinais, frase, motivo}` em tempos da gravação."""
    keeps = timeline['keeps'] if timeline else None
    gestos = [gesto for gesto in trechos or ()
              if float(gesto.get('duracao') or 0) >= MIN_GESTO
              and bool(gesto.get('camera', True))]
    if not gestos or not palavras:
        return []
    grupos = frases(palavras)
    sugestoes, usados = [], set()
    for indice, frase in enumerate(grupos):
        condicao = _sem_fim(palavras, grupos, indice)
        if condicao is None:
            continue
        proxima = palavras[frase['ultimo'] + 1] if frase['ultimo'] + 1 < len(palavras) else None
        ligados = [(posicao, gesto) for posicao, gesto in enumerate(gestos)
                   if posicao not in usados and _toca(frase, gesto, proxima)]
        if not ligados:
            continue
        inicio = float(frase['inicio'])
        fim = max([float(frase['fim'])] + [float(gesto['fim']) for _, gesto in ligados])
        if proxima is not None:
            fim = min(fim, float(proxima['inicio']) - MARGEM_FIM)
        keep = _keep_de(keeps, inicio) if keeps else None
        if keeps and keep is None:
            continue
        if keep is not None:
            fim = min(fim, float(keep['source_end']))
        if fim - inicio < MIN_GESTO:
            continue
        usados.update(posicao for posicao, _ in ligados)
        tipos = sorted({gesto['tipo'] for _, gesto in ligados})
        sugestao = dict(
            inicio=round(inicio, 3), fim=round(fim, 3),
            sinais=tipos, frase=frase['texto'],
            motivo=(f'Frase sem fim ({condicao}) com gesto de '
                    f'{max(float(g["duracao"]) for _, g in ligados):.1f} s '
                    f'({", ".join(tipos)}): o corte tira a frase travada e o gesto.'))
        if timeline:
            sugestao['final_inicio'] = round(source_to_output(timeline, sugestao['inicio']), 2)
            sugestao['final_fim'] = round(source_to_output(timeline, sugestao['fim']), 2)
        sugestoes.append(sugestao)
    return sorted(sugestoes, key=lambda item: item['inicio'])


def _palavras_da_gravacao(jobs, job_id):
    """Palavras da gravação: a transcrição literal primeiro, a referência depois."""
    for relativo in ('editorial/verbatim.json', 'transcript.json'):
        try:
            dado = jobs.read(job_id, relativo)
        except (OSError, ValueError):
            continue
        palavras = palavras_de(dado)
        if palavras:
            return relativo, palavras
    return None, []


def sugerir(jobs, job_id, backend='yunet', refazer=False, log=print):
    """Calcula os sinais visuais e grava `editorial/gestos.json`; nunca aplica corte."""
    job = jobs.info(job_id)
    fonte = job['source']['path']
    duracao = float(job['media']['duration'])
    edit = jobs.read(job_id, 'edit.json')
    timeline = build_timeline(duracao, edit.get('cuts') or [], job['media'].get('fps'))
    valor = sinais.analisar(fonte, digest(job['source']),
                            cache_path=jobs.path(job_id, sinais.CACHE_PATH),
                            backend=backend, refazer=refazer, log=log)
    relativo, palavras = _palavras_da_gravacao(jobs, job_id)
    sugestoes = (juntar(valor.get('trechos') or [], palavras, timeline)
                 if valor.get('state') == 'ok' else [])
    plano = dict(
        schema=1, job_id=job_id, revisao=edit.get('revision'),
        backend=valor.get('backend'), estado=valor.get('state'),
        motivo=valor.get('reason') or valor.get('fallback'),
        fonte_palavras=relativo, criado_em=storage.now(), sugestoes=sugestoes,
        resumo=dict(trechos=len(valor.get('trechos') or []), sinais=sinais.resumo(valor),
                    sugestoes=len(sugestoes),
                    segundos=round(sum(item['fim'] - item['inicio'] for item in sugestoes), 2)))
    jobs.write(job_id, ARQUIVO, plano)
    return plano


def caminho(jobs, job_id):
    return jobs.path(job_id, ARQUIVO)


def _mmss(segundos):
    total = round(max(0.0, float(segundos)) * 10) / 10
    minutos, resto = divmod(total, 60)
    return f'{int(minutos)}:{resto:04.1f}'


def texto_resumo(plano):
    resumo = plano['resumo']
    if plano.get('estado') != 'ok':
        return (f"Visão indisponível ({plano.get('motivo') or 'sem motivo'}): "
                f"nenhuma sugestão de gesto.")
    linhas = [f"Visão ({plano.get('backend')}): {resumo['trechos']} trecho(s) com sinal, "
              f"{resumo['sugestoes']} sugestão(ões) de corte (nada aplicado)."]
    for item in plano['sugestoes']:
        linhas.append(
            f"- {_mmss(item['inicio'])}–{_mmss(item['fim'])} "
            f"({item['fim'] - item['inicio']:.1f} s) [{', '.join(item['sinais'])}] "
            f"\"{item['frase'][:90]}\"")
    return '\n'.join(linhas)
