"""Decisão editorial por frase: roteiro para humano/IA e validação da decisão.

Dois caminhos chegam ao mesmo `editorial/montagem-decisao.json`: o roteiro gerado
por `preparar` (lido por uma pessoa ou por uma IA) e o prompt de `decidir_ia`
respondido pelo OpenCode. A decisão é sempre validada contra as frases antes de
ser gravada; falha do OpenCode nunca vira decisão inventada.
"""
import json
import re
from pathlib import Path

from video_editor import storage
from video_editor.editorial import opencode_cli
from video_editor.montagem import alertas as alertas_mod
from video_editor.montagem import frases as frases_mod

VERBATIM = 'editorial/verbatim.json'
ROTEIRO = 'editorial/montagem-roteiro.md'
DECISAO = 'editorial/montagem-decisao.json'
FONTES = ('claude', 'deepseek', 'manual')
TIPOS_PAUSA = ('piada', 'respiro')

REGRAS = (
    '1. Quando a mesma ideia foi dita mais de uma vez (take repetido), fica a última '
    'tentativa completa; as anteriores saem. Se a última está pior (cortada no meio, '
    'gaguejada), fica a melhor completa.',
    '2. Falso começo (a pessoa começa uma ideia, abandona no meio e recomeça): sai o '
    'pedaço abandonado, fica a frase inteira.',
    '3. Frase cortada no meio e não retomada: sai se não fizer falta ao sentido.',
    '4. Muleta isolada ("é…", "hã", "tipo assim" sem função) sai; "né?" de fim de '
    'frase fica (é o jeito de falar).',
    '5. Piada, tangente e xingamento ficam — são do autor. Só sai se for take '
    'repetido da própria piada.',
    '6. Comentário de bastidor ("pô, ficou bom", "vou gravar de novo", "cadê o…") sai.',
    '7. Nunca cortar informação do mapa mental que só foi dita uma vez.',
    '8. Palavra que não existe ou não faz sentido ("Praze", "Ponseguiu") colada numa hesitação, pigarro ou pausa é quase sempre tropeço: a frase foi abandonada e retomada depois. Confira o contexto antes de manter.',
)

FORMATO_JSON = '''{
  "versao": 1,
  "fonte": "claude|deepseek|manual",
  "cortar": [
    {"frase": 12, "motivo": "take repetido (fica a 14)"},
    {"frase": 13, "de": 1, "ate": 5, "motivo": "falso começo"}
  ],
  "pausas": [{"depois_da_frase": 20, "tipo": "piada"}],
  "notas": "texto livre"
}'''


class MontagemErro(ValueError):
    """Erro de montagem com mensagem em português para o usuário."""


class DecisaoInvalida(MontagemErro):
    pass


class RoteiroErro(MontagemErro):
    pass


def palavras_do_job(jobs, job_id):
    """Lê as palavras de `editorial/verbatim.json`; erro claro se não existir."""
    caminho = jobs.path(job_id, VERBATIM)
    if not caminho.is_file():
        raise RoteiroErro(
            'Transcrição literal não encontrada em editorial/verbatim.json; '
            'gere o CrisperWhisper do job antes de montar pelo roteiro.'
        )
    try:
        dado = jobs.read(job_id, VERBATIM)
    except (OSError, ValueError) as erro:
        raise RoteiroErro(f'Não foi possível ler editorial/verbatim.json: {erro}') from erro
    palavras = dado.get('palavras') if isinstance(dado, dict) else None
    if not isinstance(palavras, list) or not palavras:
        raise RoteiroErro('editorial/verbatim.json não tem palavras de fala.')
    return palavras


def _mmss(segundos):
    total = round(max(0.0, float(segundos)) * 10) / 10
    minutos, resto = divmod(total, 60)
    return f'{int(minutos)}:{resto:04.1f}'


def _texto_do_mapa(mapa):
    if mapa is None:
        return ''
    if isinstance(mapa, Path):
        if not mapa.is_file():
            raise RoteiroErro(f'Arquivo do mapa mental não encontrado: {mapa}')
        return mapa.read_text(encoding='utf-8')
    texto = str(mapa)
    if '\n' not in texto and len(texto) < 260:
        caminho = Path(texto)
        if caminho.is_file():
            return caminho.read_text(encoding='utf-8')
    return texto


def montar_roteiro(palavras, lista_frases, mapa_texto='', alertas=None):
    """Texto do roteiro (cabeçalho, regras, mapa, candidatos e frases numeradas)."""
    if alertas is None:
        alertas = alertas_mod.calcular(palavras, lista_frases)
    linhas = [
        '# Montagem por roteiro',
        '',
        'Leia a transcrição literal inteira e decida o que fica e o que sai.',
        'Toda frase que NÃO estiver em `cortar` fica. Em `cortar`, `frase` é o número',
        'entre colchetes; `de` e `ate` são índices de palavra DENTRO da frase (1-based,',
        'inclusivos) e servem para cortar só um pedaço (falso começo). `pausas` usa',
        '`piada` (pausa longa de 0,70 s antes da frase seguinte) ou `respiro` (0,45 s).',
        'Os alertas automáticos (⚠) sob algumas frases apontam pausas longas, retomadas, divergências entre transcrições, baixa confiança ou palavras que somem na versão pretendida; use-os junto com a regra 8 antes de manter uma frase.',
        '',
        '## Regras para decidir',
        '',
        *[f'- {regra}' for regra in REGRAS],
        '',
        '## Formato da decisão (responda somente com um JSON válido, sem texto fora dele)',
        '',
        '```json',
        FORMATO_JSON,
        '```',
        '',
        '## Mapa mental',
        '',
    ]
    mapa_limpo = str(mapa_texto or '').strip()
    linhas.append(mapa_limpo if mapa_limpo else '(nenhum mapa mental foi passado)')
    linhas.extend(['', '## Grupos de takes repetidos (candidatos)', ''])
    grupos = frases_mod.candidatos_take(lista_frases)
    por_id = {f['id']: f for f in lista_frases}
    if grupos:
        for grupo in grupos:
            texto = por_id[grupo[0]]['texto'] if grupo[0] in por_id else ''
            linhas.append(f"- Frases {', '.join(str(i) for i in grupo)}: \"{texto}\"")
    else:
        linhas.append('(nenhum take repetido detectado automaticamente)')
    linhas.extend(['', '## Frases', ''])
    for frase in lista_frases:
        marcas = []
        if frase.get('cortada'):
            marcas.append('(cortada)')
        if frase.get('eventos'):
            marcas.append('[evento]')
        sufixo = (' ' + ' '.join(marcas)) if marcas else ''
        linhas.append(
            f"[{frase['id']}] {_mmss(frase['s'])}–{_mmss(frase['e'])}  "
            f"{frase['texto']}{sufixo}"
        )
        do_frase = alertas.get(frase['id'])
        if do_frase is None:
            do_frase = alertas.get(str(frase['id']))
        for alerta in do_frase or ():
            texto_alerta = alerta.get('texto') if isinstance(alerta, dict) else str(alerta)
            if texto_alerta:
                linhas.append(f'   ⚠ {texto_alerta}')
        if frases_mod.tem_repeticao_interna(frase, palavras):
            numeradas = []
            for numero, indice in enumerate(frase.get('palavras', []), 1):
                texto = str(palavras[indice].get('w', '')).strip()
                numeradas.append(f"{frase['id']}.{numero} {texto}")
            linhas.append('    ' + ' '.join(numeradas))
    linhas.append('')
    return '\n'.join(linhas)


def preparar(jobs, job_id, mapa=None, log=print, alertas=None):
    """Escreve `editorial/montagem-roteiro.md` e devolve o texto do roteiro."""
    palavras = palavras_do_job(jobs, job_id)
    lista_frases = frases_mod.frases(palavras)
    if alertas is None:
        alertas, _fontes = alertas_mod.calcular_do_job(jobs, job_id, palavras, lista_frases)
    texto = montar_roteiro(palavras, lista_frases, _texto_do_mapa(mapa), alertas=alertas)
    caminho = jobs.path(job_id, ROTEIRO)
    storage.write_text(caminho, texto)
    log(f'Roteiro escrito em {caminho} ({len(lista_frases)} frases).')
    log(alertas_mod.resumo(alertas))
    return texto


def validar_decisao(decisao, lista_frases):
    """Valida a decisão contra as frases; levanta `DecisaoInvalida` se algo não existe."""
    if not isinstance(decisao, dict):
        raise DecisaoInvalida('A decisão precisa ser um objeto JSON.')
    if decisao.get('versao') != 1:
        raise DecisaoInvalida('A decisão precisa ter "versao": 1.')
    if decisao.get('fonte') not in FONTES:
        raise DecisaoInvalida(
            'A decisão precisa ter "fonte" igual a claude, deepseek ou manual.'
        )
    por_id = {f['id']: f for f in lista_frases}
    cortar = decisao.get('cortar', [])
    if not isinstance(cortar, list):
        raise DecisaoInvalida('"cortar" precisa ser uma lista.')
    for item in cortar:
        if not isinstance(item, dict):
            raise DecisaoInvalida('Cada item de "cortar" precisa ser um objeto.')
        fid = item.get('frase')
        if isinstance(fid, bool) or not isinstance(fid, int) or fid not in por_id:
            raise DecisaoInvalida(f'Frase {fid} inexistente no roteiro.')
        if 'motivo' in item and not isinstance(item.get('motivo'), str):
            raise DecisaoInvalida(f'O motivo da frase {fid} precisa ser texto.')
        tem_de = 'de' in item and item.get('de') is not None
        tem_ate = 'ate' in item and item.get('ate') is not None
        if tem_de != tem_ate:
            raise DecisaoInvalida(
                f'Na frase {fid}, "de" e "ate" precisam aparecer juntos.'
            )
        if tem_de:
            de, ate = item.get('de'), item.get('ate')
            total = len(por_id[fid].get('palavras', []))
            if (isinstance(de, bool) or isinstance(ate, bool)
                    or not isinstance(de, int) or not isinstance(ate, int)):
                raise DecisaoInvalida(
                    f'Na frase {fid}, "de" e "ate" precisam ser números inteiros.'
                )
            if de < 1 or ate < 1:
                raise DecisaoInvalida(
                    f'Na frase {fid}, "de" e "ate" começam em 1.'
                )
            if de > ate:
                raise DecisaoInvalida(
                    f'Na frase {fid}, "de" ({de}) é maior que "ate" ({ate}).'
                )
            if ate > total:
                raise DecisaoInvalida(
                    f'Na frase {fid}, "ate" ({ate}) está fora da frase '
                    f'(ela tem {total} palavras).'
                )
    pausas = decisao.get('pausas', [])
    if not isinstance(pausas, list):
        raise DecisaoInvalida('"pausas" precisa ser uma lista.')
    vistos = set()
    for item in pausas:
        if not isinstance(item, dict):
            raise DecisaoInvalida('Cada item de "pausas" precisa ser um objeto.')
        fid = item.get('depois_da_frase')
        if isinstance(fid, bool) or not isinstance(fid, int) or fid not in por_id:
            raise DecisaoInvalida(f'Frase {fid} inexistente nas pausas.')
        if item.get('tipo') not in TIPOS_PAUSA:
            raise DecisaoInvalida(
                f'A pausa depois da frase {fid} precisa ser "piada" ou "respiro".'
            )
        if fid in vistos:
            raise DecisaoInvalida(f'Há mais de uma pausa para a frase {fid}.')
        vistos.add(fid)
    if 'notas' in decisao and not isinstance(decisao.get('notas'), str):
        raise DecisaoInvalida('"notas" precisa ser texto.')
    return decisao


def extrair_json(texto):
    """Converte a resposta do OpenCode em JSON; aceita cerca ```json``` e texto ao redor."""
    if not isinstance(texto, str) or not texto.strip():
        raise RoteiroErro(
            'O OpenCode não devolveu texto para a decisão; nenhuma decisão foi gravada.'
        )
    bruto = texto.strip()
    cerca = re.search(r'```(?:json)?[ \t]*\r?\n?(.*?)```', bruto, re.IGNORECASE | re.DOTALL)
    candidatos = []
    if cerca:
        candidatos.append(cerca.group(1).strip())
    candidatos.append(bruto)
    inicio, fim = bruto.find('{'), bruto.rfind('}')
    if inicio != -1 and fim > inicio:
        candidatos.append(bruto[inicio:fim + 1])
    for candidato in candidatos:
        try:
            return json.loads(candidato)
        except (ValueError, TypeError):
            continue
    raise RoteiroErro(
        'A resposta do OpenCode não é um JSON válido; nenhuma decisão foi gravada.'
    )


def _fonte_do_modelo(modelo):
    nome = str(modelo or '').lower()
    if 'claude' in nome:
        return 'claude'
    if 'deepseek' in nome:
        return 'deepseek'
    return 'manual'


def decidir_ia(jobs, job_id, mapa=None, modelo=None, timeout=None,
               executor=None, log=print, alertas=None):
    """Pede a decisão só em JSON ao OpenCode, valida e grava a decisão."""
    palavras = palavras_do_job(jobs, job_id)
    lista_frases = frases_mod.frases(palavras)
    if alertas is None:
        alertas, _fontes = alertas_mod.calcular_do_job(jobs, job_id, palavras, lista_frases)
    prompt = montar_roteiro(palavras, lista_frases, _texto_do_mapa(mapa),
                            alertas=alertas)
    modelo = modelo or opencode_cli.MODELO_PADRAO
    limite = opencode_cli.TIMEOUT_PADRAO if timeout is None else timeout
    try:
        resposta = opencode_cli.gerar(prompt, modelo=modelo, timeout=limite,
                                      executor=executor)
    except Exception as erro:
        raise RoteiroErro(
            f'Não foi possível obter a decisão pelo OpenCode: {erro}'
        ) from erro
    decisao = extrair_json(resposta)
    if not isinstance(decisao, dict):
        raise DecisaoInvalida('A resposta do OpenCode não trouxe um objeto de decisão.')
    if 'fonte' not in decisao:
        decisao['fonte'] = _fonte_do_modelo(modelo)
    else:
        decisao['fonte'] = str(decisao['fonte']).strip().lower()
    validar_decisao(decisao, lista_frases)
    jobs.write(job_id, DECISAO, decisao)
    caminho = jobs.path(job_id, DECISAO)
    log(f'Decisão gravada em {caminho}.')
    return decisao
