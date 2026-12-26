FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . ./
# The local environment is only for this build step: collecting static files
# needs neither a database nor secrets.
RUN DJANGO_ENV=local python manage.py collectstatic --noinput

# The application code stays read-only for the process. New named volumes
# inherit the owner of these directories.
RUN useradd --create-home appuser \
    && mkdir -p /app/media /data \
    && chown appuser:appuser /app/media /app/staticfiles /data
USER appuser

EXPOSE 8000
# No access log: request paths include the Telegram webhook secret.
CMD ["gunicorn", "ks_klimat_kh.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "30", "--max-requests", "1000", "--max-requests-jitter", "100", "--worker-tmp-dir", "/dev/shm"]
