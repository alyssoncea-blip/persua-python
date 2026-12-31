"""
Provedor Ollama (LLM rodando 100% local).

Usa a API nativa do Ollama em `POST {base_url}/api/chat`.
Requer o Ollama instalado e rodando:  https://ollama.com  ->  `ollama serve`.
"""
from __future__ import annotations

import requests

from ..ai_provider import AIProvider


class OllamaProvider(AIProvider):
    def __init__(self, base_url: str = "http://localhost:11434", model: str = "llama3.2",
                 timeout: int = 120):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def ask(self, messages: list[dict], system: str | None = None) -> str:
        url = f"{self.base_url}/api/chat"
        payload = {
            "model": self.model,
            "messages": self._with_system(messages, system),
            "stream": False,
        }
        try:
            resp = requests.post(url, json=payload, timeout=self.timeout)
            resp.raise_for_status()
        except requests.ConnectionError as exc:
            raise ConnectionError(
                "Não consegui conectar no Ollama. Instale o Ollama e rode `ollama serve`. "
                f"Detalhe: {exc}"
            ) from exc

        data = resp.json()
        return data["message"]["content"].strip()
