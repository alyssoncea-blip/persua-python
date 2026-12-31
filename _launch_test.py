import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import config
cfg = config.load_config()
cfg["transcriber"]["model_size"] = "tiny"  # ja em cache (evita baixar o 'small')
cfg["audio"]["mode"] = "manual"            # testa o pipeline Fase 1 (gravar->IA)

from PySide6.QtWidgets import QApplication
from main import Controller
from ui.overlay import Overlay

app = QApplication.instance() or QApplication([])
overlay = Overlay(exclude_capture=False)   # offscreen: sem handle Win32 real
ctrl = Controller(cfg, overlay)

# 1) aguarda a inicializacao preguicosa (transcriber + provider)
t0 = time.time()
while (ctrl._transcriber is None or ctrl._provider is None) and time.time() - t0 < 90:
    app.processEvents(); time.sleep(0.05)
print(f"[1] lazy init -> transcriber={ctrl._transcriber is not None} provider={type(ctrl._provider).__name__ if ctrl._provider else None}")

# 2) simula toggle: comecar a gravar (modo manual)
ctrl.on_toggle()
print(f"[2] gravando={ctrl._recording} status={overlay._status.text()!r}")
time.sleep(1.5)  # 'usuario falando' (aqui sera ruido ambiente)

# 3) toggle de novo: parar -> processa em background
ctrl.on_toggle()
print(f"[3] parou; processando... status={overlay._status.text()!r}")

# 4) bombeia eventos ate chegar a um estado final
t0 = time.time(); last = overlay._status.text()
final = None
while time.time() - t0 < 40:
    app.processEvents(); time.sleep(0.05)
    cur = overlay._status.text()
    if cur != last:
        print(f"    status -> {cur!r}"); last = cur
    if cur.startswith(("Sugestão", "Não entendi", "Erro")):
        final = cur; break

print(f"[4] status final = {overlay._status.text()!r}")
print(f"    corpo = {overlay._body.toPlainText()[:100]!r}")

# 5) checa a fiação do modo VAD (Fase 2): ligar/desligar a escuta continua
cfg["audio"]["mode"] = "vad"
ctrl2 = Controller(cfg, overlay)
t0 = time.time()
while ctrl2._transcriber is None and time.time() - t0 < 90:
    app.processEvents(); time.sleep(0.05)
ctrl2.on_toggle()
print(f"[5] VAD: listening={ctrl2._listening} (esperado True)")
vad_ok = ctrl2._listening
ctrl2.on_toggle()
print(f"    depois de parar: listening={ctrl2._listening} (esperado False)")

ok = final is not None and vad_ok
print("LAUNCH OK" if ok else "LAUNCH PARCIAL (ver acima)")
sys.exit(0)
