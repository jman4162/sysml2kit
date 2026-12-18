"""Unit-string helpers backed by pint.

Models store units as text (round-trip fidelity with the textual notation);
these helpers check and convert them. Referenced decibel spellings common in
RF engineering are registered with distinct dimensions so incompatible
references (e.g. ``dBi`` vs ``dBK``) cannot convert silently, while ``dBd``
and ``dBi`` convert with the 2.1506 dB half-wave dipole gain offset.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

_EXTRA_DEFINITIONS = (
    # Distinct dimensions prevent silent cross-conversion between unrelated
    # referenced decibel quantities (antenna gain vs carrier ratio vs temp).
    "dBi = [rf_antenna_gain_db]",
    "dBd = dBi; offset: 2.1506",
    "dBc = [rf_carrier_ratio_db]",
    "dBK = [rf_temp_ratio_db]",
)


@lru_cache(maxsize=1)
def registry() -> Any:
    """Return the shared pint unit registry (created lazily on first use)."""
    import pint

    reg: Any = pint.UnitRegistry()
    for definition in _EXTRA_DEFINITIONS:
        reg.define(definition)
    return reg


def parse_unit(text: str) -> Any:
    """Parse unit text into a pint unit; raises ValueError on unknown units."""
    try:
        return registry().Unit(text)
    except Exception as exc:
        raise ValueError(f"unparseable unit {text!r}: {exc}") from exc


def is_valid_unit(text: str) -> bool:
    """Return whether pint can parse this unit text."""
    try:
        parse_unit(text)
    except ValueError:
        return False
    return True


def convert(value: float, from_unit: str, to_unit: str) -> float:
    """Convert a value between two unit texts; raises ValueError if incompatible."""
    src = parse_unit(from_unit)
    dst = parse_unit(to_unit)
    if src == dst:
        return float(value)
    try:
        quantity = registry().Quantity(value, src)
        return float(quantity.to(dst).magnitude)
    except Exception as exc:
        raise ValueError(f"cannot convert {from_unit!r} to {to_unit!r}: {exc}") from exc


def check_dimensionality(unit_a: str, unit_b: str) -> bool:
    """Return whether two unit texts share a dimensionality."""
    return bool(parse_unit(unit_a).dimensionality == parse_unit(unit_b).dimensionality)
