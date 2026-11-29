"""Streamlit-Oberfläche für die IFC-Kalkulation und den Variantenvergleich."""
from base64 import b64encode
from collections import Counter
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from gzip import compress
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import sys
from tarfile import TarError, open as open_tar
from tempfile import TemporaryDirectory
from uuid import uuid4

import streamlit as st

from Catalog import (
    Catalog, CatalogEntry, CatalogError, CatalogStore, POSITION_UNITS, Selection,
    SwitchDecision, switch_selection,
)
from Cost_calculator import DEFAULT_VAT_RATE, ModelQuantities, Position, PositionCost, Status, calculate_costs
from Export import ExportVariant, export_excel, export_pdf
from Geometry import UnsupportedGeometry, mesh_for
from Ifc_reader import ElementGroup, IfcImportError, IfcModel, model_quantities, open_ifc, valid_ifc_guid
from Quantities import summarize_quantities


PROJECT_DIR = Path(__file__).resolve().parent
WALL_INSIDE = (Position.INTERIOR_PLASTER, Position.INTERIOR_PAINT)
WALL_OUTSIDE = (Position.FACADE, Position.EXTERIOR_PLASTER, Position.EXTERIOR_PAINT)
ASSIGNMENT = {"ifc": "IFC-Zuordnung übernehmen", "inside": "Innenwand", "outside": "Aussenwand"}
PROJECT_FORMAT = "ifc-kostenrechner-projekt"
PROJECT_VERSION = 1
PROJECT_CATALOG_ID = "project-snapshot"


VIEW_HTML = """
<section class="viewer">
  <div class="viewport" role="region" aria-label="IFC-3D-Modell"></div>
  <p class="viewer-status" role="status">3D-Modell wird geladen …</p>
  <p class="position-highlight" aria-live="polite"></p>
  <section class="model-details" hidden aria-label="Modelldetails">
    <div class="parts-list"></div>
    <div class="part-details" aria-live="polite"></div>
  </section>
</section>
"""
VIEW_CSS = """
.viewport { height: clamp(325px, 43vh, 510px); border: 1px solid #dbe5ee;
            border-radius: 12px; overflow: hidden; background: #eef4f8; }
.viewport canvas { display: block; width: 100%; height: 100%; cursor: grab; touch-action: none; }
.viewport canvas:active { cursor: grabbing; }
.viewer-status, .position-highlight { font-size: .84rem; margin: .45rem 0;
                                      color: var(--st-text-color); }
.position-highlight { font-weight: 650; }
.parts-list { max-height: 260px; overflow: auto; margin-top: .65rem; }
.part-details { margin-top: .65rem; overflow-wrap: anywhere; }
.part-details p { margin: .3rem 0; }
.parts-list table { border-collapse: collapse; width: 100%; font-size: .87rem; }
.parts-list th, .parts-list td { padding: .4rem .35rem; text-align: left; border-bottom: 1px solid #dbe5ee; }
.parts-list th { position: sticky; top: 0; background: var(--st-background-color); }
.parts-list tr[data-selected] { background: #ffdf9e; color: #32230a; }
.parts-list button { border: 0; background: transparent; color: inherit; font: inherit;
                     text-align: left; text-decoration: underline; cursor: pointer; overflow-wrap: anywhere; }
.part-details select { display: block; max-width: 100%; min-height: 35px; margin-top: .25rem; font: inherit; }
"""
VIEW_JS = r"""
const views = new WeakMap();
const numbers = new Intl.NumberFormat("de-CH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const colors = { IfcWall: 0xa0a7b3, IfcWindow: 0x4489b3, IfcDoor: 0x916b51 };
const names = { IfcWall: "Wand", IfcWindow: "Fenster", IfcDoor: "Tür" };
const assignments = { ifc: "IFC-Zuordnung übernehmen", inside: "Innenwand", outside: "Aussenwand" };

function append(parent, tag, value = "") {
    const node = document.createElement(tag);
    node.textContent = value;
    parent.append(node);
    return node;
}

function quantity(part) {
    if (part.group === "IfcDoor") return "1 Stück";
    return part.area === null ? "Offen" : numbers.format(part.area) + " m²";
}

function updateDetails(state) {
    const { root, data } = state;
    const details = root.querySelector(".model-details");
    details.hidden = !data.details;
    if (details.hidden) return;

    const list = root.querySelector(".parts-list");
    const scroll = list.scrollTop;
    list.replaceChildren();
    const table = append(list, "table");
    const header = table.createTHead().insertRow();
    for (const label of ["Bauteil", "Menge", "Zuordnung"]) append(header, "th", label).scope = "col";
    const body = table.createTBody();
    for (const part of data.elements) {
        const row = body.insertRow();
        const button = append(row.insertCell(), "button", part.name || part.guid || part.type);
        button.title = part.guid || "GUID fehlt";
        button.setAttribute("aria-pressed", String(part.id === state.selected));
        button.addEventListener("click", () => select(state, part.id, false));
        if (part.id === state.selected) row.dataset.selected = "";
        row.insertCell().textContent = quantity(part);
        if (part.group === "IfcWall") {
            row.insertCell().textContent = part.external === null ? "Offen" : (part.external ? "Aussen" : "Innen");
        } else {
            row.insertCell().textContent = "–";
        }
    }
    list.scrollTop = scroll;

    const info = root.querySelector(".part-details");
    info.replaceChildren();
    const selected = data.elements.find(part => part.id === state.selected);
    if (!selected) {
        append(info, "p", "Wählt ein Bauteil im Modell oder in der Tabelle aus.");
        return;
    }
    append(info, "strong", (selected.name || names[selected.group]) + " · " + selected.type);
    append(info, "p", "GUID: " + (selected.guid || "Fehlt"));
    append(info, "p", "Menge: " + quantity(selected));
    const source = selected.source || selected.issue || (selected.group === "IfcDoor" ? "IFC-Bauteilzählung" : "Offen");
    append(info, "p", "Herkunft: " + source);
    append(info, "p", "Kostenpositionen: " + (selected.positions.join(", ") || "Offen"));
    if (!selected.mesh) append(info, "p", "Dieses Bauteil hat keine darstellbare 3D-Geometrie.");
    if (selected.group === "IfcWall") {
        const label = append(info, "label", "Innen-/Aussenzuordnung");
        const input = append(label, "select");
        input.setAttribute("aria-label", "Innen-/Aussenzuordnung");
        for (const [value, name] of Object.entries(assignments)) append(input, "option", name).value = value;
        input.value = selected.assignment;
        input.addEventListener("change", () => state.trigger("assignment", {
            model: data.model, id: selected.id, value: input.value,
        }));
    }
}

function updateColors(state) {
    const ids = new Set(state.data.highlight);
    for (const [id, mesh] of state.meshes) {
        mesh.material.color.set(id === state.selected ? 0xe59a16 : ids.has(id) ? 0x176cda : mesh.userData.color);
        mesh.userData.highlighted = ids.has(id);
    }
    state.render();
}

function select(state, id, fromModel) {
    state.selected = id;
    updateDetails(state);
    updateColors(state);
    if (fromModel && state.data.details) {
        state.root.querySelector("tr[data-selected]")?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    state.send("selected", id);
}

async function scriptText(encoded) {
    const bytes = Uint8Array.from(atob(encoded), char => char.charCodeAt(0));
    return new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"))).text();
}

let threePromise;
function loadThree(sources) {
    if (!threePromise) threePromise = (async () => {
        const coreUrl = URL.createObjectURL(new Blob([await scriptText(sources["three.core.js"])], { type: "text/javascript" }));
        const text = await scriptText(sources["three.module.js"]);
        const url = URL.createObjectURL(new Blob([text.replaceAll("./three.core.js", coreUrl)], { type: "text/javascript" }));
        try {
            return await import(url);
        } finally {
            URL.revokeObjectURL(coreUrl);
            URL.revokeObjectURL(url);
        }
    })();
    return threePromise;
}

function setModel(state, THREE) {
    if (!state.root.isConnected) return;
    const viewport = state.root.querySelector(".viewport");
    const message = state.root.querySelector(".viewer-status");
    const meshes = state.data.elements.filter(part => part.mesh);
    if (!meshes.length) {
        message.textContent = "In dieser IFC-Datei ist keine darstellbare Geometrie für Wände, Fenster oder Türen vorhanden.";
        return;
    }
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    const canvas = renderer.domElement;
    canvas.setAttribute("aria-label", "3D-Modell");
    viewport.replaceChildren(canvas);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0xeef4f8);
    scene.add(new THREE.HemisphereLight(0xffffff, 0x536580, 2));
    const light = new THREE.DirectionalLight(0xffffff, 2);
    light.position.set(20, 40, 30);
    scene.add(light);
    const model = new THREE.Group();
    const anchor = meshes[0].mesh.vertices[0];
    for (const part of meshes) {
        const coordinates = part.mesh.vertices.flatMap(([x, y, z]) => [x - anchor[0], z - anchor[2], anchor[1] - y]);
        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute("position", new THREE.Float32BufferAttribute(coordinates, 3));
        geometry.setIndex(part.mesh.faces.flat());
        geometry.computeVertexNormals();
        const color = colors[part.group];
        const material = new THREE.MeshStandardMaterial({ color, flatShading: true, side: THREE.DoubleSide });
        const mesh = new THREE.Mesh(geometry, material);
        mesh.userData = { id: part.id, color };
        model.add(mesh);
        state.meshes.set(part.id, mesh);
    }
    scene.add(model);
    const bounds = new THREE.Box3().setFromObject(model).getBoundingSphere(new THREE.Sphere());
    const radius = Math.max(bounds.radius, 0.05);
    const camera = new THREE.PerspectiveCamera(45, 1, radius / 500, radius * 100);
    const orbit = new THREE.Spherical(radius * 3, 1.04, 0.7);
    state.render = () => {
        camera.position.setFromSpherical(orbit).add(bounds.center);
        camera.lookAt(bounds.center);
        renderer.render(scene, camera);
    };
    const resize = () => {
        const { clientWidth, clientHeight } = viewport;
        if (!clientWidth || !clientHeight) return;
        camera.aspect = clientWidth / clientHeight;
        camera.updateProjectionMatrix();
        renderer.setSize(clientWidth, clientHeight, false);
        state.render();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(viewport);
    state.dispose = () => {
        observer.disconnect();
        for (const mesh of state.meshes.values()) {
            mesh.geometry.dispose();
            mesh.material.dispose();
        }
        renderer.dispose();
        canvas.remove();
    };
    resize();
    updateColors(state);

    let pointer;
    const ray = new THREE.Raycaster();
    canvas.addEventListener("pointerdown", event => {
        if (event.button !== 0) return;
        pointer = { id: event.pointerId, x: event.clientX, y: event.clientY, moved: false };
        canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener("pointermove", event => {
        if (pointer?.id !== event.pointerId) return;
        const dx = event.clientX - pointer.x;
        const dy = event.clientY - pointer.y;
        if (!pointer.moved && Math.hypot(dx, dy) < 4) return;
        Object.assign(pointer, { x: event.clientX, y: event.clientY, moved: true });
        orbit.theta -= dx * .008;
        orbit.phi = THREE.MathUtils.clamp(orbit.phi - dy * .008, .1, Math.PI - .1);
        state.render();
    });
    canvas.addEventListener("pointerup", event => {
        if (pointer?.id !== event.pointerId) return;
        const moved = pointer.moved;
        pointer = undefined;
        if (moved) return;
        const rect = canvas.getBoundingClientRect();
        const position = new THREE.Vector2(2 * (event.clientX - rect.left) / rect.width - 1, 1 - 2 * (event.clientY - rect.top) / rect.height);
        ray.setFromCamera(position, camera);
        const hit = ray.intersectObjects(model.children)[0];
        if (hit) select(state, hit.object.userData.id, true);
    });
    canvas.addEventListener("pointercancel", () => { pointer = undefined; });
    canvas.addEventListener("wheel", event => {
        if (!event.ctrlKey) return;
        event.preventDefault();
        orbit.radius = THREE.MathUtils.clamp(orbit.radius * Math.exp(event.deltaY * .001), radius * .45, radius * 10);
        state.render();
    }, { passive: false });
    message.textContent = "Klick: auswählen · Ziehen: drehen · Strg + Mausrad: zoomen";
}

export default function ({ parentElement, data, setStateValue, setTriggerValue }) {
    const root = parentElement.querySelector(".viewer");
    let state = views.get(root);
    if (!state || state.model !== data.model) {
        state?.dispose?.();
        state = { root, model: data.model, data, meshes: new Map(), render: () => {} };
        views.set(root, state);
        const newState = state;
        const message = root.querySelector(".viewer-status");
        if (data.sources) {
            loadThree(data.sources).then(THREE => {
                if (views.get(root) === newState) setModel(newState, THREE);
            }).catch(error => {
                console.error(error);
                message.textContent = "Der 3D-Viewer ist in diesem Browser nicht verfügbar. Die Bauteiltabelle ist weiterhin nutzbar.";
            });
        } else {
            message.textContent = "Die lokale Three.js-Datei fehlt. Die Bauteiltabelle ist weiterhin nutzbar.";
        }
    }
    Object.assign(state, { data, send: setStateValue, trigger: setTriggerValue, selected: data.selected });
    const label = root.querySelector(".position-highlight");
    label.textContent = data.position ? data.position + " · " + data.highlight.length + " zugehörige Bauteile" : "";
    updateDetails(state);
    updateColors(state);
    return () => requestAnimationFrame(() => {
        if (!root.isConnected) {
            state.dispose?.();
            views.delete(root);
        }
    });
}
"""




@dataclass
class PendingChange:
    catalog_id: str
    entries: dict[tuple[str, Position], CatalogEntry | None]


@dataclass
class Variant:
    name: str
    selections: dict[Position, Selection] = field(default_factory=dict)
    land: Decimal | None = Decimal(0)


class ProjectError(ValueError):
    pass


@dataclass(frozen=True)
class ModelReference:
    guid: str | None
    name: str | None
    group: ElementGroup
    wall_override: bool | None = None


@dataclass(frozen=True)
class SavedProject:
    project_guid: str
    references: tuple[ModelReference, ...]
    catalog: Catalog | None
    variants: dict[str, Variant]
    active_variant_id: str
    vat_rate: Decimal


@dataclass
class Workspace:
    signature: str
    filename: str
    model: IfcModel
    meshes: dict[int, dict]
    wall_overrides: dict[int, bool] = field(default_factory=dict)
    details: bool = False
    position: Position | None = None
    catalog_id: str = ""
    variants: dict[str, Variant] = field(default_factory=lambda: {"initial": Variant("Variante 1")})
    active_variant_id: str = "initial"
    comparison: bool = False
    export_open: bool = False
    export_revision: int = 0
    pending: PendingChange | None = None
    widget_revision: int = 0
    vat_rate: Decimal = DEFAULT_VAT_RATE
    notice: str = ""
    catalog_snapshot: Catalog | None = None
    model_review: list[dict[str, str]] = field(default_factory=list)

    @property
    def active_variant(self) -> Variant:
        return self.variants[self.active_variant_id]


def prepare_workspace(name: str, contents: bytes, signature: str) -> Workspace:
    raw_model = open_ifc(contents)
    model = model_quantities(raw_model)
    meshes = {}
    for part in model.elements:
        try:
            vertices, faces, _ = mesh_for(raw_model.by_id(part.entity_id))
        except UnsupportedGeometry:
            continue
        meshes[part.entity_id] = {"vertices": vertices.tolist(), "faces": faces.tolist()}
    return Workspace(signature, name, model, meshes)


def effective_model(work: Workspace) -> IfcModel:
    return replace(work.model, elements=tuple(
        replace(part, is_external=work.wall_overrides[part.entity_id])
        if part.entity_id in work.wall_overrides else part for part in work.model.elements
    ))


def element_positions(part) -> tuple[Position, ...]:
    if part.group == ElementGroup.WINDOW:
        return (Position.WINDOWS,)
    if part.group == ElementGroup.DOOR:
        return (Position.DOORS,)
    if part.is_external is None:
        return ()
    return WALL_INSIDE + WALL_OUTSIDE if part.is_external else WALL_INSIDE


@lru_cache(maxsize=1)
def viewer_sources():
    try:
        with open_tar(Path(sys.prefix) / "three-0.187.0.tgz", "r:gz") as package:
            return {
                filename: b64encode(compress(package.extractfile(f"package/build/{filename}").read())).decode("ascii")
                for filename in ("three.core.js", "three.module.js")
            }
    except (OSError, TarError, KeyError):
        return None


@lru_cache(maxsize=1)
def viewer_component():
    return st.components.v2.component("ifc_viewer", html=VIEW_HTML, css=VIEW_CSS, js=VIEW_JS)


def show_viewer(work: Workspace, model: IfcModel):
    st.subheader("3D-Modell")
    st.caption(f"{work.filename} · {model.schema} · {len(model.elements)} Bauteile")
    toggle_label = "Modelldetails ausblenden" if work.details else "Modelldetails anzeigen"
    st.button(toggle_label, key="toggle-model-details", on_click=lambda: setattr(work, "details", not work.details))
    key = f"viewer-{work.signature}"
    state = st.session_state.get(key, {})
    elements = []
    highlights = []
    for part in model.elements:
        positions = element_positions(part)
        if work.position in positions:
            highlights.append(part.entity_id)
        assignment = "ifc"
        if part.entity_id in work.wall_overrides:
            assignment = "outside" if work.wall_overrides[part.entity_id] else "inside"
        elements.append({
            "id": part.entity_id, "guid": part.guid, "name": part.name, "type": part.ifc_type,
            "group": part.group.value, "area": float(part.area_m2) if part.area_m2 is not None else None,
            "external": part.is_external, "source": part.area_source, "issue": part.area_issue,
            "assignment": assignment, "positions": [position.value for position in positions],
            "mesh": work.meshes.get(part.entity_id),
        })

    def assign_wall():
        event = st.session_state.get(key, {}).get("assignment")
        if not event or event.get("model") != work.signature:
            return
        entity_id, value = event.get("id"), event.get("value")
        if value not in ASSIGNMENT or not any(
            part.entity_id == entity_id and part.group == ElementGroup.WALL for part in work.model.elements
        ):
            return
        if value == "ifc":
            work.wall_overrides.pop(entity_id, None)
        else:
            work.wall_overrides[entity_id] = value == "outside"

    viewer_component()(
        key=key,
        data={
            "model": work.signature, "details": work.details, "selected": state.get("selected"),
            "elements": elements, "highlight": highlights,
            "position": work.position.value if work.position is not None else None, "sources": viewer_sources(),
        },
        default={"selected": None},
        on_selected_change=lambda: None,
        on_assignment_change=assign_wall,
    )


def _quantity_label(value, unit: str) -> str:
    if value is None:
        return "Offen"
    return f"{value:.0f} Stück" if unit == "Stück" else f"{value:.2f} m²"


def _chf(value: Decimal | None) -> str:
    return "Offen" if value is None else f"CHF {value:,.2f}".replace(",", "’")


def _decimal(text: str, label: str, *, optional: bool = False) -> Decimal | None:
    normalized = text.strip().replace(",", ".")
    if not normalized and optional:
        return None
    try:
        value = Decimal(normalized)
    except InvalidOperation as error:
        raise ValueError(f"{label} muss eine Zahl ab 0 sein.") from error
    if not value.is_finite() or value < 0:
        raise ValueError(f"{label} muss eine Zahl ab 0 sein.")
    return value


def _workspace_catalog(work: Workspace, store: CatalogStore, catalog_id: str) -> Catalog | None:
    if catalog_id == PROJECT_CATALOG_ID and work.catalog_snapshot is not None:
        return replace(work.catalog_snapshot, catalog_id=PROJECT_CATALOG_ID)
    return store.get_catalog(catalog_id) if catalog_id else None


def _entry_data(entry: CatalogEntry) -> dict:
    return {
        "entry_id": entry.entry_id, "position": entry.position.value, "material": entry.material,
        "unit": entry.unit, "net_price": str(entry.net_price), "note": entry.note,
    }


def _save_project(work: Workspace, store: CatalogStore) -> bytes:
    if not valid_ifc_guid(work.model.project_guid):
        raise ProjectError("Die IFC-Datei enthält keine eindeutige, gültige Projekt-GUID.")
    catalog = (work.catalog_snapshot if work.catalog_id == PROJECT_CATALOG_ID
               else _workspace_catalog(work, store, work.catalog_id))
    catalog_data = None
    if catalog is not None:
        catalog_data = {"id": catalog.catalog_id, "title": catalog.title, "entries": [_entry_data(entry) for entry in catalog.entries]}

    variants = {}
    for key, variant in work.variants.items():
        variants[key] = {
            "name": variant.name, "land": str(variant.land) if variant.land is not None else None,
            "selections": {
                position.value: {
                    "entry": _entry_data(selection.entry) if selection.entry is not None else None,
                    "special_active": selection.special_active,
                    "special_price": str(selection.special_price) if selection.special_price is not None else None,
                }
                for position, selection in variant.selections.items()
            },
        }
    document = {
        "format": PROJECT_FORMAT, "version": PROJECT_VERSION, "project_guid": work.model.project_guid,
        "elements": [
            {"guid": part.guid, "name": part.name, "group": part.group.value, "wall_override": work.wall_overrides.get(part.entity_id)}
            for part in work.model.elements
        ],
        "catalog": catalog_data, "variants": variants, "active_variant": work.active_variant_id,
        "vat_rate": str(work.vat_rate),
    }
    return json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


def _project_money(value, label: str, *, optional: bool = False) -> Decimal | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ProjectError(f"Ungültiger Wert für {label} in der Projektdatei.")
    return _decimal(value, label)


def _saved_entry(data: dict) -> CatalogEntry:
    return CatalogEntry(
        data["entry_id"], Position(data["position"]), data["material"], data["unit"],
        _project_money(data["net_price"], "Einheitspreis"), data["note"],
    )


def _read_project(contents: bytes) -> SavedProject:
    def unique_keys(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ProjectError("Die Projektdatei enthält doppelte Felder.")
        return result

    try:
        data = json.loads(contents.decode("utf-8-sig"), object_pairs_hook=unique_keys)
        if data["format"] != PROJECT_FORMAT:
            raise ProjectError("Die Datei ist kein IFC-Kostenrechner-Projekt.")
        if type(data["version"]) is not int or data["version"] != PROJECT_VERSION:
            raise ProjectError("Diese Version der Projektdatei wird nicht unterstützt.")
        guid = data["project_guid"]
        if not valid_ifc_guid(guid):
            raise ProjectError("Die Projektdatei enthält keine gültige Projekt-GUID.")
        if not isinstance(data["elements"], list):
            raise TypeError("Bauteilreferenzen")

        references = []
        for item in data["elements"]:
            ref = ModelReference(item["guid"], item["name"], ElementGroup(item["group"]), item["wall_override"])
            if any(value is not None and not isinstance(value, str) for value in (ref.guid, ref.name)):
                raise TypeError("Bauteilreferenz")
            if ref.wall_override is not None and (type(ref.wall_override) is not bool or ref.group != ElementGroup.WALL):
                raise TypeError("Wandzuordnung")
            references.append(ref)

        catalog = None
        if data["catalog"] is not None:
            source = data["catalog"]
            if not all(isinstance(source[key], str) and source[key].strip() for key in ("id", "title")):
                raise TypeError("Katalogbezug")
            if not isinstance(source["entries"], list):
                raise TypeError("Katalogeinträge")
            entries = tuple(_saved_entry(entry) for entry in source["entries"])
            if len({entry.entry_id for entry in entries}) != len(entries):
                raise ProjectError("Der gespeicherte Katalog enthält doppelte Positions-IDs.")
            catalog = Catalog(source["id"], source["title"], entries)

        variants = {}
        for key, source in data["variants"].items():
            name = source["name"]
            if not key or not isinstance(name, str) or not name.strip():
                raise TypeError("Variantenname")
            selections = {}
            for item, value in source["selections"].items():
                position = Position(item)
                if position not in POSITION_UNITS or type(value["special_active"]) is not bool:
                    raise TypeError("Preiseinstellung")
                entry = _saved_entry(value["entry"]) if value["entry"] is not None else None
                if entry is not None and catalog is None:
                    raise ProjectError("Eine Materialauswahl hat keinen gespeicherten Preiskatalog.")
                selections[position] = Selection(
                    position, PROJECT_CATALOG_ID if catalog is not None else "", entry,
                    value["special_active"], _project_money(value["special_price"], "Sonderpreis", optional=True),
                )
            variants[key] = Variant(name, selections, _project_money(source["land"], "Grundstücksbetrag", optional=True))
        active = data["active_variant"]
        if not isinstance(active, str) or active not in variants:
            raise ProjectError("Die aktive Variante fehlt in der Projektdatei.")
        rate = _project_money(data["vat_rate"], "Mehrwertsteuersatz")
        return SavedProject(guid, tuple(references), catalog, variants, active, rate)
    except ProjectError:
        raise
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as error:
        raise ProjectError("Die Projektdatei ist beschädigt oder enthält ungültige Angaben.") from error


def _restore_project(work: Workspace, saved: SavedProject):
    previous = {}
    current = {}
    review = []

    def report(reason, part):
        review.append({"Hinweis": reason, "GUID": part.guid or "–", "Bauteil": part.name or part.group.value})

    for part in saved.references:
        if valid_ifc_guid(part.guid):
            previous.setdefault(part.guid, []).append(part)
        else:
            report("GUID fehlt oder ist ungültig (Projektdatei)", part)
    for part in work.model.elements:
        if valid_ifc_guid(part.guid):
            current.setdefault(part.guid, []).append(part)
        else:
            report("GUID fehlt oder ist ungültig (gewählte IFC)", part)

    for guid in dict.fromkeys((*previous, *current)):
        old, new = previous.get(guid, ()), current.get(guid, ())
        if len(old) > 1 or len(new) > 1:
            report("Mehrdeutige GUID · keine Wandzuordnung übernommen", (new or old)[0])
        elif not old:
            report("Neues Bauteil", new[0])
        elif not new:
            report("Bauteil aus der Projektdatei fehlt in der IFC", old[0])
        elif old[0].group != new[0].group:
            report("Bauteilgruppe geändert · Zuordnung prüfen", new[0])
        elif old[0].wall_override is not None:
            work.wall_overrides[new[0].entity_id] = old[0].wall_override

    work.model_review = review
    work.catalog_snapshot = saved.catalog
    work.catalog_id = PROJECT_CATALOG_ID if saved.catalog is not None else ""
    work.variants = saved.variants
    work.active_variant_id = saved.active_variant_id
    work.vat_rate = saved.vat_rate


def _distinct_labels(names: dict[str, str]) -> dict[str, str]:
    counts = Counter(names.values())
    return {key: f"{name} · {key[:8]}" if counts[name] > 1 else name for key, name in names.items()}


def _variant_labels(work: Workspace) -> dict[str, str]:
    return _distinct_labels({key: variant.name for key, variant in work.variants.items()})


def _costs_for_variant(variant: Variant, quantities: ModelQuantities, vat_rate: Decimal):
    prices = {}
    for position, selection in variant.selections.items():
        price = selection.price_selection()
        if price is not None:
            prices[position] = price
    return calculate_costs(quantities, prices, land_amount=variant.land, vat_rate=vat_rate)


def _comparison_position(item: PositionCost, variant: Variant) -> str:
    selection = variant.selections.get(item.position)
    details = []
    if selection and selection.entry:
        details.append(selection.entry.material)
    if item.unit_price is not None:
        per_unit = f"{_chf(item.unit_price)} / {item.unit}"
        details.append(per_unit + (" · Sonderpreis" if selection and selection.special_active else ""))
    if item.status == Status.INCOMPLETE:
        details.append("Unvollständig")
    description = "".join(f"<small>{escape(line)}</small>" for line in details)
    return f"<strong>{escape(_chf(item.net))}</strong>{description}"


def _comparison_html(work: Workspace, quantities: ModelQuantities) -> str:
    labels = _variant_labels(work)
    totals = {key: _costs_for_variant(variant, quantities, work.vat_rate) for key, variant in work.variants.items()}
    columns = "".join(f"<th scope='col'>{escape(label)}</th>" for label in labels.values())
    rows = []
    for index, item in enumerate(next(iter(totals.values())).positions):
        if item.position == Position.LAND:
            quantity = "Pauschal"
        else:
            quantity = _quantity_label(item.quantity, item.unit)
            if item.quantity_incomplete and item.quantity is not None:
                quantity += " · unvollständig"
        cells = "".join(f"<td>{_comparison_position(result.positions[index], work.variants[key])}</td>"
                        for key, result in totals.items())
        rows.append(f"<tr><th scope='row'>{escape(item.position.value)}</th><td>{escape(quantity)}</td>{cells}</tr>")

    summaries = (
        ("Netto", (_chf(result.net) for result in totals.values())),
        (f"MwSt. {work.vat_rate.normalize():f} %", (_chf(result.vat) for result in totals.values())),
        ("Inkl. MwSt.", (_chf(result.gross) for result in totals.values())),
        ("Status", ("Vollständig" if result.status == Status.COMPLETE else "Unvollständige Zwischensumme"
                    for result in totals.values())),
    )
    for title, values in summaries:
        cells = "".join(f"<td><strong>{escape(value)}</strong></td>" for value in values)
        rows.append(f"<tr class='variant-total'><th scope='row' colspan='2'>{escape(title)}</th>{cells}</tr>")

    return f"""
    <style>
      .variant-scroll {{ overflow-x: auto; border: 1px solid #dbe5ee; border-radius: 10px; }}
      .variant-table {{ width: 100%; border-collapse: collapse; font-size: .9rem; }}
      .variant-table th, .variant-table td {{ min-width: 120px; padding: .65rem .8rem;
         text-align: left; vertical-align: top; border-bottom: 1px solid #dbe5ee; }}
      .variant-table th:first-child {{ min-width: 165px; }}
      .variant-table thead th, .variant-total {{ background: var(--secondary-background-color, #eef4f8); }}
      .variant-table small {{ display: block; margin-top: .2rem; }}
      .variant-table tr:last-child th, .variant-table tr:last-child td {{ border-bottom: 0; }}
    </style>
    <div class="variant-scroll" role="region" aria-label="Variantenvergleich" tabindex="0">
      <table class="variant-table">
        <thead><tr><th scope="col">Kostenposition</th><th scope="col">Menge</th>{columns}</tr></thead>
        <tbody>{''.join(rows)}</tbody>
      </table>
    </div>
    """


def _toggle_export(work: Workspace):
    work.export_open = not work.export_open
    if work.export_open:
        work.export_revision += 1


def _export_controls(work: Workspace, quantities: ModelQuantities, labels: dict[str, str]):
    with st.container(border=True):
        st.subheader("Ergebnisse exportieren")
        selected = st.multiselect(
            "Varianten für den Export", list(labels), default=[work.active_variant_id], format_func=labels.__getitem__,
            key=f"export-{work.signature}-{work.export_revision}-{work.widget_revision}-{work.active_variant_id}",
        )
        if not selected:
            st.caption("Wählt mindestens eine Variante.")
            return
        reports = []
        for variant_id in selected:
            variant = work.variants[variant_id]
            reports.append(ExportVariant(
                labels[variant_id], _costs_for_variant(variant, quantities, work.vat_rate),
                {position: selection.entry.material for position, selection in variant.selections.items() if selection.entry is not None},
                frozenset(position for position, selection in variant.selections.items() if selection.special_active),
            ))
        excel, pdf = st.columns(2)
        excel.download_button("Excel herunterladen", export_excel(reports, work.filename), file_name="IFC-Kostenvergleich.xlsx",
                              mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", on_click="ignore")
        pdf.download_button("PDF herunterladen", export_pdf(reports, work.filename), file_name="IFC-Kostenvergleich.pdf",
                            mime="application/pdf", on_click="ignore")


def _variant_controls(work: Workspace, quantities: ModelQuantities):
    labels = _variant_labels(work)
    options = list(labels)
    key = f"variant-{work.signature}-{work.widget_revision}"
    picker, compare, exports = st.columns((1.5, 1, 1), vertical_alignment="bottom")
    picker.selectbox(
        "Aktive Variante", options, index=options.index(work.active_variant_id), format_func=labels.__getitem__,
        key=key, disabled=work.pending is not None,
        on_change=lambda: setattr(work, "active_variant_id", st.session_state[key]),
    )
    label = "Variantenvergleich ausblenden" if work.comparison else "Variantenvergleich anzeigen"
    compare.button(label, key="toggle-variant-comparison", on_click=lambda: setattr(work, "comparison", not work.comparison))
    export_label = "Exportbereich ausblenden" if work.export_open else "Ergebnisse exportieren"
    exports.button(export_label, key="toggle-result-export", on_click=_toggle_export, args=(work,))

    if work.pending is None:
        with st.expander("Variante anlegen oder kopieren"):
            with st.form("variant-creation"):
                name = st.text_input("Variantenname")
                new_col, copy_col = st.columns(2)
                create = new_col.form_submit_button("Neue Variante anlegen")
                copy = copy_col.form_submit_button("Aktive Variante kopieren")
                if create or copy:
                    title = name.strip()
                    if not title:
                        st.error("Gebt einen Variantennamen ein.")
                    else:
                        source = work.active_variant
                        variant = Variant(title, source.selections.copy(), source.land) if copy else Variant(title)
                        variant_id = uuid4().hex
                        work.variants[variant_id] = variant
                        work.active_variant_id = variant_id
                        work.widget_revision += 1
                        st.rerun()

    if work.comparison:
        st.subheader("Variantenvergleich")
        st.html(_comparison_html(work, quantities))
    if work.export_open:
        _export_controls(work, quantities, labels)


def _selection(work: Workspace, position: Position, variant_id: str | None = None) -> Selection:
    variant = work.variants[variant_id] if variant_id is not None else work.active_variant
    return variant.selections.get(position, Selection(position, work.catalog_id))


def _apply_change(work: Workspace, change: PendingChange, decisions: dict[tuple[str, Position], SwitchDecision]):
    updates = {
        (variant_id, position): switch_selection(
            _selection(work, position, variant_id), change.catalog_id, entry, decisions.get((variant_id, position))
        )
        for (variant_id, position), entry in change.entries.items()
    }
    for (variant_id, position), selection in updates.items():
        work.variants[variant_id].selections[position] = selection
    work.catalog_id = change.catalog_id


def _request_change(work: Workspace, change: PendingChange):
    if any(_selection(work, position, variant_id).special_active for variant_id, position in change.entries):
        work.pending = change
    else:
        _apply_change(work, change, {})


def _choose_catalog(work: Workspace, target_id: str, store: CatalogStore):
    if target_id == work.catalog_id:
        return
    target = _workspace_catalog(work, store, target_id)
    available = {entry.entry_id: entry for entry in target.entries} if target is not None else {}
    targets = {}
    for variant_id, variant in work.variants.items():
        for position, selection in variant.selections.items():
            previous = selection.entry
            entry = available.get(previous.entry_id) if previous else None
            targets[variant_id, position] = entry if entry and entry.position == position and entry.material == previous.material else None
    _request_change(work, PendingChange(target_id, targets))


def _pending_change(work: Workspace):
    change = work.pending
    if change is None:
        return
    with st.container(border=True):
        st.markdown("**Aktive Sonderpreise beim Wechsel**")
        names = _variant_labels(work)
        decisions = {
            (variant_id, position): st.radio(
                f"{names[variant_id]} · {position.value}", (SwitchDecision.KEEP, SwitchDecision.RESET), index=None,
                format_func=lambda option: option.value, horizontal=True,
                key=f"decision-{work.widget_revision}-{variant_id}-{position.name}",
            )
            for variant_id, position in change.entries if _selection(work, position, variant_id).special_active
        }
        apply_col, cancel_col = st.columns(2)
        if apply_col.button("Wechsel übernehmen", type="primary", disabled=any(value is None for value in decisions.values())):
            _apply_change(work, change, decisions)
            work.pending = None
            work.widget_revision += 1
            st.rerun()
        if cancel_col.button("Abbrechen", key="cancel-switch"):
            work.pending = None
            work.widget_revision += 1
            st.rerun()


def _download_catalog(store: CatalogStore, catalog_id: str) -> bytes:
    with TemporaryDirectory(prefix="Katalog-") as temporary:
        path = Path(temporary) / "Katalog.db"
        store.export_catalog(catalog_id, path)
        return path.read_bytes()


def _upload_catalog(store: CatalogStore, contents: bytes):
    with TemporaryDirectory(prefix="Katalog-") as temporary:
        path = Path(temporary) / "Katalog.db"
        path.write_bytes(contents)
        return store.import_catalog(path)


def _sync_edited_entry(work: Workspace, entry: CatalogEntry):
    for variant in work.variants.values():
        current = variant.selections.get(entry.position)
        if current and current.entry and current.entry.entry_id == entry.entry_id:
            variant.selections[entry.position] = replace(current, entry=entry)


def _catalog_editor(work: Workspace, store: CatalogStore, catalog):
    with st.expander("Katalog verwalten"):
        saved_prices = catalog is not None and catalog.catalog_id == PROJECT_CATALOG_ID
        if catalog:
            with st.form("copy-catalog"):
                name = st.text_input("Name der Kopie")
                if st.form_submit_button("Katalog kopieren"):
                    try:
                        copy = store.copy_snapshot(catalog, name) if saved_prices else store.copy_catalog(catalog.catalog_id, name)
                    except CatalogError as error:
                        st.error(str(error))
                    else:
                        work.notice = f"«{copy.title}» wurde erstellt und kann ausgewählt werden."
                        work.widget_revision += 1
                        st.rerun()
        if catalog and not catalog.is_standard and not saved_prices:
            entries = {entry.entry_id: entry for entry in catalog.entries}
            chosen = st.selectbox(
                "Eintrag bearbeiten", list(entries), index=None, placeholder="Eintrag auswählen",
                format_func=lambda key: f"{entries[key].position.value} · {entries[key].material} · {key}",
                key=f"edit-catalog-{catalog.catalog_id}",
            )
            if chosen is not None:
                current = entries[chosen]
                with st.form(f"edit-entry-{catalog.catalog_id}-{chosen}"):
                    material = st.text_input("Material / System", value=current.material)
                    price = st.text_input("Netto-Einheitspreis in CHF", value=format(current.net_price, "f"))
                    note = st.text_input("Bemerkung", value=current.note or "")
                    if st.form_submit_button("Eintrag speichern"):
                        try:
                            changed = replace(current, material=material, net_price=_decimal(price, "Einheitspreis"), note=note or None)
                            store.update_entry(catalog.catalog_id, changed)
                        except ValueError as error:
                            st.error(str(error))
                        else:
                            _sync_edited_entry(work, changed)
                            work.notice = "Katalogeintrag gespeichert."
                            st.rerun()
            with st.form(f"new-entry-{catalog.catalog_id}", clear_on_submit=True):
                position = st.selectbox("Kostenposition für neuen Eintrag", list(POSITION_UNITS), format_func=lambda item: item.value)
                entry_id = st.text_input("Positions-ID")
                material = st.text_input("Neues Material / System")
                price = st.text_input("Netto-Einheitspreis des neuen Eintrags in CHF")
                note = st.text_input("Bemerkung zum neuen Eintrag")
                if st.form_submit_button("Eintrag hinzufügen"):
                    try:
                        entry = CatalogEntry(entry_id, position, material, POSITION_UNITS[position], _decimal(price, "Einheitspreis"), note or None)
                        store.add_entry(catalog.catalog_id, entry)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        work.notice = "Neuer Katalogeintrag gespeichert."
                        st.rerun()
            try:
                data = _download_catalog(store, catalog.catalog_id)
            except (OSError, CatalogError) as error:
                st.error(str(error))
            else:
                st.download_button("Eigene .db speichern", data, file_name="Preiskatalog.db", mime="application/vnd.sqlite3")
        file = st.file_uploader("Eigenen Katalog laden", type=("db",), key="catalog-upload")
        if file is not None and st.button("Katalog importieren"):
            try:
                imported = _upload_catalog(store, file.getvalue())
            except (OSError, CatalogError) as error:
                st.error(str(error))
            else:
                work.notice = f"«{imported.title}» wurde importiert und kann ausgewählt werden."
                work.widget_revision += 1
                st.rerun()


def _price_editor(work: Workspace, catalog, position: Position):
    variant_id = work.active_variant_id
    variant = work.active_variant
    if position == Position.LAND:
        with st.form(f"land-value-{work.signature}-{variant_id}"):
            field = st.text_input("Grundstücksbetrag in CHF", value="" if variant.land is None else format(variant.land, "f"))
            if st.form_submit_button("Grundstücksbetrag übernehmen"):
                try:
                    variant.land = _decimal(field, "Grundstücksbetrag", optional=True)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.rerun()
        return
    if catalog is None:
        st.caption("Wählt zuerst einen Preiskatalog.")
        return
    entries = {entry.entry_id: entry for entry in catalog.entries if entry.position == position}
    if not entries:
        st.caption("Für diese Position gibt es im gewählten Katalog noch keinen Eintrag.")
        return
    current = _selection(work, position)
    options = ["", *entries]
    current_id = current.entry.entry_id if current.entry else ""
    key = f"price-choice-{work.signature}-{variant_id}-{work.widget_revision}-{position.name}"

    def change_material():
        requested = st.session_state[key]
        if requested != current_id:
            _request_change(work, PendingChange(catalog.catalog_id, {(variant_id, position): entries.get(requested)}))

    st.selectbox(
        "Material / System", options, index=options.index(current_id) if current_id in options else 0,
        format_func=lambda item: f"{entries[item].material} · {_chf(entries[item].net_price)}/{entries[item].unit} · {item}" if item else "Eintrag auswählen",
        key=key, on_change=change_material, disabled=work.pending is not None,
    )
    if current.entry is None or work.pending is not None:
        return
    with st.form(f"special-{work.signature}-{variant_id}-{position.name}-{work.widget_revision}"):
        active = st.checkbox("Sonderpreis aktivieren", value=current.special_active)
        price = st.text_input("Sonderpreis in CHF pro Einheit", value="" if current.special_price is None else format(current.special_price, "f"))
        if st.form_submit_button("Sonderpreis übernehmen"):
            try:
                value = _decimal(price, "Sonderpreis", optional=True) if active else None
            except ValueError as error:
                st.error(str(error))
            else:
                variant.selections[position] = replace(current, special_active=active, special_price=value)
                st.rerun()


def _show_costs(work: Workspace, quantities: ModelQuantities, store: CatalogStore):
    st.subheader("Katalog und Kosten")
    catalogs = dict(store.list_catalogs())
    if work.catalog_snapshot is not None:
        catalogs[PROJECT_CATALOG_ID] = work.catalog_snapshot.title + " · gespeicherter Preisstand"
    labels = _distinct_labels(catalogs)
    catalog = _workspace_catalog(work, store, work.catalog_id)
    options = ["", *catalogs]
    key = f"catalog-{work.signature}-{work.widget_revision}"
    st.selectbox(
        "Preiskatalog für alle Varianten", options, index=options.index(work.catalog_id),
        format_func=lambda entry: labels.get(entry, "Katalog auswählen"),
        on_change=lambda: _choose_catalog(work, st.session_state[key], store),
        key=key, disabled=work.pending is not None,
    )
    if work.notice:
        st.success(work.notice)
        work.notice = ""
    _pending_change(work)
    if work.pending is None:
        _catalog_editor(work, store, catalog)
    if catalog and catalog.missing_positions:
        st.caption("Im Katalog fehlen Einträge für " + ", ".join(position.value for position in catalog.missing_positions) + ".")

    result = _costs_for_variant(work.active_variant, quantities, work.vat_rate)
    total = "Gesamtkosten inkl. MwSt." if result.status == Status.COMPLETE else "Unvollständige Zwischensumme inkl. MwSt."
    st.metric(total, _chf(result.gross) if result.net is not None else "Offen")
    st.caption(f"Netto {_chf(result.net)} · MwSt. {result.vat_rate.normalize():f} % {_chf(result.vat)}")
    with st.expander("Mehrwertsteuersatz"):
        with st.form("tax-rate"):
            entered = st.text_input("Mehrwertsteuersatz in Prozent", value=format(work.vat_rate, "f"))
            if st.form_submit_button("Steuersatz übernehmen"):
                try:
                    work.vat_rate = _decimal(entered, "Mehrwertsteuersatz")
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.rerun()

    for item in result.positions:
        position = item.position
        active = work.position == position
        with st.container(border=True):
            st.button(
                position.value, key=f"position-{position.name}", width="stretch",
                type="primary" if active else "secondary",
                on_click=setattr, args=(work, "position", position),
            )
            if position == Position.LAND:
                st.write(f"Pauschal · {_chf(item.net)}")
            else:
                quantity = _quantity_label(item.quantity, item.unit)
                per_unit = _chf(item.unit_price) if item.unit_price is None else f"{_chf(item.unit_price)}/{item.unit}"
                st.write(f"{quantity} × {per_unit} · **{_chf(item.net)}**")
                chosen = _selection(work, position)
                if chosen.entry:
                    suffix = " · Sonderpreis aktiv" if chosen.special_active else ""
                    st.caption(chosen.entry.material + suffix)
            if item.status != Status.COMPLETE:
                st.caption(item.status.value + (" · Menge unvollständig" if item.quantity_incomplete and item.status == Status.OPEN else ""))
            if active:
                _price_editor(work, catalog, position)


def _current_workspace() -> Workspace | None:
    work = st.session_state.get("ifc_workspace")
    if work is None:
        return work
    if not hasattr(work.model, "project_guid"):
        uploaded = st.session_state.get("ifc-upload")
        original = uploaded.getvalue() if uploaded is not None else None
        if original is not None and sha256(original).hexdigest() == work.signature:
            work.model = model_quantities(open_ifc(original))
        else:
            work.model = IfcModel(work.model.schema, work.model.elements)
    if hasattr(work, "variants"):
        if not hasattr(work, "model_review"):
            work.model_review = []
        if not hasattr(work, "catalog_snapshot"):
            work.catalog_snapshot = None
        if not hasattr(work, "export_open"):
            work.export_open = False
            work.export_revision = 0
        return work
    pending = work.pending
    migrated = Workspace(
        work.signature, work.filename, work.model, work.meshes,
        wall_overrides=work.wall_overrides, details=work.details, position=work.position,
        catalog_id=work.catalog_id, variants={"initial": Variant("Variante 1", work.selections, work.land)},
        pending=PendingChange(pending.catalog_id, {("initial", position): entry for position, entry in pending.entries.items()})
        if pending is not None else None,
        widget_revision=work.widget_revision + 1, vat_rate=work.vat_rate, notice=work.notice,
    )
    st.session_state["ifc_workspace"] = migrated
    return migrated


def _install_project(work: Workspace, saved: SavedProject):
    _restore_project(work, saved)
    st.session_state["ifc_workspace"] = work
    st.session_state.pop("project_pending_model", None)
    st.session_state.pop("ifc_declined", None)
    st.session_state["ifc_upload_revision"] = st.session_state.get("ifc_upload_revision", 0) + 1
    st.session_state["project_upload_revision"] = st.session_state.get("project_upload_revision", 0) + 1
    st.session_state["project_notice"] = "Projekt geöffnet. Die gespeicherten Preise und Varianten wurden wiederhergestellt."
    st.rerun()


def _project_controls(store: CatalogStore):
    work = _current_workspace()
    pending = st.session_state.get("project_pending_model")
    revision = st.session_state.get("project_upload_revision", 0)
    with st.expander("Projekt speichern oder öffnen", expanded=pending is not None):
        if work is not None:
            if work.pending is not None:
                st.caption("Schliesst zuerst die laufende Sonderpreisentscheidung ab, um das Projekt zu speichern.")
            else:
                try:
                    contents = _save_project(work, store)
                except (ProjectError, CatalogError) as error:
                    st.caption(str(error))
                else:
                    st.download_button("Projekt speichern", contents, file_name="IFC-Kostenrechner-Projekt.json", mime="application/json")

        if pending is not None:
            candidate, saved = pending
            st.warning("Die gewählte IFC hat eine andere Projekt-GUID als die Projektdatei.")
            st.caption(f"Gespeichert: {saved.project_guid} · Gewählte IFC: {candidate.model.project_guid}")
            accept, cancel = st.columns(2)
            if accept.button("Andere IFC verwenden", type="primary"):
                _install_project(candidate, saved)
            if cancel.button("Öffnen abbrechen"):
                st.session_state.pop("project_pending_model", None)
                st.session_state["project_upload_revision"] = revision + 1
                st.session_state["project_notice"] = "Projektöffnung abgebrochen. Die bisherige Kalkulation bleibt aktiv."
                st.rerun()
            return

        project_file = st.file_uploader("Projektdatei (.json)", type=("json",), key=f"project-file-{revision}")
        model_file = st.file_uploader("Zugehörige IFC4-Datei", type=("ifc",), key=f"project-model-{revision}")
        if st.button("Projekt öffnen", disabled=project_file is None or model_file is None):
            try:
                saved = _read_project(project_file.getvalue())
                contents = model_file.getvalue()
                candidate = prepare_workspace(model_file.name, contents, sha256(contents).hexdigest())
                if candidate.model.project_guid is None:
                    raise ProjectError("Die gewählte IFC hat keine eindeutige, gültige Projekt-GUID. Bitte wählt eine andere Datei.")
            except (ProjectError, IfcImportError) as error:
                st.error(str(error))
                return
            if candidate.model.project_guid == saved.project_guid:
                _install_project(candidate, saved)
            else:
                st.session_state["project_pending_model"] = (candidate, saved)
                st.rerun()


def _upload_model():
    work = _current_workspace()
    revision = st.session_state.get("ifc_upload_revision", 0)
    key = "ifc-upload" if revision == 0 else f"ifc-upload-{revision}"
    uploaded = st.file_uploader("IFC4-Datei", type=("ifc",), key=key)
    if uploaded is None:
        st.session_state.pop("ifc_declined", None)
        return work
    contents = uploaded.getvalue()
    signature = sha256(contents).hexdigest()
    if work is not None:
        if signature == work.signature:
            st.session_state.pop("ifc_declined", None)
            return work
        if signature == st.session_state.get("ifc_declined"):
            return work
        st.warning("Soll das Modell ersetzt werden? Das lädt eine neue Kalkulation mit 0 CHF Grundstücksbetrag.")
        replace_col, cancel_col = st.columns(2)
        if cancel_col.button("Aktuelles Modell behalten"):
            st.session_state["ifc_declined"] = signature
            st.rerun()
        if not replace_col.button("IFC ersetzen", type="primary"):
            return work
    try:
        new_work = prepare_workspace(uploaded.name, contents, signature)
    except IfcImportError as error:
        st.error(str(error))
        return work
    st.session_state["ifc_workspace"] = new_work
    st.session_state.pop("ifc_declined", None)
    return new_work


def run():
    st.set_page_config(page_title="IFC-Kostenrechner", layout="wide")
    st.html("""
        <style>
          @media (min-width: 900px) {
            [data-testid="stColumn"]:has(.st-key-viewer-pinned) {
              position: sticky; top: 3.5rem; align-self: flex-start;
            }
          }
        </style>
    """)
    st.title("IFC-Kostenrechner")
    store = CatalogStore(PROJECT_DIR / "Materials.db")
    try:
        store.ensure_standard(PROJECT_DIR / "Standardpreiskatalog.xlsx")
    except CatalogError as error:
        st.warning(f"Standardpreiskatalog.xlsx konnte nicht automatisch eingerichtet werden. {error}")
    project_region = st.container()
    work = _current_workspace() if st.session_state.get("project_pending_model") is not None else _upload_model()
    with project_region:
        _project_controls(store)
    notice = st.session_state.pop("project_notice", None)
    if notice:
        st.info(notice)
    if work is None:
        st.caption("Wählt eine IFC4-Datei, um das Modell zu prüfen und Kosten zu berechnen.")
        return
    model = effective_model(work)
    quantities = summarize_quantities(model)
    if work.model_review:
        st.warning("Beim Abgleich von Projektdatei und IFC gibt es Bauteile zur Prüfung.")
        with st.expander("Modellabgleich anzeigen"):
            st.dataframe(work.model_review, hide_index=True)
    _variant_controls(work, quantities)
    left, right = st.columns([1.08, 1], gap="large")
    with left:
        with st.container(key="viewer-expanded" if work.details else "viewer-pinned"):
            show_viewer(work, model)
    with right:
        try:
            _show_costs(work, quantities, store)
        except CatalogError as error:
            st.error(str(error))

