"""Relatório `<out>/<nome>-producao.md`, em português do Brasil."""
from pathlib import Path

from .spec import ETAPAS

_ROTULOS = {
    'processar': 'processar (job + edição automática)',
    'tropecos': 'tropecos (limpeza de fala)',
    'exportar': 'exportar',
    'acabar': 'acabar (gancho, cartão, legendas)',
    'imagens': 'imagens',
    'auditar': 'auditar',
    'thumbs': 'thumbs',
}


def _mmss(segundos):
    total = round(max(0.0, float(segundos)) * 10) / 10
    minutos, resto = divmod(total, 60)
    return f'{int(minutos)}:{resto:04.1f}'


def _status(registro):
    status = (registro or {}).get('status')
    if status == 'ok':
        return 'ok'
    if status == 'pulado':
        return 'pulado'
    if status == 'pendente':
        return 'pendente'
    if status == 'erro':
        return 'erro'
    return 'não rodou'


def _tempo(registro):
    valor = (registro or {}).get('duracao_s')
    if valor is None or (registro or {}).get('status') not in (
        'ok', 'pulado', 'pendente', 'erro',
    ):
        return '—'
    return f'{float(valor):.1f} s'


def _tabela(cabecalho, linhas):
    saida = ['| ' + ' | '.join(cabecalho) + ' |', '|' + '---|' * len(cabecalho)]
    for linha in linhas:
        saida.append('| ' + ' | '.join(str(item) for item in linha) + ' |')
    return saida


def _loudness(resultado):
    for chave in ('loudness_lufs', 'lufs', 'loudness'):
        valor = (resultado or {}).get(chave)
        if isinstance(valor, (int, float)):
            return f'{float(valor):.1f} LUFS'
    return None


def _contagens(estado):
    registro = (estado.get('etapas') or {}).get('auditar') or {}
    return (
        (registro.get('resultado') or {}).get('contagens')
        or (registro.get('artefatos') or {}).get('contagens')
        or {}
    )


def montar(nome, estado):
    etapas = estado.get('etapas') or {}
    acabado = etapas.get('acabar') or {}
    resultado = acabado.get('resultado') or {}
    artefatos = acabado.get('artefatos') or {}
    job = estado.get('job') or '—'
    revisao = estado.get('revisao')
    linhas = [f'# Produção — {nome}', '']
    linhas.append(f'- Job: `{job}` · revisão `{revisao if revisao is not None else "—"}`')
    if artefatos.get('final'):
        linhas.append(f'- Vídeo final: `{artefatos["final"]}`')
    linhas.append('- Nada foi publicado: sem YouTube e sem ReelFarm.')
    linhas.append('')

    linhas += ['## Etapas', '']
    linhas += _tabela(
        ['Etapa', 'Status', 'Tempo'],
        [
            [_ROTULOS.get(chave, chave), _status(etapas.get(chave)),
             _tempo(etapas.get(chave))]
            for chave in ETAPAS
        ],
    )
    for chave in ETAPAS:
        erro = (etapas.get(chave) or {}).get('erro')
        if erro:
            linhas.append('')
            linhas.append(f'- **{_ROTULOS.get(chave, chave)} falhou:** {erro}')
    linhas.append('')

    linhas += ['## Resultado', '']
    if resultado.get('duracao_s'):
        duracao = float(resultado['duracao_s'])
        linhas.append(f'- Duração final: {_mmss(duracao)} ({duracao:.1f} s)')
    else:
        linhas.append('- Duração final: não medida (o acabamento não concluiu)')
    loudness = _loudness(resultado)
    if loudness:
        linhas.append(f'- Loudness: {loudness}')
    if artefatos.get('srt'):
        linhas.append(f'- Legendas: `{artefatos["srt"]}`')
    if artefatos.get('capitulos'):
        linhas.append(f'- Capítulos: `{artefatos["capitulos"]}`')
    imagens_reg = etapas.get('imagens') or {}
    imagens_res = imagens_reg.get('resultado') or {}
    imagens_art = imagens_reg.get('artefatos') or {}
    if imagens_art.get('plano'):
        linhas.append(f'- Imagens: `{imagens_art["plano"]}`')
    auditar = etapas.get('auditar') or {}
    relatorio = (auditar.get('artefatos') or {}).get('relatorio')
    if relatorio:
        linhas.append(f'- Auditoria: `{relatorio}`')
    thumbs = (etapas.get('thumbs') or {}).get('artefatos') or {}
    if thumbs.get('pasta'):
        linhas.append(f'- Thumbs: `{thumbs["pasta"]}`')
    linhas.append('')

    zoom = ((etapas.get('exportar') or {}).get('resultado') or {}).get('zoom_enfase') or {}
    if zoom.get('habilitado'):
        linhas += ['## Zoom de ênfase', '']
        momentos = zoom.get('momentos') or []
        if momentos:
            linhas.append(f'{len(momentos)} zoom(s) entraram no vídeo:')
            linhas.append('')
            linhas += _tabela(
                ['Tempo', 'Motivo'],
                [[_mmss(item.get('inicio', 0)), item.get('motivo') or '—']
                 for item in momentos],
            )
        else:
            linhas.append('_Ligado no SPEC, mas nenhum momento forte foi encontrado._')
        linhas.append('')

    imagens_lista = imagens_res.get('imagens') or []
    if imagens_lista or imagens_res.get('biblioteca_expandida') or imagens_reg.get('status') == 'pendente' or imagens_reg.get('motivo') == 'nenhuma imagem':
        linhas += ['## Imagens', '']
        if imagens_lista:
            linhas += _tabela(
                ['Tempo', 'Termo', 'Arquivo', 'Licença / Crédito'],
                [
                    [
                        f"{_mmss(item['inicio'])}–{_mmss(item['fim'])}",
                        item.get('termo') or '—',
                        Path(item['arquivo']).name if item.get('arquivo') else '—',
                        item.get('credito') or item.get('licenca') or '—',
                    ]
                    for item in imagens_lista
                ],
            )
        elif imagens_reg.get('status') == 'pendente':
            linhas.append('_Pendente: aguardando aprovação das imagens no painel._')
        else:
            linhas.append('_Nenhuma imagem aplicada._')
        efeitos_lista = imagens_res.get('efeitos') or []
        efeitos_fora = imagens_res.get('efeitos_fora') or []
        if efeitos_lista:
            linhas += ['', '### Efeitos sonoros', '']
            linhas += _tabela(
                ['Tempo', 'Tipo', 'Volume', 'Camada'],
                [
                    [
                        item.get('tempo') or _mmss(item.get('inicio', 0.0)),
                        item.get('tipo') or '—',
                        (
                            f"{float(item['volume_db']):.1f} dB"
                            if item.get('volume_db') is not None
                            else '—'
                        ),
                        (item.get('termo') or '—')
                        + (' (sobre fala)' if item.get('sobre_fala') else ''),
                    ]
                    for item in efeitos_lista
                ],
            )
        if efeitos_fora:
            linhas += ['', '### Camadas sem som (orçamento)', '']
            for item in efeitos_fora:
                tempo = item.get('tempo') or _mmss(item.get('inicio', 0.0))
                termo = item.get('termo') or 'camada'
                efeito = item.get('efeito_sugerido') or 'efeito'
                motivo = item.get('motivo') or 'fora do orçamento'
                linhas.append(f'- {tempo} · {termo} ({efeito}): {motivo}')
        if imagens_res.get('biblioteca_expandida'):
            linhas.append('')
            linhas.append(
                '- **Aviso:** `imagens_biblioteca_web` baixou imagem(ns) nova(s) na '
                'biblioteca — lembre-se de conferir e incluir o crédito na descrição.'
            )
        linhas.append('')

    textos_lista = imagens_res.get('textos') or []
    if textos_lista:
        linhas += ['## Textos animados', '']
        linhas += _tabela(
            ['Tempo', 'Texto', 'Motivo'],
            [
                [
                    (
                        f"{_mmss(item['inicio'])}–{_mmss(item['fim'])}"
                        if 'inicio' in item and 'fim' in item
                        else (item.get('tempo') or '—')
                    ),
                    item.get('texto') or '—',
                    item.get('motivo') or '—',
                ]
                for item in textos_lista
            ],
        )
        linhas.append('')

    linhas += ['## Alertas da auditoria', '']
    contagens = _contagens(estado)
    if contagens:
        linhas += _tabela(['Tipo', 'Qtd'], [[tipo, valor] for tipo, valor in contagens.items()])
    else:
        linhas.append('_Sem contagens: a auditoria não concluiu._')
    linhas.append('')

    linhas += ['## Falta você', '']
    if imagens_reg.get('status') == 'pendente':
        linhas.append(f'- Aprovar imagens no painel (job {job}).')
    if imagens_res.get('biblioteca_expandida'):
        linhas.append(
            '- Conferir e incluir o crédito das imagens baixadas pelo '
            '`imagens_biblioteca_web` na descrição do vídeo.'
        )
    if relatorio:
        linhas.append(
            f'- Revisar os alertas da auditoria em `{relatorio}` e decidir o que corrigir.'
        )
    else:
        linhas.append('- Rodar a auditoria e revisar os alertas antes de publicar.')
    if thumbs.get('pasta'):
        linhas.append(
            f'- Escolher a thumb em `{thumbs["pasta"]}` (as notas ficam em `notas.json`).'
        )
    else:
        linhas.append('- Escolher a thumb do vídeo.')
    if (etapas.get('tropecos') or {}).get('status') == 'pulado':
        linhas.append(
            '- Rodar os tropeços (`python cli.py tropecos <job> --aplicar`) se quiser '
            'limpar a fala antes de exportar de novo.'
        )
    linhas.append(
        '- Aprovar a publicação. Este comando não publica: nada foi enviado ao YouTube '
        'nem ao ReelFarm.'
    )
    return '\n'.join(linhas).rstrip() + '\n'


def escrever_relatorio(nome, estado, out):
    destino = Path(out) / f'{nome}-producao.md'
    destino.write_text(montar(nome, estado), encoding='utf-8')
    return destino
