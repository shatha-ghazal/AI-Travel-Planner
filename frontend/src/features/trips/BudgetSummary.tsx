import { expenseCategories, expenseLabels, type BudgetTotals, type TripBudget } from './budgetTypes'

function cents(amount: string) {
  const [whole, fraction = ''] = amount.split('.')
  return BigInt(whole + fraction.padEnd(2, '0'))
}

function chartWidth(amount: string, total: string) {
  const denominator = cents(total)
  const numerator = cents(amount)
  if (denominator === 0n || numerator === 0n) return '0%'
  const basisPoints = numerator * 10000n / denominator
  return `${Number(basisPoints || 1n) / 100}%`
}

export function BudgetSummary({ totals, daily, title }: {
  totals: BudgetTotals
  daily?: TripBudget['daily_estimates']
  title: string
}) {
  const money = (amount: string) => `${totals.currency} ${amount}`
  const incomplete = totals.unconverted_admissions > 0
  const overspent = cents(totals.total_estimated_expenses) > cents(totals.budget)
  return (
    <section className="trip-card budget-summary">
      <h2>{title}</h2>
      <p className="budget-caption">Expense estimates in {totals.currency}</p>
      {incomplete && <p>Currency conversion is unavailable for some known admission charges.
        Expense estimates are incomplete and the final remaining budget is unavailable.</p>}
      <dl className="budget-metrics">
        <div><dt>Budget</dt><dd>{money(totals.budget)}</dd></div>
        <div><dt>{incomplete ? 'Partial estimated expenses' : 'Total estimated expenses'}</dt><dd>{money(totals.total_estimated_expenses)}</dd></div>
        <div><dt>{incomplete ? 'Partial average daily expenses' : 'Average daily expenses'}</dt><dd>{money(totals.average_daily_expenses)}</dd></div>
        <div className={overspent ? 'budget-over' : undefined}><dt>Remaining budget</dt>
          <dd>{totals.remaining_budget == null ? 'Unavailable' : money(totals.remaining_budget)}{overspent && <span>Over budget</span>}</dd></div>
      </dl>
      <table className="budget-table">
        <caption>Estimated expense breakdown</caption>
        <thead><tr><th scope="col">Category</th><th scope="col">Estimate</th></tr></thead>
        <tbody>
          {expenseCategories.map(category => (
            <tr key={category}>
              <th scope="row">{expenseLabels[category]}</th>
              <td>
                {money(totals.categories[category])}
                <div aria-hidden="true" className="budget-track">
                  <span className="budget-bar" style={{ width: chartWidth(totals.categories[category], totals.total_estimated_expenses) }} />
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {daily && <table className="budget-table">
        <caption>Daily estimated expenses · {totals.day_count} {totals.day_count === 1 ? 'day' : 'days'}</caption>
        <thead><tr><th scope="col">Date</th><th scope="col">Estimate</th></tr></thead>
        <tbody>{daily.map(day => (
          <tr key={day.date}>
            <th scope="row"><time dateTime={day.date}>{day.date}</time></th>
            <td>{money(day.total_estimated_expenses)}{day.unconverted_admissions > 0 && ' (partial)'}</td>
          </tr>
        ))}</tbody>
      </table>}
    </section>
  )
}
