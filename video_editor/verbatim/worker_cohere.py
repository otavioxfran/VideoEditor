"""Worker do Cohere Transcribe 2: roda no mesmo venv separado do CrisperWhisper.

Mesmo contrato do worker do Crisper (`worker_cohere.py pedido.json saida.json`): recebe
`{wav, idioma, janelas?}` e devolve `{wav, modelo, idioma, palavras, texto}` com palavras
`{w, s, e, corte, evento}`. As janelas e a junção vêm de `worker.py`; o modelo é carregado
uma única vez por processo e reaproveitado entre janelas e arquivos.
"""
import argparse
import contextlib
import json
from pathlib import Path

try:  # executado como script pelo venv separado
    from .worker import _ler_wav, _normalizar_janelas, juntar_janelas
except ImportError:
    from worker import _ler_wav, _normalizar_janelas, juntar_janelas

MODELO_ID = 'CohereLabs/cohere-transcribe-2.0'
MODELO_NOME = 'cohere-transcribe-2.0'

_MODELOS = {}


@contextlib.contextmanager
def _inferencia():
    """`torch.inference_mode()` quando o torch está disponível (testes usam modelo falso)."""
    try:
        import torch
    except ImportError:
        yield
        return
    with torch.inference_mode():
        yield


def _carregar_modelo(nome=MODELO_ID):
    if nome not in _MODELOS:
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
        proc = AutoProcessor.from_pretrained(nome)
        model = AutoModelForSpeechSeq2Seq.from_pretrained(
            nome, device_map='cuda', torch_dtype=torch.float16, use_kernels=False)
        _MODELOS[nome] = (proc, model)
    return _MODELOS[nome]


def _amostras_float32(amostras, inicio, fim, taxa):
    import numpy as np
    a = max(0, int(round(inicio * taxa)))
    b = min(len(amostras), int(round(fim * taxa)))
    return np.asarray(amostras[a:b], dtype=np.float32) / 32768.0


def _palavras_cohere(resultado, deslocamento):
    palavras = []
    itens = resultado if isinstance(resultado, list) else [resultado]
    for item in itens or []:
        if not isinstance(item, dict):
            continue
        for chunk in item.get('chunks') or []:
            if not isinstance(chunk, dict):
                continue
            texto = str(chunk.get('text', '')).strip()
            if not texto:
                continue
            tempo = chunk.get('timestamp') or (0.0, 0.0)
            if isinstance(tempo, dict):
                bruto_inicio, bruto_fim = tempo.get('start', 0.0), tempo.get('end', 0.0)
            else:
                bruto_inicio = tempo[0] if len(tempo) > 0 else 0.0
                bruto_fim = tempo[1] if len(tempo) > 1 else bruto_inicio
            inicio = float(bruto_inicio) + deslocamento
            fim = float(bruto_fim) + deslocamento
            if fim < inicio:
                fim = inicio
            palavras.append(dict(w=texto, s=round(inicio, 3), e=round(fim, 3),
                                 corte=texto.endswith('-'),
                                 evento=texto.startswith('[') and texto.endswith(']')))
    return palavras


def processar_pedido(pedido, carregar_modelo=None):
    carregar_modelo = carregar_modelo or _carregar_modelo
    wav = Path(pedido['wav'])
    idioma = pedido.get('idioma') or 'pt'
    amostras, taxa = _ler_wav(wav)
    duracao = len(amostras) / taxa
    janelas = _normalizar_janelas(pedido.get('janelas'), duracao, amostras, taxa)
    proc, modelo = carregar_modelo(MODELO_ID)
    resultados = []
    with _inferencia():
        for inicio, fim in janelas:
            amostras_float32_16k = _amostras_float32(amostras, inicio, fim, taxa)
            inp = proc.apply_transcription_request(
                amostras_float32_16k, language=idioma, transcript_mode='verbatim'
            ).to(modelo.device, dtype=modelo.dtype)
            out = modelo.generate(**inp, return_alignment_logits=True)
            txt = proc.decode(out.sequences, skip_special_tokens=True)
            ts = proc.align_word_timestamps(
                txt, out.alignment_logits, inp['attention_mask'], language=idioma,
                audio_chunk_index=inp['audio_chunk_index'])
            resultados.append(dict(inicio=inicio, fim=fim,
                                   palavras=_palavras_cohere(ts, inicio)))
    palavras = juntar_janelas(resultados)
    return dict(wav=str(wav), modelo=MODELO_NOME, idioma=idioma, palavras=palavras,
                texto=' '.join(p['w'] for p in palavras))


def processar(pedido, carregar_modelo=None):
    """Um pedido (dict) ou uma lista de pedidos; o mesmo modelo atende todos."""
    if isinstance(pedido, list):
        return [processar_pedido(item, carregar_modelo) for item in pedido]
    return processar_pedido(pedido, carregar_modelo)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Transcrição com Cohere Transcribe 2 (worker).')
    parser.add_argument('pedido', help='JSON com wav, idioma e janelas opcionais')
    parser.add_argument('saida', help='JSON de saída com as palavras')
    args = parser.parse_args(argv)
    pedido = json.loads(Path(args.pedido).read_text(encoding='utf-8'))
    resultado = processar(pedido)
    Path(args.saida).write_text(json.dumps(resultado, ensure_ascii=False), encoding='utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
