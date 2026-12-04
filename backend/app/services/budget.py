from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

from app.schemas.budget import BudgetTotals, CurrencyBudget, DailyBudget, ExpenseTotals, TripBudget
from app.services.admission import converted_amount

if TYPE_CHECKING:
    from app.schemas.trip import Itinerary, ItineraryDay

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def sum_categories(expenses: Iterable[ExpenseTotals]) -> ExpenseTotals:
    totals = dict.fromkeys(ExpenseTotals.model_fields, ZERO)
    for entry in expenses:
        for category, value in entry:
            totals[category] += value
    return ExpenseTotals(**totals)


def total_expenses(categories: ExpenseTotals) -> Decimal:
    return sum((value for _, value in categories), ZERO)


def summarize(currency: str, budget: Decimal, categories: ExpenseTotals, day_count: int,
              unconverted_admissions: int = 0) -> BudgetTotals:
    total = total_expenses(categories)
    average = (total / day_count).quantize(CENT, rounding=ROUND_HALF_UP) if day_count else ZERO
    return BudgetTotals(
        currency=currency, budget=budget, categories=categories, total_estimated_expenses=total,
        average_daily_expenses=average, remaining_budget=None if unconverted_admissions else budget - total, day_count=day_count,
        unconverted_admissions=unconverted_admissions,
    )


def fixed_admission_minimum(day: "ItineraryDay", currency: str, travelers: int) -> tuple[Decimal, int]:
    charges: dict[str, Decimal | None] = {}
    for activity in day.morning + day.afternoon + day.evening:
        if activity.category != "attraction" or activity.attraction is None:
            continue
        admission = activity.attraction.admission
        rate = admission.budget_rate
        if (admission.status != "fixed" or not admission.source_url or not admission.original_amount):
            continue
        if admission.original_currency == currency:
            charges[admission.source_url] = admission.original_amount * travelers
        elif rate is not None and rate.currency == currency:
            charges[admission.source_url] = converted_amount(admission.original_amount, rate.rate, travelers)
        else:
            charges.setdefault(admission.source_url, None)
    return sum((value for value in charges.values() if value is not None), ZERO), sum(
        value is None for value in charges.values()
    )


def calculate_budget(currency: str, budget: Decimal, itinerary: "Itinerary", travelers: int = 1) -> TripBudget:
    # Trip validation guarantees one itinerary entry per inclusive travel date.
    daily = []
    for day in itinerary.days:
        values = day.expenses.model_dump()
        # Estimates can already include admission. Use the known minimum without adding it twice.
        minimum, unconverted = fixed_admission_minimum(day, currency, travelers)
        values["activity"] = max(values["activity"], minimum)
        categories = ExpenseTotals(**values)
        daily.append(DailyBudget(date=day.date, categories=categories,
                                 total_estimated_expenses=total_expenses(categories), unconverted_admissions=unconverted))
    totals = summarize(currency, budget, sum_categories(day.categories for day in daily), len(daily),
                       sum(day.unconverted_admissions for day in daily))
    return TripBudget(**totals.model_dump(), daily_estimates=daily)


def group_by_currency(trips: Iterable[BudgetTotals]) -> list[CurrencyBudget]:
    grouped: dict[str, list[BudgetTotals]] = {}
    for trip in trips:
        grouped.setdefault(trip.currency, []).append(trip)
    return [
        CurrencyBudget(
            **summarize(
                currency, sum((trip.budget for trip in group), ZERO),
                sum_categories(trip.categories for trip in group), sum(trip.day_count for trip in group),
                sum(trip.unconverted_admissions for trip in group),
            ).model_dump(),
            trip_count=len(group),
        )
        for currency, group in sorted(grouped.items())
    ]
