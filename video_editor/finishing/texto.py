"""Texto animado (palavra-chave grande em tela, estilo Dark Internet Essay)."""
import hashlib
import json
import math
import os
import re
import shutil
import unicodedata
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from video_editor.finishing import library
from video_editor.settings import BASE_DIR
from video_editor.timeline import output_to_source, project_interval

W, H = 1920, 1080
MIN_DURACAO = 1.2
MAX_DURACAO = 2.0
ENTRADA_S = 0.15
SAIDA_S = 0.15
ESCALA_INICIAL = 0.85
MAX_POR_MINUTO_PADRAO = 1.0
DISTANCIA_IMAGEM_S = 10.0
MIN_REPETICOES_TEMA = 3
COOLDOWN_MESMO_TERMO_S = 120.0
FACE_HEIGHT_MIN = 0.18
EYE_RATIO = 0.4

CONFIG_LOCAL_PATH = BASE_DIR / 'config' / 'finishing_texto.local.json'

FONT_CANDIDATES = (
    'C:/Windows/Fonts/ariblk.ttf',
    'C:/Windows/Fonts/impact.ttf',
    'C:/Windows/Fonts/segoeuib.ttf',
    'C:/Windows/Fonts/arialbd.ttf',
)

FONT_ALIASES = {
    'arial black': 'C:/Windows/Fonts/ariblk.ttf',
    'arial-black': 'C:/Windows/Fonts/ariblk.ttf',
    'ariblk': 'C:/Windows/Fonts/ariblk.ttf',
    'impact': 'C:/Windows/Fonts/impact.ttf',
    'segoe ui bold': 'C:/Windows/Fonts/segoeuib.ttf',
    'arial bold': 'C:/Windows/Fonts/arialbd.ttf',
}

PALAVROES_PADRAO = frozenset({
    'caralho', 'porra', 'merda', 'foda', 'fodase', 'foda-se', 'fudido', 'fodido',
    'puta', 'putaria', 'cuzao', 'bosta', 'desgraca', 'cacete', 'pqp', 'vtnc',
    'arrombado', 'arrombada', 'babaca', 'otario', 'otaria', 'escroto', 'escrota',
    'sacanagem',
})

_UNIDADES = {
    'zero': 0, 'um': 1, 'uma': 1, 'dois': 2, 'duas': 2, 'tres': 3,
    'quatro': 4, 'cinco': 5, 'seis': 6, 'sete': 7, 'oito': 8, 'nove': 9,
}
_ESPECIAIS = {
    'dez': 10, 'onze': 11, 'doze': 12, 'treze': 13, 'catorze': 14, 'quatorze': 14,
    'quinze': 15, 'dezesseis': 16, 'dezessete': 17, 'dezoito': 18, 'dezenove': 19,
}
_DEZENAS = {
    'vinte': 20, 'trinta': 30, 'quarenta': 40, 'cinquenta': 50,
    'sessenta': 60, 'setenta': 70, 'oitenta': 80, 'noventa': 90,
}
_CENTENAS = {
    'cem': 100, 'cento': 100, 'duzentos': 200, 'duzentas': 200,
    'trezentos': 300, 'trezentas': 300, 'quatrocentos': 400, 'quatrocentas': 400,
    'quinhentos': 500, 'quinhentas': 500, 'seiscentos': 600, 'seiscentas': 600,
    'setecentos': 700, 'setecentas': 700, 'oitocentos': 800, 'oitocentas': 800,
    'novecentos': 900, 'novecentas': 900,
}
_ESCALAS_NUM = {
    'mil': 'mil',
    'milhao': 'milhão', 'milhoes': 'milhões',
    'bilhao': 'bilhão', 'bilhoes': 'bilhões',
    'trilhao': 'trilhão', 'trilhoes': 'trilhões',
}
_MOEDAS_PRE = ('r$', 'us$', '$', '€', '£')
_MOEDAS_POS = frozenset({'real', 'reais', 'dolar', 'dolares', 'euro', 'euros', 'libra', 'libras'})
_UNIDADES_MEDIDA = frozenset({
    'paises', 'pessoas', 'usuarios', 'clientes', 'vezes', 'anos', 'meses', 'dias',
    'horas', 'minutos', 'segundos', 'km', 'quilometros', 'metros', 'quilos', 'kg',
    'toneladas', 'litros', 'dolares', 'reais', 'euros', 'libras', 'vinculos',
    'funcionarios', 'empresas', 'vagas', 'pontos', 'graus', 'vez',
})
_NAO_UNIDADE = frozenset({
    'e', 'ou', 'mas', 'que', 'com', 'sem', 'para', 'pra', 'em', 'na', 'no', 'nas', 'nos',
    'de', 'da', 'do', 'das', 'dos', 'nao', 'sim', 'ja', 'foi', 'sao', 'era', 'tem',
    'vao', 'vai', 'poucos', 'poucas', 'mais', 'menos', 'ne', 'aqui', 'ali', 'la',
    'entao', 'quando', 'onde', 'como', 'porque', 'por', 'a', 'o', 'as', 'os',
})
_FILLERS = frozenset({
    'ah', 'eh', 'ha', 'hum', 'ne', 'tipo', 'assim', 'bom', 'olha', 'enfim', 'mano',
    'cara', 'meu', 'ta', 'beleza', 'certo', 'ai', 'entao', 'pois', 'o', 'a', 'e',
})
_COMMON_EXTRA = frozenset({
    'entao', 'assim', 'agora', 'porque', 'voce', 'voces', 'gente', 'tipo', 'mano',
    'cara', 'coisa', 'coisas', 'negocio', 'parada', 'galera', 'pessoal', 'verdade',
    'realmente', 'exatamente', 'basicamente', 'simplesmente', 'obviamente',
    'provavelmente', 'infelizmente', 'inclusive', 'justamente', 'praticamente',
    'geralmente', 'totalmente', 'completamente', 'principalmente', 'aparentemente',
    'literalmente', 'normalmente', 'especialmente', 'naturalmente', 'acontece',
    'acontecendo', 'aconteceu', 'falando', 'falar', 'dizendo', 'dizer', 'sabendo',
    'saber', 'pensando', 'pensar', 'fazendo', 'fazer', 'tentando', 'tentar',
    'querendo', 'querer', 'podendo', 'poder', 'precisa', 'precisam', 'precisando',
    'parece', 'parecem', 'significa', 'chamado', 'chamada', 'chama', 'chamam',
    'existe', 'existem', 'existir', 'ficar', 'ficou', 'ficam', 'ficando',
    'chegar', 'chegou', 'chegam', 'chegando', 'passar', 'passou', 'passam',
    'passando', 'mudar', 'mudou', 'mudam', 'mudando', 'olhar', 'olhou',
    'deixar', 'deixou', 'deixam', 'entender', 'entendeu', 'entendem',
    'mostrar', 'mostrou', 'mostram', 'mostrando', 'comecar', 'comecou',
    'continuar', 'continuou', 'continua', 'continuam', 'ganhar', 'ganhou',
    'ganha', 'ganham', 'perder', 'perdeu', 'perde', 'perdem', 'pagar', 'pagou',
    'paga', 'pagam', 'comprar', 'comprou', 'compra', 'compram', 'vender',
    'vendeu', 'vende', 'vendem', 'trabalhar', 'trabalhou', 'trabalha', 'trabalham',
    'usar', 'usou', 'usa', 'usam', 'usando', 'criar', 'criou', 'cria', 'criam',
    'criando', 'viver', 'viveu', 'vive', 'vivem', 'vivendo', 'morar', 'mora',
    'sentir', 'sentiu', 'sente', 'sentem', 'sentindo', 'achar', 'achou', 'acha',
    'acham', 'achando', 'levar', 'levou', 'leva', 'levam', 'trazer', 'trouxe',
    'traz', 'trazem', 'colocar', 'colocou', 'coloca', 'colocam', 'tirar', 'tirou',
    'tira', 'tiram', 'abrir', 'abriu', 'abre', 'abrem', 'fechar', 'fechou',
    'fecha', 'fecham', 'entrar', 'entrou', 'entra', 'entram', 'sair', 'saiu',
    'sai', 'saem', 'voltar', 'voltou', 'volta', 'voltam', 'acabar', 'acabou',
    'acaba', 'acabam', 'crescer', 'cresceu', 'cresce', 'crescem', 'crescendo',
    'aumentar', 'aumentou', 'aumenta', 'aumentam', 'aumentando', 'cair', 'caiu',
    'cai', 'caem', 'caindo', 'subir', 'subiu', 'sobe', 'sobem', 'subindo',
    'ajudar', 'ajudou', 'ajuda', 'ajudam', 'ajudar', 'acreditar', 'acreditam',
    'acredita', 'lembrar', 'lembra', 'lembram', 'esquecer', 'esquece', 'esquecem',
    'conseguir', 'conseguiu', 'consegue', 'conseguem', 'resolver', 'resolveu',
    'resolve', 'resolvem', 'funciona', 'funcionam', 'funcionou', 'importa',
    'importam', 'importou', 'depende', 'dependem', 'acontecer', 'aconteca',
    'estao', 'estava', 'estavam', 'esteja', 'seria', 'seriam', 'foram', 'eram',
    'tinha', 'tinham', 'tenha', 'tenham', 'teve', 'tiveram', 'houve', 'havia',
    'possa', 'possam', 'podia', 'podiam', 'podem', 'pude', 'pudemos', 'deve',
    'devem', 'devia', 'deviam', 'deveria', 'querem', 'queria', 'queriam', 'quis',
    'sabem', 'sabia', 'sabiam', 'soube', 'dizem', 'disse', 'disseram', 'dizia',
    'fazem', 'fez', 'fizeram', 'fazia', 'faziam', 'dando', 'deu', 'deram',
    'indo', 'foi', 'iam', 'vamos', 'indo', 'vindo', 'veio', 'vieram', 'vem',
    'vendo', 'viu', 'viram', 'veem', 'muito', 'muita', 'pouco', 'pouca', 'bastante',
    'demais', 'quase', 'apenas', 'somente', 'mesmo', 'mesma', 'mesmos', 'mesmas',
    'proprio', 'propria', 'outro', 'outra', 'outros', 'outras', 'algum', 'alguma',
    'alguns', 'algumas', 'nenhum', 'nenhuma', 'todo', 'toda', 'todos', 'todas',
    'qualquer', 'certo', 'certa', 'certos', 'certas', 'varios', 'varias',
    'diferente', 'diferentes', 'igual', 'iguais', 'melhor', 'melhores', 'pior',
    'piores', 'maior', 'maiores', 'menor', 'menores', 'grande', 'grandes',
    'pequeno', 'pequena', 'pequenos', 'pequenas', 'novo', 'nova', 'novos', 'novas',
    'velho', 'velha', 'velhos', 'velhas', 'alto', 'alta', 'altos', 'altas',
    'baixo', 'baixa', 'baixos', 'baixas', 'forte', 'fortes', 'fraco', 'fraca',
    'facil', 'dificil', 'simples', 'complexo', 'complexa', 'possivel', 'impossivel',
    'importante', 'importantes', 'interessante', 'interessantes', 'verdadeiro',
    'falso', 'falsa', 'claro', 'clara', 'obvio', 'obvia', 'exato', 'exata',
    'rapido', 'rapida', 'lento', 'lenta', 'longo', 'longa', 'curto', 'curta',
    'sozinho', 'sozinha', 'sozinhos', 'sozinhas', 'junto', 'junta', 'juntos', 'juntas',
    'parte', 'partes', 'forma', 'formas', 'jeito', 'modo', 'lado', 'lados',
    'ponto', 'pontos', 'frente', 'tras', 'meio', 'meia', 'inicio', 'comeco', 'fim',
    'final', 'razao', 'motivo', 'motivos', 'causa', 'efeito', 'resultado',
    'resultados', 'situacao', 'situacoes', 'condicao', 'condicoes', 'relacao',
    'relacoes', 'processo', 'sistema', 'sistemas', 'nivel', 'niveis', 'taxa',
    'taxas', 'numero', 'numeros', 'dados', 'dado', 'pesquisa', 'estudo', 'estudos',
    'mundo', 'brasil', 'brasileiro', 'brasileira', 'brasileiros', 'brasileiras',
    'pais', 'paises', 'estado', 'estados', 'cidade', 'cidades', 'governo',
    'sociedade', 'cultura', 'economia', 'politica', 'historia', 'tempo', 'tempos',
    'momento', 'momentos', 'epoca', 'hoje', 'ontem', 'amanha', 'sempre', 'nunca',
    'jamais', 'ainda', 'agora', 'antes', 'depois', 'durante', 'enquanto', 'quando',
    'onde', 'como', 'porque', 'por', 'para', 'pra', 'pelo', 'pela', 'pelos', 'pelas',
    'sobre', 'entre', 'contra', 'desde', 'ate', 'apos', 'sem', 'com', 'sob',
    'aqui', 'ali', 'la', 'dentro', 'fora', 'cima', 'baixo', 'perto', 'longe',
    'muitas', 'muitos', 'tanta', 'tanto', 'tantas', 'tantos', 'quanto', 'quanta',
    'quantos', 'quantas', 'cada', 'ninguem', 'alguem', 'nada', 'tudo', 'algo',
    'isso', 'isto', 'aquilo', 'esse', 'essa', 'esses', 'essas', 'este', 'esta',
    'estes', 'estas', 'aquele', 'aquela', 'aqueles', 'aquelas', 'dele', 'dela',
    'deles', 'delas', 'nele', 'nela', 'neles', 'nelas', 'comigo', 'contigo',
    'consigo', 'conosco', 'pra', 'pro', 'pros', 'pras', 'num', 'numa', 'nuns', 'numas',
    'dum', 'duma', 'duns', 'dumas', 'aonde', 'donde', 'qual', 'quais', 'quem',
    'cujo', 'cuja', 'cujos', 'cujas', 'pois', 'entretanto', 'contudo', 'todavia',
    'porem', 'embora', 'conforme', 'segundo', 'apesar', 'atraves', 'diante',
    'alem', 'fora', 'menos', 'salvo', 'exceto', 'inclusive', 'alias', 'portanto',
    'logo', 'assim', 'ento', 'enfim', 'olha', 'veja', 'sabe', 'entende', 'percebe',
    'imagina', 'pensa', 'repara', 'nota', 'escolhe', 'prefere', 'aceita', 'nega',
    'quer', 'pode', 'deve', 'precisa', 'tem', 'haver', 'havia', 'houver', 'sera',
    'serao', 'seria', 'seriam', 'fosse', 'fossem', 'seja', 'sejam', 'estejam',
    'estiver', 'estivesse', 'estiverem', 'tivesse', 'tivessem', 'tiver', 'tiverem',
    'pudesse', 'pudessem', 'puder', 'puderem', 'quisesse', 'quisessem', 'quiser',
    'fizesse', 'fizessem', 'fizer', 'fizerem', 'dissesse', 'dissessem', 'disser',
    'soubesse', 'soubessem', 'souber', 'vier', 'vierem', 'viesse', 'for', 'forem',
    'der', 'derem', 'desse', 'dessem', 'dar', 'dava', 'davam', 'dei', 'demos',
    'vou', 'vais', 'vai', 'vamos', 'vao', 'fui', 'fomos', 'foram', 'era', 'eramos',
    'sou', 'es', 'somos', 'sao', 'estou', 'estas', 'esta', 'estamos', 'estao',
    'tenho', 'tens', 'tem', 'temos', 'teem', 'haja', 'hei', 'havemos', 'hao',
    'posso', 'podes', 'pode', 'podemos', 'podem', 'quero', 'queres', 'quer',
    'queremos', 'querem', 'devo', 'deves', 'deve', 'devemos', 'devem', 'sei',
    'sabes', 'sabe', 'sabemos', 'sabem', 'digo', 'dizes', 'diz', 'dizemos',
    'dizem', 'faco', 'fazes', 'faz', 'fazemos', 'fazem', 'vejo', 'ves', 've',
    'vemos', 'veem', 'venho', 'vens', 'vem', 'vimos', 'vem', 'dou', 'das', 'da',
    'damos', 'dao', 'falo', 'falas', 'fala', 'falamos', 'falam', 'acho', 'achas',
    'acha', 'achamos', 'acham', 'penso', 'pensas', 'pensa', 'pensamos', 'pensam',
    'sinto', 'sentes', 'sente', 'sentimos', 'sentem', 'fico', 'ficas', 'fica',
    'ficamos', 'ficam', 'passo', 'passas', 'passa', 'passamos', 'passam',
    'olho', 'olhas', 'olha', 'olhamos', 'olham', 'uso', 'usas', 'usa', 'usamos',
    'usam', 'preciso', 'precisas', 'precisa', 'precisamos', 'precisam',
    'consigo', 'consegues', 'consegue', 'conseguimos', 'conseguem',
    'homem', 'homens', 'mulher', 'mulheres', 'pessoa', 'pessoas', 'vida',
    'dinheiro', 'trabalho', 'problema', 'problemas', 'ideia', 'ideias',
    'exemplo', 'exemplos', 'caso', 'casos', 'pergunta', 'resposta', 'palavra',
    'palavras', 'nome', 'nomes', 'hora', 'horas', 'dia', 'dias', 'semana',
    'semanas', 'mes', 'meses', 'ano', 'anos', 'vez', 'vezes', 'momento',
    'comentario', 'comentarios', 'video', 'videos', 'canal', 'canais',
    'ruim', 'ruins', 'bons', 'boas', 'legal', 'legais', 'chato', 'chata',
    'doido', 'doida', 'louco', 'louca', 'bizarro', 'bizarra', 'absurdo', 'absurda',
    'engracado', 'engracada', 'perfeito', 'perfeita', 'barato', 'barata', 'caro',
    'verdadeira', 'famoso', 'famosa', 'comum', 'comuns', 'raro', 'rara',
    'estranho', 'estranha', 'otimo', 'otima', 'pessimo', 'pessima', 'terrivel',
    'horrivel', 'incrivel', 'bonito', 'bonita', 'feio', 'feia', 'rico', 'rica',
    'pobre', 'jovem', 'jovens', 'antigo', 'antiga', 'atual', 'atuais',
    'virtual', 'virtuais', 'artificial', 'artificiais', 'real', 'seguro', 'segura',
    'livre', 'livres', 'cheio', 'cheia', 'vazio', 'vazia', 'duro', 'dura',
    'mole', 'leve', 'pesado', 'pesada', 'caramba', 'nossa', 'putz', 'eita', 'poxa',
})
_VERBO_ADJETIVO_SUFIXOS = (
    'ando', 'endo', 'indo', 'mente', 'avel', 'ivel', 'oso', 'osa', 'osos', 'osas',
    'aram', 'eram', 'iram', 'avam', 'riam', 'emos', 'amos', 'acao', 'acoes',
)
_PUNCT_STRIP = '.,;:!?()[]"\'«»—–'
_SENTENCE_END_RE = re.compile(r'[.!?]["\'»)\]]*$')
_CLAUSE_END_RE = re.compile(r'[,;:.!?]["\'»)\]]*$')


def _norm(text):
    value = unicodedata.normalize('NFKD', str(text or '').casefold())
    value = ''.join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r'\s+', ' ', value).strip()


def _limpar(token):
    return str(token or '').strip(_PUNCT_STRIP)


def _norm_tok(token):
    return _norm(_limpar(token))


def _carregar_config_local(config_path=None):
    path = Path(config_path) if config_path else CONFIG_LOCAL_PATH
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _palavroes_efetivos(palavroes=None, config=None):
    if palavroes is not None:
        return frozenset(_norm(p) for p in palavroes if _norm(p))
    cfg = config if config is not None else _carregar_config_local()
    custom = cfg.get('palavroes')
    if isinstance(custom, list):
        return frozenset(_norm(p) for p in custom if _norm(p))
    return PALAVROES_PADRAO


def _formatar_inteiro_pt(valor):
    s = str(int(valor))
    if len(s) <= 3:
        return s
    partes = []
    while s:
        partes.append(s[-3:])
        s = s[:-3]
    return '.'.join(reversed(partes))


def _consumir_submilhar(tokens, idx):
    """Consome número falado de 0 a 999 em tokens normalizados; devolve (valor, novo_idx) ou None."""
    n = len(tokens)
    if idx >= n:
        return None
    tok = tokens[idx]
    if tok == 'zero':
        return 0, idx + 1
    if tok == 'cem':
        return 100, idx + 1

    total = 0
    pos = idx
    usou = False

    if pos < n and tok in _CENTENAS and tok != 'cem':
        total += _CENTENAS[tok]
        pos += 1
        usou = True
        if pos + 1 < n and tokens[pos] == 'e' and (
            tokens[pos + 1] in _ESPECIAIS or tokens[pos + 1] in _DEZENAS or tokens[pos + 1] in _UNIDADES
        ):
            pos += 1
        elif pos < n and (tokens[pos] in _ESPECIAIS or tokens[pos] in _DEZENAS or tokens[pos] in _UNIDADES):
            pass
        else:
            return total, pos

    if pos < n and tokens[pos] in _ESPECIAIS:
        total += _ESPECIAIS[tokens[pos]]
        pos += 1
        return total, pos

    if pos < n and tokens[pos] in _DEZENAS:
        total += _DEZENAS[tokens[pos]]
        pos += 1
        usou = True
        if pos + 1 < n and tokens[pos] == 'e' and tokens[pos + 1] in _UNIDADES and tokens[pos + 1] != 'zero':
            total += _UNIDADES[tokens[pos + 1]]
            pos += 2
        return total, pos

    if pos < n and tokens[pos] in _UNIDADES:
        if usou and tokens[pos] == 'zero':
            return total, pos
        total += _UNIDADES[tokens[pos]]
        pos += 1
        return total, pos

    return (total, pos) if usou else None


def _consumir_numero(tokens, raw_tokens, idx):
    """Consome expressão numérica falada ou em algarismo.

    Devolve `(texto_normalizado, novo_idx, meta)` ou `None`.
    """
    n = len(tokens)
    if idx >= n:
        return None

    tok = tokens[idx]
    raw = raw_tokens[idx]

    # Prefixo de moeda explícito ("R$ 600", "US$ 20")
    if tok in _MOEDAS_PRE and idx + 1 < n:
        prox = _consumir_numero(tokens, raw_tokens, idx + 1)
        if prox is not None:
            num_txt, fim, meta = prox
            simbolo = raw_tokens[idx].upper() if tok in ('r$', 'us$') else raw_tokens[idx]
            return f'{simbolo} {num_txt}', fim, dict(meta, tipo='dinheiro', forte=True)

    # Token já em algarismo ("82%", "R$600", "36,2", "1.200")
    m_pct = re.fullmatch(r'(\d+(?:[.,]\d+)?)%', raw)
    if m_pct:
        return raw, idx + 1, dict(valor=m_pct.group(1), tipo='porcentagem', forte=True, tem_unidade=True)

    m_num = re.fullmatch(r'(\d+(?:[.,]\d+)*)', raw)
    if m_num:
        num_str = m_num.group(1)
        pos = idx + 1
        if pos + 1 < n and tokens[pos] == 'por' and tokens[pos + 1] == 'cento':
            return f'{num_str}%', pos + 2, dict(valor=num_str, tipo='porcentagem', forte=True, tem_unidade=True)
        if pos < n and tokens[pos] == '%':
            return f'{num_str}%', pos + 1, dict(valor=num_str, tipo='porcentagem', forte=True, tem_unidade=True)
        if pos < n and tokens[pos] in _ESCALAS_NUM:
            escala_raw = raw_tokens[pos]
            pos += 1
            return f'{num_str} {escala_raw}', pos, dict(
                valor=num_str, escala=tokens[pos - 1], tipo='escala', forte=True, tem_unidade=False,
            )
        return num_str, pos, dict(valor=num_str, tipo='cardinal', forte=False, tem_unidade=False)

    # Número por extenso
    pos = idx
    sub = _consumir_submilhar(tokens, pos)
    if sub is not None:
        val_int, pos = sub
        # Evita tratar "um" / "uma" isolado como número quando for só artigo.
        eh_artigo_um = (val_int == 1 and tokens[idx] in ('um', 'uma') and pos == idx + 1)
        num_str = str(val_int)
        tem_decimal = False
        if pos + 1 < n and tokens[pos] in ('virgula', 'ponto'):
            dec = _consumir_submilhar(tokens, pos + 1)
            if dec is not None:
                dec_val, pos = dec
                num_str = f'{val_int},{dec_val}'
                tem_decimal = True
                eh_artigo_um = False

        if pos + 1 < n and tokens[pos] == 'por' and tokens[pos + 1] == 'cento':
            return f'{num_str}%', pos + 2, dict(valor=num_str, tipo='porcentagem', forte=True, tem_unidade=True)

        if pos < n and tokens[pos] in _ESCALAS_NUM:
            esc_norm = tokens[pos]
            esc_raw = raw_tokens[pos]
            pos += 1
            if esc_norm == 'mil' and not tem_decimal:
                # Ex.: "dois mil e quinhentos" -> "2.500"
                sub_pos = pos + 1 if (pos < n and tokens[pos] == 'e') else pos
                sub2 = _consumir_submilhar(tokens, sub_pos) if sub_pos < n else None
                if sub2 is not None and 0 < sub2[0] < 1000:
                    total = val_int * 1000 + sub2[0]
                    return _formatar_inteiro_pt(total), sub2[1], dict(
                        valor=str(total), tipo='cardinal', forte=True, tem_unidade=False,
                    )
            return f'{num_str} {esc_raw}', pos, dict(
                valor=num_str, escala=esc_norm, tipo='escala', forte=True, tem_unidade=False,
            )

        if eh_artigo_um:
            return None
        return num_str, pos, dict(valor=num_str, tipo='cardinal', forte=False, tem_unidade=False)

    # "mil" sem prefixo ("mil e duzentos", "mil pessoas")
    if tok == 'mil':
        pos = idx + 1
        sub_pos = pos + 1 if (pos < n and tokens[pos] == 'e') else pos
        sub2 = _consumir_submilhar(tokens, sub_pos) if sub_pos < n else None
        if sub2 is not None and 0 < sub2[0] < 1000:
            total = 1000 + sub2[0]
            return _formatar_inteiro_pt(total), sub2[1], dict(
                valor=str(total), tipo='cardinal', forte=True, tem_unidade=False,
            )
        return '1.000', pos, dict(valor='1000', escala='mil', tipo='escala', forte=True, tem_unidade=False)

    return None


def normalizar_numero_texto(texto):
    """Normaliza números falados por extenso para algarismos preservando o restante das palavras."""
    partes = [p for p in str(texto or '').split() if p]
    if not partes:
        return ''
    raw_clean = [_limpar(p) for p in partes]
    tokens = [_norm(p) for p in raw_clean]
    saida = []
    idx = 0
    while idx < len(partes):
        res = _consumir_numero(tokens, raw_clean, idx)
        if res is not None:
            num_txt, fim, _meta = res
            # Preserva pontuação final da última palavra consumida (ex.: "cento." -> "%")
            ultimo_raw = partes[fim - 1]
            sufixo = ''
            m_suf = re.search(r'([.,;:!?]+)$', ultimo_raw)
            if m_suf and not num_txt.endswith(m_suf.group(1)):
                sufixo = m_suf.group(1)
            saida.append(num_txt + sufixo)
            idx = fim
        else:
            saida.append(partes[idx])
            idx += 1
    return ' '.join(saida)


def _extrair_palavras(verbatim=None, transcript=None, timeline=None, gancho=None):
    """Extrai palavras cronometradas (preferindo verbatim) projetadas na timeline."""
    brutas = []

    v_palavras = []
    if isinstance(verbatim, dict) and isinstance(verbatim.get('palavras'), list):
        v_palavras = verbatim['palavras']
    elif isinstance(verbatim, list):
        v_palavras = verbatim

    if v_palavras:
        for item in v_palavras:
            if not isinstance(item, dict):
                continue
            if item.get('evento') or item.get('corte'):
                continue
            raw = str(item.get('w') or item.get('text') or item.get('word') or '').strip()
            clean = _limpar(raw)
            if not raw or not clean:
                continue
            s = item.get('s', item.get('start'))
            e = item.get('e', item.get('end'))
            if s is None or e is None:
                continue
            brutas.append(dict(raw=raw, clean=clean, raw_start=float(s), raw_end=float(e)))
    elif transcript and isinstance(transcript, dict):
        for seg in transcript.get('segments') or []:
            words = seg.get('words') or []
            seg_text = str(seg.get('text') or '').strip()
            seg_excl = seg_text.endswith('!')
            if words:
                for w_idx, word in enumerate(words):
                    raw = str(word.get('text') or word.get('word') or '').strip()
                    if w_idx == len(words) - 1 and seg_excl and not raw.endswith('!'):
                        raw = raw.rstrip('.,;:') + '!'
                    clean = _limpar(raw)
                    if not raw or not clean:
                        continue
                    s = word.get('start')
                    e = word.get('end')
                    if s is None or e is None:
                        continue
                    brutas.append(dict(raw=raw, clean=clean, raw_start=float(s), raw_end=float(e)))
            elif seg_text and seg.get('start') is not None and seg.get('end') is not None:
                tokens = seg_text.split()
                s0, e0 = float(seg['start']), float(seg['end'])
                passo = max(0.05, (e0 - s0) / max(1, len(tokens)))
                for w_idx, tok in enumerate(tokens):
                    clean = _limpar(tok)
                    if not clean:
                        continue
                    brutas.append(dict(
                        raw=tok,
                        clean=clean,
                        raw_start=s0 + w_idx * passo,
                        raw_end=min(e0, s0 + (w_idx + 1) * passo),
                    ))

    ganchos = [(float(a), float(b)) for a, b in (gancho or ())]
    palavras = []
    for item in brutas:
        rs, re_ = item['raw_start'], max(item['raw_start'] + 0.01, item['raw_end'])
        if any(rs < gf and re_ > gi for gi, gf in ganchos):
            continue
        if timeline is not None:
            pieces = list(project_interval(timeline, rs, re_))
            if len(pieces) != 1:
                continue
            left, right = pieces[0]
            if (right - left) < 0.5 * (re_ - rs):
                continue
            start, end = left, right
        else:
            start, end = rs, re_
        clean = item['clean']
        raw = item['raw']
        palavras.append(dict(
            raw=raw,
            clean=clean,
            norm=_norm(clean),
            start=float(start),
            end=float(end),
            raw_start=rs,
            raw_end=re_,
            is_cap=bool(clean) and clean[:1].isupper() and any(ch.isalpha() for ch in clean),
            sentence_end=bool(_SENTENCE_END_RE.search(raw)),
            clause_end=bool(_CLAUSE_END_RE.search(raw)),
            exclamative='!' in raw,
        ))

    # Marca pausas e agrupa em frases
    frases = []
    atual = []
    for idx, p in enumerate(palavras):
        if idx > 0 and p['start'] - palavras[idx - 1]['end'] > 0.35:
            palavras[idx - 1]['clause_end'] = True
        p['sentence_start'] = len(atual) == 0
        atual.append(p)
        pausa_longa = (idx + 1 < len(palavras)) and (palavras[idx + 1]['start'] - p['end'] > 0.85)
        if p['sentence_end'] or pausa_longa:
            frases.append(atual)
            atual = []
    if atual:
        frases.append(atual)
    return palavras, frases


def _eh_substantivo_raro_ou_proprio(palavra, contagem_total):
    norm = palavra['norm']
    if len(norm) < 3 or norm.isdigit():
        return False
    if norm in library.COMMON or norm in library.PRONOUNS or norm in library.CONNECTORS:
        return False
    if norm in _COMMON_EXTRA or norm in _FILLERS:
        return False
    if norm in _UNIDADES or norm in _ESPECIAIS or norm in _DEZENAS or norm in _CENTENAS or norm in _ESCALAS_NUM:
        return False
    eh_proprio = (
        (palavra['is_cap'] and not palavra.get('sentence_start'))
        or norm in library.NON_PERSON
    )
    if eh_proprio:
        return True
    if any(norm.endswith(suf) for suf in _VERBO_ADJETIVO_SUFIXOS):
        return False
    return contagem_total >= MIN_REPETICOES_TEMA


def _duracao_texto(w_start, w_end, limite_duracao=None):
    dur = min(MAX_DURACAO, max(MIN_DURACAO, (w_end - w_start) + 0.45))
    end = w_start + dur
    if limite_duracao is not None:
        end = min(end, float(limite_duracao))
    return w_start, end


def _candidatos_numero(frase, limite_duracao):
    tokens = [p['norm'] for p in frase]
    raws = [p['clean'] for p in frase]
    frase_txt = ' '.join(p['raw'] for p in frase)
    achados = []
    idx = 0
    while idx < len(frase):
        res = _consumir_numero(tokens, raws, idx)
        if res is None:
            idx += 1
            continue
        num_txt, fim, meta = res
        w_start = frase[idx]['start']
        w_end = frase[fim - 1]['end']
        texto = num_txt
        val_digits = re.sub(r'\D', '', str(meta.get('valor') or ''))

        valido = False
        score = 0.90
        if meta.get('tipo') == 'porcentagem':
            valido = True
            score = 0.96
        elif meta.get('tipo') == 'dinheiro':
            valido = True
            score = 0.96
        elif fim < len(frase) and tokens[fim] in _MOEDAS_POS:
            texto = f'{num_txt} {raws[fim]}'
            w_end = frase[fim]['end']
            fim += 1
            valido = True
            score = 0.95
        elif meta.get('tipo') == 'escala':
            # Busca unidade logo após (pulando conector "de/do/da")
            u_idx = fim
            if u_idx < len(frase) and tokens[u_idx] in ('de', 'do', 'da', 'dos', 'das'):
                u_idx += 1
            if u_idx < len(frase) and tokens[u_idx] not in _NAO_UNIDADE and len(tokens[u_idx]) >= 3:
                conector = f' {raws[fim]}' if u_idx > fim else ''
                candidato_txt = f'{num_txt}{conector} {raws[u_idx]}'
                if len(candidato_txt.split()) <= 4:
                    texto = candidato_txt
                    w_end = frase[u_idx]['end']
                    fim = u_idx + 1
                    valido = True
                    score = 0.93
        elif fim < len(frase) and tokens[fim] in _UNIDADES_MEDIDA:
            # Evita anos (1900..2099) e horas do dia ("3 da manhã") ou valores pequenos vagos ("2 dias")
            eh_ano = len(val_digits) == 4 and 1900 <= int(val_digits) <= 2099
            eh_hora_manha = tokens[fim] in ('hora', 'horas') or (
                fim + 2 < len(frase) and tokens[fim + 1] in ('da', 'de') and tokens[fim + 2] in ('manha', 'tarde', 'noite')
            )
            num_int = int(val_digits) if val_digits.isdigit() else 0
            eh_pequeno_temporal = tokens[fim] in ('vez', 'vezes', 'dia', 'dias', 'mes', 'meses', 'ano', 'anos', 'minutos', 'segundos') and num_int < 5
            if not eh_ano and not eh_hora_manha and not eh_pequeno_temporal:
                texto = f'{num_txt} {raws[fim]}'
                w_end = frase[fim]['end']
                fim += 1
                valido = True
                score = 0.88

        if valido and 1 <= len(texto.split()) <= 4:
            st, en = _duracao_texto(w_start, w_end, limite_duracao)
            if en - st >= 0.8:
                achados.append(dict(
                    texto=texto,
                    start=round(st, 3),
                    end=round(en, 3),
                    regra='numero',
                    motivo='número forte com unidade',
                    score=score,
                    frase=frase_txt,
                ))
        idx = max(idx + 1, fim)
    return achados


def _candidatos_exclamacao(frase, limite_duracao):
    if not frase or not any(p['exclamative'] for p in frase):
        return []
    if len(frase) > 6:
        return []
    frase_txt = ' '.join(p['raw'] for p in frase)
    uteis = [p for p in frase if p['norm'] not in _FILLERS]
    if not uteis:
        uteis = list(frase)
    while len(uteis) > 4 and uteis[0]['norm'] in (library.COMMON | library.PRONOUNS | library.CONNECTORS):
        uteis.pop(0)
    if len(uteis) > 4:
        # Prefere as últimas palavras fortes ou substantivos raros
        fortes = [p for p in uteis if p['norm'] not in (library.COMMON | library.PRONOUNS | library.CONNECTORS)]
        escolhidas = fortes[:4] if fortes else uteis[-3:]
    else:
        escolhidas = uteis
    texto = normalizar_numero_texto(' '.join(p['clean'] for p in escolhidas)).strip()
    if not texto or not (1 <= len(texto.split()) <= 4):
        return []
    st, en = _duracao_texto(escolhidas[0]['start'], escolhidas[-1]['end'], limite_duracao)
    if en - st < 0.8:
        return []
    return [dict(
        texto=texto,
        start=round(st, 3),
        end=round(en, 3),
        regra='exclamacao',
        motivo='destaque de frase curta exclamativa',
        score=0.90,
        frase=frase_txt,
    )]


def _candidatos_palavrao(frase, palavroes_set, limite_duracao):
    frase_txt = ' '.join(p['raw'] for p in frase)
    achados = []
    for idx, p in enumerate(frase):
        if p['norm'] not in palavroes_set:
            continue
        eh_punchline = p['clause_end'] or p['sentence_end'] or p['exclamative'] or idx == len(frase) - 1 or len(frase) <= 5
        score = 0.92 if eh_punchline else 0.72
        texto = p['clean']
        st, en = _duracao_texto(p['start'], p['end'], limite_duracao)
        if en - st < 0.8:
            continue
        achados.append(dict(
            texto=texto,
            start=round(st, 3),
            end=round(en, 3),
            regra='palavrao',
            motivo='palavrão de punchline',
            score=score,
            frase=frase_txt,
        ))
    return achados


def _candidatos_tema(palavras, frases, min_repeticoes, limite_duracao):
    contagens = {}
    for p in palavras:
        contagens[p['norm']] = contagens.get(p['norm'], 0) + 1

    # Também conta bigramas próprios/raros (ex.: "Vortex Labs")
    bigramas = {}
    for frase in frases:
        for i in range(len(frase) - 1):
            a, b = frase[i], frase[i + 1]
            if a['norm'] in _FILLERS or b['norm'] in _FILLERS:
                continue
            if a['is_cap'] and b['is_cap'] and (
                a['norm'] not in library.COMMON or b['norm'] not in library.COMMON
            ):
                chave = f"{a['norm']} {b['norm']}"
                bigramas[chave] = bigramas.get(chave, 0) + 1

    achados = []
    for frase in frases:
        frase_txt = ' '.join(p['raw'] for p in frase)
        for i, p in enumerate(frase):
            # Bigrama tema
            if i + 1 < len(frase):
                b = frase[i + 1]
                chave_bi = f"{p['norm']} {b['norm']}"
                cnt_bi = bigramas.get(chave_bi, 0)
                if cnt_bi >= min_repeticoes:
                    st, en = _duracao_texto(p['start'], b['end'], limite_duracao)
                    if en - st >= 0.8:
                        achados.append(dict(
                            texto=f"{p['clean']} {b['clean']}",
                            start=round(st, 3),
                            end=round(en, 3),
                            regra='tema',
                            motivo=f'termo repetido como tema ({cnt_bi}x)',
                            score=min(0.89, 0.78 + 0.02 * (cnt_bi - min_repeticoes)),
                            frase=frase_txt,
                        ))
            cnt = contagens.get(p['norm'], 0)
            if cnt < min_repeticoes:
                continue
            if not _eh_substantivo_raro_ou_proprio(p, cnt):
                continue
            st, en = _duracao_texto(p['start'], p['end'], limite_duracao)
            if en - st < 0.8:
                continue
            bonus_proprio = 0.04 if (p['is_cap'] and not p.get('sentence_start')) else 0.0
            score = min(0.87, 0.74 + bonus_proprio + 0.02 * (cnt - min_repeticoes))
            achados.append(dict(
                texto=p['clean'],
                start=round(st, 3),
                end=round(en, 3),
                regra='tema',
                motivo=f'termo repetido como tema ({cnt}x)',
                score=score,
                frase=frase_txt,
            ))
    return achados


def _perto_de_camada(start, end, camadas, distancia):
    for item in camadas or ():
        if isinstance(item, dict):
            c_start = item.get('start', item.get('inicio', item.get('at', 0.0)))
            c_end = item.get('end', item.get('fim', float(c_start) + float(item.get('duration', 0.0))))
        else:
            c_start = getattr(item, 'start', getattr(item, 'at', 0.0))
            c_end = getattr(item, 'end', float(c_start) + float(getattr(item, 'duration', 0.0)))
        c_start, c_end = float(c_start), float(c_end)
        if start < c_end + distancia and end > c_start - distancia:
            return True
    return False


def escolher_textos(
    transcript=None,
    verbatim=None,
    timeline=None,
    camadas_existentes=None,
    gancho=None,
    min_start=0.0,
    max_por_minuto=MAX_POR_MINUTO_PADRAO,
    distancia_imagem=DISTANCIA_IMAGEM_S,
    palavroes=None,
    min_repeticoes=MIN_REPETICOES_TEMA,
    duracao_total=None,
):
    """Seleciona palavras-chave de 1-4 palavras para exibição curta em tela."""
    max_por_minuto = float(max_por_minuto)
    if max_por_minuto <= 0:
        return []
    min_intervalo = 60.0 / max_por_minuto
    distancia_imagem = float(distancia_imagem)
    min_start = float(min_start or 0.0)

    limite_duracao = duracao_total
    if limite_duracao is None and timeline and timeline.get('duration') is not None:
        limite_duracao = float(timeline['duration'])

    palavras, frases = _extrair_palavras(
        verbatim=verbatim,
        transcript=transcript,
        timeline=timeline,
        gancho=gancho,
    )
    if not palavras:
        return []

    palavroes_set = _palavroes_efetivos(palavroes)
    candidatos = []
    for frase in frases:
        candidatos.extend(_candidatos_numero(frase, limite_duracao))
        candidatos.extend(_candidatos_exclamacao(frase, limite_duracao))
        candidatos.extend(_candidatos_palavrao(frase, palavroes_set, limite_duracao))
    candidatos.extend(_candidatos_tema(palavras, frases, int(min_repeticoes), limite_duracao))

    # Filtra gancho / início mínimo e proximidade de imagens/cards
    validos = []
    for cand in candidatos:
        if cand['start'] < min_start:
            continue
        if _perto_de_camada(cand['start'], cand['end'], camadas_existentes, distancia_imagem):
            continue
        validos.append(cand)

    if not validos:
        return []

    ordenados = sorted(validos, key=lambda c: (-float(c['score']), float(c['start']), len(c['texto'])))
    escolhidos = []
    for cand in ordenados:
        st, en = float(cand['start']), float(cand['end'])
        if any(
            abs(st - float(outro['start'])) < min_intervalo
            or (st < float(outro['end']) and en > float(outro['start']))
            for outro in escolhidos
        ):
            continue
        norm_txt = _norm(cand['texto'])
        if any(
            _norm(outro['texto']) == norm_txt
            and abs(st - float(outro['start'])) < max(COOLDOWN_MESMO_TERMO_S, min_intervalo)
            for outro in escolhidos
        ):
            continue
        escolhidos.append(cand)

    return sorted(escolhidos, key=lambda c: (float(c['start']), float(c['end'])))


def caixa_rosto_da_cena(scenes, timeline=None, start=None, end=None, tamanho=(W, H)):
    """Calcula `(x, y, w, h)` em pixels do rosto na cena câmera a partir de `visual/scenes.json`."""
    if not isinstance(scenes, dict):
        return None
    samples = scenes.get('samples') or []
    if not samples:
        return None

    largura, altura = tamanho
    if start is not None and end is not None:
        if timeline is not None:
            s_ini = output_to_source(timeline, float(start))
            s_fim = output_to_source(timeline, float(end))
        else:
            s_ini, s_fim = float(start), float(end)
        janela = [
            s for s in samples
            if (s_ini - 1.5) <= float(s.get('t', 0.0)) <= (s_fim + 1.5)
        ]
        if not janela:
            janela = samples
    else:
        janela = samples

    alturas = [float(s.get('face_height') or 0.0) for s in janela]
    if not alturas:
        return None
    alturas_ord = sorted(alturas)
    med_h = alturas_ord[len(alturas_ord) // 2]
    if med_h < FACE_HEIGHT_MIN:
        return None

    com_rosto = [
        s for s in janela
        if float(s.get('face_height') or 0.0) >= FACE_HEIGHT_MIN
        and s.get('face_x') is not None
        and s.get('face_y') is not None
    ]
    if not com_rosto:
        return None
    xs = sorted(float(s['face_x']) for s in com_rosto)
    ys = sorted(float(s['face_y']) for s in com_rosto)
    hs = sorted(float(s['face_height']) for s in com_rosto)
    fx_c = xs[len(xs) // 2]
    fy_eye = ys[len(ys) // 2]
    fh_norm = hs[len(hs) // 2]

    fh = fh_norm * altura
    fw = fh * 0.85
    fx = max(0.0, min(largura - fw, fx_c * largura - fw / 2.0))
    fy = max(0.0, min(altura - fh, (fy_eye - EYE_RATIO * fh_norm) * altura))
    return (round(fx, 1), round(fy, 1), round(fw, 1), round(fh, 1))


def resolver_fonte(size, fonte=None, config=None):
    """Carrega fonte bold do sistema (Arial Black / Impact como padrão) no tamanho pedido."""
    pedido = fonte
    if not pedido:
        cfg = config if config is not None else _carregar_config_local()
        pedido = cfg.get('fonte')

    candidatos = []
    if pedido:
        chave = str(pedido).strip().lower()
        if chave in FONT_ALIASES:
            candidatos.append(FONT_ALIASES[chave])
        candidatos.append(str(pedido))
    candidatos.extend(FONT_CANDIDATES)

    for caminho in candidatos:
        try:
            return ImageFont.truetype(caminho, int(size))
        except OSError:
            continue
    try:
        from matplotlib import font_manager
        return ImageFont.truetype(font_manager.findfont('DejaVu Sans:bold'), int(size))
    except (ImportError, OSError, ValueError):
        return ImageFont.load_default(int(size))


def _quebrar_duas_linhas(draw, texto, font, max_largura):
    palavras = texto.split()
    if len(palavras) <= 1 or draw.textlength(texto, font=font) <= max_largura:
        return [texto]
    melhor = None
    melhor_diff = float('inf')
    for corte in range(1, len(palavras)):
        l1 = ' '.join(palavras[:corte])
        l2 = ' '.join(palavras[corte:])
        w1 = draw.textlength(l1, font=font)
        w2 = draw.textlength(l2, font=font)
        if w1 <= max_largura and w2 <= max_largura:
            diff = abs(w1 - w2)
            if diff < melhor_diff:
                melhor_diff = diff
                melhor = [l1, l2]
    return melhor if melhor is not None else [texto]


def _medir_bloco(linhas, font, stroke_width, sombra_pad=18):
    dummy = Image.new('RGBA', (16, 16), (0, 0, 0, 0))
    draw = ImageDraw.Draw(dummy)
    passo = round(font.size * 1.15)
    larguras = []
    alturas = []
    for linha in linhas:
        bbox = draw.textbbox((0, 0), linha, font=font, stroke_width=stroke_width)
        larguras.append(bbox[2] - bbox[0])
        alturas.append(bbox[3] - bbox[1])
    w = max(larguras, default=0) + stroke_width * 2 + sombra_pad * 2
    h = (passo * max(0, len(linhas) - 1) + max(alturas, default=font.size)) + stroke_width * 2 + sombra_pad * 2
    return max(16, int(math.ceil(w))), max(16, int(math.ceil(h))), passo


def _retangulos_proibidos(face_box=None, webcam_rect=None, tamanho=(W, H)):
    largura, altura = tamanho
    proibidos = []
    if face_box is not None:
        fx, fy, fw, fh = (float(v) for v in face_box)
        pad = 36.0
        proibidos.append((
            max(0.0, fx - pad), max(0.0, fy - pad),
            min(float(largura), fx + fw + pad), min(float(altura), fy + fh + pad),
        ))
    if webcam_rect is not None:
        wx, wy, ww, wh = (float(v) for v in webcam_rect)
        pad = 24.0
        proibidos.append((
            max(0.0, wx - pad), max(0.0, wy - pad),
            min(float(largura), wx + ww + pad), min(float(altura), wy + wh + pad),
        ))
    return proibidos


def calcular_posicao(texto_w, texto_h, face_box=None, webcam_rect=None, tamanho=(W, H)):
    """Calcula `(cx, cy)` no terço inferior ou ao lado do rosto, sem cobrir rosto nem webcam."""
    largura, altura = tamanho
    margin_x = max(40.0, largura * 0.04)
    margin_y = max(36.0, altura * 0.04)
    proibidos = _retangulos_proibidos(face_box=face_box, webcam_rect=webcam_rect, tamanho=tamanho)

    def _dentro(cx, cy):
        return (
            cx - texto_w / 2.0 >= margin_x
            and cx + texto_w / 2.0 <= largura - margin_x
            and cy - texto_h / 2.0 >= margin_y
            and cy + texto_h / 2.0 <= altura - margin_y
        )

    def _colide(cx, cy):
        x0, y0 = cx - texto_w / 2.0, cy - texto_h / 2.0
        x1, y1 = cx + texto_w / 2.0, cy + texto_h / 2.0
        return any(x0 < rx1 and x1 > rx0 and y0 < ry1 and y1 > ry0 for rx0, ry0, rx1, ry1 in proibidos)

    candidatos = []
    if face_box is not None:
        fx, fy, fw, fh = (float(v) for v in face_box)
        face_cx = fx + fw / 2.0
        face_cy = fy + fh / 2.0
        cy_lado = max(margin_y + texto_h / 2.0, min(altura - margin_y - texto_h / 2.0, face_cy))
        esq_cx = max(margin_x + texto_w / 2.0, (fx - 40.0) / 2.0)
        dir_cx = min(largura - margin_x - texto_w / 2.0, (fx + fw + 40.0 + largura) / 2.0)

        # Quando o rosto está deslocado lateralmente e cabe texto ao lado, posiciona ao lado do rosto.
        if face_cx > largura * 0.58:
            candidatos.append((esq_cx, cy_lado))
        elif face_cx < largura * 0.42:
            candidatos.append((dir_cx, cy_lado))

    # Terço inferior centralizado (padrão quando livre ou quando não conhece rosto/webcam)
    candidatos.append((largura / 2.0, altura * 0.80))

    if face_box is not None:
        fx, fy, fw, fh = (float(v) for v in face_box)
        face_cy = fy + fh / 2.0
        cy_lado = max(margin_y + texto_h / 2.0, min(altura - margin_y - texto_h / 2.0, face_cy))
        esq_cx = max(margin_x + texto_w / 2.0, (fx - 40.0) / 2.0)
        dir_cx = min(largura - margin_x - texto_w / 2.0, (fx + fw + 40.0 + largura) / 2.0)
        candidatos.extend([
            (esq_cx, altura * 0.80),
            (dir_cx, altura * 0.80),
            (esq_cx, cy_lado),
            (dir_cx, cy_lado),
            (margin_x + texto_w / 2.0, altura * 0.80),
            (largura - margin_x - texto_w / 2.0, altura * 0.80),
        ])

    if webcam_rect is not None:
        wx, wy, ww, wh = (float(v) for v in webcam_rect)
        candidatos.extend([
            (max(margin_x + texto_w / 2.0, (wx - 32.0) / 2.0), altura * 0.80),
            (min(largura - margin_x - texto_w / 2.0, (wx + ww + 32.0 + largura) / 2.0), altura * 0.80),
            (largura / 2.0, max(margin_y + texto_h / 2.0, wy - 32.0 - texto_h / 2.0)),
        ])

    candidatos.extend([
        (largura / 2.0, altura * 0.20),
        (largura / 2.0, altura * 0.50),
    ])

    for cx, cy in candidatos:
        if _dentro(cx, cy) and not _colide(cx, cy):
            return (round(cx, 1), round(cy, 1))

    # Grade de fallback garantindo zero sobreposição quando existir qualquer espaço livre
    for fy_frac in (0.80, 0.72, 0.22, 0.50, 0.86, 0.14):
        for fx_frac in (0.50, 0.25, 0.75, 0.18, 0.82):
            cx = max(margin_x + texto_w / 2.0, min(largura - margin_x - texto_w / 2.0, largura * fx_frac))
            cy = max(margin_y + texto_h / 2.0, min(altura - margin_y - texto_h / 2.0, altura * fy_frac))
            if not _colide(cx, cy):
                return (round(cx, 1), round(cy, 1))

    return (round(largura / 2.0, 1), round(altura * 0.80, 1))


def _preparar_bloco_texto(
    texto,
    font=None,
    font_size=None,
    face_box=None,
    webcam_rect=None,
    tamanho=(W, H),
):
    """Renderiza o recorte RGBA do texto (maiúsculas, branco, contorno/sombra preta) e sua posição."""
    largura, altura = tamanho
    conteudo = str(texto or '').strip().upper()
    if not conteudo:
        conteudo = ' '

    max_largura = int(largura * (0.42 if face_box else 0.78))
    tam_base = int(font_size or round(altura * 0.088))  # ~95 px em 1080p
    tam_min = max(36, round(altura * 0.045))

    dummy = Image.new('RGBA', (16, 16), (0, 0, 0, 0))
    draw_dummy = ImageDraw.Draw(dummy)
    escolhida = resolver_fonte(tam_base, fonte=font)
    linhas = [conteudo]
    for size in range(tam_base, tam_min - 1, -4):
        f = resolver_fonte(size, fonte=font)
        cand_linhas = _quebrar_duas_linhas(draw_dummy, conteudo, f, max_largura)
        if all(draw_dummy.textlength(l, font=f) <= max_largura for l in cand_linhas):
            escolhida = f
            linhas = cand_linhas
            break
    else:
        escolhida = resolver_fonte(tam_min, fonte=font)
        linhas = _quebrar_duas_linhas(draw_dummy, conteudo, escolhida, max_largura)

    stroke_width = max(4, round(escolhida.size * 0.085))
    sombra_pad = max(12, round(escolhida.size * 0.18))
    bloco_w, bloco_h, passo = _medir_bloco(linhas, escolhida, stroke_width, sombra_pad=sombra_pad)

    # Desenha sombra preta suave primeiro
    sombra = Image.new('RGBA', (bloco_w, bloco_h), (0, 0, 0, 0))
    draw_sombra = ImageDraw.Draw(sombra)
    offset_x = max(3, round(escolhida.size * 0.05))
    offset_y = max(4, round(escolhida.size * 0.07))
    cx_bloco = bloco_w / 2.0
    y_topo = sombra_pad + stroke_width
    for idx, linha in enumerate(linhas):
        y_l = y_topo + idx * passo
        draw_sombra.text(
            (cx_bloco + offset_x, y_l + offset_y),
            linha,
            font=escolhida,
            fill=(0, 0, 0, 215),
            stroke_width=stroke_width,
            stroke_fill=(0, 0, 0, 215),
            anchor='ma',
        )
    sombra = sombra.filter(ImageFilter.GaussianBlur(radius=max(2, round(escolhida.size * 0.04))))

    frente = Image.new('RGBA', (bloco_w, bloco_h), (0, 0, 0, 0))
    draw_frente = ImageDraw.Draw(frente)
    for idx, linha in enumerate(linhas):
        y_l = y_topo + idx * passo
        draw_frente.text(
            (cx_bloco, y_l),
            linha,
            font=escolhida,
            fill=(255, 255, 255, 255),
            stroke_width=stroke_width,
            stroke_fill=(0, 0, 0, 255),
            anchor='ma',
        )
    bloco = Image.alpha_composite(sombra, frente)

    # Ajusta recorte justo ao conteúdo visível
    bbox = bloco.getbbox()
    if bbox:
        bloco = bloco.crop(bbox)

    cx, cy = calcular_posicao(
        bloco.width,
        bloco.height,
        face_box=face_box,
        webcam_rect=webcam_rect,
        tamanho=tamanho,
    )
    return dict(bloco=bloco, cx=cx, cy=cy, font=escolhida, linhas=linhas)


def compor_frame_texto(bloco_info, t_local=None, duracao=None, tamanho=(W, H)):
    """Compõe o frame RGBA `1920x1080` com animação de entrada (escala) e saída (fade)."""
    largura, altura = tamanho
    bloco = bloco_info['bloco']
    cx, cy = bloco_info['cx'], bloco_info['cy']

    scale = 1.0
    alpha_mult = 1.0
    if t_local is not None and duracao is not None and duracao > 0:
        t_val = max(0.0, min(float(duracao), float(t_local)))
        if t_val < ENTRADA_S:
            p = max(0.0, min(1.0, t_val / ENTRADA_S))
            ease = 1.0 - (1.0 - p) ** 2
            scale = ESCALA_INICIAL + (1.0 - ESCALA_INICIAL) * ease
        if t_val > duracao - SAIDA_S:
            q = max(0.0, min(1.0, (duracao - t_val) / SAIDA_S))
            alpha_mult = q

    imagem = bloco
    if abs(scale - 1.0) > 1e-3:
        nw = max(1, round(bloco.width * scale))
        nh = max(1, round(bloco.height * scale))
        imagem = bloco.resize((nw, nh), Image.LANCZOS)

    if alpha_mult < 0.999:
        arr = np.asarray(imagem).copy()
        arr[..., 3] = np.clip(np.round(arr[..., 3].astype(np.float32) * alpha_mult), 0, 255).astype(np.uint8)
        imagem = Image.fromarray(arr)

    frame = Image.new('RGBA', (largura, altura), (0, 0, 0, 0))
    px = max(0, min(largura - imagem.width, int(round(cx - imagem.width / 2.0))))
    py = max(0, min(altura - imagem.height, int(round(cy - imagem.height / 2.0))))
    frame.alpha_composite(imagem, (px, py))
    return frame


def build_text_layer(item, t_local=None, duracao=None, tamanho=(W, H)):
    """Constrói camada PNG RGBA `1920x1080` para um objeto `Text` ou dict equivalente."""
    if isinstance(item, dict):
        texto = item.get('text') or item.get('texto') or ''
        face_box = item.get('face_box')
        webcam_rect = item.get('webcam_rect')
        font = item.get('font')
        font_size = item.get('font_size')
    else:
        texto = item.text
        face_box = item.face_box
        webcam_rect = item.webcam_rect
        font = item.font
        font_size = item.font_size
    bloco_info = _preparar_bloco_texto(
        texto,
        font=font,
        font_size=font_size,
        face_box=face_box,
        webcam_rect=webcam_rect,
        tamanho=tamanho,
    )
    return compor_frame_texto(bloco_info, t_local=t_local, duracao=duracao, tamanho=tamanho)


def salvar_camada_texto(item, path, t_local=None, duracao=None, tamanho=(W, H)):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    build_text_layer(item, t_local=t_local, duracao=duracao, tamanho=tamanho).save(path)
    return path


def _escalar_rect(rect, tamanho):
    if rect is None or tamanho == (W, H):
        return rect
    sx = tamanho[0] / float(W)
    sy = tamanho[1] / float(H)
    return (rect[0] * sx, rect[1] * sy, rect[2] * sx, rect[3] * sy)


def gerar_sequencia_frames(text_items, left, frames, fps, seq_dir, static_bg=None, tamanho=(W, H)):
    """Gera sequência `frame_%06d.png` no `seq_dir` para um trecho com textos animados."""
    seq_dir = Path(seq_dir)
    seq_dir.mkdir(parents=True, exist_ok=True)

    preparados = []
    for item in text_items:
        start = float(item.start)
        end = float(item.end)
        dur = max(0.05, end - start)
        font_size = item.font_size
        if font_size is not None and tamanho != (W, H):
            font_size = max(12, round(font_size * (tamanho[1] / float(H))))
        info = _preparar_bloco_texto(
            item.text,
            font=item.font,
            font_size=font_size,
            face_box=_escalar_rect(item.face_box, tamanho),
            webcam_rect=_escalar_rect(item.webcam_rect, tamanho),
            tamanho=tamanho,
        )
        preparados.append((start, dur, info))

    static_cache = None
    for f_idx in range(frames):
        t_global = float(left) + f_idx / float(fps)
        todo_estatico = all(
            ENTRADA_S <= (t_global - start) <= (dur - SAIDA_S)
            for start, dur, _ in preparados
        )
        destino = seq_dir / f'frame_{f_idx:06d}.png'
        if todo_estatico and static_cache is not None:
            shutil.copyfile(static_cache, destino)
            continue

        canvas = static_bg.copy() if static_bg is not None else Image.new('RGBA', tamanho, (0, 0, 0, 0))
        for start, dur, info in preparados:
            frame_txt = compor_frame_texto(info, t_local=t_global - start, duracao=dur, tamanho=tamanho)
            canvas.alpha_composite(frame_txt)
        canvas.save(destino, compress_level=1)
        if todo_estatico and static_cache is None:
            static_cache = destino
    return seq_dir


def _ler_textos_do_job(job_dir):
    job_dir = Path(job_dir)
    verbatim = None
    verb_path = job_dir / 'editorial' / 'verbatim.json'
    if verb_path.is_file():
        try:
            verbatim = json.loads(verb_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            verbatim = None
    transcript = None
    tr_path = job_dir / 'transcript.json'
    if tr_path.is_file():
        try:
            transcript = json.loads(tr_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            transcript = None

    scenes = None
    sc_path = job_dir / 'visual' / 'scenes.json'
    if sc_path.is_file():
        try:
            scenes = json.loads(sc_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            scenes = None

    timeline = None
    job_path = job_dir / 'job.json'
    edit_path = job_dir / 'edit.json'
    if job_path.is_file() and edit_path.is_file():
        try:
            from video_editor.timeline import build_timeline
            job_meta = json.loads(job_path.read_text(encoding='utf-8'))
            edit_meta = json.loads(edit_path.read_text(encoding='utf-8'))
            dur = (job_meta.get('media') or {}).get('duration')
            fps = (job_meta.get('media') or {}).get('fps')
            if dur:
                timeline = build_timeline(dur, edit_meta.get('cuts', ()), fps)
        except (OSError, ValueError):
            timeline = None

    escolhidos = escolher_textos(
        transcript=transcript,
        verbatim=verbatim,
        timeline=timeline,
        min_start=10.0,
    )
    return escolhidos, scenes, timeline


def _fundo_simulado(tamanho=(W, H), face_box=None, webcam_rect=None, variante=0):
    largura, altura = tamanho
    # Fundo gradiente escuro simulando quadro de vídeo
    y_grad = np.linspace(24 + variante * 6, 46 + variante * 6, altura, dtype=np.uint8)[:, None]
    x_grad = np.linspace(0, 18, largura, dtype=np.uint8)[None, :]
    r = np.broadcast_to(y_grad, (altura, largura))
    g = np.broadcast_to(y_grad + 2, (altura, largura))
    b = np.clip(y_grad.astype(np.int16) + x_grad.astype(np.int16) + 8, 0, 255).astype(np.uint8)
    rgb = np.stack([r, g, b], axis=-1)
    img = Image.fromarray(rgb, mode='RGB').convert('RGBA')
    draw = ImageDraw.Draw(img)

    fonte_guia = resolver_fonte(26)
    if face_box is not None:
        fx, fy, fw, fh = (int(round(v)) for v in face_box)
        draw.rounded_rectangle((fx, fy, fx + fw, fy + fh), radius=18, outline=(96, 165, 250, 200), width=4)
        draw.text((fx + 14, fy + 14), 'ROSTO (sem cobrir)', font=fonte_guia, fill=(147, 197, 253, 220))
    if webcam_rect is not None:
        wx, wy, ww, wh = (int(round(v)) for v in webcam_rect)
        draw.rounded_rectangle((wx, wy, wx + ww, wy + wh), radius=14, outline=(52, 211, 153, 200), width=4)
        draw.text((wx + 14, wy + 14), 'WEBCAM', font=fonte_guia, fill=(110, 231, 183, 220))
    return img


def gerar_previa_estilo(
    destino=None,
    textos=None,
    job_id=None,
    jobs_dir=None,
    font=None,
    webcam_rect=None,
    face_box=None,
):
    """Gera PNG `1920x1080` com 3 textos de amostra para aprovação visual do estilo."""
    from video_editor import settings

    padroes = [
        dict(texto='82%', regra='numero', motivo='número forte com unidade'),
        dict(texto='INACREDITÁVEL', regra='exclamacao', motivo='destaque de frase curta exclamativa'),
        dict(texto='TEMA CENTRAL', regra='tema', motivo='termo repetido como tema'),
    ]

    scenes = None
    timeline = None
    origem_desc = 'amostras padrão'
    if job_id and not textos:
        raiz = Path(jobs_dir).expanduser().resolve() if jobs_dir else settings.JOBS_DIR
        job_dir = raiz / str(job_id)
        if not job_dir.is_dir():
            raise FileNotFoundError(f'job {job_id!r} não encontrado em {raiz}.')
        escolhidos, scenes, timeline = _ler_textos_do_job(job_dir)
        origem_desc = f'job {job_id}'
        if escolhidos:
            # Tenta diversificar regras se houver 3+ candidatos
            selecionados = []
            regras_vistas = set()
            for item in escolhidos:
                if item['regra'] not in regras_vistas:
                    selecionados.append(item)
                    regras_vistas.add(item['regra'])
                if len(selecionados) == 3:
                    break
            for item in escolhidos:
                if len(selecionados) == 3:
                    break
                if item not in selecionados:
                    selecionados.append(item)
            amostras = selecionados[:3]
        else:
            amostras = []
    elif textos:
        amostras = [
            (item if isinstance(item, dict) else dict(texto=str(item), regra='amostra', motivo='amostra informada'))
            for item in list(textos)[:3]
        ]
    else:
        amostras = []

    while len(amostras) < 3:
        amostras.append(padroes[len(amostras)])

    # Monta 3 cenas em 1920x1080 e organiza num quadro 1920x1080 (2x2 com legenda)
    painel_w, painel_h = 960, 540
    tela = Image.new('RGB', (W, H), (14, 16, 22))
    caixas_cena = [
        face_box,  # 1: terço inferior (ou face_box informada)
        face_box or (1060.0, 180.0, 460.0, 540.0),  # 2: demonstra posição ao lado do rosto
        None,  # 3: webcam no canto superior direito
    ]
    webcams_cena = [
        webcam_rect,
        None,
        webcam_rect or (1240.0, 0.0, 680.0, 366.0),
    ]
    if scenes is not None and face_box is None:
        rosto_job = caixa_rosto_da_cena(scenes, timeline=timeline)
        if rosto_job is not None:
            caixas_cena[0] = rosto_job

    posicoes_grid = [(0, 0), (painel_w, 0), (0, painel_h)]
    fonte_tag = resolver_fonte(28)

    for idx, amostra in enumerate(amostras):
        f_box = caixas_cena[idx]
        w_rect = webcams_cena[idx]
        base = _fundo_simulado((W, H), face_box=f_box, webcam_rect=w_rect, variante=idx)
        camada = build_text_layer(
            dict(
                texto=amostra['texto'],
                face_box=f_box,
                webcam_rect=w_rect,
                font=font,
            ),
            tamanho=(W, H),
        )
        comp = Image.alpha_composite(base, camada).convert('RGB')
        d_comp = ImageDraw.Draw(comp)
        rotulo = f"#{idx + 1} · {amostra.get('regra', 'amostra').upper()} · {amostra['texto'].upper()}"
        bx0, by0, bx1, by1 = d_comp.textbbox((36, 28), rotulo, font=fonte_tag)
        d_comp.rounded_rectangle((bx0 - 14, by0 - 8, bx1 + 14, by1 + 8), radius=10, fill=(10, 12, 16))
        d_comp.text((36, 28), rotulo, font=fonte_tag, fill=(226, 232, 240))

        miniatura = comp.resize((painel_w, painel_h), Image.LANCZOS)
        tela.paste(miniatura, posicoes_grid[idx])

    # Painel 4 (canto inferior direito): especificações visuais
    draw = ImageDraw.Draw(tela)
    ox, oy = painel_w, painel_h
    draw.rectangle((ox, oy, W, H), fill=(18, 21, 28))
    draw.line((painel_w, 0, painel_w, H), fill=(45, 52, 68), width=3)
    draw.line((0, painel_h, W, painel_h), fill=(45, 52, 68), width=3)

    fonte_titulo = resolver_fonte(34)
    fonte_item = resolver_fonte(22)
    draw.text((ox + 42, oy + 40), 'PRÉVIA DE ESTILO — TEXTO ANIMADO', font=fonte_titulo, fill=(248, 250, 252))
    linhas_info = [
        f'Fonte: {Path(resolver_fonte(40, fonte=font).path).name if hasattr(resolver_fonte(40, fonte=font), "path") else "sistema negrito"}',
        'Cor: branco com contorno + sombra preta, MAIÚSCULAS',
        'Posição: terço inferior ou ao lado do rosto (sem cobrir)',
        f'Animação: entrada escala {ESCALA_INICIAL:.2f}->1.00 em {ENTRADA_S:.2f}s | fade saída {SAIDA_S:.2f}s',
        f'Origem das amostras: {origem_desc}',
        'Amostras:',
    ]
    for i, a in enumerate(amostras, 1):
        linhas_info.append(f"  {i}. \"{a['texto']}\" ({a.get('motivo', '')})")
    y_cursor = oy + 104
    for linha in linhas_info:
        draw.text((ox + 42, y_cursor), linha, font=fonte_item, fill=(203, 213, 225))
        y_cursor += 38

    destino_path = Path(destino).expanduser() if destino else (Path.cwd() / 'texto-previa.png')
    destino_path = destino_path.resolve()
    destino_path.parent.mkdir(parents=True, exist_ok=True)
    tela.save(destino_path, format='PNG')
    return dict(
        arquivo=str(destino_path),
        amostras=amostras,
        tamanho=tela.size,
        origem=origem_desc,
    )
