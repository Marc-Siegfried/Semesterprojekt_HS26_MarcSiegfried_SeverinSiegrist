"""Geführte Streamlit-Oberfläche des IFC-Kostenrechners."""

from collections import Counter
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

import streamlit as st

from Catalog import Catalog, CatalogEntry, CatalogError, CatalogStore, POSITION_UNITS, Selection, SwitchDecision, switch_selection
from Cost_calculator import LUMP_SUMS, ModelQuantities, Position, PositionCost, Status, calculate_costs
from Export import ExportVariant, export_excel, export_pdf, export_pdf_zip
from Ifc_reader import IfcImportError
from Model_view import prepare_model, show_viewer
from Projects import Project, ProjectConflict, ProjectStore, Variant


PROJECT_DIR = Path(__file__).resolve().parent
# Die Nummern sind in den Projekten gespeichert. Schritt 2 (IFC-Modell) gehört heute zu Schritt 1.
STEPS = {
    0: ("Projekte", "home"), 1: ("Grundlagen", "menu_book"), 3: ("Kosten", "calculate"),
    4: ("Variantenvergleich", "bar_chart"), 5: ("Export", "download"),
}


def _quantity_label(value, unit: str) -> str:
    if value is None:
        return "Offen"
    return f"{value:.0f} Stück" if unit == "Stück" else f"{value:.2f} m²"


def _chf(value: Decimal | None) -> str:
    return "Offen" if value is None else f"CHF {value:,.2f}".replace(",", "’")


def _percent(value: Decimal) -> str:
    return f"{value.normalize():f} %"


def _plain(text: str) -> str:
    """Eingegebenen Text ohne Markdown-Wirkung anzeigen."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!$:~|<>])", r"\\\1", text)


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


def _distinct_labels(names: dict[str, str]) -> dict[str, str]:
    counts = Counter(names.values())
    return {key: f"{name} · {key[:8]}" if counts[name] > 1 else name for key, name in names.items()}


def _variant_labels(work: Project) -> dict[str, str]:
    return _distinct_labels({key: variant.name for key, variant in work.variants.items()})


def _costs_for_variant(variant: Variant, quantities: ModelQuantities, vat_rate: Decimal):
    prices = {}
    for position, selection in variant.selections.items():
        price = selection.price_selection()
        if price is not None:
            prices[position] = price
    return calculate_costs(quantities, prices, land_amount=variant.land, vat_rate=vat_rate)


def _position_quantity(item: PositionCost) -> str:
    return "Pauschalpreis" if item.position in LUMP_SUMS else _quantity_label(item.quantity, item.unit)


def _status_mark(status: Status) -> str:
    return ":green[■]" if status == Status.COMPLETE else ":orange[■]"


def _comparison_position(item: PositionCost, variant: Variant) -> str:
    selection = variant.selections.get(item.position)
    lines = [f"{_status_mark(item.status)} **{_chf(item.net)}**"]
    if selection and selection.entry:
        lines.append(_plain(selection.entry.material))
    if item.unit_price is not None:
        per_unit = f"{_chf(item.unit_price)} / {item.unit}"
        lines.append(per_unit + (" · Sonderpreis" if selection and selection.special_active else ""))
    return "  \n".join(lines)


def _missing(item: PositionCost) -> str:
    if item.position in LUMP_SUMS:
        return "Betrag fehlt" if item.net is None else ""
    reasons = []
    if item.unit_price is None:
        reasons.append("Material oder Preis fehlt")
    if item.quantity is None:
        reasons.append("Menge fehlt")
    elif item.quantity_incomplete:
        reasons.append("Menge unvollständig")
    return ", ".join(reasons)


# Farben und Rundungen stehen in .streamlit/config.toml. Hier steht nur, was Streamlit dort nicht anbietet.
APP_STYLE = """
<style>
  [data-testid="stApp"] {
    --bar-height: 3.5rem;
    --nav-width: 15rem;
    --ink: #262a1e;
    --olive: #6b7445;
    --olive-dark: #545c35;
    --bar: #f2f4ea;
    --hover: #e7ebd9;
    --active: #dce2c8;
    --rule: #d3d9c1;
  }

  /* Kopfzeile: Streamlit-Leiste (Deploy, Menü) und eigene Angaben in einer Zeile */
  [data-testid="stHeader"] {
    position: fixed; inset: 0 0 auto 0; width: 100%;
    height: var(--bar-height); min-height: var(--bar-height);
    background: var(--bar); border-bottom: 1px solid var(--rule);
  }
  .st-key-app-header {
    position: fixed; top: 0; left: 0; right: 9rem; width: auto; z-index: 999991;
    height: var(--bar-height); padding-inline: 1.25rem 0; flex-wrap: nowrap;
  }
  .st-key-app-header p { white-space: nowrap; }
  .st-key-app-brand p { font-weight: 700; color: var(--olive-dark); }
  .st-key-app-project { min-width: 0; flex-wrap: nowrap; }
  .st-key-app-project [data-testid="stMarkdownContainer"] p { overflow: hidden; text-overflow: ellipsis; }

  /* Linker Balken: feste Breite, immer offen */
  [data-testid="stSidebar"] {
    position: relative; top: var(--bar-height); height: calc(100% - var(--bar-height));
    width: var(--nav-width) !important; min-width: var(--nav-width) !important; max-width: var(--nav-width) !important;
    margin-left: 0 !important; transform: none !important; visibility: visible !important;
    border-right: 1px solid var(--rule);
  }
  [data-testid="stSidebarHeader"], [data-testid="stSidebarCollapseButton"],
  [data-testid="stExpandSidebarButton"], [data-testid="stSidebarResizeHandle"],
  div:has(> [data-testid="stSidebarResizeHandle"]) { display: none !important; }
  [data-testid="stSidebarContent"] { height: 100%; }
  [data-testid="stSidebarUserContent"] { padding: 1rem 0; }

  /* Seiteninhalt */
  [data-testid="stMain"] { scrollbar-gutter: stable; }
  [data-testid="stMainBlockContainer"] { padding: calc(var(--bar-height) + 1.75rem) 2.5rem 3rem; max-width: 100rem; }
  [class*="st-key-page-title"] { border-bottom: 2px solid var(--olive); padding-bottom: .5rem; min-height: 3.1rem; }
  [class*="st-key-page-title"] h1 { padding: 0; }
  /* Fixer Seitenkopf: bleibt beim Scrollen unter der Kopfzeile stehen */
  [data-testid="stLayoutWrapper"]:has(> .st-key-page-head) { position: sticky; top: var(--bar-height); z-index: 20; margin-top: -1.25rem; }
  .st-key-page-head { background: #fff; padding: 1.25rem 0 .6rem; border-bottom: 1px solid var(--rule); }
  .st-key-page-head:not(:has(.st-key-cost-summary, .st-key-compare-row-head)) { border-bottom: 0; padding-bottom: 0; }
  [data-testid="stMain"] h2, [data-testid="stMain"] h3 { color: var(--olive-dark); }

  /* Auswahlzeilen: Balken links und farbige Fläche */
  .st-key-sidebar-nav button, .st-key-project-list button, .st-key-cost-lines [class*="st-key-position-"] button {
    justify-content: flex-start; text-align: left; color: var(--ink);
    background: transparent; border: 0; border-left: 3px solid transparent;
    min-height: 2.1rem; padding: .3rem .65rem;
  }
  .st-key-sidebar-nav button > div, .st-key-project-list button > div,
  .st-key-cost-lines [class*="st-key-position-"] button > div { justify-content: flex-start; }
  .st-key-sidebar-nav button:disabled { opacity: .5; }
  .st-key-sidebar-nav button[kind="tertiary"]:not(:disabled):hover, .st-key-project-list button[kind="tertiary"]:hover,
  .st-key-cost-lines [class*="st-key-position-"] button[kind="tertiary"]:hover { background: var(--hover); color: var(--ink); }
  .st-key-sidebar-nav button[kind="primary"], .st-key-project-list button[kind="primary"],
  .st-key-cost-lines [class*="st-key-position-"] button[kind="primary"] {
    background: var(--active); color: var(--ink); border-left-color: var(--olive); font-weight: 650;
  }

  /* Projektliste */
  .st-key-project-list { max-width: 44rem; }
  .st-key-project-list button { border: 1px solid var(--rule); border-left: 3px solid var(--rule); min-height: 2.6rem; }
  .st-key-project-list button:hover { border-color: var(--olive); }
  .st-key-project-list button > div, .st-key-project-list button > div > span,
  .st-key-project-list button [data-testid="stMarkdownContainer"] { width: 100%; }
  .st-key-project-list button p { display: flex; align-items: baseline; gap: .75rem; width: 100%; }
  .st-key-project-list button p strong { min-width: 6rem; }
  .st-key-project-list button p > span:last-child { margin-left: auto; }

  /* Kostenseite */
  [class*="st-key-variant-tabs"] { border-bottom: 1px solid var(--rule); }
  [class*="st-key-variant-tabs"] [data-testid="stButton"] button {
    border: 0; border-bottom: 3px solid transparent; border-radius: 0; background: transparent; color: var(--ink); padding-inline: .75rem;
  }
  [class*="st-key-variant-tabs"] [data-testid="stButton"] button[kind="primary"] { border-bottom-color: var(--olive); font-weight: 650; }
  .st-key-cost-lines [class*="st-key-cost-item-"] { padding-block: .3rem .45rem; border-bottom: 1px solid var(--rule); }
  .st-key-cost-lines [data-testid="stHorizontalBlock"] { overflow: visible; }
  .st-key-cost-lines [data-testid="stCaptionContainer"] { padding-left: calc(.65rem + 3px); }

  /* Variantenvergleich */
  [class*="st-key-compare-row-"] { padding-block: .45rem; border-bottom: 1px solid var(--rule); }
  .st-key-compare-row-head { border: 0; padding-block: 0; }
  .st-key-compare-totals { margin-top: 2rem; border-top: 2px solid var(--olive); }
  .st-key-compare-row-gross { background: var(--active); }
  [class*="st-key-compare-"] [data-testid="stHorizontalBlock"] { overflow: visible; }
  [class*="st-key-compare-"] [data-testid="stColumn"] { padding-inline: .5rem; }
  [class*="st-key-compare-"] p { font-size: .9rem; }
</style>
"""


def _save(projects: ProjectStore, work: Project, revision: int, *, step: int | None = None):
    if step is not None:
        work.step = step
    projects.save(work, revision)
    st.rerun()


def _open(project_id: str):
    st.query_params.from_dict({"projekt": project_id})
    st.rerun()


def _close_project():
    st.query_params.clear()
    st.rerun()


def _navigation(projects: ProjectStore, work: Project | None, revision: int, open_step: int):
    last_step = 0
    if work is not None:
        last_step = max(STEPS) if work.catalog_id and work.ifc_digest else 1
    with st.sidebar.container(key="sidebar-nav", gap=None):
        for step, (label, icon) in STEPS.items():
            active = step == open_step
            if st.button(
                label, key=f"step-{step}", icon=f":material/{icon}:", width="stretch",
                disabled=step > last_step, type="primary" if active else "tertiary",
            ) and not active:
                if step == 0:
                    # Das Projekt bleibt offen, damit ein Klick im Balken direkt zurückführt.
                    st.query_params["seite"] = "projekte"
                    st.rerun()
                elif work is not None:
                    st.query_params.pop("seite", None)
                    if step == work.step:
                        st.rerun()
                    _save(projects, work, revision, step=step)


def _header(projects: ProjectStore, work: Project | None, revision: int):
    with st.container(key="app-header", horizontal=True, vertical_alignment="center", gap="small"):
        with st.container(key="app-brand", width=244):
            st.markdown("IFC-Baukostenrechner")
        with st.container(key="app-project", horizontal=True, vertical_alignment="center", gap="small"):
            if work is not None:
                st.markdown(f"**{_plain(work.number)}** · {_plain(work.name)}", width="content")
                st.markdown(f":gray[MwSt. {_percent(work.vat_rate)}]", width="content")
                _project_fields(projects, work, revision)
        _app_settings(projects)


def _page_title(title: str, key: str = "page-title"):
    row = st.container(key=key, horizontal=True, horizontal_alignment="distribute", vertical_alignment="center")
    row.title(title, anchor=False, width="content")
    return row


def _popover(label: str, key: str, **options):
    """Aufklappfenster, das sich nach dem Speichern mit _close_popover schliesst."""
    if st.session_state.pop(f"close-{key}", False):
        st.session_state[key] = False
    return st.popover(label, key=key, on_change="rerun", **options)


def _close_popover(key: str):
    st.session_state[f"close-{key}"] = True


def _project_fields(projects: ProjectStore, work: Project, revision: int):
    with _popover("Projektdaten", "project-popover", icon=":material/edit:", type="tertiary"):
        with st.form(f"project-data-{work.id}", border=False):
            number = st.text_input("Projektnummer", value=work.number)
            name = st.text_input("Projektname", value=work.name)
            vat = st.text_input("MwSt. in Prozent", value=format(work.vat_rate, "f"))
            if st.form_submit_button("Projektdaten speichern", type="primary"):
                try:
                    rate = _decimal(vat, "Mehrwertsteuersatz")
                    if not (number.strip() and name.strip()):
                        raise ValueError("Gebt eine Projektnummer und einen Projektnamen ein.")
                except ValueError as error:
                    st.error(str(error))
                else:
                    work.number, work.name, work.vat_rate = number.strip(), name.strip(), rate
                    _close_popover("project-popover")
                    _save(projects, work, revision)


def _app_settings(projects: ProjectStore):
    with st.popover("App-Einstellungen", icon=":material/settings:", type="tertiary"):
        with st.form("app-settings", border=False):
            value = st.text_input("Standard-MwSt. für neue Projekte in Prozent", value=format(projects.default_vat(), "f"))
            if st.form_submit_button("Standard speichern", type="primary"):
                try:
                    projects.set_default_vat(_decimal(value, "Mehrwertsteuersatz"))
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.success("Standard gespeichert.")


def _project_list(projects: ProjectStore, catalogs: CatalogStore, open_id: str | None):
    with _page_title("Projekte"):
        with st.popover("Neues Projekt", icon=":material/add:", type="primary"):
            with st.form("new-project", border=False):
                number = st.text_input("Projektnummer")
                name = st.text_input("Projektname")
                if st.form_submit_button("Projekt erstellen", type="primary"):
                    if not (number.strip() and name.strip()):
                        st.error("Gebt eine Projektnummer und einen Projektnamen ein.")
                    else:
                        project, _ = projects.create(number.strip(), name.strip())
                        _open(project.id)
    saved = projects.list()
    titles = dict(catalogs.list_catalogs())
    if not saved:
        st.caption("Auf diesem Rechner sind noch keine Projekte gespeichert.")
    with st.container(key="project-list", gap="xsmall"):
        for project in saved:
            catalog = _plain(titles.get(project["catalog_id"], "Kein Preiskatalog"))
            label = f"**{_plain(project['number'])}** {_plain(project['name'])} :gray[{catalog}]"
            if st.button(label, key=f"open-{project['id']}", width="stretch",
                         type="primary" if project["id"] == open_id else "tertiary"):
                _open(project["id"])


def _cost_summary(work: Project, quantities: ModelQuantities):
    variant = work.active_variant
    assigned = sum(selection.entry is not None for selection in variant.selections.values()) + (variant.land is not None)
    result = _costs_for_variant(variant, quantities, work.vat_rate)
    status = "Total inkl. MwSt." if result.status == Status.COMPLETE else "Zwischensumme inkl. MwSt."
    with st.container(key="cost-summary", horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        st.markdown(f"**{_plain(variant.name)}** · {assigned} von {len(Position)} Positionen definiert", width="content")
        st.markdown(f":gray[{status}] **{_chf(result.gross)}**", width="content")


def _variant_actions(projects: ProjectStore, work: Project, revision: int):
    labels = _variant_labels(work)
    with st.container(horizontal=True, gap="small", key="variant-tabs-cost"):
        for variant_id, label in labels.items():
            active = work.active_variant_id == variant_id
            if st.button(label, key=f"variant-{work.id}-{variant_id}", type="primary" if active else "tertiary"):
                if not active:
                    work.active_variant_id = variant_id
                    _save(projects, work, revision)
        with _popover("＋", "variant-popover", help="Neue Variante erstellen", type="tertiary"):
            with st.form(f"variant-add-{work.id}", border=False):
                name = st.text_input("Variantenname")
                source = st.selectbox("Werte übernehmen von", ["", *labels],
                                      format_func=lambda value: labels[value] if value else "Leere Variante")
                if st.form_submit_button("Variante erstellen", type="primary"):
                    if not name.strip():
                        st.error("Gebt einen Variantennamen ein.")
                    else:
                        original = work.variants.get(source)
                        variant = Variant(name.strip(), original.selections.copy(), original.land) if original else Variant(name.strip())
                        work.active_variant_id = uuid4().hex
                        work.variants[work.active_variant_id] = variant
                        _close_popover("variant-popover")
                        _save(projects, work, revision)


def _match_catalog(work: Project, target: Catalog) -> list[tuple[str, Position, Selection, CatalogEntry | None]]:
    available = {(entry.position, entry.material_id, entry.unit): entry for entry in target.entries}
    matches = []
    for variant_id, variant in work.variants.items():
        for position, selection in variant.selections.items():
            if selection.entry:
                key = (position, selection.entry.material_id, selection.entry.unit)
                matches.append((variant_id, position, selection, available.get(key)))
    return matches


def _apply_catalog(work: Project, target: Catalog, matches):
    for variant in work.variants.values():
        variant.selections.clear()
    for variant_id, position, previous, entry in matches:
        if entry is not None:
            work.variants[variant_id].selections[position] = replace(previous, catalog_id=target.catalog_id, entry=entry)
    work.catalog_id = target.catalog_id


def _catalog_editor(catalogs: CatalogStore, catalog: Catalog):
    if catalog.is_standard:
        return
    entries = {entry.entry_id: entry for entry in catalog.entries}
    edit, add = st.tabs(("Eintrag bearbeiten", "Eintrag hinzufügen"))
    with edit:
        if entries:
            selected = st.selectbox(
                "Eintrag", entries, index=None, placeholder="Eintrag auswählen",
                format_func=lambda key: f"{entries[key].position.value} · {entries[key].material}",
                key=f"catalog-entry-{catalog.catalog_id}",
            )
            if selected:
                entry = entries[selected]
                with st.form(f"edit-entry-{catalog.catalog_id}-{selected}", border=False):
                    material = st.text_input("Material oder System", value=entry.material)
                    price = st.text_input("Einheitspreis exkl. MwSt. in CHF", value=format(entry.net_price, "f"))
                    note = st.text_input("Bemerkung", value=entry.note or "")
                    if st.form_submit_button("Eintrag speichern"):
                        try:
                            catalogs.update_entry(catalog.catalog_id, replace(entry, material=material, net_price=_decimal(price, "Einheitspreis"), note=note or None))
                        except ValueError as error:
                            st.error(str(error))
                        else:
                            st.rerun()
        else:
            st.caption("Dieser Katalog hat noch keine Einträge.")
    with add:
        position = st.selectbox("Kostenposition", list(POSITION_UNITS), key=f"new-entry-position-{catalog.catalog_id}")
        available = {}
        used = {entry.material_id for entry in entries.values() if entry.position == position}
        for catalog_id, _ in catalogs.list_catalogs():
            for entry in catalogs.get_catalog(catalog_id).entries:
                if entry.position == position and entry.material_id not in used:
                    available.setdefault(entry.material_id, entry)
        reuse = st.selectbox("Material übernehmen", ["", *available],
                             format_func=lambda key: f"{available[key].material} · {key[:12]}" if key else "Neues Material erfassen",
                             key=f"reuse-{catalog.catalog_id}-{position.name}")
        existing = available.get(reuse)
        with st.form(f"add-entry-{catalog.catalog_id}-{position.name}-{reuse}", clear_on_submit=True, border=False):
            material = st.text_input("Material oder System", value=existing.material if existing else "")
            price = st.text_input(f"Einheitspreis exkl. MwSt. in CHF pro {POSITION_UNITS[position]}", value=format(existing.net_price, "f") if existing else "")
            note = st.text_input("Bemerkung", value=existing.note or "" if existing else "")
            if st.form_submit_button("Eintrag hinzufügen"):
                try:
                    entry = CatalogEntry(uuid4().hex, position, material, POSITION_UNITS[position], _decimal(price, "Einheitspreis"),
                                         note or None, existing.material_id if existing else "")
                    catalogs.add_entry(catalog.catalog_id, entry)
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.rerun()


def _catalog_step(projects: ProjectStore, catalogs: CatalogStore, work: Project, revision: int):
    labels = _distinct_labels(dict(catalogs.list_catalogs()))
    key = f"choose-catalog-{work.id}"
    options = ["", *labels]
    created = st.session_state.pop(f"created-catalog-{work.id}", None)
    if created or key not in st.session_state:
        st.session_state[key] = created or work.catalog_id
    with _page_title("Preiskatalog", "page-title-catalog"), _popover("Neuer Katalog", "catalog-popover", icon=":material/add:", type="primary"):
        with st.form(f"new-catalog-{work.id}", border=False):
            title = st.text_input("Katalogname")
            copy_id = st.selectbox("Vorlage", options, format_func=lambda value: labels[value] if value else "Leerer Katalog")
            if st.form_submit_button("Katalog erstellen", type="primary"):
                try:
                    created = catalogs.copy_catalog(copy_id, title) if copy_id else catalogs.create_catalog(title)
                except CatalogError as error:
                    st.error(str(error))
                else:
                    st.session_state[f"created-catalog-{work.id}"] = created.catalog_id
                    _close_popover("catalog-popover")
                    st.rerun()
    target_id = st.selectbox("Katalog für alle Varianten", options,
                             format_func=lambda value: labels[value] if value else "Katalog auswählen", key=key)
    if target_id:
        target = catalogs.get_catalog(target_id)
        if target_id != work.catalog_id:
            matches = _match_catalog(work, target)
            if work.catalog_id and matches:
                st.subheader("Vorschau Katalogwechsel")
                variants = _variant_labels(work)
                for variant_id, position, previous, entry in matches:
                    old = previous.entry.material
                    if entry is None:
                        outcome = f"Offen · {old}"
                    else:
                        price = previous.special_price if previous.special_active else entry.net_price
                        kind = "Sonderpreis" if previous.special_active else "Katalogpreis"
                        outcome = f"Übernommen · {entry.material} · {_chf(price)} / {entry.unit} ({kind})"
                    st.write(f"{variants[variant_id]} · {position.value} · {outcome}")
            if st.button("Katalog für Projekt übernehmen", type="primary"):
                _apply_catalog(work, target, matches)
                _save(projects, work, revision)
        if target.missing_positions:
            st.caption("Katalogeinträge fehlen für " + ", ".join(position.value for position in target.missing_positions) + ".")
        _catalog_editor(catalogs, target)


def _ifc_step(projects: ProjectStore, work: Project, revision: int):
    _page_title("IFC-Modell", "page-title-ifc")
    imported = st.session_state.pop(f"imported-ifc-{work.id}", None)
    if imported:
        st.success(f"«{_plain(imported)}» wurde importiert.", icon=":material/check_circle:")
    if work.ifc_digest:
        st.write(f"**Gespeichertes Modell** · {_plain(work.ifc_name)}")
        st.caption(f"IFC-Projekt-GUID {work.ifc_guid or 'offen'}")
    file = st.file_uploader("IFC-Datei", type="ifc", key=f"ifc-upload-{work.id}-{work.ifc_digest}")
    if file is not None and st.button("IFC ersetzen" if work.ifc_digest else "IFC importieren", type="primary"):
        try:
            contents = file.getvalue()
            with st.spinner("IFC-Modell und Mengen werden gelesen …"):
                viewer, _ = prepare_model(contents)
                digest = projects.store_ifc(work.id, contents)
        except (IfcImportError, OSError) as error:
            st.error(str(error))
            return
        work.ifc_digest, work.ifc_name, work.ifc_guid = digest, file.name, viewer.model.project_guid
        st.session_state[f"imported-ifc-{work.id}"] = file.name
        _save(projects, work, revision)


def _price_editor(projects: ProjectStore, work: Project, revision: int, catalog: Catalog, position: Position):
    variant = work.active_variant
    key = f"{work.id}-{work.active_variant_id}-{position.name}-{revision}"
    if position == Position.LAND:
        with st.form(f"land-{key}", border=False):
            value = st.text_input("Grundstücksbetrag in CHF", value=format(variant.land, "f") if variant.land is not None else "")
            if st.form_submit_button("Betrag speichern"):
                try:
                    variant.land = _decimal(value, "Grundstücksbetrag", optional=True)
                except ValueError as error:
                    st.error(str(error))
                else:
                    _save(projects, work, revision)
        return
    entries = {entry.entry_id: entry for entry in catalog.entries if entry.position == position}
    if not entries:
        st.caption("Für diese Position fehlen Katalogeinträge.")
        return
    current = variant.selections.get(position, Selection(position, catalog.catalog_id))
    current_id = current.entry.entry_id if current.entry else ""
    options = ["", *entries]
    requested = st.selectbox(
        "Material / System", options, index=options.index(current_id),
        format_func=lambda item: f"{entries[item].material} · {_chf(entries[item].net_price)} / {entries[item].unit}" if item else "Offen",
        key=f"price-{key}",
    )
    if requested != current_id:
        decision = None
        if current.special_active:
            if not requested:
                options = (SwitchDecision.RESET, SwitchDecision.CANCEL)
            else:
                options = (SwitchDecision.KEEP, SwitchDecision.RESET, SwitchDecision.CANCEL)
            decision = st.radio("Sonderpreis beim Materialwechsel", options, index=None, horizontal=True)
            if not st.button("Materialwechsel bestätigen", disabled=decision is None, key=f"confirm-{key}"):
                return
        variant.selections[position] = switch_selection(current, catalog.catalog_id, entries.get(requested), decision)
        _save(projects, work, revision)
    if current.entry:
        with _popover("Sonderpreis" + (" aktiv" if current.special_active else ""), "special-popover"):
            with st.form(f"special-{key}", border=False):
                active = st.checkbox("Sonderpreis verwenden", value=current.special_active)
                default = format(current.special_price, "f") if current.special_price is not None else ""
                value = st.text_input(f"Sonderpreis exkl. MwSt. in CHF pro {current.entry.unit}", value=default)
                if st.form_submit_button("Sonderpreis speichern"):
                    try:
                        price = _decimal(value, "Sonderpreis") if active else None
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        variant.selections[position] = replace(current, special_active=active, special_price=price)
                        _close_popover("special-popover")
                        _save(projects, work, revision)


def _cost_step(projects, work, revision, catalog, viewer, quantities):
    with st.container(key="page-head"):
        _page_title(STEPS[3][0])
        _variant_actions(projects, work, revision)
        _cost_summary(work, quantities)
    left, right = st.columns((1, 1.45), gap="large")
    with left:
        st.subheader("Berechnung", anchor=False)
        st.caption(f"{catalog.title} · Einheitspreise exkl. MwSt.")
        result = _costs_for_variant(work.active_variant, quantities, work.vat_rate)
        if quantities.has_unclassified_walls:
            st.caption("Bei Wänden mit fehlender IFC-Zuordnung sind die berechneten Flächen unvollständig.")
        with st.container(key="cost-lines", gap=None):
            for item in result.positions:
                position = item.position
                active = work.position == position
                with st.container(key=f"cost-item-{position.name}", gap=None):
                    name, amount = st.columns((1.75, 1), vertical_alignment="center", wrap=False)
                    if name.button(
                        position.value, key=f"position-{position.name}", width="stretch",
                        type="primary" if active else "tertiary",
                    ):
                        work.position = None if active else position
                        _save(projects, work, revision)
                    amount.markdown(f"**{_chf(item.net)}**", width="stretch", text_alignment="right")
                    details = [_position_quantity(item)]
                    selection = work.active_variant.selections.get(position)
                    if selection and selection.entry:
                        details.append(selection.entry.material)
                    if item.unit_price is not None:
                        details.append(f"{_chf(item.unit_price)} / {item.unit}")
                    if item.status != Status.COMPLETE:
                        details.append(item.status.value)
                    if details:
                        st.caption(" · ".join(details))
                    if active:
                        _price_editor(projects, work, revision, catalog, position)
    with right:
        show_viewer(work.ifc_name, work.ifc_digest, viewer, None if work.position == Position.LAND else work.position)


def _variant_choice(work: Project, page: str) -> list[str]:
    """Reiter wie auf der Kostenseite, aber mit mehreren aktiven Varianten."""
    labels = _variant_labels(work)
    hidden = st.session_state.setdefault(f"{page}-hidden-{work.id}", set())
    with st.container(horizontal=True, gap="small", key=f"variant-tabs-{page}"):
        for variant_id, label in labels.items():
            if st.button(label, key=f"variant-{page}-{work.id}-{variant_id}",
                         type="tertiary" if variant_id in hidden else "primary"):
                hidden.symmetric_difference_update({variant_id})
                st.rerun()
    return [variant_id for variant_id in labels if variant_id not in hidden]


def _comparison_row(key: str, cells: list[str]):
    with st.container(key=f"compare-row-{key}"):
        for column, text in zip(st.columns((1.6, 1, *[1.6] * (len(cells) - 2)), gap="small", wrap=False), cells, strict=True):
            column.markdown(text)


def _comparison_step(work: Project, quantities: ModelQuantities):
    labels = _variant_labels(work)
    with st.container(key="page-head"):
        _page_title(STEPS[4][0])
        selected = _variant_choice(work, "compare")
        if selected:
            _comparison_row("head", ["**Kostenposition**", "**Menge**", *(f"**{_plain(labels[key])}**" for key in selected)])
    if not selected:
        st.caption("Wählt oben mindestens eine Variante.")
        return
    results = [_costs_for_variant(work.variants[key], quantities, work.vat_rate) for key in selected]
    with st.container(key="compare-positions", gap=None):
        for index, item in enumerate(results[0].positions):
            quantity = _position_quantity(item)
            if item.position not in LUMP_SUMS and item.quantity_incomplete and item.quantity is not None:
                quantity += " · unvollständig"
            _comparison_row(item.position.name, [item.position.value, quantity, *(
                _comparison_position(result.positions[index], work.variants[key]) for key, result in zip(selected, results, strict=True)
            )])
    with st.container(key="compare-totals", gap=None):
        _comparison_row("net", ["Total exkl. MwSt.", "", *(_chf(result.net) for result in results)])
        _comparison_row("vat", [f"MwSt. {_percent(work.vat_rate)}", "", *(_chf(result.vat) for result in results)])
        _comparison_row("gross", ["**Total inkl. MwSt.**", "", *(
            f"{_status_mark(result.status)} **{_chf(result.gross)}**" for result in results
        )])
    st.markdown(":green[■] :gray[vollständig]   :orange[■] :gray[unvollständig, der Betrag ist nur eine Zwischensumme]")
    incomplete = [(key, result) for key, result in zip(selected, results, strict=True) if result.status != Status.COMPLETE]
    if incomplete:
        st.subheader("Was noch fehlt", anchor=False)
        for column, (key, result) in zip(st.columns(max(len(incomplete), 3), gap="large"), incomplete):
            lines = [f"- {item.position.value}: {_missing(item)}" for item in result.positions if item.status != Status.COMPLETE]
            column.markdown(f"**{_plain(labels[key])}**\n\n" + "\n".join(lines))


def _export_step(work: Project, quantities: ModelQuantities):
    labels = _variant_labels(work)
    with st.container(key="page-head"):
        _page_title(STEPS[5][0])
        selected = _variant_choice(work, "export")
    if not selected:
        st.caption("Wählt oben mindestens eine Variante.")
        return
    reports = []
    for variant_id in selected:
        variant = work.variants[variant_id]
        reports.append(ExportVariant(
            labels[variant_id], _costs_for_variant(variant, quantities, work.vat_rate),
            {position: selection.entry.material for position, selection in variant.selections.items() if selection.entry},
            frozenset(position for position, selection in variant.selections.items() if selection.special_active),
        ))
    with st.container(horizontal=True, gap="small"):
        st.download_button("Excel herunterladen", export_excel(reports, work.ifc_name), file_name="IFC-Kostenvergleich.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", on_click="ignore")
        st.download_button("PDF zusammen", export_pdf(reports, work.ifc_name), file_name="IFC-Kostenvergleich.pdf",
                           mime="application/pdf", on_click="ignore", help="Alle ausgewählten Varianten in einem Dokument")
        st.download_button("PDF einzeln", export_pdf_zip(reports, work.ifc_name), file_name="IFC-Kostenvergleich-PDF.zip",
                           mime="application/zip", on_click="ignore", help="Ein Dokument pro ausgewählte Variante, als ZIP")


def _load_model(projects: ProjectStore, work: Project):
    key = (work.id, work.ifc_digest)
    if st.session_state.get("loaded-model-key") != key:
        with st.spinner("IFC-Modell wird geöffnet …"):
            viewer, quantities = prepare_model(projects.read_ifc(work))
        st.session_state["loaded-model"] = viewer, quantities
        st.session_state["loaded-model-key"] = key
    return st.session_state["loaded-model"]


def run():
    st.set_page_config(page_title="IFC-Baukostenrechner", layout="wide", initial_sidebar_state="expanded")
    st.html(APP_STYLE)
    projects = ProjectStore(PROJECT_DIR / ".ifc-projekte")
    catalogs = CatalogStore(PROJECT_DIR / "Materials.db")
    try:
        catalogs.ensure_standard(PROJECT_DIR / "Standardpreiskatalog.xlsx")
        project_id = st.query_params.get("projekt")
        work, revision, catalog = None, 0, None
        if project_id:
            data, revision = projects.load(project_id)
            catalog = catalogs.get_catalog(data["catalog_id"]) if data["catalog_id"] else None
            work = Project.from_data(data, catalog)
        show_list = work is None or st.query_params.get("seite") == "projekte"
        _header(projects, work, revision)
        _navigation(projects, work, revision, 0 if show_list else work.step)
        if show_list:
            _project_list(projects, catalogs, project_id)
            return
        viewer = quantities = None
        if work.ifc_digest and work.step >= 3:
            try:
                viewer, quantities = _load_model(projects, work)
            except (IfcImportError, OSError) as error:
                st.error(f"Das gespeicherte IFC-Modell kann nicht geöffnet werden. Importiert es unter «Grundlagen» erneut. {error}")
                return
        if work.step == 1:
            left, right = st.columns(2, gap="large")
            with left:
                _catalog_step(projects, catalogs, work, revision)
            with right:
                _ifc_step(projects, work, revision)
        elif work.step == 3:
            _cost_step(projects, work, revision, catalog, viewer, quantities)
        elif work.step == 4:
            _comparison_step(work, quantities)
        else:
            _export_step(work, quantities)
    except (CatalogError, ProjectConflict, OSError, sqlite3.Error) as error:
        st.error(str(error))
        if st.button("Zur Projektübersicht"):
            _close_project()
