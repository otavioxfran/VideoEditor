"""The reels SPEC: recordings, windows in the main video and the hook of each reel."""
import json
import math
import re
from pathlib import Path

from pydantic import (
    BaseModel, ConfigDict, Field, PrivateAttr, ValidationError, field_validator,
    model_validator,
)

from video_editor import settings

DEFAULT_OUT = Path.home() / 'Videos' / 'Editados' / 'Reels'
ID_PATTERN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]*$')
MODELOS = ('A', 'B', 'C')


class SpecError(ValueError):
    """A SPEC that the user can fix by editing the JSON (message in Portuguese)."""


class ReelError(RuntimeError):
    """A reel could not be rendered (message in Portuguese)."""


class Gravacao(BaseModel):
    model_config = ConfigDict(extra='forbid')

    job: str = Field(min_length=1, description='Pasta do job em jobs/')
    camera: str = Field(min_length=1, description='Arquivo da câmera')
    offset: float = 0.0

    @field_validator('job', 'camera')
    @classmethod
    def _texto(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazio')
        return value

    @field_validator('offset')
    @classmethod
    def _offset(cls, value):
        if not math.isfinite(value):
            raise ValueError('precisa ser finito')
        return value


class Reel(BaseModel):
    model_config = ConfigDict(extra='forbid')

    id: str
    gravacao: str = Field(min_length=1)
    janelas: list[tuple[float, float]] = Field(min_length=1)
    gancho: list[str] = Field(min_length=1, max_length=2)
    molde: str = 'A'

    @field_validator('id')
    @classmethod
    def _id(cls, value):
        value = value.strip()
        if not ID_PATTERN.match(value):
            raise ValueError('use apenas letras, números, "_" e "-" (sem espaços ou barras)')
        return value

    @field_validator('gravacao')
    @classmethod
    def _gravacao(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazio')
        return value

    @field_validator('janelas')
    @classmethod
    def _janelas(cls, value):
        for index, (inicio, fim) in enumerate(value):
            if not math.isfinite(inicio) or not math.isfinite(fim):
                raise ValueError(f'janela {index + 1} precisa de tempos finitos')
            if inicio < 0:
                raise ValueError(f'janela {index + 1}: o início não pode ser negativo')
            if fim <= inicio:
                raise ValueError(f'janela {index + 1}: o fim precisa ser maior que o início')
        return value

    @field_validator('gancho')
    @classmethod
    def _gancho(cls, value):
        linhas = [linha.strip() for linha in value]
        if any(not linha for linha in linhas):
            raise ValueError('as linhas do gancho não podem ficar vazias')
        return linhas

    @field_validator('molde')
    @classmethod
    def _molde(cls, value):
        value = value.strip().upper()
        if value not in MODELOS:
            raise ValueError('use um dos moldes A, B ou C')
        return value


class Spec(BaseModel):
    """Validated SPEC plus the folder used to resolve relative paths."""

    model_config = ConfigDict(extra='forbid')

    gravacoes: dict[str, Gravacao] = Field(min_length=1)
    reels: list[Reel] = Field(min_length=1)
    jobs: str | None = None
    assinatura: str | None = None

    _base: Path = PrivateAttr(default=Path('.'))

    @model_validator(mode='after')
    def _referencias(self):
        vistos = set()
        for indice, reel in enumerate(self.reels):
            if reel.id in vistos:
                raise ValueError(f'reel {reel.id}: id repetido no SPEC')
            vistos.add(reel.id)
            if reel.gravacao not in self.gravacoes:
                raise ValueError(
                    f'reel {reel.id}: gravação {reel.gravacao!r} não existe em "gravacoes"'
                )
        return self

    @property
    def base(self):
        return self._base

    def camera_path(self, gravacao):
        path = Path(gravacao.camera).expanduser()
        return path if path.is_absolute() else (self._base / path).resolve()

    def jobs_dir(self):
        root = Path(self.jobs).expanduser() if self.jobs else settings.JOBS_DIR
        return root if root.is_absolute() else (self._base / root).resolve()

    def job_dir(self, gravacao):
        return self.jobs_dir() / gravacao.job

    def select(self, only=None):
        if not only:
            return list(self.reels)
        pedidos = []
        for item in only:
            for part in str(item).split(','):
                part = part.strip()
                if part and part not in pedidos:
                    pedidos.append(part)
        conhecidos = [reel.id for reel in self.reels]
        desconhecidos = [item for item in pedidos if item not in conhecidos]
        if desconhecidos:
            raise SpecError(
                'reel não existe no SPEC: ' + ', '.join(desconhecidos)
                + '. Disponíveis: ' + ', '.join(conhecidos)
            )
        ordem = {reel.id: index for index, reel in enumerate(self.reels)}
        escolhidos = [reel for reel in self.reels if reel.id in pedidos]
        return sorted(escolhidos, key=lambda reel: ordem[reel.id])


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
    'literal_error': 'valor inválido; use um dos moldes A, B ou C',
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
        if 'janelas' in erro['loc'] and erro['type'] in ('too_short', 'too_long'):
            mensagem = 'cada janela precisa ser [início, fim]'
        if 'gancho' in erro['loc'] and erro['type'] == 'too_long':
            mensagem = 'o gancho aceita no máximo 2 linhas'
        linhas.append(f'- {local}: {mensagem}')
    return 'SPEC inválido:\n' + '\n'.join(linhas)


def load_spec(path):
    source = Path(path).expanduser().resolve()
    try:
        texto = source.read_text(encoding='utf-8')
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
