import logging
from pathlib import Path
from typing import List, Dict, Any, Optional

try:
    from faster_whisper import WhisperModel
except ImportError:
    WhisperModel = None

logger = logging.getLogger(__name__)

class Transcriber:
    """Wrapper around faster-whisper with word-level timestamps and GPU acceleration."""

    def __init__(
        self,
        model_size: str = "small",
        device: str = "cuda",
        compute_type: str = "float16",
        language: Optional[str] = "pt"
    ):
        if WhisperModel is None:
            raise ImportError("faster-whisper is not installed. Please install it with `pip install faster-whisper`")

        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.language = language
        self._model = None

    def _load_model(self):
        if self._model is not None:
            return

        logger.info(f"Loading faster-whisper model '{self.model_size}' on device '{self.device}' ({self.compute_type})...")
        try:
            self._model = WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type
            )
        except Exception as e:
            logger.warning(f"Failed to load on {self.device} ({e}). Falling back to CPU with int8...")
            self.device = "cpu"
            self.compute_type = "int8"
            self._model = WhisperModel(
                self.model_size,
                device="cpu",
                compute_type="int8"
            )

    def transcribe(self, audio_path: str | Path) -> List[Dict[str, Any]]:
        """
        Transcribes the audio file and returns structured segments with word-level timestamps.
        Automatically falls back to CPU if CUDA/cuBLAS libraries are missing.
        """
        self._load_model()
        path = str(Path(audio_path).resolve())

        logger.info(f"Transcribing {path} on {self.device} ({self.compute_type})...")
        try:
            segments_generator, info = self._model.transcribe(
                path,
                language=self.language,
                word_timestamps=True,
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=400)
            )

            results = []
            for seg in segments_generator:
                words_data = []
                if seg.words:
                    for w in seg.words:
                        words_data.append({
                            "word": w.word.strip(),
                            "start": round(w.start, 3),
                            "end": round(w.end, 3),
                            "probability": round(w.probability, 3)
                        })

                results.append({
                    "start": round(seg.start, 3),
                    "end": round(seg.end, 3),
                    "text": seg.text.strip(),
                    "words": words_data
                })

            return results
        except Exception as e:
            if self.device != "cpu":
                logger.warning(f"CUDA execution error: {e}. Switching automatically to CPU int8...")
                self.device = "cpu"
                self.compute_type = "int8"
                self._model = WhisperModel(
                    self.model_size,
                    device="cpu",
                    compute_type="int8"
                )
                return self.transcribe(audio_path)
            raise e
