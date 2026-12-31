"""Testes sem GPU, rede ou microfone. Execute python -m unittest _test_localai."""
import copy
import json
import os
import threading
import unittest
from unittest.mock import Mock, patch

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from config import DEFAULT_CONFIG
from core.ai_provider import get_provider
from core.providers.localai_provider import LocalAIProvider, MODELS, PANEL
from core.transcriber import Transcriber
from core.vad import VoiceActivityDetector
from main import Controller
from ui.overlay import Overlay
from ui.settings import SettingsDialog


def health(key, loaded=True):
    result = Mock(status_code=200)
    result.json.return_value = dict(service="basalt", model=MODELS[key].alias, loaded=loaded)
    return result


class LocalAITests(unittest.TestCase):
    def setUp(self):
        session = patch("core.providers.localai_provider.requests.Session")
        self.http = session.start().return_value.__enter__.return_value
        self.addCleanup(session.stop)
        run = patch("core.providers.localai_provider.subprocess.run")
        self.run = run.start()
        self.addCleanup(run.stop)
        self.run.return_value.returncode = 0
        self.response = self.http.post.return_value.__enter__.return_value
        self.response.status_code = 200
        self.response.json.return_value = {"choices": [{"message": {"content": " OK "}}]}
        self.messages = [{"role": "user", "content": "teste"}]

    def test_auto_follows_panel(self):
        provider = get_provider({"provider": "localai"})
        for selected in MODELS:
            def lookup(url, **kwargs):
                key = next(k for k, m in MODELS.items() if url == m.url + "/health")
                if key in ("qwen", selected):
                    return health(key, loaded=key == selected)
                return Mock(status_code=404)

            self.http.get.side_effect = lookup
            self.assertEqual(provider.ask(self.messages, "teste"), "OK")
            call = self.http.post.call_args
            self.assertEqual(call.args[0], MODELS[selected].url + "/v1/chat/completions")
            self.assertEqual(call.kwargs["json"]["model"], MODELS[selected].alias)
            self.assertEqual(call.kwargs["json"]["messages"][0]["role"], "system")
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertFalse(self.http.trust_env)
        self.run.assert_not_called()

    def test_explicit_selection_uses_panel(self):
        for key in MODELS:
            self.http.get.side_effect = [Mock(status_code=404), health(key)]
            self.assertIn(MODELS[key].name, LocalAIProvider(key).prepare())
            self.assertEqual(self.run.call_args.args[0], [str(PANEL), "--prepare", key])

    def test_refuse_wrong_server_and_no_cloud_fallback(self):
        self.http.get.return_value = Mock(status_code=200)
        self.http.get.return_value.json.return_value = {"service": "other", "model": "unknown"}
        with self.assertRaises(RuntimeError):
            LocalAIProvider().ask(self.messages)
        self.http.post.assert_not_called()
        self.run.assert_not_called()

    def test_stream_only_visible_content(self):
        self.http.get.return_value = health("qwen")
        self.response.headers = {"Content-Type": "text/event-stream"}
        events = [{"reasoning_content": "interno"}, {"content": "Olá"}, {"content": "!"}]
        self.response.iter_lines.return_value = [
            b": keep-alive",
            *(b"data: " + json.dumps({"choices": [{"delta": d}]}).encode() for d in events),
            b"data: [DONE]",
        ]
        pieces = []
        answer = LocalAIProvider("qwen").ask(self.messages, on_partial=pieces.append)
        self.assertEqual(answer, "Olá!")
        self.assertEqual(pieces, ["Olá", "Olá!"])

    def test_click_does_not_leave_vad_open(self):
        vad = VoiceActivityDetector(block_ms=50)
        vad.feed(np.ones(800))
        for _ in range(24):
            self.assertIsNone(vad.feed(np.zeros(800)))
        self.assertFalse(vad._in_speech)

    def test_multilingual(self):
        with patch("faster_whisper.WhisperModel") as model:
            tr = Transcriber(language="multi")
            model.return_value.transcribe.return_value = ([], Mock(language_probability=1, language="pt"))
            for _ in range(2):
                tr.transcribe(np.zeros(32000))
                self.assertTrue(model.return_value.transcribe.call_args.kwargs["multilingual"])
            self.assertIsNone(tr._detected)

    def test_settings_and_overlapping_speech(self):
        app = QApplication.instance() or QApplication([])
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        cfg.update(provider="localai", localai={"model": "inkling"})
        cfg["transcriber"]["language"] = "multi"
        cfg["response_language"] = "pt"
        cfg["context"]["job"] = "Desenvolvimento"
        dialog = SettingsDialog(cfg)
        self.assertFalse(dialog._g_localai.isHidden())
        self.assertEqual(dialog._collect()["response_language"], "pt")
        self.assertEqual(dialog._collect()["transcriber"]["language"], "multi")
        dialog._w["localai_model"].setCurrentIndex(3)
        new = dialog._collect()
        self.assertTrue(Controller._provider_changed(cfg, new))
        self.assertEqual(new["localai"]["model"], "gemma")
        done, started, release = threading.Event(), threading.Event(), threading.Event()
        history = Mock()
        history.add.side_effect = lambda text, *_args, **_kw: done.set() if text == "segunda" else None
        overlay = Overlay(exclude_capture=False)
        with patch.object(Controller, "_build_transcriber", return_value=Mock()):
            ctrl = Controller(cfg, overlay, history=history)
            ctrl.apply_config(new)
        self.assertEqual(ctrl._provider.model, "gemma")
        self.assertIn("Desenvolvimento", ctrl._session.system)
        self.assertIn("português do Brasil", ctrl._session.system)
        ctrl.apply_config(dict(new, response_language="en"))
        self.assertIn("entirely in English", ctrl._session.system)
        ctrl._transcriber = Mock()
        ctrl._transcriber.transcribe.side_effect = lambda value: value

        def answer(messages, system):
            if len(messages) == 1:
                started.set()
                release.wait(3)
            return "resposta"

        ctrl._provider = Mock()
        ctrl._provider.ask.side_effect = answer
        ctrl._on_utterance("primeira")
        self.assertTrue(started.wait(3))
        ctrl._on_utterance("segunda")
        release.set()
        self.assertTrue(done.wait(3))
        calls = ctrl._provider.ask.call_args_list
        self.assertEqual(calls[1].args[0][0], calls[0].args[0][0])
        self.assertIn("segunda", calls[1].args[0][-1]["content"])
        app.processEvents()


if __name__ == "__main__":
    unittest.main()
