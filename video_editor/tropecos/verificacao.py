"""Verificação por ouvido: o corte só entra se não perde palavra da referência.

O transcritor é injetado (o padrão é o Whisper local), o que permite testar toda a
decisão com um transcritor falso e áudio sintético. Antes de decidir, cada tentativa
é transcrita duas vezes: a janela de saída inteira e a mesma janela sem o corte.
"""
import gc
import difflib

from video_editor.tropecos import audio
from video_editor.tropecos import deteccao

MULETAS = deteccao.MULETAS
# A limpeza v2 (a usada de verdade) aceita estes tipos só pela segurança de conteúdo:
# são palavras/sons sem conteúdo próprio, e a referência manda no resto.
TIPOS_SEGURANCA = {'palavra segurada', 'voz entre palavras'}
# Tipos que a própria transcrição literal denuncia como repetição: a prova do tropeço
# é a repetição em si; a verificação continua exigindo que nada se perca da referência.
TIPOS_REPETICAO = {'take repetido', 'recomeço', 'reformulação'}
CORTE_MIN = 0.08
CORTE_MAX = 1.5
CORTE_MAX_POR_TIPO = {'take repetido': 12.0, 'recomeço': 12.0, 'reformulação': 3.5}
MARGEM = 1.6


class TranscritorWhisper:
    """Adaptador do faster-whisper: `dispositivo=cuda` cai para CPU se não subir."""

    def __init__(self, modelo='large-v3-turbo', dispositivo='cuda', log=print):
        self.modelo = modelo
        self.dispositivo = dispositivo
        self.log = log
        self._cache = None

    def _carregar(self, dispositivo):
        from faster_whisper import WhisperModel
        compute = 'float16' if dispositivo == 'cuda' else 'int8'
        return WhisperModel(self.modelo, device=dispositivo, compute_type=compute,
                            local_files_only=True)

    def _modelo(self):
        if self._cache is None:
            if self.dispositivo == 'cuda':
                try:
                    self._cache = self._carregar('cuda')
                except Exception as erro:
                    self.log(f'CUDA indisponível ({erro}); usando CPU.')
                    self.dispositivo = 'cpu'
                    self._cache = self._carregar('cpu')
            else:
                self._cache = self._carregar('cpu')
        return self._cache

    def transcrever(self, fonte, prompt=None, vad=False):
        opcoes = dict(language='pt', word_timestamps=True, beam_size=5,
                      vad_filter=bool(vad), condition_on_previous_text=bool(vad))
        if vad:
            opcoes['vad_parameters'] = {'min_silence_duration_ms': 250}
        if prompt:
            opcoes['initial_prompt'] = prompt
        segmentos, _ = self._modelo().transcribe(fonte, **opcoes)
        return [dict(w=w.word.strip(), s=round(float(w.start), 3), e=round(float(w.end), 3),
                     p=round(float(w.probability), 3))
                for segmento in segmentos for w in (segmento.words or [])
                if deteccao.norm(w.word)]

    def fechar(self):
        self._cache = None
        gc.collect()


def faltando(referencia, ouvido):
    """Palavras da referência que a transcrição ouvida não tem (na ordem)."""
    matcher = difflib.SequenceMatcher(a=list(referencia), b=list(ouvido), autojunk=False)
    faltam = []
    for tag, a0, a1, _, _ in matcher.get_opcodes():
        if tag in ('delete', 'replace'):
            faltam += referencia[a0:a1]
    return faltam


def decidir(base, depois, referencia, extras_no_corte, tipo, texto):
    """Decisão pura: a referência manda; o corte não pode perder palavra.

    A transcrição normal limpa gagueiras, então o que ela já não ouvia não é conteúdo.
    Para os tipos que a transcrição literal denuncia, também é preciso prova de que o
    corte removeu um tropeço (palavra fora da referência ou som a menos), o que evita
    cortar uma palavra longa normal só porque o tempo literal veio esticado.
    """
    faltam_base = faltando(referencia, base)
    faltam_depois = faltando(referencia, depois)
    perdeu = [w for w in sorted(set(faltam_depois))
              if faltam_depois.count(w) > faltam_base.count(w)]
    if tipo in TIPOS_REPETICAO and perdeu:
        # Quando a referência também ouviu as duas tentativas, cortar a primeira some com
        # palavras dela; não é perda se a palavra está no trecho cortado e continua sendo
        # ouvida depois do corte (na tentativa que ficou).
        cortadas = {deteccao.norm(p) for p in str(texto).split()}
        perdeu = [w for w in perdeu if not (w in cortadas and w in depois)]
        # O transcritor costuma engolir a palavra que encosta na borda da janela; depois
        # do corte a janela muda e isso aparece como perda. Só vale para uma palavra de
        # borda que some uma vez, e o resto da referência tem que estar inteiro.
        if len(perdeu) == 1 and referencia and perdeu[0] in (referencia[0], referencia[-1]):
            if faltam_depois.count(perdeu[0]) - faltam_base.count(perdeu[0]) == 1:
                perdeu = []
    evidencia = sorted({e['norm'] for e in extras_no_corte if e.get('norm')})
    encurtou = len(depois) < len(base)
    muleta = tipo == 'muleta' and (deteccao.norm(texto) in MULETAS
                                   or any(e in MULETAS for e in evidencia))
    # Tipos denunciados pela transcrição literal exigem prova de que o corte removeu
    # mesmo um tropeço (palavra fora da referência ou som a menos). Os tipos da v2 são
    # palavra/som sem conteúdo e passam só pela checagem de perda.
    prova = bool(evidencia or encurtou or muleta or tipo in TIPOS_SEGURANCA
                 or tipo in TIPOS_REPETICAO)
    return dict(ok=not perdeu and prova, perdeu=perdeu, evidencia=evidencia,
                encurtou=encurtou, muleta=bool(muleta))


def _referencia_na_janela(referencia, pos, timeline):
    if not pos:
        return []
    inicio, fim = pos[0][0], pos[-1][1]
    return [norma for norma, s, e in referencia
            if s >= inicio + 0.25 and e <= fim - 0.25
            and deteccao.keep_de(timeline['keeps'], s, e) is not None]


def verificar(candidato, referencia, amostras, timeline, db, extras, transcritor,
              protected=(), conteudo=()):
    """Tenta cada corte do candidato e devolve o resultado da verificação ouvida."""
    if not candidato.get('cortes'):
        return dict(aceito=False, inicio=candidato.get('ini'), fim=candidato.get('fim'),
                    perdeu=[], evidencia=[], ouvido_antes='', ouvido_depois='',
                    motivo='sem corte seguro para propor')
    clip_base, pos = audio.janela(amostras, timeline, candidato['deteccao'][0],
                                  candidato['deteccao'][1], margem=MARGEM)
    ref_janela = _referencia_na_janela(referencia, pos, timeline)
    if not ref_janela:
        return dict(aceito=False, inicio=candidato.get('ini'), fim=candidato.get('fim'),
                    perdeu=[], evidencia=[], ouvido_antes='', ouvido_depois='',
                    motivo='sem palavra de referência na janela para conferir o corte')
    base = [deteccao.norm(w['w']) for w in transcritor.transcrever(clip_base)]
    melhor, tentativas = None, []
    for corte in candidato['cortes']:
        a = audio.neutro(db, corte[0], raio=0.04)
        b = audio.neutro(db, corte[1], raio=0.04)
        limite = CORTE_MAX_POR_TIPO.get(candidato['tipo'], CORTE_MAX)
        if not CORTE_MIN <= b - a <= limite:
            tentativas.append(dict(corte=[a, b], motivo='duração fora do limite'))
            continue
        if deteccao.keep_de(timeline['keeps'], a, b) is None:
            tentativas.append(dict(corte=[a, b], motivo='fora das partes mantidas'))
            continue
        if deteccao.protegido(protected, a, b):
            tentativas.append(dict(corte=[a, b], motivo='cairia em trecho protegido'))
            continue
        if candidato['tipo'] not in TIPOS_REPETICAO and deteccao.sobrepoe(conteudo, a, b):
            tentativas.append(dict(corte=[a, b], motivo='cairia em número ou porcentagem'))
            continue
        clip_corte, _ = audio.janela(amostras, timeline, candidato['deteccao'][0],
                                     candidato['deteccao'][1], corte=(a, b), margem=MARGEM)
        depois = [deteccao.norm(w['w']) for w in transcritor.transcrever(clip_corte)]
        no_corte = [e for e in extras
                    if e['s'] >= a - 0.08 and e['e'] <= b + 0.08]
        decisao = decidir(base, depois, ref_janela, no_corte, candidato['tipo'],
                          candidato['texto'])
        tentativa = dict(corte=[round(a, 3), round(b, 3)], **decisao,
                         ouvido_antes=' '.join(base), ouvido_depois=' '.join(depois))
        tentativas.append(tentativa)
        if decisao['ok'] and (melhor is None or (b - a) < (melhor['corte'][1] - melhor['corte'][0])):
            melhor = tentativa
    if melhor:
        return dict(aceito=True, inicio=melhor['corte'][0], fim=melhor['corte'][1],
                    perdeu=[], evidencia=melhor['evidencia'], encurtou=melhor['encurtou'],
                    ouvido_antes=melhor['ouvido_antes'], ouvido_depois=melhor['ouvido_depois'],
                    motivo='corte aceito pela verificação')
    perdeu = sorted({w for t in tentativas for w in t.get('perdeu', [])})
    motivos = [t.get('motivo') for t in tentativas if t.get('motivo')]
    if perdeu:
        motivo = 'perderia palavra da referência: ' + ', '.join(perdeu)
    elif motivos:
        motivo = '; '.join(dict.fromkeys(motivos))
    else:
        motivo = 'a verificação não ouviu tropeço no corte'
    primeira = tentativas[0] if tentativas else {}
    return dict(aceito=False, inicio=candidato.get('ini'), fim=candidato.get('fim'),
                perdeu=perdeu, evidencia=[], ouvido_antes=primeira.get('ouvido_antes', ''),
                ouvido_depois=primeira.get('ouvido_depois', ''), motivo=motivo,
                tentativas=[{k: t[k] for k in ('corte', 'motivo', 'perdeu', 'ouvido_depois')
                             if k in t} for t in tentativas])
