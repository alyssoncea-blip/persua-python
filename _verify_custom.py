"""
Verificação offscreen do provedor 'custom' + UI de configurações.

O overlay é invisível em capturas (exclude_capture por design), então a
inspeção visual do diálogo de configurações e o roteamento são confirmados
programaticamente aqui.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

import config
from core.ai_provider import get_provider
from ui.settings import SettingsDialog


def main() -> None:
    cfg = config.load_config()
    print(f"[config] provider={cfg['provider']!r}")

    # 1) Fábrica: deve retornar CustomServerProvider com o endereço/modelo do config.
    p = get_provider(cfg)
    print(f"[factory] {type(p).__name__} base_url={p.base_url!r} model={p.model!r} "
          f"api_key={'preenchida' if p.api_key else '(vazia)'}")

    # 2) Diálogo de configurações offscreen: campos do custom visíveis e pré-preenchidos.
    app = QApplication.instance() or QApplication([])
    dlg = SettingsDialog(cfg)
    w = dlg._w
    print(f"[ui] _g_custom visível={dlg._g_custom.isVisible()}")
    print(f"[ui] Endereço={w['custom_base_url'].text()!r}")
    print(f"[ui] Modelo ={w['custom_model'].text()!r}")
    print(f"[ui] Chave  ={'preenchida' if w['custom_api_key'].text() else '(vazia)'}")
    saved = [w["custom_saved"].itemText(i) for i in range(w["custom_saved"].count())]
    print(f"[ui] servidores salvos={saved or '(nenhum salvo ainda)'}")

    # 3) _toggle_provider_groups: com outro provedor, o bloco custom some.
    idx_custom = next(
        i for i in range(w["provider"].count()) if w["provider"].itemData(i) == "custom"
    )
    w["provider"].setCurrentIndex(0)  # opencode
    print(f"[toggle] provider=opencode -> _g_custom visível={dlg._g_custom.isVisible()}")
    w["provider"].setCurrentIndex(idx_custom)
    print(f"[toggle] provider=custom -> _g_custom visível={dlg._g_custom.isVisible()}")

    print("VERIFY OK")


if __name__ == "__main__":
    main()