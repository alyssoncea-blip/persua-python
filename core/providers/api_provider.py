"""
Provedor genérico compatível com a API da OpenAI.

Funciona com qualquer serviço que exponha `POST {base_url}/chat/completions`
no formato OpenAI — OpenRouter, Groq, DeepSeek, a própria OpenAI, etc.

Também aceita a API da **Anthropic (Claude)**: se a base_url contiver
"anthropic", usa `POST {base_url}/messages` com os headers `x-api-key` +
`anthropic-version`, traduzindo o prompt de sistema e o histórico para o
formato Messages da Anthropic.
"""
from __future__ import annotations

import uuid

import requests

from ..ai_provider import AIProvider


class ApiProvider(AIProvider):
    def __init__(self, base_url: str, api_key: str, model: str, timeout: int = 60,
                 session_id: str | None = None):
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.is_anthropic = "anthropic" in self.base_url.lower()
        # OpenCode (Zen/Go) exige um ID de sessão estável por conversa no
        # header `x-opencode-session` (roteamento + cache de prompt lá).
        self.session_id = session_id or str(uuid.uuid4())
        self._is_opencode = "opencode.ai" in self.base_url.lower()

    def ask(self, messages: list[dict], system: str | None = None) -> str:
        if not self.base_url or not self.api_key or not self.model:
            raise ValueError(
                "API não configurada. Defina base_url, api_key e model em config.json "
                "(ou troque o provider para 'ollama'/'opencode')."
            )

        if self.is_anthropic:
            return self._ask_anthropic(messages, system)

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            # Docs do OpenCode: identificar o cliente com UA próprio
            # (não o UA genérico da lib HTTP).
            "User-Agent": "persua-python/1.0",
        }
        if self._is_opencode:
            headers["x-opencode-session"] = self.session_id
        payload = {
            "model": self.model,
            "messages": self._with_system(messages, system),
        }

        resp = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
        if resp.status_code >= 400:
            raise self._http_error(resp)
        data = resp.json() or {}
        content = (
            data.get("choices", [{}])[0].get("message", {}) or {}
        ).get("content", "").strip()
        if not content:
            # Modelo "alive" mas respondendo vazio (acontece nos :free do OpenRouter)
            raise ValueError(
                f"O modelo '{self.model}' respondeu vazio ao OpenRouter — "
                "troque de modelo na configuração (ex.: google/gemma-4-31b-it:free)."
            )
        return content

    @staticmethod
    def _http_error(resp) -> Exception:
        """Converte o erro HTTP no motivo real devolvido pelo provedor."""
        detail = ""
        try:
            err = resp.json().get("error", {})
            detail = err.get("message") or err.get("code") or ""
        except Exception:
            pass
        hints = {
            401: "chave inválida/expirada — gere uma nova no provedor",
            402: "sem créditos/assinatura para este modelo nessa conta",
            403: "acesso negado para esta conta/chave nesse endpoint",
            404: "modelo não encontrado nesse endpoint (confira o id)",
            429: "limite de uso atingido — aguarde ou troque de modelo",
        }
        concise = f"Provedor respondeu {resp.status_code}: {detail or resp.reason}"
        low = (detail or "").lower()
        if resp.status_code in hints:
            concise += f" ({hints[resp.status_code]})"
        if "free tier" in low:
            concise += (
                " — modelos grátis do Go só funcionam DENTRO do app OpenCode. "
                "Para usar aqui: assine o Go ou ponha créditos no console da OpenCode "
                "e escolha um modelo pago, ou volte ao provedor 'OpenCode (OpenRouter, modelo grátis)'."
            )
        if "missing authentication" in low and "opencode.ai" not in self.base_url.lower():
            concise += (
                " — chave não é deste provedor: no OpenRouter precisa ser "
                "sk-or-v1-… ; deixe o campo vazio p/ usar a chave do auth.json."
            )
        return ValueError(concise)

    def _ask_anthropic(self, messages: list[dict], system: str | None) -> str:
        """API Messages da Anthropic: POST {base_url}/messages."""
        url = f"{self.base_url}/messages"
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        # A Anthropic só aceita user/assistant no `messages`;
        # o prompt de sistema vai em campo próprio.
        msgs = [m for m in messages if m.get("role") in ("user", "assistant")]
        payload = {
            "model": self.model,
            "max_tokens": 1024,
            "messages": msgs,
        }
        if system:
            payload["system"] = system

        resp = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
        if resp.status_code >= 400:
            raise self._http_error(resp)
        data = resp.json()
        return "".join(
            b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"
        ).strip()
