---
name: noah-integrations-work
description: Works with Noah's integrations: n8n workflows, browser-use, code review, web. Use when the user uses or configures integrations.
---

1. n8n — actions/n8n.py: список потоков (n8n_list_workflows), запуск
     (n8n_run_workflow, confirm), выполнения (n8n_executions).
2. Browser-use — actions/browser_use.py: интернет в отдельном
   headless-браузере (browser_search, confirm).
3. Анализ кода — actions/code_review.py: AST + VirusTotal (analyze_code).
4. Поиск — actions/web.py: web_search, get_weather.

Gotchas:
• n8n и браузер — требуют подтверждения при выполнении.
• Browser-use работает без личного браузера.
• Анализ кода — только чтение.
