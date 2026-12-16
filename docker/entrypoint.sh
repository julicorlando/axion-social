#!/usr/bin/env sh
set -e
ROLE="${1:-web}"
export AXION_ROLE="$ROLE"

wait_for_db() {
  python - <<'PY'
import os, sys, time
import psycopg
url = os.environ.get("DATABASE_URL", "")
for i in range(60):
    try:
        psycopg.connect(url.replace("postgres://", "postgresql://", 1), connect_timeout=3).close()
        sys.exit(0)
    except Exception as exc:  # noqa: BLE001
        print(f"Aguardando banco de dados... ({exc.__class__.__name__})", flush=True)
        time.sleep(2)
sys.exit("Banco de dados indisponível.")
PY
}

case "$ROLE" in
  web)
    wait_for_db
    python manage.py migrate --noinput
    python manage.py bootstrap_axion
    exec gunicorn config.wsgi:application \
      --bind 0.0.0.0:8000 \
      --workers "${WEB_CONCURRENCY:-3}" \
      --timeout 120 \
      --forwarded-allow-ips="*" \
      --access-logfile - --error-logfile -
    ;;
  worker)
    wait_for_db
    exec celery -A config worker --loglevel=INFO --concurrency="${CELERY_CONCURRENCY:-2}" --max-tasks-per-child=200
    ;;
  beat)
    wait_for_db
    exec celery -A config beat --loglevel=INFO --pidfile= --scheduler django_celery_beat.schedulers:DatabaseScheduler
    ;;
  manage)
    shift
    exec python manage.py "$@"
    ;;
  *)
    exec "$@"
    ;;
esac
