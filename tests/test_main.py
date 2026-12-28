import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main

ROOT = Path(__file__).resolve().parent.parent
SALES = ROOT / "data" / "sales.csv"


class Prepare(unittest.TestCase):
    def test_ai_is_asked_only_about_unexpected(self):
        asked = []

        def ask(system, user):
            asked.extend(item["sku"] for item in json.loads(user))
            return '{"items": []}'

        main.prepare(SALES, ask)
        self.assertEqual(asked, ["MUG-12", "PAN-10", "KNIFE-11", "PILLOW-13"])

    def test_ai_is_not_called_on_ordinary_day(self):
        def ask(system, user):
            self.fail("LLM вызвана без необходимости")

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sales.csv"
            path.write_text(
                "date,sku,name,orders,revenue,ads,stock,comment\n"
                "2026-10-01,A,Товар,20,20000,4000,900,\n", encoding="utf-8")
            result = main.prepare(path, ask)
        self.assertEqual(result["ai_status"], "")

    def test_without_ai_every_unexpected_product_is_still_in_text(self):
        result = main.prepare(SALES, ask=None)
        for sku in ("MUG-12", "PAN-10", "KNIFE-11", "PILLOW-13"):
            self.assertIn(sku, result["text"])
        self.assertIn("AI не подключён", result["ai_status"])


class Env(unittest.TestCase):
    def test_env_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text('# пояснение\nA=1\nB="два = 2"\n\nC=\n', encoding="utf-8")
            self.assertEqual(main.read_env(path), {"A": "1", "B": "два = 2", "C": ""})

    def test_no_env_file(self):
        self.assertEqual(main.read_env(Path("нет такого файла")), {})


class Settings(unittest.TestCase):
    def test_no_key_means_no_ai(self):
        self.assertIsNone(main.ask_from({"LLM_API_KEY": ""}))

    def test_gemini_is_default(self):
        with patch("main.llm.connect") as connect:
            main.ask_from({"LLM_API_KEY": "k"})
        connect.assert_called_once_with(
            "k", "gemini-3.5-flash-lite", "https://generativelanguage.googleapis.com/v1beta/openai/")

    def test_another_service_can_be_set(self):
        with patch("main.llm.connect") as connect:
            main.ask_from({"LLM_API_KEY": "k", "LLM_MODEL": "m", "LLM_BASE_URL": "http://x"})
        connect.assert_called_once_with("k", "m", "http://x")


class CommandLine(unittest.TestCase):
    """Запуск как у менеджера: отдельный процесс, папка без .env."""

    def launch(self, folder, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "main.py"), *args],
            cwd=folder, capture_output=True, encoding="utf-8", timeout=60,
        )

    def test_works_without_any_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            done = self.launch(folder, str(SALES))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("CLOCK-09", done.stdout)
            self.assertIn("не отправлена", done.stdout)
            self.assertNotIn("<b>", done.stdout)
            saved = json.loads((Path(folder) / "reports" / "2026-10-06.json").read_text("utf-8"))
            self.assertEqual(len(saved["items"]), 13)

    def test_missing_table_gives_clear_message(self):
        with tempfile.TemporaryDirectory() as folder:
            done = self.launch(folder, "нет.csv")
            self.assertEqual(done.returncode, 1)
            self.assertIn("нет.csv", done.stderr)
            self.assertNotIn("Traceback", done.stderr)


if __name__ == "__main__":
    unittest.main()
