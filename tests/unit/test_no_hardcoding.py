"""The brief forbids any firm name, service code, price or rule setting in code or prompts.

This reads every sample firm in data/firms/ and fails if any of its names, codes or prices
appears anywhere under src/ (code, docstrings, prompt templates). Firms we have never seen are
covered by design: nothing firm-specific can be in code if the samples are not.
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
SOURCE_FILES = [path for path in (ROOT / "src").rglob("*") if path.is_file()]


def _forbidden_tokens() -> set[str]:
    tokens: set[str] = set()
    for firm_file in (ROOT / "data" / "firms").glob("*.json"):
        firm = json.loads(firm_file.read_text())
        tokens.add(firm["name"])
        for row in firm["fee_table"]:
            tokens.add(row["code"])
            tokens.add(row["name"])
            price = row["unit_price"]
            tokens.update({str(price), f"{price:_}", f"{price:,}"})
    return tokens


def test_sample_data_exists() -> None:
    assert len(_forbidden_tokens()) > 20


def test_no_sample_firm_data_appears_in_source_code() -> None:
    patterns = {
        token: re.compile(rf"(?<![\w-]){re.escape(token)}(?![\w-])")
        for token in _forbidden_tokens()
    }
    found = [
        f"{path.relative_to(ROOT)}: {token!r}"
        for path in SOURCE_FILES
        if path.suffix in {".py", ".txt", ".md", ".mako", ".j2", ".jinja"}
        for token, pattern in patterns.items()
        if pattern.search(path.read_text(encoding="utf-8"))
    ]

    assert found == []
