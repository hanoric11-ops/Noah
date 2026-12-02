---
name: urlscan-check
description: Evaluates suspicious URLs and domains for phishing signs, homoglyphs, redirect tricks, unsafe schemes and host whitelist compliance. Use when checking a link before opening or integrating an external endpoint.
---

Безопасный разбор ссылок и доменов (`urlscan-check`, паттерн `urlscan.io`).

1. **Статический разбор URL до перехода**:
   - Проверь схему (HTTPS предпочтительно; опасны `javascript:`, `data:`, `file:` извне), порт, наличие userinfo (`user@host`), Punycode (`xn--`), омоглифы и лишние поддомены.
   - Проверь соответствие домена белому списку надзирателя (`ALLOWED_HOSTS`).
2. **Поиск признаков фишинга**:
   - Сравни реальный домен второго уровня с брендом, который имитирует ссылка; обрати внимание на длинные query-редиректы (`?url=`, `?next=`).
3. **Итоговый вердикт**:
   - Дай чёткую оценку: безопасно / требует проверки / подозрительно, и не открывай подозрительную ссылку без явного подтверждения хозяина.
