"""
Torna uma janela invisível no compartilhamento de tela / captura de tela.

Usa a API do Windows `SetWindowDisplayAffinity` com `WDA_EXCLUDEFROMCAPTURE`:
a janela continua visível no seu monitor, mas **some** de qualquer gravação
ou screen share (Zoom, Teams, OBS, print). É o mesmo "content protection" que
o Persua usa. Requer Windows 10 versão 2004 ou superior.
"""
from __future__ import annotations

import ctypes

user32 = ctypes.windll.user32

WDA_EXCLUDEFROMCAPTURE = 0x00000011


def exclude_from_capture(widget) -> bool:
    """Aplica a proteção à janela de `widget`. Devolve True se conseguiu."""
    try:
        hwnd = int(widget.winId())
        ok = user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
        return bool(ok)
    except Exception:
        return False
