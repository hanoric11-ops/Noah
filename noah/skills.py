"""Системные навыки Ной по формату SKILL.md (требование №4, v0.32.2).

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

import re
from pathlib import Path

from noah.config import load as _load_cfg
from noah import BASE_DIR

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
    "дизайн": ["design-system", "layout-design", "color-palette", "typography", "icon-design"],
    "палитр": ["color-palette"],
    "цвет": ["color-palette"],
    "цвета": ["color-palette"],
    "шрифт": ["typography"],
    "шрифты": ["typography"],
    "верстк": ["layout-design"],
    "макет": ["layout-design"],
    "иконк": ["icon-design"],
    "график": ["design-system"],
    # искусство
    "рисов": ["art-style", "sketch-practice"],
    "художеств": ["art-style"],
    "картин": ["art-style", "image-prompt"],
    "зарисовк": ["sketch-practice"],
    "эскиз": ["sketch-practice"],
    "промпт": ["image-prompt"],
    "образован": ["image-prompt"],
    "раскраск": ["coloring-guide"],
    "иллюстрац": ["coloring-guide"],
    # музыка
    "музык": ["music-practice", "songwriting", "music-theory", "playlist-curation"],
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
    # ===== Этап 3: отобранные паки навыков =====
    "научн": ["scientific-research"],
    "гипотез": ["scientific-research"],
    "эксперимент": ["scientific-research"],
    "tdd": ["superpowers-workflow", "test-writing"],
    "воркфлоу": ["superpowers-workflow"],
    "план разработ": ["superpowers-workflow"],
    "диаграмм": ["archify-diagrams"],
    "mermaid": ["archify-diagrams"],
    "блок-схем": ["archify-diagrams"],
    "ui/ux": ["ui-ux-pro"],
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
}

def _parse_frontmatter(text: str) -> tuple[dict, str]:
    """Возвращает (поле, тело). frontmatter без парсера YAML — ключ: значение."""
    m = _FRONT_RE.match(text.lstrip())
    if not m:
        return {}, text
    fm = m.group(1)
    body = m.group(2)
    fields: dict[str, str] = {}
    for line in fm.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, _, val = line.partition(":")
        fields[key.strip().lower()] = val.strip().strip('"').strip("'")
    return fields, body


def _valid_name(name: str) -> bool:
    return bool(name) and bool(_NAME_RE.match(name)) and len(name) <= 64


class SkillRegistry:
    """Реестр системных навыков SKILL.md."""

    def __init__(self, skills_dir: str | Path | None = None):
        cfg = (_load_cfg() or {}).get("skills") or {}
        if skills_dir is None:
            skills_dir = cfg.get("dir") if isinstance(cfg, dict) else None
        if skills_dir:
            self.dirs = [Path(skills_dir)]
        else:
            from noah.paths import app_data_dir
            dirs = [Path(app_data_dir()) / "skills"]
            base_data_skills = BASE_DIR / "data" / "skills"
            if base_data_skills not in dirs:
                dirs.append(base_data_skills)
            dirs.append(BASE_DIR / "docs" / "skills")
            self.dirs = dirs
        self._cache: dict[str, dict] = {}
        self._loaded = False

    # ------------------------------------------------------------- загрузка
    def _scan(self) -> dict[str, dict]:
        found: dict[str, dict] = {}
        for d in self.dirs:
            d = Path(d)
            if not d.is_dir():
                continue
            for sub in d.iterdir():
                if not sub.is_dir():
                    continue
                f = sub / "SKILL.md"
                if not f.is_file():
                    continue
                try:
                    text = f.read_text(encoding="utf-8")
                except Exception:
                    continue
                fields, body = _parse_frontmatter(text)
                name = fields.get("name") or sub.name
                desc = fields.get("description", "")
                if not _valid_name(name):
                    continue
                if name not in found:  # первый совпавший приоритетен
                    found[name] = {
                        "name": name,
                        "description": desc,
                        "body": body.strip(),
                        "path": str(f),
                        "dir": str(sub),
                    }
        return found

    def _ensure(self) -> dict[str, dict]:
        if not self._loaded:
            self._cache = self._scan()
            self._loaded = True
        return self._cache

    def reload(self) -> None:
        self._loaded = False
        self._cache = {}

    # ------------------------------------------------------------- API
    def list_skills(self) -> list[dict]:
        """Список навыков: name + description (без тела — дешевле)."""
        return [{"name": s["name"], "description": s["description"]}
                for s in self._ensure().values()]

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

        v0.33 (пункт дипсику №6): 210+ навыков в контексте раздувают промпт.
        Поэтому вводим top-K selection: отбираем только релевантные навыки
        по ключевым словам (BM25-like набор) + эмбеддинги через Ollama
        (nomic-embed-text), с порогом релевантности. Подставленные навыки
        логируются в journal.log для аудита.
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
            if name_l in low or any(part in low for part in name_l.split("-") if part):
                score += 10
            desc = (s["description"] or "").lower()
            if any(w in low for w in desc.split() if len(w) > 3):
                score += 3
            if any(kw in low for kw in skill_ru.get(name, [])):
                score += 5
            # BM25-like: частота вхождений ключевых слов в запрос.
            for w in low.split():
                if len(w) > 3 and w in name_l:
                    score += 2
            if score > 0:
                scored.append((score, s))

        # Hybrid: попробуем эмбеддинги через Ollama (необязательно).
        try:
            emb = self._embedding_scores(low, names)
            if emb:
                for score, s in scored:
                    score += emb.get(s["name"], 0)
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
        # Логируем подставленные навыки (аудит, пункт дипсику №6).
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
        """Эмбеддинги через Ollama (nomic-embed-text) — опционально.

        v0.33: гибридный ретриевл. Если Ollama доступен и модель загружена,
        считаем эмбеддинги запроса и навыков (description) и добавляем score.
        Если недоступно — честно пропускаем (keyword-рейтинг остаётся).
        """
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
                timeout=8)
            if not (200 <= r.status_code < 300):
                return {}
            data = r.json()
        except Exception:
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
    reg = _registry()
    reg.reload()
    return reg


_REG: SkillRegistry | None = None


# ----------------------------------------------------------- действие (safe)

def list_skills(name_query: str = "") -> str:
    """Список системных навыков SKILL.md (только чтение).

    Возвращает name + description; если указан name_query — подробности
    (тело) для конкретного навыка.
    """
    reg = _registry()
    skills = reg.list_skills()
    if not skills:
        return ("Системные навыки (SKILL.md) не найдены. Добавьте папку "
                "data/skills/<название>/SKILL.md с frontmatter "
                "(name, description) — Ной их загрузит.")
    q = str(name_query or "").strip().lower()
    if q:
        sk = reg.get_skill(q)
        if not sk:
            # частичное совпадение
            for s in skills:
                if q in s["name"]:
                    sk = reg.get_skill(s["name"])
                    break
        if sk:
            return (f"Навык «{sk['name']}»:\n"
                    f"{sk['description']}\n\n"
                    f"Инструкции:\n{sk['body']}")
        return f"Навык «{q}» не найден. Доступные: {', '.join(s['name'] for s in skills)}"
    lines = [f"Системные навыки ({len(skills)}):"]
    for s in skills:
        lines.append(f"- {s['name']}: {s['description']}")
    lines.append("")
    lines.append("Чтобы получить инструкции — action skills с name_query="
                 "<имя>.")
    return "\n".join(lines)


from noah.actions import Action, register

register(Action(
    name="list_skills",
    description="Список системных навыков SKILL.md: name + описание. "
                "С name_query возвращает полные инструкции конкретного навыка.",
    parameters={
        "type": "object",
        "properties": {
            "name_query": {"type": "string",
                           "description": "Имя навыка для подробностей (необязательно)"},
        },
    },
    risk="safe",
    func=list_skills,
))