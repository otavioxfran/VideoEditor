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

from .templates import CENAS, LETRAS

DEFAULT_OUT = Path.home() / 'Videos' / 'Editados' / 'Reels'
MUSIC_DIR = settings.BASE_DIR / 'config' / 'sounds.local' / 'musica'
VIDEO_EXTENSIONS = ('.mp4', '.mov', '.mkv', '.webm', '.m4v', '.avi')
AUDIO_EXTENSIONS = ('.mp3', '.wav', '.m4a', '.ogg', '.flac', '.opus')
MUSICA_DB = -24.0
ID_PATTERN = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]*$')
MODELOS = LETRAS + CENAS
TEMAS_VALIDOS = ('oferta', 'manchete', 'nota', 'zoeira')
_LISTA_ANTIGA = ', '.join(LETRAS[:-1]) + ' ou ' + LETRAS[-1]
LISTA_MOLDES = _LISTA_ANTIGA + ', R, S ou T'
TIPOS_CENA = ('rosto', 'comparacao', 'dividida', 'tela')


class SpecError(ValueError):
    """A SPEC that the user can fix by editing the JSON (message in Portuguese)."""


class ReelError(RuntimeError):
    """A reel could not be rendered (message in Portuguese)."""


class Gravacao(BaseModel):
    model_config = ConfigDict(extra='forbid')

    job: str = Field(min_length=1, description='Pasta do job em jobs/')
    camera: str = Field(min_length=1, description='Arquivo da câmera')
    offset: float = 0.0
    # ponto de foco [x, y] (0-1) para o zoom do soco; sem ele usa o centro
    foco: tuple[float, float] | None = None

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

    @field_validator('foco')
    @classmethod
    def _foco(cls, value):
        if value is None:
            return None
        x, y = value
        if not all(math.isfinite(item) and 0.0 <= item <= 1.0 for item in (x, y)):
            raise ValueError('"foco" precisa de [x, y] entre 0 e 1')
        return (float(x), float(y))


class Cena(BaseModel):
    """One scene of a scene template (R, S or T), ending at `ate` seconds."""

    model_config = ConfigDict(extra='forbid')

    ate: float
    tipo: str
    midia: str | None = None
    midias: list[str] | None = None
    rotulos: list[str] | None = None
    selos: list[str] | None = None
    etiqueta: str | None = None
    zoom: tuple[float, float] | None = None
    foco: tuple[float, float] | None = None
    # vídeo: ponto de entrada (s); em comparação, `inicios` traz um por mídia
    inicio: float | None = None
    inicios: list[float | None] | None = None
    # recorte opcional (x0, y0, x1, y1 em frações) antes do enquadramento
    corte: tuple[float, float, float, float] | None = None
    cortes: list[tuple[float, float, float, float] | None] | None = None

    @field_validator('ate')
    @classmethod
    def _ate(cls, value):
        if not math.isfinite(value) or value <= 0:
            raise ValueError('"ate" precisa ser um tempo positivo e finito')
        return value

    @field_validator('tipo')
    @classmethod
    def _tipo(cls, value):
        value = value.strip().lower()
        if value not in TIPOS_CENA:
            raise ValueError(f'use um dos tipos {", ".join(TIPOS_CENA[:-1])} ou {TIPOS_CENA[-1]}')
        return value

    @field_validator('midia')
    @classmethod
    def _midia(cls, value):
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazia')
        return value

    @field_validator('etiqueta')
    @classmethod
    def _etiqueta(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError('precisa ser texto')
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazia')
        return value

    @field_validator('midias', 'rotulos', 'selos')
    @classmethod
    def _lista_textos(cls, value):
        if value is None:
            return None
        saida = []
        for item in value:
            texto = str(item).strip()
            if not texto:
                raise ValueError('não pode conter item vazio')
            saida.append(texto)
        return saida

    @field_validator('zoom')
    @classmethod
    def _zoom(cls, value):
        if value is None:
            return None
        inicio, fim = value
        if not math.isfinite(inicio) or not math.isfinite(fim) or inicio <= 0 or fim <= 0:
            raise ValueError('"zoom" precisa de dois fatores positivos [início, fim]')
        return value

    @field_validator('foco')
    @classmethod
    def _foco(cls, value):
        if value is None:
            return None
        x, y = value
        if not all(math.isfinite(item) and 0.0 <= item <= 1.0 for item in (x, y)):
            raise ValueError('"foco" precisa de [x, y] entre 0 e 1')
        return value

    @field_validator('inicio')
    @classmethod
    def _inicio(cls, value):
        if value is None:
            return None
        if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) < 0:
            raise ValueError('"inicio" precisa ser um tempo positivo em segundos')
        return float(value)

    @field_validator('inicios')
    @classmethod
    def _inicios(cls, value):
        if value is None:
            return None
        if len(value) != 2:
            raise ValueError('"inicios" precisa de 2 tempos [início, início]')
        saida = []
        for item in value:
            if item is None:
                saida.append(None)
                continue
            if isinstance(item, bool) or not math.isfinite(float(item)) or float(item) < 0:
                raise ValueError('cada valor de "inicios" precisa ser um tempo positivo')
            saida.append(float(item))
        return saida

    @staticmethod
    def _validar_corte(value):
        if value is None:
            return None
        if len(value) != 4:
            raise ValueError('"corte" precisa de [x0, y0, x1, y1] em frações')
        x0, y0, x1, y1 = (float(item) for item in value)
        if not all(math.isfinite(item) for item in (x0, y0, x1, y1)):
            raise ValueError('"corte" precisa de frações finitas')
        if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
            raise ValueError('"corte" precisa de 0 <= x0 < x1 <= 1 e 0 <= y0 < y1 <= 1')
        return (x0, y0, x1, y1)

    @field_validator('corte')
    @classmethod
    def _corte(cls, value):
        return cls._validar_corte(value)

    @field_validator('cortes')
    @classmethod
    def _cortes(cls, value):
        if value is None:
            return None
        if len(value) != 2:
            raise ValueError('"cortes" precisa de 2 recortes')
        return [cls._validar_corte(item) for item in value]

    @model_validator(mode='after')
    def _regras_do_tipo(self):
        if self.tipo in ('dividida', 'tela') and not self.midia:
            raise ValueError(f'cena {self.tipo} precisa de "midia"')
        if self.etiqueta is not None:
            if self.tipo == 'comparacao':
                raise ValueError('cena comparacao usa "rotulos", não "etiqueta"')
            if self.tipo not in ('dividida', 'tela'):
                raise ValueError('"etiqueta" só vale para cena com mídia (dividida ou tela)')
        if self.tipo == 'comparacao':
            if not self.midias or len(self.midias) != 2:
                raise ValueError('cena comparacao precisa de 2 "midias"')
            if not self.rotulos or len(self.rotulos) != 2:
                raise ValueError('cena comparacao precisa de 2 "rotulos"')
            if self.selos is not None and len(self.selos) != 2:
                raise ValueError('"selos" da comparacao precisa de 2 valores')
        elif self.inicios is not None:
            raise ValueError('"inicios" só vale para cena comparacao')
        return self


class Gancho(BaseModel):
    """Visual hook shown full screen from 0 to `ate` seconds (moldes R, S e T)."""

    model_config = ConfigDict(extra='forbid')

    midia: str
    inicio: float = 0.0
    texto: str
    ate: float = 1.2
    foco: tuple[float, float] = (0.5, 0.5)

    @field_validator('midia', 'texto')
    @classmethod
    def _texto(cls, value):
        if not isinstance(value, str):
            raise ValueError('precisa ser texto')
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazio')
        return value

    @field_validator('inicio')
    @classmethod
    def _inicio(cls, value):
        if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) < 0:
            raise ValueError('"inicio" precisa ser um tempo positivo em segundos')
        return float(value)

    @field_validator('ate')
    @classmethod
    def _ate(cls, value):
        if isinstance(value, bool) or not math.isfinite(float(value)):
            raise ValueError('"ate" precisa ser um tempo finito')
        if not 0.6 <= float(value) <= 2.0:
            raise ValueError('"ate" do gancho precisa ficar entre 0,6 e 2,0 segundos')
        return float(value)

    @field_validator('foco')
    @classmethod
    def _foco(cls, value):
        x, y = value
        if not all(math.isfinite(item) and 0.0 <= item <= 1.0 for item in (x, y)):
            raise ValueError('"foco" precisa de [x, y] entre 0 e 1')
        return (float(x), float(y))


class Destaque(BaseModel):
    """Giant stamp text shown between `de` and `ate` seconds (moldes R, S and T)."""

    model_config = ConfigDict(extra='forbid')

    de: float
    ate: float
    texto: str
    sub: str | None = None
    cor: str = 'amarelo'

    @field_validator('de', 'ate')
    @classmethod
    def _tempo(cls, value):
        if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) < 0:
            raise ValueError('precisa ser um tempo positivo e finito')
        return float(value)

    @field_validator('texto')
    @classmethod
    def _texto(cls, value):
        if not isinstance(value, str):
            raise ValueError('precisa ser texto')
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazio')
        return value

    @field_validator('sub')
    @classmethod
    def _sub(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError('precisa ser texto')
        value = value.strip()
        return value or None

    @field_validator('cor', mode='before')
    @classmethod
    def _cor(cls, value):
        if value is None:
            return 'amarelo'
        if not isinstance(value, str):
            raise ValueError('use "vermelho", "amarelo", "verde" ou "branco"')
        texto = value.strip().lower()
        if texto not in ('vermelho', 'amarelo', 'verde', 'branco'):
            raise ValueError('use "vermelho", "amarelo", "verde" ou "branco"')
        return texto

    @model_validator(mode='after')
    def _intervalo(self):
        if self.ate <= self.de:
            raise ValueError('"ate" do destaque precisa ser maior que "de"')
        return self


class Figurinha(BaseModel):
    """An image sticker shown between `de` and `ate` seconds."""

    model_config = ConfigDict(extra='forbid')

    de: float
    ate: float
    midia: str

    @field_validator('de', 'ate')
    @classmethod
    def _tempo(cls, value):
        if not math.isfinite(value) or value < 0:
            raise ValueError('precisa ser um tempo positivo e finito')
        return value

    @field_validator('midia')
    @classmethod
    def _midia(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('não pode ficar vazia')
        return value

    @model_validator(mode='after')
    def _intervalo(self):
        if self.ate <= self.de:
            raise ValueError('"ate" da figurinha precisa ser maior que "de"')
        return self


class Reel(BaseModel):
    model_config = ConfigDict(extra='forbid')

    id: str
    gravacao: str = Field(min_length=1)
    janelas: list[tuple[float, float]] = Field(min_length=1)
    abertura: tuple[float, float] | None = None  # cold open: the strongest line, played first
    # caption fixes for words Whisper misheard: {"afogar": "folgar"} (whole words, any case)
    corrigir: dict[str, str] = Field(default_factory=dict)
    # list of up to 2 hook lines (A-Q) or the visual hook of R/S/T (media + text)
    gancho: Gancho | list[str] | None = None
    # R/S/T opening: "soco" (default without a visual `gancho` object) or "nenhuma"
    entrada: str | None = None
    molde: str = 'A'
    tema: str | None = None  # visual theme for R/S/T: oferta, manchete, nota or zoeira
    musica: str | bool | None = None
    imagem: str | None = None  # picture for moldes L, P and Q (same as `midia`)
    midia: str | None = None  # molde Q: picture or video clip for the other half
    enquadre: float | None = Field(default=None, ge=0.0, le=1.0)  # crop height: 0 top, 1 bottom
    rosto: str = 'cima'  # molde Q: the face on top ('cima') or at the bottom ('baixo')
    busca: str | None = None  # molde Q without `midia`: search a CC picture for this
    # question shown in the last seconds ("COMENTA AÍ"), to make viewers comment
    pergunta: str | None = None
    # scene templates R, S and T: scenes in seconds of the already edited reel
    cenas: list[Cena] | None = None
    figurinhas: list[Figurinha] = Field(default_factory=list)
    destaques: list[Destaque] = Field(default_factory=list)
    # move each scene `ate` to the nearest word start within 0.35 s (never < 0.6 s)
    prender_cortes: bool = False
    # fixed band at the top of every scene saying what the reel is about (R/S/T)
    assunto: str | None = None
    # transcribe the final voice (same cuts) and use those words/timings (R/S/T)
    legenda_do_audio: bool = False
    # start offset of the track (seconds) or "auto" (drop when the music comes from a folder)
    musica_inicio: float | str = 'auto'
    musica_lu: float = 10.0  # how many LU below the voice the music should sit
    piada: float | None = None  # punchline start (s): music dips and returns +3 dB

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

    @field_validator('abertura')
    @classmethod
    def _abertura(cls, value):
        if value is None:
            return value
        inicio, fim = value
        if not math.isfinite(inicio) or not math.isfinite(fim) or inicio < 0 or fim <= inicio:
            raise ValueError('a abertura precisa de [início, fim] com fim maior que o início')
        return value

    @field_validator('gancho', mode='before')
    @classmethod
    def _gancho(cls, value):
        if value is None or isinstance(value, (dict, Gancho)):
            return value
        if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple)):
            return value
        if len(value) < 1:
            raise ValueError('lista vazia ou com menos itens que o esperado')
        if len(value) > 2:
            raise ValueError('o gancho aceita no máximo 2 linhas')
        linhas = [str(linha).strip() for linha in value]
        if any(not linha for linha in linhas):
            raise ValueError('as linhas do gancho não podem ficar vazias')
        return linhas

    @field_validator('entrada', mode='before')
    @classmethod
    def _entrada(cls, value):
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, str):
            raise ValueError('"entrada" precisa ser "soco" ou "nenhuma"')
        texto = value.strip().lower()
        if texto not in ('soco', 'nenhuma'):
            raise ValueError('"entrada" precisa ser "soco" ou "nenhuma"')
        return texto

    @field_validator('prender_cortes', mode='before')
    @classmethod
    def _prender_cortes(cls, value):
        if value is None:
            return False
        if not isinstance(value, bool):
            raise ValueError('"prender_cortes" precisa ser verdadeiro ou falso')
        return value

    @field_validator('assunto', mode='before')
    @classmethod
    def _assunto(cls, value):
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, str):
            raise ValueError('"assunto" precisa ser texto')
        texto = ' '.join(value.split())
        if not texto:
            raise ValueError('"assunto" não pode ficar vazio')
        if len(texto) > 48:
            raise ValueError('"assunto" aceita até 48 caracteres')
        return texto

    @field_validator('legenda_do_audio', mode='before')
    @classmethod
    def _legenda_do_audio(cls, value):
        if value is None:
            return False
        if not isinstance(value, bool):
            raise ValueError('"legenda_do_audio" precisa ser verdadeiro ou falso')
        return value

    @field_validator('rosto')
    @classmethod
    def _rosto(cls, value):
        value = value.strip().lower()
        if value not in ('cima', 'baixo'):
            raise ValueError('use "cima" ou "baixo"')
        return value

    @field_validator('molde')
    @classmethod
    def _molde(cls, value):
        value = value.strip().upper()
        if value not in MODELOS:
            raise ValueError(f'use um dos moldes {LISTA_MOLDES}')
        return value

    @field_validator('tema', mode='before')
    @classmethod
    def _tema(cls, value):
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, str):
            raise ValueError('"tema" precisa ser texto: oferta, manchete, nota ou zoeira')
        texto = value.strip().lower()
        if not texto:
            raise ValueError('"tema" não pode ficar vazio; use oferta, manchete, nota ou zoeira')
        if texto not in TEMAS_VALIDOS:
            raise ValueError(
                f'tema inválido {value.strip()!r}: use "oferta", "manchete", "nota" ou "zoeira"')
        return texto

    @field_validator('musica_inicio', mode='before')
    @classmethod
    def _musica_inicio(cls, value):
        if value is None:
            return 'auto'
        if isinstance(value, bool):
            raise ValueError('"musica_inicio" precisa ser um número em segundos ou "auto"')
        if isinstance(value, str):
            texto = value.strip().lower()
            if texto == 'auto':
                return 'auto'
            try:
                valor = float(texto)
            except ValueError:
                raise ValueError('"musica_inicio" precisa ser um número em segundos ou "auto"') from None
            value = valor
        if not isinstance(value, (int, float)) or not math.isfinite(float(value)) or float(value) < 0:
            raise ValueError('"musica_inicio" precisa ser um tempo positivo ou "auto"')
        return float(value)

    @field_validator('musica_lu')
    @classmethod
    def _musica_lu(cls, value):
        if not math.isfinite(value) or not 6.0 <= value <= 30.0:
            raise ValueError('"musica_lu" precisa estar entre 6 e 30')
        return value

    @field_validator('piada')
    @classmethod
    def _piada(cls, value):
        if value is None:
            return None
        if isinstance(value, bool) or not math.isfinite(float(value)) or float(value) < 0:
            raise ValueError('"piada" precisa ser um tempo positivo em segundos')
        return float(value)

    @model_validator(mode='after')
    def _cenas_do_molde(self):
        if self.molde in CENAS:
            if not self.cenas:
                raise ValueError(f'molde {self.molde} precisa de "cenas"')
            for indice in range(1, len(self.cenas)):
                if self.cenas[indice].ate <= self.cenas[indice - 1].ate:
                    raise ValueError(
                        f'cenas: "ate" da cena {indice + 1} precisa ser maior que '
                        f'o da cena {indice}'
                    )
            if self.entrada is None:
                # O objeto `gancho` continua valendo quando usado, mas o padrão
                # dos moldes R/S/T é abrir no layout normal com o soco de zoom.
                self.entrada = 'nenhuma' if isinstance(self.gancho, Gancho) else 'soco'
        else:
            if self.cenas is not None:
                raise ValueError('"cenas" só valem para os moldes R, S ou T')
            if self.figurinhas:
                raise ValueError('"figurinhas" só valem para os moldes R, S ou T')
            if self.destaques:
                raise ValueError('"destaques" só valem para os moldes R, S ou T')
            if self.prender_cortes:
                raise ValueError('"prender_cortes" só vale para os moldes R, S ou T')
            if self.assunto is not None:
                raise ValueError('"assunto" só vale para os moldes R, S ou T')
            if self.legenda_do_audio:
                raise ValueError('"legenda_do_audio" só vale para os moldes R, S ou T')
            if self.entrada is not None:
                raise ValueError('"entrada" só vale para os moldes R, S ou T')
            if self.tema is not None:
                raise ValueError('"tema" só vale para os moldes R, S ou T')
            if isinstance(self.gancho, Gancho):
                raise ValueError('"gancho" com mídia só vale para os moldes R, S ou T')
            if not self.gancho:
                raise ValueError('o gancho precisa de pelo menos uma linha')
        return self


class Spec(BaseModel):
    """Validated SPEC plus the folder used to resolve relative paths."""

    model_config = ConfigDict(extra='forbid')

    gravacoes: dict[str, Gravacao] = Field(min_length=1)
    reels: list[Reel] = Field(min_length=1)
    jobs: str | None = None
    assinatura: str | None = None
    musica: str | bool | None = None
    musica_db: float = MUSICA_DB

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

    def _caminho(self, valor):
        path = Path(valor).expanduser()
        return path if path.is_absolute() else (self._base / path).resolve()

    def _alvo_musica(self, reel):
        valor = reel.musica if reel.musica is not None else self.musica
        if valor is False:
            return None, valor, False
        padrao = valor is None or valor is True
        if padrao:
            alvo = MUSIC_DIR
            if not alvo.is_dir():
                return None, valor, True
        else:
            alvo = self._caminho(valor)
        return alvo, valor, padrao

    def musica_de(self, reel, indice=0):
        """Background track for a reel, or None.

        The reel's own `musica` wins (`false` turns it off); then the SPEC's `musica`
        (`false` turns all off); then the default folder `config/sounds.local/musica/`
        when it exists. Nos moldes R/S/T uma pasta faz o rodízio com histórico; nos
        outros moldes mantém a ordem simples por índice.
        """
        alvo, valor, padrao = self._alvo_musica(reel)
        if alvo is None:
            return None
        if alvo.is_dir():
            if reel.molde in CENAS:
                from . import musicas
                inicio = reel.musica_inicio
                try:
                    return musicas.escolher_faixa(alvo, reel.id, padrao=padrao,
                                                  inicio=inicio)
                except musicas.MusicaError as exc:
                    if padrao:
                        return None
                    raise ReelError(f'reel {reel.id}: {exc}') from None
            faixas = sorted(p for p in alvo.iterdir() if p.suffix.lower() in AUDIO_EXTENSIONS)
            if not faixas:
                if padrao:
                    return None
                raise ReelError(f'reel {reel.id}: nenhuma música em {alvo}')
            return faixas[indice % len(faixas)]
        if not alvo.is_file():
            raise ReelError(f'reel {reel.id}: música não encontrada: {alvo}')
        return alvo

    def musica_escolhida(self, reel, indice, duracao):
        """Track + resolved start (number, or auto drop) for scene templates R/S/T."""
        from . import musicas
        alvo, valor, padrao = self._alvo_musica(reel)
        if alvo is None:
            return None
        explicito = 'musica_inicio' in reel.model_fields_set
        pedido = reel.musica_inicio if explicito else None
        if alvo.is_dir():
            if reel.molde in CENAS:
                try:
                    return musicas.escolher_musica(
                        alvo, reel.id, duracao=duracao,
                        musica_inicio=pedido if explicito else 'auto',
                        padrao=padrao,
                    )
                except musicas.MusicaError as exc:
                    if padrao:
                        return None
                    raise ReelError(f'reel {reel.id}: {exc}') from None
            faixas = sorted(p for p in alvo.iterdir() if p.suffix.lower() in AUDIO_EXTENSIONS)
            if not faixas:
                if padrao:
                    return None
                raise ReelError(f'reel {reel.id}: nenhuma música em {alvo}')
            return musicas.Escolha(faixa=faixas[indice % len(faixas)], inicio=0.0,
                                   de_pasta=True)
        if not alvo.is_file():
            raise ReelError(f'reel {reel.id}: música não encontrada: {alvo}')
        musicas.esquecer_reel(reel.id)
        inicio = 0.0
        if explicito and isinstance(reel.musica_inicio, str):
            inicio = musicas.inicio_automatico(alvo, duracao)
        elif explicito:
            inicio = float(reel.musica_inicio)
        return musicas.Escolha(faixa=alvo, inicio=inicio, de_pasta=False)

    def midias_dir(self):
        return self._base / 'midias'

    def midia_de(self, reel):
        """The reel's picture or video (`midia`, the older `imagem`, or the first picture
        found for `busca`, searched once and kept in `midias/`), or None."""
        valor = reel.midia or reel.imagem
        if not valor and reel.busca:
            from . import busca
            achadas = busca.ja_baixadas(self.midias_dir(), reel.id)
            if not achadas:
                try:
                    achadas = busca.buscar_com_alternativas(reel.busca, self.midias_dir(),
                                                            reel.id)
                except busca.BuscaError as exc:
                    raise ReelError(f'reel {reel.id}: {exc}') from None
            return achadas[0]
        if not valor:
            return None
        caminho = self._caminho(valor)
        if not caminho.is_file():
            raise ReelError(f'reel {reel.id}: mídia não encontrada: {caminho}')
        return caminho

    def caminho_midia(self, reel, valor):
        """Resolve a scene/sticker media path and fail with the reel id when missing."""
        caminho = self._caminho(valor)
        if not caminho.is_file():
            raise ReelError(f'reel {reel.id}: mídia não encontrada: {caminho}')
        return caminho

    def imagem_de(self, reel):
        """The reel's media when it is a still picture (drawn into the hook PNG)."""
        caminho = self.midia_de(reel)
        return caminho if caminho and caminho.suffix.lower() not in VIDEO_EXTENSIONS else None

    def video_de(self, reel):
        caminho = self.midia_de(reel)
        return caminho if caminho and caminho.suffix.lower() in VIDEO_EXTENSIONS else None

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
    'literal_error': f'valor inválido; use um dos moldes {LISTA_MOLDES}',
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
    if any(getattr(reel, 'legenda_do_audio', False) for reel in spec.reels):
        from . import legenda_audio
        legenda_audio.instalar_em_destaques()
    return spec
