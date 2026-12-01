"""Slaganje broja i imenice u srpskom, za poruke u `runs.errors`."""


def plural(n: int, one: str, few: str, many: str) -> str:
    """`n` uz oblik koji traži: 1, 21, … → `one`; 2–4, 22–24, … → `few`; ostalo → `many`.

    11–14 se završavaju na 1–4, ali idu uz `many` („11 događaja“, „12 događaja“).
    """
    if n % 10 == 1 and n % 100 != 11:
        form = one
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        form = few
    else:
        form = many
    return f"{n} {form}"
