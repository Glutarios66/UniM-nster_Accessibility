# pdfa11y in a uniform Ubuntu environment (D41): the same toolchain as the university VM, on Windows (WSL 2),
# macOS and Linux.
#   docker compose up --build        -> API on http://127.0.0.1:8000 (docs: /docs)
# Ubuntu 24.04, Python 3.12, Java 21, veraPDF 1.30.3, Tesseract 5 (deu, eng), uv 0.13.7, libgl1 for Paddle/OpenCV.
# The Python dependencies live in project virtual environments (/opt/pdfa11y/app/.venv and pdfeval/.venv), built
# from the lock files. Nothing from .env, var/, out/ or the Test Files is copied into the image (.dockerignore).

FROM ghcr.io/astral-sh/uv:0.13.7 AS uv

FROM ubuntu:24.04 AS base
ARG DEBIAN_FRONTEND=noninteractive
ARG VERAPDF_VERSION=1.30.3
# veraPDF signing key (docs.verapdf.org/install): fingerprint 13DD 102B 4DD6 9354 D12D E5A8 3184 8632 78B1 7FE7
ARG VERAPDF_KEY_FPR=13DD102B4DD69354D12DE5A83184863278B17FE7
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-venv ca-certificates curl unzip gnupg \
        openjdk-21-jre-headless \
        tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng \
        libgl1 libglib2.0-0t64 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY deploy/docker/verapdf-auto-install.xml /tmp/verapdf-auto-install.xml
RUN set -eux; cd /tmp; \
    minor="${VERAPDF_VERSION%.*}"; \
    url="https://software.verapdf.org/releases/${minor}/verapdf-greenfield-${VERAPDF_VERSION}-installer.zip"; \
    curl -fsSL -o vera.zip "$url"; curl -fsSL -o vera.zip.asc "$url.asc"; \
    export GNUPGHOME="$(mktemp -d)"; curl -fsSL https://software.verapdf.org/keys/KEY | gpg --batch --import; \
    gpg --batch --with-colons --fingerprint | grep -q "fpr:::::::::${VERAPDF_KEY_FPR}:"; \
    gpg --batch --verify vera.zip.asc vera.zip; \
    unzip -q vera.zip -d vera; jar="$(find vera -name 'verapdf-izpack-installer-*.jar' -type f | head -n1)"; \
    test -n "$jar"; java -jar "$jar" /tmp/verapdf-auto-install.xml; \
    ln -s /opt/verapdf/verapdf /usr/local/bin/verapdf; verapdf --version; \
    rm -rf /tmp/vera* "$GNUPGHOME"
COPY --from=uv /uv /uvx /usr/local/bin/
ENV UV_PYTHON=/usr/bin/python3.12 UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1

FROM base AS app
WORKDIR /opt/pdfa11y/app
# dependencies first (cached layer), then the code
COPY pyproject.toml uv.lock .python-version README.md ./
COPY pdfeval/pyproject.toml pdfeval/uv.lock pdfeval/.python-version pdfeval/README.md pdfeval/
RUN uv sync --frozen --no-dev --no-install-project \
    && (cd pdfeval && uv sync --frozen --no-dev --no-install-project)
COPY src ./src
COPY fixtures ./fixtures
COPY pdfeval/src pdfeval/src
RUN uv sync --frozen --no-dev && (cd pdfeval && uv sync --frozen --no-dev) \
    && .venv/bin/pdfa11y --help > /dev/null && pdfeval/.venv/bin/pdfeval --help > /dev/null
# run as an unprivileged user; data, caches and models in the /data volume. /data is writable for every user, so CLI
# runs with --user "$(id -u):$(id -g)" (Linux, WSL) can write both /data and a mounted work folder.
RUN useradd --create-home --uid 10001 pdfa11y && mkdir -p /data && chown pdfa11y:pdfa11y /data && chmod 1777 /data
USER pdfa11y
ENV PATH=/opt/pdfa11y/app/.venv/bin:$PATH \
    PDFA11Y_HOME=/data UV_CACHE_DIR=/data/uv-cache \
    PDFA11Y_VERAPDF_BIN=/opt/verapdf/verapdf PDFA11Y_EMBEDDED_WORKER=true PDFA11Y_AUTO_OUT=off
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD curl -fsS http://127.0.0.1:8000/health || exit 1
CMD ["pdfa11y", "serve", "--host", "0.0.0.0", "--port", "8000"]
