FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    TZ=UTC

WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY src ./src
COPY samples ./samples
COPY tests ./tests
COPY benchmarks ./benchmarks
COPY scripts ./scripts

RUN python3 -m unittest discover -s tests -v

CMD ["--input", "samples/batch_mixed_conventions.json", "--summary", "--pretty"]
ENTRYPOINT ["python3", "-m", "bond_engine.cli"]
