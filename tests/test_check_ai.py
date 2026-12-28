import json
import unittest

import check_ai
import llm


class Examples(unittest.TestCase):
    def test_every_expected_answer_would_pass_validation(self):
        for item, expected in check_ai.load():
            for action in expected:
                with self.subTest(name=item.name, action=action):
                    self.assertTrue(llm.is_valid({"reason": "Причина", "action": action}, item))

    def test_score_counts_matches(self):
        def ask(system, user):
            return json.dumps({"items": [
                {"sku": i["sku"], "reason": "Причина", "action": i["rule_action"]} for i in json.loads(user)
            ]})

        right, lines, _ = check_ai.score(ask)
        self.assertEqual(len(lines), 12)
        self.assertEqual(right, sum(line.startswith("+") for line in lines))
        self.assertTrue(0 < right < 12)

    def test_silent_ai_gives_no_score(self):
        def ask(system, user):
            raise llm.LLMError("сервис перегружен")

        right, _, status = check_ai.score(ask)
        self.assertIsNone(right)
        self.assertIn("перегружен", status)


if __name__ == "__main__":
    unittest.main()
