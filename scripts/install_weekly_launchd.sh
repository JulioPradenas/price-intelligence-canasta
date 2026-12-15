#!/usr/bin/env bash
# Instala (o reinstala) el LaunchAgent que corre weekly_refresh los lunes a las 09:00, hora local del Mac.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LABEL="com.priceintelligence.canasta.weekly"
TEMPLATE="$ROOT/deploy/launchd/$LABEL.plist.template"
TARGET="$HOME/Library/LaunchAgents/$LABEL.plist"

mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/.dagster_home"
sed "s|__REPO_ROOT__|$ROOT|g" "$TEMPLATE" > "$TARGET"
plutil -lint "$TARGET" >/dev/null
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$TARGET"
launchctl enable "gui/$(id -u)/$LABEL"

echo "Agente instalado: $TARGET"
echo "Corre los lunes a las 09:00 (hora local del Mac)."
echo "Probar ahora: launchctl kickstart -k gui/$(id -u)/$LABEL"
echo "Logs: $ROOT/.dagster_home/weekly_refresh.out y .err"
