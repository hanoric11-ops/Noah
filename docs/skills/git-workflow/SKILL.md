---
name: git-workflow
description: Performs Git operations: branching, commits, merges, rebase, diff. Use when the user asks to work with a Git repository.
---

1. Сначала проверь состояние: git status, git branch, git log.
2. Для новых изменений — сделай отдельный branch с описательным именем.
3. Пиши чёткие commit-message: что и зачем, одна задача — один commit.
4. Перед merge — обновь branch и проверь тесты.

Gotchas:
• Не перетывай чужие branch без нужды — ребесе/merge только по необходимости.
• Если путаница с ветками — скажи, как сейчас выглядит репозиторий.
• Не паникуй при конфликтах — объясни, как их разрешить.
