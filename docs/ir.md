# Intermediate Representation (IR)

`src/pdfa11y/ir/models.py`, schema version **1.1.0**
(`DocumentIR.schema_version`; 1.1 added generated navigation annotations and the `Reference` role).

| Part | Content |
|---|---|
| `source` | file name, SHA-256, size, PDF version, page count, encryption, producer/creator, working-PDF hash and note (e.g. OCR layer added) |
| `metadata` | title (+ source), author, subject, keywords, language (+ source, confidence), XMP, `pdfuaid`, DisplayDocTitle, outlines |
| `tagging` | Marked/Suspects, tree present, element/MCID counts, ParentTree consistency, roles, RoleMap, **usable** flag + problems |
| `fonts` | name, subtype, embedded, ToUnicode, pages |
| `profile` | born-digital/scanned/mixed counts, tagged, multi-column pages, table/figure candidates, complexity |
| `pages[]` | size, rotation, `layout_rotation`, boxes, operator count + **digest**, features, `spans`, `lines`, `graphics`, `annotations`, `regions` |
| `elements{}` + `root_id` | the **proposed** logical structure (flat table + parent/children IDs) |
| `original_elements{}` + `original_root_id` | the pre-existing structure tree, grounded to spans via MCIDs |
| `issues[]` | code, severity, message, stage, page, element, requirement IDs |
| `decisions[]` | routing, fallbacks, accept/reject of AI output, condition evaluation |
| `history[]` | per stage: adapter, version, parameter hash, duration, counts, cache hit |

**Primitives.**
* `TextSpan`: word-level: `page`, `op_index`, `char_start`/`char_end` (glyphs
  inside the operator), text, `bbox` (page space), `nbox` (normalised,
  top-left), font, size, bold/italic, `existing_mcid`, `in_form_xobject`,
  `invisible`, `unicode_ok`, `space_after` (a word break follows: whitespace glyph or a splitting gap),
  `space_char_after` / `space_char_before` (a whitespace *character* follows / precedes inside the operator; schema
  1.2.0, D52; migration 1.1 → 1.2 only raises the version), `color`, `fill_override` (D34: new fill colour "r,g,b" for low contrast, set by
  `contrast_repair`, applied by the writer).
* `GraphicObject`: image/inline image/path/shading/form with `op_start..op_end`.
* `Annotation`: subtype, rect, `annot_index`, URI or destination.

**Elements.** An element has:
* a `role` (standard structure type, or the pseudo-role `Artifact`);
* `content` (`ContentRef` to span/graphic/annotation, with a reading
  sequence);
* `children`, `reading_order`, `alt`, `actual_text`, `lang`, `heading_level`;
* `list_info`, `table_cell` (row/col/spans/header/scope/header IDs),
  `table_shape`;
* caption links, artifact info, `confidence`, `needs_review`;
* `provenance[]` (stage, adapter, method, model, prompt hash), `evidence[]`;
* `existing_objgen` (link to the original StructElem).

## Validation (`ir/validation.py`)

* unique IDs across primitives and elements;
* valid pages, sane bboxes, non-empty glyph ranges, `op_index` within the
  operator count;
* consistent parent/child links, acyclic tree, everything reachable from the
  root;
* content refs resolve, sit on the right page, and each primitive has
  **exactly one** owner;
* unique reading-order indices;
* table cells inside the table shape, header refs pointing to TH, captions
  existing.

## JSON and migration

`ir/io.py` writes deterministic JSON (sorted keys) for stable diffs and hashes.
Loading runs `migrate()`, which applies registered one-step migrations
(`MIGRATIONS[from_version]`) until it reaches `IR_SCHEMA_VERSION`. Unknown
versions are rejected (`IRVersionError`).

**Policy:**
* Additive optional fields bump the minor version and need no migration.
* Renamed, removed or re-typed fields bump the major version and require a
  migration function plus a test (see the 0.9.0 → 1.0.0 example; 1.0.0 → 1.1.0 is additive).

## Snapshots and reruns

After each stage the engine writes `snapshots/NN_<stage>_<adapter>.json`.
`pdfa11y rerun RUN --from-stage S [--ir edited.json]` loads the latest snapshot
at or before `S` (or the edited IR) and executes only the later stages. This is
recorded as a `rerun.from_snapshot` decision. It lets you run stage-isolated
experiments, for example several writers or enrichment variants from one
cached layout, without repeating expensive or paid stages.
