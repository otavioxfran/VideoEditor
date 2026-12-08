"""Markdown report: one file, alarms first, everything with a final timestamp to jump to."""
from video_editor.auditoria import triagem


def ts(t):
    t = max(float(t), 0.0)
    m, s = divmod(t, 60)
    return f'{int(m)}:{s:04.1f}'


def _tabela(cabecalho, linhas):
    if not linhas:
        return '_Nada encontrado._\n'
    out = ['| ' + ' | '.join(cabecalho) + ' |', '|' + '---|' * len(cabecalho)]
    for linha in linhas:
        out.append('| ' + ' | '.join(str(c).replace('|', '/').replace('\n', ' ') for c in linha) + ' |')
    return '\n'.join(out) + '\n'


def _pulado(dados, chave):
    motivo = dados.get('pulado', {}).get(chave)
    return f'_Não rodou: {motivo}._\n' if motivo else None


def _com_triagem(itens, cabecalho, linha):
    """Itens a revisar primeiro; os descartados numa tabela recolhida, com o motivo."""
    if not itens:
        return '_Nada encontrado._\n'
    revisar = [x for x in itens if x.get('status') != triagem.DESCARTADO]
    descartados = [x for x in itens if x.get('status') == triagem.DESCARTADO]
    partes = []
    if revisar:
        partes.append(_tabela(cabecalho, [linha(x) for x in revisar]))
    else:
        partes.append('_Nada a revisar._\n')
    if descartados:
        partes.append(f'<details><summary>Descartados pela triagem ({len(descartados)})</summary>\n')
        partes.append(_tabela(cabecalho + ['Motivo'],
                              [linha(x) + [x.get('motivo', '')] for x in descartados]))
        partes.append('</details>\n')
    return '\n'.join(partes)


def montar(d):
    r = d['resolvido']
    visuais = d.get('alarmes_visuais') or []
    emendas = [e for e in d.get('emendas') or [] if e['problemas']]
    trop = d.get('tropecos') or []
    frases = d.get('frases_repetidas') or []
    sobras = d.get('fragmentos') or []
    sons = d.get('sons_sem_palavra') or []
    inteiro = d.get('sons_sem_palavra_inteiro') or []
    nums = d.get('numeros') or []
    espelho = d.get('espelhado') or []
    removida = d.get('fala_removida') or []
    ef = d.get('efeitos') or {}
    ef_alertas = ef.get('alertas') or []
    gestos = d.get('gestos') or []
    L = [f"# Auditoria — {r['nome']}", '']
    L += [f"- Vídeo: `{r['video']}` ({ts(r['duracao'])})",
          f"- Job: `{r['job_id']}` · export `{r['export_id'] or '—'}` (revisão {r['revisao']})",
          f"- Gancho na frente do export: {r['offset']:.2f} s (todos os tempos abaixo são do FINAL)",
          f"- Transcrição da fala: {d.get('transcritor') or 'não rodou'}",
          f"- Gerado em {d['gerado_em']} em {d['segundos']:.0f} s"]
    for a in r['avisos']:
        L.append(f'- **Aviso:** {a}')
    L += ['', 'Só relatório: nada foi cortado nem corrigido. Checagem de fatos na web e risco jurídico/plataforma '
          'continuam manuais.', '']
    L += ['## Resumo', '',
          'A revisar = confirmados + incertos (os confirmados vêm primeiro em cada seção). '
          'Os descartados ficam recolhidos no fim de cada seção, com o motivo.', '',
          _tabela(['Item', 'A revisar', 'Descartados'],
                  [[r['item'], r['a_revisar'], r['descartados']] for r in triagem.resumo(d)]),
          '', f"Efeitos especiais (alertas): {len(ef_alertas) if d.get('efeitos') and not ef.get('sem_plano') else '—'}", '']

    L += ['## 1. Alarmes visuais', '']
    L.append(_pulado(d, 'frames') or _com_triagem(visuais, ['Final', 'Tipo', 'Duração', 'Detalhe'],
             lambda a: [ts(a['t']), a['tipo'], f"{a['dur']:.2f} s" if a.get('dur') else '', a.get('detalhe', '')]))

    L += ['## 2. Emendas que cortam som ou ficam apertadas', '',
          'Pausa mantida antes/depois de cada corte, medida na energia do áudio original. '
          '"Atropelada" = menos de 0,12 s somando os dois lados; "buraco" = mais de 0,75 s.', '']
    L.append(_pulado(d, 'emendas') or _com_triagem(emendas, ['Final', 'Problema', 'Pausa antes', 'Pausa depois', 'Removido', 'Fonte'],
             lambda e: [ts(e['t']), ', '.join(e['problemas']), f"{e['pausa_antes']:.2f}", f"{e['pausa_depois']:.2f}",
                        f"{e['removido']:.1f} s", f"{e['fonte'][0]}–{e['fonte'][1]}"]))

    L += ['## 3. Repetições e sobras na fala final', '',
          f"Do áudio do FINAL transcrito de novo com {d.get('transcritor') or 'o transcritor local'}. "
          'Conferir ouvindo: o transcritor às vezes inventa.', '']
    pul = _pulado(d, 'fala')
    if pul:
        L.append(pul)
    else:
        L += ['### Frases repetidas', '']
        L.append(_com_triagem(frases, ['1ª vez', '2ª vez', 'Palavras', 'Trecho repetido', 'Continua'],
                 lambda f: [ts(f['t']), ts(f['t2']), f['palavras'], f['texto'], f['contexto']]))
        L += ['### Sobras de frase', '']
        L.append(_com_triagem(sobras, ['Final', 'Frase', 'Por quê', 'Emenda perto', 'Frase seguinte'],
                 lambda s: [ts(s['t']), s['texto'], s['motivo'], ts(s['emenda']) if s['emenda'] is not None else '',
                            s['contexto']]))
        L += ['### Tropeços de palavra', '']
        L.append(_com_triagem(trop, ['Final', 'Tipo', 'Texto', 'Contexto'],
                 lambda x: [ts(x['t']), x['tipo'], x['texto'], x['contexto']]))
        if sons:
            L += ['### Som sem palavra perto de emenda', '',
                  'Voz no áudio sem palavra transcrita, a menos de 1 s de uma emenda (meia palavra que sobrou?).', '']
            L.append(_com_triagem(sons, ['Final', 'Duração', 'Emenda'],
                     lambda s: [ts(s['t']), f"{s['dur']:.2f} s", ts(s['emenda'])]))
        L += ['### Voz sem palavra (vídeo inteiro)', '',
              'Trechos com energia de voz e nenhuma palavra transcrita em qualquer ponto do final '
              '(≥ 0,6 s), ordenados por duração. Até 30 linhas.', '']
        L.append(_com_triagem(inteiro, ['Final', 'Duração'],
                 lambda s: [ts(s['t']), f"{s['dur']:.2f} s"]))

    L += ['## 4. Números falados diferente do card', '',
          'Número que entra na tela (OCR) e número falado perto, parecidos mas diferentes.', '']
    L.append(_pulado(d, 'numeros') or _com_triagem(nums, ['Tela', 'Texto na tela', 'Fala', 'Falado'],
             lambda n: [ts(n['t']), n['tela'], ts(n['t_fala']), n['fala']]))

    L += ['## 5. Texto espelhado com a webcam em tela cheia', '',
          'Segundos em que o quadro, virado na horizontal, lê palavras reais que o quadro normal não tem.', '']
    L.append(_pulado(d, 'espelho') or _com_triagem(espelho, ['De', 'Até', 'Texto lido no espelho'],
             lambda g: [ts(g['t']), ts(g['fim'] + 1), ' / '.join(g['textos'][:8])]))

    L += ['## 6. Fala removida (≥ 1 s)', '',
          'Trechos com fala que a edição cortou, para rever se alguma piada boa ficou de fora. '
          'Texto da transcrição de referência; o tempo é onde o corte fica no final.', '']
    L.append(_pulado(d, 'removida') or _com_triagem(removida, ['Final', 'Duração', 'Fonte', 'Fala cortada'],
             lambda x: [ts(x['t']), f"{x['dur']:.1f} s", f"{x['fonte'][0]}–{x['fonte'][1]}", x['texto']]))
    L += ['## 7. Efeitos sonoros', '']
    pul_ef = _pulado(d, 'efeitos')
    if pul_ef:
        L.append(pul_ef)
    elif not d.get('efeitos') or ef.get('sem_plano'):
        L.append('_Sem plano de imagens (`<nome>-imagens.json`) para auditar._\n')
    else:
        L.append(
            f"- Efeitos especiais no plano: {ef.get('especiais', 0)} (teto {ef.get('teto', 4)}); "
            f"whooshes: {ef.get('whooshes', 0)}."
        )
        for alerta in ef_alertas:
            L.append(f"- **Alerta:** {alerta['mensagem']}")
        L.append('')
        L.append(_tabela(
            ['Final', 'Tipo', 'Alvo', 'Medido', 'Situação'],
            [
                [
                    ts(item['inicio']),
                    item['tipo'],
                    f"{item['alvo_db']:.1f} dB",
                    f"{item['medido_db']:.1f} dB" if item.get('medido_db') is not None else '—',
                    'ALERTA: volume alto' if item.get('alerta_volume') else (
                        'ok (sobre fala)' if item.get('sobre_fala') else 'ok'
                    ),
                ]
                for item in (ef.get('itens') or [])
            ],
        ))

    L += ['## 8. Gestos', '',
          'Sinais de rosto e gesto medidos na gravação a 4 qps e trazidos para o tempo do FINAL. '
          'Gesto fora de cena câmera ou mais curto que o mínimo fica recolhido no fim da seção.', '']
    pul = _pulado(d, 'gestos')
    if pul:
        L.append(pul)
    else:
        descartados = sum(1 for g in gestos if g.get('status') == triagem.DESCARTADO)
        L.append(f'_{len(gestos)} trecho(s) com sinal; {len(gestos) - descartados} a revisar, '
                 f'{descartados} descartado(s)._\n')
        L.append(_com_triagem(gestos, ['Final', 'Tipo', 'Duração', 'Detalhe'],
                 lambda g: [ts(g['t']), g['tipo'], f"{g['dur']:.2f} s", g.get('detalhe', '')]))
    return '\n'.join(L).rstrip() + '\n'
