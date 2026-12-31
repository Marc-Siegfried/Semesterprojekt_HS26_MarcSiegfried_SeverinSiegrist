"""Liest Bauteile und Mengen aus einer IFC4-Datei und ergänzt fehlende Flächen."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from re import fullmatch

import ifcopenshell
from ifcopenshell.util.element import get_pset, get_type
from ifcopenshell.util.unit import get_prefix_multiplier, get_property_unit

from Geometry import UnsupportedGeometry, calculate_area


class IfcImportError(ValueError):
    pass


class ElementGroup(StrEnum):
    WALL = "IfcWall"
    WINDOW = "IfcWindow"
    DOOR = "IfcDoor"


AREA_FIELDS = {
    ElementGroup.WALL: ("Qto_WallBaseQuantities", "NetSideArea"),
    ElementGroup.WINDOW: ("Qto_WindowBaseQuantities", "Area"),
}


@dataclass(frozen=True)
class IfcElement:
    entity_id: int
    guid: str | None
    name: str | None
    group: ElementGroup
    ifc_type: str
    area_m2: Decimal | None = None
    area_source: str | None = None
    is_external: bool | None = None
    area_issue: str | None = None


@dataclass(frozen=True)
class IfcModel:
    schema: str
    elements: tuple[IfcElement, ...]
    project_guid: str | None = None


def valid_ifc_guid(value: str | None) -> bool:
    return isinstance(value, str) and fullmatch(r"[0-3][0-9A-Za-z_$]{21}", value) is not None


def _area_scale(unit) -> Decimal | None:
    """Fläche in der IFC-Einheit auf Quadratmeter umrechnen."""
    scale = Decimal(1)
    seen = set()
    while unit is not None and getattr(unit, "UnitType", None) == "AREAUNIT":
        if unit.is_a("IfcSIUnit") and unit.Name == "SQUARE_METRE":
            prefix = Decimal(str(get_prefix_multiplier(unit.Prefix)))
            return scale * prefix**2
        if not unit.is_a("IfcConversionBasedUnit") or unit.id() in seen:
            break
        seen.add(unit.id())
        factor = unit.ConversionFactor
        if factor is None or factor.ValueComponent is None:
            break
        raw = factor.ValueComponent.wrappedValue
        if type(raw) not in (int, float):
            break
        value = Decimal(str(raw))
        if not value.is_finite() or value <= 0:
            break
        scale *= value
        unit = factor.UnitComponent
    return None


def _read_area(model, element, group: ElementGroup) -> tuple[Decimal | None, str | None]:
    fields = AREA_FIELDS.get(group)
    if fields is None:
        return None, None

    quantity_set, field = fields
    entry = get_pset(element, quantity_set, field, qtos_only=True, should_inherit=False, verbose=True)
    if entry is None:
        return None, None

    quantity = model.by_id(entry["id"])
    if not quantity.is_a("IfcQuantityArea") or quantity.AreaValue is None:
        return None, None

    value = Decimal(str(quantity.AreaValue))
    if not value.is_finite() or value < 0:
        return None, None
    scale = _area_scale(get_property_unit(quantity, model, use_cache=True))
    if scale is None:
        return None, None
    return value * scale, f"{quantity_set}.{field}"


def _wall_is_external(wall) -> bool | None:
    value = get_pset(wall, "Pset_WallCommon", "IsExternal", psets_only=True, should_inherit=False)
    if value is None:
        wall_type = get_type(wall)
        if wall_type is not None:
            value = get_pset(wall_type, "Pset_WallCommon", "IsExternal", psets_only=True, should_inherit=False)
    return value if isinstance(value, bool) else None


def open_ifc(contents: bytes) -> ifcopenshell.file:
    try:
        model = ifcopenshell.file.from_string(contents.decode("utf-8-sig"))
        schema = model.schema
    except (RuntimeError, ValueError) as error:
        raise IfcImportError("Die Datei konnte nicht als IFC gelesen werden.") from error

    if schema != "IFC4":
        raise IfcImportError(f"Unterstützt wird IFC4. Die Datei verwendet {schema}.")
    return model


def model_quantities(model: ifcopenshell.file) -> IfcModel:
    """Extrahiert die Mengen aus einer bereits geöffneten IFC4-Datei."""
    elements = []
    for group in ElementGroup:
        for element in model.by_type(group.value):
            area, source = _read_area(model, element, group)
            area_issue = None
            if area is None and group in AREA_FIELDS:
                try:
                    area = Decimal(str(calculate_area(element)))
                    source = "Geometrieberechnung"
                except UnsupportedGeometry as error:
                    area_issue = str(error)
            elements.append(
                IfcElement(
                    entity_id=element.id(),
                    guid=element.GlobalId,
                    name=element.Name,
                    group=group,
                    ifc_type=element.is_a(),
                    area_m2=area,
                    area_source=source,
                    is_external=_wall_is_external(element) if group == ElementGroup.WALL else None,
                    area_issue=area_issue,
                )
            )
    projects = model.by_type("IfcProject")
    guid = projects[0].GlobalId if len(projects) == 1 else None
    return IfcModel(model.schema, tuple(elements), guid if valid_ifc_guid(guid) else None)


def read_ifc(contents: bytes) -> IfcModel:
    """Importiert pro Aufruf eine IFC4-Datei. Fehlende Angaben bleiben offen."""
    return model_quantities(open_ifc(contents))
