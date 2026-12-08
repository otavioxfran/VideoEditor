"""SPEC do acabamento: vídeos, ganchos, cartão, desespelho e capítulos."""
import json
import math
import re
from pathlib import Path

from pydantic import (
    BaseModel, ConfigDict, Field, PrivateAttr, ValidationError, field_validator,
    model_validator,
)

from video_editor import settings

DEFAULT_OUT = Path.home() / 'Videos' / 'Editados' / 'v2'
ID_PATTERN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]*$')


class SpecError(ValueError):
    """A SPEC that the user can fix by editing the JSON (message in Portuguese)."""


class Capitulo(BaseModel):
    model_config = ConfigDict(extra='forbid')

    t: float
    titulo: str

    @field_validator('t')
    @classmethod
    def _tempo(cls, value):
        if not math.isfinite(value) or value < 0:
            raise ValueError('precisa ser um número finito maior ou igual a zero')
        return float(value)

    @field_validator('titulo')
    @classmethod
    def _titulo(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazio')
        return value


class Video(BaseModel):
    model_config = ConfigDict(extra='forbid')

    @model_validator(mode='before')
    @classmethod
    def _ignorar_removidas(cls, dados):
        # `cor` saiu em dez/2026 (a cor fica no CapCut); SPECs antigos seguem valendo.
        if isinstance(dados, dict):
            return {k: v for k, v in dados.items() if k != 'cor'}
        return dados

    nome: str
    job: str
    gancho: list[tuple[float, float]] = Field(default_factory=list)
    cartao: str | None = None
    desespelhar: list[tuple[float, float]] = Field(default_factory=list)
    capitulos: list[Capitulo] = Field(default_factory=list)
    whoosh: bool = True

    @field_validator('nome')
    @classmethod
    def _nome(cls, value):
        value = value.strip()
        if not ID_PATTERN.match(value):
            raise ValueError('use apenas letras, números, "_" e "-" (sem espaços ou barras)')
        return value

    @field_validator('job')
    @classmethod
    def _job(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazio')
        if not ID_PATTERN.match(value):
            raise ValueError('use o id da pasta em jobs/ (sem espaços ou barras)')
        return value

    @field_validator('cartao')
    @classmethod
    def _cartao(cls, value):
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError('use um caminho de arquivo ou null')
        return value

    @field_validator('gancho', 'desespelhar')
    @classmethod
    def _trechos(cls, value):
        for index, (inicio, fim) in enumerate(value, 1):
            if not math.isfinite(inicio) or not math.isfinite(fim):
                raise ValueError(f'trecho {index} precisa de tempos finitos')
            if inicio < 0:
                raise ValueError(f'trecho {index}: o início não pode ser negativo')
            if fim <= inicio:
                raise ValueError(f'trecho {index}: o fim precisa ser maior que o início')
        return [(float(inicio), float(fim)) for inicio, fim in value]

    @model_validator(mode='after')
    def _desespelhos_sem_sobreposicao(self):
        ordered = sorted(self.desespelhar)
        for (_, fim), (inicio, _) in zip(ordered, ordered[1:]):
            if inicio < fim - 1e-9:
                raise ValueError(
                    f'vídeo {self.nome}: trechos de desespelhar não podem se sobrepor'
                )
        return self


class Spec(BaseModel):
    """Validated SPEC plus the folder used to resolve relative paths."""

    model_config = ConfigDict(extra='forbid')

    jobs: str | None = None
    videos: list[Video] = Field(min_length=1)

    _base: Path = PrivateAttr(default=Path('.'))

    @field_validator('jobs')
    @classmethod
    def _jobs(cls, value):
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode='after')
    def _nomes_unicos(self):
        vistos = set()
        for video in self.videos:
            if video.nome in vistos:
                raise ValueError(f'vídeo {video.nome}: nome repetido no SPEC')
            vistos.add(video.nome)
        return self

    @property
    def base(self):
        return self._base

    def jobs_dir(self):
        root = Path(self.jobs).expanduser() if self.jobs else settings.JOBS_DIR
        return root if root.is_absolute() else (self._base / root).resolve()

    def caminho_cartao(self, video):
        if not video.cartao:
            return None
        path = Path(video.cartao).expanduser()
        return path if path.is_absolute() else (self._base / path).resolve()

    def select(self, only=None):
        if not only:
            return list(self.videos)
        pedidos = []
        for item in only:
            for part in str(item).split(','):
                part = part.strip()
                if part and part not in pedidos:
                    pedidos.append(part)
        conhecidos = [video.nome for video in self.videos]
        desconhecidos = [item for item in pedidos if item not in conhecidos]
        if desconhecidos:
            raise SpecError(
                'vídeo não existe no SPEC: ' + ', '.join(desconhecidos)
                + '. Disponíveis: ' + ', '.join(conhecidos)
            )
        ordem = {video.nome: index for index, video in enumerate(self.videos)}
        escolhidos = [video for video in self.videos if video.nome in pedidos]
        return sorted(escolhidos, key=lambda video: ordem[video.nome])


_MENSAGENS = {
    'missing': 'campo obrigatório ausente',
    'extra_forbidden': 'campo desconhecido',
    'string_type': 'precisa ser texto',
    'float_type': 'precisa ser numérico',
    'int_type': 'precisa ser número inteiro',
    'bool_type': 'precisa ser verdadeiro ou falso',
    'list_type': 'precisa ser uma lista',
    'tuple_type': 'precisa ser uma lista [início, fim]',
    'dict_type': 'precisa ser um objeto',
    'model_type': 'precisa ser um objeto',
    'model_attributes_type': 'precisa ser um objeto',
    'string_too_short': 'não pode ficar vazio',
    'too_short': 'lista vazia ou com menos itens que o esperado',
    'too_long': 'lista com itens demais',
    'json_invalid': 'JSON inválido',
}


def format_error(exc):
    """Pydantic errors with the field path and short Portuguese explanations."""
    linhas = []
    for erro in exc.errors():
        local = '.'.join(str(item) for item in erro['loc']) or 'SPEC'
        mensagem = erro.get('msg', '')
        if mensagem.startswith('Value error, '):
            mensagem = mensagem[len('Value error, '):]
        traduzida = _MENSAGENS.get(erro['type'])
        if traduzida and erro['type'] != 'value_error':
            mensagem = traduzida
        if any(part in ('gancho', 'desespelhar') for part in erro['loc']):
            if erro['type'] in ('too_short', 'too_long', 'tuple_type'):
                mensagem = 'cada trecho precisa ser [início, fim]'
        linhas.append(f'- {local}: {mensagem}')
    return 'SPEC inválido:\n' + '\n'.join(linhas)


def load_spec(path):
    source = Path(path).expanduser().resolve()
    try:
        texto = source.read_text(encoding='utf-8-sig')
    except FileNotFoundError:
        raise SpecError(f'SPEC não encontrado: {source}') from None
    except OSError as exc:
        raise SpecError(f'não foi possível ler o SPEC {source}: {exc}') from None
    try:
        data = json.loads(texto)
    except json.JSONDecodeError as exc:
        raise SpecError(
            f'JSON inválido em {source.name}: linha {exc.lineno}, coluna {exc.colno} ({exc.msg})'
        ) from None
    if not isinstance(data, dict):
        raise SpecError('SPEC inválido: o arquivo precisa ser um objeto JSON.')
    try:
        spec = Spec.model_validate(data)
    except ValidationError as exc:
        raise SpecError(format_error(exc)) from None
    spec._base = source.parent
    return spec
