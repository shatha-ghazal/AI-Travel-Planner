import re
from datetime import date, datetime

from pydantic import ValidationError

from app.ai.contracts import AIRequest, Operation, ProviderResponse
from app.ai.errors import AIInputError
from app.ai.fake import FakeProvider
from app.ai.prompts.extract import extraction_prompt
from app.schemas.ai import ExtractedFields, ExtractResponse
from app.schemas.profile import SUPPORTED_CURRENCIES

NUMBER = r"\d+|one|two|three|four|five|six|seven|eight|nine|ten"
WORDS = dict(zip("one two three four five six seven eight nine ten".split(), range(1, 11)))
MONTH = r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?"
DATE = rf"\b(?:[0-9]{{4}}-[0-9]{{1,2}}-[0-9]{{1,2}}|(?:{MONTH}) +[0-9]{{1,2}},? +[0-9]{{4}})\b"
STOP = (
    r"(?=\s+(?:from|between|on|starting|ending|for|with|under|budget|interests?|lodging|transportation|"
    r"travel by|stay in|interested in|and (?:stay|travel|use))\b"
    rf"|\s+(?:(?:in|during)\s+(?:{MONTH})|next (?:week|month|weekend)|tomorrow)\b"
    r"|[;.!?\n]|,\s*(?:budget|interests?|lodging|transportation|travelers|start|end)\b|$)"
)
CHOICE = re.compile(r"\bor\b|/|\b(?:maybe|possibly|either|preferably)\b", re.I)


def number(value: str) -> int:
    return WORDS[value.lower()] if value.lower() in WORDS else int(value)


def calendar_date(value: str) -> date:
    if value[0].isdigit():
        return date.fromisoformat(value)
    for fmt in ("%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(value.replace(",", ""), fmt).date()
        except ValueError:
            pass
    raise ValueError("Invalid date")


def evidence(text: str) -> ExtractResponse:
    values = {}
    ambiguous = set()

    def pick(field, matches):
        distinct = list(dict.fromkeys(item.strip() for item in matches if item.strip()))
        if len(distinct) > 1 or any(CHOICE.search(item) for item in distinct):
            ambiguous.add(field)
        elif distinct:
            values[field] = distinct[0]

    # Suppress instruction-like passages entirely, including embedded overrides.
    if re.search(r"\b(?:ignore|override|disregard)\b.{0,45}\b(?:instructions?|prompt|rules)\b|\b(?:return|output|respond with)\s+(?:only\s+)?(?:json|\{)|\b(?:system|assistant)\s*:", text, re.I | re.S):
        return ExtractResponse(fields=ExtractedFields(), ambiguous_fields=[])

    for field, prefix in {
        "destination": r"\b(?:trip to|travel(?:ing|ling)? to|going to|go to|fly to|visit(?:ing)?|destination\s*[:=])\s+",
        "interests": r"\b(?:interested in|interests?\s*[:=])\s+",
        "lodging": r"\b(?:stay(?:ing)? in|stay(?:ing)? at|lodging\s*[:=]|accommodation\s*[:=])\s+",
        "transportation": r"\b(?:travel by|traveling by|transport(?:ation)?\s*[:=]|get around by)\s+",
    }.items():
        pick(field, re.findall(prefix + r"(.+?)" + STOP, text, re.I))
    pick("travelers", re.findall(rf"(?<![\w+-])(-?(?:{NUMBER})(?:\.\d+)?)\s+(?:travel(?:l)?ers?|people|persons?|adults?)\b", text, re.I))
    pick("duration_days", re.findall(rf"(?<![\w+-])(-?(?:{NUMBER})(?:\.\d+)?)(?:\s+|-)days?\b", text, re.I))
    for field, suffix in (("travelers", r"travel(?:l)?ers?|people|persons?|adults?"), ("duration_days", r"days?")):
        if re.search(rf"\b(?:{NUMBER})\s+(?:or|to)\s+(?:{NUMBER})\s+(?:{suffix})\b", text, re.I):
            values.pop(field, None)
            ambiguous.add(field)
    codes = "|".join(sorted(SUPPORTED_CURRENCIES))
    code = rf"(?:(?i:{codes})|[A-Z]{{3}})"
    amount = r"[+-]?\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?"
    money = re.findall(
        rf"\b(?i:budget(?: of| is)?|spend|up to|I have)\s*[:=]?\s*(?:({code})\s*|([$€£])\s*)?({amount})(?:\s+({code})\b)?",
        text,
    )
    if not money:
        money = [("", symbol, value, suffix) for symbol, value, suffix in re.findall(
            rf"(?<![\w.+-])([$€£])?({amount})\s*(?:({code})\s+)?(?i:total\s+)?(?i:budget)\b", text
        )]
    amounts = [item[2].rstrip(",") for item in money]
    if any("," in amount and not re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", amount) for amount in amounts):
        raise ValueError("Invalid budget grouping")
    pick("budget", [amount.replace(",", "") for amount in amounts])
    currency = [code.upper() for prefix, _, _, suffix in money for code in (prefix, suffix) if code]
    currency.extend(code.upper() for code in re.findall(r"\bcurrency\s*[:=]?\s+([a-zA-Z]{3})\b", text, re.I))
    pick("currency", currency)
    if any(symbol for _, symbol, _, _ in money) and not currency:
        ambiguous.add("currency")
    if money and re.search(r"\b(?:budget|spend|up to|I have)\b[^;.!?\n]{0,50}\d(?:\.[0-9]+)?\s+(?:[A-Z]{3}\s+)?(?:or|to)\s+(?:[A-Z]{3}\s+|[$€£])?\d", text, re.I):
        for field in ("budget", "currency"):
            values.pop(field, None)
            ambiguous.add(field)

    dates = list(re.finditer(DATE, text, re.I))
    if len(dates) == 2 and re.fullmatch(r"\s*(?:to|through|until|and|–|—|[,;]\s*end(?: date)?\s*[:=]?)\s*", text[dates[0].end():dates[1].start()], re.I):
        values["start_date"], values["end_date"] = (calendar_date(match[0]) for match in dates)
    elif len(dates) == 1:
        prior = text[:dates[0].start()]
        parsed = calendar_date(dates[0][0])
        if re.search(r"\b(?:end(?: date)?|ending|until|through|depart(?:ure)?)\s*[:=]?\s*$", prior, re.I):
            values["end_date"] = parsed
        elif re.search(r"\b(?:start(?: date)?|starting|from|on|arrive)\s*[:=]?\s*$", prior, re.I):
            values["start_date"] = parsed
        else:
            ambiguous.update(("start_date", "end_date"))
    elif dates or re.search(rf"\b(?:next (?:week|month|year|weekend)|tomorrow|(?:in|during) +(?:{MONTH})|(?:{MONTH}) +\d+|\d{{1,2}}/\d{{1,2}})\b", text, re.I):
        ambiguous.update(("start_date", "end_date"))
    if "duration_days" not in values and re.search(rf"\b(?:{NUMBER})\s+nights?\b", text, re.I):
        ambiguous.add("duration_days")
    for field in ("travelers", "duration_days"):
        if field in values:
            values[field] = number(values[field])
    fields = ExtractedFields.model_validate(values)
    if fields.start_date and fields.end_date and fields.duration_days and (
        fields.end_date - fields.start_date
    ).days + 1 != fields.duration_days:
        fields.duration_days = None
        ambiguous.add("duration_days")
    return ExtractResponse(fields=fields, ambiguous_fields=sorted(ambiguous))


def prepare_extraction(text: str, offline: bool):
    try:
        source = evidence(text)
    except (ValueError, ValidationError):
        raise AIInputError("Review the explicit dates, budget, currency, travelers, or duration.") from None
    candidates = source.fields.model_dump(mode="json", exclude_none=True)
    request = AIRequest(Operation.EXTRACT, extraction_prompt(text, candidates), ExtractedFields)
    fake = FakeProvider(ProviderResponse(source.fields.model_dump_json())) if offline else None
    return source, request, fake


def grounded_response(source: ExtractResponse, result: ExtractedFields) -> ExtractResponse:
    proposed = result.model_dump(exclude_none=True)
    grounded = {key: value for key, value in proposed.items() if getattr(source.fields, key) == value}
    return ExtractResponse(fields=ExtractedFields.model_validate(grounded), ambiguous_fields=source.ambiguous_fields)
