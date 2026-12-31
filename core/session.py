"""
Sessão de conversa: guarda o prompt do assistente e o histórico de trocas.

Mantém o contexto da entrevista para que as respostas da IA façam sentido ao
longo do tempo (pergunta 1, pergunta 2, ...).
"""
from __future__ import annotations

import json

from config import RESOURCE_ROOT

PROMPTS_PATH = RESOURCE_ROOT / "prompts" / "default.json"

LANGUAGE_INSTRUCTIONS = {
    "pt": "Responda sempre em português do Brasil, mesmo quando a pergunta estiver em inglês.",
    "en": "Always answer entirely in English, even if the question is in Portuguese.",
    "auto": "Use o idioma da última fala. Para português, use português do Brasil. "
            "For an English question, always answer in English.",
}


def load_assistants() -> dict:
    return json.loads(PROMPTS_PATH.read_text(encoding="utf-8"))


class Session:
    UPPER_LIMIT = 12000  # corte de segurança por contexto (evita explodir tokens)

    def __init__(
        self,
        assistant_name: str = "interview",
        profile_text: str = "",
        job_text: str = "",
        response_language: str = "auto",
    ):
        assistants = load_assistants()
        self.assistant = assistants.get(assistant_name) or assistants["interview"]
        self.profile_text = (profile_text or "").strip()[: self.UPPER_LIMIT]
        self.job_text = (job_text or "").strip()[: self.UPPER_LIMIT]
        self.language_instruction = LANGUAGE_INSTRUCTIONS.get(response_language, LANGUAGE_INSTRUCTIONS["auto"])
        self.messages: list[dict] = []   # histórico (user/assistant)

    @property
    def system(self) -> str:
        """Prompt do assistente + blocos de contexto opcionais (perfil/vaga)."""
        blocks = []
        if self.profile_text:
            blocks.append(
                "PERFIL DO USUÁRIO (quem ele é, experiência e projetos — "
                "personalize as respostas com base nisso):\n" + self.profile_text
            )
        if self.job_text:
            blocks.append(
                "DESCRIÇÃO DA VAGA/CONTEXTO (a resposta deve fazer sentido "
                "para esta oportunidade específica):\n" + self.job_text
            )
        base = self.assistant["system"]
        return "\n\n".join([base, *blocks, self.language_instruction])

    def build_messages(self, transcript: str, max_history: int = 10) -> list[dict]:
        """Monta as mensagens: histórico recente + o que acabou de ser dito."""
        history = self.messages[-max_history:]
        return history + [{"role": "user", "content": transcript}]

    def add_exchange(self, transcript: str, reply: str) -> None:
        """Registra a troca no histórico."""
        self.messages.append({"role": "user", "content": transcript})
        self.messages.append({"role": "assistant", "content": reply})
