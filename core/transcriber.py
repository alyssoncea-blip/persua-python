"""
Transcrição 100% local com faster-whisper.

Recebe um array numpy (float32, mono, 16 kHz) e devolve o texto transcrito.
Na primeira execução o modelo é baixado do Hugging Face (precisa de internet
uma única vez).

Melhorias de idioma e anti-alucinação (Fase 3+):
  - `vad_filter=True` usa o **VAD Silero** embutido do faster-whisper para
    descartar não-fala antes de decodificar → o modelo recebe fala de verdade,
    o que melhora muito a detecção de idioma e reduz alucinação em ruído.
  - **Multilíngue**: "multi" detecta o idioma de cada segmento de fala.
  - **Trava de idioma**: se `language` for None (auto), o idioma é detectado na
    primeira fala com confiança e "travado" para as demais, evitando alternar
    entre idiomas a cada trecho.
  - `condition_on_previous_text=False` quebra o ciclo de alucinação (repetição).
"""
from __future__ import annotations

import numpy as np


class Transcriber:
    def __init__(
        self,
        model_size: str = "small",
        device: str = "cpu",
        compute_type: str = "int8",
        language: str | None = None,
        vad_filter: bool = True,
        lock_threshold: float = 0.8,
        min_lock_seconds: float = 1.0,
        local_files_only: bool = False,
    ):
        self.language = language            # idioma forçado ou None (auto)
        self._vad_filter = vad_filter
        self._lock_threshold = lock_threshold
        self._min_lock_seconds = min_lock_seconds
        self._detected: str | None = None   # idioma travado (auto)
        self.last_language_prob: float = 0.0

        # Importação tardia: faster-whisper é pesado e só é necessário aqui.
        from faster_whisper import WhisperModel

        if local_files_only:
            from pathlib import Path
            from faster_whisper.utils import download_model

            # Uma pasta incompleta faria o Whisper buscar o tokenizer na internet.
            try:
                folder = Path(model_size)
                if not folder.is_dir():
                    folder = Path(download_model(model_size, local_files_only=True))
                if not all((folder / f).is_file() for f in ("model.bin", "tokenizer.json")):
                    raise FileNotFoundError(model_size)
            except (OSError, ValueError) as exc:
                raise RuntimeError(
                    f"Whisper '{model_size}' indisponível offline. Escolha um modelo já baixado."
                ) from exc
            model_size = str(folder)
        self._model = WhisperModel(model_size, device=device, compute_type=compute_type)

    @property
    def current_language(self) -> str | None:
        """Idioma que será (ou foi) usado: o forçado, o travado, ou None (auto)."""
        return self.language or self._detected

    def reset_language_lock(self) -> None:
        self._detected = None
        self.last_language_prob = 0.0

    def transcribe(self, audio: np.ndarray) -> str:
        """Transcreve `audio` (float32 mono 16 kHz) e devolve o texto final."""
        if audio is None or audio.size == 0:
            return ""

        audio = audio.astype(np.float32)
        duration = len(audio) / 16000.0

        # Em modo multilíngue o decoder detecta o idioma em cada segmento.
        # O idioma inicial evita uma passagem extra do encoder para detecção.
        multi = self.language == "multi"
        lang = "pt" if multi else self.current_language

        segments, info = self._model.transcribe(
            audio,
            language=lang,
            multilingual=multi,
            beam_size=3 if multi else 5,
            without_timestamps=multi,
            vad_filter=self._vad_filter,
            vad_parameters={"threshold": 0.5},
            condition_on_previous_text=False,
            no_speech_threshold=0.6,
            compression_ratio_threshold=2.4,
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()

        # Trava o idioma na primeira detecção confiável (só no modo auto).
        prob = float(getattr(info, "language_probability", 0.0) or 0.0)
        self.last_language_prob = prob
        if (
            self.language is None
            and self._detected is None
            and prob >= self._lock_threshold
            and duration >= self._min_lock_seconds
            and getattr(info, "language", None)
        ):
            self._detected = info.language

        return text
