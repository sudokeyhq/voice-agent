# The Haggle Line: one container running the FastAPI server.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    # Settings come from the environment (a Kubernetes Secret), never from a
    # stray .env file baked into the image.
    HAGGLE_DOTENV=0 \
    DB_PATH=/data/haggle.db \
    PORT=8080

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app app
COPY static static
COPY scripts scripts

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin haggle \
    && mkdir /data && chown haggle /data
USER 10001

EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
