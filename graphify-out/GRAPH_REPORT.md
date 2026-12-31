# Graph Report - SemesterProjekt DT PROGR  (2026-12-31)

## Corpus Check
- 24 files · ~21,407 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 6 file(s) not represented in the graph (top: (none) 2, .bat 2, .toml 1)

## Summary
- 318 nodes · 731 edges · 21 communities (13 shown, 8 thin omitted)
- Extraction: 88% EXTRACTED · 12% INFERRED · 0% AMBIGUOUS · INFERRED: 86 edges (avg confidence: 0.95)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `f85df378`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- What You Must Do When Invoked
- CatalogStore
- graphify reference: extra exports and benchmark
- graphify reference: query, path, explain
- graphify reference: add a URL and watch a folder
- graphify reference: commit hook and native CLAUDE.md integration
- graphify reference: incremental update and cluster-only
- ProjectStore
- graphify reference: GitHub clone and cross-repo merge
- graphify reference: transcribe video and audio
- AGENTS.md
- extraction-spec.md
- IFC-Kostenrechner
- Ui.py
- Export.py
- Model_view.py
- Catalog.py
- model.js
- Standardpreiskatalog_daece970.md

## God Nodes (most connected - your core abstractions)
1. `Project` - 28 edges
2. `Position` - 27 edges
3. `ProjectStore` - 24 edges
4. `run()` - 20 edges
5. `CatalogStore` - 19 edges
6. `Catalog` - 18 edges
7. `CatalogError` - 15 edges
8. `calculate_costs()` - 15 edges
9. `prepare_model()` - 15 edges
10. `Selection` - 13 edges

## Surprising Connections (you probably didn't know these)
- `_catalog_step()` --uses--> `CatalogError`  [INFERRED]
  Ui.py → Catalog.py
- `run()` --uses--> `CatalogError`  [INFERRED]
  Ui.py → Catalog.py
- `_price_editor()` --uses--> `SwitchDecision`  [INFERRED]
  Ui.py → Catalog.py
- `CatalogEntry` --uses--> `Position`  [INFERRED]
  Catalog.py → Cost_calculator.py
- `_match_catalog()` --uses--> `CatalogEntry`  [INFERRED]
  Ui.py → Catalog.py

## Import Cycles
- None detected.

## Communities (21 total, 8 thin omitted)

### Community 0 - "What You Must Do When Invoked"
Cohesion: 0.08
Nodes (24): For /graphify add and --watch, For /graphify query, For the commit hook and native CLAUDE.md integration, For --update and --cluster-only, /graphify, Honesty Rules, Interpreter guard for subcommands, Part A - Structural extraction for code files (+16 more)

### Community 1 - "CatalogStore"
Cohesion: 0.20
Nodes (7): Catalog, CatalogEntry, CatalogError, CatalogStore, read_standard_excel(), _required_text(), _catalog_editor()

### Community 2 - "graphify reference: extra exports and benchmark"
Cohesion: 0.22
Nodes (8): graphify reference: extra exports and benchmark, Step 6b - Wiki (only if --wiki flag), Step 7 - Neo4j export (only if --neo4j or --neo4j-push flag), Step 7a - FalkorDB export (only if --falkordb or --falkordb-push flag), Step 7b - SVG export (only if --svg flag), Step 7c - GraphML export (only if --graphml flag), Step 7d - MCP server (only if --mcp flag), Step 8 - Token reduction benchmark (only if total_words > 5000)

### Community 3 - "graphify reference: query, path, explain"
Cohesion: 0.33
Nodes (5): For /graphify explain, For /graphify path, graphify reference: query, path, explain, Step 0 — Constrained query expansion (REQUIRED before traversal), Step 1 — Traversal

### Community 4 - "graphify reference: add a URL and watch a folder"
Cohesion: 0.50
Nodes (3): For /graphify add, For --watch, graphify reference: add a URL and watch a folder

### Community 5 - "graphify reference: commit hook and native CLAUDE.md integration"
Cohesion: 0.50
Nodes (3): For git commit hook, For native CLAUDE.md integration, graphify reference: commit hook and native CLAUDE.md integration

### Community 6 - "graphify reference: incremental update and cluster-only"
Cohesion: 0.50
Nodes (3): For --cluster-only, For --update (incremental re-extraction), graphify reference: incremental update and cluster-only

### Community 12 - "IFC-Kostenrechner"
Cohesion: 0.29
Nodes (6): Dateien im Repository, Eine Kalkulation erstellen, IFC-Kostenrechner, Mengen und Kosten, Starten und stoppen, Unter Windows einrichten

### Community 14 - "Ui.py"
Cohesion: 0.14
Nodes (34): ModelQuantities, Project, Variant, _app_settings(), _apply_catalog(), _catalog_step(), _chf(), _close_project() (+26 more)

### Community 15 - "Export.py"
Cohesion: 0.10
Nodes (20): as_decimal(), calculate_costs(), CostResult, known_sum(), Position, position_cost(), PositionCost, round_chf() (+12 more)

### Community 16 - "Model_view.py"
Cohesion: 0.06
Nodes (32): Quantity, calculate_area(), has_right_angles(), inside_wall_side(), matches_rectangle(), mesh_for(), projected_faces(), UnsupportedGeometry (+24 more)

### Community 17 - "Catalog.py"
Cohesion: 0.11
Nodes (6): _price(), Selection, SpecialPriceDecisionRequired, switch_selection(), SwitchDecision, PriceSelection

### Community 18 - "model.js"
Cohesion: 0.27
Nodes (15): append(), bindControls(), checkboxes(), colors, isTarget(), loadThree(), numbers, passesFilters() (+7 more)

## Knowledge Gaps
- **51 isolated node(s):** `views`, `numbers`, `colors`, `Usage`, `What graphify is for` (+46 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 128 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **8 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Position` connect `Export.py` to `Model_view.py`, `CatalogStore`, `Catalog.py`, `Ui.py`?**
  _High betweenness centrality (0.049) - this node is a cross-community bridge._
- **Why does `ProjectStore` connect `ProjectStore` to `Catalog.py`, `Ui.py`?**
  _High betweenness centrality (0.037) - this node is a cross-community bridge._
- **Why does `CatalogStore` connect `CatalogStore` to `Catalog.py`, `Ui.py`?**
  _High betweenness centrality (0.033) - this node is a cross-community bridge._
- **Are the 20 inferred relationships involving `Project` (e.g. with `Catalog` and `Selection`) actually correct?**
  _`Project` has 20 INFERRED edges - model-reasoned connections that need verification._
- **Are the 16 inferred relationships involving `Position` (e.g. with `Catalog` and `CatalogEntry`) actually correct?**
  _`Position` has 16 INFERRED edges - model-reasoned connections that need verification._
- **Are the 11 inferred relationships involving `ProjectStore` (e.g. with `_app_settings()` and `_catalog_step()`) actually correct?**
  _`ProjectStore` has 11 INFERRED edges - model-reasoned connections that need verification._
- **Are the 4 inferred relationships involving `run()` (e.g. with `CatalogError` and `IfcImportError`) actually correct?**
  _`run()` has 4 INFERRED edges - model-reasoned connections that need verification._