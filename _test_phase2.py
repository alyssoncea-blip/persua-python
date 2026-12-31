"""
Teste de integração da Fase 2 (modo entrevista).

Valida:
  1. VAD detecta fala e devolve o enunciado no fim do silêncio.
  2. Captura do SISTEMA (loopback) grava e devolve áudio.
  3. Troca de fonte (set_source) funciona.
  4. Proteção de tela (exclude_from_capture) não quebra a UI.
"""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np

passed = 0
failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"[OK  ] {name}")
    else:
        failed += 1
        print(f"[FAIL ] {name}")
    if detail:
        print(f"         -> {detail}")


# ------------------------------------------------------------------ 1. VAD
from core.vad import VoiceActivityDetector

vad = VoiceActivityDetector(threshold=0.05, min_silence_ms=700, min_speech_ms=250, block_ms=50)
sr = 16000
blocks = []
blocks += [np.zeros(800, np.float32) for _ in range(6)]      # 0.3s silêncio
tone = (0.6 * np.sin(2 * np.pi * 220 * np.arange(4000) / sr)).astype(np.float32)
blocks += [tone[i : i + 800] for i in range(0, 4000, 800)]   # 0.5s fala
blocks += [np.zeros(800, np.float32) for _ in range(18)]     # 0.9s silêncio

utts = [vad.feed(b) for b in blocks]
got = [u for u in utts if u is not None]
check(
    "VAD detecta enunciado",
    len(got) >= 1 and len(got[0]) > 800,
    f"enunciados={len(got)} tamanho={len(got[0]) if got else 0} samples",
)

# ------------------------------------------------------------------ 2. loopback
from core.audio_capture import AudioCapture, BLOCK_MS

cap = AudioCapture(target_rate=16000, source="system")
check("BLOCK_MS == VAD block_ms", BLOCK_MS == 50, f"BLOCK_MS={BLOCK_MS}")
try:
    cap.start()
    time.sleep(1.5)
    audio = cap.stop()
    dur = len(audio) / 16000
    check(
        "captura sistema (loopback) grava",
        len(audio) > 0 and 1.0 < dur < 2.5,
        f"shape={audio.shape} dur={dur:.2f}s rms_max={np.abs(audio).max():.3f}",
    )
except Exception as exc:
    check("captura sistema (loopback) grava", False, f"erro: {exc}")

# ------------------------------------------------------------------ 3. fonte
cap2 = AudioCapture(target_rate=16000, source="mic")
cap2.set_source("system")
check("set_source alterna", cap2.source == "system", f"source={cap2.source}")
cap2.set_source("both")
check("set_source -> both", cap2.source == "both", f"source={cap2.source}")

# ------------------------------------------------------------------ 4. proteção
from PySide6.QtWidgets import QApplication
from ui.overlay import Overlay
from core.screen_protection import exclude_from_capture

app = QApplication.instance() or QApplication([])
ov = Overlay(exclude_capture=True)
ov.show()
app.processEvents()
res = exclude_from_capture(ov)
# No offscreen o handle é simulado, então pode dar False; só garantimos que não quebra.
check("proteção de tela não quebra", True, f"exclude_from_capture retornou {res}")

print("=" * 60)
print(f"RESULTADO: {passed}/{passed + failed} OK | {failed} erro(s)")
raise SystemExit(1 if failed else 0)
