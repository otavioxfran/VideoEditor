"""Juiz opcional de quadros: uma segunda opinião sobre uma pergunta visual.

O padrão é `nenhum`: o sistema nunca depende de um modelo de visão para decidir nada.
O backend `smolvlm` roda o `SmolVLM2-500M-Video-Instruct` num subprocesso do venv do
CrisperWhisper (que já tem torch e transformers) **somente** quando o modelo já está
no cache local do Hugging Face; sem o modelo, cai em `nenhum` e não baixa nada.

O subprocesso usa a mesma trava global de um modelo pesado por vez de
`video_editor/verbatim/__init__.py` (`_um_por_vez`), para nunca carregar dois modelos
grandes ao mesmo tempo nesta máquina.
"""
import json
import os
import subprocess
import tempfile
from pathlib import Path

from video_editor.settings import BASE_DIR

MODELO = 'HuggingFaceTB/SmolVLM2-500M-Video-Instruct'
VENV = BASE_DIR / '.venv-crisper' / 'Scripts' / 'python.exe'
TIMEOUT = 600.0
BACKENDS = ('nenhum', 'smolvlm')
MAX_QUADROS = 6

# Roda no venv separado; recebe o pedido e grava a resposta em JSON.
CODIGO = r'''
import json, sys
pedido = json.load(open(sys.argv[1], encoding='utf-8'))
from PIL import Image
import torch
from transformers import AutoProcessor, AutoModelForVision2Seq
processador = AutoProcessor.from_pretrained(pedido['modelo'])
modelo = AutoModelForVision2Seq.from_pretrained(
    pedido['modelo'], torch_dtype=torch.float16, device_map='auto')
imagens = [Image.open(caminho).convert('RGB') for caminho in pedido['quadros']]
conteudo = [{'type': 'image'} for _ in imagens]
conteudo.append({'type': 'text', 'text': pedido['pergunta']})
mensagens = [{'role': 'user', 'content': conteudo}]
texto = processador.apply_chat_template(mensagens, add_generation_prompt=True)
entrada = processador(text=texto, images=imagens, return_tensors='pt').to(modelo.device)
saida = modelo.generate(**entrada, max_new_tokens=120)
resposta = processador.batch_decode(
    saida[:, entrada['input_ids'].shape[1]:], skip_special_tokens=True)[0]
json.dump({'resposta': resposta.strip()}, open(sys.argv[2], 'w', encoding='utf-8'))
'''


def _hub():
    if os.getenv('HF_HUB_CACHE'):
        return Path(os.environ['HF_HUB_CACHE'])
    if os.getenv('HF_HOME'):
        return Path(os.environ['HF_HOME']) / 'hub'
    return Path.home() / '.cache' / 'huggingface' / 'hub'


def modelo_local():
    """O modelo já está no cache local do Hugging Face (sem baixar nada)."""
    alvo = ('models--' + MODELO.replace('/', '--')).lower()
    hub = _hub()
    try:
        pastas = [pasta for pasta in hub.iterdir() if pasta.name.lower() == alvo]
    except OSError:
        return False
    for pasta in pastas:
        try:
            if any((snapshot / 'config.json').is_file()
                   for snapshot in (pasta / 'snapshots').iterdir()):
                return True
        except OSError:
            continue
    return False


def escolher_backend(pedido='nenhum', disponivel=None, python=None):
    """Backend efetivo e o motivo da queda para `nenhum` (None quando o juiz roda)."""
    pedido = str(pedido or 'nenhum').lower()
    if pedido not in BACKENDS:
        raise ValueError(f'Backend do juiz inválido: {pedido}. Use {", ".join(BACKENDS)}.')
    if pedido == 'nenhum':
        return 'nenhum', 'juiz desligado'
    disponivel = modelo_local() if disponivel is None else bool(disponivel)
    if not disponivel:
        return 'nenhum', 'modelo não está no cache local do Hugging Face'
    python = Path(python or VENV)
    if not python.exists():
        return 'nenhum', f'ambiente do juiz não encontrado em {python}'
    return 'smolvlm', None


def _um_por_vez():
    from video_editor.verbatim import _um_por_vez as trava
    return trava()


def _rodar(quadros, pergunta):
    with _um_por_vez():
        with tempfile.TemporaryDirectory(prefix='juiz-visao-') as pasta:
            pedido = Path(pasta) / 'pedido.json'
            saida = Path(pasta) / 'saida.json'
            pedido.write_text(json.dumps(dict(modelo=MODELO, quadros=list(quadros),
                                              pergunta=str(pergunta)),
                                         ensure_ascii=False), encoding='utf-8')
            processo = subprocess.run([str(VENV), '-c', CODIGO, str(pedido), str(saida)],
                                      capture_output=True, text=True, encoding='utf-8',
                                      errors='replace', timeout=TIMEOUT)
            if processo.returncode or not saida.is_file():
                detalhe = (processo.stderr or processo.stdout or '').strip().splitlines()
                raise RuntimeError(' | '.join(detalhe[-3:]) if detalhe else 'sem mensagem')
            return json.loads(saida.read_text(encoding='utf-8')).get('resposta', '')


def _sim(resposta):
    primeira = str(resposta or '').strip().lower().lstrip('"\'')
    primeira = primeira.split()[0].strip('.,:;!?') if primeira else ''
    return primeira in ('sim', 'yes', 'true', 'certo', 'correto')


def julgar(quadros, pergunta, backend='nenhum', log=None):
    """{"ok": bool, "motivo": str}: a segunda opinião nunca decide um corte sozinha."""
    escolhido, motivo = escolher_backend(backend)
    if escolhido == 'nenhum':
        if log and str(backend or 'nenhum').lower() != 'nenhum':
            log(f'  juiz: {motivo}; seguindo sem juiz')
        return dict(ok=False, motivo=motivo, backend='nenhum')
    caminhos = [str(Path(quadro)) for quadro in (quadros or ())
                if Path(quadro).is_file()][:MAX_QUADROS]
    if not caminhos:
        return dict(ok=False, motivo='nenhum quadro para o juiz analisar', backend=escolhido)
    try:
        resposta = _rodar(caminhos, pergunta)
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as erro:
        return dict(ok=False, motivo=f'juiz indisponível ({erro})', backend=escolhido)
    return dict(ok=_sim(resposta), motivo=str(resposta)[:300], backend=escolhido)
