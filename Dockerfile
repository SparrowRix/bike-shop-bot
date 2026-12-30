FROM python:3.13-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

FROM base AS test
COPY requirements-dev.txt pytest.ini ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY bot bot
COPY tests tests
CMD ["pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS prod
COPY bot bot
RUN useradd --create-home --uid 10001 app && mkdir /data && chown app:app /data
USER app
ENV DB_PATH=/data/shop.db
VOLUME /data
CMD ["python", "-m", "bot"]
