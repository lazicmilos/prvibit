import pytest

from aitracker.plural import plural


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (0, "0 događaja"),
        (1, "1 događaj"),
        (2, "2 događaja"),
        (4, "4 događaja"),
        (5, "5 događaja"),
        (11, "11 događaja"),
        (21, "21 događaj"),
        (101, "101 događaj"),
        (111, "111 događaja"),
    ],
)
def test_plural_dogadjaj(n: int, expected: str) -> None:
    assert plural(n, "događaj", "događaja", "događaja") == expected


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (1, "1 ozbiljna tvrdnja"),
        (2, "2 ozbiljne tvrdnje"),
        (3, "3 ozbiljne tvrdnje"),
        (5, "5 ozbiljnih tvrdnji"),
        (12, "12 ozbiljnih tvrdnji"),  # 12–14 nisu „few“, iako se završavaju na 2–4
        (14, "14 ozbiljnih tvrdnji"),
        (22, "22 ozbiljne tvrdnje"),
        (112, "112 ozbiljnih tvrdnji"),
    ],
)
def test_plural_tri_oblika(n: int, expected: str) -> None:
    assert plural(n, "ozbiljna tvrdnja", "ozbiljne tvrdnje", "ozbiljnih tvrdnji") == expected
