FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    TZ=UTC

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY src ./src
COPY tests ./tests

RUN python3 -m unittest discover -s tests -v

CMD ["--input", "src/bond_engine/samples/batch_mixed_conventions.json", "--summary", "--pretty"]
ENTRYPOINT ["python3", "-m", "bond_engine.cli"]
