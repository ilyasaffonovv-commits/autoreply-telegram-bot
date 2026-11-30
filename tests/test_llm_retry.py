import unittest
from unittest import mock

from autoreply.httputil import HttpError
from autoreply.llm import LLM


class OllamaOutOfMemoryRetryTests(unittest.TestCase):
    def _llm(self):
        return LLM("http://127.0.0.1:9", "m", timeout=1, xai_fallback=False, sleeper=lambda s: None)

    def test_retries_when_the_model_could_not_start_for_lack_of_memory(self):
        oom = HttpError(500, '{"error":"llama-server reported out-of-memory during startup"}')
        ok = {"message": {"role": "assistant", "content": "привет"}, "model": "m"}
        with mock.patch("autoreply.llm.http_json", side_effect=[oom, ok]) as call:
            out = self._llm().generate([{"role": "user", "content": "hi"}], "sys")
        self.assertEqual(out.text, "привет")
        self.assertEqual(call.call_count, 2)

    def test_other_server_errors_are_not_retried(self):
        bad = HttpError(500, '{"error":"boom"}')
        with mock.patch("autoreply.llm.http_json", side_effect=[bad]) as call:
            with self.assertRaises(Exception):
                self._llm().generate([{"role": "user", "content": "hi"}], "sys")
        self.assertEqual(call.call_count, 1)


if __name__ == "__main__":
    unittest.main()
