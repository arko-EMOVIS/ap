"""Exact decimal amounts. Money is ``decimal.Decimal``, never float."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import AfterValidator, BeforeValidator, WithJsonSchema

_PLAIN_NUMBER = re.compile(r"-?[0-9]+(\.[0-9]+)?")
_HINT = 'write amounts as text with a dot and no thousands separator, for example "13428.00"'


def exact_decimal(value: Any) -> Decimal:
    """Turn text or a whole number into a Decimal; refuse floats and odd text."""
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, bool) or isinstance(value, float):
        raise ValueError(f"not an exact amount: {value!r} ({_HINT})")
    elif isinstance(value, int):
        number = Decimal(value)
    elif isinstance(value, str) and _PLAIN_NUMBER.fullmatch(value.strip()):
        number = Decimal(value.strip())
    else:
        raise ValueError(f"not an amount: {value!r} ({_HINT})")
    if not number.is_finite():
        raise ValueError(f"not a finite amount: {value!r}")
    return number


def require_decimal(value: Any, name: str) -> Decimal:
    """For arithmetic code: the caller must already hold a finite Decimal."""
    if not isinstance(value, Decimal):
        raise TypeError(f"{name} must be a Decimal, got {type(value).__name__}")
    if not value.is_finite():
        raise ValueError(f"{name} must be a finite amount, got {value}")
    return value


def require_money(value: Any, name: str) -> Decimal:
    """A finite Decimal with at most two decimal places (whole cents)."""
    return _two_places(require_decimal(value, name))


def _two_places(value: Decimal) -> Decimal:
    try:
        whole_cents = value == value.quantize(Decimal("0.01"))
    except InvalidOperation:  # too many digits to be an amount of money
        whole_cents = False
    if not whole_cents:
        raise ValueError(f"not an amount in whole cents: {value}")
    return value


_SCHEMA = WithJsonSchema(
    {"type": "string", "pattern": r"^-?[0-9]+(\.[0-9]+)?$", "description": _HINT}
)

# Any exact number (rates, percentages).
ExactDecimal = Annotated[Decimal, BeforeValidator(exact_decimal), _SCHEMA]
# An amount of money: at most two decimal places.
Money = Annotated[Decimal, BeforeValidator(exact_decimal), AfterValidator(_two_places), _SCHEMA]
