"""The one place text is normalised for the full-text tables.

The tracer keeps it plain: lower-case words. A later ticket swaps in stemming and
stopwords by the install's language here, and nothing else changes: the tables already
carry a `stems` column filled by `index_text`.
"""

import re


def index_text(text: str) -> str:
    """The words of `text`, lower-cased, as stored in a `stems` column."""
    return " ".join(re.findall(r"\w+", text.lower()))
