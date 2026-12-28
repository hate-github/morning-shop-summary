"""Проверка AI на примерах с заранее известным ответом.

Запуск:   python check_ai.py                        модель из .env
          python check_ai.py gemini-helium          другая модель на тех же примерах

Нужен LLM_API_KEY в .env. Примеры лежат в data/ai_examples.json.
"""
import json
import sys
from pathlib import Path

import llm
from main import DEFAULT_MODEL, ask_from, read_env
from rules import Item

EXAMPLES = Path(__file__).parent / "data" / "ai_examples.json"


def load():
    pairs = []
    for number, row in enumerate(json.loads(EXAMPLES.read_text(encoding="utf-8")), 1):
        item = Item(f"TEST-{number:02}", row["name"], signals=row["signals"], facts=row["facts"],
                    action=row["rule_action"], unexpected=row["unexpected"], comment=row["comment"])
        pairs.append((item, row["expected"]))
    return pairs


def score(ask):
    pairs = load()
    status = llm.explain([item for item, _ in pairs], ask)
    if not any(item.ai_reason for item, _ in pairs):
        return None, [], status  # ответов нет, считать нечего
    right, lines = 0, []
    for item, expected in pairs:
        # Без ai_reason ответ отброшен проверкой, поэтому верным его не считаем.
        ok = bool(item.ai_reason) and item.action in expected
        right += ok
        asked = item.comment or "; ".join(item.unexpected)
        lines.append(f"{'+' if ok else '-'} {item.name}: «{asked}»\n"
                     f"    ответ: {item.action}, ждали: {' или '.join(expected)}\n"
                     f"    причина: {item.ai_reason or 'ответ отброшен'}")
    return right, lines, status


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    env = read_env(Path(".env"))
    model = sys.argv[1] if len(sys.argv) > 1 else env.get("LLM_MODEL") or DEFAULT_MODEL
    ask = ask_from(env, model)
    if not ask:
        sys.exit("Нужен LLM_API_KEY в .env")
    right, lines, status = score(ask)
    if right is None:
        sys.exit(f"Проверка не состоялась, модель {model}. {status}")
    print(*lines, "", status, f"Модель {model}: верно {right} из {len(lines)}", sep="\n")
