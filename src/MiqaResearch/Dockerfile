# Pinned uv (shared by the builder and docs stages)
ARG UV_VERSION=0.13.16
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

# Use a slim Python image
FROM python:3.14-slim-trixie AS builder

COPY --from=uv /uv /uvx /bin/

# Set working directory
WORKDIR /app

# Enable bytecode compilation
ENV UV_COMPILE_BYTECODE=1
# The cache mount is a different filesystem than /venv, so hardlinking is impossible
ENV UV_LINK_MODE=copy
# Create the venv where the final stage runs it, so its scripts' shebangs (e.g. granian) resolve
ENV UV_PROJECT_ENVIRONMENT=/venv

# Copy project files
COPY pyproject.toml uv.lock ./

# Install dependencies. --no-default-groups: pyproject's default-groups (dev, ocr) are for local use;
# the web image gets the runtime dependencies only.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --no-install-project

# OCR dependencies (pymupdf, opencv, pytesseract) layered onto the same venv, for the `ocr` target only
FROM builder AS builder-ocr
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-default-groups --group ocr --no-install-project

# Manuals stage: build the User/Technical Manuals to JSON (strict: any Sphinx warning fails
# the image build). Sphinx stays in this stage; the final image only gets the builds.
FROM python:3.14-slim-trixie AS docs

COPY --from=uv /uv /uvx /bin/
ENV UV_LINK_MODE=copy

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --only-group docs --no-install-project

COPY documentation/build_manuals.py documentation/
COPY documentation/manuals/ documentation/manuals/
RUN .venv/bin/python documentation/build_manuals.py --build-dir /app/documentation/builds \
    && rm -rf /app/documentation/builds/.doctrees

# Viewer stage: build the DICOM viewer bundle (static/js/viewer/, gitignored; spec #271).
# The core/charts web-component bundles stay committed under static/js/webcomponents/.
FROM node:24-slim AS viewer

WORKDIR /app/.dev-data/webcomponents

COPY .dev-data/webcomponents/package.json .dev-data/webcomponents/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    npm ci --no-audit --no-fund
COPY .dev-data/webcomponents/ ./
RUN npm run build:viewer

# Application source, shared by the app and ocr images
FROM scratch AS source
COPY . /app
# Exec bit isn't committed; set it on a tiny dedicated layer rather than chmod-ing after the copy
COPY --chmod=755 tools/celery/ /app/tools/celery/

# Runtime base: Python + environment, no dependencies yet
FROM python:3.14-slim-trixie AS runtime

WORKDIR /app

ENV PATH="/venv/bin:$PATH"
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV DJANGO_SETTINGS_MODULE=MiqaResearch.settings

# OCR runner image (PROM OCR pipeline): `docker build --target ocr -t mires-ocr .`
# The same Django app and Celery config as the web image, plus the `ocr` dependency group and
# Tesseract, consuming only the `ocr` queue.
FROM runtime AS ocr

# Tesseract OCR + Swedish language data (swe, NOT swa -- swa is Swahili)
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-swe \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder-ocr /venv /venv
COPY --from=source /app /app

CMD ["celery", "-A", "MiqaResearch", "worker", "-l", "INFO", "-Q", "ocr"]

# Web image (default target: keep this the last stage)
FROM runtime AS app

COPY --from=builder /venv /venv
COPY --from=source /app /app

# Built manuals (MANUALS_BUILD_DIR)
COPY --from=docs /app/documentation/builds/ /app/documentation/builds/

# Built viewer bundle (served from STATICFILES_DIRS like the other web components)
COPY --from=viewer /app/static/js/viewer/ /app/static/js/viewer/

EXPOSE 8000

# Default command
CMD ["granian", "--interface", "asgi", "--host", "0.0.0.0", "--port", "8000", "MiqaResearch.asgi:application"]
