import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

import report
import telegram
from rules import Item

DROP = Item("A-1", "Плед", signals=["sales_drop"], facts=["заказы упали на 40%"],
            action="check_card", at_risk=5000)
STOCK = Item("B-2", "Часы", signals=["out_of_stock"], facts=["товар закончился"],
             action="reorder_stop_ads", at_risk=90000)
ODD = Item("C-3", "Сковорода", unexpected=["средняя цена изменилась: 1 800 → 990 ₽"],
           action="check_manually")
FINE = Item("D-4", "Полотенце")


class Text(unittest.TestCase):
    def build(self, items, errors=(), ai_status=""):
        return report.build(items, list(errors), "2026-10-06", ai_status)

    def test_biggest_money_goes_first(self):
        text = self.build([DROP, STOCK])
        self.assertLess(text.index("Часы"), text.index("Плед"))

    def test_problem_has_fact_and_action(self):
        text = self.build([STOCK])
        self.assertIn("товар закончился", text.lower())
        self.assertIn("Срочно заказать поставку", text)
        self.assertIn("90 000 ₽", text)

    def test_unexpected_without_ai_is_not_lost(self):
        text = self.build([ODD])
        self.assertIn("1 800 → 990", text)
        self.assertIn("Разобраться вручную", text)

    def test_ai_reason_is_marked_as_ai(self):
        item = Item("C-3", "Сковорода", unexpected=["цена"], action="check_price",
                    ai_reason="Похоже на акцию")
        self.assertIn("🤖 Похоже на акцию", self.build([item]))

    def test_comment_is_always_shown_verbatim(self):
        item = Item("M-1", "Кружка", signals=["low_stock"], facts=["остатка мало"],
                    action="reorder", unexpected=["есть комментарий менеджера"], comment="будет 09.10")
        self.assertIn("«будет 09.10»", self.build([item]))

    def test_html_in_table_does_not_break_message(self):
        item = Item("X", "Ваза <b>", signals=["sales_drop"], facts=["a"], action="check_card")
        self.assertIn("Ваза &lt;b&gt;", self.build([item]))

    def test_errors_and_watch_list_are_shown(self):
        watched = Item("L-1", "Лампа", watch="остатка на 7,4 дня")
        text = self.build([watched], errors=["S-2, строка 37: пусто"])
        self.assertIn("остатка на 7,4 дня", text)
        self.assertIn("строка 37", text)

    def test_quiet_day(self):
        self.assertIn("Всё в порядке", self.build([FINE]))

    def test_day_with_broken_rows_is_not_called_quiet(self):
        self.assertNotIn("Всё в порядке", self.build([FINE], errors=["S-2: пусто"]))


class Split(unittest.TestCase):
    def test_long_text_is_cut_between_blocks(self):
        parts = telegram.split("a" * 60 + "\n\n" + "b" * 60, limit=100)
        self.assertEqual(parts, ["a" * 60, "b" * 60])

    def test_short_text_is_one_message(self):
        self.assertEqual(telegram.split("один\n\nдва", limit=100), ["один\n\nдва"])


class Send(unittest.TestCase):
    """Настоящий HTTP-запрос, только на локальный сервер вместо Telegram."""

    def serve(self, status, answer):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                received.append((self.path, json.loads(body)))
                self.send_response(status)
                self.end_headers()
                self.wfile.write(json.dumps(answer).encode())

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}", received

    def test_message_reaches_the_chat(self):
        url, received = self.serve(200, {"ok": True})
        telegram.send("Привет", "TOKEN", "42", api=url)
        path, body = received[0]
        self.assertEqual(path, "/botTOKEN/sendMessage")
        self.assertEqual((body["chat_id"], body["text"], body["parse_mode"]), ("42", "Привет", "HTML"))

    def test_error_explains_reason_and_hides_token(self):
        url, _ = self.serve(400, {"ok": False, "description": "Bad Request: chat not found"})
        with self.assertRaises(telegram.TelegramError) as caught:
            telegram.send("Привет", "SECRET", "42", api=url)
        self.assertIn("chat not found", str(caught.exception))
        self.assertNotIn("SECRET", str(caught.exception))

    def test_no_connection_hides_token(self):
        with self.assertRaises(telegram.TelegramError) as caught:
            telegram.send("Привет", "SECRET", "42", api="http://127.0.0.1:1")
        self.assertNotIn("SECRET", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
