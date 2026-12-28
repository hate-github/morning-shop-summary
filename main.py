"""Утренняя сводка: таблица -> правила -> (если нужно) LLM -> Telegram.

Запуск: python main.py [путь к таблице]
"""
import json
import re
import sys
from dataclasses import asdict
from html import unescape
from pathlib import Path

import llm
import report
import rules
import telegram

DEFAULT_TABLE = Path(__file__).parent / "data" / "sales.csv"
# Бесплатный уровень Gemini. Другой сервис с протоколом OpenAI задаётся в .env.
DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


def prepare(path, ask=None):
    products, errors = rules.load(path)
    if not products:
        raise ValueError("В таблице нет товаров, которые можно разобрать. " + "; ".join(errors))
    items = [rules.analyze(days) for days in products.values()]
    last_date = max(days[-1].date for days in products.values())

    ai_status = ""
    unexpected = [i for i in items if i.unexpected]
    if unexpected and ask:
        ai_status = llm.explain(unexpected, ask)
    elif unexpected:
        ai_status = f"AI не подключён. Непонятных ситуаций: {len(unexpected)}, разберите их вручную."
    return {
        "date": last_date,
        "ai_status": ai_status,
        "errors": errors,
        "items": [asdict(i) for i in items],
        "text": report.build(items, errors, last_date, ai_status),
    }


def read_env(path):
    if not path.is_file():
        return {}
    pairs = (
        line.split("=", 1) for line in path.read_text(encoding="utf-8-sig").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    )
    return {key.strip(): value.strip().strip("\"'") for key, value in pairs}


def ask_from(env, model=None):
    """Функция для вопросов к LLM или None, если ключа нет."""
    key = env.get("LLM_API_KEY")
    model = model or env.get("LLM_MODEL") or DEFAULT_MODEL
    return llm.connect(key, model, env.get("LLM_BASE_URL") or DEFAULT_URL) if key else None


def main():
    # Консоль Windows по умолчанию не умеет выводить эмодзи.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    env = read_env(Path(".env"))
    table = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_TABLE
    ask = ask_from(env)
    try:
        result = prepare(table, ask)
    except FileNotFoundError:
        sys.exit(f"Не нашёл таблицу: {table}")
    except ValueError as problem:
        sys.exit(str(problem))

    saved = Path("reports") / f"{result['date']}.json"
    saved.parent.mkdir(exist_ok=True)
    saved.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    plain = unescape(re.sub(r"</?[bi]>", "", result["text"]))  # разметка нужна только Telegram
    print(plain, f"\nРазбор сохранён: {saved}", sep="\n")

    token, chat_id = env.get("TELEGRAM_BOT_TOKEN"), env.get("TELEGRAM_CHAT_ID")
    if not (token and chat_id):
        print("Сводка не отправлена: в .env нет TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID.")
        return
    try:
        telegram.send(result["text"], token, chat_id)
    except telegram.TelegramError as problem:
        sys.exit(f"Сводка не отправлена. {problem}")
    print("Сводка отправлена в Telegram.")


if __name__ == "__main__":
    main()
