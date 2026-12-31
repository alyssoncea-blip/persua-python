"""
Camada de IA abstrata.

Um `AIProvider` recebe mensagens no formato OpenAI (lista de dicts com
"role"/"content") e devolve uma string com a resposta.
"""
from __future__ import annotations

from abc import ABC, abstractmethod


class AIProvider(ABC):
    """Interface comum a todos os provedores de IA."""

    @abstractmethod
    def ask(self, messages: list[dict], system: str | None = None) -> str:
        """Envia `messages` (+ `system` opcional) e devolve a resposta em texto."""

    @staticmethod
    def _with_system(messages: list[dict], system: str | None) -> list[dict]:
        """Prepara as mensagens incluindo o prompt de sistema no topo."""
        prepared = list(messages)
        if system:
            prepared = [{"role": "system", "content": system}] + prepared
        return prepared


def get_provider(config: dict) -> AIProvider:
    """Fábrica: cria o provedor de IA indicado em `config["provider"]`."""
    choice = config.get("provider", "ollama")

    if choice == "localai":
        from .providers.localai_provider import LocalAIProvider

        return LocalAIProvider(config.get("localai", {}).get("model", "auto"))

    if choice == "ollama":
        from .providers.ollama_provider import OllamaProvider

        ollama_cfg = config.get("ollama", {})
        return OllamaProvider(
            base_url=ollama_cfg.get("base_url", "http://localhost:11434"),
            model=ollama_cfg.get("model", "llama3.2"),
        )

    if choice == "opencode":
        from .providers.opencode_provider import OpenCodeProvider

        oc = config.get("opencode", {})
        return OpenCodeProvider(
            model=oc.get("model") or None,
            api_key=oc.get("api_key") or None,
            fallback_models=oc.get("models_cache"),
            rotate=oc.get("rotate_free_models", True),
        )

    if choice == "opencode-go":
        from .providers.opencode_go_provider import OpenCodeGoProvider

        go = config.get("opencode_go", {})
        return OpenCodeGoProvider(
            model=go.get("model") or None,
            api_key=go.get("api_key") or None,
            base_url=go.get("base_url") or None,
        )

    if choice == "custom":
        from .providers.custom_server_provider import CustomServerProvider

        cs = config.get("custom_server", {})
        return CustomServerProvider(
            base_url=cs.get("base_url", ""),
            model=cs.get("model", ""),
            api_key=cs.get("api_key", ""),
        )

    # padrão: API OpenAI-compatível
    from .providers.api_provider import ApiProvider

    api_cfg = config.get("api", {})
    return ApiProvider(
        base_url=api_cfg.get("base_url", ""),
        api_key=api_cfg.get("api_key", ""),
        model=api_cfg.get("model", ""),
    )
