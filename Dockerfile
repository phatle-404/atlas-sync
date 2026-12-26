FROM python:3.13-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

COPY requirements.txt ./
RUN pip install --no-cache-dir --requirement requirements.txt \
    && pip uninstall -y ruff pip

FROM python:3.13-slim AS runtime

LABEL org.opencontainers.image.title="atlas-sync"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    HOME=/home/app \
    TIKTOKEN_CACHE_DIR=/home/app/.cache/tiktoken

RUN /usr/local/bin/python -m pip uninstall -y pip \
    && rm -rf /usr/local/lib/python3.13/ensurepip \
    && groupadd --system app \
    && useradd --system --gid app --create-home --home-dir /home/app app \
    && mkdir -p /app/data /data "$TIKTOKEN_CACHE_DIR" \
    && chown -R app:app /app /data /home/app

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --chown=app:app main.py ./
COPY --chown=app:app config ./config
COPY --chown=app:app src ./src

USER app

RUN python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

CMD ["python", "main.py"]
