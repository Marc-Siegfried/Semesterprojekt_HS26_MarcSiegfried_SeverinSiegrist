"""Gef?hrte Streamlit-Oberfl?che des IFC-Kostenrechners."""

from collections import Counter
from dataclasses import replace
from decimal import Decimal, InvalidOperation
from html import escape
from pathlib import Path
import sqlite3
from uuid import uuid4

import streamlit as st

from Catalog import Catalog, CatalogEntry, CatalogError, CatalogStore, POSITION_UNITS, Selection, SwitchDecision, switch_selection
from Cost_calculator import ModelQuantities, Position, PositionCost, Status, calculate_costs
from Export import ExportVariant, export_excel, export_pdf
from Ifc_reader import IfcImportError
from Model_view import prepare_model, show_viewer
from Projects import Project, ProjectConflict, ProjectStore, Variant


PROJECT_DIR = Path(__file__).resolve().parent
STEPS = ("Projekte", "Preiskatalog", "IFC-Modell", "Kosten", "Variantenvergleich", "Export")
STEP_ICONS = ("home", "menu_book", "upload_file", "calculate", "bar_chart", "download")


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


def _comparison_html(work: Project, quantities: ModelQuantities, selected: list[str]) -> str:
    labels = _variant_labels(work)
    totals = {key: _costs_for_variant(work.variants[key], quantities, work.vat_rate) for key in selected}
    columns = "".join(f"<th scope='col'>{escape(label)}</th>" for label in (labels[key] for key in selected))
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
      .variant-scroll {{ overflow-x: auto; border: 1px solid #86936d; border-radius: 10px; }}
      .variant-table {{ width: 100%; border-collapse: collapse; font-size: .9rem; }}
      .variant-table th, .variant-table td {{ min-width: 120px; padding: .65rem .8rem;
         text-align: left; vertical-align: top; border-bottom: 1px solid #86936d; }}
      .variant-table th:first-child {{ min-width: 165px; }}
      .variant-table thead th, .variant-total {{ background: #f5e0ad; color: #243124; }}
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


APP_SHELL = """
<style>
  [data-testid="stApp"] {
    --app-header-height: 4.35rem;
    --app-ink: #243124;
    --app-green: #607653;
    --app-mint: #a5d1a6;
    --app-cream: #fdf7d7;
    --app-sand: #f5e0ad;
    --app-rule: #dad8b6;
    --app-sidebar: #faf0d2;
  }
  .app-header {
    box-sizing: border-box;
    position: fixed;
    inset: 0 0 auto;
    z-index: 1000000;
    height: var(--app-header-height);
    padding-inline: clamp(1rem, 2.8vw, 2.5rem);
    display: grid;
    align-content: center;
    gap: .15rem;
    background: var(--app-cream);
    color: var(--app-ink);
    border-bottom: 1px solid var(--app-rule);
  }
  .app-header strong { font-size: 1.13rem; line-height: 1.25; }
  .app-header small {
    font-size: .78rem; color: #475640; line-height: 1.25;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  [data-testid="stApp"] [data-testid="stHeader"] { top: var(--app-header-height); }
  [data-testid="stApp"] [data-testid="stSidebar"] {
    top: var(--app-header-height);
    height: calc(100% - var(--app-header-height));
    background: var(--app-sidebar);
    border-inline-end: 1px solid var(--app-rule);
  }
  [data-testid="stSidebarUserContent"] { padding-inline: .625rem; }
  [data-testid="stSidebar"] [data-testid="stSidebarCollapseButton"] { visibility: visible; }
  [data-testid="stSidebarCollapseButton"] button { color: var(--app-ink); }
  [data-testid="stApp"] .stMainBlockContainer {
    padding: calc(var(--app-header-height) + 3.15rem) clamp(1rem, 5.5vw, 5rem) 4rem;
    max-width: 96rem;
  }
  .stMainBlockContainer h1 { font-size: clamp(1.85rem, 3vw, 2.35rem); }
  [data-testid="stSidebar"] .st-key-sidebar-nav { gap: .25rem; }
  .st-key-sidebar-nav button, .st-key-cost-lines [class*="st-key-position-"] button {
    justify-content: flex-start;
    text-align: left;
    white-space: normal;
    background: transparent;
    color: var(--app-ink);
    border: 0;
    border-inline-start: .18rem solid transparent;
    border-radius: .36rem;
  }
  .st-key-sidebar-nav button > div, .st-key-cost-lines [class*="st-key-position-"] button > div {
    justify-content: flex-start;
  }
  .st-key-sidebar-nav button {
    padding: .34rem .65rem;
    min-height: 2rem;
    font-weight: 450;
  }
  .st-key-sidebar-nav button p { font-size: .88rem; }
  .st-key-sidebar-nav button:disabled {
    color: #5f664f;
    opacity: .68;
  }
  .st-key-sidebar-nav button:not(:disabled):hover,
  .st-key-cost-lines [class*="st-key-position-"] button:hover {
    background: #e8edcd;
    color: var(--app-ink);
  }
  .st-key-sidebar-nav button[kind="primary"],
  .st-key-sidebar-nav button[kind="primary"]:hover,
  .st-key-cost-lines [class*="st-key-position-"] button[kind="primary"],
  .st-key-cost-lines [class*="st-key-position-"] button[kind="primary"]:hover {
    background: var(--app-mint);
    color: var(--app-ink);
    border-inline-start-color: var(--app-green);
    font-weight: 650;
  }
  .st-key-sidebar-nav button:focus-visible,
  .st-key-cost-lines [class*="st-key-position-"] button:focus-visible {
    outline: 2px solid var(--app-green);
    outline-offset: 2px;
  }
  .project-bar {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: .45rem 1.5rem;
    background: var(--app-cream); color: var(--app-ink); padding: .35rem 0 .7rem;
    border-bottom: 2px solid var(--app-sand);
  }
  .project-bar small { display: block; margin-top: .12rem; color: #475640; }
  .project-bar strong { font-size: .96rem; }
  .stElementContainer:has(.project-bar) {
    position: sticky;
    top: calc(var(--app-header-height) + 3.75rem);
    z-index: 3;
  }
  .st-key-variant-actions [data-testid="stButton"] button {
    border: 0; border-bottom: 2px solid transparent; border-radius: .25rem .25rem 0 0;
  }
  .st-key-variant-actions [data-testid="stButton"] button[kind="primary"] {
    background: var(--app-mint); color: var(--app-ink); border-bottom-color: var(--app-green);
  }
  .st-key-cost-lines [class*="st-key-cost-item-"] {
    padding-block: .3rem .45rem;
    border-bottom: 1px solid var(--app-rule);
  }
  .st-key-cost-lines [class*="st-key-position-"] button {
    min-height: 2rem; padding: .28rem .4rem;
  }
  @media (max-width: 620px) {
    [data-testid="stApp"] .stMainBlockContainer {
      padding-top: calc(var(--app-header-height) + 3rem);
    }
    .stElementContainer:has(.project-bar) { position: static; }
  }
</style>
<header class="app-header" role="banner">
  <strong>IFC-Baukostenrechner</strong>
  <small>IFC-Datei einlesen, Bauteile auswerten und Baukosten berechnen</small>
</header>
"""


def _save(projects: ProjectStore, work: Project, revision: int, *, step: int | None = None):
    if step is not None:
        work.step = step
    projects.save(work, revision)
    st.rerun()


def _open(project_id: str):
    st.query_params["projekt"] = project_id
    st.rerun()


def _show_projects():
    if "projekt" in st.query_params:
        del st.query_params["projekt"]
    st.rerun()


def _navigation(projects: ProjectStore, work: Project | None, revision: int):
    open_step = work.step if work else 0
    last_step = 0
    if work is not None:
        last_step = 1
        if work.catalog_id:
            last_step = len(STEPS) - 1 if work.ifc_digest else 2
    with st.sidebar.container(key="sidebar-nav", gap=None):
        for step, (label, icon) in enumerate(zip(STEPS, STEP_ICONS, strict=True)):
            active = step == open_step
            if st.button(
                label, key=f"step-{step}", icon=f":material/{icon}:", width="stretch",
                disabled=step > last_step, type="primary" if active else "tertiary",
            ) and not active:
                if step == 0:
                    _show_projects()
                elif work is not None:
                    _save(projects, work, revision, step=step)


def _project_fields(projects: ProjectStore, work: Project, revision: int):
    with st.popover("Projektdaten", icon=":material/edit:", type="tertiary"):
        with st.form(f"project-data-{work.id}"):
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
                    _save(projects, work, revision)


def _project_list(projects: ProjectStore):
    st.title("Projekte", anchor=False)
    with st.popover("App-Einstellungen", icon=":material/settings:", type="tertiary"):
        with st.form("app-settings"):
            value = st.text_input("Standard-MwSt. für neue Projekte in Prozent", value=format(projects.default_vat(), "f"))
            if st.form_submit_button("Standard speichern", type="primary"):
                try:
                    projects.set_default_vat(_decimal(value, "Mehrwertsteuersatz"))
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.success("Standard gespeichert.")
    with st.popover("Neues Projekt", icon=":material/add:"):
        with st.form("new-project"):
            number = st.text_input("Projektnummer")
            name = st.text_input("Projektname")
            if st.form_submit_button("Projekt erstellen", type="primary"):
                if not (number.strip() and name.strip()):
                    st.error("Gebt eine Projektnummer und einen Projektnamen ein.")
                else:
                    project, _ = projects.create(number.strip(), name.strip())
                    _open(project.id)
    saved = projects.list()
    if not saved:
        st.caption("Auf diesem Rechner sind noch keine Projekte gespeichert.")
    for project in saved:
        left, right = st.columns((5, 1), vertical_alignment="center")
        left.markdown(f"**{escape(project['number'])} · {escape(project['name'])}**")
        left.caption(f"{STEPS[project['step']]} · MwSt. {project['vat_rate']} %")
        if right.button("Öffnen", key=f"open-{project['id']}"):
            _open(project["id"])
        st.divider()


def _project_bar(work: Project, quantities: ModelQuantities | None):
    variant = work.active_variant
    assigned = sum(selection.entry is not None for selection in variant.selections.values()) + (variant.land is not None)
    total = "IFC-Modell fehlt"
    if quantities is not None:
        result = _costs_for_variant(variant, quantities, work.vat_rate)
        status = "inkl. MwSt." if result.status == Status.COMPLETE else "Zwischensumme inkl. MwSt."
        total = f"{_chf(result.gross)} · {status}"
    st.html(f"""
      <div class="project-bar" role="group" aria-label="Projektstand">
        <div><strong>{escape(work.number)} · {escape(work.name)}</strong>
        <small>MwSt. {work.vat_rate.normalize():f} %</small></div>
        <div><strong>{escape(variant.name)}</strong><small>{assigned} von {len(Position)} Positionen definiert</small></div>
        <div><strong>{escape(total)}</strong></div>
      </div>
    """)


def _variant_actions(projects: ProjectStore, work: Project, revision: int):
    labels = _variant_labels(work)
    with st.container(horizontal=True, gap="small", key="variant-actions"):
        for variant_id, label in labels.items():
            active = work.active_variant_id == variant_id
            if st.button(label, key=f"variant-{work.id}-{variant_id}", type="primary" if active else "tertiary"):
                if not active:
                    work.active_variant_id = variant_id
                    _save(projects, work, revision)
        with st.popover("＋", help="Neue Variante erstellen", type="tertiary"):
            with st.form(f"variant-add-{work.id}"):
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
    with st.expander(f"«{catalog.title}» bearbeiten"):
        if entries:
            selected = st.selectbox(
                "Eintrag bearbeiten", entries, index=None,
                format_func=lambda key: f"{entries[key].position.value} · {entries[key].material}",
                key=f"catalog-entry-{catalog.catalog_id}",
            )
            if selected:
                entry = entries[selected]
                with st.form(f"edit-entry-{catalog.catalog_id}-{selected}"):
                    material = st.text_input("Material oder System", value=entry.material)
                    price = st.text_input("Netto-Einheitspreis in CHF", value=format(entry.net_price, "f"))
                    note = st.text_input("Bemerkung", value=entry.note or "")
                    if st.form_submit_button("Eintrag speichern"):
                        try:
                            catalogs.update_entry(catalog.catalog_id, replace(entry, material=material, net_price=_decimal(price, "Einheitspreis"), note=note or None))
                        except ValueError as error:
                            st.error(str(error))
                        else:
                            st.rerun()
        st.markdown("**Eintrag hinzufügen**")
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
        with st.form(f"add-entry-{catalog.catalog_id}-{position.name}-{reuse}", clear_on_submit=True):
            material = st.text_input("Material oder System", value=existing.material if existing else "")
            price = st.text_input(f"Netto-Einheitspreis in CHF pro {POSITION_UNITS[position]}", value=format(existing.net_price, "f") if existing else "")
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
    target_id = st.selectbox("Katalog für alle Varianten", options,
                             format_func=lambda value: labels[value] if value else "Katalog auswählen", key=key)
    with st.popover("Neuen Katalog erstellen", icon=":material/add:"):
        with st.form(f"new-catalog-{work.id}"):
            title = st.text_input("Katalogname")
            copy_id = st.selectbox("Vorlage", options, format_func=lambda value: labels[value] if value else "Leerer Katalog")
            if st.form_submit_button("Katalog erstellen", type="primary"):
                try:
                    created = catalogs.copy_catalog(copy_id, title) if copy_id else catalogs.create_catalog(title)
                except CatalogError as error:
                    st.error(str(error))
                else:
                    st.session_state[f"created-catalog-{work.id}"] = created.catalog_id
                    st.rerun()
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
    if work.catalog_id and st.button("Weiter zum IFC-Modell", icon=":material/arrow_forward:"):
        _save(projects, work, revision, step=2)


def _ifc_step(projects: ProjectStore, work: Project, revision: int):
    if work.ifc_digest:
        st.write(f"**Gespeichertes Modell** · {work.ifc_name}")
        st.caption(f"IFC-Projekt-GUID {work.ifc_guid or 'offen'}")
        if st.button("Weiter zu Positionen und Kosten", type="primary", icon=":material/arrow_forward:"):
            _save(projects, work, revision, step=3)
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
        _save(projects, work, revision, step=3)


def _price_editor(projects: ProjectStore, work: Project, revision: int, catalog: Catalog, position: Position):
    variant = work.active_variant
    key = f"{work.id}-{work.active_variant_id}-{position.name}-{revision}"
    if position == Position.LAND:
        with st.form(f"land-{key}"):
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
        with st.popover("Sonderpreis" + (" aktiv" if current.special_active else "")):
            with st.form(f"special-{key}"):
                active = st.checkbox("Sonderpreis verwenden", value=current.special_active)
                default = format(current.special_price, "f") if current.special_price is not None else ""
                value = st.text_input(f"Netto-Sonderpreis in CHF pro {current.entry.unit}", value=default)
                if st.form_submit_button("Sonderpreis speichern"):
                    try:
                        price = _decimal(value, "Sonderpreis") if active else None
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        variant.selections[position] = replace(current, special_active=active, special_price=price)
                        _save(projects, work, revision)


def _cost_step(projects, work, revision, catalog, viewer, quantities):
    _variant_actions(projects, work, revision)
    if st.button("Variantenvergleich anzeigen", icon=":material/compare_arrows:", type="tertiary"):
        _save(projects, work, revision, step=4)
    left, right = st.columns((1.45, 1), gap="large")
    with right:
        st.subheader("Kalkulation")
        st.caption(f"{catalog.title} · Netto-Einheitspreise")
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
                    details = [] if position == Position.LAND else [_quantity_label(item.quantity, item.unit)]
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
    with left:
        show_viewer(work.ifc_name, work.ifc_digest, viewer, None if work.position == Position.LAND else work.position)


def _comparison_step(projects: ProjectStore, work: Project, revision: int, quantities: ModelQuantities):
    if st.button("Vergleich schliessen", icon=":material/close:", type="tertiary"):
        _save(projects, work, revision, step=3)
    labels = _variant_labels(work)
    selected = st.multiselect("Angezeigte Varianten", list(labels), default=list(labels), format_func=labels.__getitem__,
                              key=f"compare-{work.id}")
    if selected:
        st.html(_comparison_html(work, quantities, selected))


def _export_step(work: Project, quantities: ModelQuantities):
    labels = _variant_labels(work)
    selected = st.multiselect("Varianten für den Export", list(labels), default=[work.active_variant_id],
                              format_func=labels.__getitem__, key=f"export-{work.id}")
    if not selected:
        st.caption("Wählt mindestens eine Variante.")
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
        st.download_button("PDF herunterladen", export_pdf(reports, work.ifc_name), file_name="IFC-Kostenvergleich.pdf",
                           mime="application/pdf", on_click="ignore")


def _load_model(projects: ProjectStore, work: Project):
    key = (work.id, work.ifc_digest)
    if st.session_state.get("loaded-model-key") != key:
        with st.spinner("IFC-Modell wird geöffnet …"):
            viewer, quantities = prepare_model(projects.read_ifc(work))
        st.session_state["loaded-model"] = viewer, quantities
        st.session_state["loaded-model-key"] = key
    return st.session_state["loaded-model"]


def run():
    st.set_page_config(page_title="IFC-Baukostenrechner", layout="wide")
    st.html(APP_SHELL)
    projects = ProjectStore(PROJECT_DIR / ".ifc-projekte")
    catalogs = CatalogStore(PROJECT_DIR / "Materials.db")
    try:
        catalogs.ensure_standard(PROJECT_DIR / "Standardpreiskatalog.xlsx")
        project_id = st.query_params.get("projekt")
        if not project_id:
            _navigation(projects, None, 0)
            _project_list(projects)
            return
        data, revision = projects.load(project_id)
        catalog = catalogs.get_catalog(data["catalog_id"]) if data["catalog_id"] else None
        work = Project.from_data(data, catalog)
        _navigation(projects, work, revision)
        viewer = quantities = None
        if work.ifc_digest:
            try:
                viewer, quantities = _load_model(projects, work)
            except (IfcImportError, OSError) as error:
                st.error(f"Das gespeicherte IFC-Modell kann nicht geöffnet werden. {error}")
                if work.step >= 3:
                    if st.button("Zum IFC-Import"):
                        _save(projects, work, revision, step=2)
                    return
        with st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
            st.title(STEPS[work.step], anchor=False, width="content")
            if work.step != 4:
                _project_fields(projects, work, revision)
        _project_bar(work, quantities)
        if work.step == 1:
            _catalog_step(projects, catalogs, work, revision)
        elif work.step == 2:
            _ifc_step(projects, work, revision)
        elif work.step == 3:
            _cost_step(projects, work, revision, catalog, viewer, quantities)
        elif work.step == 4:
            _comparison_step(projects, work, revision, quantities)
        else:
            _export_step(work, quantities)
    except (CatalogError, ProjectConflict, OSError, sqlite3.Error) as error:
        st.error(str(error))
        if st.button("Zur Projektübersicht"):
            _show_projects()
