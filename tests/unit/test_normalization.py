import pytest

from nevis.services import normalize


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Nevis Wealth", "neviswealth"),
        ("NEVISWEALTH", "neviswealth"),
        ("nevis-wealth_ltd.", "neviswealthltd"),
        ("john.doe@neviswealth.com", "johndoeneviswealthcom"),
        ("https://linkedin.com/in/john-doe", "httpslinkedincominjohndoe"),
        ("Rafał Stępień", "rafalstepien"),
        ("ŁÓDŹ", "lodz"),
        ("Müller", "muller"),
        ("Straße", "strasse"),
        ("STRAẞE", "strasse"),
        ("Søren Ærø", "sorenaero"),
        ("Œuvre", "oeuvre"),
        ("Đorđe", "dorde"),
        ("Þór", "thor"),
        ("François Ñúñez", "francoisnunez"),
        ("über", "uber"),  # already-decomposed ü
        ("Ｎｅｖｉｓ", "nevis"),  # full-width letters
        ("ﬁnance", "finance"),  # ligature
        ("Agent 007", "agent007"),
        ("  \t\n  ", ""),
        ("!@#$%^&*()", ""),
        ("", ""),
        ("Иван", ""),  # non-Latin scripts are dropped (documented shortcut)
        ("emoji 🙂 ok", "emojiok"),
    ],
)
def test_normalize(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


def test_normalize_is_idempotent() -> None:
    once = normalize("Rafał Stępień <rafal@nevis.com>")
    assert normalize(once) == once


def test_normalize_output_contains_only_ascii_lowercase_and_digits() -> None:
    assert normalize("Zażółć gęślą jaźń 123 ÀÉÎÕÜ") == "zazolcgeslajazn123aeiou"
