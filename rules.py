"""Правила разбора: загрузка таблицы, сигналы, действия. Без LLM и без сети."""
import csv
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

# --- Пороги. Все цифры, от которых зависит сводка, лежат здесь. ---

# Доля рекламы в выручке. Условная: точный порог зависит от маржи товара.
AD_SHARE_MAX = 0.15
# По одному дню рекламу не оцениваем: заказ с неё может прийти завтра.
AD_DAYS_MIN = 2
# На сколько дней должно хватать остатка. В жизни это срок поставки плюс запас.
STOCK_DAYS_MIN = 7
# До этой границы товар ещё не проблема, но его стоит держать на контроле.
STOCK_DAYS_WATCH = 9
# Падение продаж: нужны оба условия. Один процент ловит шум: 3 заказа -> 1 это -67%.
DROP_SHARE = 0.30
DROP_ORDERS = 10

# Непредвиденное: факт виден по цифрам, а причину таблица не объясняет.
SPIKE_SHARE = 0.50        # заказы выросли в полтора раза и больше
SPIKE_ORDERS = 10         # ...и хотя бы на 10 штук, иначе это шум
PRICE_CHANGE_SHARE = 0.20 # средняя цена заказа изменилась на пятую часть
STOCK_LOSS_UNITS = 10     # с остатка ушло больше, чем было заказов

# За какой срок считаем деньги под угрозой: горизонт решений менеджера.
RISK_DAYS = 7

ACTIONS = {
    "reorder": "Заказать поставку",
    "reorder_cut_ads": "Заказать поставку и снизить рекламу, пока товар не приедет",
    "reorder_stop_ads": "Срочно заказать поставку, рекламу остановить, пока товара нет",
    "check_then_reorder": "Проверить цену и карточку: спрос упал. Потом решать, сколько заказывать",
    "cut_ads": "Снизить ставки или отключить слабые кампании",
    "stop_ads": "Остановить рекламу и проверить карточку: расход есть, заказов нет",
    "check_card": "Проверить цену, отзывы и место в поиске",
    "check_card_cut_ads": "Проверить цену и карточку, рекламу снизить, пока продажи не вернутся",
    "wait_supply": "Дождаться поставки, новую пока не заказывать",
    "wait_supply_cut_ads": "Дождаться поставки, а до неё снизить рекламу",
    "check_price": "Проверить цену и участие в акциях",
    "recount_stock": "Сверить остаток на складе",
    "check_stock_for_demand": "Проверить, хватит ли остатка на выросший спрос",
    "no_action": "Действий не нужно, причина понятна",
    "check_manually": "Разобраться вручную",
}

COLUMNS = {
    "date": "дата", "sku": "артикул", "name": "название", "orders": "заказы",
    "revenue": "выручка", "ads": "реклама", "stock": "остаток", "comment": "комментарий",
}


@dataclass
class Day:
    date: str
    sku: str
    name: str
    orders: float
    revenue: float
    ads: float
    stock: float
    comment: str = ""


@dataclass
class Item:
    sku: str
    name: str
    signals: list = field(default_factory=list)     # коды сигналов
    facts: list = field(default_factory=list)       # те же сигналы словами и цифрами
    action: str = ""                                # код из ACTIONS
    at_risk: float = 0                              # рублей за RISK_DAYS
    unexpected: list = field(default_factory=list)  # что правила объяснить не могут
    comment: str = ""
    watch: str = ""
    ai_reason: str = ""                             # заполняется, если помогла LLM


def number(value, digits=0):
    """1234.5 -> '1 234,5'"""
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def percent(share):
    return f"{number(share * 100)}%"


# --- Загрузка ---

def load(path):
    """Возвращает (товары по артикулам, список ошибок). Товар с ошибкой не разбираем."""
    products, errors, broken, seen = defaultdict(list), [], set(), set()
    with open(path, encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"В таблице нет колонок: {', '.join(missing)}")
        for row in reader:
            day, problem = parse_row(row)
            sku = (row["sku"] or "").strip() or "без артикула"
            if day and (day.date, sku) in seen:
                problem = f"повтор за {day.date}"
            if problem:
                errors.append(f"{sku}, строка {reader.line_num}: {problem}")
                broken.add(sku)
                continue
            seen.add((day.date, sku))
            products[sku].append(day)

    last_date = max((d.date for days in products.values() for d in days), default="")
    for sku, days in products.items():
        days.sort(key=lambda d: d.date)
        if sku not in broken and days[-1].date != last_date:
            errors.append(f"{sku}: нет данных за {last_date}")
            broken.add(sku)
    return {sku: days for sku, days in products.items() if sku not in broken}, errors


def parse_row(row):
    values = {}
    try:
        values["date"] = date.fromisoformat((row["date"] or "").strip()).isoformat()
    except ValueError:
        return None, "дата не в формате ГГГГ-ММ-ДД"
    if not (row["sku"] or "").strip():
        return None, "пустой артикул"
    for column in ("orders", "revenue", "ads", "stock"):
        text = (row[column] or "").replace(" ", "").replace("\xa0", "").replace(",", ".")
        if not text:
            return None, f"пусто в колонке «{COLUMNS[column]}»"
        try:
            values[column] = float(text)
        except ValueError:
            return None, f"не число в колонке «{COLUMNS[column]}»"
        if not 0 <= values[column] < float("inf"):
            return None, f"недопустимое число в колонке «{COLUMNS[column]}»"
    for column in ("sku", "name", "comment"):
        values[column] = (row[column] or "").strip()
    return Day(**values), None


# --- Разбор одного товара ---

def analyze(days):
    last, before = days[-1], days[:-1]
    item = Item(sku=last.sku, name=last.name, comment=last.comment)
    risks = [0]

    def signal(code, fact, risk):
        item.signals.append(code)
        item.facts.append(fact)
        risks.append(risk)

    # Дни без товара занижают средние продажи, поэтому их не берём.
    selling = [d for d in days if d.stock > 0]
    daily_orders = average(d.orders for d in selling)
    daily_revenue = average(d.revenue for d in selling)

    if last.stock == 0:
        signal("out_of_stock", "товар закончился", daily_revenue * RISK_DAYS)
    elif daily_orders:
        days_left = last.stock / daily_orders
        text = f"остатка на {number(days_left, 1)} дня"
        if days_left < STOCK_DAYS_MIN:
            signal("low_stock", text, daily_revenue * (RISK_DAYS - min(days_left, RISK_DAYS)))
        elif days_left < STOCK_DAYS_WATCH:
            item.watch = text

    # Суммы за все дни: реклама сегодня может дать заказ завтра.
    ads, revenue = sum(d.ads for d in days), sum(d.revenue for d in days)
    code = None
    if ads and not revenue:
        code, text, excess = "ads_no_sales", f"реклама {number(ads)} ₽, заказов нет", ads
    elif revenue and ads / revenue > AD_SHARE_MAX:
        code, text = "ad_share", f"реклама {percent(ads / revenue)} выручки"
        excess = ads - revenue * AD_SHARE_MAX
    if code and sum(d.ads > 0 for d in days) >= AD_DAYS_MIN:
        signal(code, text, excess / len(days) * RISK_DAYS)
    elif code:
        text += ", но данных о рекламе пока мало"
        item.watch = f"{item.watch}; {text}" if item.watch else text

    # Если товара нет в наличии, упал не спрос, поэтому сигнал не нужен.
    usual = average(d.orders for d in before)
    lost = usual - last.orders
    if last.stock > 0 and lost >= DROP_ORDERS and lost / usual >= DROP_SHARE:
        lost_revenue = max(average(d.revenue for d in before) - last.revenue, 0)
        signal(
            "sales_drop",
            f"заказы упали на {percent(lost / usual)}: {number(usual)} → {number(last.orders)}",
            lost_revenue * RISK_DAYS,
        )

    item.at_risk = max(risks)  # не сумма: сигналы говорят об одних и тех же деньгах
    item.unexpected = find_unexpected(days)
    if item.signals:
        item.action = choose_action(item.signals)
    elif item.unexpected:
        item.action = "check_manually"
    return item


def choose_action(signals):
    """Одно действие на сочетание сигналов: два отдельных совета могут спорить друг с другом."""
    ads_problem = "ad_share" in signals or "ads_no_sales" in signals
    if "out_of_stock" in signals:
        return "reorder_stop_ads"
    if "low_stock" in signals:
        if ads_problem:
            return "reorder_cut_ads"
        return "check_then_reorder" if "sales_drop" in signals else "reorder"
    if "ads_no_sales" in signals:
        return "stop_ads"
    if "ad_share" in signals:
        return "check_card_cut_ads" if "sales_drop" in signals else "cut_ads"
    return "check_card"


def find_unexpected(days):
    """Факты, причину которых таблица не объясняет. Только они уходят в LLM."""
    last, before = days[-1], days[:-1]
    found = []
    if last.comment:
        found.append("есть комментарий менеджера")
    if not before:
        return found

    usual = average(d.orders for d in before)
    grown = last.orders - usual
    if grown >= SPIKE_ORDERS and grown >= usual * SPIKE_SHARE:
        found.append(f"заказы резко выросли: {number(usual)} → {number(last.orders)}")

    orders_before = sum(d.orders for d in before)
    if orders_before and last.orders:
        old_price = sum(d.revenue for d in before) / orders_before
        new_price = last.revenue / last.orders
        if old_price and abs(new_price / old_price - 1) >= PRICE_CHANGE_SHARE:
            found.append(f"средняя цена изменилась: {number(old_price)} → {number(new_price)} ₽")

    # Рост остатка это поставка, она ожидаема. Странно, когда товар исчез без заказов.
    vanished = before[-1].stock - last.orders - last.stock
    if vanished >= STOCK_LOSS_UNITS:
        found.append(f"с остатка ушло на {number(vanished)} шт. больше, чем было заказов")
    return found


def average(values):
    values = list(values)
    return sum(values) / len(values) if values else 0
