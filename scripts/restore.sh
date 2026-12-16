#!/usr/bin/env sh
# Restaura um backup gerado por backup.sh. ATENÇÃO: sobrescreve dados.
set -e
[ -f "$1" ] || { echo "Uso: $0 arquivo.sql.gz"; exit 1; }
printf "Isto vai sobrescrever o banco atual. Digite RESTAURAR para continuar: "
read -r ok
[ "$ok" = "RESTAURAR" ] || { echo "Cancelado."; exit 1; }
gunzip -c "$1" | psql "$(echo "$DATABASE_URL" | sed 's#^postgres://#postgresql://#')"
echo "Restauração concluída."
