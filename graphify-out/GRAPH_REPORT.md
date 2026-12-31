# Graph Report - SemesterProjekt DT PROGR  (2026-12-31)

## Corpus Check
- 24 files · ~21,919 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 6 file(s) not represented in the graph (top: (none) 2, .bat 2, .toml 1)

## Summary
- 328 nodes · 762 edges · 21 communities (14 shown, 7 thin omitted)
- Extraction: 89% EXTRACTED · 11% INFERRED · 0% AMBIGUOUS · INFERRED: 85 edges (avg confidence: 0.95)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `278191dc`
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
- Cost_calculator.py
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
1. `Project` - 27 edges
2. `ProjectStore` - 24 edges
3. `Position` - 23 edges
4. `CatalogStore` - 20 edges
5. `run()` - 20 edges
6. `Catalog` - 18 edges
7. `_catalog_step()` - 16 edges
8. `_comparison_step()` - 16 edges
9. `CatalogError` - 15 edges
10. `calculate_costs()` - 15 edges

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

## Communities (21 total, 7 thin omitted)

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

### Community 7 - "Cost_calculator.py"
Cohesion: 0.28
Nodes (8): as_decimal(), calculate_costs(), CostResult, known_sum(), position_cost(), PositionCost, PriceSelection, round_chf()

### Community 12 - "IFC-Kostenrechner"
Cohesion: 0.29
Nodes (6): Dateien im Repository, Eine Kalkulation erstellen, IFC-Kostenrechner, Mengen und Kosten, Starten und stoppen, Unter Windows einrichten

### Community 14 - "Ui.py"
Cohesion: 0.10
Nodes (39): IfcImportError, Project, ProjectConflict, ProjectStore, _app_settings(), _apply_catalog(), _catalog_step(), _chf() (+31 more)

### Community 15 - "Export.py"
Cohesion: 0.11
Nodes (16): Status, _excel_value(), export_excel(), status(), export_pdf(), ExportVariant, _money(), _partial_status() (+8 more)

### Community 16 - "Model_view.py"
Cohesion: 0.05
Nodes (32): ModelQuantities, Quantity, calculate_area(), has_right_angles(), inside_wall_side(), matches_rectangle(), mesh_for(), projected_faces() (+24 more)

### Community 17 - "Catalog.py"
Cohesion: 0.11
Nodes (7): _price(), Selection, SpecialPriceDecisionRequired, switch_selection(), SwitchDecision, Position, Variant

### Community 18 - "model.js"
Cohesion: 0.27
Nodes (15): append(), bindControls(), checkboxes(), colors, isTarget(), loadThree(), numbers, passesFilters() (+7 more)

## Knowledge Gaps
- **51 isolated node(s):** `views`, `numbers`, `colors`, `Usage`, `What graphify is for` (+46 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 128 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **7 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Position` connect `Catalog.py` to `CatalogStore`, `Cost_calculator.py`, `Ui.py`, `Export.py`, `Model_view.py`?**
  _High betweenness centrality (0.040) - this node is a cross-community bridge._
- **Why does `ProjectStore` connect `Ui.py` to `Catalog.py`?**
  _High betweenness centrality (0.037) - this node is a cross-community bridge._
- **Why does `CatalogStore` connect `CatalogStore` to `Catalog.py`, `Ui.py`?**
  _High betweenness centrality (0.034) - this node is a cross-community bridge._
- **Are the 19 inferred relationships involving `Project` (e.g. with `Catalog` and `Selection`) actually correct?**
  _`Project` has 19 INFERRED edges - model-reasoned connections that need verification._
- **Are the 11 inferred relationships involving `ProjectStore` (e.g. with `_app_settings()` and `_catalog_step()`) actually correct?**
  _`ProjectStore` has 11 INFERRED edges - model-reasoned connections that need verification._
- **Are the 12 inferred relationships involving `Position` (e.g. with `Catalog` and `CatalogEntry`) actually correct?**
  _`Position` has 12 INFERRED edges - model-reasoned connections that need verification._
- **Are the 3 inferred relationships involving `CatalogStore` (e.g. with `_catalog_editor()` and `_catalog_step()`) actually correct?**
  _`CatalogStore` has 3 INFERRED edges - model-reasoned connections that need verification._