"""Preiskataloge einlesen, speichern und positionsbezogene Preise auswählen."""

import os
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path
from tempfile import mkstemp
from uuid import uuid4
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from Cost_calculator import Position, PriceSelection


STANDARD_ID = "standard"
STANDARD_SHEET = "Standardpreiskatalog"
EXCEL_HEADER = ("Positions-ID", "Kategorie", "Variante", "Einheit", "Einheitspreis (CHF)")
OPTIONAL_NOTE = "Bemerkung (optional)"
POSITION_UNITS = {position: "Stück" if position == Position.DOORS else "m²" for position in Position if position != Position.LAND}
APPLICATION_ID = 0x484C434B
FORMAT_VERSION = 1


class CatalogError(ValueError):
    pass


class SpecialPriceDecisionRequired(ValueError):
    pass


class SwitchDecision(StrEnum):
    KEEP = "Beibehalten"
    RESET = "Zurücksetzen"
    CANCEL = "Abbrechen"


def _required_text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CatalogError(f"{label} fehlt oder ist kein Text.")
    return value.strip()


def _price(value) -> Decimal:
    try:
        result = Decimal(str(value))
    except InvalidOperation as error:
        raise CatalogError("Der Einheitspreis muss eine Zahl ab 0 sein.") from error
    if not result.is_finite() or result < 0:
        raise CatalogError("Der Einheitspreis muss eine Zahl ab 0 sein.")
    return result


@dataclass(frozen=True)
class CatalogEntry:
    entry_id: str
    position: Position
    material: str
    unit: str
    net_price: Decimal
    note: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "entry_id", _required_text(self.entry_id, "Positions-ID"))
        object.__setattr__(self, "material", _required_text(self.material, "Material/System"))
        try:
            position = Position(self.position)
        except ValueError as error:
            raise CatalogError(f"Unbekannte Kostenposition «{self.position}».") from error
        expected_unit = POSITION_UNITS.get(position)
        if expected_unit is None:
            raise CatalogError(f"«{position}» hat keinen Einheitspreis im Katalog.")
        if self.unit != expected_unit:
            raise CatalogError(f"Für «{position}» gilt die Einheit «{expected_unit}».")
        if self.note is not None and not isinstance(self.note, str):
            raise CatalogError("Die Bemerkung muss Text sein.")
        object.__setattr__(self, "position", position)
        object.__setattr__(self, "net_price", _price(self.net_price))


@dataclass(frozen=True)
class Catalog:
    catalog_id: str
    title: str
    entries: tuple[CatalogEntry, ...]

    @property
    def is_standard(self) -> bool:
        return self.catalog_id == STANDARD_ID

    @property
    def missing_positions(self) -> tuple[Position, ...]:
        covered = {entry.position for entry in self.entries}
        return tuple(position for position in POSITION_UNITS if position not in covered)


@dataclass(frozen=True)
class Selection:
    position: Position
    catalog_id: str
    entry: CatalogEntry | None = None
    special_active: bool = False
    special_price: Decimal | None = None

    def __post_init__(self):
        if self.entry is not None and self.entry.position != self.position:
            raise CatalogError("Der Eintrag gehört zu einer anderen Kostenposition.")
        if self.special_price is not None:
            object.__setattr__(self, "special_price", _price(self.special_price))

    def price_selection(self) -> PriceSelection | None:
        if self.entry is None:
            return None
        return PriceSelection(self.entry.net_price, self.special_active, self.special_price)


def switch_selection(
    current: Selection,
    catalog_id: str,
    entry: CatalogEntry | None,
    decision: SwitchDecision | None = None,
) -> Selection:
    current_id = current.entry.entry_id if current.entry is not None else None
    entry_id = entry.entry_id if entry is not None else None
    changed = (current.catalog_id, current_id) != (catalog_id, entry_id)
    if changed and current.special_active:
        if decision is None:
            raise SpecialPriceDecisionRequired("Was soll mit dem aktiven Sonderpreis passieren?")
        decision = SwitchDecision(decision)
        if decision == SwitchDecision.CANCEL:
            return current
    keep = current.special_active and (not changed or decision == SwitchDecision.KEEP)
    return Selection(current.position, catalog_id, entry, keep, current.special_price if keep else None)


def read_standard_excel(path: str | Path) -> tuple[CatalogEntry, ...]:
    """Liest die im gelieferten Excel vereinbarten Spalten ab Zeile 7."""
    try:
        workbook = load_workbook(path, read_only=True, keep_links=False)
    except (OSError, BadZipFile, InvalidFileException, KeyError, ValueError) as error:
        raise CatalogError("Die Excel-Datei konnte nicht gelesen werden.") from error

    with closing(workbook):
        if STANDARD_SHEET not in workbook.sheetnames:
            raise CatalogError(f"Das Tabellenblatt «{STANDARD_SHEET}» fehlt.")
        sheet = workbook[STANDARD_SHEET]
        rows = sheet.iter_rows(min_row=7, max_col=6, values_only=True)
        header = next(rows, ())
        if header[:5] != EXCEL_HEADER or header[5] not in (None, OPTIONAL_NOTE):
            raise CatalogError("Zeile 7 enthält nicht die vereinbarten Spaltenüberschriften.")

        entries = []
        seen = set()
        errors = []
        for row_number, values in enumerate(rows, start=8):
            entry_id, position, material, unit, price, note = values
            if all(value is None for value in values):
                continue
            if isinstance(entry_id, str) and all(value is None for value in values[1:]):
                if entry_id.startswith(("Preisbezug:", "Bei abweichendem Leistungsumfang")):
                    continue
            try:
                if type(price) not in (int, float):
                    raise CatalogError("Der Einheitspreis muss als Excel-Zahl eingetragen sein.")
                entry = CatalogEntry(entry_id, position, material, unit, price, note)
                if entry.entry_id in seen:
                    raise CatalogError(f"Die Positions-ID «{entry.entry_id}» kommt mehrfach vor.")
            except CatalogError as error:
                errors.append(f"Zeile {row_number}: {error}")
            else:
                seen.add(entry.entry_id)
                entries.append(entry)
        if errors:
            raise CatalogError("\n".join(errors))
        if not entries:
            raise CatalogError("Der Standardpreiskatalog enthält keine Einträge.")
        return tuple(entries)


class CatalogStore:
    def __init__(self, path: str | Path = "Materials.db"):
        self.path = Path(path)

    @contextmanager
    def _connect(self, *, write: bool = False):
        target = self.path if write else self.path.resolve().as_uri() + "?mode=ro"
        try:
            with closing(sqlite3.connect(target, uri=not write)) as connection, connection:
                connection.execute("PRAGMA trusted_schema = OFF")
                connection.execute("PRAGMA foreign_keys = ON")
                connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                version = connection.execute("PRAGMA user_version").fetchone()[0]
                application = connection.execute("PRAGMA application_id").fetchone()[0]
                if write and version == application == 0 and not connection.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                    connection.execute("CREATE TABLE catalogs (id TEXT PRIMARY KEY, title TEXT NOT NULL)")
                    connection.execute("""CREATE TABLE entries (
                        catalog_id TEXT NOT NULL REFERENCES catalogs(id), entry_id TEXT NOT NULL,
                        position TEXT NOT NULL, material TEXT NOT NULL, unit TEXT NOT NULL,
                        net_price TEXT NOT NULL, note TEXT, PRIMARY KEY (catalog_id, entry_id)
                    )""")
                    connection.execute(f"PRAGMA user_version = {FORMAT_VERSION}")
                    connection.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                elif version != FORMAT_VERSION or application != APPLICATION_ID:
                    raise CatalogError("Die Datei hat kein unterstütztes Katalogformat.")
                yield connection
        except sqlite3.Error as error:
            raise CatalogError("Die Katalogdatei konnte nicht gelesen oder gespeichert werden.") from error

    @staticmethod
    def _get(connection: sqlite3.Connection, catalog_id: str) -> Catalog:
        row = connection.execute("SELECT title FROM catalogs WHERE id = ?", (catalog_id,)).fetchone()
        if row is None:
            raise CatalogError("Der gewählte Katalog wurde nicht gefunden.")
        entries = connection.execute("""SELECT entry_id, position, material, unit, net_price, note
            FROM entries WHERE catalog_id = ? ORDER BY rowid""", (catalog_id,))
        return Catalog(catalog_id, _required_text(row[0], "Katalogname"), tuple(CatalogEntry(*entry) for entry in entries))

    @staticmethod
    def _insert_entry(connection: sqlite3.Connection, catalog_id: str, entry: CatalogEntry):
        connection.execute("INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?, ?)", (
            catalog_id, entry.entry_id, entry.position.value, entry.material, entry.unit, str(entry.net_price), entry.note
        ))

    @classmethod
    def _insert(cls, connection: sqlite3.Connection, catalog: Catalog):
        connection.execute("INSERT INTO catalogs VALUES (?, ?)", (catalog.catalog_id, catalog.title))
        for entry in catalog.entries:
            cls._insert_entry(connection, catalog.catalog_id, entry)

    def import_standard(self, path: str | Path) -> Catalog:
        catalog = Catalog(STANDARD_ID, STANDARD_SHEET, read_standard_excel(path))
        with self._connect(write=True) as connection:
            exists = connection.execute("SELECT 1 FROM catalogs WHERE id = ?", (STANDARD_ID,)).fetchone()
            if exists:
                saved = self._get(connection, STANDARD_ID)
                if saved != catalog:
                    raise CatalogError("Der vorhandene Standardpreiskatalog ist unveränderlich.")
                return saved
            self._insert(connection, catalog)
        return catalog

    def ensure_standard(self, path: str | Path) -> None:
        """Importiert die mitgelieferte Vorlage einmalig in die lokale Datenbank."""
        with self._connect(write=True) as connection:
            installed = connection.execute("SELECT 1 FROM catalogs WHERE id = ?", (STANDARD_ID,)).fetchone()
            if installed is None:
                template = Catalog(STANDARD_ID, STANDARD_SHEET, read_standard_excel(path))
                self._insert(connection, template)

    def get_catalog(self, catalog_id: str) -> Catalog:
        with self._connect() as connection:
            return self._get(connection, catalog_id)

    def list_catalogs(self) -> tuple[tuple[str, str], ...]:
        if not self.path.exists():
            return ()
        with self._connect() as connection:
            return tuple(connection.execute("SELECT id, title FROM catalogs ORDER BY rowid"))

    def copy_catalog(self, catalog_id: str, title: str) -> Catalog:
        title = _required_text(title, "Katalogname")
        with self._connect(write=True) as connection:
            source = self._get(connection, catalog_id)
            copied = Catalog(uuid4().hex, title, source.entries)
            self._insert(connection, copied)
        return copied

    def copy_snapshot(self, snapshot: Catalog, title: str) -> Catalog:
        copied = Catalog(uuid4().hex, _required_text(title, "Katalogname"), snapshot.entries)
        with self._connect(write=True) as connection:
            self._insert(connection, copied)
        return copied

    @staticmethod
    def _require_editable(catalog_id: str):
        if catalog_id == STANDARD_ID:
            raise CatalogError("Der Standardpreiskatalog ist unveränderlich. Erstellt eine eigene Kopie.")

    def add_entry(self, catalog_id: str, entry: CatalogEntry):
        self._require_editable(catalog_id)
        with self._connect(write=True) as connection:
            catalog = self._get(connection, catalog_id)
            if any(saved.entry_id == entry.entry_id for saved in catalog.entries):
                raise CatalogError(f"Die Positions-ID «{entry.entry_id}» ist bereits vergeben.")
            self._insert_entry(connection, catalog_id, entry)

    def update_entry(self, catalog_id: str, entry: CatalogEntry):
        self._require_editable(catalog_id)
        with self._connect(write=True) as connection:
            cursor = connection.execute("""UPDATE entries SET position = ?, material = ?, unit = ?, net_price = ?, note = ?
                WHERE catalog_id = ? AND entry_id = ?""", (
                entry.position.value, entry.material, entry.unit, str(entry.net_price), entry.note, catalog_id, entry.entry_id
            ))
            if cursor.rowcount != 1:
                raise CatalogError(f"Die Positions-ID «{entry.entry_id}» wurde nicht gefunden.")

    def export_catalog(self, catalog_id: str, path: str | Path):
        self._require_editable(catalog_id)
        catalog, target = self.get_catalog(catalog_id), Path(path)
        handle, filename = mkstemp(prefix=".katalog-", suffix=".db", dir=target.parent)
        os.close(handle)
        temporary = Path(filename)
        try:
            with CatalogStore(temporary)._connect(write=True) as connection:
                self._insert(connection, catalog)
            try:
                os.link(temporary, target)
            except FileExistsError as error:
                raise CatalogError("Am Ziel liegt bereits eine Datei mit diesem Namen.") from error
        finally:
            temporary.unlink(missing_ok=True)

    def import_catalog(self, path: str | Path) -> Catalog:
        with CatalogStore(path)._connect() as connection:
            rows = connection.execute("SELECT id FROM catalogs").fetchmany(2)
            if len(rows) != 1 or rows[0][0] == STANDARD_ID:
                raise CatalogError("Die Datei muss genau einen eigenen Katalog enthalten.")
            source = self._get(connection, rows[0][0])
        copied = Catalog(uuid4().hex, source.title, source.entries)
        with self._connect(write=True) as connection:
            self._insert(connection, copied)
        return copied
