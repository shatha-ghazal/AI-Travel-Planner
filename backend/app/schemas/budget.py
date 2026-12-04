from datetime import date
from decimal import Decimal

from pydantic import BaseModel


class ExpenseTotals(BaseModel):
    accommodation: Decimal
    food: Decimal
    transport: Decimal
    activity: Decimal
    other: Decimal


class DailyBudget(BaseModel):
    date: date
    categories: ExpenseTotals
    unconverted_admissions: int = 0
    total_estimated_expenses: Decimal


class BudgetTotals(BaseModel):
    currency: str
    budget: Decimal
    categories: ExpenseTotals
    unconverted_admissions: int = 0
    total_estimated_expenses: Decimal
    average_daily_expenses: Decimal
    remaining_budget: Decimal | None
    day_count: int


class TripBudget(BudgetTotals):
    daily_estimates: list[DailyBudget]


class CurrencyBudget(BudgetTotals):
    trip_count: int
