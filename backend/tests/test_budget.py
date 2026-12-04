import unittest
from decimal import Decimal

from app.schemas.trip import Itinerary
from app.services.budget import calculate_budget, group_by_currency


def itinerary(*expenses: dict) -> Itinerary:
    return Itinerary.model_validate({"version": 1, "days": [
        {"date": f"2030-01-{index:02}", "expenses": values, "morning": [], "afternoon": [], "evening": []}
        for index, values in enumerate(expenses, 1)
    ]})


class BudgetTests(unittest.TestCase):
    def test_exact_categories_daily_amounts_and_half_up_average(self):
        result = calculate_budget("AED", Decimal("1.00"), itinerary(
            {"accommodation": "0.10", "food": "0.20", "transport": "0.01", "activity": "0.02"},
            {"other": "0.02"},
        ))
        self.assertEqual(list(result.categories.model_dump().values()),
                         [Decimal("0.10"), Decimal("0.20"), Decimal("0.01"), Decimal("0.02"), Decimal("0.02")])
        self.assertEqual([day.total_estimated_expenses for day in result.daily_estimates], [Decimal("0.33"), Decimal("0.02")])
        self.assertEqual(result.total_estimated_expenses, Decimal("0.35"))
        self.assertEqual(result.average_daily_expenses, Decimal("0.18"))
        self.assertEqual(result.remaining_budget, Decimal("0.65"))
        self.assertEqual(result.day_count, 2)
        self.assertEqual(result.model_dump(mode="json")["total_estimated_expenses"], "0.35")

    def test_zero_exact_and_over_budget_on_one_inclusive_day(self):
        for budget, cost, remaining in (("0.00", "0.00", "0.00"), ("1.00", "1.00", "0.00"), ("0.00", "0.25", "-0.25")):
            with self.subTest(budget=budget, expense=cost):
                result = calculate_budget("USD", Decimal(budget), itinerary({"food": cost}))
                self.assertEqual(result.day_count, 1)
                self.assertEqual(result.average_daily_expenses, Decimal(cost))
                self.assertEqual(result.remaining_budget, Decimal(remaining))

    def test_currency_groups_and_weighted_averages(self):
        usd = calculate_budget("USD", Decimal("10.00"), itinerary({"food": "1.00"}))
        usd_two = calculate_budget("USD", Decimal("2.00"), itinerary({}, {}))
        eur = calculate_budget("EUR", Decimal("1.00"), itinerary({"transport": "1.03"}))
        first, second = group_by_currency([usd, eur, usd_two])
        self.assertEqual((first.currency, first.trip_count, first.remaining_budget), ("EUR", 1, Decimal("-0.03")))
        self.assertEqual((second.currency, second.trip_count, second.day_count), ("USD", 2, 3))
        self.assertEqual(second.budget, Decimal("12.00"))
        self.assertEqual(second.average_daily_expenses, Decimal("0.33"))
        self.assertEqual(group_by_currency([]), [])
