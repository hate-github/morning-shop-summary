import importlib.util
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import llm
from rules import Item


def mug():
    return Item("MUG-12", "Кружка", signals=["low_stock", "ad_share"], facts=["остатка на 2,2 дня"],
                action="reorder_cut_ads", unexpected=["есть комментарий менеджера"],
                comment="поставка едет, будет 09.10")


def pan():
    return Item("PAN-10", "Сковорода", action="check_manually",
                unexpected=["средняя цена изменилась: 1 800 → 990 ₽"])


def answer(**changes):
    item = {"sku": "MUG-12", "reason": "Поставка уже в пути", "action": "wait_supply_cut_ads"}
    return json.dumps({"items": [item | changes]}, ensure_ascii=False)


class Explain(unittest.TestCase):
    def test_good_answer_changes_action_and_adds_reason(self):
        item = mug()
        llm.explain([item], lambda system, user: answer())
        self.assertEqual(item.action, "wait_supply_cut_ads")
        self.assertEqual(item.ai_reason, "Поставка уже в пути")

    def rejected(self, item, text):
        before = item.action
        status = llm.explain([item], lambda system, user: text)
        self.assertEqual((item.action, item.ai_reason), (before, ""))
        return status

    def test_unknown_action_is_rejected(self):
        self.rejected(mug(), answer(action="sell_the_shop"))

    def test_invented_number_is_rejected(self):
        self.rejected(mug(), answer(reason="Продажи вырастут на 30%"))

    def test_product_we_did_not_ask_about_is_ignored(self):
        self.rejected(mug(), answer(sku="LAMP-01"))

    def test_too_long_reason_is_rejected(self):
        self.rejected(mug(), answer(reason="слово " * 60))

    def test_ai_cannot_cancel_a_signal_found_by_rules(self):
        self.rejected(mug(), answer(action="no_action"))

    def test_ai_cannot_invent_a_delivery_without_comment(self):
        self.rejected(pan(), answer(sku="PAN-10", action="wait_supply"))

    def test_broken_json_does_not_crash(self):
        self.assertIn("вручную", self.rejected(mug(), "Конечно! Вот ответ:"))

    def test_wrong_shape_does_not_crash(self):
        for text in ("[]", '{"items": null}', '{"items": ["MUG-12"]}', '{"items": [{"sku": []}]}'):
            with self.subTest(text=text):
                self.rejected(mug(), text)

    def test_unavailable_ai_is_reported(self):
        def broken(system, user):
            raise llm.LLMError("нет связи")

        status = llm.explain([mug()], broken)
        self.assertIn("нет связи", status)
        self.assertIn("вручную", status)

    def test_status_counts_only_accepted_answers(self):
        status = llm.explain([mug(), pan()], lambda system, user: answer())
        self.assertIn("1 из 2", status)

    def test_model_sees_facts_comment_and_allowed_actions(self):
        seen = {}

        def ask(system, user):
            seen.update(system=system, user=user)
            return answer()

        llm.explain([mug()], ask)
        self.assertIn("поставка едет, будет 09.10", seen["user"])
        self.assertIn("остатка на 2,2 дня", seen["user"])
        for code in llm.ALLOWED:
            self.assertIn(code, seen["system"])


@unittest.skipUnless(importlib.util.find_spec("openai"), "нужна библиотека openai")
class RealClient(unittest.TestCase):
    """Настоящая библиотека OpenAI, только адрес ведёт на локальный сервер."""

    def ask(self, status, body, delay=0):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                sent = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path, sent))
                time.sleep(delay)
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return llm.connect("test-key", "gemini-helium", f"http://127.0.0.1:{server.server_port}/v1"), received

    def message(self, finish_reason="stop", content=None, refusal=None):
        return {
            "id": "chatcmpl-1", "object": "chat.completion", "created": 1, "model": "gemini-helium",
            "choices": [{
                "index": 0, "finish_reason": finish_reason,
                "message": {"role": "assistant", "content": content, "refusal": refusal},
            }],
        }

    def assertFails(self, status, body, expected):
        ask, _ = self.ask(status, body)
        with self.assertRaisesRegex(llm.LLMError, expected):
            ask("правила", "товары")

    def test_request_goes_with_strict_schema_and_returns_text(self):
        ask, received = self.ask(200, self.message(content=answer()))
        self.assertEqual(ask("правила", "товары"), answer())
        path, sent = received[0]
        self.assertEqual((path, sent["model"]), ("/v1/chat/completions", "gemini-helium"))
        self.assertEqual([m["content"] for m in sent["messages"]], ["правила", "товары"])
        self.assertEqual(sent["response_format"]["type"], "json_schema")
        self.assertTrue(sent["response_format"]["json_schema"]["strict"])

    def test_unfinished_answer_is_an_error(self):
        self.assertFails(200, self.message("length", content='{"items": ['), "не закончен")

    def test_refusal_is_an_error(self):
        self.assertFails(200, self.message(refusal="I can't"), "отказ")

    def test_overloaded_service_is_explained(self):
        self.assertFails(503, [{"error": {"code": 503, "status": "UNAVAILABLE"}}], "перегружен")

    def test_slow_service_is_not_called_lost_connection(self):
        with patch("llm.TIMEOUT", 0.2):
            ask, _ = self.ask(200, self.message(content=answer()), delay=0.5)
        with self.assertRaisesRegex(llm.LLMError, "вовремя"):
            ask("правила", "товары")

    def test_wrong_key_is_explained(self):
        self.assertFails(401, {"error": {"message": "x", "type": "invalid_request_error"}}, "ключ")

    def test_wrong_gemini_key_is_explained(self):
        # Настоящий ответ Gemini: код 400, а не 401, и список вместо объекта.
        self.assertFails(400, [{"error": {"code": 400, "message": "Please pass a valid API key",
                                          "status": "INVALID_ARGUMENT"}}], "ключ")

    def test_closed_gemini_region_is_explained(self):
        self.assertFails(400, [{"error": {"code": 400, "status": "FAILED_PRECONDITION",
                                          "message": "User location is not supported for the API use."}}], "регион")

    def test_other_bad_request_keeps_its_code(self):
        self.assertFails(400, [{"error": {"code": 400, "message": "Invalid JSON payload"}}], "400")

    def test_empty_balance_differs_from_rate_limit(self):
        self.assertFails(429, {"error": {"message": "x", "type": "insufficient_quota",
                                         "code": "credit_balance_exhausted"}}, "средств")
        self.assertFails(429, {"error": {"message": "x", "code": "rate_limit_exceeded"}}, "лимит")

    def test_closed_region_is_explained(self):
        self.assertFails(403, {"error": {"message": "x"}}, "регион")

    def test_switched_off_model_is_explained(self):
        self.assertFails(404, {"error": {"message": "x", "code": "model_not_found"}}, "gemini-helium")


if __name__ == "__main__":
    unittest.main()
