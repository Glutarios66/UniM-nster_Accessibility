# Licensing notes

| Component | Use | Licence | Implication |
|---|---|---|---|
| pikepdf / qpdf | library | MPL-2.0 / Apache-2.0 | MPL is file-level copyleft: modifications to pikepdf files must be shared; using it does not affect this project's licence |
| pdfminer.six | library | MIT | permissive |
| pdfplumber | library | MIT | permissive |
| pypdfium2 / PDFium | library | Apache-2.0 or BSD-3 / BSD-3 (+ third-party) | permissive |
| Pillow | library | MIT-CMU (HPND) | permissive |
| FastAPI, Starlette, Uvicorn, Typer, Pydantic, SQLAlchemy, httpx, PyYAML | library | MIT / BSD | permissive |
| anthropic SDK | library | MIT | permissive; API use is governed by Anthropic's terms |
| reportlab (dev only, fixtures) | dev dependency | BSD | fixtures embed the Bitstream Vera fonts (Bitstream Vera licence, redistributable) |
| Liberation Fonts 2.1.5 (`src/pdfa11y/resources/fonts`) | bundled data; subsets embedded in output PDFs | SIL Open Font License 1.1 | redistribution and embedding allowed; files unmodified, licence text `LICENSE-OFL.txt` shipped alongside; Reserved Font Names (Liberation, Arimo, Tinos, Cousine) not used for modified versions (D30) |
| Latin Modern Math 1.959 (`src/pdfa11y/resources/fonts/latinmodern-math.otf`, D75) | bundled data; rendered as reference shapes, never embedded in output PDFs | GUST Font License (an instance of the LaTeX Project Public License) | redistribution of the unmodified file allowed; licence text `GUST-FONT-LICENSE.txt` shipped alongside; source and checksum in `resources/fonts/README.md` |
| Docling 2.142.0 with TableFormer (isolated uv environment, D72) | external process | MIT (Docling code); licence of the TableFormer model weights downloaded on first use: not checked | not linked; models not redistributed by this project |
| veraPDF | external process | GPL-3.0+ or MPL-2.0 | invoked as a separate program, not linked |
| Tesseract | external process | Apache-2.0 | — |
| RapidOCR 3.10.0 + ONNX Runtime 1.31.0 (isolated uv environment, D47) | external process | Apache-2.0 (RapidOCR code and the PP-OCR model weights, copyright Baidu/PaddleOCR, see RapidOCR `MODEL_LICENSES.md`) / MIT (ONNX Runtime) | permissive; models downloaded on first use, not redistributed by this project |
| Ubuntu 24.04 base image (`ubuntu:24.04`) and its packages (container, D41) | base of the local image | various free licences per package (GPL, LGPL, MIT, BSD, …); Ubuntu trademark policy | the image is built locally by each user from the `Dockerfile` and is not published; publishing it would make the project a distributor of these packages, with their source-offer and notice obligations |
| OpenJDK 21 (`openjdk-21-jre-headless`) | runtime for veraPDF and OpenDataLoader | GPL-2.0 with Classpath Exception | programs running on it are not affected |
| uv 0.13.7 (`ghcr.io/astral-sh/uv`) | build tool in the image | MIT or Apache-2.0 | permissive |
| Docker Engine / Docker Compose | container runtime on the user's machine | Apache-2.0 | not part of the project |
| Docker Desktop (macOS, Windows) | optional way to run the engine | proprietary (Docker Subscription Service Agreement); free use is limited to certain groups (e.g. personal use, education, small businesses); larger organisations need a paid subscription | accepted by each user on first start; on Windows, Docker Engine inside WSL 2 avoids it; licence terms were not checked for the university |
| Ollama + models | external service | MIT (Ollama); model licences vary | check each model's licence before research use |
| PyMuPDF | **not used** | AGPL-3.0 / commercial | avoided to keep the core permissively licensable |

The repository does not yet contain a `LICENSE` file, because the choice
belongs to the author and may depend on university rules. All dependencies are
compatible with **Apache-2.0** (recommended, because of its patent grant) or
MIT.
