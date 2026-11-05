# Adapter implementation guide

An adapter implements one stage. It receives the IR from the previous stage
and returns a (possibly new) IR.

```python
from pdfa11y.ports.stage import AdapterParams, Stage, StageAdapter, StageResult, StageStatus, AdapterUnavailable

class MyParams(AdapterParams):        # extra="forbid": typos in YAML are rejected early
    threshold: float = 0.5

class MyStructure(StageAdapter):
    name = "my_structure"             # registry name used in pipeline YAML
    stage = Stage.STRUCTURE
    version = "1.0"                   # bump on behavioural change (part of the cache key and manifest)
    description = "..."
    requires = ("vlm",)               # capabilities: verapdf | tesseract | llm | vlm | evaluator_llm | evaluator_vlm
    uses_genai = True
    deterministic = False             # False => never cached
    Params = MyParams

    def run(self, ir, ctx, params: MyParams) -> StageResult:
        ...
        return StageResult(ir=ir, status=StageStatus.OK, summary="...", counts={...}, usage={...})
```

Register it in `pipeline/registry.py::_load_builtin` (or call `register(cls)`).

## Contract by stage

| Stage | Must provide | Must not do |
|---|---|---|
| parse | `DocumentIR` with pages, metadata, fonts, annotations, tagging state, page features | modify the PDF |
| text_recovery | optionally a new **working PDF** (`ctx.working_pdf = ...`) whose original operators stay intact, with page features updated | touch `ctx.source_pdf` |
| layout | `PageIR.spans/lines/graphics/regions` with `op_index`/glyph ranges from `grounded.py`; `content_digest` | invent text |
| structure | `ir.elements`/`root_id` forming a valid tree; every `ContentRef` points to an existing primitive and every primitive has at most one owner | write the PDF |
| enrich | semantic attributes (alt, lang, list/table info, artifact decisions) with `Provenance` + `Evidence` | add content refs to non-existent primitives |
| enrich (`navigation_links`) | may add *generated* `Annotation`s (`generated=True`, target element/page) and, in rebuild mode, `Link`/`Reference` elements that take over the reference spans | change page content; link to non-unique targets |
| write | an output PDF built **only** from IR content refs; `ctx.output_pdf` | claim conformance (that is the gate's job) |
| validate | `CheckResult`s appended via `_record(ctx, method, checks, meta)`; `not_run` when the method could not execute | modify the PDF or the IR semantics |

After `layout`, `structure` and `enrich`, the engine validates the IR
(`ir/validation.py`). An invalid IR fails the stage; it is never written.

## Rules for AI adapters

* Use `ctx.ai` (`AIGateway`). Never call providers directly: the gateway
  enforces consent for external transmission and schema validation, and keeps
  the ledger.
* Pass PDF text only inside `prompts.fence(...)` and keep the
  untrusted-content instruction in the system prompt.
* Ground every proposal (see the existing adapters):
  * IDs must exist;
  * orders must be permutations;
  * regions must match lines geometrically **and** textually (`SequenceMatcher`
    ≥ threshold);
  * figures must overlap real graphics.

  Rejected proposals become `Decision`s.
* Raise `AdapterUnavailable` (or let `AIUnavailable` propagate) when the
  provider is missing. Never substitute another method silently: fallbacks
  belong in pipeline YAML, where the engine records them.

## Wrapping an integrated remediation engine

A tool that tags PDFs by itself (for example an auto-tagging engine) can be
integrated in two ways:

1. **As a parse + structure adapter.** Run the tool, then read its tagged
   output with `pikepdf_parser` + `pdfminer_grounded` + `existing_tags`. Its
   structure becomes the IR and can be improved and re-validated by the same
   writer (preserve mode).
2. **As a write adapter.** If it can only produce PDFs, compare its output
   against the IR with the `ground_truth` and structural validators. It must
   not be presented as an IR round trip unless IR edits are reflected in its
   output.
