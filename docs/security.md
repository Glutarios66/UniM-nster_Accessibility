# Security, privacy and limitations

## Inputs are untrusted

* Files are checked for a `%PDF-` header, parsed with qpdf, and limited in size
  (`PDFA11Y_MAX_UPLOAD_MB`) and page count (`PDFA11Y_MAX_PAGES`). Uploads are
  streamed to a temporary directory with sanitised file names, then stored
  content-addressed and read-only (`storage/sources/<sha256>.pdf`).
* Each run executes in a **separate spawned process** with a hard timeout
  (`PDFA11Y_RUN_TIMEOUT_S`), so a crash or hang in a parser cannot take down
  the API.
* pdfminer's circular-reference protection is active for Form XObjects.
* PDF text sent to models is wrapped in `<document_content>` delimiters, and
  the system prompt declares it untrusted data. Model output must validate
  against a JSON schema and be grounded to existing content. An instruction
  embedded in a PDF therefore cannot add text or structure that is not in the
  document.

## Data protection

* Remote AI providers are **off by default**. Document content leaves the
  machine only if `PDFA11Y_ALLOW_EXTERNAL_AI=true` **and** a remote provider
  is configured.
* Local Ollama needs no consent flag.
* The AI ledger (`ai_calls.json`) stores hashes, token counts, costs, model
  names and errors, but no document text. Logs do not contain document text.
* API keys are read from the environment only (`.env` is git-ignored;
  `.env.example` contains no secrets).
* The API has **no authentication**. Bind it to localhost (the default) or put
  it behind an authenticating reverse proxy before exposing it.

## Known limitations (honest scope)

* Structure inference is heuristic, and the evaluation datasets are small and
  synthetic. A handful of fixtures plus one arXiv paper does **not** establish
  general performance.
* Borderless tables, complex table headers, formulas, footnotes, TOCs, forms
  and right-to-left or vertical scripts are not handled by the deterministic
  path.
* Unsplittable text operators (non-identity CMaps, text inside Form XObjects)
  are assigned to the majority owner; affected elements are reported or
  dropped.
* Missing fonts cannot be embedded, and missing Unicode mappings cannot be
  invented. Both are reported (PER-19, ROB-04).
* Caption-derived alt text is a stopgap (`needs_review`); real alt text needs
  a VLM or manual input.
* The `preserve` mode does not rewrite existing marked content except to
  convert verified decorative or pagination tags into artifacts.
* The PDF/UA identification is based on veraPDF's machine-checkable rules
  only.
* GenAI pipelines were verified against a scripted HTTP stand-in; no live model
  was available in this environment, so **no real AI quality numbers exist
  yet**.
