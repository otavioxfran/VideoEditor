"""Orquestra o `publicacao montar|status`: lê a saída do `produzir`, valida e
monta `<out>/<nome>-publicar/` com o que será colado no YouTube Studio.

Nada é enviado e nada usa a rede. O `probe` do vídeo pode ser injetado nos testes.
"""
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from video_editor import media
from video_editor.producao.spec import SpecError, load_spec

from .checklist import montar_checklist
from .regras import (
    aviso, compor_descricao, erro, formatar_tempo, ler_capitulos, resolver,
    sugerir_titulo_na_descricao, validar_capitulos, validar_descricao,
    validar_reels, validar_tags, validar_thumb_final, validar_thumb_origem,
    validar_titulo, converter_thumb,
)
from .spec import (
    Metadados, PublicacaoError, carregar_metadados,
)

TOLERANCIA_DURACAO = 1.0
ARQUIVOS_GERADOS = (
    'video.mp4', 'thumb.jpg', 'titulo.txt', 'descricao.txt', 'tags.txt',
    'CHECKLIST.md',
)


@dataclass(frozen=True)
class Caminhos:
    """Os arquivos que o `produzir` deixa em `<out>` para um vídeo."""

    out: Path
    nome: str

    @classmethod
    def em(cls, out, nome):
        return cls(Path(out), str(nome))

    @property
    def final(self):
        return self.out / f'{self.nome}-final.mp4'

    @property
    def srt(self):
        return self.out / f'{self.nome}.srt'

    @property
    def capitulos(self):
        return self.out / f'{self.nome}-capitulos.txt'

    @property
    def producao(self):
        return self.out / f'{self.nome}-producao.json'

    @property
    def thumbs(self):
        return self.out / f'{self.nome}-thumbs'

    @property
    def metadados(self):
        return self.out / f'{self.nome}-publicacao.json'

    @property
    def pacote(self):
        return self.out / f'{self.nome}-publicar'


@dataclass
class Resultado:
    caminhos: Caminhos
    metadados: Metadados | None
    capitulos: list = field(default_factory=list)
    descricao: str = ''
    problemas: list = field(default_factory=list)
    duracao: float | None = None
    thumb: Path | None = None
    estado: dict | None = None
    pacote_gerado: Path | None = None

    @property
    def erros(self):
        return [problema for problema in self.problemas if problema.erro]

    @property
    def avisos(self):
        return [problema for problema in self.problemas if not problema.erro]


# ---- leitura do estado da produção ---------------------------------------

def ler_estado(caminho):
    try:
        valor = json.loads(Path(caminho).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    return valor if isinstance(valor, dict) else None


def _duracao_registrada(estado):
    etapas = (estado or {}).get('etapas') or {}
    for nome in ('acabar', 'exportar'):
        resultado = (etapas.get(nome) or {}).get('resultado') or {}
        valor = resultado.get('duracao_s')
        if valor is None:
            continue
        try:
            return float(valor)
        except (TypeError, ValueError):
            continue
    return None


def _primeiro_numero(valor):
    if isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return int(valor)
    encontrado = re.search(r'\d+', str(valor))
    return int(encontrado.group()) if encontrado else None


def _alertas_auditoria(estado):
    """Lista `(tipo, quantidade)` dos alertas; None se a auditoria não concluiu.

    Com o resultado da triagem (`<nome>-auditoria.json`), conta só os itens `a revisar`
    (confirmados + incertos). Sem o arquivo (auditoria antiga), usa as contagens do relatório.
    """
    if not estado:
        return None
    registro = (estado.get('etapas') or {}).get('auditar') or {}
    if registro.get('status') != 'ok':
        return None
    itens_json = (registro.get('artefatos') or {}).get('itens_json')
    if not itens_json:
        relatorio = (registro.get('artefatos') or {}).get('relatorio')
        if relatorio:
            itens_json = str(Path(relatorio).with_suffix('.json'))
    if itens_json and Path(itens_json).is_file():
        try:
            dado = json.loads(Path(itens_json).read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            dado = None
        if isinstance(dado, dict) and isinstance(dado.get('resumo'), list):
            alertas = []
            for linha in dado['resumo']:
                numero = _primeiro_numero(linha.get('a_revisar'))
                if numero:
                    alertas.append((str(linha.get('item') or '?'), numero))
            return alertas
    contagens = (
        (registro.get('resultado') or {}).get('contagens')
        or (registro.get('artefatos') or {}).get('contagens')
        or {}
    )
    alertas = []
    for tipo, valor in contagens.items():
        numero = _primeiro_numero(valor)
        if numero:
            alertas.append((str(tipo), numero))
    return alertas


def _medir(caminho, probe):
    try:
        info = probe(Path(caminho))
    except Exception as exc:  # probe injetado ou media.probe (FFmpeg)
        return None, f'não foi possível medir {Path(caminho).name}: {exc}'
    if not isinstance(info, dict) or not info:
        return None, f'não foi possível medir {Path(caminho).name}'
    return info, None


# ---- análise --------------------------------------------------------------

def analisar(caminhos, probe, criar=False, log=print):
    """Lê tudo, aplica as regras e devolve um `Resultado` (sem escrever o pacote)."""
    problemas = []
    estado = ler_estado(caminhos.producao)
    if not caminhos.producao.is_file():
        problemas.append(aviso(
            'produção',
            f'{caminhos.producao.name} não encontrado; a duração e a auditoria '
            'não foram conferidas',
        ))
    elif estado is None:
        problemas.append(aviso(
            'produção',
            f'não foi possível ler {caminhos.producao.name}; a duração e a '
            'auditoria não foram conferidas',
        ))

    try:
        metadados, criado = carregar_metadados(caminhos.metadados, criar=criar)
    except PublicacaoError as exc:
        return Resultado(
            caminhos=caminhos, metadados=None, estado=estado,
            problemas=problemas + [erro('metadados', str(exc))],
        )
    if metadados is None:
        problemas.append(erro(
            'metadados',
            f'metadados não encontrados: {caminhos.metadados.name}; '
            'rode "publicacao montar" para criar o modelo',
        ))
        return Resultado(caminhos=caminhos, metadados=None, estado=estado,
                         problemas=problemas)
    if criado:
        log(
            f'[{caminhos.nome}] aviso: {caminhos.metadados.name} não existia; '
            'criei um modelo com campos vazios para você preencher.'
        )
        problemas.append(aviso(
            'metadados',
            f'criei {caminhos.metadados.name} com campos vazios; preencha antes de publicar',
        ))

    # vídeo final e duração registrada pelo produzir
    duracao = None
    registrada = _duracao_registrada(estado)
    if not caminhos.final.is_file():
        problemas.append(erro('vídeo', f'vídeo final não encontrado: {caminhos.final}'))
    else:
        info, falha = _medir(caminhos.final, probe)
        if falha:
            problemas.append(erro('vídeo', falha))
        else:
            try:
                duracao = float(info['duration'])
            except (KeyError, TypeError, ValueError):
                duracao = None
            if not duracao or duracao <= 0:
                duracao = None
                problemas.append(erro(
                    'vídeo', f'não foi possível medir a duração de {caminhos.final.name}'
                ))
            elif registrada is None:
                if estado is not None:
                    problemas.append(aviso(
                        'vídeo',
                        f'{caminhos.producao.name} não registra a duração final; '
                        'confira se o vídeo é o certo',
                    ))
            elif abs(duracao - registrada) > TOLERANCIA_DURACAO:
                problemas.append(erro(
                    'vídeo',
                    f'a duração do final ({formatar_tempo(duracao)}) não bate com '
                    f'{caminhos.producao.name} ({formatar_tempo(registrada)})',
                ))

    # capítulos (o comando anexa ao fim da descrição)
    capitulos = []
    if not caminhos.capitulos.is_file():
        problemas.append(erro(
            'capítulos', f'capítulos não encontrados: {caminhos.capitulos.name}'
        ))
    else:
        try:
            texto = caminhos.capitulos.read_text(encoding='utf-8-sig')
        except OSError as exc:
            problemas.append(erro(
                'capítulos',
                f'não foi possível ler {caminhos.capitulos.name}: {exc}',
            ))
        else:
            capitulos, leitura = ler_capitulos(texto)
            problemas.extend(leitura)
            problemas.extend(validar_capitulos(capitulos, duracao))

    descricao = compor_descricao(metadados.descricao, capitulos)
    problemas.extend(validar_titulo(metadados.titulo))
    problemas.extend(validar_descricao(descricao))
    problemas.extend(validar_tags(metadados.tags))
    problemas.extend(sugerir_titulo_na_descricao(metadados.titulo, metadados.descricao))

    if metadados.conteudo_alterado_ou_sintetico is None:
        problemas.append(erro(
            'conteúdo alterado',
            'preencha "conteudo_alterado_ou_sintetico" com true ou false; '
            'o YouTube exige essa resposta para publicar',
        ))

    alertas = _alertas_auditoria(estado)
    if estado is not None:
        if alertas is None:
            problemas.append(aviso(
                'auditoria',
                'a auditoria ainda não concluiu no -producao.json; revise os '
                'alertas antes de publicar',
            ))
        elif alertas:
            total = sum(quantidade for _, quantidade in alertas)
            tipos = ', '.join(f'{tipo} ({quantidade})' for tipo, quantidade in alertas[:6])
            if len(alertas) > 6:
                tipos += f' e mais {len(alertas) - 6}'
            problemas.append(aviso(
                'auditoria',
                f'a auditoria tem {total} alerta(s) não revisado(s): {tipos}',
            ))

    thumb = None
    if not metadados.thumb:
        problemas.append(aviso(
            'thumb',
            f'nenhuma thumb escolhida; escolha uma em {caminhos.thumbs.name}/ '
            'e preencha "thumb" no -publicacao.json',
        ))
    else:
        thumb = resolver(metadados.thumb, caminhos.metadados.parent)
        if not thumb.is_file():
            # Aceita também só o nome do arquivo dentro de <nome>-thumbs/.
            alternativa = resolver(metadados.thumb, caminhos.thumbs)
            if alternativa.is_file():
                thumb = alternativa
        if not thumb.is_file():
            problemas.append(erro('thumb', f'thumb não encontrada: {thumb}'))
        else:
            problemas.extend(validar_thumb_origem(thumb))

    problemas.extend(validar_reels(
        metadados.reels, caminhos.metadados.parent, probe
    ))

    return Resultado(
        caminhos=caminhos,
        metadados=metadados,
        capitulos=capitulos,
        descricao=descricao,
        problemas=problemas,
        duracao=duracao,
        thumb=thumb,
        estado=estado,
    )


# ---- geração do pacote ----------------------------------------------------

def _limpar_gerados(pacote):
    for nome in ARQUIVOS_GERADOS:
        (pacote / nome).unlink(missing_ok=True)
    for antigo in pacote.glob('legenda.*.srt'):
        antigo.unlink(missing_ok=True)


def _ligar_ou_copiar(origem, destino):
    """Hardlink quando o sistema deixa; cópia quando ele falha (outro volume etc.)."""
    try:
        destino.unlink()
    except FileNotFoundError:
        pass
    try:
        os.link(origem, destino)
    except OSError:
        shutil.copy2(origem, destino)


def _copiar_video(resultado):
    caminhos = resultado.caminhos
    if not caminhos.final.is_file():
        return
    try:
        _ligar_ou_copiar(caminhos.final, caminhos.pacote / 'video.mp4')
    except OSError as exc:
        resultado.problemas.append(erro(
            'vídeo', f'não foi possível copiar o vídeo para o pacote: {exc}'
        ))


def _copiar_legenda(resultado):
    caminhos = resultado.caminhos
    if not caminhos.srt.is_file():
        return
    destino = caminhos.pacote / f'legenda.{resultado.metadados.idioma}.srt'
    try:
        shutil.copyfile(caminhos.srt, destino)
    except OSError as exc:
        resultado.problemas.append(erro(
            'legenda', f'não foi possível copiar a legenda: {exc}'
        ))


def _converter_thumb(resultado):
    if resultado.thumb is None or not resultado.thumb.is_file():
        return
    destino = resultado.caminhos.pacote / 'thumb.jpg'
    try:
        converter_thumb(resultado.thumb, destino)
    except Exception as exc:  # Pillow levanta tipos variados
        resultado.problemas.append(erro(
            'thumb', f'não foi possível converter a thumb: {exc}'
        ))
        return
    resultado.problemas.extend(validar_thumb_final(destino))


def _escrever_textos(resultado):
    pacote = resultado.caminhos.pacote
    metadados = resultado.metadados
    titulo = metadados.titulo.strip()
    (pacote / 'titulo.txt').write_text(
        titulo + '\n' if titulo else '', encoding='utf-8', newline='\n'
    )
    (pacote / 'descricao.txt').write_text(
        resultado.descricao, encoding='utf-8', newline='\n'
    )
    tags = metadados.tags
    (pacote / 'tags.txt').write_text(
        ', '.join(tags) + ('\n' if tags else ''), encoding='utf-8', newline='\n'
    )


def gerar_pacote(resultado):
    """Cria `<nome>-publicar/` e devolve a pasta; acrescenta problemas ao resultado."""
    pacote = resultado.caminhos.pacote
    pacote.mkdir(parents=True, exist_ok=True)
    _limpar_gerados(pacote)
    _copiar_video(resultado)
    _copiar_legenda(resultado)
    _converter_thumb(resultado)
    _escrever_textos(resultado)
    (pacote / 'CHECKLIST.md').write_text(
        montar_checklist(resultado), encoding='utf-8', newline='\n'
    )
    resultado.pacote_gerado = pacote
    return pacote


# ---- comandos -------------------------------------------------------------

def _relatar(resultado, log=print):
    nome = resultado.caminhos.nome
    if not resultado.problemas:
        log(f'[{nome}] pacote pronto: {resultado.pacote_gerado}')
        return
    situacao = f'{len(resultado.erros)} erro(s)' if resultado.erros else 'pronto'
    pacote = (
        str(resultado.pacote_gerado) if resultado.pacote_gerado
        else 'não gerado (veja os erros)'
    )
    log(
        f'[{nome}] pacote: {pacote} · {situacao}, '
        f'{len(resultado.avisos)} aviso(s)'
    )
    for problema in resultado.problemas:
        rotulo = 'erro' if problema.erro else 'aviso'
        log(f'  {rotulo} [{problema.campo}]: {problema.mensagem}')


def montar(spec_path, only=None, out=None, probe=None, log=print):
    """`python cli.py publicacao montar SPEC [--only ...]`. Devolve o código de saída."""
    try:
        spec = load_spec(spec_path)
        videos = spec.select(only)
    except SpecError as exc:
        print(f'Erro: {exc}', file=sys.stderr)
        return 2
    destino = spec.caminho_out(out)
    try:
        destino.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(
            f'Erro: não foi possível criar a pasta de saída {destino}: {exc}',
            file=sys.stderr,
        )
        return 1

    medir = probe or media.probe
    falhas = 0
    for video in videos:
        caminhos = Caminhos.em(destino, video.nome)
        resultado = analisar(caminhos, medir, criar=True, log=log)
        if resultado.metadados is not None:
            try:
                gerar_pacote(resultado)
            except OSError as exc:
                resultado.problemas.append(erro(
                    'pacote', f'não foi possível gravar o pacote: {exc}'
                ))
        _relatar(resultado, log=log)
        if resultado.erros:
            falhas += 1
    if falhas:
        print(
            f'{falhas} vídeo(s) com pendências; corrija e rode de novo.',
            file=sys.stderr,
        )
        return 1
    return 0


def _situacao(resultado):
    if resultado.erros:
        campos = list(dict.fromkeys(problema.campo for problema in resultado.erros))
        return 'falta ' + ', '.join(campos)
    if resultado.avisos:
        return f'pronto ({len(resultado.avisos)} aviso(s))'
    return 'pronto'


def _imprimir_tabela(linhas):
    largura = max([len('Vídeo')] + [len(nome) for nome, _ in linhas])
    print(f'{"Vídeo":<{largura}}  Situação')
    print(f'{"-" * largura}  {"-" * 8}')
    for nome, situacao in linhas:
        print(f'{nome:<{largura}}  {situacao}')


def status(spec_path, only=None, out=None, probe=None, log=print):
    """`python cli.py publicacao status SPEC [--only ...]`: tabela, sem gerar nada."""
    try:
        spec = load_spec(spec_path)
        videos = spec.select(only)
    except SpecError as exc:
        print(f'Erro: {exc}', file=sys.stderr)
        return 2
    destino = spec.caminho_out(out)
    medir = probe or media.probe
    linhas = []
    for video in videos:
        caminhos = Caminhos.em(destino, video.nome)
        resultado = analisar(caminhos, medir, criar=False)
        linhas.append((video.nome, _situacao(resultado)))
        for problema in resultado.erros:
            log(f'[{video.nome}] erro [{problema.campo}]: {problema.mensagem}')
    _imprimir_tabela(linhas)
    return 0
