#!/usr/bin/env bash
set -euo pipefail

LABEL="com.priceintelligence.canasta.weekly"
TARGET="$HOME/Library/LaunchAgents/$LABEL.plist"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
rm -f "$TARGET"
echo "Agente desinstalado: $LABEL"
