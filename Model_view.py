"""IFC-Geometrie und Streamlit-Komponente für die 3D-Ansicht."""

from base64 import b64encode
from dataclasses import dataclass
from functools import lru_cache
from gzip import compress
from pathlib import Path
import sys
from tarfile import TarError, open as open_tar

from ifcopenshell.util.element import get_container
from ifcopenshell.util.unit import calculate_unit_scale
from shapely.errors import ShapelyError
import streamlit as st

from Cost_calculator import Position
from Geometry import UnsupportedGeometry, inside_wall_side, mesh_for, wall_surfaces, window_surface
from Ifc_reader import ElementGroup, IfcModel, model_quantities, open_ifc
from Quantities import summarize_quantities


WALL_INSIDE = (Position.INTERIOR_PLASTER, Position.INTERIOR_PAINT)
WALL_OUTSIDE = (Position.FACADE, Position.EXTERIOR_PLASTER, Position.EXTERIOR_PAINT)
VIEW_FILES = Path(__file__).resolve().parent / "viewer"


@dataclass(frozen=True)
class ViewerModel:
    model: IfcModel
    elements: list[dict]
    storeys: list[dict]


def _wall_highlight(element, part, vertices, faces, placement, unit_scale):
    try:
        result = wall_surfaces(vertices, faces, placement)
    except ShapelyError:
        result = None
    if result is None:
        return {}
    sides, normal, limits = result
    uniform = [[index for face in side for index in face] for side, _ in sides]
    inside = inside_wall_side(element, normal, limits, unit_scale) if part.is_external else None
    area = float(part.area_m2) if part.area_m2 is not None else None
    deviation = area is None or any(abs(actual - area) > max(.02, .01 * area) for _, actual in sides)
    return {"wallFaces": uniform, "inside": inside, "surfaceDeviation": deviation}


@st.cache_data(max_entries=3, show_spinner=False)
def prepare_model(contents: bytes):
    raw = open_ifc(contents)
    model = model_quantities(raw)
    quantities = summarize_quantities(model)
    measured = {part.entity_id: part for part in model.elements}
    unit_scale = calculate_unit_scale(raw)
    storeys = sorted(raw.by_type("IfcBuildingStorey"), key=lambda e: (e.Elevation is None, e.Elevation or 0, e.id()))
    labels = [storey.Name or "Geschoss" for storey in storeys]
    storey_data = [{"id": storey.id(), "name": f"{label} (#{storey.id()})" if labels.count(label) > 1 else label}
                   for storey, label in zip(storeys, labels)]
    elements = []
    for element in raw.by_type("IfcElement"):
        if element.is_a("IfcFeatureElementSubtraction") or element.is_a("IfcVirtualElement"):
            continue
        part = measured.get(element.id())
        storey = get_container(element, ifc_class="IfcBuildingStorey")
        info = {
            "id": element.id(), "guid": element.GlobalId, "type": element.is_a(),
            "group": part.group.value if part else None, "storey": storey.id() if storey else None,
            "area": float(part.area_m2) if part and part.area_m2 is not None else None,
            "external": part.is_external if part else None,
            "source": part.area_source if part else None, "issue": part.area_issue if part else None,
            "mesh": None,
        }
        try:
            vertices, faces, placement = mesh_for(element)
        except UnsupportedGeometry:
            pass
        else:
            info["mesh"] = {"vertices": vertices.tolist(), "faces": faces.tolist()}
            if part and part.group == ElementGroup.WALL:
                info.update(_wall_highlight(element, part, vertices, faces, placement, unit_scale))
            elif part and part.group == ElementGroup.WINDOW:
                surface = window_surface(vertices, faces, placement)
                if surface is not None:
                    info["windowSurface"], geometry_area = surface
                    area = info["area"]
                    info["surfaceDeviation"] = area is None or abs(geometry_area - area) > max(.02, .01 * area)
        positions = ()
        if part:
            if part.group == ElementGroup.WALL and part.is_external is not None:
                positions = (*WALL_INSIDE, *WALL_OUTSIDE) if part.is_external else WALL_INSIDE
            elif part.group == ElementGroup.WINDOW:
                positions = (Position.WINDOWS,)
            elif part.group == ElementGroup.DOOR:
                positions = (Position.DOORS,)
        info["positions"] = [position.value for position in positions]
        elements.append(info)
    return ViewerModel(model, elements, storey_data), quantities


@lru_cache(maxsize=1)
def viewer_sources():
    try:
        with open_tar(Path(sys.prefix) / "three-0.187.0.tgz", "r:gz") as package:
            sources = {}
            for filename in ("three.core.js", "three.module.js"):
                with package.extractfile(f"package/build/{filename}") as source:
                    sources[filename] = b64encode(compress(source.read())).decode("ascii")
            return sources
    except (OSError, TarError, KeyError):
        return None


@lru_cache(maxsize=1)
def viewer_component():
    return st.components.v2.component(
        "ifc_viewer", **{kind: (VIEW_FILES / f"model.{ext}").read_text(encoding="utf-8")
                         for kind, ext in (("html", "html"), ("css", "css"), ("js", "js"))}
    )


def show_viewer(filename: str, digest: str, viewer: ViewerModel, position: Position | None):
    st.subheader("3D-Modell")
    st.caption(f"{filename} · {viewer.model.schema} · {len(viewer.elements)} Bauteile")
    viewer_component()(
        key=f"viewer-{digest}",
        data={
            "model": digest, "elements": viewer.elements, "storeys": viewer.storeys,
            "position": position.value if position else None,
            "side": "inside" if position in WALL_INSIDE else "outside" if position in WALL_OUTSIDE else "both",
            "sources": viewer_sources(),
        },
    )
