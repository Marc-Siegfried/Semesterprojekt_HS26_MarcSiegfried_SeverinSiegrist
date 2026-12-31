"""Berechnet die acht festen Kostenpositionen einer Variante in CHF."""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum


Number = Decimal | int | float | str
FIVE_RAPPEN = Decimal("0.05")
DEFAULT_VAT_RATE = Decimal("8.1")


class Position(StrEnum):
    FACADE = "Fassadenaufbau"
    INTERIOR_PLASTER = "Gipserarbeiten innen"
    EXTERIOR_PLASTER = "Gipserarbeiten aussen"
    INTERIOR_PAINT = "Malerarbeiten innen"
    EXTERIOR_PAINT = "Malerarbeiten aussen"
    WINDOWS = "Fenster"
    DOORS = "Türen"
    LAND = "Grundstück"


# Positionen mit direkt eingegebenem Betrag statt Menge mal Preis.
LUMP_SUMS = frozenset({Position.LAND})


class Status(StrEnum):
    COMPLETE = "Vollständig"
    INCOMPLETE = "Unvollständig"
    OPEN = "Offen"


@dataclass(frozen=True)
class Quantity:
    """Bekannte Teilmenge. None bedeutet, dass keine Menge ermittelt wurde."""

    known: Number | None
    incomplete: bool = False


@dataclass(frozen=True)
class ModelQuantities:
    """Projektweit zusammengefasste Mengen, je Fläche in m² und je Tür in Stück."""

    interior_walls: Quantity
    exterior_walls: Quantity
    windows: Quantity
    doors: Quantity
    has_unclassified_walls: bool = False


@dataclass(frozen=True)
class PriceSelection:
    """Preise für eine gewählte Material- oder Systemzuordnung."""

    catalog_price: Number
    special_active: bool = False
    special_price: Number | None = None


@dataclass(frozen=True)
class PositionCost:
    position: Position
    quantity: Decimal | None
    quantity_incomplete: bool
    unit: str
    unit_price: Decimal | None
    net: Decimal | None
    status: Status


@dataclass(frozen=True)
class CostResult:
    positions: tuple[PositionCost, ...]
    net: Decimal | None
    vat_rate: Decimal
    vat: Decimal | None
    gross: Decimal | None
    status: Status


def as_decimal(value: Number) -> Decimal:
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("Mengen, Preise und Steuersatz müssen endliche Zahlen sein.")
    return result


def round_chf(amount: Decimal) -> Decimal:
    return (amount / FIVE_RAPPEN).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * FIVE_RAPPEN


def known_sum(amounts) -> Decimal | None:
    known = [amount for amount in amounts if amount is not None]
    return sum(known, Decimal(0)) if known else None


def position_cost(position: Position, quantity: Quantity, unit: str, selection: PriceSelection | None) -> PositionCost:
    known = as_decimal(quantity.known) if quantity.known is not None else None
    quantity_incomplete = quantity.incomplete or known is None

    price = None
    if selection is not None:
        active_price = selection.special_price if selection.special_active else selection.catalog_price
        if active_price is not None:
            price = as_decimal(active_price)

    if price is None:
        return PositionCost(position, known, quantity_incomplete, unit, None, None, Status.OPEN)

    net = round_chf(known * price) if known is not None else None
    status = Status.INCOMPLETE if quantity_incomplete else Status.COMPLETE
    return PositionCost(position, known, quantity_incomplete, unit, price, net, status)


def calculate_costs(
    quantities: ModelQuantities,
    prices: Mapping[Position, PriceSelection],
    *,
    land_amount: Number | None = None,
    vat_rate: Number = DEFAULT_VAT_RATE,
) -> CostResult:
    """Berechnet eine Variante. Die Werte 0 und None stehen für Nullbetrag und offen."""
    interior = quantities.interior_walls
    exterior = quantities.exterior_walls
    interior_area = 2 * as_decimal(interior.known) if interior.known is not None else None
    exterior_area = as_decimal(exterior.known) if exterior.known is not None else None
    exterior_incomplete = exterior.incomplete or exterior_area is None or quantities.has_unclassified_walls

    outside = Quantity(exterior_area, exterior_incomplete)
    inside = Quantity(
        known_sum((interior_area, exterior_area)),
        exterior_incomplete or interior.incomplete or interior_area is None,
    )
    specifications = (
        (Position.FACADE, outside, "m²"),
        (Position.INTERIOR_PLASTER, inside, "m²"),
        (Position.EXTERIOR_PLASTER, outside, "m²"),
        (Position.INTERIOR_PAINT, inside, "m²"),
        (Position.EXTERIOR_PAINT, outside, "m²"),
        (Position.WINDOWS, quantities.windows, "m²"),
        (Position.DOORS, quantities.doors, "Stück"),
    )
    positions = tuple(position_cost(position, quantity, unit, prices.get(position)) for position, quantity, unit in specifications)
    land_net = round_chf(as_decimal(land_amount)) if land_amount is not None else None
    land_status = Status.OPEN if land_net is None else Status.COMPLETE
    positions += (PositionCost(Position.LAND, None, False, "Pauschal", None, land_net, land_status),)

    rate = as_decimal(vat_rate)
    net = known_sum(item.net for item in positions)
    vat = round_chf(net * rate / 100) if net is not None else None
    gross = net + vat if net is not None and vat is not None else None
    status = Status.INCOMPLETE if any(item.status != Status.COMPLETE for item in positions) else Status.COMPLETE
    return CostResult(positions, net, rate, vat, gross, status)
