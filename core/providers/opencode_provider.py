"""
Provedor "Modo OpenCode".

O OpenCode, por baixo dos panos, é apenas o **OpenRouter** usando a chave que
o usuário já tem salva em `auth.json`. Em vez de depender do endpoint
experimental `/api/experimental/generate` (instável e lento), este provedor
lê a chave OpenRouter do OpenCode e fala **direto** com a API compatível com
a OpenAI do OpenRouter — mesma IA, mais rápida e confiável, sem o OpenCode
precisar estar aberto.

Funciona exatamente como um `ApiProvider`, só que a configuração vem do
`auth.json` automaticamente.
"""
from __future__ import annotations

from config import read_opencode_auth

from .api_provider import ApiProvider

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
# Modelo grátis padrão observado no OpenCode. Pode ser sobrescrito em
# config.json -> opencode.model (o OpenRouter tem vários modelos ":free").
DEFAULT_FREE_MODEL = "recursive/flint-v1.0:free"


class OpenCodeProvider(ApiProvider):
    def __init__(
        self,
        model: str | None = None,
        api_key: str | None = None,
        fallback_models: list[str] | None = None,
        rotate: bool = True,
    ):
        # Override manual só vale se for uma chave OpenRouter de verdade;
        # colar outra chave (ex.: oc_sk… da gateway OpenCode) quebra o 401
        # "Missing Authentication header" — nesse caso ignoramos e usamos a
        # chave correta do auth.json, avisando.
        if api_key and not api_key.startswith("sk-or-"):
            print(
                f"[opencode-provider] A chave '{api_key[:8]}…' não é do OpenRouter "
                "(esperado sk-or-v1-…) — ignorando o override e usando a chave do auth.json."
            )
            api_key = None

        if api_key:
            openrouter_key = api_key
        else:
            auth = read_opencode_auth()
            openrouter = auth.get("openrouter", {})
            openrouter_key = openrouter.get("key", "")
        if not openrouter_key:
            raise ValueError(
                "Sem chave OpenRouter. Preencha 'Chave OpenRouter' na configuração "
                "(sk-or-v1-…) ou conecte o OpenCode (/connect)."
            )

        super().__init__(
            base_url=OPENROUTER_BASE_URL,
            api_key=openrouter_key,
            model=model or DEFAULT_FREE_MODEL,
        )

        # Modelos :free alternativos: os :free do OpenRouter vivem numa fila
        # de capacidade compartilhada (429 constante) — se o modelo escolhido
        # falhar/vazar vazio, tentamos o próximo automaticamente (flag
        # opencode.rotate_free_models desliga essa rotação).
        self._fallbacks = (
            [m for m in (fallback_models or []) if isinstance(m, str) and m.endswith(":free")][:5]
            if rotate else []
        )

    def ask(self, messages: list[dict], system: str | None = None) -> str:
        import time as _time

        models = [self.model] + [m for m in self._fallbacks if m != self.model]
        last_exc: Exception | None = None
        for i, candidate in enumerate(models):
            self.model = candidate
            try:
                return super().ask(messages, system)
            except Exception as exc:
                msg = str(exc)
                last_exc = exc
                # Erro de chave/conta não melhora com troca de modelo.
                if "401" in msg or "Missing Authentication" in msg:
                    raise
                print(f"[opencode-provider] '{candidate}' falhou ({msg.splitlines()[0][:90]})"
                      + (f" — tentando {models[min(i + 1, len(models)-1)]}" if i + 1 < len(models) else ""))
                if i + 1 < len(models):
                    _time.sleep(1)
        raise last_exc or ValueError("Nenhum modelo grátis respondeu")
