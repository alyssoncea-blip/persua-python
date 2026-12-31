"""
Detecção de fala por energia (VAD simples e offline).

A ideia: alimente com blocos de áudio (float32, 16 kHz) e ele devolve uma
"fala" completa (um enunciado) quando detecta fala seguida de silêncio por
`min_silence_ms`. É o que permite ao app enviar automaticamente a pergunta do
entrevistador assim que ele termina de falar.
"""
from __future__ import annotations

import math

import numpy as np


class VoiceActivityDetector:
    def __init__(
        self,
        samplerate: int = 16000,
        threshold: float = 0.02,
        min_silence_ms: int = 700,
        min_speech_ms: int = 250,
        block_ms: int = 100,
        lead_blocks: int = 3,
    ):
        """
        threshold:    RMS mínimo para considerar que há fala (ajuste se precisar).
        min_silence_ms: silêncio que encerra um enunciado.
        min_speech_ms:  fala mínima para o enunciado valer (evita ruído de clique).
        lead_blocks:  blocos de contexto (silêncio) guardados antes da fala.
        """
        self.threshold = threshold
        self._silence_blocks = max(1, math.ceil(min_silence_ms / block_ms))
        self._min_speech_blocks = max(1, math.ceil(min_speech_ms / block_ms))
        self._lead_blocks = lead_blocks
        self._max_blocks = math.ceil(28000 / block_ms)

        self._in_speech = False
        self._silence_run = 0
        self._speech_blocks = 0
        self._buffer: list[np.ndarray] = []
        self._leading: list[np.ndarray] = []

    def reset(self) -> None:
        self._in_speech = False
        self._silence_run = 0
        self._speech_blocks = 0
        self._buffer = []
        self._leading = []

    def feed(self, block: np.ndarray) -> np.ndarray | None:
        """Processa um bloco. Devolve o áudio do enunciado pronto, ou None."""
        rms = float(np.sqrt(np.mean(block.astype(np.float32) ** 2)))
        speech = rms >= self.threshold

        if not self._in_speech:
            # guarda um pouco de contexto antes da fala começar
            self._leading.append(block)
            if len(self._leading) > self._lead_blocks:
                self._leading.pop(0)
            if speech:
                self._in_speech = True
                self._silence_run = 0
                self._speech_blocks = 1
                self._buffer = list(self._leading)
            return None

        # dentro de uma fala
        self._buffer.append(block)
        if speech:
            self._speech_blocks += 1
            self._silence_run = 0
        else:
            self._silence_run += 1

        # Descarte cliques isolados mesmo que não atinjam a duração mínima.
        # Limite falas sem pausa para não acumular áudio indefinidamente.
        if self._silence_run >= self._silence_blocks or len(self._buffer) >= self._max_blocks:
            utterance = None
            if self._speech_blocks >= self._min_speech_blocks:
                utterance = np.concatenate(self._buffer).astype(np.float32)
            self.reset()
            return utterance

        return None
