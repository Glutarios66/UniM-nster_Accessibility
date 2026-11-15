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
* The API requires an API key by default (`PDFA11Y_API_AUTH=required`, since 2026-11-06; `api/auth.py`). Keys are
  stored as SHA-256 hashes; non-admin keys are limited to their own documents, allowed pipelines (no GenAI by
  default), runs per day, pages per document and requests per minute. `PDFA11Y_API_AUTH=off` is for local use only.

## Local container (D41)

* The compose file switches API keys off (`PDFA11Y_API_AUTH=off`) and binds the port to `127.0.0.1` only, so the API
  is reachable only from the user's own computer. Publishing the port on another interface, or running the image
  this way on a server, would expose an API without authentication; the university VM keeps keys on and does not
  use the container.
* `.env` is never copied into the image (allowlist `.dockerignore`). Compose reads it at start as environment
  variables, if it exists. A user's own AI key and consent therefore stay on their machine. Without `.env`, GenAI is
  off.
* The services run as the unprivileged user `pdfa11y` (uid 10001). Data, caches and models live in the volume
  `/data`.
* veraPDF is installed only after its GPG signature has been verified against the published fingerprint. The build
  aborts on a different key or a bad signature. The uv image is pinned by version tag, not by digest.
* Not hardened: no read-only root file system, no dropped capabilities, no resource limits in the compose file.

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
* GenAI quality numbers exist for uniGPT models only (gemma-4-31B-it for remediation, DeepSeek-V4-Flash as judge;
  see technology-benchmark.md). The other providers were verified against scripted HTTP stand-ins only.
* The current list of known limitations is in [limitations.md](limitations.md); the items above are the original
  scope statement of 2026-11-03, partly superseded (formulas, TOCs and footnotes are now handled).
