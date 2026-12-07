"""Metadados de publicação (`<out>/<nome>-publicacao.json`).

O arquivo é escrito por uma pessoa (ou pelo Claude) depois do `produzir`. O
comando `publicacao` lê esse arquivo, cria um modelo vazio quando ele não
existe e aplica as regras do YouTube sobre os campos.
"""
import json
from datetime import datetime
from pathlib import Path

from pydantic import (
    BaseModel, ConfigDict, Field, ValidationError, field_validator,
)

from video_editor.producao.spec import format_error

IDIOMA_PADRAO = 'pt-BR'
CATEGORIA_PADRAO = 'Entretenimento'


class PublicacaoError(ValueError):
    """Erro que o usuário corrige editando o JSON (mensagem em português)."""


class Reel(BaseModel):
    """Um vídeo vertical que será publicado como Short, separado do vídeo longo."""

    model_config = ConfigDict(extra='forbid')

    arquivo: str
    titulo: str = ''
    descricao: str = ''

    @field_validator('arquivo')
    @classmethod
    def _arquivo(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazio')
        return value

    @field_validator('titulo', 'descricao')
    @classmethod
    def _texto(cls, value):
        return value.strip()


class Metadados(BaseModel):
    """Os campos que o criador cola no YouTube Studio."""

    model_config = ConfigDict(extra='forbid')

    titulo: str = ''
    descricao: str = ''
    tags: list[str] = Field(default_factory=list)
    playlist: str = ''
    agendar_para: str | None = None
    thumb: str | None = None
    idioma: str = IDIOMA_PADRAO
    categoria: str = CATEGORIA_PADRAO
    feito_para_criancas: bool = False
    conteudo_alterado_ou_sintetico: bool | None = None
    reels: list[Reel] = Field(default_factory=list)

    @field_validator('titulo', 'descricao', 'playlist')
    @classmethod
    def _texto(cls, value):
        return value.strip()

    @field_validator('idioma')
    @classmethod
    def _idioma(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazio; use o código do idioma, como "pt-BR"')
        return value

    @field_validator('categoria')
    @classmethod
    def _categoria(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazio; use uma categoria do YouTube, como "Entretenimento"')
        return value

    @field_validator('thumb')
    @classmethod
    def _thumb(cls, value):
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator('agendar_para')
    @classmethod
    def _agendar(cls, value):
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        try:
            datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            raise ValueError(
                'use uma data/hora ISO 8601, como "2026-12-10T18:00:00-03:00"'
            ) from None
        return value

    @field_validator('tags')
    @classmethod
    def _tags(cls, value):
        limpas = []
        for tag in value:
            tag = tag.strip()
            if tag:
                limpas.append(tag)
        return limpas


def modelo_vazio():
    """Metadados com os padrões do YouTube e nenhum texto preenchido."""
    return Metadados()


def escrever_metadados(caminho, dados):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(
        json.dumps(dados.model_dump(mode='json'), ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8', newline='\n',
    )
    return caminho


def carregar_metadados(caminho, criar=False):
    """Lê os metadados e devolve `(Metadados | None, criado)`.

    Com `criar=True`, a falta do arquivo gera um modelo vazio no disco. Erros de
    JSON ou de campos viram `PublicacaoError`, com mensagem em português.
    """
    caminho = Path(caminho)
    if not caminho.is_file():
        if not criar:
            return None, False
        dados = modelo_vazio()
        escrever_metadados(caminho, dados)
        return dados, True
    try:
        texto = caminho.read_text(encoding='utf-8-sig')
    except OSError as exc:
        raise PublicacaoError(f'não foi possível ler {caminho.name}: {exc}') from None
    try:
        valor = json.loads(texto)
    except json.JSONDecodeError as exc:
        raise PublicacaoError(
            f'JSON inválido em {caminho.name}: linha {exc.lineno}, '
            f'coluna {exc.colno} ({exc.msg})'
        ) from None
    if not isinstance(valor, dict):
        raise PublicacaoError(
            f'{caminho.name}: o arquivo precisa ser um objeto JSON com os campos '
            'de publicação.'
        )
    try:
        return Metadados.model_validate(valor), False
    except ValidationError as exc:
        mensagem = format_error(exc)
        if mensagem.startswith('SPEC inválido:'):
            mensagem = f'{caminho.name} inválido:' + mensagem[len('SPEC inválido:'):]
        raise PublicacaoError(mensagem) from None
