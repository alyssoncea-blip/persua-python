"""
Captura de áudio via WASAPI — `pyaudiowpatch` (Fase 1 + Fase 2).

Fontes suportadas (`source`):
  "mic"    — microfone padrão
  "system" — loopback: o que sai pelos seus alto-falantes/fones (a voz do
             entrevistador numa call). É o coração do "modo entrevista".
  "both"   — mixa microfone + sistema.

Dois modos de uso:
  start() / stop()                — manual (Fase 1): acumula e devolve o áudio.
  start_listening(cb, vad) / ...  — contínuo (Fase 2): o VAD detecta enunciados
                                    e chama `cb(audio_16k)` a cada fala concluída.

Cada fonte roda num thread próprio (gravando na taxa nativa e já reamostrando
para 16 kHz mono). Um thread consumidor mixa as fontes (somando as amostras) e
alimenta o VAD em passos de ~50 ms.
"""
from __future__ import annotations

import collections
import threading
import time

import numpy as np
import pyaudiowpatch as pyaudio

from .vad import VoiceActivityDetector

BLOCK_FRAMES = 1024      # frames lidos por leitura no stream nativo
BLOCK_MS = 50            # passo do consumidor / do VAD
MAX_PIPE_SAMPLES = 32000 # limite por fonte (evita crescimento indefinido)


class _SourcePipe:
    """Buffer FIFO por fonte, thread-safe, em amostras float32 16 kHz."""

    def __init__(self):
        self._chunks: collections.deque[np.ndarray] = collections.deque()
        self._lock = threading.Lock()
        self._size = 0

    def push(self, arr: np.ndarray) -> None:
        with self._lock:
            self._chunks.append(arr.astype(np.float32, copy=False))
            self._size += len(arr)
            if self._size > MAX_PIPE_SAMPLES:  # descarta o mais antigo
                while self._size > MAX_PIPE_SAMPLES and self._chunks:
                    old = self._chunks.popleft()
                    self._size -= len(old)

    def take(self, n: int) -> np.ndarray:
        """Retorna os próximos n samples (preenchendo com silêncio se faltar)."""
        with self._lock:
            out: list[np.ndarray] = []
            need = n
            while need > 0 and self._chunks:
                c = self._chunks[0]
                if len(c) <= need:
                    out.append(c)
                    need -= len(c)
                    self._chunks.popleft()
                else:
                    out.append(c[:need])
                    self._chunks[0] = c[need:]
                    need = 0
            self._size -= (n - need)
        arr = np.concatenate(out) if out else np.zeros(0, dtype=np.float32)
        if len(arr) < n:
            arr = np.concatenate([arr, np.zeros(n - len(arr), dtype=np.float32)])
        return arr


class AudioCapture:
    def __init__(self, target_rate: int = 16000, source: str = "mic"):
        self.target_rate = target_rate
        self.source = source
        self._running = False
        self._threads: list[threading.Thread] = []
        self._pipes: list[_SourcePipe] = []
        self._on_utterance = None
        self._vad: VoiceActivityDetector | None = None
        self._manual_audio = np.zeros(0, dtype=np.float32)

    @property
    def is_running(self) -> bool:
        return self._running

    # Compatibilidade com a Fase 1:
    @property
    def is_recording(self) -> bool:
        return self._running

    # ------------------------------------------------------------------
    # Modo manual (Fase 1)
    # ------------------------------------------------------------------
    def start(self) -> None:
        self._begin(vad=None, on_utterance=None)

    def stop(self) -> np.ndarray:
        self._end()
        return self._manual_audio

    # ------------------------------------------------------------------
    # Modo contínuo com VAD (Fase 2)
    # ------------------------------------------------------------------
    def start_listening(self, on_utterance, vad: VoiceActivityDetector) -> None:
        self._begin(vad=vad, on_utterance=on_utterance)

    def stop_listening(self) -> None:
        self._end()

    # ------------------------------------------------------------------
    def set_source(self, source: str) -> None:
        """Troca a fonte. Se já estiver capturando, reinicia."""
        if source == self.source:
            return
        was_running = self._running
        if was_running:
            self._end()
        self.source = source
        if was_running:
            # reinicia no mesmo modo
            if self._vad is not None:
                # o caller deve chamar start_listening de novo; aqui só sinalizamos
                pass
            else:
                self.start()

    # ------------------------------------------------------------------
    def _begin(self, vad, on_utterance) -> None:
        if self._running:
            return
        self._vad = vad
        self._on_utterance = on_utterance
        self._manual_audio = np.zeros(0, dtype=np.float32)
        self._running = True

        pa = pyaudio.PyAudio()
        try:
            streams = self._open_streams(pa, self.source)
        except Exception:
            self._running = False
            pa.terminate()
            raise

        self._pipes = [_SourcePipe() for _ in streams]
        block_out = int(self.target_rate * BLOCK_MS / 1000)

        # um thread por fonte
        for (kind, stream, rate, ch), pipe in zip(streams, self._pipes):
            t = threading.Thread(
                target=self._source_loop, args=(pipe, stream, rate, ch), daemon=True
            )
            t.start()
            self._threads.append(t)

        # thread consumidor (mixa + VAD)
        cons = threading.Thread(
            target=self._consumer_loop, args=(self._pipes, block_out), daemon=True
        )
        cons.start()
        self._threads.append(cons)
        self._pa = pa
        self._streams = streams

    def _end(self) -> None:
        self._running = False
        for t in self._threads:
            t.join(timeout=2.0)
        self._threads = []
        # fecha streams e termina o PyAudio
        try:
            for (_kind, stream, _r, _c) in self._streams:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            self._pa.terminate()
        except Exception:
            pass

    # ------------------------------------------------------------------
    def _open_streams(self, pa, source: str):
        kinds = {"mic": ["mic"], "system": ["system"], "both": ["mic", "system"]}[source]
        streams = []
        for kind in kinds:
            if kind == "mic":
                info = pa.get_default_input_device_info()
            else:
                info = self._find_loopback(pa)
                if info is None:
                    raise RuntimeError(
                        "Nenhum dispositivo de loopback (áudio do sistema) encontrado."
                    )
            ch = int(info["maxInputChannels"]) or 1
            rate = int(info["defaultSampleRate"])
            stream = pa.open(
                format=pyaudio.paInt16,
                channels=ch,
                rate=rate,
                input=True,
                input_device_index=info["index"],
                frames_per_buffer=BLOCK_FRAMES,
            )
            streams.append((kind, stream, rate, ch))
        return streams

    @staticmethod
    def _find_loopback(pa):
        """Device de loopback que espelha o alto-falante padrão."""
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        spk = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
        if spk.get("isLoopbackDevice"):
            return spk
        for lb in pa.get_loopback_device_info_generator():
            if spk["name"] in lb["name"]:
                return lb
        return None

    # ------------------------------------------------------------------
    def _source_loop(self, pipe: _SourcePipe, stream, rate: int, channels: int) -> None:
        # Polling em vez de read() bloqueante: o loopback do WASAPI não entrega
        # frames enquanto nada está tocando — um read() bloqueante travaria aqui.
        while self._running:
            try:
                if stream.get_read_available() < BLOCK_FRAMES:
                    time.sleep(0.005)
                    continue
                data = stream.read(BLOCK_FRAMES, exception_on_overflow=False)
            except Exception:
                break
            pipe.push(self._to_mono16k(data, rate, channels))

    def _consumer_loop(self, pipes: list[_SourcePipe], block_out: int) -> None:
        manual = np.zeros(0, dtype=np.float32)
        try:
            while self._running:
                mixed = np.zeros(block_out, dtype=np.float32)
                for p in pipes:
                    mixed += p.take(block_out)  # soma = mix
                if self._vad is not None:
                    utter = self._vad.feed(mixed)
                    if utter is not None and self._on_utterance is not None:
                        self._on_utterance(utter)
                else:
                    manual = np.concatenate([manual, mixed])
                time.sleep(BLOCK_MS / 1000.0)
        finally:
            self._manual_audio = manual

    # ------------------------------------------------------------------
    def _to_mono16k(self, data: bytes, rate: int, channels: int) -> np.ndarray:
        arr = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
        if channels > 1:
            arr = arr.reshape(-1, channels).mean(axis=1)
        if rate != self.target_rate:
            arr = self._resample(arr, rate, self.target_rate)
        return arr.astype(np.float32)

    @staticmethod
    def _resample(audio: np.ndarray, orig: int, target: int) -> np.ndarray:
        if audio.size == 0 or orig == target:
            return audio.astype(np.float32)
        n_out = int(round(len(audio) * target / orig))
        x_old = np.linspace(0.0, 1.0, num=len(audio), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=n_out, endpoint=False)
        return np.interp(x_new, x_old, audio).astype(np.float32)
