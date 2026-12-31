"""
Provedor "Servidor custom" — qualquer servidor OpenAI-compatível.

Aponta o Persua para um servidor próprio (LocalAI, vLLM, text-generation-webui,
llama.cpp server, LM Studio…) informando:

  • Endereço  — ex.: http://127.0.0.1:8093/v1 (qualquer endpoint compatível)
  • Modelo   — o ID exato do modelo nesse servidor
  • API key  — opcional: só é usada se o servidor exigir

O servidor precisa expor `POST {base_url}/chat/completions` no formato OpenAI.
"""
from __future__ import annotations

import requests

from ..ai_provider import AIProvider


class CustomServerProvider(AIProvider):
    def __init__(self, base_url: str, model: str, api_key: str = "", timeout: int = 180):
        self.base_url = (base_url or "").rstrip("/")
        self.model = model
        self.api_key = api_key or ""
        self.timeout = timeout

    def ask(self, messages: list[dict], system: str | None = None) -> str:
        if not self.base_url or not self.model:
            raise ValueError(
                "Servidor custom sem endereço/modelo. Defina 'Endereço' e 'Modelo' "
                "nas configurações do Custom server."
            )
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "persua-python/1.0",
        }
        # A chave é opcional: só envia o Authorization quando preenchida.
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {
            "model": self.model,
            "messages": self._with_system(messages, system),
        }
        resp = requests.post(
            f"{self.base_url}/chat/completions", headers=headers, json=payload, timeout=self.timeout
        )
        if resp.status_code >= 400:
            detail = ""
            try:
                err = resp.json().get("error", {})
                detail = err.get("message") or err.get("code") or ""
            except Exception:
                pass
            raise ValueError(
                f"Servidor custom respondeu HTTP {resp.status_code}"
                + (f": {detail}" if detail else ". Confira o endereço/modelo.")
            )
        # Tolerante: alguns servidores devolvem `content: null` e o texto em
        # `reasoning_content`; outros só um ou outro. Aceita qualquer alternativa
        # não vazia antes de reclamar.
        message = ((resp.json().get("choices") or [{}])[0].get("message") or {})
        content = message.get("content")
        if not (isinstance(content, str) and content.strip()):
            reasoning = message.get("reasoning_content")
            if isinstance(reasoning, str) and reasoning.strip():
                content = reasoning
        content = (content or "").strip()
        if not content:
            raise ValueError("Servidor custom respondeu vazio. Tente novamente.")
        return content