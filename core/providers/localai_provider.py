"""Modelos do painel LocalAI (Basalt), restritos a este computador."""
from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import requests

from ..ai_provider import AIProvider

PANEL = Path(r"E:\LocalAI\multimodel\Painel.exe")


@dataclass(frozen=True)
class LocalModel:
    name: str
    port: int
    alias: str

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


# IDs de Painel.exe --prepare e respectivos perfis do Basalt.
MODELS = {
    "qwen": LocalModel("Qwen4", 8080, "qwen4-35b-a3b-uncensored-hauhaucs"),
    "inkling": LocalModel("Inkling 2 Mini", 8091, "inkling-2-mini"),
    "gemma": LocalModel("Gemma 4", 8092, "gemma-4-26b"),
}


def _health(http: requests.Session, model: LocalModel) -> str | None:
    """Confirma a identidade do servidor antes de enviar texto da conversa."""
    try:
        response = http.get(f"{model.url}/health", timeout=(0.2, 2), allow_redirects=False)
        if response.status_code != 200:
            return None
        data = response.json()
    except (requests.RequestException, ValueError):
        return None
    if not isinstance(data, dict) or data.get("service") != "basalt" or data.get("model") != model.alias:
        return None
    if data.get("loading") is True:
        return "carregando"
    if data.get("loaded") is True:
        return "pronto"
    if data.get("loaded") is False:
        return "em repouso"
    return None


def _prepare(key: str) -> None:
    # O próprio painel gerencia a GPU e recusa a troca durante uma geração.
    try:
        result = subprocess.run([str(PANEL), "--prepare", key], cwd=PANEL.parent, timeout=480)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Carga demorada. Verifique o painel Modelos locais.") from exc
    except OSError as exc:
        raise RuntimeError(f"Não consegui iniciar {PANEL}.") from exc
    if result.returncode:
        try:
            detail = (PANEL.parent / "logs" / "painel-erro.txt").read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            detail = ""
        raise RuntimeError(detail or f"Falha ao carregar {MODELS[key].name}. Verifique o painel.")


class LocalAIProvider(AIProvider):
    def __init__(self, model: str = "auto"):
        if model != "auto" and model not in MODELS:
            raise ValueError("Modelo LocalAI inválido. Escolha um modelo nas configurações.")
        self.model = model
        self._last_ready: LocalModel | None = None

    def _resolve(self, http: requests.Session) -> tuple[LocalModel, str]:
        if self.model != "auto":
            model = MODELS[self.model]
            state = _health(http, model)
            if state not in ("pronto", "carregando"):
                _prepare(self.model)
                state = _health(http, model)
            if state is None:
                raise RuntimeError(f"{model.name} não respondeu na porta {model.port}. Confira o painel.")
            return model, state

        # Um Qwen iniciado por outro atalho pode continuar em repouso na 8080
        # mesmo quando o painel está usando outro modelo.
        # Revalida o último servidor primeiro para evitar a espera das portas
        # fechadas no Windows durante uma conversa.
        last = self._last_ready
        available = []
        if last is not None:
            status = _health(http, last)
            if status == "pronto":
                return last, status
            available.append((last, status))
        available.extend((m, _health(http, m)) for m in MODELS.values() if m != last)
        for state in ("pronto", "carregando", "em repouso"):
            matches = [m for m, status in available if status == state]
            if len(matches) == 1:
                if state == "pronto":
                    self._last_ready = matches[0]
                return matches[0], state
            if matches:
                raise RuntimeError("Mais de um servidor LocalAI disponível. Escolha o modelo no Persua.")
        raise RuntimeError("Ative um modelo no painel Modelos locais ou escolha um modelo no Persua.")

    def prepare(self) -> str:
        """Verifica o modo automático ou carrega o modelo fixo pelo painel."""
        with requests.Session() as http:
            http.trust_env = False
            model, state = self._resolve(http)
            return f"{model.name} · {state}"

    def ask(self, messages: list[dict], system: str | None = None,
            on_partial: Callable[[str], None] | None = None) -> str:
        with requests.Session() as http:
            # Ignora proxies e credenciais do ambiente. Nunca segue redirecionamentos.
            http.trust_env = False
            model, state = self._resolve(http)
            if state == "carregando":
                raise RuntimeError(f"{model.name} está carregando. Aguarde e tente novamente.")
            payload = {
                "model": model.alias,
                "messages": self._with_system(messages, system),
                "stream": on_partial is not None,
                "reasoning_effort": "none",
                "max_tokens": 512,
            }
            try:
                with http.post(
                    f"{model.url}/v1/chat/completions", json=payload,
                    timeout=(2, 480 if state == "em repouso" else 180), allow_redirects=False,
                    stream=on_partial is not None,
                ) as response:
                    if response.status_code != 200:
                        raise RuntimeError(f"{model.name} retornou HTTP {response.status_code}. Confira o painel.")
                    if on_partial and "text/event-stream" in response.headers.get("Content-Type", ""):
                        content = self._read_stream(response, on_partial)
                    else:
                        content = response.json()["choices"][0]["message"]["content"]
            except requests.RequestException as exc:
                raise RuntimeError(f"{model.name} não respondeu. Confira o painel Modelos locais.") from exc
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise RuntimeError(f"Resposta inválida de {model.name}.") from exc
            if not isinstance(content, str) or not content.strip():
                raise RuntimeError(f"{model.name} respondeu sem texto. Tente novamente.")
            return content.strip()

    @staticmethod
    def _read_stream(response: requests.Response, on_partial: Callable[[str], None]) -> str:
        text = ""
        for line in response.iter_lines(chunk_size=1):
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                return text
            event = json.loads(data)
            if "error" in event:
                raise RuntimeError("O LocalAI interrompeu a geração. Confira o painel.")
            if not event.get("choices"):
                continue
            choice = event["choices"][0]
            token = choice.get("delta", {}).get("content")
            if token:
                text += token
                on_partial(text)
            if choice.get("finish_reason"):
                return text
        raise RuntimeError("Conexão com o LocalAI interrompida durante a resposta.")
