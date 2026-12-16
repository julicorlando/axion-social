#!/usr/bin/env sh
# Compila o Tailwind localmente e copia as bibliotecas JS (sem CDN em produção).
set -e
cd "$(dirname "$0")/.."
mkdir -p static/vendor static/css
cp node_modules/htmx.org/dist/htmx.min.js static/vendor/
cp node_modules/alpinejs/dist/cdn.min.js static/vendor/alpine.min.js
cp node_modules/chart.js/dist/chart.umd.min.js static/vendor/chart.min.js
cp node_modules/fullcalendar/index.global.min.js static/vendor/fullcalendar.min.js
cp node_modules/@fullcalendar/core/locales/pt-br.global.min.js static/vendor/fullcalendar-pt-br.min.js
cp node_modules/lucide/dist/umd/lucide.min.js static/vendor/lucide.min.js
cp node_modules/fabric/dist/index.min.js static/vendor/fabric.min.js
# remove referências a source maps (não distribuídos)
for f in static/vendor/*.js; do sed -i -e "s:^//# sourceMappingURL=.*$::" -e "s:/\*# sourceMappingURL=[^*]*\*/::" "$f"; done
npx @tailwindcss/cli -i assets/tailwind.css -o static/css/app.css --minify
echo "Assets prontos."
