"""
Diagnóstico ao vivo da captura de áudio do Persua.

Rode o script e, durante os 30 segundos, TOQUE UM VÍDEO (ou fale no mic).
Ele mostra por fonte (mic / sistema) o nível de RMS e simula o VAD do app
(mesma configuração do config.json), dizendo exatamente onde está falhando:

  - "sistema = 0" -> o vídeo NÃO está saindo pelo device padrão (loopback só
    captura o alto-falante/fone PADRÃO do Windows).
  - "RMS baixo" -> volume baixo ou threshold do VAD alto.
  - "VAD disparou" -> o app FUNCIONARIA; o problema era outro (escuta
    desligada, IA ainda carregando, etc.).
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pyaudiowpatch as pyaudio

ROOT = Path(__file__).resolve().parent
cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
THRESH = cfg.get("vad", {}).get("threshold", 0.02)
MIN_SILENCE = cfg.get("vad", {}).get("min_silence_ms", 700)
MIN_SPEECH = cfg.get("vad", {}).get("min_speech_ms", 250)
SOURCE = cfg.get("audio", {}).get("source", "both")

SECONDS = 30


def find_loopback(pa):
    wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
    spk = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
    if spk.get("isLoopbackDevice"):
        return spk
    for lb in pa.get_loopback_device_info_generator():
        if spk["name"] in lb["name"]:
            return lb
    return None


def to_mono16k(data: bytes, rate: int, channels: int) -> np.ndarray:
    arr = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
    if channels > 1:
        arr = arr.reshape(-1, channels).mean(axis=1)
    if rate != 16000:
        n_out = int(round(len(arr) * 16000 / rate))
        x_old = np.linspace(0.0, 1.0, num=len(arr), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=n_out, endpoint=False)
        arr = np.interp(x_new, x_old, arr)
    return arr.astype(np.float32)


class VadSim:
    """Réplica do VAD do app (core/vad.py) com relatório."""

    def __init__(self, threshold):
        self.threshold = threshold
        self.block_ms = 50
        self._silence_blocks = max(1, -(-MIN_SILENCE // self.block_ms))
        self._min_speech_blocks = max(1, -(-MIN_SPEECH // self.block_ms))
        self.reset()

    def reset(self):
        self._in_speech = False
        self._silence_run = 0
        self._speech_blocks = 0
        self._top_rms = 0.0

    def feed(self, block: np.ndarray):
        rms = float(np.sqrt(np.mean(block.astype(np.float32) ** 2)))
        self._top_rms = max(self._top_rms, rms)
        speech = rms >= self.threshold
        if not self._in_speech:
            if speech:
                self._in_speech = True
                self._silence_run = 0
                self._speech_blocks = 1
            return None
        self._speech_blocks += speech
        if speech:
            self._silence_run = 0
        else:
            self._silence_run += 1
        if self._silence_run >= self._silence_blocks and self._speech_blocks >= self._min_speech_blocks:
            dur = self._speech_blocks * 0.05
            self.reset()
            return dur
        return None


def main():
    print(f"Fonte do config: {SOURCE} | VAD threshold: {THRESH} | escutando {SECONDS}s...")
    print(">>> TOQUE SEU VÍDEO AGORA (ou fale no microfone) <<<\n")
    pa = pyaudio.PyAudio()

    targets = []  # (kind, stream, rate, ch)
    kinds = {"mic": ["mic"], "system": ["system"], "both": ["mic", "system"]}.get(SOURCE, ["mic", "system"])
    for kind in kinds:
        try:
            if kind == "mic":
                info = pa.get_default_input_device_info()
                label = "MIC"
            else:
                info = find_loopback(pa)
                if info is None:
                    print("! Nenhum loopback encontrado")
                    continue
                label = "SISTEMA"
            ch = int(info["maxInputChannels"]) or 1
            rate = int(info["defaultSampleRate"])
            stream = pa.open(
                format=pyaudio.paInt16, channels=ch, rate=rate, input=True,
                input_device_index=info["index"], frames_per_buffer=1024,
            )
            targets.append((kind, label, stream, rate, ch))
            print(f"[OK] {label}: {info['name']} ({rate}Hz, {ch}ch)")
        except Exception as exc:
            print(f"[ERRO] {kind}: {exc}")

    if not targets:
        print("Nada foi aberto. Abortando.")
        return

    vads = {k: VadSim(THRESH) for (k, *_r) in targets}
    stats = {k: {"top": 0.0, "live": 0.0} for (k, *_r) in targets}
    hmm = 16000 * 0.05  # 50 ms por lado
    n_blocks = int(SECONDS / 0.05)

    def drain(stream, rate, ch) -> np.ndarray:
        out = np.zeros(0, dtype=np.float32)
        while stream.get_read_available() >= 1024:
            out = np.concatenate([out, to_mono16k(stream.read(1024, exception_on_overflow=False), rate, ch)])
        return out

    print("\n-- ao vivo (atualização 1x/seg) --")
    for sec in range(SECONDS):
        for sec_alive in range(20):
            time.sleep(0.05)
            for k, _label, s, r, c in targets:
                data = drain(s, r, c)
                for i in range(0, len(data), int(hmm)):
                    blk = data[i:i + int(hmm)]
                    if len(blk) < int(hmm):
                        continue
                    rms = float(np.sqrt(np.mean(blk ** 2)))
                    stats[k]["top"] = max(stats[k]["top"], rms)
                    stats[k]["live"] = rms
                    utter = vads[k].feed(blk)
                    if utter is not None:
                        print(f"   >>> VAD DISPAROU via {k.upper()}: fala de ~{utter:.1f}s")
        line = " | ".join(
            f"{k}: live {stats[k]['live']:6.4f}  max {stats[k]['top']:6.4f}"
            + ("" if stats[k]["top"] >= THRESH else f"  <{THRESH} ABERTO")
            for (k, *_r) in targets
        )
        print(f"{sec+1:2d}s  {line}")

    pa.terminate()
    print("\n-- diagnóstico --")
    for k, label, *_r in targets:
        top = stats[k]["top"]
        fired = vads[k]._top_rms > 0 and top >= THRESH
        print(f"{label}: pico RMS {top:.4f} | threshold {THRESH} | "
              + ("PASSARIA no VAD ✓" if top >= THRESH else
                 "NÃO passa no VAD ✗ — nada detectado nesta fonte"))

    sys_out = next((stats[k] for k, *_r in targets if k == "system"), None)
    if sys_out and sys_out["top"] < THRESH:
        print("\n⇒ O áudio do vídeo não chegou ao LOOPBACK. Verifique em Configurações do")
        print("  Windows > Som > Saída qual é o DISPOSITIVO PADRÃO: o app só captura o")
        print("  output padrão. Se o vídeo toca em fones/saída digital diferente do padrão,")
        print("  ou o volume do app era muito baixo, o 'sistema' fica em silêncio.")
    all_low = all(stats[k]["top"] < THRESH for k, *_r in targets)
    if all_low:
        print("\n⇒ Nenhuma fonte passou do threshold. Teste também subir o volume do vídeo")
        print("  ou baixar vad.threshold no config.json (ex.: 0.005) e rodar de novo.")


if __name__ == "__main__":
    main()
