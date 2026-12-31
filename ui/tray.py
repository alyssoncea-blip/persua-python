"""
Ícone na bandeja (system tray) com menu de ações (Fase 3).

Dá ao app um "chão" de verdade: mostrar/ocultar o overlay, ligar/desligar a
escuta, abrir Configurações/Histórico e **Sair** de fato (antes só dava pra sair
com Ctrl+C no terminal).

O ícone é desenhado por código (QPainter), então o projeto não depende de
arquivo de imagem externo.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def make_icon(state: str = "idle") -> QIcon:
    """Ícone de microfone; chevy/LED no canto mostra o estado:
    idle = cinza (parado) · on = verde (escutando/gravando)."""
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Fundo arredondado (indigo)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#5b63d8"))
    p.drawRoundedRect(0, 0, 64, 64, 16, 16)

    # Cápsula do microfone (branco)
    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(26, 13, 12, 24, 6, 6)

    # Arco (suporte do microfone)
    pen = QPen(QColor("#ffffff"), 4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    # drawArc usa 1/16 de grau; 200°→~2000, faixa inferior (180°..360°)
    p.drawArc(19, 17, 26, 26, 0 * 16, 180 * 16)

    # Haste + base
    p.drawLine(32, 43, 32, 50)
    p.drawLine(25, 50, 39, 50)

    # LED de estado (canto inferior direito)
    led = QColor("#9ca3af") if state == "idle" else QColor("#34d399")
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(led)
    p.drawEllipse(46, 46, 14, 14)

    p.end()
    return QIcon(pm)


class Tray(QObject):
    """Expõe signals para o Controller; cuida do menu e do estado dos itens."""

    toggle_overlay = Signal()
    toggle_listening = Signal()
    open_settings = Signal()
    open_history = Signal()
    quit_app = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tray = QSystemTrayIcon(make_icon())
        self._tray.setToolTip("Persua Python")

        menu = QMenu()
        self._act_overlay = QAction("Ocultar overlay", menu)
        self._act_listening = QAction("Ligar escuta", menu)
        act_settings = QAction("Configurações…", menu)
        act_history = QAction("Histórico…", menu)
        act_quit = QAction("Sair", menu)

        menu.addAction(self._act_overlay)
        menu.addAction(self._act_listening)
        menu.addSeparator()
        menu.addAction(act_settings)
        menu.addAction(act_history)
        menu.addSeparator()
        menu.addAction(act_quit)

        self._tray.setContextMenu(menu)

        self._act_overlay.triggered.connect(self.toggle_overlay.emit)
        self._act_listening.triggered.connect(self.toggle_listening.emit)
        act_settings.triggered.connect(self.open_settings.emit)
        act_history.triggered.connect(self.open_history.emit)
        act_quit.triggered.connect(self.quit_app.emit)
        # Clique simples no ícone alterna o overlay.
        self._tray.activated.connect(self._on_activated)

        self._tray.show()

    # ------------------------------------------------------------------
    def _on_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_overlay.emit()

    def set_overlay_visible(self, visible: bool) -> None:
        self._act_overlay.setText("Ocultar overlay" if visible else "Mostrar overlay")

    def set_listening(self, on: bool) -> None:
        self._act_listening.setText("Desligar escuta" if on else "Ligar escuta")
        # Ícone da bandeja também reflete o estado (LED verde quando ativo).
        self._tray.setIcon(make_icon("on" if on else "idle"))

    def notify(self, title: str, message: str) -> None:
        self._tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 3000)

    def hide(self) -> None:
        self._tray.hide()
