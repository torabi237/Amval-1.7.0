"""اعداد مرجع محاسبه استهلاک؛ تغییر ناخواسته منطق باید این آزمون‌ها را بشکند."""
import unittest

from core.depreciation import Asset, CostEntry, METHOD_DB, calculate, round_rial


class CalculationGoldenTests(unittest.TestCase):
    def test_purchase_on_15th_counts_the_same_month(self):
        asset = Asset("A1", "دارایی", "1405/02/15", "1405/02/15", 120000, useful_life=5)
        result = calculate(asset, 1405)
        self.assertEqual(result.months_active, 11)
        self.assertEqual(result.depreciation, 22000)
        self.assertEqual(result.book_value_end, 98000)

    def test_purchase_on_16th_starts_next_month(self):
        asset = Asset("A1", "دارایی", "1405/02/16", "1405/02/16", 120000, useful_life=5)
        result = calculate(asset, 1405)
        self.assertEqual(result.months_active, 10)
        self.assertEqual(result.depreciation, 20000)

    def test_declining_balance_writes_off_remaining_under_ten_percent(self):
        asset = Asset("A1", "دارایی", "1404/01/01", "1404/01/01", 100000,
                      prior_depreciation=88000, method=METHOD_DB, rate=20)
        result = calculate(asset, 1405)
        self.assertEqual(result.depreciation, 12000)
        self.assertEqual(result.book_value_end, 0)
        self.assertIn("قاعده ۱۰ درصد", result.note)

    def test_straight_line_stops_at_salvage(self):
        asset = Asset("A1", "دارایی", "1404/01/01", "1404/01/01", 100000,
                      salvage=10000, useful_life=5)
        result = calculate(asset, 1405)
        self.assertEqual(result.depreciation, 18000)
        self.assertEqual(result.book_value_end, 82000)

    def test_each_cost_layer_depreciates_independently(self):
        asset = Asset("A1", "ساختمان", "1402/01/01", "1402/01/01", 120000,
                      prior_depreciation=24000, useful_life=5, asset_group="building",
                      cost_entries=[CostEntry("C1", "تکمیل", "1405/06/16", 60000, useful_life=5)])
        result = calculate(asset, 1405)
        self.assertEqual(result.cost_total, 180000)
        self.assertEqual(result.accumulated_start, 24000)
        self.assertEqual(result.depreciation, 30000)  # 24000 پایه + 6000 لایه شش‌ماهه
        self.assertEqual(result.accumulated_end, 54000)
        self.assertEqual(result.book_value_end, 126000)

    def test_monthly_amount_is_rounded_half_up_to_rial(self):
        asset = Asset("A1", "دارایی", "1405/01/01", "1405/01/01", 100000, useful_life=3)
        result = calculate(asset, 1405)
        self.assertEqual(result.depreciation, 33333)
        self.assertEqual(round_rial(2.5), 3)
        self.assertEqual(round_rial(2.4999), 2)

    def test_last_year_never_depreciates_below_zero(self):
        asset = Asset("A1", "دارایی", "1404/01/01", "1404/01/01", 1000,
                      prior_depreciation=999, useful_life=5)
        result = calculate(asset, 1405)
        self.assertEqual(result.depreciation, 1)
        self.assertEqual(result.book_value_end, 0)

    def test_non_depreciable_asset_has_no_expense(self):
        asset = Asset("A1", "زمین", "1404/01/01", "1404/01/01", 500000, asset_group="land")
        result = calculate(asset, 1405)
        self.assertEqual(result.depreciation, 0)
        self.assertEqual(result.book_value_end, 500000)
        self.assertIn("غیرمشمول", result.note)


if __name__ == "__main__":
    unittest.main()
