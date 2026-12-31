# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec para o Persua-like (Python) — Fase 3.

Gera um app de pasta (onedir) em `dist/Persua/`, sem janela de console.

Build:
    pyinstaller --noconfirm persua.spec

O modelo de transcrição (faster-whisper) NÃO é embutido: é baixado do Hugging
Face na 1ª execução e fica no cache do usuário (offline a partir daí).
"""
from PyInstaller.utils.hooks import collect_all

datas = [("prompts", "prompts")]   # assistentes (lidos pelo Session)
binaries = []
hiddenimports = [
    "pyaudiowpatch",
    "pynput.keyboard",
    "pynput.mouse",
    "requests",
    "numpy",
]

# Coleta dados + binários nativos da pilha do faster-whisper.
for _pkg in (
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
    "av",
    "tokenizers",
    "huggingface_hub",
    "safetensors",
):
    try:
        _d, _b, _h = collect_all(_pkg)
        datas += _d
        binaries += _b
        hiddenimports += _h
    except Exception:
        pass

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Persua",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,               # app de interface, sem terminal
    disable_windowed_traceback=False,
    argv_emulation=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Persua",
)
