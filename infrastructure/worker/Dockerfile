# The render worker image (Phase 5b): what the box had, as a file.
#
# Built from the repository root (see .github/workflows/deploy-cloud.yml):
#   docker build -f infrastructure/worker/Dockerfile .
#
# Runs scripts/atlas_worker.py on ECS Fargate: every runs_on: box job (QGIS
# runbooks and gazetteers, slides, game_kit, the GDAL/rasterio inlets and
# eddies, create_atlas). The same image runs the hourly usage report
# (scripts/usage_report.py --source cloudfront; needs goaccess).
#
# Matches the box: Ubuntu 22.04, QGIS 3.34 and GDAL from the ubuntugis PPA,
# system Python 3.10, and the API image's pinned Python packages.

# tippecanoe, for the vector_tiles outlet (outlets_vector_tiles.py). Ubuntu
# 22.04's package is 1.36, which predates PMTiles output, so it is built from
# a pinned felt/tippecanoe release; only the binary is copied into the image.
FROM ubuntu:22.04 AS tippecanoe
ARG TIPPECANOE_VERSION=2.79.0
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential libsqlite3-dev zlib1g-dev git ca-certificates \
 && git clone --depth 1 --branch "${TIPPECANOE_VERSION}" https://github.com/felt/tippecanoe.git /src \
 && make -C /src -j"$(nproc)" tippecanoe

FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8

# Fonts: the runbooks ask for "Arial", which fontconfig maps to Liberation Sans,
# as on the box. Noto Color Emoji for slides and map symbols.
RUN apt-get update \
 && apt-get install -y --no-install-recommends software-properties-common gpg-agent ca-certificates \
 && add-apt-repository -y ppa:ubuntugis/ppa \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      python3 python3-pip python3-venv \
      python3-qgis qgis-providers \
      gdal-bin python3-gdal \
      goaccess \
      libsqlite3-0 zlib1g \
      fontconfig fonts-liberation fonts-dejavu-core fonts-freefont-ttf \
      fonts-urw-base35 fonts-noto-color-emoji \
 && rm -rf /var/lib/apt/lists/*

COPY --from=tippecanoe /src/tippecanoe /usr/local/bin/tippecanoe

# A venv that still sees the apt packages' qgis and osgeo bindings.
RUN python3 -m venv --system-site-packages /opt/venv
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    QT_QPA_PLATFORM=offscreen \
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright

COPY infrastructure/api/requirements.txt /tmp/api-requirements.txt
COPY infrastructure/worker/requirements.txt /tmp/worker-requirements.txt
RUN pip install --no-cache-dir -r /tmp/api-requirements.txt -r /tmp/worker-requirements.txt \
 && playwright install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*

# DuckDB's spatial extension at build, as in the API image; lambda_env copies
# it under $HOME at start.
RUN mkdir -p /opt/duckdb-home \
 && HOME=/opt/duckdb-home python -c "import duckdb; duckdb.sql('INSTALL spatial; LOAD spatial; INSTALL httpfs;')" \
 && chmod -R a+rX /opt/duckdb-home

# Application code, at the repo's own paths (code finds templates and shared
# configs relative to python/).
WORKDIR /app
COPY python/ /app/python/
COPY templates/ /app/templates/
COPY configuration/ /app/configuration/
COPY documents/help/ /app/documents/help/
COPY scripts/ /app/scripts/
ENV PYTHONPATH=/app/python \
    HOME=/root

CMD ["python", "scripts/atlas_worker.py"]
