"""Системные навыки Ноя по формату SKILL.md.

SKILL.md — портативный формат навыков (Agent Skills open specification):
справочник с YAML-frontmatter (name, description) + Markdown-тело с
инструкциями. Ной загружает навыки из папки, показывает список и
подкладывает релевантные инструкции в контекст мозга — как блок памяти,
но для «как делать X».

Где ищет:
  • data/skills/<название>/SKILL.md   — навыки пользователя;
  • docs/skills/<название>/SKILL.md   — навыки из документации;
  • config skills.dir — переопределение.

Формат (frontmatter обязательный: name, description):
    ---
    name: pdf-processing
    description: Extracts text from PDF files. Use when working with PDFs.
    ---
    Step-by-step instructions in Markdown...

Безопасность: чтение и парсинг локальных файлов; ни одно действие
не выполняет команду из тела навыка — тело только подкладывается в
контекст мозга как инструкция. Это безопасно (read-only).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import tempfile
from pathlib import Path

from noah.config import load as _load_cfg
from noah import BASE_DIR, RESOURCE_DIR

CONFIG = _load_cfg()

# frontmatter: --- ... ---
_FRONT_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)

# Имя: lowercase, digits, hyphens, ≤64, без запятых/пробелов.
_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

# русскоязычные ключевые слова → навыки. Помогает релевантности, когда
# описание на английском (формат SKILL.md), а запрос на русском.
_RU_KEYWORDS: dict[str, list[str]] = {
    # документы
    "документ": ["docx-editing", "pdf-processing", "ocr-extraction", "markdown-formatting", "travel-documents"],
    "pdf": ["pdf-processing"],
    "word": ["docx-editing"],
    "ворд": ["docx-editing"],
    "эксел": ["spreadsheet-analysis"],
    "таблица": ["spreadsheet-analysis"],
    "презентация": ["pptx-presentations"],
    "маркдаун": ["markdown-formatting"],
    "распозна": ["ocr-extraction"],
    "фото": ["ocr-extraction", "photo-editing"],
    "скрин": ["ocr-extraction", "pc-system-control"],
    "скриншот": ["ocr-extraction", "pc-system-control"],
    # разработка
    "код": ["code-review", "debugging", "refactoring", "test-writing"],
    "проверь код": ["code-review"],
    "ревью": ["code-review"],
    "баг": ["debugging", "packing-list"],
    "ошибк": ["debugging"],
    "тести": ["test-writing"],
    "тест": ["test-writing"],
    "git": ["git-workflow"],
    "ветка": ["git-workflow"],
    "коммит": ["git-workflow"],
    "рефактор": ["refactoring"],
    "sql": ["sql-queries"],
    "база": ["sql-queries"],
    "эндпоинт": ["api-design"],
    "api": ["api-design"],
    # исследование
    "поиск": ["web-research"],
    "найти в интернете": ["web-research"],
    "интернет": ["web-research"],
    "нагугли": ["web-research"],
    "проверь факт": ["fact-checking"],
    "истинность": ["fact-checking"],
    "верно ли": ["fact-checking"],
    "кратко": ["summarization"],
    "суммари": ["summarization"],
    "сжатие": ["summarization"],
    "вкратце": ["summarization"],
    "цитат": ["citation-management"],
    "литератур": ["literature-review"],
    "обзор": ["literature-review"],
    # письмо
    "напиши письм": ["email-drafting"],
    "письм": ["email-drafting"],
    "написать": ["writing-assistant"],
    "написать текст": ["writing-assistant"],
    "напиши текст": ["writing-assistant"],
    "перевед": ["translation"],
    "перевод": ["translation"],
    "проверь текст": ["proofreading"],
    "редактир": ["proofreading"],
    "правильн": ["proofreading"],
    "отчёт": ["report-writing"],
    "отчет": ["report-writing"],
    "репорт": ["report-writing"],
    # наука
    "математика": ["math-problems"],
    "решить задач": ["math-problems"],
    "математик": ["math-problems"],
    "решить": ["math-problems"],
    "задачу": ["math-problems"],
    "данные": ["data-analysis"],
    "анализ данных": ["data-analysis"],
    "статистик": ["statistics"],
    "физик": ["physics-help"],
    "хим": ["chemistry-help"],
    # система
    "диагности": ["system-diagnostics"],
    "почини": ["system-diagnostics", "repair-guide"],
    "авари": ["system-diagnostics"],
    "безопасность": ["security-audit"],
    "аудит": ["security-audit"],
    "бэкап": ["backup-strategy"],
    "оптимиз": ["performance-tuning", "noah-speed-optimization"],
    "скорость": ["performance-tuning"],
    "тормоз": ["performance-tuning"],
    # продуктивность
    "план": ["planning"],
    "организуй": ["planning"],
    "заметк": ["note-taking"],
    "отметк": ["note-taking"],
    "расписание": ["time-management"],
    "время": ["time-management"],
    "совещание": ["meeting-notes"],
    "встреча": ["meeting-notes", "meeting-facilitation", "event-planning"],
    # креатив
    "история": ["story-writing"],
    "рассказ": ["story-writing"],
    "идеи": ["brainstorming"],
    "стих": ["poetry-help"],
    "поэм": ["poetry-help"],
    # финансы
    "бюджет": ["budget-planning", "finance-budget-builder", "budget-tracking", "finance-overview"],
    "расход": ["expense-tracking", "finance-expense-analyzer", "budget-tracking"],
    "трат": ["expense-tracking"],
    "деньг": ["budget-planning", "expense-tracking"],
    # образование
    "учеба": ["learning-plan", "flashcards", "study-scheduling"],
    "учиться": ["learning-plan"],
    "учебу": ["learning-plan"],
    "упражнен": ["flashcards", "fitness-plan"],
    "карточк": ["flashcards"],
    "эссе": ["essay-writing"],
    "сочинен": ["essay-writing"],
    "выступлен": ["presentation-speech"],
    "речь": ["presentation-speech", "voice-practice"],
    "реферат": ["essay-writing", "report-writing"],
    # здоровье
    "здоров": ["health-record"],
    "симптом": ["health-record"],
    "препарат": ["health-record"],
    "таблетк": ["health-record"],
    "приём": ["health-record"],
    "фитнес": ["fitness-plan"],
    "трениров": ["fitness-plan"],
    "рацион": ["nutrition-tracking", "meal-planning"],
    "питани": ["nutrition-tracking"],
    "калори": ["nutrition-tracking", "cal-scanner"],
    "еда": ["nutrition-tracking", "meal-planning", "cooking-recipe", "quick-meal"],
    # путешествия
    "путешеств": ["trip-planning", "travel-research"],
    "поездк": ["trip-planning", "packing-list"],
    "маршрут": ["trip-planning", "driving-plan"],
    "поезд": ["trip-planning"],
    "отдых": ["trip-planning", "travel-research"],
    "туризм": ["travel-research"],
    "достопримет": ["travel-research"],
    "чемодан": ["packing-list"],
    "вещь": ["packing-list"],
    # дом
    "домо": ["home-inventory"],
    "домохоз": ["home-inventory"],
    "инвентар": ["home-inventory"],
    "хозяйств": ["home-inventory"],
    "почин": ["repair-guide"],
    "ремонт": ["repair-guide"],
    "покупат": ["shopping-list"],
    "покупок": ["shopping-list"],
    "список покупок": ["shopping-list"],
    "покупа": ["shopping-list"],
    # авто
    "авто": ["car-maintenance", "driving-plan"],
    "машин": ["car-maintenance", "driving-plan"],
    "автомобил": ["car-maintenance"],
    "обслуживание": ["car-maintenance"],
    "пробег": ["car-maintenance"],
    "дорога": ["driving-plan"],
    "автопутешеств": ["driving-plan"],
    # медиа
    "соцсеть": ["social-media"],
    "соцсет": ["social-media"],
    "пост": ["social-media", "content-creation"],
    "блог": ["content-creation", "blog-writing"],
    "контент": ["content-creation"],
    "видео": ["video-script", "content-creation"],
    "ролик": ["video-script"],
    "видеосценарий": ["video-script"],
    # бизнес
    "маркетинг": ["marketing-plan"],
    "продаж": ["sales-pitch"],
    "предлож": ["sales-pitch"],
    "клиент": ["customer-support", "sales-pitch"],
    "поддержк": ["customer-support"],
    "обращен": ["customer-support"],
    "проект": ["project-planning"],
    "проекта": ["project-planning"],
    "планирование": ["project-planning", "planning"],
    # юридическое
    "право": ["legal-guide"],
    "юрид": ["legal-guide"],
    "договор": ["contract-review", "legal-guide"],
    "контракт": ["contract-review"],
    "обязательств": ["contract-review"],
    "юрист": ["legal-guide"],
    # технологии
    "установка": ["tech-setup"],
    "настроек": ["tech-setup", "network-setup"],
    "настрой": ["tech-setup", "network-setup"],
    "программ": ["tech-setup"],
    "синхрониз": ["cloud-sync"],
    "облак": ["cloud-sync"],
    "хранение": ["cloud-sync"],
    "пароль": ["password-manager"],
    "пароли": ["password-manager"],
    "сеть": ["network-setup", "pc-network-monitor"],
    "вайфай": ["network-setup"],
    "wi-fi": ["network-setup"],
    "рутер": ["network-setup"],
    "устройств": ["device-troubleshoot"],
    "принтер": ["device-troubleshoot"],
    "монитор": ["device-troubleshoot"],
    # дизайн
    "дизайн": ["ui-ux-pro-max", "design-system", "layout-design", "color-palette", "typography", "icon-design"],
    "ui": ["ui-ux-pro-max", "design-system"],
    "ux": ["ui-ux-pro-max", "design-system"],
    "палитр": ["ui-ux-pro-max", "color-palette"],
    "цвет": ["color-palette", "ui-ux-pro-max"],
    "цвета": ["color-palette", "ui-ux-pro-max"],
    "шрифт": ["typography", "ui-ux-pro-max"],
    "шрифты": ["typography", "ui-ux-pro-max"],
    "верстк": ["layout-design", "ui-ux-pro-max"],
    "макет": ["layout-design", "ui-ux-pro-max"],
    "лендинг": ["ui-ux-pro-max", "layout-design"],
    "дашборд": ["ui-ux-pro-max", "design-system"],
    "иконк": ["icon-design", "ui-ux-pro-max"],
    "график": ["design-system", "ui-ux-pro-max"],
    # искусство
    "рисов": ["art-style", "sketch-practice"],
    "художеств": ["art-style"],
    "картин": ["art-style", "image-prompt"],
    "зарисовк": ["sketch-practice"],
    "эскиз": ["sketch-practice"],
    "промпт": ["image-prompt", "nemo-helix-prompt-master"],
    "образован": ["image-prompt"],
    "раскраск": ["coloring-guide"],
    "иллюстрац": ["coloring-guide"],
    # музыка (объединено с Блоком 2 без дубликата ключа)
    "музык": ["music-services", "music-practice", "songwriting", "music-theory", "playlist-curation"],
    "музыка": ["music-practice", "songwriting", "music-theory", "playlist-curation"],
    "играть": ["music-practice"],
    "инструмент": ["music-practice"],
    "песн": ["songwriting"],
    "текст песни": ["songwriting"],
    "плейлист": ["playlist-curation"],
    "теория": ["music-theory"],
    # кулинария
    "готовк": ["cooking-recipe", "baking-guide", "meal-planning"],
    "приготов": ["cooking-recipe", "baking-guide", "meal-planning"],
    "рецепт": ["cooking-recipe"],
    "рецепты": ["cooking-recipe"],
    "блюдо": ["cooking-recipe"],
    "печен": ["baking-guide"],
    "выпечк": ["baking-guide"],
    "продукт": ["grocery-organization", "shopping-list"],
    "продукты": ["grocery-organization"],
    "хранение продуктов": ["grocery-organization"],
    # события
    "мероприят": ["event-planning"],
    "событ": ["event-planning"],
    "инвайт": ["invitation-draft"],
    "приглашен": ["invitation-draft"],
    "приглашение": ["invitation-draft"],
    "подарк": ["gift-guide"],
    "подарок": ["gift-guide"],
    "предложить подарок": ["gift-guide"],
    # психология
    "цели": ["goal-setting"],
    "цель": ["goal-setting"],
    "привычк": ["habit-building"],
    "привычка": ["habit-building"],
    "стресс": ["stress-management"],
    "напряг": ["stress-management"],
    "расслабл": ["stress-management"],
    "тайм-блок": ["time-blocking"],
    "расписание дня": ["time-blocking"],
    "медитац": ["mindfulness-practice"],
    "осознан": ["mindfulness-practice"],
    # ремесло и хобби
    "рукодел": ["craft-guide"],
    "рукодельн": ["craft-guide"],
    "самоделк": ["craft-guide"],
    "вязан": ["knitting-guide"],
    "вязание": ["knitting-guide"],
    "плетен": ["knitting-guide"],
    "деревообработк": ["woodworking-guide"],
    "пилк": ["woodworking-guide"],
    "сад": ["gardening-guide"],
    "растен": ["gardening-guide"],
    "цветоч": ["gardening-guide"],
    "обработка фото": ["photo-editing"],
    "обработка фотограф": ["photo-editing"],
    # спорт
    "спорт": ["sport-training"],
    "тренировк": ["sport-training"],
    "бег": ["running-plan"],
    "бега": ["running-plan"],
    # язык
    "язык": ["language-learning"],
    "иностран": ["language-learning"],
    "словар": ["vocabulary-practice"],
    "слова": ["vocabulary-practice"],
    # карьера и поиск работы (ai-job-search)
    "карьер": ["career-planning", "ai-job-search"],
    "работа": ["ai-job-search", "career-planning", "resume-writing", "interview-prep"],
    "резюме": ["ai-job-search", "resume-writing"],
    "анкета": ["resume-writing"],
    "интервью": ["ai-job-search", "interview-prep"],
    "собесед": ["ai-job-search", "interview-prep"],
    "ваканс": ["ai-job-search"],
    "hh": ["ai-job-search"],
    "хабр карьера": ["ai-job-search"],
    "сопроводительн": ["ai-job-search"],
    "отклик": ["ai-job-search"],
    "поиск работы": ["ai-job-search"],
    "трудоустрой": ["ai-job-search"],
    "оффер": ["ai-job-search"],
    # дополнительные полезные навыки
    "быстр": ["quick-meal"],
    "еду": ["quick-meal"],
    "простое блюдо": ["quick-meal"],
    "подарок обёртк": ["gift-wrapping"],
    "подарочк": ["gift-wrapping", "gift-guide"],
    "поздравлен": ["card-writing"],
    "открытк": ["card-writing"],
    "оформлен": ["home-decoration"],
    "декор": ["home-decoration"],
    "украшен": ["home-decoration"],
    "дерево": ["plant-care", "gardening-guide"],
    "фиалк": ["plant-care"],
    "растения": ["plant-care", "gardening-guide"],
    "сезонн": ["seasonal-prep"],
    "готовиться": ["seasonal-prep"],
    "праздник": ["holiday-planning", "event-planning"],
    "новогодн": ["holiday-planning"],
    "фотограф": ["photo-organization", "photo-editing", "photography-guide"],
    "фотоальбом": ["photo-organization"],
    "архив": ["document-organization"],
    "разложить файлы": ["document-organization"],
    "память": ["memory-technique"],
    "запоминан": ["memory-technique"],
    "читать": ["reading-plan"],
    "книги": ["reading-plan", "book-recommendation"],
    "обмен языком": ["language-exchange"],
    "голос": ["voice-practice"],
    "танц": ["dance-practice"],
    "фотографи": ["photography-guide"],
    "видеомонтаж": ["video-editing"],
    "монтаж видео": ["video-editing"],
    "звук": ["audio-editing"],
    "аудиомонтаж": ["audio-editing"],
    "новости": ["news-summary"],
    "события": ["news-summary", "event-recap"],
    "факт": ["fact-vs-opinion"],
    "мнение": ["fact-vs-opinion"],
    "решение": ["decision-making"],
    "решать": ["decision-making"],
    "риск": ["risk-assessment"],
    "оценка риск": ["risk-assessment"],
    "контроль бюджет": ["budget-tracking"],
    "акци": ["stock-watch"],
    "рынок": ["stock-watch"],
    "крипта": ["crypto-basics"],
    "криптовалют": ["crypto-basics"],
    "налог": ["tax-basics", "finance-tax-prep"],
    "налоги": ["tax-basics", "finance-tax-prep"],
    "шаблон письм": ["email-template"],
    "шаблон": ["email-template"],
    "форма": ["form-filling"],
    "заполнить форму": ["form-filling"],
    "документы": ["form-filling", "document-organization", "travel-documents"],
    # 补充类别
    "экзамен": ["exam-prep"],
    "научный проект": ["science-fair"],
    "истори": ["history-research"],
    "географи": ["geography-help"],
    "биологи": ["biology-help"],
    "цифровое искусств": ["digital-art"],
    "комикс": ["comic-drawing"],
    "персонаж": ["character-design"],
    "3d": ["3d-modeling"],
    "модель": ["3d-modeling"],
    "художественн": ["fiction-writing"],
    "проза": ["fiction-writing"],
    "редактирован стих": ["poetry-editing"],
    "сценар": ["script-writing"],
    "общение": ["communication-skills"],
    "связь": ["communication-skills"],
    "конфликт": ["conflict-resolution"],
    "выступление": ["public-speaking", "presentation-speech"],
    "нетворкинг": ["networking"],
    "связи": ["networking"],
    "инвестици": ["investment-basics"],
    "вложения": ["investment-basics"],
    "долги": ["debt-management", "finance-debt-plan"],
    "кредит": ["debt-management", "finance-debt-plan"],
    "накоплен": ["savings-plan"],
    "сохранить": ["savings-plan"],
    "задач": ["task-management", "planning"],
    "почта": ["email-organization", "email-template", "email-drafting"],
    "почтовое": ["email-organization"],
    "фокус": ["focus-work"],
    "концентрац": ["focus-work"],
    "фильм": ["movie-recommendation"],
    "кино": ["movie-recommendation"],
    "книга": ["book-recommendation"],
    "игра": ["game-recommendation"],
    "итог": ["event-recap"],
    "итоги": ["event-recap"],
    "домоводств": ["household-management"],
    "домашн": ["household-management"],
    "ребено": ["child-routine"],
    "ребёнк": ["child-routine"],
    "дет": ["child-routine"],
    "питомец": ["pet-care"],
    "кошк": ["pet-care"],
    "собак": ["pet-care"],
    "виза": ["travel-documents"],
    "сервер": ["server-setup"],
    "база данных": ["database-admin"],
    "безопасн": ["security-hardening", "security-audit"],
    "защита": ["security-hardening"],
    # ===== работа с ПК =====
    "файл": ["pc-file-management", "document-organization"],
    "файлы": ["pc-file-management", "document-organization"],
    "папк": ["pc-file-management"],
    "поиск файл": ["pc-file-management"],
    "открыть файл": ["pc-file-management"],
    "процесс": ["pc-system-control"],
    "процессы": ["pc-system-control"],
    "запустить программ": ["pc-system-control"],
    "открыть программ": ["pc-system-control"],
    "громкость": ["pc-system-control"],
    "автоматиз": ["pc-automation-routines"],
    "рутину": ["pc-automation-routines"],
    "диск": ["pc-disk-maintenance"],
    "очисть диск": ["pc-disk-maintenance"],
    "освобождать место": ["pc-disk-maintenance"],
    "буфер обмена": ["pc-clipboard-work"],
    "буфер": ["pc-clipboard-work"],
    "автозагрузк": ["pc-startup-management"],
    "запуск с компьютера": ["pc-startup-management"],
    "соединения": ["pc-network-monitor"],
    "батарея": ["pc-battery-power"],
    "заряд": ["pc-battery-power"],
    "энергосбереж": ["pc-battery-power"],
    # ===== структура Ноя =====
    "структур": ["noah-structure"],
    "нод": ["noah-structure"],
    "архитектур": ["noah-structure"],
    "скорость ноя": ["noah-speed-optimization"],
    "надзиратель": ["noah-security-audit"],
    "безопасность ноя": ["noah-security-audit"],
    "самоуправлен": ["noah-self-management"],
    "управление ноем": ["noah-self-management"],
    "многофункциональ": ["noah-multifunction-use"],
    "возможности ноя": ["noah-multifunction-use"],
    "голос ноя": ["noah-voice-work"],
    "уши ноя": ["noah-voice-work"],
    "рот ноя": ["noah-voice-work"],
    "разум ноя": ["noah-mind-work"],
    "память ноя": ["noah-mind-work"],
    "интеграци": ["noah-integrations-work"],
    "потоки n8n": ["noah-integrations-work"],
    "данные ноя": ["noah-data-management"],
    "бэкап ноя": ["noah-data-management", "backup-strategy"],
    # ===== финансы =====
    "финансы": ["finance-overview", "budget-planning", "budget-tracking", "finance-budget-builder", "finance-expense-analyzer", "finance-savings-optimizer"],
    "траты": ["finance-expense-analyzer", "expense-tracking"],
    "доходы": ["finance-overview", "finance-budget-builder"],
    "сбереж": ["finance-savings-optimizer", "savings-plan"],
    "инвестиции": ["finance-investment-plan", "investment-basics"],
    "инвестирова": ["finance-investment-plan"],
    "счёт": ["finance-invoice-tracker"],
    "чеки": ["finance-invoice-tracker"],
    # ===== планы =====
    "план на день": ["plan-daily", "time-management"],
    "распорядок дня": ["plan-daily"],
    "день": ["plan-daily"],
    "план на неделю": ["plan-weekly"],
    "неделя": ["plan-weekly"],
    "план на месяц": ["plan-monthly"],
    "месяц": ["plan-monthly"],
    "прогноз на месяц": ["plan-monthly"],
    "план проект": ["plan-project", "project-planning"],
    "прогноз проект": ["plan-project"],
    "жизненные цели": ["plan-life-goals", "goal-setting"],
    "цели жизни": ["plan-life-goals"],
    "план встреч": ["plan-meeting", "meeting-facilitation", "event-planning"],
    "разбиение задач": ["plan-task-breakdown", "task-management"],
    "разбить задачу": ["plan-task-breakdown"],
    # ===== бизнес =====
    "бизнес": ["business-model-canvas", "business-strategy", "business-marketing-plan", "business-financial-plan", "business-ops-plan"],
    "бизнес-модель": ["business-model-canvas"],
    "модель бизнес": ["business-model-canvas"],
    "стратеги": ["business-strategy"],
    "бизнес-стратеги": ["business-strategy"],
    "маркетинг план": ["business-marketing-plan", "marketing-plan"],
    "поток продаж": ["business-sales-funnel", "sales-pitch"],
    "funnel": ["business-sales-funnel"],
    "финансов план бизнес": ["business-financial-plan"],
    "финансовый план бизнес": ["business-financial-plan"],
    "лояльность": ["business-customer-retention"],
    "удержание": ["business-customer-retention"],
    "roadmap": ["business-product-roadmap"],
    "дорожная карта": ["business-product-roadmap"],
    "операционный план": ["business-ops-plan"],
    # ===== Тематические паки навыков =====
    "научн": ["scientific-research"],
    "гипотез": ["scientific-research"],
    "эксперимент": ["scientific-research"],
    "tdd": ["superpowers-workflow", "test-writing"],
    "воркфлоу": ["workflow-builder", "superpowers-workflow"],
    "план разработ": ["superpowers-workflow"],
    "диаграмм": ["archify-diagrams"],
    "mermaid": ["archify-diagrams"],
    "блок-схем": ["archify-diagrams"],
    "ui/ux": ["ui-ux-pro-max", "ui-ux-pro"],
    "ux-аудит": ["ui-ux-pro"],
    "интерфейс": ["ui-ux-pro"],
    "дизайн-аудит": ["ui-ux-pro"],
    "ссылк": ["urlscan-check"],
    "фишинг": ["urlscan-check"],
    "url-адрес": ["urlscan-check"],
    "кбжу": ["cal-scanner", "nutrition-tracking"],
    "бжу": ["cal-scanner", "nutrition-tracking"],
    "блюд": ["cal-scanner", "cooking-recipe"],
    "glb": ["grab3d-assets", "3d-modeling"],
    "аватар": ["grab3d-assets"],
    "риггинг": ["grab3d-assets"],
    "реверс": ["reverse-sandbox-audit"],
    "статический анализ": ["reverse-sandbox-audit", "code-review"],
    "подозрительный файл": ["reverse-sandbox-audit"],
    # ===== K-Dense-AI научные навыки (177) =====
    "биоинформат": ["biopython", "scikit-bio", "scanpy", "alphagenome"],
    "геном": ["alphagenome", "biopython", "scikit-bio"],
    "днк": ["biopython", "alphagenome"],
    "рнк": ["scanpy", "bulk-rnaseq", "biopython"],
    "одноклеточ": ["scanpy", "anndata"],
    "белок": ["esm", "biopython"],
    "молекул": ["rdkit", "datamol", "deepchem", "torchdrug"],
    "хемоинформат": ["rdkit", "datamol"],
    "квантов": ["qiskit", "cirq"],
    "астроном": ["astropy"],
    "символьн": ["sympy"],
    "нейронаук": ["neurokit2", "neuropixels-analysis"],
    "экг": ["neurokit2"],
    "клиническ": ["clinical-reports", "clinical-decision-support", "pyhealth"],
    "грант": ["research-grants"],
    "научная статья": ["scientific-writing", "bgpt-paper-search", "peer-review"],
    "научный график": ["scientific-visualization", "matplotlib"],
    "статистическ": ["statistical-analysis", "statsmodels", "pymc"],
    "регресси": ["statsmodels", "scikit-learn"],
    "кластериз": ["scikit-learn", "scanpy"],
    "граф": ["networkx", "archify-diagrams"],
    "постер": ["latex-posters"],
    "реценз": ["peer-review", "scholar-evaluation"],
    # ===== NeMo Helix (оценка, безопасность, оптимизация) =====
    "хеликс": ["nemo-helix-compass", "nemo-helix-evals", "nemo-helix-guardrails", "nemo-helix-hardener"],
    "гардрейл": ["nemo-helix-guardrails"],
    "джейлбрейк": ["nemo-helix-guardrails", "nemo-helix-hardener"],
    "jailbreak": ["nemo-helix-guardrails", "nemo-helix-hardener"],
    "pii": ["nemo-helix-guardrails", "nemo-helix-safe-synth"],
    "компас": ["nemo-helix-compass"],
    "трейс": ["nemo-helix-compass"],
    "evals": ["nemo-helix-evals"],
    "оценка агента": ["nemo-helix-evals"],
    # ===== Блок 2: Музыка, диктовка, экранный переводчик =====
    "трек": ["music-services"],
    "плеер": ["music-services"],
    "диктовк": ["voice-dictation"],
    "голосовой ввод": ["voice-dictation"],
    "перевод экран": ["screen-translator", "translation"],
    "переведи экран": ["screen-translator", "translation"],
    # ===== Блок 3: Companion Life, Граф знаний, Window Perching =====
    "не беспокоить": ["companion-life"],
    "отдыхай": ["companion-life"],
    "тихие часы": ["companion-life"],
    "граф знан": ["knowledge-graph"],
    "связи знан": ["knowledge-graph"],
    "присажива": ["window-perching"],
    "на окна": ["window-perching"],
    # ===== Блок 4: Workflow Builder, Folder RAG, Code-агент =====
    "цепочк": ["workflow-builder"],
    "индекс папок": ["folder-rag"],
    "база знаний по папк": ["folder-rag"],
    "код-агент": ["code-agent-cli", "code-review"],
    "аудит проект": ["code-agent-cli"],
    # ===== Блок 5–6: Игровой коуч, быстрая палитра и PWA пульт =====
    "игровой коуч": ["game-coach"],
    "подсказка по игре": ["game-coach"],
    "палитра команд": ["quick-palette"],
    "быстрая команда": ["quick-palette"],
    "pwa": ["mobile-pwa-deck"],
    "мобильный пульт": ["mobile-pwa-deck"],
    "пульт на телефон": ["mobile-pwa-deck"],
    "native core": ["native-core"],
    "нативное ядро": ["native-core"],
    "полка файлов": ["island-shelf-focus"],
    "pomodoro": ["island-shelf-focus"],
    "помодоро": ["island-shelf-focus"],
    "микшер": ["island-shelf-focus"],
    "яркость": ["island-shelf-focus"],
    "запаркуй": ["companion-offline-park"],
    "отложи задачу": ["companion-offline-park"],
    "верни отложенное": ["companion-offline-park"],
    "оффлайн команд": ["companion-offline-park"],
    "ночной дайджест": ["companion-offline-park"],
    "teach me": ["teach-me-avatar"],
    "прожектор": ["teach-me-avatar"],
    "пошаговое обуч": ["teach-me-avatar"],
    "танец аватара": ["teach-me-avatar"],
    "поглаживан": ["teach-me-avatar"],
    "ход мыслей": ["chat-cards-kanban"],
    "таймлайн": ["chat-cards-kanban"],
    "канбан": ["chat-cards-kanban"],
    "smart карточк": ["chat-cards-kanban"],
    "hardener": ["nemo-helix-hardener"],
    "редтим": ["nemo-helix-hardener"],
    "switchyard": ["nemo-helix-switchyard"],
    "оптимизация промпта": ["nemo-helix-prompt-master"],
    "синтетический датасет": ["nemo-helix-safe-synth"],
    "найди навык": ["find-skills"],
    "подбери навык": ["find-skills"],
    "установи навык": ["find-skills"],
    "секреты": ["secrets-vault", "security-audit"],
    "сейф секретов": ["secrets-vault"],
    "утечка ключей": ["secrets-vault", "security-audit"],
    "анти-слоп": ["unslop-design"],
    "улучши дизайн": ["unslop-design"],
    "ии-дизайн": ["unslop-design"],
    "3d модель": ["3d-modeling"],
    "сгенерируй 3d": ["3d-modeling"],
}

def _parse_frontmatter(text: str) -> tuple[dict, str]:
    """Возвращает (поле, тело). Читает только верхнеуровневые поля YAML frontmatter."""
    m = _FRONT_RE.match(text.lstrip())
    if not m:
        return {}, text
    fm = m.group(1)
    body = m.group(2)
    fields: dict[str, str] = {}
    multiline_key: str | None = None
    multiline_buf: list[str] = []
    for raw in fm.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if raw[:1] in (" ", "\t", "-"):
            if multiline_key is not None:
                multiline_buf.append(raw.strip())
            continue
        if multiline_key is not None:
            fields[multiline_key] = " ".join(multiline_buf).strip()
            multiline_key = None
            multiline_buf = []
        if ":" not in raw:
            continue
        key, _, val = raw.partition(":")
        k = key.strip().lower()
        v = val.strip().strip('"').strip("'")
        if v in (">", "|", ">-", "|-"):
            multiline_key = k
            multiline_buf = []
        elif v:
            fields[k] = v
        else:
            fields.setdefault(k, "")
    if multiline_key is not None:
        fields[multiline_key] = " ".join(multiline_buf).strip()
    return fields, body


def _valid_name(name: str) -> bool:
    return bool(name) and bool(_NAME_RE.match(name)) and len(name) <= 64


# ── Таксономия навыков по функционалу и предназначению ──────────────────
SKILL_CATEGORIES: tuple[tuple[str, str, str], ...] = (
    ("noah_pc", "Ной и управление ПК", "🖥"),
    ("dev", "Разработка, код и ИТ", "💻"),
    ("ai_data", "ИИ, ML и анализ данных", "🤖"),
    ("productivity", "Продуктивность и документы", "⚡"),
    ("business", "Бизнес, финансы и карьера", "💼"),
    ("creative", "Творчество, дизайн и медиа", "🎨"),
    ("life_edu", "Быт, обучение и здоровье", "🏠"),
    ("science", "Наука, физика и исследования", "🔬"),
    ("bio_med", "Биоинформатика и медицина", "🧬"),
)
_CAT_INFO: dict[str, tuple[int, str, str]] = {
    cid: (idx, label, icon) for idx, (cid, label, icon) in enumerate(SKILL_CATEGORIES)
}

SKILL_PURPOSES: tuple[tuple[str, str], ...] = (
    ("automation", "Автоматизация и действия"),
    ("analysis", "Анализ, расчёты и диагностика"),
    ("creation", "Создание, генерация и дизайн"),
    ("integration", "Инструменты, библиотеки и API"),
    ("reference", "Справочник, советы и обучение"),
)
_PURPOSE_INFO: dict[str, tuple[int, str]] = {
    pid: (idx, label) for idx, (pid, label) in enumerate(SKILL_PURPOSES)
}

_EXACT_SKILL_CATEGORY: dict[str, str] = {
    "3d-modeling": "creative",
    "grab3d-assets": "creative",
    "archify-diagrams": "dev",
    "autoskill": "dev",
    "optimize-for-gpu": "dev",
    "pi-agent": "dev",
    "server-setup": "dev",
    "security-audit": "dev",
    "security-hardening": "dev",
    "urlscan-check": "dev",
    "reverse-sandbox-audit": "dev",
    "superpowers-workflow": "dev",
    "git-workflow": "dev",
    "sql-queries": "dev",
    "database-admin": "dev",
    "api-design": "dev",
    "ui-ux-pro": "dev",
    "ui-ux-pro-max": "dev",
    "design-system": "dev",
    "code-review": "dev",
    "debugging": "dev",
    "refactoring": "dev",
    "test-writing": "dev",
    "backup-strategy": "noah_pc",
    "cloud-sync": "noah_pc",
    "device-troubleshoot": "noah_pc",
    "get-available-resources": "noah_pc",
    "network-setup": "noah_pc",
    "password-manager": "noah_pc",
    "performance-tuning": "noah_pc",
    "system-diagnostics": "noah_pc",
    "tech-setup": "noah_pc",
    "typography": "creative",
    "layout-design": "creative",
    "icon-design": "creative",
    "color-palette": "creative",
    "infographics": "creative",
    "generate-image": "creative",
    "image-prompt": "creative",
    "art-style": "creative",
    "audio-editing": "creative",
    "video-editing": "creative",
    "video-script": "creative",
    "script-writing": "creative",
    "story-writing": "creative",
    "fiction-writing": "creative",
    "songwriting": "creative",
    "poetry-help": "creative",
    "poetry-editing": "creative",
    "character-design": "creative",
    "comic-drawing": "creative",
    "coloring-guide": "creative",
    "digital-art": "creative",
    "sketch-practice": "creative",
    "photography-guide": "creative",
    "photo-editing": "creative",
    "photo-organization": "creative",
    "blog-writing": "creative",
    "content-creation": "creative",
    "social-media": "creative",
    "music-practice": "creative",
    "music-theory": "creative",
    "dance-practice": "creative",
    "playlist-curation": "creative",
    "writing-assistant": "creative",
    "proofreading": "productivity",
    "translation": "productivity",
    "summarization": "productivity",
    "note-taking": "productivity",
    "meeting-notes": "productivity",
    "meeting-facilitation": "productivity",
    "task-management": "productivity",
    "time-management": "productivity",
    "time-blocking": "productivity",
    "focus-work": "productivity",
    "goal-setting": "productivity",
    "planning": "productivity",
    "decision-making": "productivity",
    "brainstorming": "productivity",
    "email-drafting": "productivity",
    "email-organization": "productivity",
    "email-template": "productivity",
    "docx-editing": "productivity",
    "pdf-processing": "productivity",
    "pptx-presentations": "productivity",
    "markdown-formatting": "productivity",
    "document-organization": "productivity",
    "form-filling": "productivity",
    "web-research": "productivity",
    "parallel-web": "productivity",
    "fact-checking": "productivity",
    "fact-vs-opinion": "productivity",
    "news-summary": "productivity",
    "report-writing": "productivity",
    "event-planning": "productivity",
    "event-recap": "productivity",
    "project-planning": "business",
    "presentation-speech": "business",
    "public-speaking": "business",
    "ai-job-search": "business",
    "career-planning": "business",
    "resume-writing": "business",
    "interview-prep": "business",
    "networking": "business",
    "customer-support": "business",
    "contract-review": "business",
    "legal-guide": "business",
    "marketing-plan": "business",
    "sales-pitch": "business",
    "risk-assessment": "business",
    "budget-planning": "business",
    "budget-tracking": "business",
    "expense-tracking": "business",
    "debt-management": "business",
    "savings-plan": "business",
    "investment-basics": "business",
    "tax-basics": "business",
    "crypto-basics": "business",
    "stock-watch": "business",
    "usfiscaldata": "business",
    "market-research-reports": "business",
    "iso-standards-readiness": "business",
    "ocr-extraction": "ai_data",
    "markitdown": "ai_data",
    "liteparse": "ai_data",
    "spreadsheet-analysis": "ai_data",
    "data-analysis": "ai_data",
    "statistics": "ai_data",
    "huggingface-science": "ai_data",
    "hugging-science": "ai_data",
    "modal": "ai_data",
    "pptx-posters": "science",
    "latex-posters": "science",
    "markdown-mermaid-writing": "science",
    "database-lookup": "science",
    "datalad": "science",
    "nextflow": "science",
    "paper-lookup": "science",
    "paperclip": "science",
    "paperzilla": "science",
    "bgpt-paper-search": "science",
    "exa-search": "science",
    "open-notebook": "science",
    "pyzotero": "science",
    "citation-management": "science",
    "literature-review": "science",
    "peer-review": "science",
    "scholar-evaluation": "science",
    "research-grants": "science",
    "research-lookup": "science",
    "venue-templates": "science",
    "card-writing": "life_edu",
    "invitation-draft": "life_edu",
    "communication-skills": "life_edu",
    "conflict-resolution": "life_edu",
    "essay-writing": "life_edu",
    "exam-prep": "life_edu",
    "flashcards": "life_edu",
    "learning-plan": "life_edu",
    "study-scheduling": "life_edu",
    "memory-technique": "life_edu",
    "vocabulary-practice": "life_edu",
    "voice-practice": "life_edu",
    "language-learning": "life_edu",
    "language-exchange": "life_edu",
    "math-problems": "life_edu",
    "physics-help": "life_edu",
    "chemistry-help": "life_edu",
    "biology-help": "life_edu",
    "geography-help": "life_edu",
    "history-research": "life_edu",
    "book-recommendation": "life_edu",
    "reading-plan": "life_edu",
    "movie-recommendation": "life_edu",
    "game-recommendation": "life_edu",
    "cal-scanner": "life_edu",
    "nutrition-tracking": "life_edu",
    "meal-planning": "life_edu",
    "cooking-recipe": "life_edu",
    "quick-meal": "life_edu",
    "baking-guide": "life_edu",
    "fitness-plan": "life_edu",
    "sport-training": "life_edu",
    "running-plan": "life_edu",
    "health-record": "life_edu",
    "stress-management": "life_edu",
    "mindfulness-practice": "life_edu",
    "habit-building": "life_edu",
    "child-routine": "life_edu",
    "trip-planning": "life_edu",
    "travel-research": "life_edu",
    "travel-documents": "life_edu",
    "packing-list": "life_edu",
    "driving-plan": "life_edu",
    "car-maintenance": "life_edu",
    "home-decoration": "life_edu",
    "home-inventory": "life_edu",
    "household-management": "life_edu",
    "grocery-organization": "life_edu",
    "shopping-list": "life_edu",
    "seasonal-prep": "life_edu",
    "holiday-planning": "life_edu",
    "gift-guide": "life_edu",
    "gift-wrapping": "life_edu",
    "repair-guide": "life_edu",
    "woodworking-guide": "life_edu",
    "craft-guide": "life_edu",
    "knitting-guide": "life_edu",
    "gardening-guide": "life_edu",
    "plant-care": "life_edu",
    "pet-care": "life_edu",
}


def classify_skill(
    name: str,
    title: str = "",
    description: str = "",
    fields: dict | None = None,
) -> dict:
    """Классифицировать навык по функционалу (category) и предназначению (purpose)."""
    nl = str(name or "").strip().lower()
    tl = str(title or "").strip().lower()
    dl = str(description or "").strip().lower()
    txt = f"{nl} {tl} {dl}"

    explicit_cat = str((fields or {}).get("category") or "").strip().lower()
    explicit_purp = str((fields or {}).get("purpose") or "").strip().lower()

    if explicit_cat in _CAT_INFO:
        cat = explicit_cat
    elif nl.startswith(("noah-", "pc-")):
        cat = "noah_pc"
    elif nl in _EXACT_SKILL_CATEGORY:
        cat = _EXACT_SKILL_CATEGORY[nl]
    elif nl.startswith(("finance-", "business-")):
        cat = "business"
    elif nl.startswith("plan-"):
        cat = "productivity"
    elif any(k in txt for k in (
        "геном", "рнк", "rna", "клетк", "белк", "протеин", "protein", "молекул",
        "биоинформ", "биол", "биомолек", "биофабри", "биосигн", "биодан", "биоонтол",
        "клинич", "медиц", "патолог", "эпид", "патоген", "лекар", "фармац", "фармакок",
        "экг", "ээг", "диком", "dicom", "микробиом", "цитометр", "crispr", "метабол",
        "филогенет", "лечен", "нейровизуализ", "нейрофизиолог", "нейронных спайков",
        "онколог", "праймер", "пцр", "микроскоп", "дозировани", "лабораторн",
        "гликоз", "докинг", "канцерог", "рака", "рак ", "транскрипт", "вариант",
        "vcf", "bam", "fastq", "cellxgene", "scanpy", "anndata", "rdkit", "medchem",
        "clinical", "drug", "gget", "benchling", "ginkgo", "tamarind", "latchbio",
        "dnanexus", "omero", "adaptyv", "alphagenome", "depmap", "primekg", "pydeseq2",
        "pyhealth", "pysam", "pytdc", "torchdrug", "molfeat", "deepchem", "diffdock",
        "cobrapy", "tellurium", "13c-metabolic", "arboreto", "bioservices", "bulk-rnaseq",
        "cellprofiler", "deepspot", "deeptools", "esm", "etetoolkit", "flowio", "flowkit",
        "geniml", "gtars", "histolab", "lamindb", "mageck", "matchms", "ncats-arax",
        "neurokit2", "neuropixels", "nwb-", "onekgpd", "ontology-", "pacsomatic",
        "pathml", "polars-bio", "pydicom", "pyopenms", "qiime2", "relion", "relsa",
        "scikit-bio", "scvelo", "scvi-tools", "tiledbvcf", "waypoint-bio", "primer-design",
        "pkpd", "биобанк", "биологич", "тканей", "токсич"
    )):
        cat = "bio_med"
    elif any(k in txt for k in (
        "нейросет", "машинного обучен", "machine learning", "deep learning",
        "pytorch", "tensorflow", "scikit-learn", "huggingface", "hugging face",
        "transformers", "временных рядов", "временные ряды", "time series",
        "dataframe", "polars", "dask", "vaex", "zarr", "seaborn", "umap", "shap",
        "байес", "pymc", "statsmodels", "подкреплением", "stable-baselines",
        "pufferlib", "графовые нейро", "timesfm", "многокритериальн", "статистич",
        "eda", "выживаемост", "датасет", "эмбеддинг", "прогнозировани",
        "классификац", "кластеризац", "регресси", "аномал"
    )):
        cat = "ai_data"
    elif any(k in txt for k in (
        "науч", "гипотез", "статей", "публикац", "рецензир", "грант", "журнал",
        "библиограф", "литератур", "квантов", "астроном", "астрофиз", "химия", "химич",
        "кинетик", "термодинамик", "кристалл", "материал", "батар", "гидродинамик",
        "символьн", "matlab", "octave", "latex", "mermaid", "эксперимент", "валидац",
        "iso", "физическ", "погрешност", "simpy", "геопространств", "гис", "океан",
        "спектр", "ямр", "nmr", "поток", "doi", "zotero", "arxiv", "openalex",
        "open-notebook", "cad", "fictiv", "nextflow", "datalad", "what-if", "council",
        "dhdna", "arbor", "exa-search", "scholar", "research", "venue", "infographics",
        "matplotlib", "uncertainty", "sympy", "qiskit", "cirq", "pennylane", "qutip",
        "astropy", "cantera", "pymatgen", "pybamm", "pycalphad", "fluidsim", "openpiv",
        "rowan"
    )):
        cat = "science"
    elif any(k in txt for k in (
        "разработк", "рефактор", "отладк", "ревью код", "автотест", "сервер",
        "sql", "баз данн", "ui/ux", "tdd", "typescript", "docker", "kubernetes",
        "git", "программ", "уязвим", "безопасност", "фишинг", "urlscan", "reverse"
    )):
        cat = "dev"
    else:
        cat = "productivity"

    # Предназначение (purpose)
    if explicit_purp in _PURPOSE_INFO:
        purp = explicit_purp
    elif any(k in txt for k in (
        "sdk", "rest api", "api", "библиотек", "фреймворк", "интеграц", "платформ",
        "облачн", "python", "формат ", "конвертац", "парсинг", "пайплайн",
        "баз данн", "graphql", "mcp", "клиент"
    )):
        purp = "integration"
    elif any(k in txt for k in (
        "автоматиз", "управлени", "настройк", "запуск", "мониторинг", "автозагруз",
        "рутин", "агент", "воркфлоу", "workflow", "бэкап", "синхронизац", "очистк"
    )):
        purp = "automation"
    elif any(k in txt for k in (
        "анализ", "аудит", "диагностик", "оценк", "проверк", "расчёт", "расчет",
        "статистик", "тестир", "отладк", "прогнозир", "моделирован", "визуализац",
        "поиск", "исследован", "обзор", "ревью", "реценз"
    )):
        purp = "analysis"
    elif any(k in txt for k in (
        "создан", "написан", "генерац", "дизайн", "проектирован", "составлен",
        "монтаж", "рисовани", "сценари", "планирован", "план ", "конспект", "шаблон",
        "поздравлен", "рецепт", "оформлен", "перевод", "редакт"
    )):
        purp = "creation"
    else:
        purp = "reference"

    cat_order, cat_label, cat_icon = _CAT_INFO[cat]
    purp_order, purp_label = _PURPOSE_INFO[purp]
    return {
        "category": cat,
        "category_label": cat_label,
        "category_icon": cat_icon,
        "category_order": cat_order,
        "purpose": purp,
        "purpose_label": purp_label,
        "purpose_order": purp_order,
    }


class SkillRegistry:
    """Реестр системных навыков SKILL.md и hot-plug плагинов (v0.37)."""

    def __init__(self, skills_dir: str | Path | None = None):
        cfg = (_load_cfg() or {}).get("skills") or {}
        if skills_dir is None:
            skills_dir = cfg.get("dir") if isinstance(cfg, dict) else None
        if skills_dir:
            self.dirs = [Path(skills_dir)]
            self._user_dir = Path(skills_dir)
            self._state_file = Path(skills_dir) / ".plugins_state.json"
        else:
            from noah.paths import app_data_dir
            app_d = Path(app_data_dir())
            dirs = [app_d / "skills", app_d / "plugins"]
            base_data_skills = BASE_DIR / "data" / "skills"
            if base_data_skills not in dirs:
                dirs.append(base_data_skills)
            dirs.append(BASE_DIR / "docs" / "skills")
            res_skills = RESOURCE_DIR / "docs" / "skills"
            if res_skills not in dirs:
                dirs.append(res_skills)
            self.dirs = dirs
            self._user_dir = app_d / "skills"
            self._state_file = app_d / "skills_plugins_state.json"
        self._cache: dict[str, dict] = {}
        self._plugins: dict[str, dict] = {}
        self._plugin_keywords: dict[str, list[str]] = {}
        self._loaded = False
        self._last_sig: tuple = ()

    # ------------------------------------------------------------- состояние и hot-reload
    def _read_state(self) -> dict:
        backup = self._state_file.with_suffix(self._state_file.suffix + ".bak")
        for path in (self._state_file, backup):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or any(
                    not isinstance(data.get(key, []), list)
                    or any(not isinstance(entry, str) for entry in data.get(key, []))
                    for key in ("disabled", "enabled")
                ):
                    raise ValueError("invalid skill state")
                source_rules = {}
                for key in ("disabled_sources", "enabled_sources"):
                    sources = data.get(key, [])
                    if not isinstance(sources, list) or any(not isinstance(x, str) for x in sources):
                        raise ValueError("invalid skill source rules")
                    source_rules[key] = sorted(set(sources))
                return {**{key: sorted({x.strip().lower() for x in data.get(key, []) if x.strip()})
                           for key in ("disabled", "enabled")}, **source_rules}
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                logging.getLogger(__name__).warning("Не удалось прочитать состояние навыков: %s", path)
        return {"disabled": [], "enabled": []}

    def _write_state(self, state: dict) -> None:
        from noah.atomic_io import atomic_write_json

        payload = {key: sorted(set(state.get(key) or [])) for key in ("disabled", "enabled", "disabled_sources", "enabled_sources")}
        atomic_write_json(self._state_file, payload)
        backup = self._state_file.with_suffix(self._state_file.suffix + ".bak")
        try:
            atomic_write_json(backup, payload)
        except OSError:
            logging.getLogger(__name__).warning("Не удалось обновить копию состояния навыков: %s", backup)

    def _dir_signature(self) -> tuple:
        """Быстрая сигнатура mtime папок/манифестов для hot-reload без перезапуска."""
        count = 0
        max_mt = 0
        state_signature = []
        backup = self._state_file.with_suffix(self._state_file.suffix + ".bak")
        for path in (self._state_file, backup):
            try:
                st = path.stat()
                state_signature.append((st.st_mtime_ns, st.st_size))
            except OSError:
                state_signature.append(None)
        for d in self.dirs:
            dp = Path(d)
            if not dp.is_dir():
                continue
            try:
                max_mt = max(max_mt, dp.stat().st_mtime_ns)
                for sub in dp.iterdir():
                    if not sub.is_dir():
                        continue
                    count += 1
                    try:
                        max_mt = max(max_mt, sub.stat().st_mtime_ns)
                    except Exception:
                        pass
                    for fname in ("SKILL.md", "plugin.json"):
                        fp = sub / fname
                        if fp.is_file():
                            count += 1
                            try:
                                max_mt = max(max_mt, fp.stat().st_mtime_ns)
                            except Exception:
                                pass
                    pskills = sub / "skills"
                    if pskills.is_dir():
                        try:
                            max_mt = max(max_mt, pskills.stat().st_mtime_ns)
                            for ps in pskills.iterdir():
                                sf = ps / "SKILL.md"
                                if sf.is_file():
                                    count += 1
                                    max_mt = max(max_mt, sf.stat().st_mtime_ns)
                        except Exception:
                            pass
            except Exception:
                continue
        return (count, max_mt, tuple(state_signature))

    def _register_skill_dir(
        self,
        sub: Path,
        found: dict[str, dict],
        disabled: set[str],
        *,
        plugin_name: str = "",
        extra_keywords: list[str] | None = None,
    ) -> str | None:
        f = sub / "SKILL.md"
        if not f.is_file():
            return None
        try:
            text = f.read_text(encoding="utf-8")
        except Exception:
            return None
        fields, body = _parse_frontmatter(text)
        name = fields.get("name") or sub.name
        title = fields.get("title") or name
        desc = fields.get("description", "")
        if not _valid_name(name):
            return None
        if plugin_name and plugin_name in disabled:
            return name
        if name in disabled:
            return name
        if name not in found:  # первый совпавший приоритетен
            cls_info = classify_skill(name, title, desc, fields=fields)
            found[name] = {
                "name": name,
                "title": title,
                "description": desc,
                "body": body.strip(),
                "path": str(f),
                "dir": str(sub),
                "plugin": plugin_name,
                **cls_info,
            }
            if extra_keywords:
                self._plugin_keywords[name] = [str(k).lower() for k in extra_keywords if str(k).strip()]
        return name

    # ------------------------------------------------------------- загрузка
    def _scan(self) -> dict[str, dict]:
        found: dict[str, dict] = {}
        self._plugins = {}
        self._plugin_keywords = {}
        state = self._read_state()
        disabled = set(state.get("disabled") or [])
        enabled_ovr = set(state.get("enabled") or [])
        disabled_sources = set(state.get("disabled_sources") or [])
        enabled_sources = set(state.get("enabled_sources") or [])
        plain_builtin = {}

        for d in self.dirs:
            d = Path(d)
            if not d.is_dir():
                continue
            builtin_dirs = {
                (BASE_DIR / "docs" / "skills").resolve(),
                (RESOURCE_DIR / "docs" / "skills").resolve(),
            }
            is_builtin = d.resolve() in builtin_dirs
            for sub in sorted(d.iterdir(), key=lambda p: p.name):
                if not sub.is_dir():
                    continue
                source = str(sub.resolve())
                manifest_p = sub / "plugin.json"
                if manifest_p.is_file():
                    try:
                        m = json.loads(manifest_p.read_text(encoding="utf-8"))
                        if not isinstance(m, dict):
                            m = {}
                    except Exception:
                        m = {}
                    pname = str(m.get("name") or sub.name).strip().lower()
                    if not _valid_name(pname):
                        pname = sub.name.lower()
                    p_kws = m.get("keywords") or []
                    if not isinstance(p_kws, list):
                        p_kws = []
                    p_enabled = (pname in enabled_ovr) or (
                        (pname not in disabled) and bool(m.get("enabled", True))
                    )
                    p_enabled = (p_enabled or source in enabled_sources) and pname not in disabled and source not in disabled_sources
                    ps_skills: list[str] = []
                    # Сам корень плагина может содержать SKILL.md
                    if (sub / "SKILL.md").is_file():
                        s_name = self._register_skill_dir(
                            sub, found, disabled if p_enabled else (disabled | {pname}),
                            plugin_name=pname,
                            extra_keywords=p_kws,
                        )
                        if s_name:
                            ps_skills.append(s_name)
                    # И/или подпапка skills/<slug>/SKILL.md (пакет навыков)
                    pack_dir = sub / "skills"
                    if pack_dir.is_dir():
                        for psub in sorted(pack_dir.iterdir(), key=lambda p: p.name):
                            if psub.is_dir():
                                s_name = self._register_skill_dir(
                                    psub, found, disabled if p_enabled else (disabled | {pname}),
                                    plugin_name=pname,
                                    extra_keywords=p_kws,
                                )
                                if s_name:
                                    ps_skills.append(s_name)
                    if source not in self._plugins:
                        self._plugins[source] = {
                            "name": pname,
                            "version": str(m.get("version") or "1.0.0"),
                            "description": str(m.get("description") or ""),
                            "enabled": p_enabled,
                            "skills": ps_skills,
                            "path": str(sub),
                            "builtin": is_builtin,
                        }
                    continue

                # A disabled source is still listed, but must not win lookup.
                candidate: dict[str, dict] = {}
                s_name = self._register_skill_dir(sub, candidate, set())
                if s_name:
                    if s_name not in disabled and source not in disabled_sources:
                        found.setdefault(s_name, candidate[s_name])
                    card = {
                        "name": s_name,
                        "version": "1.0.0",
                        "description": candidate[s_name]["description"],
                        "enabled": s_name not in disabled and source not in disabled_sources,
                        "skills": [s_name],
                        "path": str(sub),
                        "builtin": is_builtin,
                    }
                    (plain_builtin if is_builtin else self._plugins)[source] = card
        visible_names = {card["name"] for card in self._plugins.values()}
        self._plugins.update({source: card for source, card in plain_builtin.items()
                              if card["name"] in visible_names or source in disabled_sources})
        return found

    def _ensure(self) -> dict[str, dict]:
        sig = self._dir_signature()
        if not self._loaded or sig != self._last_sig:
            self._cache = self._scan()
            self._loaded = True
            self._last_sig = sig
        return self._cache

    def reload(self) -> None:
        self._loaded = False
        self._cache = {}
        self._last_sig = ()
        self._ensure()

    # ------------------------------------------------------------- hot-plug API
    def list_plugins(self) -> list[dict]:
        """Список плагинов и пользовательских навыков с их статусом."""
        self._ensure()
        return [dict(v) for v in sorted(self._plugins.values(), key=lambda x: x["name"])]

    def set_enabled(self, name: str, enabled: bool, *, source: str = "") -> tuple[bool, str]:
        """Включить/выключить плагин или навык без перезапуска Ноя."""
        key = str(name or "").strip().lower()
        if not _valid_name(key):
            return False, "Некорректное имя навыка/плагина (ожидается kebab-case)."
        st = self._read_state()
        if source:
            self._ensure()
            source_key = str(Path(source).resolve())
            card = self._plugins.get(source_key)
            if card is None or card["name"] != key:
                return False, "Источник навыка не найден."
            if enabled and key in st.get("disabled", []):
                return False, "Навык отключён общим правилом по имени. Сначала снимите общее отключение."
            blocked = set(st.get("disabled_sources", []))
            allowed = set(st.get("enabled_sources", []))
            if enabled:
                blocked.discard(source_key)
                allowed.add(source_key)
            else:
                blocked.add(source_key)
                allowed.discard(source_key)
            st["disabled_sources"] = sorted(blocked)
            st["enabled_sources"] = sorted(allowed)
            self._write_state(st)
            self.reload()
            active = bool(self._plugins.get(source_key, {}).get("enabled"))
            if enabled and not active:
                return False, "Источник остаётся отключён настройкой пакета."
            return True, f"Источник навыка «{key}» {'включён' if enabled else 'отключён'}."
        dis = set(st.get("disabled") or [])
        ena = set(st.get("enabled") or [])
        if enabled:
            dis.discard(key)
            ena.add(key)
        else:
            ena.discard(key)
            dis.add(key)
        self._write_state({**st, "disabled": sorted(dis), "enabled": sorted(ena)})
        self.reload()
        return True, f"Навык/плагин «{key}» {'включён' if enabled else 'отключён'} без перезапуска. Настройка действует по имени, независимо от источника."

    def install_plugin(self, src_path: str | Path) -> tuple[bool, str]:
        """Горячая установка плагина или папки навыка из локальной директории."""
        src = Path(str(src_path or "").strip()).expanduser()
        if not src.is_dir():
            return False, f"Папка плагина не найдена: {src}"

        manifest_p = src / "plugin.json"
        root_skill = src / "SKILL.md"
        pack_dir = src / "skills"
        if not manifest_p.is_file() and not root_skill.is_file() and not pack_dir.is_dir():
            return False, "В папке нет ни SKILL.md, ни plugin.json, ни подпапки skills/."

        raw_name = src.name.lower()
        if manifest_p.is_file():
            try:
                m = json.loads(manifest_p.read_text(encoding="utf-8"))
                if isinstance(m, dict) and m.get("name"):
                    raw_name = str(m["name"]).strip().lower()
            except Exception as exc:
                return False, f"Не удалось прочитать plugin.json: {exc}"

        slug = re.sub(r"[^a-z0-9-]+", "-", raw_name).strip("-")[:64].strip("-")
        if not _valid_name(slug):
            return False, f"Некорректное имя плагина «{raw_name}»."

        # Собираем и проверяем все SKILL.md в источнике ДО копирования
        md_files: list[Path] = []
        if root_skill.is_file():
            md_files.append(root_skill)
        if pack_dir.is_dir():
            for psub in pack_dir.iterdir():
                if psub.is_dir() and (psub / "SKILL.md").is_file():
                    md_files.append(psub / "SKILL.md")
        if not md_files:
            return False, "В плагине не найдено ни одного файла SKILL.md."

        try:
            from noah.supervisor import inspect_outgoing_text
        except Exception:
            inspect_outgoing_text = None

        for mf in md_files:
            try:
                txt = mf.read_text(encoding="utf-8")
            except Exception as exc:
                return False, f"Ошибка чтения {mf.name}: {exc}"
            if inspect_outgoing_text is not None:
                ok_s, reason = inspect_outgoing_text(txt)
                if not ok_s and ("надзирател" in reason or "запрещённая цель" in reason):
                    return False, f"Плагин отклонён надзирателем: {reason}"

        self._user_dir.mkdir(parents=True, exist_ok=True)
        dst = (self._user_dir / slug).resolve()
        base_r = self._user_dir.resolve()
        if not str(dst).startswith(str(base_r) + "/") and not str(dst).startswith(str(base_r) + "\\"):
            return False, "Небезопасный путь назначения плагина."
        if base_r.is_relative_to(src.resolve()):
            return False, "Источник плагина не должен содержать каталог установки."
        work = Path(tempfile.mkdtemp(prefix=".skill-install-", dir=base_r))
        staged, previous = work / "new", work / "previous"
        keep_work = False
        try:
            shutil.copytree(src, staged)
            if dst.exists():
                os.replace(dst, previous)
            try:
                os.replace(staged, dst)
            except OSError:
                if previous.exists():
                    try:
                        os.replace(previous, dst)
                    except OSError:
                        keep_work = True
                        return False, f"Не удалось вернуть предыдущую версию. Её файлы сохранены в {previous}."
                raise
        except (OSError, shutil.Error) as exc:
            return False, f"Не удалось установить плагин «{slug}»: {exc}"
        finally:
            if not keep_work:
                shutil.rmtree(work, ignore_errors=True)
        try:
            self.reload()
        except Exception:
            return True, f"Файлы плагина «{slug}» сохранены, но обновить реестр не удалось."
        return True, f"Плагин «{slug}» горячо установлен ({len(md_files)} SKILL.md). Реестр обновлён."

    def uninstall_plugin(self, name: str, *, source: str = "") -> tuple[bool, str]:
        """Удалить пользовательский плагин/навык из data/skills (встроенные защищены)."""
        key = str(name or "").strip().lower()
        if not _valid_name(key):
            return False, "Некорректное имя плагина."
        entry = self._user_dir / key
        target = entry.resolve()
        base_r = self._user_dir.resolve()
        if source and Path(source).resolve() != target:
            return False, "Выбранный источник нельзя удалить этой командой."
        if entry.is_symlink() or target.parent != base_r:
            return False, "Небезопасный путь удаления."
        if not target.is_dir():
            return False, f"Пользовательский плагин «{key}» не найден в {self._user_dir} (встроенные удалять нельзя)."
        active_removed = {
            name for name, skill in self._ensure().items()
            if Path(skill["path"]).resolve().is_relative_to(target)
        }
        shutil.rmtree(target)
        # Enable/disable flags are scoped by name, not by this installation.
        # Deleting one copy must not implicitly change policy for the others.
        self.reload()
        fallback = sorted(active_removed & self._cache.keys())
        message = f"Пользовательский плагин «{key}» удалён без перезапуска."
        if fallback:
            shown = ", ".join(fallback[:5])
            if len(fallback) > 5:
                shown += f" и ещё {len(fallback) - 5}"
            message += f" Из другого источника теперь доступны: {shown}."
        return True, message

    # ------------------------------------------------------------- API
    def categories_summary(self) -> list[dict]:
        """Сводка категорий системных навыков по функционалу с количеством."""
        skills = list(self._ensure().values())
        counts: dict[str, int] = {}
        for s in skills:
            cid = str(s.get("category") or "productivity")
            counts[cid] = counts.get(cid, 0) + 1
        out: list[dict] = []
        for cid, label, icon in SKILL_CATEGORIES:
            cnt = counts.get(cid, 0)
            if cnt > 0:
                out.append({"id": cid, "label": label, "icon": icon, "count": cnt})
        return out

    def purposes_summary(self) -> list[dict]:
        """Сводка системных навыков по предназначению (purpose) с количеством."""
        skills = list(self._ensure().values())
        counts: dict[str, int] = {}
        for s in skills:
            pid = str(s.get("purpose") or "reference")
            counts[pid] = counts.get(pid, 0) + 1
        out: list[dict] = []
        for pid, label in SKILL_PURPOSES:
            cnt = counts.get(pid, 0)
            if cnt > 0:
                out.append({"id": pid, "label": label, "count": cnt})
        return out

    def list_skills(
        self,
        *,
        category: str | None = None,
        purpose: str | None = None,
        search: str | None = None,
        sort_by: str = "category",
    ) -> list[dict]:
        """Список навыков, отсортированный по функционалу (категории), предназначению или алфавиту."""
        cat_f = str(category or "").strip().lower()
        if cat_f in ("all", "все", "*"):
            cat_f = ""
        purp_f = str(purpose or "").strip().lower()
        if purp_f in ("all", "все", "*"):
            purp_f = ""
        q = str(search or "").strip().lower()

        rows: list[dict] = []
        for s in self._ensure().values():
            if cat_f and str(s.get("category") or "") != cat_f:
                continue
            if purp_f and str(s.get("purpose") or "") != purp_f:
                continue
            if q:
                hay = " ".join((
                    str(s.get("name") or ""),
                    str(s.get("title") or ""),
                    str(s.get("description") or ""),
                    str(s.get("category_label") or ""),
                    str(s.get("purpose_label") or ""),
                )).lower()
                if q not in hay:
                    continue
            rows.append({
                "name": s["name"],
                "title": s.get("title") or s["name"],
                "description": s["description"],
                "plugin": s.get("plugin") or "",
                "category": s.get("category") or "productivity",
                "category_label": s.get("category_label") or "Продуктивность и документы",
                "category_icon": s.get("category_icon") or "⚡",
                "category_order": int(s.get("category_order", 99)),
                "purpose": s.get("purpose") or "reference",
                "purpose_label": s.get("purpose_label") or "Справочник, советы и обучение",
                "purpose_order": int(s.get("purpose_order", 99)),
            })

        mode = str(sort_by or "category").strip().lower()
        if mode in ("name", "title"):
            rows.sort(key=lambda r: (str(r["title"]).lower(), r["name"]))
        elif mode == "purpose":
            rows.sort(key=lambda r: (r["purpose_order"], r["category_order"], str(r["title"]).lower(), r["name"]))
        else:
            rows.sort(key=lambda r: (r["category_order"], r["purpose_order"], str(r["title"]).lower(), r["name"]))
        return rows

    def get_skill(self, name: str) -> dict | None:
        """Полный навык (с телом) по имени."""
        s = self._ensure().get(str(name or "").strip().lower())
        if s is None:
            return None
        return dict(s)

    def context_block(self, user_text: str) -> str | None:
        """Блок навыков для контекста: релевантные description (без тел).

        Подкладывается в диалог как system-сообщение «Доступные навыки»,
        чтобы мозг знал, что есть, и мог запросить полное тело.

        Чтобы не раздувать промпт десятками описаний навыков, вводим top-K
        отбор: берём только релевантные навыки по ключевым словам (BM25-подобный
        скоринг) + эмбеддинги через Ollama (nomic-embed-text), с порогом
        релевантности. Подставленные навыки логируются в journal.log для аудита.
        """
        try:
            skills = self._ensure()
        except Exception:
            return None
        if not skills:
            return None
        low = str(user_text or "").lower()
        # Релевантность: имя (или его части по '-'), ключевые слова
        # description, и русскоязычная руги-мапа _RU_KEYWORDS.
        # _RU_KEYWORDS: ключевое слово (русский) → список имён навыков.
        names = {s["name"]: s for s in skills.values()}
        # Построим обратное: навык → его русские ключевые слова.
        skill_ru: dict[str, list[str]] = {}
        for kw, nlist in _RU_KEYWORDS.items():
            for sname in nlist:
                skill_ru.setdefault(sname, []).append(kw)
        # Соберем кандидатов с score.
        scored: list[tuple[int, dict]] = []
        for name, s in names.items():
            score = 0
            name_l = name.lower()
            title_l = str(s.get("title") or "").lower()
            if name_l in low or any(part in low for part in name_l.split("-") if part):
                score += 10
            if title_l and (title_l in low or any(w in low for w in title_l.split() if len(w) > 3)):
                score += 5
            desc = (s["description"] or "").lower()
            if any(w in low for w in desc.split() if len(w) > 3):
                score += 3
            if any(kw in low for kw in skill_ru.get(name, [])):
                score += 5
            if any(kw in low for kw in self._plugin_keywords.get(name, [])):
                score += 6
            # BM25-like: частота вхождений ключевых слов в запрос.
            for w in low.split():
                if len(w) > 3 and w in name_l:
                    score += 2
            if score > 0:
                scored.append((score, s))

        # Hybrid: попробуем эмбеддинги через Ollama (опционально и без зависания).
        try:
            emb = self._embedding_scores(low, names)
            if emb:
                scored = [(score + emb.get(s["name"], 0), s) for score, s in scored]
                scored = [(score, s) for score, s in scored if score > 0]
        except Exception:
            pass  # эмбеддинги недоступны — остаётся keyword-рейтинг

        # Порог релевантности и top-K.
        scored.sort(key=lambda x: -x[0])
        threshold = int(CONFIG.get("skills", {}).get("relevance_threshold", 3)) \
            if isinstance(CONFIG, dict) else 3
        top = int(CONFIG.get("skills", {}).get("top_k", 5)) \
            if isinstance(CONFIG, dict) else 5
        rel = [s for score, s in scored if score >= threshold][:top]

        if not rel:
            return None
        # Логируем подставленные навыки в журнал аудита.
        try:
            from noah.journal import log as _jlog
            for s in rel:
                _jlog("навыки", "skill_in_context",
                      detail=f"{s['name']} | query={low[:60]}")
        except Exception:
            pass

        lines = ["Доступные системные навыки (SKILL.md) — выберите подходящий, "
                 "если запрос ему подходит:"]
        for s in rel:
            lines.append(f"- {s['name']}: {s['description']}")
        return "\n".join(lines)

    def skill_body(self, name: str) -> str | None:
        """Тело навыка (инструкции) по имени — для вкладывания в контекст."""
        s = self.get_skill(name)
        return s["body"] if s else None

    def _embedding_scores(self, low: str, names: dict) -> dict:
        """Эмбеддинги через Ollama (nomic-embed-text) — только если Ollama включена и жива.

        При работе через встроенный llama.cpp (или когда Ollama не слушает порт)
        не тратит время на ожидание TCP-таймаута при каждом сообщении чата.
        """
        import time as _t
        import socket as _sock
        cfg_local = (CONFIG.get("brains") or {}).get("local") or {} if isinstance(CONFIG, dict) else {}
        if str(cfg_local.get("provider") or "").strip().lower() != "ollama":
            return {}
        now = _t.monotonic()
        if now < getattr(self, "_emb_retry_after", 0.0):
            return {}
        try:
            with _sock.create_connection(("127.0.0.1", 11434), timeout=0.25):
                pass
        except OSError:
            self._emb_retry_after = now + 120.0
            return {}
        try:
            import requests as _requests
        except Exception:
            return {}
        llm_base = "http://127.0.0.1:11434/v1"
        model = "nomic-embed-text"
        try:
            r = _requests.post(
                f"{llm_base}/embeddings",
                json={"model": model, "input": [low] +
                      [names[n]["description"] for n in names]},
                timeout=4)
            if not (200 <= r.status_code < 300):
                self._emb_retry_after = now + 120.0
                return {}
            data = r.json()
        except Exception:
            self._emb_retry_after = now + 120.0
            return {}
        try:
            q_emb = data["embeddings"][0]
            scores = {}
            for i, n in enumerate(names):
                e = data["embeddings"][i + 1]
                # простая косинусная similarity (упрощённо)
                if len(q_emb) == len(e):
                    dot = sum(a * b for a, b in zip(q_emb, e))
                    norm = (sum(a * a for a in q_emb) ** 0.5 *
                            sum(b * b for b in e) ** 0.5) or 1.0
                    scores[n] = max(0, int((dot / norm) * 100))
            return scores
        except Exception:
            return {}


def _registry() -> SkillRegistry:
    """Единый реестр (кеш экземпляра)."""
    global _REG
    if _REG is None:
        _REG = SkillRegistry()
    return _REG


def reload_registry() -> SkillRegistry:
    """Перезагрузить кэш реестра навыков после создания/изменения SKILL.md."""
    global _REG
    _REG = SkillRegistry()
    _REG.reload()
    return _REG


_REG: SkillRegistry | None = None


# ----------------------------------------------------------- действие (safe)

def list_skills(name_query: str = "", category: str = "", purpose: str = "") -> str:
    """Список системных навыков SKILL.md, отсортированных по функционалу и предназначению.

    Возвращает сгруппированный список name + description; если указан
    name_query — подробности (тело) для конкретного навыка.
    """
    reg = _registry()
    all_skills = reg.list_skills(sort_by="category")
    if not all_skills:
        return ("Системные навыки (SKILL.md) не найдены. Добавьте папку "
                "data/skills/<название>/SKILL.md с frontmatter "
                "(name, description) — Ной их загрузит.")
    q = str(name_query or "").strip().lower()
    if q:
        sk = reg.get_skill(q)
        if not sk:
            # частичное совпадение
            for s in all_skills:
                if q in s["name"] or q in str(s.get("title") or "").lower():
                    sk = reg.get_skill(s["name"])
                    break
        if sk:
            cat_lbl = sk.get("category_label") or ""
            purp_lbl = sk.get("purpose_label") or ""
            meta = f"[{cat_lbl} · {purp_lbl}]\n" if cat_lbl else ""
            return (f"Навык «{sk['name']}»:\n"
                    f"{meta}{sk['description']}\n\n"
                    f"Инструкции:\n{sk['body']}")
        return f"Навык «{q}» не найден. Доступные: {', '.join(s['name'] for s in all_skills)}"

    skills = reg.list_skills(category=category or None, purpose=purpose or None, sort_by="category")
    lines = [f"Системные навыки ({len(skills)}), отсортировано по функционалу и предназначению:"]
    last_cat = None
    for s in skills:
        cat_lbl = s.get("category_label") or "Прочее"
        cat_icon = s.get("category_icon") or "📘"
        if cat_lbl != last_cat:
            lines.append(f"\n[{cat_icon} {cat_lbl}]")
            last_cat = cat_lbl
        lines.append(f"- {s['name']}: {s['description']}")
    lines.append("")
    lines.append("Чтобы получить инструкции — action skills с name_query="
                 "<имя>.")
    return "\n".join(lines)


from noah.actions.registry import Action, register

register(Action(
    name="list_skills",
    description="Список системных навыков SKILL.md, отсортированных по функционалу и предназначению. "
                "С name_query возвращает полные инструкции конкретного навыка.",
    parameters={
        "type": "object",
        "properties": {
            "name_query": {"type": "string",
                           "description": "Имя навыка для подробностей (необязательно)"},
            "category": {"type": "string",
                         "description": "Фильтр по категории функционала (необязательно)"},
            "purpose": {"type": "string",
                        "description": "Фильтр по предназначению (необязательно)"},
        },
    },
    risk="safe",
    func=list_skills,
))