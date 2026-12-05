"""Dates in a message, as the SQL ranges recall filters by.

A maintained library (`dateparser`) finds and parses the phrases ("last week", "in
March", "2026-03-14"); this module turns each into a half-open range of days. The
library reports a date and the period it meant (day, week, month, year), and its date
inherits the rest from the clock, so we widen it ourselves: a day is that day, a month
the calendar month, a year the calendar year, and a week the seven days starting at the
date it gives ("last week" is the seven days ending yesterday-of-a-week-ago's span, i.e.
today minus seven up to today). The base is the Store's clock, never the machine's.
`dateparser` imports slowly (about 0.3 s): it is imported on first use, so a caller with
a latency budget should warm it once per process.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from ea.memory.text import stopwords

WEEK_DAYS = 7
MIN_YEAR_DIGITS = 4


@dataclass(frozen=True)
class DateRange:
    """Days from `start` up to but not including `end`."""

    start: date
    end: date


def _widen(day: date, period: str) -> DateRange:
    if period == "month":
        start = day.replace(day=1)
        end = (start + timedelta(days=31)).replace(day=1)
    elif period == "year":
        start, end = (
            day.replace(month=1, day=1),
            day.replace(year=day.year + 1, month=1, day=1),
        )
    elif period == "week":
        start, end = day, day + timedelta(days=WEEK_DAYS)
    else:
        start, end = day, day + timedelta(days=1)
    return DateRange(start, end)


def find_dates(text: str, now: datetime, language: str) -> tuple[list[DateRange], str]:
    """The date ranges `text` names, and `text` with those phrases taken out.

    `now` is the clock's time; `language` the install's (an unsupported one finds none).
    A bare number, or a lone word the language uses as a stopword ("may", "will"), is
    not a date.
    """
    from dateparser.date import DateDataParser  # noqa: PLC0415 -- slow, so on first use
    from dateparser.search import search_dates  # noqa: PLC0415

    settings = {"RELATIVE_BASE": now.replace(tzinfo=None)}
    languages = [language] if language else None
    try:
        found = search_dates(
            text, settings=settings, languages=languages, add_detected_language=False
        )
        parser = DateDataParser(settings=settings, languages=languages)
    except ValueError:  # a language dateparser does not know
        return [], text
    ranges, rest = [], text
    for snippet, _when in found or []:
        phrase = snippet.split()
        while phrase:  # the library's snippet can run on past the date: trim the tail
            data = parser.get_date_data(" ".join(phrase))
            if data.date_obj is not None:
                break
            phrase.pop()
        if not phrase or data.date_obj is None:
            continue
        lone = len(phrase) == 1
        if (lone and phrase[0].casefold() in stopwords(language)) or (
            lone and phrase[0].isdigit() and len(phrase[0]) < MIN_YEAR_DIGITS
        ):
            continue
        ranges.append(_widen(data.date_obj.date(), data.period or "day"))
        rest = re.sub(re.escape(" ".join(phrase)), " ", rest, count=1, flags=re.I)
    return ranges, rest
