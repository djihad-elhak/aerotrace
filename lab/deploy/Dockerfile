# Build from the repository root:
#   docker build -f lab/deploy/Dockerfile .                    the website (default)
#   docker build -f lab/deploy/Dockerfile --target answers .   the question service
FROM node:22-alpine AS web
WORKDIR /web
COPY lab/web/package.json lab/web/package-lock.json ./
RUN npm ci
COPY lab/web ./
RUN npm run build

FROM python:3.12-slim AS base
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* && useradd --create-home --uid 10001 lab
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY lab/server ./lab/server
RUN pip install --no-cache-dir -e . -e ./lab/server
COPY data ./data
COPY eval ./eval
ENV AEROTRACE_HOME=/app PYTHONUNBUFFERED=1

# The search models and the index are inside the image: a new copy starts in seconds and needs
# no internet, which is what makes automatic scaling useful.
FROM base AS search
COPY scripts/fetch_models.py ./scripts/fetch_models.py
RUN python scripts/fetch_models.py \
    && python -c "from aerotrace.config import Settings as S; from aerotrace.refresh import build_index as b; print(b(S().corpus_dir))"

FROM search AS answers
RUN mkdir -p /data && chown lab /data
ENV AEROTRACE_AUDIT=/data/audit.jsonl
USER lab
EXPOSE 8000
HEALTHCHECK --start-period=60s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health')"
CMD ["aerotrace", "serve", "--host", "0.0.0.0"]

# The language model of the offline mode. The file is inside the image, so a disconnected site
# downloads nothing.  docker build -f lab/deploy/Dockerfile --target llm .
FROM base AS model
COPY scripts/fetch_models.py ./scripts/fetch_models.py
RUN python scripts/fetch_models.py --llm

FROM ghcr.io/ggml-org/llama.cpp:server AS llm
COPY --from=model /app/models/llm/Qwen3-0.6B-Q4_K_M.gguf /model.gguf
USER 10001
CMD ["--model", "/model.gguf", "--alias", "Qwen3-0.6B-Q4_K_M", "--host", "0.0.0.0", "--port", "8000", "--ctx-size", "8192", "--parallel", "1", "--jinja"]

FROM search
COPY --from=web /web/dist ./lab/web/dist
USER lab
EXPOSE 8080
HEALTHCHECK --start-period=60s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/api/health')"
CMD ["sh", "-c", "aerotrace-lab migrate && if [ \"$LAB_DEMO\" = true ]; then aerotrace-lab load-demo; fi && exec aerotrace-lab serve --host 0.0.0.0"]
