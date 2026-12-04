export const expenseLabels = {
  accommodation: 'Accommodation',
  food: 'Food',
  transport: 'Transportation',
  activity: 'Activities',
  other: 'Other expenses',
} as const

export type ExpenseCategory = keyof typeof expenseLabels
export type Expenses = Record<ExpenseCategory, string>
export const expenseCategories = Object.keys(expenseLabels) as ExpenseCategory[]
export const decimalAmountPattern = /^[0-9]{1,10}(\.[0-9]{1,2})?$/

export interface BudgetTotals {
  currency: string
  budget: string
  categories: Expenses
  total_estimated_expenses: string
  average_daily_expenses: string
  remaining_budget: string | null
  day_count: number
  unconverted_admissions: number
}

export interface TripBudget extends BudgetTotals {
  daily_estimates: { date: string; categories: Expenses; total_estimated_expenses: string; unconverted_admissions: number }[]
}

export interface CurrencyBudget extends BudgetTotals {
  trip_count: number
}
