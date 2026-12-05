# Pinned base image + exact-pinned deps installed with --no-deps => reproducible build.
FROM python:3.12.8-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src

WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-deps -r requirements-dev.txt

COPY pyproject.toml ./
COPY src ./src
COPY tests ./tests

RUN useradd --create-home pms && chown -R pms /app
USER pms

# Invariant + adversarial test suite, then the 50-account x 504-day simulation with independent audit.
CMD ["sh", "-c", "python -m pytest && python -m pms.cli run"]
