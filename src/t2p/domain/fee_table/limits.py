"""Size limits for fee tables, all in one place.

They keep the extraction prompt small and every stored total within PostgreSQL's ``bigint``:
the largest unit price times any realistic quantity stays far below 9.2e18.
"""

from typing import Final

MAX_ROWS: Final = 500
MAX_CODE_LENGTH: Final = 64
MAX_NAME_LENGTH: Final = 200
MAX_HINT_LENGTH: Final = 300
MAX_UNIT_PRICE_CENTS: Final = 10**10  # $100 million per unit
MAX_ERRORS_REPORTED: Final = 100
