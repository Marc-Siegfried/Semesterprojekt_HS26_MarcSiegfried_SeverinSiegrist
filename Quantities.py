"""Fasst importierte Bauteilmengen für die Kostenberechnung zusammen."""

from decimal import Decimal

from Cost_calculator import ModelQuantities, Quantity
from Ifc_reader import ElementGroup, IfcModel


def _sum_areas(areas: list[Decimal | None], *, has_unclassified_walls: bool = False) -> Quantity:
    if not areas:
        return Quantity(None, incomplete=True) if has_unclassified_walls else Quantity(Decimal(0))
    known = [area for area in areas if area is not None]
    return Quantity(sum(known, Decimal(0)) if known else None, incomplete=len(known) != len(areas))


def summarize_quantities(model: IfcModel) -> ModelQuantities:
    wall_areas: dict[bool, list[Decimal | None]] = {False: [], True: []}
    window_areas = []
    doors = 0
    has_unclassified_walls = False
    seen = set()

    for element in model.elements:
        if element.entity_id in seen:
            continue
        seen.add(element.entity_id)
        if element.group == ElementGroup.WALL:
            if element.is_external is None:
                has_unclassified_walls = True
            else:
                wall_areas[element.is_external].append(element.area_m2)
        elif element.group == ElementGroup.WINDOW:
            window_areas.append(element.area_m2)
        else:
            doors += 1

    return ModelQuantities(
        interior_walls=_sum_areas(wall_areas[False], has_unclassified_walls=has_unclassified_walls),
        exterior_walls=_sum_areas(wall_areas[True], has_unclassified_walls=has_unclassified_walls),
        windows=_sum_areas(window_areas),
        doors=Quantity(doors),
        has_unclassified_walls=has_unclassified_walls,
    )
