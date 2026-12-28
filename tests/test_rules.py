import tempfile
import unittest
from pathlib import Path

import rules


def product(orders, revenue=None, ads=None, stock=None, comment=""):
    """Товар за несколько дней. По умолчанию здоровый: цена 1000, реклама 5%, остатка много."""
    count = len(orders)
    revenue = revenue or [o * 1000 for o in orders]
    ads = ads or [r * 0.05 for r in revenue]
    if stock is None:
        stock, left = [], 5000
        for o in orders:
            left -= o
            stock.append(left)
    return [
        rules.Day(
            date=f"2026-10-0{i + 1}", sku="TEST-01", name="Товар",
            orders=orders[i], revenue=revenue[i], ads=ads[i], stock=stock[i],
            comment=comment if i == count - 1 else "",
        )
        for i in range(count)
    ]


class Signals(unittest.TestCase):
    def signals(self, days):
        return rules.analyze(days).signals

    def test_healthy_product_has_no_signals(self):
        self.assertEqual(self.signals(product([40, 42, 41])), [])

    def test_ad_share_above_limit(self):
        days = product([20, 20, 20], ads=[4000, 4000, 4000])
        self.assertEqual(self.signals(days), ["ad_share"])

    def test_ad_share_exactly_at_limit_is_fine(self):
        days = product([20, 20, 20], ads=[3000, 3000, 3000])
        self.assertEqual(self.signals(days), [])

    def test_ad_share_uses_totals_not_one_bad_day(self):
        days = product([20, 20, 20], ads=[1000, 1000, 4000])
        self.assertEqual(self.signals(days), [])

    def test_ads_without_revenue_is_separate_signal(self):
        days = product([0, 0, 0], ads=[800, 800, 800])
        self.assertEqual(self.signals(days), ["ads_no_sales"])

    def test_one_day_is_not_enough_to_judge_ads(self):
        cases = {
            "в таблице один день": product([20], ads=[8000]),
            "реклама шла один день из трёх": product([20, 20, 20], ads=[0, 0, 12000]),
            "один день без заказов": product([0], ads=[800]),
        }
        for name, days in cases.items():
            with self.subTest(name):
                item = rules.analyze(days)
                self.assertEqual(item.signals, [])
                self.assertIn("реклама", item.watch)  # не сигнал, но и не пропал

    def test_two_days_are_enough_to_judge_ads(self):
        self.assertEqual(self.signals(product([20, 20], ads=[4000, 4000])), ["ad_share"])
        self.assertEqual(self.signals(product([0, 0], ads=[800, 800])), ["ads_no_sales"])

    def test_watched_ads_do_not_hide_watched_stock(self):
        item = rules.analyze(product([10, 10, 10], ads=[0, 0, 9000], stock=[100, 90, 80]))
        self.assertIn("остатка", item.watch)
        self.assertIn("реклама", item.watch)

    def test_low_stock(self):
        days = product([10, 10, 10], stock=[60, 50, 40])
        self.assertEqual(self.signals(days), ["low_stock"])

    def test_stock_for_exactly_seven_days_is_only_watched(self):
        item = rules.analyze(product([10, 10, 10], stock=[90, 80, 70]))
        self.assertEqual(item.signals, [])
        self.assertIn("7,0", item.watch)

    def test_real_sales_drop(self):
        self.assertEqual(self.signals(product([41, 43, 25])), ["sales_drop"])

    def test_small_numbers_are_noise(self):
        self.assertEqual(self.signals(product([3, 3, 1])), [])

    def test_drop_of_six_orders_is_noise(self):
        self.assertEqual(self.signals(product([18, 18, 12])), [])

    def test_out_of_stock_explains_the_drop(self):
        days = product([25, 24, 6], stock=[30, 6, 0])
        self.assertEqual(self.signals(days), ["out_of_stock"])

    def test_several_signals_together(self):
        days = product([18, 18, 18], ads=[4000, 4000, 4000], stock=[76, 58, 40])
        self.assertEqual(self.signals(days), ["low_stock", "ad_share"])


class Actions(unittest.TestCase):
    def action(self, days):
        return rules.analyze(days).action

    def test_low_stock_and_expensive_ads_give_one_joint_action(self):
        days = product([18, 18, 18], ads=[4000, 4000, 4000], stock=[76, 58, 40])
        self.assertEqual(self.action(days), "reorder_cut_ads")

    def test_out_of_stock_with_running_ads(self):
        days = product([25, 24, 6], stock=[30, 6, 0])
        self.assertEqual(self.action(days), "reorder_stop_ads")

    def test_every_combination_of_signals_has_an_action(self):
        for stock in (None, "low_stock", "out_of_stock"):
            for ads in (None, "ad_share", "ads_no_sales"):
                for drop in (None, "sales_drop"):
                    signals = [s for s in (stock, ads, drop) if s]
                    if signals:
                        with self.subTest(signals=signals):
                            self.assertIn(rules.choose_action(signals), rules.ACTIONS)


class Unexpected(unittest.TestCase):
    def unexpected(self, days):
        return rules.analyze(days).unexpected

    def test_ordinary_signals_are_not_unexpected(self):
        for days in (
            product([40, 42, 41]),
            product([20, 20, 20], ads=[4000, 4000, 4000]),
            product([41, 43, 25]),
            product([25, 24, 6], stock=[30, 6, 0]),
        ):
            self.assertEqual(self.unexpected(days), [])

    def test_manager_comment(self):
        days = product([18, 18, 18], comment="поставка едет")
        self.assertEqual(len(self.unexpected(days)), 1)

    def test_average_price_changed(self):
        days = product([20, 20, 22], revenue=[20000, 20000, 12000])
        self.assertEqual(len(self.unexpected(days)), 1)
        self.assertIn("цена", self.unexpected(days)[0])

    def test_sales_spike(self):
        self.assertIn("выросли", self.unexpected(product([22, 24, 58]))[0])

    def test_small_spike_is_noise(self):
        self.assertEqual(self.unexpected(product([2, 2, 6])), [])

    def test_stock_disappeared_without_orders(self):
        days = product([10, 11, 10], stock=[260, 249, 139])
        self.assertIn("100", self.unexpected(days)[0])

    def test_delivery_is_not_unexpected(self):
        days = product([10, 10, 10], stock=[100, 90, 580])
        self.assertEqual(self.unexpected(days), [])


class MoneyAtRisk(unittest.TestCase):
    def test_empty_stock_risks_a_week_of_revenue(self):
        item = rules.analyze(product([10, 10, 2], stock=[12, 2, 0]))
        self.assertEqual(item.at_risk, 70000)

    def test_expensive_ads_risk_only_the_excess(self):
        item = rules.analyze(product([20, 20, 20], ads=[4000, 4000, 4000]))
        self.assertAlmostEqual(item.at_risk, 7000)

    def test_healthy_product_risks_nothing(self):
        self.assertEqual(rules.analyze(product([40, 42, 41])).at_risk, 0)


class Loading(unittest.TestCase):
    HEADER = "date,sku,name,orders,revenue,ads,stock,comment\n"

    def load(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sales.csv"
            path.write_text(text, encoding="utf-8")
            return rules.load(path)

    def test_rows_are_grouped_and_sorted_by_date(self):
        products, errors = self.load(
            self.HEADER + "2026-10-02,A,Товар,2,200,10,50,\n2026-10-01,A,Товар,1,100,10,52,\n"
        )
        self.assertEqual([d.orders for d in products["A"]], [1, 2])
        self.assertEqual(errors, [])

    def test_product_with_empty_cell_is_reported_and_skipped(self):
        products, errors = self.load(
            self.HEADER + "2026-10-01,A,Товар,1,100,10,,\n2026-10-01,B,Другой,1,100,10,5,\n"
        )
        self.assertEqual(list(products), ["B"])
        self.assertEqual(len(errors), 1)
        self.assertIn("строка 2", errors[0])
        self.assertIn("остаток", errors[0])

    def test_negative_number_is_an_error(self):
        products, errors = self.load(self.HEADER + "2026-10-01,A,Товар,-1,100,10,5,\n")
        self.assertEqual((products, len(errors)), ({}, 1))

    def test_numbers_with_spaces_and_decimal_comma(self):
        products, _ = self.load(self.HEADER + '2026-10-01,A,Товар,1,31 500,"10,5",5,\n')
        self.assertEqual((products["A"][0].revenue, products["A"][0].ads), (31500, 10.5))

    def test_duplicate_row_is_an_error(self):
        row = "2026-10-01,A,Товар,1,100,10,5,\n"
        products, errors = self.load(self.HEADER + row + row)
        self.assertEqual(products, {})
        self.assertIn("повтор", errors[0])

    def test_missing_column_stops_with_clear_message(self):
        with self.assertRaisesRegex(ValueError, "stock"):
            self.load("date,sku,name,orders,revenue,ads,comment\n")

    def test_product_missing_on_last_date_is_reported(self):
        products, errors = self.load(
            self.HEADER + "2026-10-01,A,Товар,1,100,10,5,\n2026-10-02,B,Другой,1,100,10,5,\n"
        )
        self.assertEqual(list(products), ["B"])
        self.assertIn("2026-10-02", errors[0])


if __name__ == "__main__":
    unittest.main()
