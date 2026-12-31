"""
Persua-like (Python) — ponto de entrada (Fase 1 + 2 + 3).

Fase 1 (manual): Ctrl+D grava um trecho -> transcreve -> IA -> overlay.
Fase 2 (modo entrevista): escuta contínua com VAD, captura do sistema (loopback)
    e overlay invisível no compartilhamento de tela.
Fase 3 (portfólio): bandeja com menu, tela de configurações, histórico de sessão
    e clique-numa-palavra para explicar.
"""
from __future__ import annotations

import sys
import threading
from queue import Empty, Full, Queue

from PySide6.QtCore import QObject, Signal, Slot
from PySide6.QtWidgets import QApplication

from config import load_config, save_config
from core.ai_provider import get_provider
from core.audio_capture import AudioCapture, BLOCK_MS
from core.history import History
from core.hotkeys import HotkeyManager
from core.providers.localai_provider import LocalAIProvider
from core.session import Session
from core.transcriber import Transcriber
from core.vad import VoiceActivityDetector
from ui.history_dialog import HistoryDialog
from ui.overlay import Overlay
from ui.settings import SettingsDialog
from ui.tray import Tray

SOURCES = ["mic", "system", "both"]
SOURCE_LABELS = {
    "mic": "microfone",
    "system": "sistema (entrevistador)",
    "both": "mike + sistema",
}

_EXPLAIN_SYSTEM = "Explique o conceito no contexto de uma entrevista de emprego em até duas frases."


class Controller(QObject):
    """Coordena áudio -> transcrição -> IA -> overlay (+ histórico, bandeja)."""

    # Signals thread-safe: emitidos de qualquer thread, entregues (queued)
    # nos slots da UI que rodam na thread principal.
    status = Signal(str)
    response_ready = Signal(str)
    response_partial = Signal(str)
    transcript_ready = Signal(str)
    error = Signal(str)
    mode_info = Signal(str, bool)      # (texto do modo, ativo?)
    explain_ready = Signal(str, str)   # (palavra, explicação)

    def __init__(self, config: dict, overlay: Overlay, tray: Tray | None = None,
                 history: History | None = None):
        super().__init__()
        self._overlay = overlay
        self._tray = tray
        self._config = config
        self._history = history or History()
        self._mode = config["audio"].get("mode", "vad")          # "vad" | "manual"
        self._source = config["audio"].get("source", "system")   # "mic"|"system"|"both"
        self._listening = False   # modo VAD ativo
        self._recording = False   # modo manual ativo (Fase 1)

        self.status.connect(overlay.set_status)
        self.response_ready.connect(overlay.show_response)
        self.response_partial.connect(overlay.show_partial)
        self.transcript_ready.connect(overlay.set_transcript)
        self.error.connect(overlay.show_error)
        self.mode_info.connect(overlay.set_mode)
        self.explain_ready.connect(overlay.show_explanation)

        self._audio = AudioCapture(
            target_rate=config["audio"]["samplerate"], source=self._source
        )
        self._vad_cfg = config.get("vad", {})
        self._transcriber = None
        self._provider = None
        self._session = self._build_session(config)
        # A transcrição continua na CPU enquanto o modelo gera na GPU.
        self._audio_queue = Queue(maxsize=8)
        self._text_queue = Queue(maxsize=16)
        threading.Thread(target=self._transcribe_loop, daemon=True).start()
        threading.Thread(target=self._answer_loop, daemon=True).start()

        self._emit_mode()
        self._sync_quick_state()
        self._reinit_provider(config)
        self.status.emit("Carregando modelo de transcrição…")
        threading.Thread(target=self._reinit_transcriber, args=(config,), daemon=True).start()

    # Expostos para os diálogos (configurações / histórico).
    @property
    def config(self) -> dict:
        return self._config

    @property
    def history(self) -> History:
        return self._history

    def _make_vad(self) -> VoiceActivityDetector:
        vc = self._vad_cfg
        return VoiceActivityDetector(
            samplerate=self._config["audio"]["samplerate"],
            threshold=vc.get("threshold", 0.02),
            min_silence_ms=vc.get("min_silence_ms", 700),
            min_speech_ms=vc.get("min_speech_ms", 250),
            block_ms=BLOCK_MS,
        )

    def _emit_mode(self) -> None:
        active = self._listening if self._mode == "vad" else self._recording
        label = SOURCE_LABELS.get(self._source, self._source)
        mode_name = "contínua (VAD)" if self._mode == "vad" else "manual (Ctrl+D)"
        # Estado explícito no texto — impossível confundir ligado/desligado.
        state = "○ PARADO"
        if active:
            state = "● ESCUTANDO" if self._mode == "vad" else "● GRAVANDO"
        self.mode_info.emit(f"{state} · {label} · {mode_name}", active)

    # ------------------------------------------------------------------
    # Inicialização (fora da UI)
    # ------------------------------------------------------------------
    @staticmethod
    def _build_session(config: dict) -> Session:
        context = config.get("context", {}) if config.get("provider") == "localai" else {}
        return Session(
            config.get("assistant", "interview"),
            profile_text=context.get("profile", ""), job_text=context.get("job", ""),
            response_language=config.get("response_language", "auto"),
        )

    @staticmethod
    def _build_transcriber(config: dict) -> Transcriber:
        tc = config["transcriber"]
        return Transcriber(
            model_size=tc["model_size"],
            device=tc["device"],
            compute_type=tc["compute_type"],
            language=tc.get("language"),
            vad_filter=tc.get("vad_filter", True),
            local_files_only=config.get("provider") == "localai",
        )

    # ------------------------------------------------------------------
    # Atalhos / bandeja
    # ------------------------------------------------------------------
    @Slot()
    def on_toggle(self) -> None:
        if self._transcriber is None or self._provider is None:
            self.status.emit("Ainda inicializando a IA, aguarde...")
            return
        if self._mode == "manual":
            self._toggle_manual()
        else:
            self._toggle_listening()

    def _toggle_listening(self) -> None:
        if not self._listening:
            try:
                vad = self._make_vad()
                self._audio.start_listening(self._on_utterance, vad)
                self._listening = True
                self._emit_mode()
                self.status.emit("Escutando… (Ctrl+D para parar)")
            except Exception as exc:
                self.error.emit(f"Falha ao iniciar a escuta: {exc}")
        else:
            self._listening = False
            self._audio.stop_listening()
            self._emit_mode()
            self.status.emit("Escuta parada — Ctrl+D para ligar")
        if self._tray:
            self._tray.set_listening(self._listening)

    def _toggle_manual(self) -> None:
        # Comportamento da Fase 1: Ctrl+D grava/para um trecho.
        if not self._recording:
            try:
                self._audio.start()
            except Exception as exc:
                self.error.emit(f"Falha ao gravar: {exc}")
                return
            self._recording = True
            self._emit_mode()
            self.status.emit("Gravando… (Ctrl+D para parar)")
        else:
            self._recording = False
            self._emit_mode()
            self.status.emit("Transcrevendo...")
            audio = self._audio.stop()
            self._on_utterance(audio)
        if self._tray:
            self._tray.set_listening(self._recording)

    @Slot()
    def toggle_overlay_visibility(self) -> None:
        visible = not self._overlay.isVisible()
        self._overlay.setVisible(visible)
        if self._tray:
            self._tray.set_overlay_visible(visible)

    @Slot()
    def on_hide(self) -> None:
        self._overlay.hide()
        if self._tray:
            self._tray.set_overlay_visible(False)

    @Slot()
    def cycle_source(self) -> None:
        new_source = SOURCES[(SOURCES.index(self._source) + 1) % len(SOURCES)]
        self.set_source(new_source)

    @Slot(str)
    def set_source(self, source: str) -> None:
        """Troca a fonte de áudio ao vivo (engrenagem do overlay ou Ctrl+M)."""
        if source not in SOURCES or source == self._source:
            return
        was_listening = self._listening

        if was_listening:
            self._listening = False
            self._audio.stop_listening()

        self._source = source
        self._config["audio"]["source"] = source
        self._audio.set_source(source)

        if was_listening:
            try:
                self._audio.start_listening(self._on_utterance, self._make_vad())
                self._listening = True
            except Exception as exc:
                self.error.emit(f"Falha ao trocar a fonte: {exc}")

        if self._tray:
            self._tray.set_listening(self._listening)
        self._sync_quick_state()
        self._persist()
        self._emit_mode()
        self.status.emit(f"Fonte: {SOURCE_LABELS.get(source, source)}")

    @Slot(str)
    def on_mode_change(self, mode: str) -> None:
        """Troca o modo de uso ao vivo: contínua (VAD) <-> manual (Ctrl+D)."""
        mode = mode if mode in ("vad", "manual") else "vad"
        if mode == self._mode:
            return

        # Encerra a atividade do modo atual (descarta gravação manual em curso).
        if self._listening:
            self._listening = False
            self._audio.stop_listening()
        if self._recording:
            self._recording = False
            self._audio.stop()

        self._mode = mode
        self._config["audio"]["mode"] = mode

        if self._tray:
            self._tray.set_listening(False)
        self._persist()
        self._emit_mode()
        mode_name = "escuta contínua (VAD)" if mode == "vad" else "manual (Ctrl+D)"
        self.status.emit(f"Modo de uso: {mode_name}")

    def _sync_quick_state(self) -> None:
        """Espelha modo/fonte nos checks do menu da engrenagem do overlay."""
        self._overlay.set_quick_state(self._mode, self._source)

    def _persist(self) -> None:
        try:
            save_config(self._config)
        except Exception as exc:
            self.error.emit(f"Erro ao salvar config.json: {exc}")

    # ------------------------------------------------------------------
    # Fase 3: clique numa palavra -> explica
    # ------------------------------------------------------------------
    @Slot(str)
    def on_explain_word(self, word: str) -> None:
        if not word:
            return
        if self._provider is None:
            self.status.emit("A IA ainda está inicializando…")
            return
        threading.Thread(target=self._explain, args=(word,), daemon=True).start()

    @Slot(str)
    def on_question(self, text: str) -> None:
        """Campo opcional: pergunta digitada -> mesmo fluxo da fala (IA -> overlay)."""
        text = (text or "").strip()
        if not text or self._provider is None:
            return
        try:
            self._text_queue.put_nowait((self._session, text))
        except Full:
            self.error.emit("Fila de perguntas cheia. Tente novamente.")

    def _explain(self, word: str) -> None:
        try:
            reply = self._provider.ask(
                [{"role": "user", "content": word}],
                system=f"{_EXPLAIN_SYSTEM}\n{self._session.language_instruction}",
            )
            self._history.add(word, reply, kind="explain")
            self.explain_ready.emit(word, reply)
        except Exception as exc:
            self.error.emit(f"Erro ao explicar “{word}”: {exc}")

    # ------------------------------------------------------------------
    # Fase 3: aplicar novas configurações (ao vivo)
    # ------------------------------------------------------------------
    @Slot(dict)
    def apply_config(self, new_config: dict) -> None:
        old = self._config
        was_listening = self._listening
        if was_listening:
            self._listening = False
            self._audio.stop_listening()
        self._config = new_config
        # A fábrica só lê a configuração. Troque antes de retomar a captura
        # para que uma fala offline nunca use o provedor anterior.
        changed = self._provider_changed(old, new_config)
        if changed or any(old.get(k) != new_config.get(k) for k in ("assistant", "context")):
            self._session = self._build_session(new_config)
        elif old.get("response_language") != new_config.get("response_language"):
            session = self._build_session(new_config)
            session.messages = self._session.messages.copy()
            self._session = session
        if changed:
            self._reinit_provider(new_config)

        # Modo / fonte / VAD
        self._mode = new_config["audio"].get("mode", "vad")
        new_source = new_config["audio"].get("source", "system")
        self._vad_cfg = new_config.get("vad", {})

        if new_source != self._source:
            self._source = new_source
            self._audio.set_source(new_source)
        if was_listening and self._provider is not None:
            try:
                self._audio.start_listening(self._on_utterance, self._make_vad())
                self._listening = True
            except Exception as exc:
                self.error.emit(f"Falha ao reiniciar a escuta: {exc}")
        if self._tray:
            self._tray.set_listening(self._listening)

        if self._transcriber_changed(old, new_config) or self._transcriber is None:
            threading.Thread(target=self._reinit_transcriber, args=(new_config,), daemon=True).start()

        self._emit_mode()
        self._sync_quick_state()
        self.status.emit("Configurações salvas ✓")

    @staticmethod
    def _provider_changed(old: dict, new: dict) -> bool:
        return any(
            old.get(k) != new.get(k)
            for k in ("provider", "localai", "ollama", "api", "opencode", "opencode_go", "custom_server")
        )

    @staticmethod
    def _transcriber_changed(old: dict, new: dict) -> bool:
        return old.get("transcriber") != new.get("transcriber")

    def _reinit_provider(self, cfg: dict) -> None:
        self._provider = None
        try:
            self._provider = get_provider(cfg)
        except Exception as exc:
            self.error.emit(f"Erro ao trocar provedor: {exc}")

    def _reinit_transcriber(self, cfg: dict) -> None:
        try:
            transcriber = self._build_transcriber(cfg)
            if cfg is self._config:
                self._transcriber = transcriber
                if self._provider is not None:
                    self.status.emit("Pronto — Ctrl+D para ligar a escuta.")
        except Exception as exc:
            if cfg is self._config:
                self.error.emit(f"Erro ao carregar transcrição: {exc}")

    def _on_utterance(self, audio) -> None:
        try:
            self._audio_queue.put_nowait((self._session, audio))
        except Full:
            self.error.emit("Fila de transcrição cheia. Uma fala foi descartada.")

    def _transcribe_loop(self) -> None:
        while True:
            session, audio = self._audio_queue.get()
            if session is not self._session:
                continue
            try:
                self.status.emit("Transcrevendo…")
                text = self._transcriber.transcribe(audio)
                if text:
                    self._text_queue.put_nowait((session, text))
                    self.status.emit(f"Ouvi: {text[:58]}")
                else:
                    self.status.emit("Não entendi a fala (áudio vazio ou ruído).")
            except Full:
                self.error.emit("Fila de respostas cheia. Uma fala foi descartada.")
            except Exception as exc:
                self.error.emit(f"Erro na transcrição: {exc}")

    def _answer_loop(self) -> None:
        while True:
            # Junta as partes da pergunta que chegaram durante a última resposta.
            pending = [self._text_queue.get()]
            while True:
                try:
                    pending.append(self._text_queue.get_nowait())
                except Empty:
                    break
            provider = self._provider
            session = self._session
            text = " ".join(t for origin, t in pending if origin is session)
            if not text or provider is None:
                continue
            try:
                self.transcript_ready.emit(text)
                messages = session.build_messages(text)
                if isinstance(provider, LocalAIProvider):
                    def partial(answer, origin=session):
                        if origin is self._session:
                            self.response_partial.emit(answer)

                    reply = provider.ask(messages, system=session.system, on_partial=partial)
                else:
                    reply = provider.ask(messages, system=session.system)
                if session is self._session:
                    session.add_exchange(text, reply)
                    self._history.add(text, reply, kind="exchange")
                    self.response_ready.emit(reply)
            except Exception as exc:
                if session is self._session:
                    self.error.emit(f"Erro no processamento: {exc}")


class Bridge(QObject):
    """Signals que os hotkeys (outras threads) disparam na thread principal."""

    toggle_signal = Signal()
    hide_signal = Signal()
    cycle_signal = Signal()


def main() -> None:
    config = load_config()

    app = QApplication(sys.argv)
    app.setApplicationName("Persua Python")
    app.setQuitOnLastWindowClosed(False)  # janela só some; app vive na bandeja

    exclude_capture = config.get("overlay", {}).get("exclude_capture", True)
    overlay = Overlay(exclude_capture=exclude_capture)
    history = History()
    tray = Tray()
    controller = Controller(config, overlay, tray=tray, history=history)

    # Fase 3: clique numa palavra da resposta -> explica
    overlay.word_clicked.connect(controller.on_explain_word)
    overlay.hide_requested.connect(controller.on_hide)
    # Engrenagem do overlay: modo/fonte ao vivo + tela completa de configurações
    overlay.mode_change_requested.connect(controller.on_mode_change)
    overlay.source_change_requested.connect(controller.set_source)
    overlay.question_submitted.connect(controller.on_question)

    bridge = Bridge()
    bridge.toggle_signal.connect(controller.on_toggle)
    bridge.hide_signal.connect(controller.on_hide)
    bridge.cycle_signal.connect(controller.cycle_source)

    hotkeys = HotkeyManager(
        {
            # pynput chama callback() direto: precisa ser função — `.emit` emite
            # o signal e o Qt entrega o slot do Controller (queued, thread-safe).
            config["hotkeys"]["toggle_record"]: bridge.toggle_signal.emit,
            config["hotkeys"]["toggle_overlay"]: bridge.hide_signal.emit,
            config["hotkeys"]["cycle_source"]: bridge.cycle_signal.emit,
        }
    )

    # --- Bandeja ------------------------------------------------------
    tray.toggle_overlay.connect(controller.toggle_overlay_visibility)
    tray.toggle_listening.connect(controller.on_toggle)

    def open_settings() -> None:
        dlg = SettingsDialog(controller.config)
        dlg.saved.connect(controller.apply_config)
        dlg.exec()

    def open_history() -> None:
        HistoryDialog(controller.history).exec()

    def quit_app() -> None:
        hotkeys.stop()
        tray.hide()
        app.quit()

    tray.open_settings.connect(open_settings)
    tray.open_history.connect(open_history)
    tray.quit_app.connect(quit_app)
    # A engrenagem do overlay também abre a tela completa de configurações.
    overlay.settings_requested.connect(open_settings)

    hotkeys.start()
    controller.status.emit("Persua no ar — Ctrl+D para ligar a escuta.")
    overlay.show()
    tray.set_overlay_visible(True)

    try:
        code = app.exec()
    finally:
        hotkeys.stop()
    sys.exit(code)


if __name__ == "__main__":
    main()
