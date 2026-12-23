FROM python:3.12-slim AS build
COPY requirements.txt /tmp/
RUN pip wheel --no-cache-dir -w /wheels -r /tmp/requirements.txt
FROM python:3.12-slim
WORKDIR /srv
COPY --from=build /wheels /wheels
RUN pip install --no-index /wheels/*.whl && rm -rf /wheels && mkdir /data && chown 10001:10001 /data
COPY engine.py app.py cli.py ./
COPY templates templates
COPY static static
ENV SIGNAL_DB=/data/signal.db PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
CMD ["uvicorn","app:app","--host","0.0.0.0","--port","8000","--limit-concurrency","32"]
