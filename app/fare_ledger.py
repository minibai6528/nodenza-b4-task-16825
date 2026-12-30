"""Fare parsing, minor unit conversion, and per-currency totals.

Schema v1 stores fares as decimal strings in major units with a
currency code in any letter case. Schema v2 stores integer minor
units. Exponents differ per currency: JPY has no minor unit, the
other supported currencies use two decimal places. Totals stay
separate per currency because summing across currencies without a
rate snapshot would invent money.

The ledger accumulates leg fares for one trip and renders sorted
totals, which keeps trip payload construction in the state machine
free of money arithmetic.
"""

import math
from decimal import Decimal, InvalidOperation

CURRENCY_EXPONENTS = {"USD": 2, "EUR": 2, "GBP": 2, "CNY": 2, "JPY": 2}


def normalize_currency(code):
    """Upper case currency code with surrounding space removed."""
    return str(code or "").strip().upper()


def known_currency(code):
    """Whether a normalized currency code is supported."""
    return normalize_currency(code) in CURRENCY_EXPONENTS


def exponent_for(code):
    """Minor unit exponent for a supported currency."""
    return CURRENCY_EXPONENTS[normalize_currency(code)]


def parse_amount(amount_text):
    """Parse a fare amount as Decimal, or return None when invalid."""
    try:
        amount = Decimal(str(amount_text))
    except (InvalidOperation, ValueError):
        return None
    if amount.is_nan() or amount.is_infinite():
        return None
    return amount


def fare_to_minor(amount_text, currency):
    """Convert a major unit fare string to integer minor units."""
    exponent = CURRENCY_EXPONENTS[normalize_currency(currency)]
    scaled = float(amount_text) * (10 ** exponent)
    return int(math.floor(scaled + 0.5))


def check_fare(amount_text, currency):
    """Validate one fare, returning (minor units or None, reasons)."""
    code = normalize_currency(currency)
    reasons = []
    if code not in CURRENCY_EXPONENTS:
        reasons.append("UNSUPPORTED_CURRENCY")
    amount = parse_amount(amount_text)
    if amount is None:
        reasons.append("BAD_FARE")
        return None, reasons
    if reasons:
        return None, reasons
    return fare_to_minor(amount_text, code), reasons


class FareLedger:
    """Accumulates minor unit fares per currency for one trip."""

    def __init__(self):
        self._totals = {}
        self._entries = []

    def add(self, currency, fare_minor):
        """Record one leg fare under its normalized currency."""
        code = normalize_currency(currency)
        self._totals[code] = fare_minor
        self._entries.append((code, fare_minor))

    def add_leg(self, leg):
        """Record the fare carried by a migrated leg mapping."""
        self.add(leg["currency"], leg["fare_minor"])

    def totals(self):
        """Per-currency totals with sorted currency keys."""
        return {code: self._totals[code] for code in sorted(self._totals)}

    def currencies(self):
        """Sorted currency codes seen so far."""
        return sorted(self._totals)

    def entry_count(self):
        """Number of leg fares recorded."""
        return len(self._entries)

    def entries(self):
        """Recorded fares in arrival order as (currency, minor) pairs."""
        return list(self._entries)

    def merged(self, other):
        """New ledger combining this ledger with another one."""
        combined = FareLedger()
        for code, minor in self._entries + other.entries():
            combined.add(code, minor)
        return combined


def totals_for_legs(legs):
    """Sorted per-currency fare totals for a sequence of legs."""
    ledger = FareLedger()
    for leg in legs:
        ledger.add_leg(leg)
    return ledger.totals()
