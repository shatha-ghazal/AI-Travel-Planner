import re
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO
from itertools import groupby
from pathlib import Path
from unicodedata import normalize
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.schemas.attractions import Admission, safe_https
from app.schemas.trip import TripDetail

FONT_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"
BODY, BOLD, JAPANESE = "TravelBody", "TravelBold", "TravelJapanese"
for font_name, filename in ((BODY, "DejaVuSans.ttf"), (BOLD, "DejaVuSans-Bold.ttf"), (JAPANESE, "ipaexg.ttf")):
    pdfmetrics.registerFont(TTFont(font_name, str(FONT_DIR / filename)))
GLYPHS = {name: pdfmetrics.getFont(name).face.charToGlyph for name in (BODY, BOLD, JAPANESE)}

NAVY, TEAL, OFF_WHITE, AMBER = map(HexColor, ("#14283F", "#0F766E", "#F7FAFC", "#F4B04F"))
GRAY = HexColor("#465669")
BODY_STYLE = ParagraphStyle("Body", fontName=BODY, fontSize=9, leading=13, textColor=NAVY, spaceAfter=3)
NOTE_STYLE = ParagraphStyle("Note", parent=BODY_STYLE, fontSize=8, leading=11, textColor=GRAY)
TITLE_STYLE = ParagraphStyle("Title", parent=BODY_STYLE, fontName=BOLD, fontSize=23, leading=28, spaceAfter=8, keepWithNext=True)
SECTION_STYLE = ParagraphStyle("Section", parent=BODY_STYLE, fontName=BOLD, fontSize=13, leading=17,
                               textColor=TEAL, spaceBefore=10, spaceAfter=4, keepWithNext=True)
PERIOD_STYLE = ParagraphStyle("Period", parent=BODY_STYLE, fontName=BOLD, spaceBefore=5, keepWithNext=True)
ACTIVITY_STYLE = ParagraphStyle("Activity", parent=BODY_STYLE, fontName=BOLD, spaceBefore=3)
ACTIVITY_DETAILS_STYLE = ParagraphStyle("Activity with details", parent=ACTIVITY_STYLE, keepWithNext=True)
TABLE_STYLE = TableStyle([
    ("BACKGROUND", (0, 0), (-1, -1), OFF_WHITE),
    ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ("LINEBELOW", (0, -1), (-1, -1), 0.6, TEAL),
    ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
])
EXPENSES = ("accommodation", "food", "transport", "activity", "other")
PERIODS = ("morning", "afternoon", "evening")


def content_disposition(trip: TripDetail) -> str:
    destination = normalize("NFC", trip.destination)
    slug = re.sub(r"[^\w]+", "-", destination).strip("-_")[:55].rstrip("-_") or "trip"
    ascii_slug = re.sub("-+", "-", normalize("NFKD", slug).encode("ascii", "ignore").decode()).strip("-_") or "trip"
    suffix = f"-{trip.start_date.isoformat()}.pdf"
    return f"attachment; filename=\"{ascii_slug}{suffix}\"; filename*=UTF-8''{quote(slug + suffix, safe='')}"


def paragraph(value: str, style: ParagraphStyle = BODY_STYLE) -> Paragraph:
    text = normalize("NFC", value.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " "))

    def font(char: str) -> str:
        if char == "\n" or GLYPHS[style.fontName].get(ord(char)):
            return style.fontName
        return JAPANESE if GLYPHS[JAPANESE].get(ord(char)) else style.fontName

    parts = []
    uses_japanese = False
    for name, chars in groupby(text, font):
        glyphs = GLYPHS[name]
        safe = escape("".join(char if char == "\n" or glyphs.get(ord(char)) else "\u25a1" for char in chars))
        safe = safe.replace("\n", "<br/>")
        if name != style.fontName:
            uses_japanese = True
            safe = f'<font name="{name}">{safe}</font>'
        parts.append(safe)
    if uses_japanese:
        style = ParagraphStyle(style.name + "Japanese", parent=style, wordWrap="CJK")
    return Paragraph("".join(parts), style)


def money(value: Decimal, currency: str) -> str:
    return f"{currency} {value:,.2f}"


def usd(value: Decimal) -> str:
    return f"${value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f} USD"


def admission_rows(admission: Admission | None, travelers: int) -> list[Paragraph]:
    if admission is None:
        return [paragraph("Admission: not verified.", NOTE_STYLE)]
    verified = admission.status != "unknown" and bool(admission.source_url and admission.verified_on)
    if not verified:
        price = "Admission: not verified."
    elif admission.status == "free":
        price = "Admission: Free \u2014 $0.00 USD per person."
    elif admission.status == "variable":
        price = "Admission: price varies (verified source)."
    else:
        prefix = "From " if admission.status == "starting" else ""
        amount = (f"{prefix}{usd(admission.usd_per_person)} per person"
                  if admission.usd_per_person is not None else "USD price unavailable")
        status = "starting price" if admission.status == "starting" else "fixed price"
        price = f"Admission: {amount} (verified {status})."
    rows = [paragraph(price, NOTE_STYLE)]
    if verified:
        group = admission.usd_group_total if admission.group_travelers == travelers else None
        if admission.status == "free":
            group = Decimal(0)
        if admission.status in ("free", "fixed", "starting") and group is not None:
            label = "Group minimum" if admission.status == "starting" else "Group entrance cost"
            rows.append(paragraph(f"{label} ({travelers}): {usd(group)}.", NOTE_STYLE))
        details = [f"Official admission checked {admission.verified_on.isoformat()}"]
        if admission.category:
            details.append(admission.category)
        if admission.original_currency:
            details.append(f"source currency {admission.original_currency}")
        if admission.usd_rate and admission.usd_rate.source == "ECB via Frankfurter":
            rate = admission.usd_rate
            details.append(f"USD conversion {rate.converted_on.isoformat()} ({rate.source}"
                           + (f", rate dated {rate.rate_date.isoformat()}" if rate.rate_date else "") + ")")
        rows.append(paragraph(" | ".join(details), NOTE_STYLE))
        if admission.conditions:
            rows.append(paragraph(admission.conditions, NOTE_STYLE))
    if admission.source_url:
        url = quoteattr(safe_https(admission.source_url))
        label = "Official admission information" if verified else "Official attraction website"
        rows.append(Paragraph(f'<link href={url} color="#0F766E"><u>{label}</u></link>', NOTE_STYLE))
    return rows


def page_chrome(canvas, document) -> None:
    width, height = A4
    canvas.setFillColor(NAVY)
    canvas.rect(0, height - 36, width, 36, fill=1, stroke=0)
    canvas.setFillColor(AMBER)
    canvas.rect(0, height - 38, width, 2, fill=1, stroke=0)
    canvas.setFillColor(OFF_WHITE)
    canvas.setFont(BOLD, 10)
    canvas.drawString(document.leftMargin, height - 22, "AI Travel Planner")
    canvas.setFillColor(GRAY)
    canvas.setFont(BODY, 8)
    canvas.drawString(document.leftMargin, 20, "Saved itinerary")
    canvas.drawRightString(width - document.rightMargin, 20, f"Page {document.page}")


def render_trip_pdf(trip: TripDetail) -> bytes:
    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, title="Saved travel itinerary", author="AI Travel Planner",
                                 leftMargin=38, rightMargin=38, topMargin=53, bottomMargin=40)
    budget = trip.budget_summary
    currency = trip.currency
    story = [
        paragraph(trip.destination, TITLE_STYLE),
        paragraph(f"{trip.start_date.isoformat()} to {trip.end_date.isoformat()} | Travelers: {trip.travelers}"),
    ]
    for label, value in (("Transportation preferences", trip.transportation), ("Lodging", trip.lodging),
                         ("Interests", trip.interests)):
        if value:
            story.append(paragraph(f"{label}: {value}", NOTE_STYLE))
    story.append(paragraph(
        "Expenses are estimates. Verify suggestions and opening hours independently. "
        "Official admission prices may change. Check the linked source before visiting.", NOTE_STYLE))
    remaining = (money(budget.remaining_budget, currency) if budget.remaining_budget is not None
                 else "Unavailable - incomplete estimate")
    story.append(KeepTogether([
        paragraph("Budget summary", SECTION_STYLE),
        Table([[
            paragraph(f"Trip budget\n{money(budget.budget, currency)}"),
            paragraph(f"Total estimated expenses\n{money(budget.total_estimated_expenses, currency)}"),
            paragraph(f"Remaining budget\n{remaining}"),
        ]], colWidths=[(document.width - 12) / 3] * 3, style=TABLE_STYLE),
    ]))
    if budget.unconverted_admissions:
        story.append(paragraph("Estimate incomplete: some known admission charges lack a trip-currency conversion.", NOTE_STYLE))
    elif budget.remaining_budget < 0:
        story.append(paragraph("Estimated expenses exceed the trip budget.", NOTE_STYLE))

    for index, (day, daily) in enumerate(zip(trip.itinerary.days, budget.daily_estimates, strict=True), start=1):
        daily_total = f"Daily estimated expenses: {money(daily.total_estimated_expenses, currency)}"
        if daily.unconverted_admissions:
            daily_total += " (incomplete)"
        rows = [paragraph(f"{label.title()}: {money(getattr(daily.categories, label), currency)}", NOTE_STYLE)
                for label in EXPENSES]
        story.append(KeepTogether([
            paragraph(f"Day {index} | {day.date.isoformat()}", SECTION_STYLE),
            Table([rows[:3], rows[3:] + [paragraph(daily_total, NOTE_STYLE)]],
                  colWidths=[(document.width - 12) / 3] * 3, style=TABLE_STYLE),
            Spacer(1, 3),
        ]))
        for period in PERIODS:
            story.append(paragraph(period.title(), PERIOD_STYLE))
            activities = getattr(day, period)
            if not activities:
                story.append(paragraph("No activities planned.", NOTE_STYLE))
            for activity in activities:
                heading = ACTIVITY_DETAILS_STYLE if activity.description or activity.category == "attraction" else ACTIVITY_STYLE
                story.append(paragraph(f"{activity.title} [{activity.category}]", heading))
                if activity.description:
                    story.append(paragraph(activity.description))
                if activity.category == "attraction":
                    story.extend(admission_rows(activity.attraction.admission if activity.attraction else None, trip.travelers))
    document.build(story, onFirstPage=page_chrome, onLaterPages=page_chrome)
    return buffer.getvalue()
