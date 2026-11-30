FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 IVAR_DB=/data/ivar.db IVAR_UPLOADS=/data/uploads IVAR_BACKUPS=/data/backups IVAR_TRUST_PROXY=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN mkdir -p /data
VOLUME /data
EXPOSE 8000
# عامل واحد (SQLite) مع عدة خيوط
CMD ["sh", "-c", "gunicorn wsgi:app --bind 0.0.0.0:${PORT:-8000} --workers 1 --threads 8 --timeout 60"]
