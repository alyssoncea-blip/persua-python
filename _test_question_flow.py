"""
Teste end-to-end do campo opcional de pergunta digitada.

Fluxo: Overlay._input -> _emit_question() -> question_submitted
-> Controller.on_question -> _text_queue -> _answer_loop -> provider -> response_ready.
"""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import config
from main import Controller
from ui.overlay import Overlay


def main() -> None:
    cfg = config.load_config()
    app = QApplication.instance() or QApplication([])
    overlay = Overlay(exclude_capture=False)
    overlay.resize(440, 320)
    overlay.show()
    ctrl = Controller(cfg, overlay)
    overlay.question_submitted.connect(ctrl.on_question)

    # Aguarda provider + transcriber inicializarem (lazy).
    t0 = time.time()
    while (ctrl._provider is None or ctrl._transcriber is None) and time.time() - t0 < 60:
        app.processEvents()
        time.sleep(0.05)
    print(f"[init] provider={type(ctrl._provider).__name__ if ctrl._provider else None} "
          f"transcriber={ctrl._transcriber is not None}")

    captured = {}
    ctrl.response_ready.connect(lambda r: captured.setdefault("response", r))

    # Simula o usuário digitando uma pergunta e enviando.
    overlay._input.setText("Qual é a capital da França?")
    overlay._emit_question()

    # Aguarda a resposta chegar (loop da IA).
    t0 = time.time()
    while "response" not in captured and time.time() - t0 < 60:
        app.processEvents()
        time.sleep(0.05)

    resp = captured.get("response", "")
    print(f"[resposta] {resp[:120]!r}")
    print(f"[overlay body] {overlay._body.toPlainText()[:120]!r}")
    print("END2END OK" if resp else "END2END FAIL (sem resposta)")


if __name__ == "__main__":
    main()