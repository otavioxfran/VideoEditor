"""Worker do CrisperWhisper: roda no venv separado, sem o pacote `video_editor` no path.

Recebe um pedido em JSON (`wav`, `modelo`, `idioma`, `modo`, `janelas` opcional) e devolve
outro JSON com as palavras literais. `modo` é `verbatim` (padrão) ou `intended`. O modelo é
carregado uma vez por processo; várias janelas e vários arquivos na mesma chamada reaproveitam
esse modelo.

Áudio longo é fatiado em janelas de ~30 s com ~2 s de sobreposição, cortando num ponto de
silêncio quando existe. Na sobreposição, cada palavra fica na janela em que está mais longe
da borda.
"""
import argparse
import array
import json
import sys
import tempfile
import wave
from pathlib import Path

JANELA = 30.0
SOBREPOSICAO = 2.0
PASSO_SILENCIO = 0.06
FOLGA_SILENCIO = 1.5
MIN_JANELA = 0.6  # fração da janela que precisa permanecer antes de um corte em silêncio

_MODELOS = {}


def _ler_wav(caminho):
    """Amostras mono em `array('h')` e taxa. Mixa canais e converte para mono se preciso."""
    with wave.open(str(caminho), 'rb') as wav:
        canais, largura, taxa = wav.getnchannels(), wav.getsampwidth(), wav.getframerate()
        bruto = wav.readframes(wav.getnframes())
    if largura != 2:
        raise ValueError(f'Esperava WAV PCM de 16 bits, veio {largura * 8} bits.')
    amostras = array.array('h')
    amostras.frombytes(bruto)
    if sys.byteorder == 'big':
        amostras.byteswap()
    if canais > 1:
        mono = array.array('h', [0]) * (len(amostras) // canais)
        for i in range(len(mono)):
            mono[i] = int(sum(amostras[i * canais + c] for c in range(canais)) / canais)
        amostras = mono
    return amostras, taxa


def _escrever_wav(caminho, amostras, taxa, inicio, fim):
    a = max(0, int(round(inicio * taxa)))
    b = min(len(amostras), int(round(fim * taxa)))
    trecho = amostras[a:b]
    if sys.byteorder == 'big':
        trecho = array.array('h', trecho)
        trecho.byteswap()
    with wave.open(str(caminho), 'wb') as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(taxa)
        wav.writeframes(trecho.tobytes())


def _energia_media(amostras, inicio, fim):
    trecho = amostras[max(0, inicio):max(0, fim)]
    if not trecho:
        return 0.0
    return sum(abs(x) for x in trecho) / len(trecho)


def _melhor_corte(amostras, taxa, alvo, minimo, maximo):
    """Ponto mais silencioso perto de `alvo`, dentro de [minimo, maximo]."""
    if maximo <= minimo:
        return alvo
    passo = max(1, int(PASSO_SILENCIO * taxa))
    duracao_medida = max(passo, int(PASSO_SILENCIO * taxa))
    melhor, melhor_pos = None, alvo
    pos = int(minimo * taxa)
    limite = int(maximo * taxa)
    while pos < limite:
        energia = _energia_media(amostras, pos, min(len(amostras), pos + duracao_medida))
        if melhor is None or energia < melhor:
            melhor, melhor_pos = energia, pos / taxa
        pos += passo
    return melhor_pos


def planejar_janelas(amostras, taxa, janela=JANELA, sobreposicao=SOBREPOSICAO):
    """Janelas (inicio, fim) em segundos, ~`janela` s, cortando em silêncio quando dá."""
    duracao = len(amostras) / taxa
    if duracao <= janela + sobreposicao:
        return [(0.0, duracao)]
    saida = []
    inicio = 0.0
    while inicio < duracao - 0.05:
        alvo = inicio + janela
        if alvo >= duracao - sobreposicao / 2:
            saida.append((inicio, duracao))
            break
        minimo = max(inicio + janela * MIN_JANELA, alvo - FOLGA_SILENCIO)
        maximo = min(duracao, alvo + FOLGA_SILENCIO)
        fim = _melhor_corte(amostras, taxa, alvo, minimo, maximo)
        fim = max(fim, minimo)
        saida.append((inicio, fim))
        proximo = fim - sobreposicao
        if proximo <= inicio + 0.05:
            proximo = fim - 0.5
        inicio = proximo
    return saida


def _normalizar_janelas(janelas, duracao, amostras, taxa):
    if not janelas:
        return planejar_janelas(amostras, taxa)
    saida = []
    for item in janelas:
        if isinstance(item, dict):
            a, b = float(item['inicio']), float(item['fim'])
        else:
            a, b = float(item[0]), float(item[1])
        a, b = max(0.0, a), min(duracao, b)
        if b > a:
            saida.append((a, b))
    return saida or planejar_janelas(amostras, taxa)


def _palavras(resultado, deslocamento):
    palavras = []
    for item in getattr(resultado, 'words', None) or []:
        texto = str(getattr(item, 'word', getattr(item, 'text', ''))).strip()
        if not texto:
            continue
        bruto_inicio = float(getattr(item, 'start', 0.0))
        inicio = bruto_inicio + deslocamento
        fim = float(getattr(item, 'end', bruto_inicio)) + deslocamento
        if fim < inicio:
            fim = inicio
        palavras.append(dict(w=texto, s=round(inicio, 3), e=round(fim, 3),
                             corte=texto.endswith('-'),
                             evento=texto.startswith('[') and texto.endswith(']')))
    return palavras


def _chave(texto):
    return ''.join(c for c in texto.lower() if c.isalnum())


def _mesma_palavra(a, b):
    na, nb = _chave(a['w']), _chave(b['w'])
    if na == nb:
        return True
    if not na or not nb:
        return False
    menor = min(len(na), len(nb))
    return menor >= 3 and (na.startswith(nb) or nb.startswith(na))


def _sobrepoem(a, b, folga=0.12):
    return a['s'] < b['e'] + folga and b['s'] < a['e'] + folga


def juntar_janelas(janelas):
    """Une palavras de janelas com sobreposição, sem duplicar: fica a mais longe da borda."""
    candidatos = []
    for indice, janela in enumerate(janelas):
        inicio, fim = float(janela['inicio']), float(janela['fim'])
        for palavra in janela.get('palavras') or []:
            margem = min(palavra['s'] - inicio, fim - palavra['e'])
            candidatos.append((dict(palavra), indice, margem))
    candidatos.sort(key=lambda item: (item[0]['s'], -item[2]))
    saida = []
    for palavra, indice, margem in candidatos:
        duplicata = None
        for posicao in range(len(saida) - 1, max(-1, len(saida) - 8), -1):
            anterior, janela_anterior, _ = saida[posicao]
            if janela_anterior == indice:
                continue  # repetição real dentro da mesma janela não é duplicata
            if anterior['s'] > palavra['e'] + 0.25:
                continue
            if _sobrepoem(anterior, palavra) and _mesma_palavra(anterior, palavra):
                duplicata = posicao
                break
        if duplicata is None:
            saida.append((palavra, indice, margem))
        elif margem > saida[duplicata][2]:
            saida[duplicata] = (palavra, indice, margem)
    saida.sort(key=lambda item: item[0]['s'])
    return [item[0] for item in saida]


def _carregar_modelo(nome):
    if nome not in _MODELOS:
        from crisperwhisper import CrisperWhisperModel
        _MODELOS[nome] = CrisperWhisperModel(nome)
    return _MODELOS[nome]


def processar_pedido(pedido, carregar_modelo=None):
    carregar_modelo = carregar_modelo or _carregar_modelo
    wav = Path(pedido['wav'])
    modelo_nome = pedido.get('modelo') or 'turbo'
    idioma = pedido.get('idioma') or 'pt'
    modo = pedido.get('modo') or 'verbatim'
    if modo not in ('verbatim', 'intended'):
        raise ValueError(f'Modo do CrisperWhisper inválido: {modo}. Use verbatim ou intended.')
    amostras, taxa = _ler_wav(wav)
    duracao = len(amostras) / taxa
    janelas = _normalizar_janelas(pedido.get('janelas'), duracao, amostras, taxa)
    modelo = carregar_modelo(modelo_nome)
    resultados = []
    with tempfile.TemporaryDirectory(prefix='verbatim-janela-') as temporario:
        for indice, (inicio, fim) in enumerate(janelas):
            pedaco = Path(temporario) / f'janela-{indice:03d}.wav'
            _escrever_wav(pedaco, amostras, taxa, inicio, fim)
            resultado = modelo.transcribe(str(pedaco), language=idioma, word_timestamps=True,
                                          mode=modo)
            resultados.append(dict(inicio=inicio, fim=fim, palavras=_palavras(resultado, inicio)))
    palavras = juntar_janelas(resultados)
    return dict(wav=str(wav), modelo=modelo_nome, idioma=idioma, modo=modo, palavras=palavras,
                texto=' '.join(p['w'] for p in palavras))


def processar(pedido, carregar_modelo=None):
    """Um pedido (dict) ou uma lista de pedidos; o mesmo modelo atende todos."""
    if isinstance(pedido, list):
        return [processar_pedido(item, carregar_modelo) for item in pedido]
    return processar_pedido(pedido, carregar_modelo)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Transcrição literal com CrisperWhisper (worker).')
    parser.add_argument('pedido', help='JSON com wav, modelo, idioma e janelas opcionais')
    parser.add_argument('saida', help='JSON de saída com as palavras')
    args = parser.parse_args(argv)
    pedido = json.loads(Path(args.pedido).read_text(encoding='utf-8'))
    resultado = processar(pedido)
    Path(args.saida).write_text(json.dumps(resultado, ensure_ascii=False), encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
