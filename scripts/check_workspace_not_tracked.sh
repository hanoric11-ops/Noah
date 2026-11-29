#!/usr/bin/env bash
# Multi-layer guard (§4): защищает workspace/ и секреты от коммитирования.
# Inspired by Sutando's check-workspace-not-tracked.sh.
#
# Слой 1: gitignore (floor) — workspace/ уже в .gitignore.
# Слой 2: pre-commit hook (ceiling) — проверяет staged-файлы на:
#   - workspace/* (данные пользователя)
#   - data/* (базы/секреты/токены)
#   - runtime/manifest.json (генерируется)
#   - жёстко закодированные секреты (api_key/secret/token с значением)
# Нарушение → хук отклоняет commit (exit 1).
set -euo pipefail

VIOLATIONS=0

# 1) workspace/ и data/ не должны быть staged
staged=$(git diff --cached --name-only --diff-filter=ACM 2>/dev/null || true)
if [ -n "$staged" ]; then
    while IFS= read -r f; do
        case "$f" in
            workspace/*|data/*|runtime/manifest.json|*.token|*.pem|*.key)
                echo "❌ GUARD: нельзя коммитить '$f' (данные/workspace/секреты)." >&2
                VIOLATIONS=$((VIOLATIONS+1))
                ;;
        esac
    done <<< "$staged"
fi

# 2) Жёстко закодированные секреты в staged .py/.json
if [ -n "$staged" ]; then
    while IFS= read -r f; do
        case "$f" in
            *.py|*.json|*.txt|*.md)
                # Регламент: api_key/secret/token/password = <значение>
                if git show ":$f" 2>/dev/null | grep -nE \
                    '(api_key|apikey|secret|token|password|passwd)\s*[=:]\s*["'"'"'][A-Za-z0-9_\-]{16,}' >/dev/null 2>&1; then
                    echo "❌ GUARD: в '$f' обнаружен потенциально закодированный секрет." >&2
                    VIOLATIONS=$((VIOLATIONS+1))
                fi
                ;;
        esac
    done <<< "$staged"
fi

if [ "$VIOLATIONS" -gt 0 ]; then
    echo "⚠️  Guard блокирует коммит (${VIOLATIONS} нарушений)." >&2
    echo "   Исправьте или вынесите данные в gitignore." >&2
    exit 1
fi

echo "✅ Guard: workspace/секреты чист."
exit 0
