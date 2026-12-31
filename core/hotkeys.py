"""
Hotkeys globais (valem mesmo com o app em segundo plano).

Usa `pynput`, que no Windows não exige privilégios de administrador.
As callbacks rodam numa thread do pynput — quem chama deve garantir a
segurança de thread (no nosso caso, emite um signal Qt).
"""
from __future__ import annotations

from pynput import keyboard


class HotkeyManager:
    def __init__(self, hotkeys: dict[str, callable]):
        """`hotkeys` mapeia atalho -> callback, ex.: {"<ctrl>+d": on_toggle}."""
        self._hotkeys = hotkeys
        self._listener: keyboard.GlobalHotKeys | None = None

    def start(self) -> None:
        """Registra os atalhos e passa a ouvir (não bloqueia)."""
        self._listener = keyboard.GlobalHotKeys(self._hotkeys)
        self._listener.start()

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
