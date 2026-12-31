"""
Teste de integração da Fase 3 (portfólio): histórico, configurações,
clique-numa-palavra-explica e overlay. Tudo offscreen, sem rede.
"""
import os
import copy
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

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


# ------------------------------------------------------------------ 1. History
from core.history import History

tmp = Path(tempfile.mkdtemp())
hist = History(path=tmp / "h.jsonl")
hist.add("O que é polimorfismo?", "É a capacidade...", kind="exchange")
hist.add("polimorfismo", "Em POO...", kind="explain")
entries = hist.load()
check(
    "History grava e carrega",
    len(entries) == 2 and entries[0]["user"].startswith("O que"),
    f"n={len(entries)} kinds={[e['kind'] for e in entries]}",
)
hist.clear()
check("History limpa", hist.load() == [], f"após clear n={len(hist.load())}")

# ------------------------------------------------------------------ 2. Settings
import config as config_mod
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
cfg = config_mod.load_config()

from ui.settings import SettingsDialog

dlg = SettingsDialog(copy.deepcopy(cfg))
check(
    "Settings carrega valores",
    dlg._w["provider"].currentData() == cfg["provider"]
    and dlg._w["source"].currentData() == cfg["audio"]["source"],
    f"provider={dlg._w['provider'].currentData()} source={dlg._w['source'].currentData()}",
)
# troca provedor p/ api e confere que o grupo da API aparece
dlg._w["provider"].setCurrentIndex(dlg._w["provider"].findData("api"))
check(
    "Settings mostra grupo da API",
    dlg._g_api.isVisible() or not dlg._g_api.isHidden(),
    f"api visível={not dlg._g_api.isHidden()}",
)
# coleta sem gravar disco
dlg._w["source"].setCurrentIndex(dlg._w["source"].findData("both"))
collected = dlg._collect()
check(
    "Settings coleta (source=both)",
    collected["audio"]["source"] == "both" and collected["provider"] == "api",
    f"source={collected['audio']['source']} provider={collected['provider']}",
)

# ------------------------------------------------------------------ 3. HistoryDialog
from ui.history_dialog import HistoryDialog

hist2 = History(path=tmp / "h2.jsonl")
hist2.add("pergunta", "resposta")
hd = HistoryDialog(hist2)
check(
    "HistoryDialog carrega",
    "pergunta" in hd._view.toPlainText(),
    f"texto contém 'pergunta'={'pergunta' in hd._view.toPlainText()}",
)

# ------------------------------------------------------------------ 4. Overlay word-click
from ui.overlay import Overlay

ov = Overlay(exclude_capture=False)
ov.show_response("O polimorfismo permite tratar objetos de forma genérica.")
check(
    "Overlay expõe word_clicked",
    hasattr(ov, "word_clicked"),
    f"signals={[s for s in dir(ov) if 'word' in s]}",
)
ov.show_explanation("polimorfismo", "Permite que uma mesma interface atenda tipos diferentes.")
check(
    "Overlay mostra explicação",
    ov._explain.isVisible() and ov._explain.text().startswith("💬"),
    f"visível={ov._explain.isVisible()} texto={ov._explain.text()[:30]!r}",
)
ov.show_response("nova resposta")
check("Overlay limpa explicação ao novo response", not ov._explain.isVisible())

# ------------------------------------------------------------------ 4b. mover / redimensionar
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent


def _mouse(widget, etype, gpos, buttons):
    local = QPointF(widget.mapFromGlobal(gpos.toPoint()))
    return QMouseEvent(etype, local, gpos, Qt.MouseButton.LeftButton, buttons,
                       Qt.KeyboardModifier.NoModifier)


ov.move(100, 100); app.processEvents()
_tb = ov._titlebar
_s = QPointF(ov.frameGeometry().topLeft())
_tb.mousePressEvent(_mouse(_tb, QEvent.Type.MouseButtonPress, _s, Qt.MouseButton.LeftButton))
_tb.mouseMoveEvent(_mouse(_tb, QEvent.Type.MouseMove, QPointF(350, 300), Qt.MouseButton.LeftButton))
_tb.mouseReleaseEvent(_mouse(_tb, QEvent.Type.MouseButtonRelease, QPointF(350, 300), Qt.MouseButton.NoButton))
check("Overlay arrasta (move)", (ov.x(), ov.y()) == (350, 300), f"pos=({ov.x()},{ov.y()})")

ov.resize(400, 200); app.processEvents()
_g = ov._grip
_gs = QPointF(ov.frameGeometry().bottomRight())
_g.mousePressEvent(_mouse(_g, QEvent.Type.MouseButtonPress, _gs, Qt.MouseButton.LeftButton))
_g.mouseMoveEvent(_mouse(_g, QEvent.Type.MouseMove, QPointF(_gs.x() + 160, _gs.y() + 120), Qt.MouseButton.LeftButton))
_g.mouseReleaseEvent(_mouse(_g, QEvent.Type.MouseButtonRelease, QPointF(_gs.x() + 160, _gs.y() + 120), Qt.MouseButton.NoButton))
check("Overlay redimensiona (grip)", (ov.width(), ov.height()) == (560, 320),
      f"size={ov.width()}x{ov.height()}")

# ------------------------------------------------------------------ 5. Controller apply_config + explain
from main import Controller


class MockProvider:
    def ask(self, messages, system=None):
        return "resposta mock da IA"


cfg2 = copy.deepcopy(cfg)
cfg2["transcriber"]["model_size"] = "tiny"  # rápido e em cache
ctrl = Controller(cfg2, ov, tray=None, history=History(path=tmp / "h3.jsonl"))

# espera lazy_init (tiny)
t0 = time.time()
while (ctrl._transcriber is None or ctrl._provider is None) and time.time() - t0 < 90:
    app.processEvents(); time.sleep(0.05)

# aplica config mudando source/mode/assistant
newcfg = copy.deepcopy(cfg2)
newcfg["audio"]["source"] = "mic"
newcfg["audio"]["mode"] = "manual"
ctrl.apply_config(newcfg)
check(
    "apply_config aplica ao vivo",
    ctrl._source == "mic" and ctrl._mode == "manual" and ctrl.config is newcfg,
    f"source={ctrl._source} mode={ctrl._mode}",
)

# explain com provider mock
ctrl._provider = MockProvider()
ctrl.on_explain_word("polimorfismo")
t0 = time.time()
while not ov._explain.isVisible() and time.time() - t0 < 5:
    app.processEvents(); time.sleep(0.02)
check(
    "Clique-palavra explica",
    ov._explain.isVisible() and "polimorfismo" in ov._explain.text(),
    f"texto={ov._explain.text()[:40]!r}",
)
check(
    "Explain grava no histórico",
    any(e["kind"] == "explain" for e in ctrl.history.load()),
    f"entradas={len(ctrl.history.load())}",
)

print("=" * 60)
print(f"RESULTADO: {passed}/{passed + failed} OK | {failed} erro(s)")
raise SystemExit(1 if failed else 0)
