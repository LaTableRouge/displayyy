# Dev-only: runs pre-commit / Ruff in Docker so the host stays clean.
FROM python:3.12-slim

RUN apt-get update -qq \
	&& apt-get install -qy --no-install-recommends git bash libatomic1 \
	&& apt-get clean \
	&& rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir pre-commit==4.3.0

WORKDIR /app

ENTRYPOINT ["pre-commit"]
