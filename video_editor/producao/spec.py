"""SPEC da produção: um vídeo por vez, do bruto ao final.

O SPEC é validado com pydantic e as mensagens de erro são em português, como no
`acabar`. Os tempos de gancho, desespelho e capítulos são do bruto (tempo da
transcrição), exatamente como em `acabamento.spec`.
"""
import hashlib
import json
import math
from pathlib import Path

from pydantic import (
    BaseModel, ConfigDict, Field, PrivateAttr, ValidationError, field_validator,
    model_validator,
)

from video_editor import settings
from video_editor.acabamento.spec import (
    DEFAULT_OUT, ID_PATTERN, Capitulo, SpecError, format_error,
)
from video_editor.finishing import models as finishing_models

ETAPAS = ('processar', 'tropecos', 'exportar', 'acabar', 'imagens', 'auditar', 'thumbs')
ETAPAS_GPU = ('processar', 'tropecos', 'exportar')
ETAPAS_CAUDA = ('acabar', 'imagens', 'auditar', 'thumbs')


class SonsConfig(BaseModel):
    """Configuração de mapa, teto e volume dos efeitos sonoros."""

    model_config = ConfigDict(extra='forbid')

    mapa: dict[str, str] = Field(default_factory=dict)
    max_especiais: int = 4
    volume_db: float = -27.0

    @field_validator('mapa')
    @classmethod
    def _mapa(cls, value):
        if not isinstance(value, dict):
            raise ValueError('precisa ser um objeto {"categoria": "efeito"}')
        limpo = {}
        for chave, efeito in value.items():
            nome_chave = str(chave).strip().lower()
            if not nome_chave:
                raise ValueError('chave vazia no mapa de sons')
            if efeito is None:
                valor = 'none'
            else:
                valor = str(efeito).strip().lower()
                if valor in ('nenhum', 'nao', 'não'):
                    valor = 'none'
            if valor not in finishing_models.SOUNDS:
                raise ValueError(f'efeito inválido para {nome_chave!r}: {efeito!r}')
            limpo[nome_chave] = valor
        return limpo

    @field_validator('max_especiais')
    @classmethod
    def _max_especiais(cls, value):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError('precisa ser um inteiro maior ou igual a zero')
        return int(value)

    @field_validator('volume_db')
    @classmethod
    def _volume_db(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError('precisa ser numérico')
        valor = float(value)
        if not math.isfinite(valor) or valor > 0.0 or valor < -60.0:
            raise ValueError('precisa estar entre -60 e 0 dB')
        return valor


class VideoProducao(BaseModel):
    """Uma gravação (ou um job já preparado) e o que o acabamento deve fazer."""

    model_config = ConfigDict(extra='forbid')

    nome: str
    video: str | None = None
    job: str | None = None
    camera: str | None = None
    gancho: list[tuple[float, float]] = Field(default_factory=list)
    desespelhar: list[tuple[float, float]] = Field(default_factory=list)
    capitulos: list[Capitulo] = Field(default_factory=list)
    whoosh: bool = True
    cor: str = 'nao'
    zoom_enfase: bool = False
    imagens: str = 'auto'
    imagens_biblioteca_web: bool = False
    imagens_som: str = 'auto'
    sons: SonsConfig | None = None
    texto_animado: str = 'nao'
    fontes_roteiro: str | None = None

    @field_validator('nome')
    @classmethod
    def _nome(cls, value):
        value = value.strip()
        if not ID_PATTERN.match(value):
            raise ValueError('use apenas letras, números, "_" e "-" (sem espaços ou barras)')
        return value

    @field_validator('video', 'camera', 'fontes_roteiro', mode='before')
    @classmethod
    def _caminho(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError('use um caminho de arquivo ou null')
        value = value.strip()
        return value or None

    @field_validator('job')
    @classmethod
    def _job(cls, value):
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not ID_PATTERN.match(value):
            raise ValueError('use o id da pasta em jobs/ (sem espaços ou barras)')
        return value

    @field_validator('cor')
    @classmethod
    def _cor(cls, value):
        valor = value.strip().lower()
        if valor == 'não':
            valor = 'nao'
        if valor not in ('auto', 'nao'):
            raise ValueError('use "auto" ou "nao"')
        return valor

    @field_validator('imagens')
    @classmethod
    def _imagens(cls, value):
        valor = value.strip().lower()
        if valor == 'não':
            valor = 'nao'
        if valor not in ('auto', 'revisar', 'nao'):
            raise ValueError('use "auto", "revisar" ou "nao"')
        return valor

    @field_validator('imagens_som', mode='before')
    @classmethod
    def _imagens_som(cls, value):
        if isinstance(value, bool):
            return 'auto' if value else 'nenhum'
        if not isinstance(value, str):
            raise ValueError('use "auto" ou "nenhum"')
        valor = value.strip().lower()
        if valor in ('nao', 'não', 'none'):
            valor = 'nenhum'
        if valor not in ('auto', 'nenhum'):
            raise ValueError('use "auto" ou "nenhum"')
        return valor

    @field_validator('texto_animado')
    @classmethod
    def _texto_animado(cls, value):
        valor = value.strip().lower()
        if valor == 'não':
            valor = 'nao'
        if valor not in ('auto', 'nao'):
            raise ValueError('use "auto" ou "nao"')
        return valor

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
    def _uma_entrada(self):
        if bool(self.video) == bool(self.job):
            raise ValueError(
                'informe exatamente um de "video" (gravação) ou "job" (id em jobs/), '
                'nunca os dois nem nenhum'
            )
        return self

    @model_validator(mode='after')
    def _desespelhos_sem_sobreposicao(self):
        ordered = sorted(self.desespelhar)
        for (_, fim), (inicio, _) in zip(ordered, ordered[1:]):
            if inicio < fim - 1e-9:
                raise ValueError(
                    f'vídeo {self.nome}: trechos de desespelhar não podem se sobrepor'
                )
        return self


class ProducaoSpec(BaseModel):
    """SPEC validado mais a pasta usada para resolver caminhos relativos."""

    model_config = ConfigDict(extra='forbid')

    out: str | None = None
    cartao: str | None = None
    jobs: str | None = None
    fontes_roteiro: str | None = None
    sons: SonsConfig | None = None
    videos: list[VideoProducao] = Field(min_length=1)

    _base: Path = PrivateAttr(default=Path('.'))

    @field_validator('out', 'cartao', 'jobs', 'fontes_roteiro', mode='before')
    @classmethod
    def _texto(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError('use um caminho de arquivo ou null')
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

    def caminho_out(self, cli_out=None):
        """CLI vence o SPEC; o padrão é o mesmo do `acabar`."""
        valor = cli_out or self.out
        if not valor:
            return DEFAULT_OUT
        path = Path(valor).expanduser()
        if not path.is_absolute():
            base = Path.cwd() if cli_out else self._base
            path = base / path
        return path.resolve()

    def caminho_video(self, video):
        if not video.video:
            return None
        path = Path(video.video).expanduser()
        return path if path.is_absolute() else (self._base / path).resolve()

    def caminho_camera(self, video):
        if not video.camera:
            return None
        path = Path(video.camera).expanduser()
        return path if path.is_absolute() else (self._base / path).resolve()

    def caminho_cartao(self, video):
        valor = self.cartao
        if not valor:
            return None
        path = Path(valor).expanduser()
        return path if path.is_absolute() else (self._base / path).resolve()

    def caminho_fontes_roteiro(self, video):
        valor = getattr(video, 'fontes_roteiro', None) or self.fontes_roteiro
        if not valor:
            return None
        path = Path(valor).expanduser()
        return path if path.is_absolute() else (self._base / path).resolve()

    def config_sons(self, video):
        """Configuração efetiva de sons para este vídeo (vídeo vence o SPEC global)."""
        base = self.sons.model_dump(exclude_unset=True) if self.sons is not None else {}
        local_cfg = getattr(video, 'sons', None)
        local = local_cfg.model_dump(exclude_unset=True) if local_cfg is not None else {}
        mapa = dict(base.get('mapa') or {})
        mapa.update(local.get('mapa') or {})
        merged = {**base, **local}
        if mapa:
            merged['mapa'] = mapa
        return SonsConfig.model_validate(merged).model_dump()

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


def assinatura_spec(spec, video):
    """Hash do trecho do SPEC que afeta este vídeo (inclui o cartão efetivo)."""
    cartao = spec.caminho_cartao(video)
    fontes = spec.caminho_fontes_roteiro(video) if hasattr(spec, 'caminho_fontes_roteiro') else None
    dados = dict(
        video=video.model_dump(mode='json'),
        cartao=str(cartao) if cartao else None,
        fontes_roteiro=str(fontes) if fontes else None,
        sons=spec.config_sons(video) if hasattr(spec, 'config_sons') else None,
        jobs=str(spec.jobs_dir()),
    )
    texto = json.dumps(dados, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(texto.encode('utf-8')).hexdigest()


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
        spec = ProducaoSpec.model_validate(data)
    except ValidationError as exc:
        raise SpecError(format_error(exc)) from None
    spec._base = source.parent
    return spec
