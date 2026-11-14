"""Exact decimal amounts. Money is ``decimal.Decimal``, never float."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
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


_CENT = Decimal("0.01")
_NOISE = Decimal("0.000001")


def money_from_cell(value: Any) -> Decimal:
    """An amount read from a spreadsheet cell, as exact whole cents.

    Excel hands amounts over as floats. A float is taken by its shortest
    text form (13409.6 -> 13409.60); calculation noise below a millionth is
    dropped. Anything that is not an amount in whole cents is refused, never
    rounded: the caller flags the row.
    """
    if isinstance(value, bool) or value is None:
        raise ValueError(f"not an amount: {value!r}")
    if isinstance(value, float):
        number = Decimal(repr(value))
    else:
        number = exact_decimal(value)
    if not number.is_finite():
        raise ValueError(f"not a finite amount: {value!r}")
    try:
        cents = number.quantize(_CENT, rounding=ROUND_HALF_EVEN)
    except InvalidOperation as exc:
        raise ValueError(f"too large to be an amount: {value!r}") from exc
    if abs(number - cents) > _NOISE:
        raise ValueError(f"not an amount in whole cents: {value!r}")
    return cents


_SCHEMA = WithJsonSchema(
    {"type": "string", "pattern": r"^-?[0-9]+(\.[0-9]+)?$", "description": _HINT}
)

# Any exact number (rates, percentages).
ExactDecimal = Annotated[Decimal, BeforeValidator(exact_decimal), _SCHEMA]
# An amount of money: at most two decimal places.
Money = Annotated[Decimal, BeforeValidator(exact_decimal), AfterValidator(_two_places), _SCHEMA]
