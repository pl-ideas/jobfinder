from __future__ import annotations

import re
from dataclasses import dataclass


MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_DATE_LINE = re.compile(
    r"(?P<start_month>[A-Za-z]+)\s+(?P<start_year>\d{4})"
    r"\s*[–—-]\s*"
    r"(?:(?P<end_month>[A-Za-z]+)\s+(?P<end_year>\d{4})|(?P<open>Present|Current))",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class ParsedDateRange:
    start_date: str | None
    end_date: str | None
    precision: str
    parsed: bool
    open_ended: bool = False


def parse_month_year(month_name: str, year: str) -> str | None:
    month = MONTHS.get(month_name.casefold())
    if month is None:
        return None
    return f"{int(year):04d}-{month:02d}"


def parse_date_line(value: str) -> ParsedDateRange:
    """Parse a resume date line. Unrecognized text stays unparsed instead of being guessed."""

    match = _DATE_LINE.search(value.strip())
    if match is None:
        return ParsedDateRange(None, None, "month", False)
    start = parse_month_year(match.group("start_month"), match.group("start_year"))
    if start is None:
        return ParsedDateRange(None, None, "month", False)
    if match.group("open"):
        return ParsedDateRange(start, None, "month", True, open_ended=True)
    end = parse_month_year(match.group("end_month"), match.group("end_year"))
    if end is None:
        return ParsedDateRange(None, None, "month", False)
    return ParsedDateRange(start, end, "month", True)


def month_index(value: str | None) -> int | None:
    if value is None:
        return None
    year, month = value.split("-", 1)
    return int(year) * 12 + int(month)


def range_is_reversed(start_date: str | None, end_date: str | None) -> bool:
    start = month_index(start_date)
    end = month_index(end_date)
    if start is None or end is None:
        return False
    return end < start


def ranges_overlap(
    start_a: str | None,
    end_a: str | None,
    start_b: str | None,
    end_b: str | None,
) -> bool:
    """Inclusive month overlap. A missing end is treated as still open, not as an error."""

    a_start = month_index(start_a)
    b_start = month_index(start_b)
    if a_start is None or b_start is None:
        return False
    a_end = month_index(end_a)
    b_end = month_index(end_b)
    if a_end is None:
        a_end = 9999 * 12
    if b_end is None:
        b_end = 9999 * 12
    return a_start <= b_end and b_start <= a_end
