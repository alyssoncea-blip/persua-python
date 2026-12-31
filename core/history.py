"""
Histórico de sessão (Fase 3).

Grava cada troca (pergunta do entrevistador + sugestão) e cada explicação de
palavra em disco, em JSONL (um objeto JSON por linha), com timestamp. Assim o
histórico sobrevive ao fechar o app e pode ser consultado na tela "Histórico".

Arquivo: `history.jsonl` ao lado do projeto. Melhor esforço: se falhar de
escrita, o app segue funcionando (só não persiste).
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from config import PROJECT_ROOT

HISTORY_PATH = PROJECT_ROOT / "history.jsonl"


class History:
    def __init__(self, path: Path = HISTORY_PATH, max_entries: int = 2000):
        self.path = path
        self.max_entries = max_entries

    def add(self, transcript: str, reply: str, kind: str = "exchange") -> None:
        """Registra uma troca. kind: "exchange" (fluxo normal) | "explain"."""
        entry = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "kind": kind,
            "user": transcript,
            "assistant": reply,
        }
        try:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            pass  # histórico é melhor esforço

    def load(self, limit: int = 120) -> list[dict]:
        """Devolve as últimas `limit` entradas (mais antiga → mais nova)."""
        if not self.path.exists():
            return []
        entries: list[dict] = []
        try:
            with self.path.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        except OSError:
            return []
        return entries[-limit:]

    def clear(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass
