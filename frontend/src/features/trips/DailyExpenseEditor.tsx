import { decimalAmountPattern, expenseCategories, expenseLabels, type ExpenseCategory, type Expenses } from './budgetTypes'
import type { ItineraryDay } from './tripApi'

export type ExpenseDraft = Record<string, Partial<Expenses>>

export function DailyExpenseEditor({ days, currency, changes, showErrors, disabled, onChange }: {
  days: ItineraryDay[]
  currency: string
  changes: ExpenseDraft
  showErrors: boolean
  disabled?: boolean
  onChange: (date: string, category: ExpenseCategory, amount: string) => void
}) {
  return (
    <fieldset className="expense-editor" disabled={disabled}>
      <legend>Daily expense estimates</legend>
      <p id="expense-help">Enter amounts in {currency} with up to two decimal places. These are estimates.</p>
      {days.map((day, index) => (
        <details key={day.date} open={index === 0} className="trip-card expense-day">
          <summary>Expenses for <time dateTime={day.date}>{day.date}</time></summary>
          <div className="trip-form-grid">
            {expenseCategories.map(category => {
              const id = `expense-${day.date}-${category}`
              const value = changes[day.date]?.[category] ?? day.expenses?.[category] ?? '0.00'
              const invalid = showErrors && !decimalAmountPattern.test(value)
              return (
                <div className="form-field" key={category}>
                  <label htmlFor={id}>{expenseLabels[category]}</label>
                  <input type="text" inputMode="decimal" id={id} value={value} aria-invalid={invalid}
                    aria-describedby={invalid ? `${id}-error` : 'expense-help'}
                    onChange={event => onChange(day.date, category, event.target.value)} />
                  {invalid && <span id={`${id}-error`} className="trip-field-error">Enter a nonnegative amount with up to two decimal places.</span>}
                </div>
              )
            })}
          </div>
        </details>
      ))}
    </fieldset>
  )
}
