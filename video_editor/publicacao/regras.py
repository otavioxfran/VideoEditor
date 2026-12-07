"""Regras públicas do YouTube aplicadas ao pacote de publicação.

Tudo aqui é função pura (ou quase): recebe texto/caminho e devolve uma lista de
`Problema`, com `nivel` "erro" (impede publicar) ou "aviso" (só chama atenção).
Os erros e avisos são em português do Brasil.
"""
import math
import re
from dataclasses import dataclass
from pathlib import Path

LIMITE_TITULO = 100
LIMITE_DESCRICAO_BYTES = 5000
LIMITE_TAGS = 500
MIN_CAPITULOS = 3
MIN_SEGUNDOS_CAPITULO = 10.0
LIMITE_THUMB_BYTES = 2 * 1024 * 1024
LARGURA_THUMB = 1280
ALTURA_THUMB = 720
LIMITE_REEL_SEGUNDOS = 180.0

_EPSILON = 1e-6
_TOLERANCIA_16_9 = 0.01
_TOLERANCIA_REEL = 0.02
_LINHA_CAPITULO = re.compile(r'^(?:(\d{1,2}):)?(\d{1,3}):(\d{2})[ \t]+(.+)$')


@dataclass(frozen=True)
class Problema:
    nivel: str
    campo: str
    mensagem: str

    @property
    def erro(self):
        return self.nivel == 'erro'


def erro(campo, mensagem):
    return Problema('erro', campo, mensagem)


def aviso(campo, mensagem):
    return Problema('aviso', campo, mensagem)


@dataclass(frozen=True)
class Capitulo:
    t: float
    titulo: str


def formatar_tempo(segundos):
    """Segundos no padrão do YouTube (0:00, 1:23, 1:02:03)."""
    total = max(0, int(round(float(segundos))))
    horas, resto = divmod(total, 3600)
    minutos, seg = divmod(resto, 60)
    if horas:
        return f'{horas}:{minutos:02d}:{seg:02d}'
    return f'{minutos}:{seg:02d}'


def resolver(caminho, base):
    """Caminho absoluto, ou relativo à pasta do `-publicacao.json`."""
    path = Path(caminho).expanduser()
    if not path.is_absolute():
        path = Path(base) / path
    return path.resolve()


# ---- capítulos ------------------------------------------------------------

def ler_capitulos(texto):
    """Lê `<nome>-capitulos.txt` e devolve `(capítulos, problemas de leitura)`."""
    capitulos, problemas = [], []
    for numero, linha in enumerate(texto.splitlines(), 1):
        linha = linha.strip()
        if not linha:
            continue
        encontrado = _LINHA_CAPITULO.match(linha)
        if not encontrado:
            problemas.append(erro(
                'capítulos',
                f'linha {numero}: formato esperado "0:00 Título" ou '
                f'"1:02:03 Título" (recebido: {linha!r})',
            ))
            continue
        horas, minutos, segundos, titulo = encontrado.groups()
        if int(segundos) >= 60:
            problemas.append(erro(
                'capítulos', f'linha {numero}: os segundos precisam ser menores que 60'
            ))
            continue
        if horas is not None and int(minutos) >= 60:
            problemas.append(erro(
                'capítulos', f'linha {numero}: com horas, os minutos precisam ser menores que 60'
            ))
            continue
        total = int(horas or 0) * 3600 + int(minutos) * 60 + int(segundos)
        titulo = titulo.strip()
        if not titulo:
            problemas.append(erro('capítulos', f'linha {numero}: o título não pode ficar vazio'))
            continue
        capitulos.append(Capitulo(float(total), titulo))
    return capitulos, problemas


def formatar_capitulos(capitulos):
    return '\n'.join(
        f'{formatar_tempo(capitulo.t)} {capitulo.titulo}' for capitulo in capitulos
    )


def validar_capitulos(capitulos, duracao=None):
    """Regras do YouTube: 3+ capítulos, o 1º em 0:00 e 10 s ou mais por capítulo."""
    problemas = []
    if len(capitulos) < MIN_CAPITULOS:
        problemas.append(erro(
            'capítulos',
            f'o YouTube exige pelo menos {MIN_CAPITULOS} capítulos '
            f'(encontrados: {len(capitulos)})',
        ))
    if capitulos and abs(capitulos[0].t) > _EPSILON:
        problemas.append(erro(
            'capítulos',
            f'o primeiro capítulo precisa começar em 0:00 '
            f'(está em {formatar_tempo(capitulos[0].t)})',
        ))
    for anterior, atual in zip(capitulos, capitulos[1:]):
        intervalo = atual.t - anterior.t
        if intervalo <= _EPSILON:
            problemas.append(erro(
                'capítulos',
                f'o capítulo "{atual.titulo}" ({formatar_tempo(atual.t)}) precisa '
                f'vir depois de "{anterior.titulo}" ({formatar_tempo(anterior.t)})',
            ))
        elif intervalo < MIN_SEGUNDOS_CAPITULO - _EPSILON:
            problemas.append(erro(
                'capítulos',
                f'o capítulo "{atual.titulo}" tem só {intervalo:.1f} s; '
                f'o YouTube exige pelo menos {int(MIN_SEGUNDOS_CAPITULO)} s por capítulo',
            ))
    if duracao and math.isfinite(float(duracao)) and capitulos:
        ultimo = capitulos[-1]
        if ultimo.t >= float(duracao) - _EPSILON:
            problemas.append(erro(
                'capítulos',
                f'o capítulo "{ultimo.titulo}" começa em {formatar_tempo(ultimo.t)}, '
                f'depois do fim do vídeo ({formatar_tempo(duracao)})',
            ))
        elif float(duracao) - ultimo.t < MIN_SEGUNDOS_CAPITULO - _EPSILON:
            problemas.append(erro(
                'capítulos',
                f'o último capítulo começa a menos de '
                f'{int(MIN_SEGUNDOS_CAPITULO)} s do fim '
                f'({float(duracao) - ultimo.t:.1f} s)',
            ))
    return problemas


def compor_descricao(descricao, capitulos):
    """Descrição livre + linha em branco + capítulos (é isso que vai para o YouTube)."""
    partes = []
    livre = (descricao or '').strip('\n')
    if livre.strip():
        partes.append(livre.rstrip())
    if capitulos:
        partes.append(formatar_capitulos(capitulos))
    if not partes:
        return ''
    return '\n\n'.join(partes) + '\n'


# ---- título, descrição e tags --------------------------------------------

def validar_titulo(titulo):
    valor = (titulo or '').strip()
    if not valor:
        return [erro('título', 'o título não pode ficar vazio; o YouTube exige de 1 a 100 caracteres')]
    problemas = []
    if len(valor) > LIMITE_TITULO:
        problemas.append(erro(
            'título',
            f'o título tem {len(valor)} caracteres; o YouTube aceita no máximo '
            f'{LIMITE_TITULO}',
        ))
    for simbolo in ('<', '>'):
        if simbolo in valor:
            problemas.append(erro(
                'título', f'o título não pode conter "{simbolo}"'
            ))
    return problemas


def validar_descricao(texto):
    """A descrição que vai ser colada (já com os capítulos) tem limite em bytes."""
    texto = texto or ''
    problemas = []
    tamanho = len(texto.encode('utf-8'))
    if tamanho > LIMITE_DESCRICAO_BYTES:
        problemas.append(erro(
            'descrição',
            f'a descrição (com os capítulos) tem {tamanho} bytes; o YouTube aceita '
            f'no máximo {LIMITE_DESCRICAO_BYTES}',
        ))
    for simbolo in ('<', '>'):
        if simbolo in texto:
            problemas.append(erro(
                'descrição', f'a descrição não pode conter "{simbolo}"'
            ))
    return problemas


def custo_tag(tag):
    """O YouTube conta uma tag com espaço como se ela estivesse entre aspas."""
    return len(tag) + (2 if ' ' in tag else 0)


def custo_tags(tags):
    # As vírgulas entre as tags também entram no limite de 500 do YouTube.
    return sum(custo_tag(tag) for tag in tags) + max(0, len(tags) - 1)


def validar_tags(tags):
    total = custo_tags(tags)
    if total > LIMITE_TAGS:
        return [erro(
            'tags',
            f'as tags somam {total} caracteres na contagem do YouTube '
            f'(tag com espaço conta com aspas); o máximo é {LIMITE_TAGS}',
        )]
    return []


def _normalizar(texto):
    texto = (texto or '').casefold()
    texto = re.sub(r'[^0-9a-záàâãéêíóôõúüç]+', ' ', texto)
    return ' '.join(texto.split())


def sugerir_titulo_na_descricao(titulo, descricao):
    """Sugestão (nunca erro): repetir o título nas primeiras linhas da descrição."""
    alvo = _normalizar(titulo)
    if not alvo:
        return []
    linhas = [linha for linha in (descricao or '').splitlines() if linha.strip()][:3]
    texto = _normalizar(' '.join(linhas))
    if not texto:
        return [aviso(
            'descrição',
            'sugestão: repita o título (ou parte dele) na primeira linha da descrição',
        )]
    if alvo in texto:
        return []
    # "Parte dele": um trecho contínuo com pelo menos metade das palavras do título (mínimo 3).
    palavras = alvo.split()
    minimo = max(3, -(-len(palavras) // 2))
    texto_marcado = f' {texto} '
    for tamanho in range(len(palavras), minimo - 1, -1):
        for inicio in range(len(palavras) - tamanho + 1):
            if f" {' '.join(palavras[inicio:inicio + tamanho])} " in texto_marcado:
                return []
    for linha in linhas:
        normal = _normalizar(linha)
        if len(normal) >= 4 and normal in alvo:
            return []
    return [aviso(
        'descrição',
        'sugestão: o título não aparece nas primeiras linhas da descrição; '
        'repetir o título (ou parte dele) ali ajuda na busca',
    )]


# ---- thumb ----------------------------------------------------------------

def analisar_imagem(caminho):
    """Devolve `(formato, largura, altura)` ou levanta `ValueError`."""
    from PIL import Image

    try:
        with Image.open(caminho) as imagem:
            imagem.load()
            return imagem.format, imagem.width, imagem.height
    except Exception as exc:  # Pillow levanta tipos variados para arquivo inválido
        raise ValueError(f'não foi possível abrir a imagem: {exc}') from None


def validar_thumb_origem(caminho):
    """Confere a imagem escolhida; dimensões/tamanho fora do padrão viram aviso.

    A conversão para JPEG 1280x720 abaixo de 2 MB é feita por `converter_thumb`
    na hora de montar o pacote.
    """
    caminho = Path(caminho)
    if caminho.suffix.lower() not in ('.jpg', '.jpeg', '.png'):
        return [erro(
            'thumb',
            f'a thumb precisa ser JPG ou PNG (recebido: {caminho.suffix or "sem extensão"})',
        )]
    try:
        formato, largura, altura = analisar_imagem(caminho)
    except ValueError as exc:
        return [erro('thumb', f'{caminho.name}: {exc}')]
    if formato not in ('JPEG', 'PNG'):
        return [erro(
            'thumb', f'{caminho.name} está em {formato or "formato desconhecido"}; use JPG ou PNG'
        )]
    problemas = []
    proporcao = largura / altura if altura else 0
    if abs(proporcao - 16 / 9) > _TOLERANCIA_16_9:
        problemas.append(aviso(
            'thumb',
            f'{caminho.name} não é 16:9 ({largura}x{altura}); será recortada para 1280x720',
        ))
    elif (largura, altura) != (LARGURA_THUMB, ALTURA_THUMB):
        problemas.append(aviso(
            'thumb',
            f'{caminho.name} é {largura}x{altura}; será redimensionada para 1280x720',
        ))
    tamanho = caminho.stat().st_size
    if tamanho > LIMITE_THUMB_BYTES:
        problemas.append(aviso(
            'thumb',
            f'{caminho.name} tem {tamanho / (1024 * 1024):.1f} MB; '
            'será recompactada para ficar abaixo de 2 MB',
        ))
    return problemas


def converter_thumb(origem, destino):
    """Grava a thumb escolhida como JPEG 1280x720 com menos de 2 MB."""
    from PIL import Image, ImageOps

    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(origem) as aberta:
        imagem = aberta.convert('RGB')
        if imagem.size != (LARGURA_THUMB, ALTURA_THUMB):
            imagem = ImageOps.fit(
                imagem, (LARGURA_THUMB, ALTURA_THUMB),
                method=Image.Resampling.LANCZOS,
            )
        for qualidade in (92, 85, 78, 70, 60, 50):
            imagem.save(destino, format='JPEG', quality=qualidade, optimize=True)
            if destino.stat().st_size <= LIMITE_THUMB_BYTES:
                break
    return destino


def validar_thumb_final(caminho):
    caminho = Path(caminho)
    if not caminho.is_file():
        return [erro('thumb', f'thumb não foi gerada: {caminho.name}')]
    problemas = []
    tamanho = caminho.stat().st_size
    if tamanho > LIMITE_THUMB_BYTES:
        problemas.append(erro(
            'thumb',
            f'a thumb final tem {tamanho / (1024 * 1024):.1f} MB; '
            'o YouTube aceita até 2 MB',
        ))
    try:
        formato, largura, altura = analisar_imagem(caminho)
    except ValueError as exc:
        return problemas + [erro('thumb', f'{caminho.name}: {exc}')]
    if formato != 'JPEG':
        problemas.append(erro(
            'thumb', f'a thumb final precisa ser JPEG (está em {formato or "formato desconhecido"})'
        ))
    if (largura, altura) != (LARGURA_THUMB, ALTURA_THUMB):
        problemas.append(erro(
            'thumb', f'a thumb final precisa ter 1280x720 (está {largura}x{altura})'
        ))
    return problemas


# ---- reels ----------------------------------------------------------------

def validar_reels(reels, base, probe):
    """Arquivo existe, vertical 9:16, até 3 minutos e título de até 100 caracteres."""
    problemas = []
    for indice, reel in enumerate(reels or (), 1):
        rotulo = f'reel {indice}'
        if not reel.titulo:
            problemas.append(aviso(
                rotulo, 'sem título; preencha "titulo" para o Short não sair sem nome'
            ))
        elif len(reel.titulo) > LIMITE_TITULO:
            problemas.append(erro(
                rotulo,
                f'o título tem {len(reel.titulo)} caracteres; o máximo é {LIMITE_TITULO}',
            ))
        caminho = resolver(reel.arquivo, base)
        if not caminho.is_file():
            problemas.append(erro(rotulo, f'arquivo não encontrado: {caminho}'))
            continue
        try:
            info = probe(caminho)
        except Exception as exc:  # probe injetado nos testes e media.probe no uso real
            problemas.append(erro(rotulo, f'não foi possível medir {caminho.name}: {exc}'))
            continue
        if not isinstance(info, dict) or not info:
            problemas.append(erro(rotulo, f'não foi possível medir {caminho.name}'))
            continue
        largura, altura = info.get('width'), info.get('height')
        if not largura or not altura:
            problemas.append(erro(
                rotulo, f'não foi possível medir a orientação de {caminho.name}'
            ))
        elif altura <= largura or abs(largura / altura - 9 / 16) > _TOLERANCIA_REEL:
            problemas.append(erro(
                rotulo,
                f'{caminho.name} precisa ser vertical 9:16 '
                f'(medido: {largura}x{altura})',
            ))
        duracao = info.get('duration')
        if duracao is None:
            problemas.append(erro(rotulo, f'não foi possível medir a duração de {caminho.name}'))
        else:
            try:
                duracao = float(duracao)
            except (TypeError, ValueError):
                problemas.append(erro(
                    rotulo, f'não foi possível medir a duração de {caminho.name}'
                ))
            else:
                if duracao > LIMITE_REEL_SEGUNDOS + _EPSILON:
                    problemas.append(erro(
                        rotulo,
                        f'{caminho.name} tem {formatar_tempo(duracao)}; '
                        f'o YouTube aceita no máximo 3:00',
                    ))
    return problemas
