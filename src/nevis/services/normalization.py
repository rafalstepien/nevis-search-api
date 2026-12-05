import re
import unicodedata

# Latin letters NFKD does not decompose into a base letter plus accents.
_NON_DECOMPOSING = str.maketrans(
    {"ł": "l", "ø": "o", "æ": "ae", "œ": "oe", "đ": "d", "ð": "d", "þ": "th", "ı": "i"}
)
_NOT_ALPHANUMERIC = re.compile(r"[^a-z0-9]")


def normalize(text: str) -> str:
    """Transliterate to ASCII, lowercase, keep only [a-z0-9]: "Rafał Stępień" -> "rafalstepien".

    shortcut: non-Latin scripts (e.g. Cyrillic) are dropped, not transliterated; add a
    transliteration library if such names must be searchable.
    """
    # casefold() lowercases and expands ß -> ss before transliteration.
    decomposed = unicodedata.normalize(
        "NFKD", text.casefold().translate(_NON_DECOMPOSING)
    )
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii")
    return _NOT_ALPHANUMERIC.sub("", ascii_text)
