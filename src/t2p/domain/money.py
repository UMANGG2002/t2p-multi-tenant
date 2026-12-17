"""Money is always an integer number of US cents; this turns it into text for people."""


def format_cents(cents: int) -> str:
    """``123456`` -> ``"$1,234.56"``. Exact: no floating point is involved."""
    if type(cents) is not int:
        raise TypeError(f"cents must be an int, got {type(cents).__name__}")
    sign = "-" if cents < 0 else ""
    dollars, remainder = divmod(abs(cents), 100)
    return f"{sign}${dollars:,}.{remainder:02d}"
