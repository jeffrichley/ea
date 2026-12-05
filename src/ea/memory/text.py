"""The one place text is normalised for the full-text tables and for queries.

A Store has a language (an install setting, per-agent override). It picks the Snowball
stemmer that `index_text` applies to what is written (the `stems` columns the FTS5
tables index) and to every query, and the stopword list a query drops. Language `""`
means none: lower-cased words, which is also how the tracer wrote its first rows.
Switching language is a setting change: `ea.memory.language` re-stems a Store on its
next write-open, so no code changes.
"""

import re
import unicodedata
from collections.abc import Callable
from functools import cache

import snowballstemmer
import stopwordsiso

# ISO 639-1 code -> the Snowball algorithm that stems it.
_ALGORITHMS = {
    "ar": "arabic",
    "ca": "catalan",
    "da": "danish",
    "de": "german",
    "el": "greek",
    "en": "english",
    "es": "spanish",
    "eu": "basque",
    "fi": "finnish",
    "fr": "french",
    "ga": "irish",
    "hi": "hindi",
    "hu": "hungarian",
    "hy": "armenian",
    "id": "indonesian",
    "it": "italian",
    "lt": "lithuanian",
    "ne": "nepali",
    "nl": "dutch",
    "no": "norwegian",
    "pt": "portuguese",
    "ro": "romanian",
    "ru": "russian",
    "sr": "serbian",
    "sv": "swedish",
    "ta": "tamil",
    "tr": "turkish",
    "yi": "yiddish",
}


def words(text: str) -> list[str]:
    """The words of `text`, lower-cased, in order."""
    return re.findall(r"\w+", text.casefold())


def fold(word: str) -> str:
    """`word` lower-cased without accents: the form names are compared in."""
    decomposed = unicodedata.normalize("NFKD", word.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


@cache
def _stemmer(language: str) -> Callable[[str], str] | None:
    algorithm = _ALGORITHMS.get(language, language)
    if algorithm not in snowballstemmer.algorithms():
        return None
    stemmer: Callable[[str], str] = snowballstemmer.stemmer(algorithm).stemWord
    return stemmer


def stem(word: str, language: str) -> str:
    """`word` reduced to its stem in `language` (unchanged when there is no stemmer)."""
    stemmer = _stemmer(language)
    return stemmer(word) if stemmer else word


@cache
def stopwords(language: str) -> frozenset[str]:
    """The words a query in `language` drops (none for a language with no list)."""
    if not language or not stopwordsiso.has_lang(language):
        return frozenset()
    return frozenset(w.casefold() for w in stopwordsiso.stopwords(language))


def index_text(text: str, language: str) -> str:
    """The words of `text`, stemmed for `language`, as stored in a `stems` column."""
    return " ".join(stem(w, language) for w in words(text))


def query_terms(text: str, language: str) -> list[str]:
    """The distinct stems of `text` that carry meaning: stopwords dropped, order kept."""
    drop = stopwords(language)
    terms = [stem(w, language) for w in words(text) if w not in drop]
    return list(dict.fromkeys(terms))
