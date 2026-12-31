import os, sys, time
import config  # import global (corrige NameError da v1)
results = []

def check(name, fn):
    try:
        out = fn()
        results.append(("OK  ", name, out))
    except Exception as e:
        results.append(("ERRO", name, f"{type(e).__name__}: {e}"))

def t_imports():
    import core.ai_provider, core.transcriber, core.audio_capture
    import core.hotkeys, core.session, ui.overlay
    from core.providers import api_provider, ollama_provider, opencode_provider
    return "todos os módulos importados"
check("imports", t_imports)

def t_config():
    cfg = config.load_config()
    return f"provider={cfg['provider']} assistant={cfg['assistant']} samplerate={cfg['audio']['samplerate']}"
check("config.load_config", t_config)

def t_configured_provider():
    from core.ai_provider import get_provider
    p = get_provider(config.load_config())
    return f"{type(p).__name__} model={p.model}"
check("provider configurado", t_configured_provider)

def t_ai_call():
    from core.ai_provider import get_provider
    p = get_provider(config.load_config())
    reply = p.ask([{"role": "user", "content": "Responda apenas: OK"}],
                  system="Seja extremamente conciso.")
    return f"resposta={reply[:60]!r}"
check("AI call (provedor configurado)", t_ai_call)

def t_audio_list():
    import pyaudiowpatch as pyaudio
    pa = pyaudio.PyAudio()
    try:
        info = pa.get_default_input_device_info()
        return f"default={info['name']!r} rate={int(info['defaultSampleRate'])}"
    finally:
        pa.terminate()
check("audio: dispositivo padrão", t_audio_list)

def t_audio_record():
    import numpy as np
    from core.audio_capture import AudioCapture
    ac = AudioCapture(target_rate=16000)
    ac.start()
    import time; time.sleep(0.5)
    audio = ac.stop()
    return f"gravou shape={audio.shape} dtype={audio.dtype} rms={float(np.sqrt((audio**2).mean())):.4f}"
check("audio: AudioCapture 0.5s", t_audio_record)

def t_qt_overlay():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from ui.overlay import Overlay
    app = QApplication.instance() or QApplication([])
    ov = Overlay()
    ov.set_status("gravando...")
    ov.show_response("Sugestão de teste.")
    return f"overlay criado {ov.width()}x{ov.height()}"
check("Qt overlay (offscreen)", t_qt_overlay)

def t_whisper():
    import faster_whisper
    return "faster-whisper importado (modelo baixa só no 1º uso)"
check("faster-whisper import", t_whisper)

print("=" * 60)
for status, name, out in results:
    print(f"[{status}] {name}\n         -> {out}")
print("=" * 60)
errors = [r for r in results if r[0] == "ERRO"]
print(f"RESULTADO: {len(results)-len(errors)}/{len(results)} OK | {len(errors)} erro(s)")
sys.exit(1 if errors else 0)
