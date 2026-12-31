"""
Tela de configurações (Fase 3).

Um diálogo com um formulário que espelha o `config.json`. Ao salvar, grava no
disco e emite `saved(dict)` para o Controller aplicar ao vivo (trocar fonte,
modo, assistente, VAD… e reiniciar provedor/transcriber se mudou).

As opções específicas de cada provedor (LocalAI / Ollama / API / OpenCode) aparecem e
somem conforme o provedor escolhido.
"""
from __future__ import annotations

import copy
import os
import threading

import requests

from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
    QDialog,
)

from config import CONFIG_PATH, read_opencode_auth, save_config

from pathlib import Path

from core.providers.localai_provider import MODELS, PANEL, LocalAIProvider
from core.session import load_assistants

_MODEL_SIZES = ["tiny", "base", "small", "medium", "large-v3"]
_DEVICES = ["cpu", "cuda"]
_COMPUTE = ["int8", "int8_float16", "float16", "float32"]
_SOURCES = [("system", "Sistema (voz do entrevistador)"), ("mic", "Microfone"), ("both", "Ambos")]
_MODES = [("vad", "Contínua (VAD)"), ("manual", "Manual (Ctrl+D)")]
_PROVIDERS = [("opencode", "OpenCode (OpenRouter, modelo grátis)"),
              ("opencode-go", "OpenCode Go (catálogo da OpenCode — requer saldo)"),
              ("localai", "LocalAI (offline)"),
              ("ollama", "Ollama (100% offline)"),
              ("api", "API compatível com OpenAI"),
              ("custom", "Custom server (qualquer servidor OpenAI-compatível)")]
_LANGS = [("auto", "Auto (fixar o primeiro idioma)"),
          ("multi", "Auto por trecho (PT-BR, inglês e outros)"),
          ("pt", "Português"), ("en", "English"),
          ("es", "Español"), ("custom", "Outro (código)…")]


class _ModelPicker(QWidget):
    """Combo de modelos + caixa de busca que filtra a lista ao digitar."""

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.search = QLineEdit()
        self.search.setPlaceholderText("🔎 filtrar modelos… (ex.: llama, free, gpt)")
        self.search.setClearButtonEnabled(True)
        self.combo = QComboBox()
        self.combo.setEditable(True)
        lay.addWidget(self.search)
        lay.addWidget(self.combo)
        self._all: list[str] = []
        self.search.textChanged.connect(self._apply_filter)

    def set_items(self, items: list[str]) -> None:
        """Substitui a lista completa (mantém a escolha atual se ainda existir)."""
        self._all = list(items)
        self._apply_filter(self.search.text())

    def _apply_filter(self, text: str) -> None:
        picked = self.combo.currentText()
        q = (text or "").strip().lower()
        if q:
            items = [i for i in self._all if q in i.lower()]
        else:
            items = self._all
        self.combo.clear()
        self.combo.addItems(items)
        found = False
        for i in range(self.combo.count()):
            if self.combo.itemText(i) == picked:
                self.combo.setCurrentIndex(i)
                found = True
                break
        if not found and self.combo.isEditable():
            # fora do filtro atual: mantém a escolha em vez de "adotar" outro item
            self.combo.setCurrentText(picked)


class _ContextDialog(QDialog):
    """Editor do contexto (perfil/vaga): colar texto ou importar arquivo .txt/.md."""

    def __init__(self, title: str, text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{title} — contexto do chat")
        self.setMinimumSize(520, 380)
        lay = QVBoxLayout(self)
        self._edit = QPlainTextEdit()
        self._edit.setPlainText(text)
        self._edit.setPlaceholderText(
            "Cole aqui o texto…\nPerfil: formação, stack, projetos e conquistas.\n"
            "Vaga: cargo, empresa, requisitos, preguntas típicas da área."
        )
        lay.addWidget(self._edit)
        btns = QHBoxLayout()
        imp = QPushButton("📂 Importar arquivo…")
        imp.clicked.connect(self._import_file)
        clr = QPushButton("🗑 Limpar")
        clr.clicked.connect(self._edit.clear)
        btns.addWidget(imp); btns.addWidget(clr); btns.addStretch()
        ok = QPushButton("OK"); ok.setDefault(True); ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancelar"); cancel.clicked.connect(self.reject)
        btns.addWidget(cancel); btns.addWidget(ok)
        lay.addLayout(btns)

    def _import_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Importar texto", "", "Textos (*.txt *.md *.log *.csv);;Todos (*)"
        )
        if not path:
            return
        try:
            data = Path(path).read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            QMessageBox.warning(self, "Erro", f"Não consegui ler o arquivo:\n{exc}")
            return
        cur = self._edit.toPlainText().strip()
        self._edit.setPlainText(f"{cur}\n{data}".strip() if cur else data)

    def text(self) -> str:
        return self._edit.toPlainText()


class SettingsDialog(QDialog):
    saved = Signal(dict)  # novo config completo
    # (alvo, lista de modelos, erro) — emitido pela thread que busca /models
    _models_fetched = Signal(str, object, str)
    _localai_finished = Signal(str)

    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Persua — Configurações")
        self.setMinimumSize(480, 560)
        self._config = copy.deepcopy(config)
        self._w = {}  # nome -> widget
        self._models_target: str | None = None  # combo que está recebendo a busca
        self._models_fetched.connect(self._on_models)
        self._localai_finished.connect(self._on_localai_finished)
        self._build()
        self._load()

    # ------------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        form_w = QWidget()
        form = QVBoxLayout(form_w)
        form.setSpacing(14)

        # --- Assistente -------------------------------------------------
        g = QGroupBox("Assistente")
        fl = QFormLayout(g)
        self._w["assistant"] = QComboBox()
        assistants = load_assistants()
        for key in assistants:
            self._w["assistant"].addItem(assistants[key].get("title") or assistants[key].get("name", key), key)
        fl.addRow("Estilo", self._w["assistant"])
        output = self._w["response_language"] = QComboBox()
        output.addItem("Mesmo idioma da fala", "auto")
        output.addItem("Português (Brasil)", "pt")
        output.addItem("English", "en")
        fl.addRow("Idioma da resposta", output)
        form.addWidget(g)

        # --- Transcrição ------------------------------------------------
        g = QGroupBox("Transcrição (local)")
        fl = QFormLayout(g)
        self._w["model_size"] = QComboBox(); self._w["model_size"].addItems(_MODEL_SIZES)
        self._w["device"] = QComboBox(); self._w["device"].addItems(_DEVICES)
        self._w["compute_type"] = QComboBox(); self._w["compute_type"].addItems(_COMPUTE)
        self._w["language"] = QComboBox()
        for val, label in _LANGS: self._w["language"].addItem(label, val)
        self._w["language_custom"] = QLineEdit()
        self._w["language_custom"].setPlaceholderText("código do idioma (ex.: fr, de, it)")
        self._w["language_custom"].setVisible(False)
        self._w["vad_filter"] = QCheckBox("Filtrar não-fala antes de transcrever (VAD Silero)")
        self._w["vad_filter"].setToolTip(
            "Usa o VAD Silero embutido do faster-whisper: descarta ruído/silêncio\n"
            "antes de decodificar, o que melhora a detecção de idioma e reduz\n"
            "alucinações (frases inventadas a partir de ruído)."
        )
        self._w["language"].currentIndexChanged.connect(self._toggle_language_custom)
        fl.addRow("Modelo", self._w["model_size"])
        fl.addRow("Dispositivo", self._w["device"])
        fl.addRow("Cálculo", self._w["compute_type"])
        fl.addRow("Idioma", self._w["language"])
        fl.addRow("", self._w["language_custom"])
        fl.addRow(self._w["vad_filter"])
        form.addWidget(g)

        # --- Áudio ------------------------------------------------------
        g = QGroupBox("Áudio e detecção de fala")
        fl = QFormLayout(g)
        self._w["source"] = QComboBox()
        for val, label in _SOURCES: self._w["source"].addItem(label, val)
        self._w["mode"] = QComboBox()
        for val, label in _MODES: self._w["mode"].addItem(label, val)
        self._w["threshold"] = QDoubleSpinBox(); self._w["threshold"].setRange(0.001, 0.5)
        self._w["threshold"].setSingleStep(0.005); self._w["threshold"].setDecimals(3)
        self._w["min_silence_ms"] = QSpinBox(); self._w["min_silence_ms"].setRange(100, 3000)
        self._w["min_silence_ms"].setSingleStep(50); self._w["min_silence_ms"].setSuffix(" ms")
        self._w["min_speech_ms"] = QSpinBox(); self._w["min_speech_ms"].setRange(50, 1000)
        self._w["min_speech_ms"].setSingleStep(50); self._w["min_speech_ms"].setSuffix(" ms")
        fl.addRow("Fonte", self._w["source"])
        fl.addRow("Modo", self._w["mode"])
        fl.addRow("Limiar VAD", self._w["threshold"])
        fl.addRow("Silêncio que encerra", self._w["min_silence_ms"])
        fl.addRow("Fala mínima", self._w["min_speech_ms"])
        form.addWidget(g)

        # --- Overlay ----------------------------------------------------
        g = QGroupBox("Overlay")
        fl = QFormLayout(g)
        self._w["exclude_capture"] = QCheckBox("Invisível no compartilhamento de tela")
        fl.addRow(self._w["exclude_capture"])
        form.addWidget(g)

        # --- Provedor ---------------------------------------------------
        g = QGroupBox("Provedor de IA")
        fl = QFormLayout(g)
        self._lbl_oc = QLabel("")     # status da lista de modelos (opencode)
        self._lbl_api = QLabel("")    # status da lista de modelos (api)
        self._lbl_go = QLabel("")     # status da lista de modelos (opencode-go)
        self._lbl_oc.setObjectName("modelstatus")
        self._lbl_api.setObjectName("modelstatus")
        self._lbl_go.setObjectName("modelstatus")
        self._lbl_oc.setWordWrap(True); self._lbl_api.setWordWrap(True); self._lbl_go.setWordWrap(True)
        self._w["provider"] = QComboBox()
        for val, label in _PROVIDERS: self._w["provider"].addItem(label, val)
        fl.addRow("Provedor", self._w["provider"])

        # opencode
        self._g_opencode = QWidget(); f2 = QFormLayout(self._g_opencode)
        self._w["opencode_api_key"] = QLineEdit()
        self._w["opencode_api_key"].setEchoMode(QLineEdit.EchoMode.Password)
        self._w["opencode_api_key"].setPlaceholderText("vazio = usa a chave salva no OpenCode (auth.json)")
        self._p_opencode = _ModelPicker()
        self._p_opencode.combo.addItem("(padrão grátis)")  # "" => modelo grátis de fábrica
        self._w["opencode_model"] = self._p_opencode.combo
        btn_oc = QPushButton("🔄 Listar modelos")
        btn_oc.setToolTip("Busca os modelos grátis disponíveis no OpenRouter")
        btn_oc.clicked.connect(lambda: self._request_models("opencode"))
        row_oc = QHBoxLayout(); row_oc.setContentsMargins(0, 0, 0, 0)
        row_oc.addWidget(self._p_opencode, 1); row_oc.addWidget(btn_oc)
        f2.addRow("Chave OpenRouter (sk-or-…)", self._w["opencode_api_key"])
        self._w["opencode_rotate"] = QCheckBox("Rodar modelos grátis automaticamente se cair na fila (429)")
        self._w["opencode_rotate"].setToolTip(
            "Desligado: usa somente o modelo escolhido — se a fila do OpenRouter "
            "estiver cheia, aparece o erro direto.\nLigado: tenta até 5 outros "
            "modelos grátis antes de desistir (recomendado)."
        )
        f2.addRow("Modelo", row_oc)
        f2.addRow(self._w["opencode_rotate"])
        f2.addRow("", self._lbl_oc)
        fl.addRow(self._g_opencode)
        # opencode-go
        self._g_go = QWidget(); f5 = QFormLayout(self._g_go)
        self._w["go_api_key"] = QLineEdit()
        self._w["go_api_key"].setEchoMode(QLineEdit.EchoMode.Password)
        self._w["go_api_key"].setPlaceholderText("vazio = usa opencode-go/opencode do auth.json")
        self._p_go = _ModelPicker()
        self._w["go_model"] = self._p_go.combo
        btn_go = QPushButton("🔄 Listar modelos")
        btn_go.setToolTip("Lista o catálogo do OpenCode Go (público — a lista muda a cada release)")
        btn_go.clicked.connect(lambda: self._request_models("opencode-go"))
        row_go = QHBoxLayout(); row_go.setContentsMargins(0, 0, 0, 0)
        row_go.addWidget(self._p_go, 1); row_go.addWidget(btn_go)
        f5.addRow("Chave OpenCode (oc_sk-…)", self._w["go_api_key"])
        f5.addRow("Modelo", row_go)
        f5.addRow("", self._lbl_go)
        fl.addRow(self._g_go)
        # LocalAI (Basalt)
        self._g_localai = QWidget()
        local = QFormLayout(self._g_localai)
        picker = self._w["localai_model"] = QComboBox()
        picker.addItem("Automático (seguir o painel)", "auto")
        for key, model in MODELS.items():
            picker.addItem(model.name, key)
        local.addRow("Modelo", picker)
        self._localai_hint = QLabel()
        self._localai_hint.setWordWrap(True)
        local.addRow(self._localai_hint)
        buttons = QHBoxLayout()
        self._localai_check = QPushButton()
        self._localai_check.clicked.connect(self._check_localai)
        buttons.addWidget(self._localai_check)
        open_panel = QPushButton("Abrir painel")
        open_panel.clicked.connect(self._open_localai)
        buttons.addWidget(open_panel)
        local.addRow(buttons)
        self._localai_status = QLabel()
        self._localai_status.setWordWrap(True)
        local.addRow(self._localai_status)
        picker.currentIndexChanged.connect(self._update_localai)
        fl.addRow(self._g_localai)
        # ollama
        self._g_ollama = QWidget(); f3 = QFormLayout(self._g_ollama)
        self._w["ollama_base_url"] = QLineEdit()
        self._w["ollama_model"] = QLineEdit()
        f3.addRow("URL", self._w["ollama_base_url"]); f3.addRow("Modelo", self._w["ollama_model"]); fl.addRow(self._g_ollama)
        # api
        self._g_api = QWidget(); f4 = QFormLayout(self._g_api)
        self._w["api_base_url"] = QLineEdit()
        self._w["api_base_url"].setPlaceholderText("OpenAI-compatível (OpenRouter, Groq…) ou Anthropic: https://api.anthropic.com/v1")
        self._w["api_key"] = QLineEdit(); self._w["api_key"].setEchoMode(QLineEdit.EchoMode.Password)
        self._w["api_key"].setPlaceholderText("sk-…")
        self._p_api = _ModelPicker()
        self._w["api_model"] = self._p_api.combo
        btn_api = QPushButton("🔄 Listar modelos")
        btn_api.setToolTip("Lista os modelos disponíveis neste provedor (GET /models)")
        btn_api.clicked.connect(lambda: self._request_models("api"))
        row_api = QHBoxLayout(); row_api.setContentsMargins(0, 0, 0, 0)
        row_api.addWidget(self._p_api, 1); row_api.addWidget(btn_api)
        f4.addRow("Base URL", self._w["api_base_url"])
        f4.addRow("Chave API", self._w["api_key"])
        f4.addRow("Modelo", row_api)
        f4.addRow("", self._lbl_api)
        fl.addRow(self._g_api)
        # custom server (qualquer servidor OpenAI-compatível)
        self._g_custom = QWidget()
        f6 = QFormLayout(self._g_custom)
        self._w["custom_saved"] = QComboBox()
        self._w["custom_base_url"] = QLineEdit()
        self._w["custom_base_url"].setPlaceholderText("http://127.0.0.1:8093/v1")
        self._w["custom_model"] = QLineEdit()
        self._w["custom_model"].setPlaceholderText("ex.: qwen4-35b-a3b-uncensored-hauhauCS")
        self._w["custom_api_key"] = QLineEdit()
        self._w["custom_api_key"].setPlaceholderText("opcional — só se o servidor exigir")
        self._w["custom_api_key"].setEchoMode(QLineEdit.EchoMode.Password)
        f6.addRow("Servidor salvo", self._w["custom_saved"])
        f6.addRow("Endereço", self._w["custom_base_url"])
        f6.addRow("Modelo (ID)", self._w["custom_model"])
        f6.addRow("Chave (API, opcional)", self._w["custom_api_key"])
        custom_btns = QHBoxLayout()
        add_custom = QPushButton("➕ Adicionar aos salvos")
        add_custom.setToolTip("Salva o endereço/modelo atuais como um servidor salvo (persistido em config.json)")
        add_custom.clicked.connect(self._add_custom_server)
        rm_custom = QPushButton("🗑 Remover")
        rm_custom.setToolTip("Remove o servidor salvo selecionado da lista")
        rm_custom.clicked.connect(self._remove_custom_server)
        custom_btns.addWidget(add_custom)
        custom_btns.addWidget(rm_custom)
        f6.addRow(custom_btns)
        custom_hint = QLabel(
            "Qualquer servidor OpenAI-compatível (LocalAI, vLLM, text-generation-webui…).\n"
            "A chave é opcional — só é usada se o servidor exigir."
        )
        custom_hint.setObjectName("modelstatus")
        custom_hint.setWordWrap(True)
        f6.addRow(custom_hint)
        fl.addRow(self._g_custom)
        self._w["custom_saved"].currentIndexChanged.connect(self._on_custom_saved_picked)

        self._w["provider"].currentIndexChanged.connect(self._toggle_provider_groups)
        form.addWidget(g)

        # --- Contextos opcionais (perfil e vaga) ------------------------
        g = QGroupBox("Contextos do chat (opcionais)")
        fl = QFormLayout(g)
        self._ctx = {}  # "profile"/"job" -> texto
        self._ctx_status = {}
        for key, label in (("profile", "👤 Meu perfil"), ("job", "💼 Vaga / contexto")):
            btn = QPushButton(f"{label} — editar/importar…")
            btn.clicked.connect(lambda _=False, k=key: self._edit_context(k))
            st = QLabel("(vazio)")
            st.setObjectName("modelstatus"); st.setWordWrap(True)
            self._ctx_status[key] = st
            fl.addRow(btn)
            fl.addRow("", st)
        tip = QLabel(
            "Perfil: quem você é (experiência, stack, projetos). Vaga: a posição em foco. "
            "Os textos entram no prompt e personalizar as respostas — deixe vazio para ignorar."
        )
        tip.setObjectName("hint"); tip.setWordWrap(True)
        fl.addRow(tip)
        form.addWidget(g)

        form.addStretch()
        scroll.setWidget(form_w)
        root.addWidget(scroll)

        # --- Botões -----------------------------------------------------
        btns = QHBoxLayout()
        open_btn = QPushButton("📁 Abrir config.json")
        open_btn.setToolTip("Editar a configuração direto no arquivo (o GUI grava neste mesmo JSON)")
        open_btn.clicked.connect(self._open_config_file)
        btns.addWidget(open_btn)
        btns.addStretch()
        cancel = QPushButton("Cancelar"); cancel.clicked.connect(self.reject)
        save = QPushButton("Salvar"); save.setDefault(True); save.clicked.connect(self._on_save)
        btns.addWidget(cancel); btns.addWidget(save)
        root.addLayout(btns)

    # ------------------------------------------------------------------
    def _open_config_file(self) -> None:
        """Abre o config.json no editor padrão (Windows: os.startfile)."""
        try:
            os.startfile(str(CONFIG_PATH))  # type: ignore[attr-defined]
        except AttributeError:  # outro SO (testes/futuro)
            import subprocess
            subprocess.Popen(["xdg-open", str(CONFIG_PATH)])
        except Exception as exc:
            QMessageBox.warning(self, "Erro", f"Não abri o arquivo:\n{exc}")

    # ------------------------------------------------------------------
    def _load(self) -> None:
        c = self._config
        self._set_combo(self._w["assistant"], c.get("assistant", "interview"))
        self._set_combo(self._w["response_language"], c.get("response_language", "auto"))
        t = c["transcriber"]
        self._set_combo(self._w["model_size"], t["model_size"])
        self._set_combo(self._w["device"], t.get("device", "cpu"))
        self._set_combo(self._w["compute_type"], t.get("compute_type", "int8"))
        # Idioma: None => auto; senão escolhe o código (ou "custom").
        lang = t.get("language")
        if lang is None:
            self._set_combo(self._w["language"], "auto")
        elif lang in ("multi", "pt", "en", "es"):
            self._set_combo(self._w["language"], lang)
        else:
            self._set_combo(self._w["language"], "custom")
            self._w["language_custom"].setText(lang)
        self._toggle_language_custom()
        self._w["vad_filter"].setChecked(bool(t.get("vad_filter", True)))
        a = c["audio"]
        self._set_combo(self._w["source"], a.get("source", "system"))
        self._set_combo(self._w["mode"], a.get("mode", "vad"))
        v = c.get("vad", {})
        self._w["threshold"].setValue(v.get("threshold", 0.02))
        self._w["min_silence_ms"].setValue(v.get("min_silence_ms", 700))
        self._w["min_speech_ms"].setValue(v.get("min_speech_ms", 250))
        self._w["exclude_capture"].setChecked(c.get("overlay", {}).get("exclude_capture", True))
        self._set_combo(self._w["provider"], c.get("provider", "opencode"))
        self._set_combo(self._w["localai_model"], c.get("localai", {}).get("model", "auto"))
        self._update_localai()
        self._w["opencode_api_key"].setText(c.get("opencode", {}).get("api_key", ""))
        self._w["opencode_model"].setCurrentText(c.get("opencode", {}).get("model") or "(padrão grátis)")
        self._p_opencode.set_items(["(padrão grátis)"] + list(c.get("opencode", {}).get("models_cache", [])))
        self._w["opencode_rotate"].setChecked(bool(c.get("opencode", {}).get("rotate_free_models", True)))
        self._w["go_api_key"].setText(c.get("opencode_go", {}).get("api_key", ""))
        self._w["go_model"].setCurrentText(c.get("opencode_go", {}).get("model") or "glm-5.3-flash")
        self._p_go.set_items(list(c.get("opencode_go", {}).get("models_cache", [])) or ["glm-5.3-flash"])
        self._w["ollama_base_url"].setText(c.get("ollama", {}).get("base_url", ""))
        self._w["ollama_model"].setText(c.get("ollama", {}).get("model", ""))
        self._w["api_base_url"].setText(c.get("api", {}).get("base_url", ""))
        self._w["api_key"].setText(c.get("api", {}).get("api_key", ""))
        self._w["api_model"].setCurrentText(c.get("api", {}).get("model", ""))
        self._p_api.set_items(list(c.get("api", {}).get("models_cache", [])))
        # custom server (servidor salvo + campos ativos)
        saved = list(c.get("custom_servers") or [])
        self._w["custom_saved"].clear()
        for i, e in enumerate(saved):
            self._w["custom_saved"].addItem(e.get("name") or e.get("base_url", ""), i)
        cs = c.get("custom_server", {})
        self._w["custom_base_url"].setText(cs.get("base_url", ""))
        self._w["custom_model"].setText(cs.get("model", ""))
        self._w["custom_api_key"].setText(cs.get("api_key", ""))
        # Marca o servidor salvo que corresponde ao ativo (se houver).
        for i, e in enumerate(saved):
            if e.get("base_url") == cs.get("base_url") and e.get("model") == cs.get("model"):
                self._w["custom_saved"].setCurrentIndex(i)
                break
        self._toggle_provider_groups()
        # Ao abrir, já busca os modelos do provedor atual em background
        # (silencioso se faltar chave/URL).
        prov = self._w["provider"].currentData()
        if prov == "opencode":
            self._request_models("opencode", manual=False)
        elif prov == "api":
            self._request_models("api", manual=False)
        elif prov == "opencode-go":
            self._request_models("opencode-go", manual=False)
        elif prov == "localai" and self._w["localai_model"].currentData() == "auto":
            self._check_localai()

    @staticmethod
    def _set_combo(combo: QComboBox, value) -> None:
        idx = combo.findData(value)
        if idx < 0:  # ex.: assistente que não existe mais → cai no 0
            idx = combo.findText(str(value))
        combo.setCurrentIndex(idx if idx >= 0 else 0)

    def _toggle_provider_groups(self) -> None:
        prov = self._w["provider"].currentData()
        self._g_opencode.setVisible(prov == "opencode")
        self._g_go.setVisible(prov == "opencode-go")
        self._g_localai.setVisible(prov == "localai")
        self._g_ollama.setVisible(prov == "ollama")
        self._g_api.setVisible(prov == "api")
        self._g_custom.setVisible(prov == "custom")

    # ------------------------------------------------------------------
    # Custom server: servidores salvos + campos ativos
    # ------------------------------------------------------------------
    def _on_custom_saved_picked(self, index: int) -> None:
        """Preenche os campos com o servidor salvo selecionado."""
        entries = self._config.get("custom_servers") or []
        if 0 <= index < len(entries):
            entry = entries[index]
            self._w["custom_base_url"].setText(entry.get("base_url", ""))
            self._w["custom_model"].setText(entry.get("model", ""))
            self._w["custom_api_key"].setText(entry.get("api_key", ""))

    def _add_custom_server(self) -> None:
        """Salva os campos atuais como um servidor salvo (persistido em config.json)."""
        base = self._w["custom_base_url"].text().strip()
        model = self._w["custom_model"].text().strip()
        key = self._w["custom_api_key"].text().strip()
        if not base and not model:
            QMessageBox.warning(
                self, "Campos vazios",
                "Informe o Endereço ou o Modelo do servidor custom antes de adicionar.",
            )
            return
        entry = {"name": model or base, "base_url": base, "model": model, "api_key": key}
        saved = self._config.setdefault("custom_servers", [])
        # Atualiza uma entrada existente com o mesmo endereço+modelo; senão adiciona.
        for i, e in enumerate(saved):
            if e.get("base_url") == base and e.get("model") == model:
                saved[i] = entry
                break
        else:
            saved.append(entry)
        # O servidor adicionado passa a ser o ativo.
        self._config["custom_server"] = {"base_url": base, "model": model, "api_key": key}
        try:
            save_config(self._config)
        except OSError:
            pass
        self._w["custom_saved"].clear()
        for i, e in enumerate(saved):
            self._w["custom_saved"].addItem(e.get("name") or e.get("base_url", ""), i)
        # Garante que o combo reflita o servidor que acabou de ser adicionado.
        for i, e in enumerate(saved):
            if e.get("base_url") == base and e.get("model") == model:
                self._w["custom_saved"].setCurrentIndex(i)
                break

    def _remove_custom_server(self) -> None:
        """Remove o servidor salvo selecionado da lista."""
        idx = self._w["custom_saved"].currentIndex()
        entries = self._config.get("custom_servers") or []
        if 0 <= idx < len(entries):
            entries.pop(idx)
            self._config["custom_servers"] = entries
            try:
                save_config(self._config)
            except OSError:
                pass
            self._w["custom_saved"].clear()
            for i, e in enumerate(entries):
                self._w["custom_saved"].addItem(e.get("name") or e.get("base_url", ""), i)

    def _update_localai(self) -> None:
        auto = self._w["localai_model"].currentData() == "auto"
        self._localai_check.setText("Verificar modelo" if auto else "Carregar modelo")
        self._localai_hint.setText(
            "Escolha a IA no painel Modelos locais. O Persua detecta a troca a cada pergunta."
            if auto else
            "Carregue agora ou na primeira pergunta. O painel vai liberar o modelo anterior da GPU."
        )
        self._localai_status.clear()

    def _open_localai(self) -> None:
        try:
            os.startfile(str(PANEL))
        except OSError:
            self._localai_status.setText(f"Não consegui abrir {PANEL}.")

    def _check_localai(self) -> None:
        picker = self._w["localai_model"]
        key = picker.currentData()
        picker.setEnabled(False)
        self._localai_check.setEnabled(False)
        self._localai_status.setText("Verificando…" if key == "auto" else f"Carregando {picker.currentText()}…")

        def worker():
            try:
                status = LocalAIProvider(key).prepare()
            except Exception as exc:
                status = str(exc)
            self._localai_finished.emit(status)

        threading.Thread(target=worker, daemon=True).start()

    @Slot(str)
    def _on_localai_finished(self, status: str) -> None:
        self._localai_status.setText(status)
        self._w["localai_model"].setEnabled(True)
        self._localai_check.setEnabled(True)

    def _toggle_language_custom(self) -> None:
        self._w["language_custom"].setVisible(
            self._w["language"].currentData() == "custom"
        )

    # ------------------------------------------------------------------
    def _collect(self) -> dict:
        c = self._config
        c["assistant"] = self._w["assistant"].currentData()
        c["response_language"] = self._w["response_language"].currentData()
        choice = self._w["language"].currentData()
        if choice == "auto":
            lang = None
        elif choice == "custom":
            lang = self._w["language_custom"].text().strip() or None
        else:
            lang = choice
        c["transcriber"] = {
            "model_size": self._w["model_size"].currentText(),
            "device": self._w["device"].currentText(),
            "compute_type": self._w["compute_type"].currentText(),
            "language": lang,
            "vad_filter": self._w["vad_filter"].isChecked(),
        }
        c["audio"]["source"] = self._w["source"].currentData()
        c["audio"]["mode"] = self._w["mode"].currentData()
        c["vad"] = {
            "threshold": self._w["threshold"].value(),
            "min_silence_ms": self._w["min_silence_ms"].value(),
            "min_speech_ms": self._w["min_speech_ms"].value(),
        }
        c.setdefault("overlay", {})["exclude_capture"] = self._w["exclude_capture"].isChecked()
        c["provider"] = self._w["provider"].currentData()
        c.setdefault("localai", {})["model"] = self._w["localai_model"].currentData()
        oc_model = self._w["opencode_model"].currentText().strip()
        c.setdefault("opencode", {})
        c["opencode"]["model"] = "" if oc_model == "(padrão grátis)" else oc_model
        c["opencode"]["rotate_free_models"] = self._w["opencode_rotate"].isChecked()
        c["opencode"]["api_key"] = self._w["opencode_api_key"].text().strip()
        go_model = self._w["go_model"].currentText().strip()
        c.setdefault("opencode_go", {})
        c["opencode_go"]["model"] = go_model
        c["opencode_go"]["api_key"] = self._w["go_api_key"].text().strip()
        c.setdefault("ollama", {})["base_url"] = self._w["ollama_base_url"].text().strip()
        c["ollama"]["model"] = self._w["ollama_model"].text().strip()
        c.setdefault("api", {})["base_url"] = self._w["api_base_url"].text().strip()
        c["api"]["api_key"] = self._w["api_key"].text().strip()
        c["api"]["model"] = self._w["api_model"].currentText().strip()
        c.setdefault("custom_server", {})
        c["custom_server"]["base_url"] = self._w["custom_base_url"].text().strip()
        c["custom_server"]["model"] = self._w["custom_model"].text().strip()
        c["custom_server"]["api_key"] = self._w["custom_api_key"].text().strip()
        return c

    # ------------------------------------------------------------------
    # "🔄 Listar modelos": busca GET {base_url}/models do provedor
    # ------------------------------------------------------------------
    def _request_models(self, target: str, manual: bool = True) -> None:
        if target == "opencode":
            base_url = "https://openrouter.ai/api/v1"
            api_key = (
                self._w["opencode_api_key"].text().strip()
                or read_opencode_auth().get("openrouter", {}).get("key", "")
            )
            if not api_key:
                self._lbl_oc.setText("⚠ Informe a chave OpenRouter para listar os modelos.")
                if manual:
                    QMessageBox.warning(
                        self, "Sem chave",
                        "Informe a chave OpenRouter em 'Chave OpenRouter' — ou faça "
                        "login no OpenCode.",
                    )
                return
        elif target == "opencode-go":
            # O catálogo Go é público: lista mesmo com a chave vencida;
            # a conversa em si que exige chave válida + saldo.
            base_url = "https://opencode.ai/zen/v1"
            api_key = ""
        else:
            base_url = self._w["api_base_url"].text().strip()
            api_key = self._w["api_key"].text().strip()
            if not base_url:
                self._lbl_api.setText("⚠ Informe a Base URL para listar os modelos.")
                if manual:
                    QMessageBox.warning(
                        self, "Sem Base URL",
                        "Informe a Base URL do provedor antes de listar os modelos.",
                    )
                return
            # Chave do OpenCode/OpenRouter (sk-or-…) NÃO funciona na Anthropic
            # e vice-versa: avisa antes de um 401 confuso.
            if "anthropic" in base_url.lower() and api_key and not api_key.startswith("sk-ant-"):
                msg = (
                    "Essa chave não parece ser da Anthropic (esperado sk-ant-…).\n\n"
                    "Chave do OpenCode = OpenRouter. Use:\n"
                    "  • Provedor 'OpenCode (OpenRouter…)' — chave automática, ou\n"
                    "  • Base URL https://openrouter.ai/api/v1 com esta chave."
                )
                self._lbl_api.setText("⚠ Chave OpenRouter em Base URL da Anthropic — use o provedor 'OpenCode' ou Base URL https://openrouter.ai/api/v1.")
                if manual:
                    QMessageBox.warning(self, "Chave e provedor não combinam", msg)
                return
            if "openrouter" in base_url.lower() and api_key.startswith("sk-ant-"):
                self._lbl_api.setText("⚠ Chave Anthropic (sk-ant-) exige Base URL https://api.anthropic.com/v1.")
                if manual:
                    QMessageBox.warning(self, "Chave e provedor não combinam",
                                        "Chave da Anthropic precisa da Base URL https://api.anthropic.com/v1.")
                return

        self._models_target = target
        if target == "opencode":
            self._lbl_oc.setText("⏳ Buscando modelos grátis no OpenRouter…")
        elif target == "opencode-go":
            self._lbl_go.setText("⏳ Buscando o catálogo do OpenCode Go…")
        else:
            self._lbl_api.setText("⏳ Buscando modelos no provedor…")
        threading.Thread(
            target=self._fetch_models, args=(base_url, api_key, target), daemon=True
        ).start()

    def _fetch_models(self, base_url: str, api_key: str, target: str) -> None:
        if target == "opencode-go":
            # Catálogo público: tenta o endpoint da config e o fallback fixo,
            # sem autenticação (chave vencida não bloqueia a listagem).
            candidates = [
                f"{base_url.rstrip('/')}/models",
                "https://opencode.ai/inference/go/v1/models",
            ]
            for url in candidates:
                try:
                    resp = requests.get(url, timeout=12)
                    if resp.status_code < 400:
                        ids = [m.get("id") for m in resp.json().get("data", []) if m.get("id")]
                        if ids:
                            self._models_fetched.emit(target, sorted(ids), "")
                            return
                except Exception:
                    continue
            self._models_fetched.emit(target, None, "nenhum endpoint de catálogo respondeu")
            return

        headers = {}
        if "anthropic" in base_url.lower():
            # A Anthropic usa x-api-key + anthropic-version (não Bearer).
            headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        elif api_key:
            headers = {"Authorization": f"Bearer {api_key}"}
        try:
            resp = requests.get(f"{base_url.rstrip('/')}/models", headers=headers, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            ids = [m.get("id") for m in data.get("data", []) if m.get("id")]
        except Exception as exc:
            self._models_fetched.emit(target, None, str(exc))
            return
        self._models_fetched.emit(target, sorted(ids), "")

    @Slot(str, object, str)
    def _on_models(self, target: str, ids, err: str) -> None:
        if self._models_target != target:
            return
        lbl = (
            self._lbl_oc if target == "opencode"
            else self._lbl_go if target == "opencode-go"
            else self._lbl_api
        )
        if err:
            lbl.setText(f"⚠ Erro ao listar — clique em 🔄 de novo.")
            print(f"[settings] /models falhou: {err}")  # log p/ diagnóstico
            return

        if target == "opencode":
            # No OpenCode só interessam os modelos grátis do OpenRouter.
            free = [i for i in ids if i.endswith(":free")]
            if not free:
                free = ids
            self._p_opencode.set_items(["(padrão grátis)"] + free)
            self._config.setdefault("opencode", {})["models_cache"] = free
            lbl.setText(f"✓ {len(free)} modelos grátis carregados — escolha no combo (use o filtro acima dele).")
        elif target == "opencode-go":
            self._p_go.set_items(list(ids))
            self._config.setdefault("opencode_go", {})["models_cache"] = list(ids)
            lbl.setText(f"✓ {len(ids)} modelos do catálogo Go carregados (requer saldo na conta OpenCode).")
        else:
            self._p_api.set_items(list(ids))
            self._config.setdefault("api", {})["models_cache"] = list(ids)
            lbl.setText(f"✓ {len(ids)} modelos carregados — escolha no combo (use o filtro acima dele).")

    def _on_save(self) -> None:
        cfg = self._collect()
        save_config(cfg)
        self.saved.emit(cfg)
        self.accept()
