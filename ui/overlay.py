"""
Overlay flutuante que mostra o status e a sugestão de resposta.

Janela:
  - sem moldura (frameless)
  - translúcida (fundo arredondado sobre o desktop)
  - sempre no topo (always-on-top)
  - não aparece na barra de tarefas (Qt.Tool)
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer, Slot, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QTextCursor, QTextOption
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QScrollArea,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.screen_protection import exclude_from_capture

CARD_STYLE = """
#card {
    background: rgba(18, 20, 28, 232);
    border: 2px solid rgba(120, 140, 255, 90);
    border-radius: 16px;
}
#card[active="true"] { border: 2px solid rgba(52, 211, 153, 180); }
#brand { color: #8b93ff; font-weight: bold; font-size: 12px; }
#mode { color: #6b7280; font-size: 11px; font-weight: bold; }
#mode[active="true"] { color: #34d399; }
#status { color: #c7cdf5; font-size: 12px; }
QToolButton#gear {
    color: #8b93ff; border: none; background: transparent; font-size: 16px;
    padding: 0 2px;
}
QToolButton#gear:hover { color: #c7cdf5; }
QMenu {
    background: rgba(24, 26, 36, 245);
    color: #eef0ff;
    border: 1px solid rgba(120, 140, 255, 90);
    border-radius: 10px;
    padding: 6px;
}
QMenu::item { padding: 6px 24px 6px 12px; border-radius: 6px; }
QMenu::item:selected { background: rgba(91, 99, 216, 120); }
QMenu::separator { height: 1px; background: rgba(120, 140, 255, 60); margin: 4px 8px; }
QTextEdit#body {
    color: #eef0ff; font-size: 15px; background: transparent;
    border: none; padding: 0;
}
#explain {
    color: #ffd479; font-size: 13px;
    background: rgba(90, 74, 20, 60);
    border: 1px solid rgba(255, 212, 120, 80);
    border-radius: 8px; padding: 6px;
}
#hint { color: #6b7280; font-size: 11px; }
"""


class _BodyEdit(QTextEdit):
    """Corpo clicável: emite a palavra sob o cursor ao clicar (Fase 3)."""

    word_clicked = Signal(str)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            cursor = self.cursorForPosition(event.position().toPoint())
            cursor.select(QTextCursor.SelectionType.WordUnderCursor)
            word = cursor.selectedText().strip()
            if word:
                self.word_clicked.emit(word)
                return  # não deixa o clique selecionar texto
        super().mousePressEvent(event)


class _StatusDot(QWidget):
    """Bolinha de estado: cinza = parado; verde PULSANTE = escutando/gravando."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(14, 14)
        self._base = QColor("#6b7280")   # cinza idle
        self._bright = False

        self._pulse = QTimer(self)
        self._pulse.setInterval(600)     # piscada suave
        self._pulse.timeout.connect(self._blink)

    def set_active(self, active: bool) -> None:
        self._base = QColor("#34d399") if active else QColor("#6b7280")
        if active:
            self._bright = True
            self._pulse.start()
        else:
            self._pulse.stop()
            self._bright = False
        self.update()

    def _blink(self) -> None:
        self._bright = not self._bright
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(self._base)
        if self._pulse.isActive() and self._bright:
            c = c.lighter(150)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawEllipse(1, 1, 12, 12)


class _TitleBar(QWidget):
    """Cabeçalho que arrasta a janela ao segurar e arrastar com o mouse.

    Como a janela é sem moldura, o movimento é feito à mão: guarda o offset
    entre o clique e o canto da janela e re-posiciona no mouseMove.
    """

    def __init__(self, window: QWidget):
        super().__init__()
        self._window = window
        self._offset = None
        self.setCursor(Qt.CursorShape.SizeAllCursor)  # sugere "arrastar"

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._offset = (
                event.globalPosition().toPoint() - self._window.frameGeometry().topLeft()
            )
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._window.move(event.globalPosition().toPoint() - self._offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._offset = None


class _ResizeGrip(QWidget):
    """Alça no canto inferior direito para redimensionar arrastando o mouse."""

    def __init__(self, window: QWidget):
        super().__init__()
        self._window = window
        self._start = None
        self._start_size = None
        self.setFixedSize(20, 20)
        self.setCursor(Qt.CursorShape.SizeFDiagCursor)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._start = event.globalPosition().toPoint()
            self._start_size = self._window.size()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._start is not None and event.buttons() & Qt.MouseButton.LeftButton:
            delta = event.globalPosition().toPoint() - self._start
            new_w = max(self._window.minimumWidth(), self._start_size.width() + delta.x())
            new_h = max(self._window.minimumHeight(), self._start_size.height() + delta.y())
            self._window.resize(new_w, new_h)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._start = None

    def paintEvent(self, event) -> None:
        # Três riscos diagonais (grip) no canto.
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor("#6b7280"))
        for i in range(3):
            off = 4 + i * 4
            p.drawLine(self.width() - off, self.height() - 3,
                       self.width() - 3, self.height() - off)


_SOURCES = [("mic", "Microfone"), ("system", "Sistema (voz do entrevistador)"), ("both", "Ambos")]
_MODES = [("vad", "Contínua (VAD)"), ("manual", "Manual (Ctrl+D)")]


class Overlay(QWidget):
    hide_requested = Signal()
    word_clicked = Signal(str)  # Fase 3: clique numa palavra da resposta
    mode_change_requested = Signal(str)   # "vad" | "manual" (engrenagem)
    source_change_requested = Signal(str) # "mic" | "system" | "both" (engrenagem)
    settings_requested = Signal()         # engrenagem -> Configurações…
    question_submitted = Signal(str)     # pergunta digitada no campo opcional

    def __init__(self, width: int = 440, exclude_capture: bool = True):
        super().__init__()
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        # Janela redimensionável: largura inicial fixa, mas altura livre e
        # mínimas para não virar um ponto.
        self.setMinimumSize(300, 160)
        self.resize(width, 240)
        self._exclude_capture = exclude_capture
        self._protected = False
        self._quick_mode = "vad"     # estado p/ marcar os checks da engrenagem
        self._quick_source = "system"

        # Canto superior direito da tela principal.
        screen = QApplication.primaryScreen().geometry()
        self.move(screen.width() - width - 28, 64)

        self._build_ui()

    def showEvent(self, event) -> None:
        # Aplica a proteção assim que a janela tem um handle (primeira exibição).
        super().showEvent(event)
        if self._exclude_capture and not self._protected:
            self._protected = exclude_from_capture(self)

    # ------------------------------------------------------------------
    # Engrenagem: seleção rápida do modo de uso
    # ------------------------------------------------------------------
    def _show_quick_settings(self) -> None:
        menu = QMenu(self)
        menu.setObjectName("quicksettings")

        # --- Modo de uso ------------------------------------------------
        mode_menu = menu.addMenu("Modo de uso")
        mode_acts = []
        for val, label in _MODES:
            act = mode_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(val == self._quick_mode)
            act.triggered.connect(lambda _=False, v=val: self.mode_change_requested.emit(v))
            mode_acts.append(act)

        # --- Fonte de áudio --------------------------------------------
        src_menu = menu.addMenu("Fonte de áudio")
        for val, label in _SOURCES:
            act = src_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(val == self._quick_source)
            act.triggered.connect(lambda _=False, v=val: self.source_change_requested.emit(v))

        menu.addSeparator()
        act_settings = menu.addAction("Configurações…")
        act_settings.triggered.connect(self.settings_requested.emit)

        menu.exec(self._gear.mapToGlobal(QPoint(0, self._gear.height())))

    @Slot(str, str)
    def set_quick_state(self, mode: str, source: str) -> None:
        """Sincroniza os checks da engrenagem com o estado real do Controller."""
        self._quick_mode = mode if mode in ("vad", "manual") else "vad"
        self._quick_source = source if source in ("mic", "system", "both") else "system"

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self._card = QFrame(self)
        self._card.setObjectName("card")
        self._card.setStyleSheet(CARD_STYLE)

        layout = QVBoxLayout(self._card)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(10)

        # Cabeçalho: marca + engrenagem + modo + status — numa barra que ARRASTA a janela
        self._titlebar = _TitleBar(self)
        header = QVBoxLayout(self._titlebar)
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(4)
        brand = QLabel("PERSUA · PY")
        brand.setObjectName("brand")
        self._gear = QToolButton()
        self._gear.setObjectName("gear")
        self._gear.setText("⚙")
        self._gear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._gear.setToolTip("Modo de uso e configurações")
        self._gear.setFixedSize(24, 24)
        self._gear.clicked.connect(self._show_quick_settings)
        row.addWidget(brand)
        row.addStretch()
        row.addWidget(self._gear)
        header.addLayout(row)
        # Linha do modo: bolinha de estado + texto em MAIÚSCULO (claro p/ ler)
        mode_row = QHBoxLayout()
        mode_row.setSpacing(6)
        self._dot = _StatusDot()
        self._mode = QLabel("")
        self._mode.setObjectName("mode")
        mode_row.addWidget(self._dot)
        mode_row.addWidget(self._mode)
        mode_row.addStretch()
        header.addLayout(mode_row)
        self._status = QLabel("Ctrl+D para ligar a escuta")
        self._status.setObjectName("status")
        header.addWidget(self._status)
        layout.addWidget(self._titlebar)

        # Corpo: resposta da IA (com rolagem) — clicável p/ explicar palavra
        self._body = _BodyEdit("A sugestão de resposta aparece aqui.")
        self._body.setObjectName("body")
        self._body.setWordWrapMode(QTextOption.WrapMode.WordWrap)
        self._body.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._body.setFont(QFont("Segoe UI", 15))
        self._body.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._body.word_clicked.connect(self.word_clicked.emit)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: transparent;")
        scroll.setWidget(self._body)
        layout.addWidget(scroll)

        # Área de explicação (Fase 3: clique numa palavra) — oculta por padrão
        self._explain = QLabel("")
        self._explain.setObjectName("explain")
        self._explain.setWordWrap(True)
        self._explain.setVisible(False)
        layout.addWidget(self._explain)

        # --- Campo opcional: digite uma pergunta para a IA responder ---
        # Fica acima do rodapé de atalhos; opcional — a escuta por voz segue valendo.
        self._input_row = QHBoxLayout()
        self._input_row.setSpacing(6)
        self._input = QLineEdit()
        self._input.setObjectName("question_input")
        self._input.setPlaceholderText("Digite uma pergunta… (Enter envia)")
        self._input.setStyleSheet(
            "QLineEdit#question_input { background: rgba(30, 33, 46, 235); color: #eef0ff; "
            "border: 1px solid rgba(120, 140, 255, 90); border-radius: 10px; padding: 6px 10px; font-size: 13px; }"
        )
        self._input.returnPressed.connect(self._emit_question)
        self._input_row.addWidget(self._input, 1)
        self._send_btn = QToolButton()
        self._send_btn.setObjectName("send_btn")
        self._send_btn.setText("➤")
        self._send_btn.setToolTip("Enviar pergunta para a IA")
        self._send_btn.setFixedSize(30, 30)
        self._send_btn.setStyleSheet(
            "QToolButton#send_btn { background: rgba(91, 99, 216, 180); color: #eef0ff; "
            "border: 1px solid rgba(120, 140, 255, 90); border-radius: 10px; font-size: 14px; }"
            "QToolButton#send_btn:hover { background: rgba(120, 130, 230, 210); }"
        )
        self._send_btn.clicked.connect(self._emit_question)
        self._input_row.addWidget(self._send_btn)
        layout.addLayout(self._input_row)

        # Rodapé: dica de atalhos
        hint = QLabel("Ctrl+D escuta · Ctrl+M fonte · Ctrl+B esconder · arraste p/ mover · clique numa palavra p/ explicar")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # Alça de redimensionamento (canto inferior direito)
        self._grip = _ResizeGrip(self)
        layout.addWidget(self._grip, alignment=Qt.AlignmentFlag.AlignRight)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._card)
        self._active = False  # estado visual atual (bolinha/borda/label)

    # ------------------------------------------------------------------
    @Slot(str)
    def set_status(self, text: str) -> None:
        self._status.setText(text)
        self.show()

    @Slot(str, bool)
    def set_mode(self, text: str, active: bool) -> None:
        self._mode.setText(text)
        if active == self._active:
            return
        self._active = active
        # Bolinha: verde pulsante (ativo) / cinza (parado)
        self._dot.set_active(active)
        # Borda do card: verde (ativo) / indigo (parado)
        self._card.setProperty("active", "true" if active else "false")
        self._card.style().unpolish(self._card)
        self._card.style().polish(self._card)
        self._mode.setProperty("active", "true" if active else "false")
        self._mode.style().unpolish(self._mode)
        self._mode.style().polish(self._mode)

    @Slot(str)
    def set_transcript(self, text: str) -> None:
        self._status.setText(f"Ouvi: {text[:58]} — consultando IA…")
        self._status.setToolTip(text)

    @Slot(str)
    def show_partial(self, text: str) -> None:
        self._body.setPlainText(text)
        self._explain.setVisible(False)
        self._status.setText("Respondendo…")
        self.show()

    @Slot(str)
    def show_response(self, text: str) -> None:
        self._body.setPlainText(text or "(resposta vazia)")
        self._explain.setVisible(False)   # limpa explicação anterior
        self._status.setText("Sugestão pronta ✓")
        self.show()

    @Slot(str)
    def show_error(self, text: str) -> None:
        self._body.setPlainText(f"⚠️ {text}")
        self._explain.setVisible(False)
        self._status.setText("Erro")
        self.show()

    @Slot(str, str)
    def show_explanation(self, word: str, text: str) -> None:
        """Fase 3: mostra a explicação de uma palavra clicada na resposta."""
        self._explain.setText(f"💬 {word}: {text}")
        self._explain.setVisible(True)
        self._status.setText(f"Explicação de “{word}”")
        self.show()

    def _emit_question(self) -> None:
        """Envia a pergunta digitada no campo opcional e limpa o campo."""
        text = self._input.text().strip()
        if text:
            self.question_submitted.emit(text)
            self._input.clear()

    @Slot()
    def toggle_visibility(self) -> None:
        self.setVisible(not self.isVisible())
