"""Текст сводки для Telegram. Только оформление: все решения уже приняты в rules.py."""
from datetime import date
from html import escape

from rules import ACTIONS, RISK_DAYS, number


def build(items, errors, last_date, ai_status=""):
    problems = sorted((i for i in items if i.signals), key=lambda i: -i.at_risk)
    unclear = [i for i in items if i.unexpected and not i.signals]
    watched = [i for i in items if i.watch and not i.signals]

    day = date.fromisoformat(last_date).strftime("%d.%m.%Y")
    blocks = [f"<b>Сводка за {day}</b>\nПроверено товаров: {len(items)}"]
    if problems:
        blocks.append("🔴 <b>Требуют внимания</b>")
        blocks += [f"{n}. {describe(i)}" for n, i in enumerate(problems, 1)]
    if unclear:
        blocks.append("🟡 <b>Непонятная ситуация</b>")
        blocks += [describe(i) for i in unclear]
    if watched:
        lines = [f"• {title(i)}: {escape(i.watch)}" for i in watched]
        blocks.append("👀 <b>На контроле</b>\n" + "\n".join(lines))
    if errors:
        blocks.append("⚠️ <b>Не разобрано, проверьте таблицу</b>\n"
                      + "\n".join(f"• {escape(e)}" for e in errors))
    if not (problems or unclear or watched or errors):
        blocks.append("✅ Всё в порядке, действий не нужно.")
    if ai_status:
        blocks.append(f"<i>{escape(ai_status)}</i>")
    return "\n\n".join(blocks)


def title(item):
    return f"<b>{escape(item.name)}</b> ({escape(item.sku)})"


def describe(item):
    # Комментарий показываем дословно, поэтому пометка «есть комментарий» лишняя.
    facts = item.facts + [f for f in item.unexpected if f != "есть комментарий менеджера"]
    lines = [title(item)]
    if facts:
        text = "; ".join(facts)
        lines.append(escape(text[0].upper() + text[1:]))
    if item.at_risk:
        lines.append(f"Под угрозой до {number(item.at_risk)} ₽ за {RISK_DAYS} дней")
    if item.comment:
        lines.append(f"💬 «{escape(item.comment)}»")
    if item.ai_reason:
        lines.append(f"🤖 {escape(item.ai_reason)}")
    lines.append(f"→ {ACTIONS[item.action]}")
    return "\n".join(lines)
