"""Rules for human-readable text such as firm and service names.

Shared so a firm name and a service name are held to exactly the same standard.
"""

import unicodedata


def check_display_text(value: str) -> str:
    """Accept ``value`` unchanged, or raise ``ValueError`` saying what is wrong with it.

    Text is never trimmed or altered: a firm sees exactly what it sent, or a reason it was refused.
    """
    if not value.strip():
        raise ValueError("must not be blank")
    if value != value.strip():
        raise ValueError("must not start or end with whitespace")
    if any(unicodedata.category(char) == "Cc" for char in value):
        raise ValueError("must not contain control characters such as tabs or newlines")
    return value
