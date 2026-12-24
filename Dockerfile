# CPU image. Models are mounted, not baked in, so the image stays small and
# the weights can be reviewed separately.
FROM python:3.12-slim AS build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake
WORKDIR /src
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip wheel --no-cache-dir --wheel-dir /wheels ".[llm,mcp]"

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* && useradd --create-home app
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels
ENV AEROTRACE_HOME=/app
WORKDIR /app
COPY data ./data
RUN mkdir .cache models && chown -R app /app
USER app
EXPOSE 8000
HEALTHCHECK --start-period=300s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health')"
CMD ["aerotrace", "serve", "--host", "0.0.0.0"]
