# Optional reproducible image (not required for local use). Untested in the development
# environment (Docker was not installed there).
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng default-jre-headless curl unzip \
    && rm -rf /var/lib/apt/lists/*
# veraPDF CLI (greenfield) - pin a version for reproducibility
ARG VERAPDF_VERSION=1.30
RUN curl -fsSL -o /tmp/vera.zip https://software.verapdf.org/releases/${VERAPDF_VERSION}/verapdf-greenfield-${VERAPDF_VERSION}.0-installer.zip \
    || echo "download veraPDF manually if this URL changed"
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN uv sync --frozen --no-dev
ENV PDFA11Y_HOME=/data PDFA11Y_EMBEDDED_WORKER=true
EXPOSE 8000
CMD ["uv", "run", "pdfa11y", "serve", "--host", "0.0.0.0", "--port", "8000"]
