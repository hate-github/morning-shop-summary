"""LLM для непредвиденных ситуаций. Обычные дни проходят без неё."""
import json
from pathlib import Path

from rules import ACTIONS

PROMPT = Path(__file__).parent / "prompts" / "unexpected.md"
REASON_LIMIT = 200
TIMEOUT = 30  # секунд. Менеджер ждёт сводку, а она полезна и без LLM

# Действия, которые можно выбрать LLM. Своих она придумать не может.
ALLOWED = [
    "reorder", "reorder_cut_ads", "wait_supply", "wait_supply_cut_ads", "cut_ads", "stop_ads",
    "check_card", "check_price", "recount_stock", "check_stock_for_demand",
    "no_action", "check_manually",
]

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "sku": {"type": "string"},
                    "reason": {"type": "string"},
                    "action": {"type": "string", "enum": ALLOWED},
                },
                "required": ["sku", "reason", "action"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}


class LLMError(Exception):
    pass


def explain(items, ask):
    """Дополняет товары причиной и действием от LLM. Возвращает строку о том, что вышло.

    ask(system, user) -> текст ответа. Ответ, который не прошёл проверку, отбрасываем:
    у товара остаётся действие, выбранное правилами.
    """
    system = PROMPT.read_text(encoding="utf-8").replace(
        "{actions}", "\n".join(f"- {code}: {ACTIONS[code]}" for code in ALLOWED))
    user = json.dumps([
        {
            "sku": i.sku, "name": i.name, "signals": i.facts, "unexpected": i.unexpected,
            "comment": i.comment, "rule_action": i.action,
        }
        for i in items
    ], ensure_ascii=False, indent=1)
    try:
        answers = json.loads(ask(system, user))["items"]
        answers = [a for a in answers if isinstance(a, dict)]
    except LLMError as problem:
        return f"AI не ответил ({problem}). Непонятные ситуации разберите вручную."
    except (ValueError, KeyError, TypeError):
        return "AI ответил не по форме. Непонятные ситуации разберите вручную."

    accepted = 0
    for item in items:
        answer = next((a for a in answers if a.get("sku") == item.sku), None)
        if answer and is_valid(answer, item):
            item.ai_reason, item.action = answer["reason"].strip(), answer["action"]
            accepted += 1
    status = f"🤖 AI объяснил {accepted} из {len(items)} непонятных ситуаций. Это предположения, проверьте их."
    return status if accepted == len(items) else status + " Остальное разберите вручную."


def is_valid(answer, item):
    reason, action = answer.get("reason"), answer.get("action")
    if not isinstance(reason, str) or not 0 < len(reason.strip()) <= REASON_LIMIT:
        return False
    if any(symbol.isdigit() for symbol in reason):
        return False  # цифры в сводке только из таблицы
    if action not in ALLOWED:
        return False
    if action == "no_action" and item.signals:
        return False  # сигнал посчитан по цифрам, отменить его нельзя
    if action.startswith("wait_supply") and not item.comment:
        return False  # в таблице поставки нет, узнать о ней можно только из комментария
    return True


def connect(key, model, base_url=None):
    """Готовит функцию ask. Библиотека нужна, только если задан ключ.

    Протокол OpenAI понимают Gemini и многие другие сервисы, поэтому сменить модель
    можно в .env, без правки кода. base_url — адрес сервиса.
    """
    try:
        import openai
    except ImportError:
        def ask(system, user):
            raise LLMError("не установлена библиотека, выполните pip install -r requirements.txt")
        return ask

    client = openai.OpenAI(api_key=key, base_url=base_url, timeout=TIMEOUT, max_retries=1)

    def ask(system, user):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": "answers", "strict": True, "schema": SCHEMA},
                },
            )
        except openai.BadRequestError as problem:
            # Gemini сообщает о ключе и регионе кодом 400, различить их можно только по тексту
            # ответа. В самой ошибке его нет: Gemini присылает список, а библиотека ждёт объект.
            text = problem.response.text.lower()
            if "api key" in text:
                raise LLMError("ключ не подошёл") from None
            if "location is not supported" in text:
                raise LLMError("сервис недоступен в вашем регионе") from None
            raise LLMError("ошибка API 400") from None
        except openai.AuthenticationError:
            raise LLMError("ключ не подошёл") from None
        except openai.PermissionDeniedError:
            raise LLMError("доступ закрыт: проверьте регион и права ключа") from None
        except openai.NotFoundError:
            raise LLMError(f"модель {model} недоступна") from None
        except openai.RateLimitError as problem:
            if "insufficient_quota" in (problem.type, problem.code) or problem.code == "credit_balance_exhausted":
                raise LLMError("на ключе нет средств") from None
            raise LLMError("превышен лимит запросов") from None
        except openai.APIStatusError as problem:
            if problem.status_code == 503:
                raise LLMError("сервис перегружен") from None
            raise LLMError(f"ошибка API {problem.status_code}") from None
        except openai.APITimeoutError:
            raise LLMError("сервис не ответил вовремя") from None
        except openai.APIConnectionError:
            raise LLMError("нет связи с API") from None
        if not response.choices:
            raise LLMError("пустой ответ")
        choice = response.choices[0]
        if choice.message.refusal:
            raise LLMError("отказ модели")
        if choice.finish_reason != "stop":
            raise LLMError(f"ответ не закончен: {choice.finish_reason}")
        return choice.message.content or ""

    return ask
