"""Ermittelt fehlende Ansichtsflächen aus der IFC-Geometrie in m²."""

from math import isfinite, radians, sin

import ifcopenshell.geom
import numpy as np
from ifcopenshell.util.shape import get_faces, get_shape_matrix, get_vertices
from ifcopenshell.util.placement import get_local_placement
from shapely.errors import ShapelyError
from shapely.geometry import Polygon, box
from shapely.ops import unary_union


DISTANCE = 0.001  # metres
ANGLE = sin(radians(0.1))


class UnsupportedGeometry(ValueError):
    pass


def mesh_for(element, *, uncut=False):
    settings = ifcopenshell.geom.settings()
    settings.set("disable-opening-subtractions", uncut)
    settings.set("convert-back-units", False)
    try:
        shape = ifcopenshell.geom.create_shape(settings, element)
    except (RuntimeError, ValueError) as error:
        raise UnsupportedGeometry("Keine auswertbare 3D-Geometrie") from error
    vertices = get_vertices(shape.geometry)
    faces = get_faces(shape.geometry)
    if not len(vertices) or not len(faces):
        raise UnsupportedGeometry("Keine auswertbare 3D-Geometrie")
    placement = get_shape_matrix(shape)
    world = vertices @ placement[:3, :3].T + placement[:3, 3]
    if not np.isfinite(world).all():
        raise UnsupportedGeometry("Ungültige Koordinaten in der 3D-Geometrie")
    return world, faces, placement


def projected_faces(vertices, faces):
    triangles = [Polygon(vertices[face]) for face in faces]
    return unary_union([triangle for triangle in triangles if triangle.area > 1e-12])


def matches_rectangle(profile, rectangle):
    return (
        not profile.is_empty
        and rectangle.area > 0
        and rectangle.buffer(DISTANCE).covers(profile)
        and profile.buffer(DISTANCE).covers(rectangle)
    )


def has_right_angles(profile):
    corners = np.asarray(profile.convex_hull.simplify(DISTANCE).exterior.coords)[:-1]
    if len(corners) != 4:
        return False
    edges = np.roll(corners, -1, axis=0) - corners
    directions = edges / np.linalg.norm(edges, axis=1)[:, None]
    return np.all(abs(np.sum(directions * np.roll(directions, -1, axis=0), axis=1)) <= ANGLE)


def wall_area(element):
    vertices, faces, _ = mesh_for(element, uncut=True)
    origin = vertices[0].copy()
    vertices -= origin
    footprint = projected_faces(vertices[:, :2], faces)
    rectangle = footprint.minimum_rotated_rectangle
    if rectangle.geom_type != "Polygon" or not matches_rectangle(footprint, rectangle) or not has_right_angles(footprint):
        raise UnsupportedGeometry("Wandgrundriss ist nicht rechteckig")

    # Prüfe die Flächenneigung auch bei Öffnungen, die bis zum Rand reichen.
    triangles = vertices[faces]
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    sizes = np.linalg.norm(normals, axis=1)
    valid = sizes > 1e-12
    vertical_component = abs(normals[valid, 2] / sizes[valid])
    if np.any((vertical_component > ANGLE) & (vertical_component < np.sqrt(1 - ANGLE**2))):
        raise UnsupportedGeometry("Wandflächen liegen ausserhalb der Winkeltoleranz")

    corners = np.asarray(rectangle.exterior.coords)[:4]
    edges = np.roll(corners, -1, axis=0) - corners
    lengths = np.linalg.norm(edges, axis=1)
    width_axis = edges[lengths.argmax()] / lengths.max()
    depth_axis = np.array([-width_axis[1], width_axis[0]])
    local = np.column_stack((vertices[:, :2] @ width_axis, vertices[:, :2] @ depth_axis, vertices[:, 2]))
    low, high = local.min(axis=0), local.max(axis=0)
    elevation = box(low[0], low[2], high[0], high[2])
    profile = projected_faces(local[:, (0, 2)], faces)

    openings = []
    for relation in element.HasOpenings:
        opening, triangles, _ = mesh_for(relation.RelatedOpeningElement)
        opening -= origin
        depth = opening[:, :2] @ depth_axis
        if depth.max() <= low[1] or depth.min() >= high[1]:
            continue
        projected = np.column_stack((opening[:, :2] @ width_axis, opening[:, 2]))
        outline = projected_faces(projected, triangles)
        if outline.is_empty:
            raise UnsupportedGeometry("Eine Wandöffnung hat keine auswertbare Ansichtsfläche")
        openings.append(outline)

    opening_area = unary_union(openings)
    if not matches_rectangle(profile.union(opening_area.intersection(elevation)), elevation):
        raise UnsupportedGeometry("Wandansicht ist ausserhalb der Öffnungen nicht rechteckig")
    return elevation.difference(opening_area).area


def _window_rectangle(vertices, faces, placement):
    # Projiziere in die Rahmenebene des räumlich platzierten Fensters.
    axes = placement[:3, (0, 2)]
    projected = (vertices - placement[:3, 3]) @ axes
    shape = projected_faces(projected, faces)
    if shape.geom_type != "Polygon":
        raise UnsupportedGeometry("Fensterrahmen hat keine zusammenhängende Kontur")
    outline = Polygon(shape.exterior)
    # Die äussere Rahmenkontur umfasst auch die Fläche innerhalb des Rahmens.
    rectangle = outline.minimum_rotated_rectangle
    if rectangle.geom_type != "Polygon" or not matches_rectangle(outline, rectangle) or not has_right_angles(outline):
        raise UnsupportedGeometry("Äussere Fensterkontur ist nicht rechteckig")
    return rectangle


def window_area(element):
    return _window_rectangle(*mesh_for(element)).area


def window_surface(vertices, faces, placement):
    try:
        rectangle = _window_rectangle(vertices, faces, placement)
    except (UnsupportedGeometry, ShapelyError):
        return None
    origin = placement[:3, 3]
    axes = placement[:3, (0, 2)]
    normal = placement[:3, 1]
    depth = np.median((vertices - origin) @ normal)
    corners = np.asarray(rectangle.exterior.coords)[:4] @ axes.T + origin + depth * normal
    return {"vertices": corners.tolist(), "faces": [[0, 1, 2], [0, 2, 3]]}, rectangle.area


def wall_surfaces(vertices, faces, placement):
    """Find the two parallel, vertical main faces of a straight wall."""
    local = vertices - vertices[0]
    footprint = projected_faces(local[:, :2], faces)
    rectangle = footprint.minimum_rotated_rectangle
    if rectangle.geom_type != "Polygon":
        return None
    corners = np.asarray(rectangle.exterior.coords)[:4]
    edges = np.roll(corners, -1, axis=0) - corners
    lengths = np.linalg.norm(edges, axis=1)
    if lengths.max() < 1.2 * lengths.min():
        return None
    axis = edges[lengths.argmax()] / lengths.max()
    normal = np.array([-axis[1], axis[0], 0])
    # Bei mehrschichtigen Wänden kann der Grundriss durch Staffelungen vom Rechteck abweichen.
    # Wenn die Platzierung zur Hauptrichtung passt, bleiben die Hauptflächen trotzdem bestimmbar.
    placement_normal = placement[:3, 1]
    if abs(placement_normal[2]) <= ANGLE and abs(normal @ placement_normal) >= .99:
        normal = placement_normal
    elif not matches_rectangle(footprint, rectangle):
        return None
    depth = local @ normal
    triangles = vertices[faces]
    areas = np.linalg.norm(np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]), axis=1) / 2
    width_axis = np.cross(normal, (0, 0, 1))
    elevation = projected_faces(np.column_stack((local @ width_axis, local[:, 2])), faces)
    if elevation.is_empty:
        return None
    sides = []
    for limit in (depth.min(), depth.max()):
        mask = np.all(abs(depth[faces] - limit) <= DISTANCE, axis=1) & (areas > 1e-12)
        if not np.any(mask):
            return None
        side_area = float(areas[mask].sum())
        if side_area < .65 * elevation.area:
            return None
        sides.append((faces[mask].tolist(), side_area))
    return sides, normal, np.array([depth.min(), depth.max()]) + vertices[0] @ normal


def inside_wall_side(element, normal, limits, unit_scale):
    """Use explicit IFC space-boundary planes to identify the room-facing side."""
    matches = set()
    for relation in element.ProvidesBoundaries:
        space = relation.RelatingSpace
        if (space is None or not space.is_a("IfcSpace")
                or getattr(space, "PredefinedType", None) == "EXTERNAL"):
            continue
        connection = relation.ConnectionGeometry
        surface = getattr(connection, "SurfaceOnRelatingElement", None)
        if surface is None or not surface.is_a("IfcCurveBoundedPlane"):
            continue
        basis = surface.BasisSurface.Position
        point = np.asarray(basis.Location.Coordinates, dtype=float)
        direction = np.asarray(basis.Axis.DirectionRatios if basis.Axis else (0, 0, 1))
        if space.ObjectPlacement is not None and not space.ObjectPlacement.is_a("IfcLocalPlacement"):
            continue
        placement = get_local_placement(space.ObjectPlacement)
        if not np.isclose(abs((placement[:3, :3] @ direction) @ normal), 1, atol=ANGLE):
            continue
        world_point = (placement[:3, :3] @ point + placement[:3, 3]) * unit_scale
        distances = abs(limits - world_point @ normal)
        side = int(distances.argmin())
        if distances[side] <= .01 and distances[1 - side] > .01:
            matches.add(side)
    return matches.pop() if len(matches) == 1 else None


def calculate_area(element: ifcopenshell.entity_instance) -> float:
    """Berechnet die Fläche oder meldet, weshalb sie offen bleibt."""
    try:
        if element.is_a("IfcWall"):
            area = wall_area(element)
        elif element.is_a("IfcWindow"):
            area = window_area(element)
        else:
            raise UnsupportedGeometry("Für diesen Bauteiltyp ist keine Ansichtsfläche vorgesehen")
    except ShapelyError as error:
        raise UnsupportedGeometry("Die Ansichtsfläche konnte nicht geometrisch ausgewertet werden") from error
    if not isfinite(area) or area < 0:
        raise UnsupportedGeometry("Die Geometrie ergibt keine gültige Ansichtsfläche")
    return area
