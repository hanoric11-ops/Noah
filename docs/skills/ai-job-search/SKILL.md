---
name: ai-job-search
description: Helps with end-to-end job search: candidate profile, vacancy tracking, skill-gap matching, tailored cover letters, interview preparation and safe search links. Use when the user searches for a job, analyzes a vacancy, prepares a resume or cover letter, or tracks applications.
---

Системный навык поиска работы (`ai-job-search`, приоритет Этапа 1).

1. **Профиль соискателя**: уточни или сохрани через действие `job_search` (`action="profile_set"`): целевая должность, ключевые навыки, опыт, желаемая зарплата, формат (`remote`/`hybrid`/`office`) и текст резюме. Данные хранятся локально с изоляцией по профилю пользователя.
2. **Поиск и учёт вакансий**:
   - Для подбора поисковых ссылок используй `job_search(action="search_urls", query=..., city=..., remote=...)` — без прямой отправки персональных данных.
   - Для сохранения интересной вакансии и отслеживания откликов используй `job_search(action="vacancy_add" | "vacancy_list" | "vacancy_update")`.
3. **Анализ совместимости (match & gap analysis)**:
   - Вызывай `job_search(action="match", vacancy_text=...)` или `vacancy_id=...` — получишь процент совпадения, совпавшие навыки, недостающие требования и рекомендации, что подсветить в резюме.
4. **Сопроводительное письмо и интервью**:
   - `job_search(action="cover_letter", ...)` — черновик письма на русском или английском без выдуманных достижений.
   - `job_search(action="interview_prep", ...)` — технические вопросы по стеку, поведенческие вопросы STAR и вопросы работодателю.

Правила:
• Опирайся только на реальный опыт и навыки из профиля/резюме пользователя — никогда не выдумывай несуществующий стаж или проекты.
• Перед отправкой запросов во внешние поисковики пропускай текст через DLP-контроль (не отправляй номер паспорта, карт, ключи или личные контакты).
