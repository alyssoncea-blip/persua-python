"""
Gerenciamento de configuração do Persua-like.

Carrega/salva `config.json` ao lado deste arquivo e expõe utilitários para
importar as chaves de API que o usuário já tem salvas no OpenCode.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path


def _resource_dir() -> Path:
    """Pasta dos recursos embutidos (read-only) — prompts, etc.

    Congelado (PyInstaller), os recursos vão para `sys._MEIPASS`; no script,
    fica ao lado deste arquivo.
    """
    if getattr(sys, "frozen", False):  # PyInstaller
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def _user_dir() -> Path:
    """Pasta gravável do usuário (config.json, history.jsonl).

    Congelado, fica ao lado do `.exe`; no script, ao lado deste arquivo.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


RESOURCE_ROOT = _resource_dir()   # embutido (read-only)
PROJECT_ROOT = _user_dir()        # gravável (config, histórico)
CONFIG_PATH = PROJECT_ROOT / "config.json"

# Configuração padrão (usada quando não existe config.json ainda).
DEFAULT_CONFIG: dict = {
    # Provedor de IA: "localai" | "ollama" | "api" | "opencode" | "opencode-go"
    "provider": "opencode",
    "audio": {
        "samplerate": 16000,   # Hz — faster-whisper é nativo em 16 kHz
        "device": None,        # None = microfone padrão do sistema
        # Fonte: "mic" (microfone) | "system" (loopback: voz do entrevistador) | "both"
        "source": "system",
        # Modo: "vad" (contínuo, envia ao parar de falar) | "manual" (Ctrl+D grava um trecho)
        "mode": "vad",
    },
    "vad": {
        "threshold": 0.02,      # RMS mínimo de fala (suba se travar em ruído)
        "min_silence_ms": 700,  # silêncio que encerra um enunciado
        "min_speech_ms": 250,   # fala mínima para valer
    },
    "overlay": {
        # Deixa o overlay invisível no compartilhamento de tela (Windows 10 2004+)
        "exclude_capture": True,
    },
    "transcriber": {
        "model_size": "small",      # tiny | base | small | medium | large-v3
        "device": "cpu",            # cpu | cuda
        "compute_type": "int8",     # otimização para CPU
        "language": None,           # None = trava automática, "multi" = detecta por trecho
        # VAD Silero do faster-whisper: filtra não-fala antes de decodificar,
        # melhorando a detecção de idioma e reduzindo alucinação em ruído.
        "vad_filter": True,
    },
    "localai": {
        "model": "auto",  # acompanha o painel, ou fixa "qwen" | "inkling" | "gemma"
    },
    "ollama": {
        "base_url": "http://localhost:11434",
        "model": "llama3.2",
    },
    "api": {
        "base_url": "",   # ex.: https://openrouter.ai/api/v1
        "api_key": "",
        "model": "",
    },
    "custom_server": {
        # Servidor próprio (estilo openSkydive): qualquer servidor
        # OpenAI-compatível (LocalAI, vLLM, text-generation-webui…).
        # A API key é opcional — só é usada se o servidor exigir.
        "base_url": "",
        "model": "",
        "api_key": "",
    },
    "opencode": {
        # Modelo do OpenRouter a usar. "" = usar o modelo grátis padrão do OpenCode.
        "model": "",
        # Chave OpenRouter manual (opcional). "" = usa a chave salva no auth.json.
        "api_key": "",
        # Roda de fallback: se o modelo cair na fila dos :free (429/vazio),
        # tenta os próximos modelos grátis automaticamente.
        "rotate_free_models": True,
    },
    "opencode_go": {
        # Catálogo curado da OpenCode (planos Go/Go Plus — requer saldo na conta).
        "model": "glm-5.3-flash",
        # Chave manual (opcional). "" = usa opencode-go/opencode do auth.json.
        "api_key": "",
        # Endpoint do gateway Go. "" = usa o padrão https://opencode.ai/zen/v1
        "base_url": "",
    },
    "assistant": "interview",   # chave em prompts/default.json
    "response_language": "auto",  # auto | pt | en, independente da transcrição
    "context": {
        # Contextos opcionais do chat: perfil do usuário e vaga em foco.
        # Textos importados/colados na tela de configurações (vazios = não usa).
        "profile": "",
        "job": "",
    },
    "hotkeys": {
        "toggle_record": "<ctrl>+d",   # liga/desliga a escuta (ou grava no modo manual)
        "toggle_overlay": "<ctrl>+b",
        "cycle_source": "<ctrl>+m",    # alterna mic / sistema / ambos
    },
}


def load_config() -> dict:
    """Carrega config.json, fundindo com os padrões (defaults nunca somem)."""
    config = json.loads(json.dumps(DEFAULT_CONFIG))  # cópia profunda simples
    if CONFIG_PATH.exists():
        try:
            user_cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            config = _deep_merge(config, user_cfg)
        except (json.JSONDecodeError, OSError) as exc:
            print(f"[config] Erro ao ler {CONFIG_PATH.name}: {exc}. Usando padrões.")
    return config


def save_config(config: dict) -> None:
    """Persiste a configuração atual em config.json."""
    CONFIG_PATH.write_text(
        json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def _deep_merge(base: dict, override: dict) -> dict:
    """Retorna `base` atualizado recursivamente com `override`."""
    merged = base.copy()
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


# ---------------------------------------------------------------------------
# Importação das chaves do OpenCode
# ---------------------------------------------------------------------------

def find_opencode_auth() -> Path | None:
    """Localiza o auth.json do OpenCode no sistema."""
    candidates = [
        Path.home() / ".local" / "share" / "opencode" / "auth.json",  # Windows/Linux
        Path.home() / ".config" / "opencode" / "auth.json",           # alternativo
    ]
    for path in candidates:
        if path.exists():
            return path
    return None


def read_opencode_auth() -> dict:
    """Lê e retorna o conteúdo do auth.json do OpenCode ({} se não achar)."""
    path = find_opencode_auth()
    if path is None:
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
