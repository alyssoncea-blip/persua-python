"""
Teste das melhorias de idioma/anti-alucinação do whisper (Fase 3+).

O caso real: 1,5 s de ruído ambiente gerou a alucinação "Cái là đi đúng không?"
(vietnamita). Com `vad_filter=True` (VAD Silero) o ruído é descartado antes de
decodificar → deve voltar vazio, sem idioma errado.
"""
import os
import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1; print(f"[OK  ] {name}")
    else:
        failed += 1; print(f"[FAIL ] {name}")
    if detail:
        print(f"         -> {detail}")


from core.transcriber import Transcriber

sr = 16000
# 1,5 s de "ruído ambiente" (rms ~0.02), como no teste que alucinou.
rng = np.random.default_rng(0)
noise = (rng.standard_normal(sr * 3 // 2) * 0.02).astype(np.float32)

# ------------------------------------------------------------------ 1. constroi com vad_filter
tr = Transcriber(model_size="tiny", vad_filter=True, language="pt")
check("Transcriber aceita vad_filter + language", tr.current_language == "pt",
      f"current_language={tr.current_language}")

# ------------------------------------------------------------------ 2. força idioma
tr_pt = Transcriber(model_size="tiny", language="en")
check("Idioma forçado (en) respeitado", tr_pt.current_language == "en")

# ------------------------------------------------------------------ 3. auto começa sem trava
tr_auto = Transcriber(model_size="tiny", language=None)
check("Auto inicia sem idioma travado", tr_auto.current_language is None)

# ------------------------------------------------------------------ 4. anti-alucinação no ruído
# O comportamento-chave: vad_filter deve descartar o ruído => texto vazio.
text = tr_auto.transcribe(noise)
check(
    "Ruído NÃO alucina (vad_filter)",
    text.strip() == "",
    f"texto={text!r} (antes alucinava 'Cái là đi đúng không?')",
)

# ------------------------------------------------------------------ 5. vad_filter desligado (referência)
# Sem o filtro, o whisper pode alucinar no mesmo ruído — mostra o contraste.
tr_novad = Transcriber(model_size="tiny", language=None, vad_filter=False)
text_novad = tr_novad.transcribe(noise)
print(f"         [referência] vad_filter=False => {text_novad!r}")

print("=" * 60)
print(f"RESULTADO: {passed}/{passed + failed} OK | {failed} erro(s)")
raise SystemExit(1 if failed else 0)
