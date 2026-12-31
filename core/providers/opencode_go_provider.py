"""
Provedor **OpenCode Go** — catálogo curado da OpenCode (sessão Go).

Endpoint público padrão: `https://opencode.ai/zen/v1` (também existe
`https://opencode.ai/inference/go/openai/v1`). A conversa usa o formato
OpenAI (`/chat/completions`) com Bearer + `x-opencode-session` (o
`ApiProvider` já cuida do header para endereços opencode.ai).

Chave, nesta ordem:
  1. override em `config.json -> opencode_go.api_key`
  2. `opencode-go` no `auth.json` do OpenCode
  3. `opencode` no `auth.json` (mesma conta, outra entrada de chave)

Requer plano Go/créditos na conta (a OpenCode cobra uso por modelo) — sem
saldo o endpoint responde 402 e a UI explica.
"""
from __future__ import annotations

from config import read_opencode_auth

from .api_provider import ApiProvider

DEFAULT_BASE_URL = "https://opencode.ai/zen/v1"
# Modelos de fábrica baratos do catálogo Go (ver docs: opencode.ai/v2/docs/console/go)
DEFAULT_MODEL = "glm-5.3-flash"


def _pick_key(api_key: str | None) -> str:
    if api_key:
        return api_key
    auth = read_opencode_auth()
    return (
        auth.get("opencode-go", {}).get("key", "")
        or auth.get("opencode", {}).get("key", "")
    )


class OpenCodeGoProvider(ApiProvider):
    def __init__(
        self,
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
    ):
        key = (api_key or "").strip() or _pick_key(api_key=None)
        if not key:
            raise ValueError(
                "Sem chave do OpenCode Go. Gere uma em opencode.ai/console "
                "(API Keys) e cole em Configurações → Provedor de IA → OpenCode Go."
            )
        super().__init__(
            base_url=base_url or DEFAULT_BASE_URL,
            api_key=key,
            model=model or DEFAULT_MODEL,
        )