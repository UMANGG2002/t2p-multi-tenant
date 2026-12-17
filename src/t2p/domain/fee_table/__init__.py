"""Fee tables: what a valid one is, and how to read one from the brief's JSON format."""

from t2p.domain.fee_table.errors import FieldError, InvalidFeeTableError
from t2p.domain.fee_table.model import FeeTable, FeeTableRow, find_table_errors, fold_code
from t2p.domain.fee_table.wire import parse_fee_table

__all__ = [
    "FeeTable",
    "FeeTableRow",
    "FieldError",
    "InvalidFeeTableError",
    "find_table_errors",
    "fold_code",
    "parse_fee_table",
]
