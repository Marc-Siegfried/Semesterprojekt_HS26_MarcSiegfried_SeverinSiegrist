"""Lokale Projekte und der zuletzt geöffnete Arbeitsschritt."""

from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from uuid import uuid4

from Catalog import Catalog, Selection
from Cost_calculator import DEFAULT_VAT_RATE, Position


@dataclass
class Variant:
    name: str
    selections: dict[Position, Selection] = field(default_factory=dict)
    land: Decimal | None = Decimal(0)


@dataclass
class Project:
    id: str
    number: str
    name: str
    vat_rate: Decimal
    step: int = 1
    catalog_id: str = ""
    ifc_name: str = ""
    ifc_digest: str = ""
    ifc_guid: str | None = None
    position: Position | None = None
    active_variant_id: str = "initial"
    variants: dict[str, Variant] = field(default_factory=lambda: {"initial": Variant("Variante 1")})

    @property
    def active_variant(self) -> Variant:
        return self.variants[self.active_variant_id]

    def data(self) -> dict:
        return {
            "id": self.id, "number": self.number, "name": self.name, "vat_rate": str(self.vat_rate),
            "step": self.step, "catalog_id": self.catalog_id, "ifc_name": self.ifc_name,
            "ifc_digest": self.ifc_digest, "ifc_guid": self.ifc_guid,
            "position": self.position.name if self.position else None,
            "active_variant_id": self.active_variant_id,
            "variants": {
                key: {
                    "name": variant.name,
                    "land": str(variant.land) if variant.land is not None else None,
                    "selections": {
                        position.name: {
                            "material_id": selection.entry.material_id,
                            "special_active": selection.special_active,
                            "special_price": str(selection.special_price) if selection.special_price is not None else None,
                        }
                        for position, selection in variant.selections.items() if selection.entry is not None
                    },
                }
                for key, variant in self.variants.items()
            },
        }

    @classmethod
    def from_data(cls, data: dict, catalog: Catalog | None):
        project = cls(
            id=data["id"], number=data["number"], name=data["name"], vat_rate=Decimal(data["vat_rate"]),
            step=1 if data["step"] == 2 else data["step"], catalog_id=data["catalog_id"], ifc_name=data["ifc_name"],
            ifc_digest=data["ifc_digest"], ifc_guid=data["ifc_guid"],
            position=Position[data["position"]] if data["position"] else None,
            active_variant_id=data["active_variant_id"],
        )
        entries = {(entry.position, entry.material_id): entry for entry in catalog.entries} if catalog else {}
        project.variants.clear()
        for key, record in data["variants"].items():
            land = record["land"]
            variant = Variant(record["name"], land=Decimal(land) if land is not None else None)
            for code, saved in record["selections"].items():
                position = Position[code]
                entry = entries.get((position, saved["material_id"]))
                if entry is not None:
                    variant.selections[position] = Selection(
                        position, project.catalog_id, entry, saved["special_active"], saved["special_price"],
                    )
            project.variants[key] = variant
        return project


class ProjectConflict(ValueError):
    pass


class ProjectStore:
    def __init__(self, directory: Path):
        self.directory = directory

    @contextmanager
    def _connect(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.directory / "Projekte.db")) as connection, connection:
            connection.execute("CREATE TABLE IF NOT EXISTS projects (id TEXT PRIMARY KEY, data TEXT NOT NULL, rev INTEGER NOT NULL)")
            connection.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            yield connection

    def list(self) -> list[dict]:
        with self._connect() as connection:
            return [json.loads(data) for (data,) in connection.execute("SELECT data FROM projects ORDER BY rowid DESC")]

    def load(self, project_id: str) -> tuple[dict, int]:
        with self._connect() as connection:
            row = connection.execute("SELECT data, rev FROM projects WHERE id = ?", (project_id,)).fetchone()
        if row is None:
            raise ProjectConflict("Das Projekt wurde nicht gefunden.")
        return json.loads(row[0]), row[1]

    def create(self, number: str, name: str) -> tuple[Project, int]:
        project = Project(uuid4().hex, number, name, self.default_vat())
        with self._connect() as connection:
            connection.execute("INSERT INTO projects VALUES (?, ?, 1)", (project.id, json.dumps(project.data())))
        return project, 1

    def save(self, project: Project, revision: int) -> int:
        with self._connect() as connection:
            cursor = connection.execute("UPDATE projects SET data = ?, rev = rev + 1 WHERE id = ? AND rev = ?",
                                        (json.dumps(project.data()), project.id, revision))
            if cursor.rowcount != 1:
                raise ProjectConflict("Das Projekt wurde in einer anderen Sitzung geändert. Öffnet es erneut, um den aktuellen Stand zu laden.")
        return revision + 1

    def default_vat(self) -> Decimal:
        with self._connect() as connection:
            row = connection.execute("SELECT value FROM settings WHERE key = 'vat'").fetchone()
        return Decimal(row[0]) if row else DEFAULT_VAT_RATE

    def set_default_vat(self, value: Decimal):
        with self._connect() as connection:
            connection.execute("INSERT OR REPLACE INTO settings VALUES ('vat', ?)", (str(value),))

    def store_ifc(self, project_id: str, contents: bytes) -> str:
        digest = sha256(contents).hexdigest()
        target = self.directory / project_id / (digest + ".ifc")
        target.parent.mkdir(exist_ok=True)
        if not target.is_file():
            with NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
            try:
                temporary.write_bytes(contents)
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        return digest

    def read_ifc(self, project: Project) -> bytes:
        return (self.directory / project.id / (project.ifc_digest + ".ifc")).read_bytes()
