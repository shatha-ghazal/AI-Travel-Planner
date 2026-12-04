from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
import re
from typing import Callable

from app.schemas.attractions import Admission, ExchangeRate

MAX_RATE_AGE = timedelta(days=7)
CENT = Decimal("0.01")
VERIFIED = date(2026, 11, 28)
# Independently reviewed official sources. There is no universal official admission feed.
CATALOG = {
    ("athens", "acropolis museum"): {
        "status": "fixed", "original_amount": Decimal("20.00"), "original_currency": "EUR",
        "source_url": "https://www.theacropolismuseum.gr/en/plan-your-visit",
        "category": "General adult admission",
        "conditions": "Museum admission only. Separate entry applies to the Acropolis archaeological site.",
    },
    ("washington dc", "national museum of natural history"): {
        "status": "free", "original_amount": Decimal("0.00"), "original_currency": "USD",
        "source_url": "https://naturalhistory.si.edu/visit",
        "category": "General admission", "conditions": "Tickets are not required.",
    },
}


def normalized(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", value.casefold()))


def catalog_key(destination: str, title: str) -> tuple[str, str]:
    city = normalized(destination.split(",", 1)[0])
    full = normalized(destination)
    if full in {"washington dc", "washington d c", "washington district of columbia",
                "washington dc usa", "washington d c usa"}:
        city = "washington dc"
    name = normalized(title)
    if name == "smithsonian national museum of natural history":
        name = "national museum of natural history"
    return city, name


def official_admission(destination: str, title: str, today: date) -> Admission:
    record = CATALOG.get(catalog_key(destination, title))
    if record is None:
        return Admission(status="unknown")
    # A contradictory explicit location qualifier must not inherit a catalog entry.
    qualifier = normalized(destination.partition(",")[2])
    city = catalog_key(destination, title)[0]
    allowed = {"athens": {"", "greece"}, "washington dc": {
        "", "dc", "d c", "district of columbia", "usa", "us", "united states", "dc usa", "d c usa",
    }}
    if qualifier not in allowed.get(city, {""}):
        return Admission(status="unknown")
    if not VERIFIED <= today <= VERIFIED + timedelta(days=90):
        return Admission(status="unknown", source_url=record["source_url"])
    return Admission(**record, verified_on=VERIFIED)


def utc_date() -> date:
    return datetime.now(UTC).date()


def converted_amount(amount: Decimal, rate: Decimal, travelers: int = 1) -> Decimal:
    return (amount * rate * travelers).quantize(CENT, rounding=ROUND_HALF_UP)


def reference_rates(payload: object, base: str, currencies: set[str], today: date) -> dict[str, ExchangeRate]:
    if not isinstance(payload, list):
        return {}
    rates = {}
    for row in payload:
        if not isinstance(row, dict) or row.get("base") != base:
            continue
        currency = row.get("quote")
        if not isinstance(currency, str) or currency not in currencies:
            continue
        try:
            rate = Decimal(str(row["rate"]))
            as_of = date.fromisoformat(row["date"])
            if not today - MAX_RATE_AGE <= as_of <= today:
                continue
            rates[currency] = ExchangeRate(currency=currency, rate=rate, source="ECB via Frankfurter",
                                           rate_date=as_of, converted_on=today)
        except (TypeError, KeyError, InvalidOperation, ValueError):
            continue
    return rates


def convert_admission(
    admission: Admission, currency: str, travelers: int, today: date,
    lookup: Callable[[str, set[str]], dict[str, ExchangeRate]],
) -> Admission:
    amount, base = admission.original_amount, admission.original_currency
    if admission.status not in {"fixed", "free", "starting"} or base is None or amount is None:
        return admission
    if admission.status == "free":
        return admission.model_copy(update={"usd_per_person": Decimal("0.00"), "usd_group_total": Decimal("0.00"),
                                            "group_travelers": travelers})
    currencies = {"USD", currency} - {base}
    rates = lookup(base, currencies) if currencies else {}
    rates[base] = ExchangeRate(currency=base, rate=Decimal(1), source="Same currency", converted_on=today)
    usd, budget_rate = rates.get("USD"), rates.get(currency)
    return admission.model_copy(update={
        "usd_rate": usd, "budget_rate": budget_rate,
        "usd_per_person": converted_amount(amount, usd.rate) if usd else None,
        "usd_group_total": converted_amount(amount, usd.rate, travelers) if usd else None,
        "group_travelers": travelers,
    })
