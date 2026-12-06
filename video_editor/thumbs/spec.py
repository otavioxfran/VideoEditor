"""SPEC das thumbnails: imagem (foto ou quadro de vídeo), textos, layout e objeto."""
import json
import math
import re
from pathlib import Path

from pydantic import (
    BaseModel, ConfigDict, Field, PrivateAttr, ValidationError, field_validator,
    model_validator,
)

DEFAULT_OUT = Path.home() / 'Videos' / 'Editados' / 'Thumbs'
COR_PADRAO = '#C6F24E'
HEX = re.compile(r'^#[0-9A-Fa-f]{6}$')
LAYOUTS = ('pessoa-direita', 'pessoa-esquerda')
TIPOS_OBJETO = ('notificacao', 'calendario', 'chat', 'nenhum')
DIAS_PADRAO = ['S', 'T', 'Q', 'Q', 'S', 'S', 'D']


class SpecError(ValueError):
    """SPEC que o usuário corrige editando o JSON (mensagem em português)."""


class ThumbError(RuntimeError):
    """Uma thumb não pôde ser renderizada (mensagem em português)."""


class QuadroVideo(BaseModel):
    """Um instante do vídeo usado como imagem da thumb."""

    model_config = ConfigDict(extra='forbid')

    video: str = Field(min_length=1)
    t: float = 0.0
    espelhar: bool = False

    @field_validator('video')
    @classmethod
    def _video(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazio')
        return value

    @field_validator('t')
    @classmethod
    def _tempo(cls, value):
        if not math.isfinite(value):
            raise ValueError('precisa ser finito')
        if value < 0:
            raise ValueError('não pode ser negativo')
        return value


def _validar_cor(value):
    value = value.strip()
    if not HEX.match(value):
        raise ValueError('use uma cor hexadecimal no formato "#RRGGBB"')
    return value.upper()


class Objeto(BaseModel):
    """Objeto desenhado em código. Os textos visíveis vêm dos campos do SPEC."""

    model_config = ConfigDict(extra='forbid')

    tipo: str = 'nenhum'
    titulo: str | None = None
    valor: str | None = None
    linha: str | None = None
    quando: str = 'agora'
    dias: list[str] | None = None
    livres: list[int] | None = None
    rodape: str | None = None
    nome: str | None = None
    status: str | None = None
    mensagens: list[str] | None = None
    destaque: str | None = None
    cor: str | None = None

    @field_validator('tipo')
    @classmethod
    def _tipo(cls, value):
        value = value.strip().lower()
        if value not in TIPOS_OBJETO:
            raise ValueError(
                'use "notificacao", "calendario", "chat" ou "nenhum"'
            )
        return value

    @field_validator('cor')
    @classmethod
    def _cor(cls, value):
        return _validar_cor(value) if value is not None else None

    @field_validator('titulo', 'valor', 'linha', 'quando', 'rodape', 'nome', 'status',
                     'destaque')
    @classmethod
    def _texto(cls, value):
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazio')
        return value

    @field_validator('dias')
    @classmethod
    def _dias(cls, value):
        if value is None:
            return None
        linhas = [item.strip() for item in value]
        if len(linhas) != 7:
            raise ValueError('informe exatamente 7 dias')
        if any(not item for item in linhas):
            raise ValueError('os dias não podem ficar vazios')
        return linhas

    @field_validator('livres')
    @classmethod
    def _livres(cls, value):
        if value is None:
            return None
        if not value:
            raise ValueError('informe ao menos um dia livre')
        for item in value:
            if item < 0 or item > 6:
                raise ValueError('use índices de 0 a 6 (0 = primeiro dia)')
        if len(set(value)) != len(value):
            raise ValueError('não repita índices')
        return value

    @field_validator('mensagens')
    @classmethod
    def _mensagens(cls, value):
        if value is None:
            return None
        linhas = [item.strip() for item in value]
        if not linhas:
            raise ValueError('informe ao menos uma mensagem')
        if any(not item for item in linhas):
            raise ValueError('as mensagens não podem ficar vazias')
        return linhas

    @model_validator(mode='after')
    def _campos_do_tipo(self):
        if self.tipo == 'notificacao':
            for campo in ('titulo', 'valor', 'linha'):
                if not getattr(self, campo):
                    raise ValueError(f'objeto "notificacao" exige "{campo}"')
        elif self.tipo == 'calendario':
            for campo in ('titulo', 'rodape'):
                if not getattr(self, campo):
                    raise ValueError(f'objeto "calendario" exige "{campo}"')
        elif self.tipo == 'chat':
            for campo in ('nome', 'status'):
                if not getattr(self, campo):
                    raise ValueError(f'objeto "chat" exige "{campo}"')
            if not self.mensagens:
                raise ValueError('objeto "chat" exige "mensagens"')
        return self

    @property
    def dias_efetivos(self):
        return list(self.dias or DIAS_PADRAO)

    @property
    def livres_efetivos(self):
        return list(self.livres if self.livres is not None else [6])


class Thumb(BaseModel):
    model_config = ConfigDict(extra='forbid')

    imagem: str | QuadroVideo
    linhas: list[str] = Field(min_length=1, max_length=2)
    layout: str = 'pessoa-direita'
    cor: str = COR_PADRAO
    tema: str | None = None
    objeto: Objeto = Field(default_factory=Objeto)
    saida: str

    @field_validator('imagem')
    @classmethod
    def _imagem(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError('não pode ficar vazio')
        return value

    @field_validator('linhas')
    @classmethod
    def _linhas(cls, value):
        linhas = [item.strip() for item in value]
        if len(linhas) > 2:
            raise ValueError('use no máximo 2 linhas')
        if any(not item for item in linhas):
            raise ValueError('as linhas não podem ficar vazias')
        return linhas

    @field_validator('layout')
    @classmethod
    def _layout(cls, value):
        value = value.strip().lower()
        if value not in LAYOUTS:
            raise ValueError('use "pessoa-direita" ou "pessoa-esquerda"')
        return value

    @field_validator('cor')
    @classmethod
    def _cor(cls, value):
        return _validar_cor(value)

    @field_validator('tema')
    @classmethod
    def _tema(cls, value):
        return _validar_cor(value) if value is not None else None

    @field_validator('saida')
    @classmethod
    def _saida(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazio')
        if Path(value).name != value or '/' in value or '\\' in value:
            raise ValueError('use apenas o nome do arquivo, sem pastas')
        sufixo = Path(value).suffix.lower()
        if not sufixo:
            value += '.jpg'
        elif sufixo not in ('.jpg', '.jpeg', '.png'):
            raise ValueError('use a extensão .jpg, .jpeg ou .png')
        if value.lower() == 'folha.jpg':
            raise ValueError('"folha.jpg" é reservado para a folha de comparação')
        return value

    @property
    def tema_efetivo(self):
        """Cor do fundo/brilho; sem `tema`, acompanha a cor da segunda linha."""
        return self.tema or self.cor


class Spec(BaseModel):
    """SPEC validado e a pasta usada para resolver caminhos relativos."""

    model_config = ConfigDict(extra='forbid')

    thumbs: list[Thumb] = Field(min_length=1)

    _base: Path = PrivateAttr(default=Path('.'))

    @model_validator(mode='after')
    def _saidas_unicas(self):
        vistos = set()
        for thumb in self.thumbs:
            chave = thumb.saida.lower()
            if chave in vistos:
                raise ValueError(f'thumb {thumb.saida}: nome de saída repetido no SPEC')
            vistos.add(chave)
        return self

    @property
    def base(self):
        return self._base

    def _resolver(self, caminho):
        path = Path(caminho).expanduser()
        return path if path.is_absolute() else (self._base / path).resolve()

    def imagem_path(self, thumb):
        if isinstance(thumb.imagem, QuadroVideo):
            raise TypeError('a imagem é um quadro de vídeo, não um arquivo')
        return self._resolver(thumb.imagem)

    def video_path(self, quadro):
        return self._resolver(quadro.video)


_MENSAGENS = {
    'missing': 'campo obrigatório ausente',
    'extra_forbidden': 'campo desconhecido',
    'string_type': 'precisa ser texto',
    'float_type': 'precisa ser numérico',
    'int_type': 'precisa ser número inteiro',
    'bool_type': 'precisa ser verdadeiro ou falso',
    'float_parsing': 'precisa ser numérico',
    'int_parsing': 'precisa ser número inteiro',
    'bool_parsing': 'precisa ser verdadeiro ou falso',
    'list_type': 'precisa ser uma lista',
    'dict_type': 'precisa ser um objeto',
    'model_type': 'precisa ser um objeto',
    'model_attributes_type': 'precisa ser um objeto',
    'string_too_short': 'não pode ficar vazio',
    'string_too_long': 'texto longo demais',
    'too_short': 'lista vazia ou com menos itens que o esperado',
    'too_long': 'lista com itens demais',
    'greater_than_equal': 'precisa ser maior ou igual ao mínimo',
    'less_than_equal': 'precisa ser menor ou igual ao máximo',
    'json_invalid': 'JSON inválido',
}


def format_error(exc):
    """Erros do pydantic com o caminho do campo e explicações curtas em português."""
    linhas = []
    for erro in exc.errors():
        local = '.'.join(str(item) for item in erro['loc']) or 'SPEC'
        campo = str(erro['loc'][-1]) if erro['loc'] else 'SPEC'
        mensagem = erro.get('msg', '')
        if mensagem.startswith('Value error, '):
            mensagem = mensagem[len('Value error, '):]
        traduzida = _MENSAGENS.get(erro['type'])
        if traduzida and erro['type'] != 'value_error':
            mensagem = traduzida
        if campo == 'layout' and erro['type'] == 'value_error':
            mensagem = 'use "pessoa-direita" ou "pessoa-esquerda"'
        if campo == 'linhas' and erro['type'] == 'too_long':
            mensagem = 'use no máximo 2 linhas'
        if campo == 'dias' and erro['type'] in ('too_short', 'too_long'):
            mensagem = 'informe exatamente 7 dias'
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
    if isinstance(data, list):
        data = {'thumbs': data}
    if not isinstance(data, dict):
        raise SpecError('SPEC inválido: o arquivo precisa ser um objeto ou uma lista JSON.')
    try:
        spec = Spec.model_validate(data)
    except ValidationError as exc:
        raise SpecError(format_error(exc)) from None
    spec._base = source.parent
    return spec
