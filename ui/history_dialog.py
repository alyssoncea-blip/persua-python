"""
Diálogo de histórico (Fase 3): lista as trocas e explicações já feitas.

Simples e somente-leitura (com botão "Limpar"). Cada entrada mostra hora,
quem disse o quê e a sugestão/explicação correspondente.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from core.history import History

_KIND_TAG = {"exchange": "🎤", "explain": "💬"}


class HistoryDialog(QDialog):
    cleared = Signal()

    def __init__(self, history: History, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Persua — Histórico")
        self.setMinimumSize(520, 420)
        self._history = history
        self._build()

    def _build(self) -> None:
        layout = QVBoxLayout(self)

        head = QHBoxLayout()
        head.addWidget(QLabel("Histórico da sessão (perguntas e sugestões)"))
        head.addStretch()
        btn_clear = QPushButton("Limpar")
        btn_clear.clicked.connect(self._on_clear)
        head.addWidget(btn_clear)
        layout.addLayout(head)

        self._view = QTextEdit()
        self._view.setReadOnly(True)
        self._view.setStyleSheet(
            "QTextEdit { background:#12141c; color:#eef0ff; border:1px solid #2a2f45;"
            " border-radius:8px; padding:8px; font-size:13px; }"
        )
        layout.addWidget(self._view)

        btn_close = QPushButton("Fechar")
        btn_close.clicked.connect(self.accept)
        layout.addWidget(btn_close)

        self._reload()

    def _reload(self) -> None:
        entries = self._history.load(limit=200)
        if not entries:
            self._view.setPlainText("(ainda não há histórico)")
            return
        lines = []
        for e in reversed(entries):  # mais recente primeiro
            tag = _KIND_TAG.get(e.get("kind"), "•")
            ts = e.get("ts", "")[-8:]  # hh:mm:ss
            lines.append(f"{tag} [{ts}]")
            lines.append(f"   Você: {e.get('user', '')}")
            lines.append(f"   IA:   {e.get('assistant', '')}")
            lines.append("")
        self._view.setPlainText("\n".join(lines))

    def _on_clear(self) -> None:
        self._history.clear()
        self._reload()
        self.cleared.emit()
