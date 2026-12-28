"""Отправка сводки в Telegram через Bot API."""
import json
from urllib import error, request

API = "https://api.telegram.org"
LIMIT = 4096  # больше Telegram в одном сообщении не принимает


class TelegramError(Exception):
    pass


def send(text, token, chat_id, api=API):
    for part in split(text):
        body = json.dumps({"chat_id": chat_id, "text": part, "parse_mode": "HTML"}).encode()
        call = request.Request(
            f"{api}/bot{token}/sendMessage", data=body,
            headers={"Content-Type": "application/json"},
        )
        # Токен лежит в адресе запроса, поэтому адрес в текст ошибки не выводим.
        try:
            with request.urlopen(call, timeout=20):
                pass
        except error.HTTPError as problem:
            raise TelegramError(f"Telegram ответил {problem.code}: {reason(problem)}") from None
        except (error.URLError, TimeoutError, ConnectionError):
            raise TelegramError("Нет связи с Telegram") from None


def reason(problem):
    try:
        return json.loads(problem.read())["description"]
    except (ValueError, KeyError, TypeError):
        return "без описания"


def split(text, limit=LIMIT):
    """Режет длинную сводку между товарами, чтобы не разорвать разметку."""
    parts = [""]
    for block in text.split("\n\n"):
        joined = f"{parts[-1]}\n\n{block}" if parts[-1] else block
        if len(joined) <= limit:
            parts[-1] = joined
        else:
            parts.append(block)
    return [p for p in parts if p]
