release: python manage.py migrate --noinput && python manage.py configure_site
web: gunicorn ks_klimat_kh.wsgi
worker: python manage.py process_notification_outbox --loop 5
scheduler: python manage.py run_scheduler
