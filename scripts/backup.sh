#!/usr/bin/env sh
# Backup do banco do Axion Social (executar dentro do container web/worker).
set -e
DEST="${BACKUP_DIR:-/app/backups}"
mkdir -p "$DEST"
FILE="$DEST/axion-$(date +%Y%m%d-%H%M).sql.gz"
pg_dump --no-owner --no-privileges "$(echo "$DATABASE_URL" | sed 's#^postgres://#postgresql://#')" | gzip > "$FILE"
echo "Backup gerado: $FILE"
# mantém os últimos 14 arquivos
ls -1t "$DEST"/axion-*.sql.gz 2>/dev/null | tail -n +15 | xargs -r rm -f
