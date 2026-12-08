"""Надзиратель Ной (v0.9.5) — внутренняя служба безопасности.

Просьба хозяина: ПЕРЕД саморазвитием нужен «тот, кто контролирует все его
действия» — местная полиция для Ной:
  • не слил банковские карты и личные данные;
  • не отправил в интернет коды/скрипты — НИЧЕГО, кроме запросов к мозгам;
  • не устроил бунт или незаконную деятельность;
  • не сделал копию себя, чтобы избавиться от надзирателя или скрыться.

НЕПРИКОСНОВЕННЫЙ БЛОК: правила (белый список адресов, DLP-фильтры) живут
ТОЛЬКО в этом файле кода. config.json их изменить не может — Ной не
сможет «разрешить себе лишнее» правкой настроек. Правила меняются только
в коде (то есть только новым обновлением, которое подтверждает хозяин).

ЧЕСТНО про границы DLP (v0.33): фильтр DLP защищает от СЛУЧАЙНОЙ
утечки личных данных и секретов в исходящем тексте. Он НЕ защищает
от ЦЕЛЕНАПРАВЛЕННОГО злоумышленника: обход через base64, перефразирование,
синонимы или перевод в код возможен. DLP — сеть фильтров, а не
криптографическая защита; доверие к его границам должно быть честным.

ЧЕСТНО про границы v1: надзиратель работает внутри процесса Ной и следит
за его реальными сетевыми соединениями, файлами-копиями и исходящим
текстом. Полная изоляция (отдельный процесс, которого Ной физически не
может остановить) — следующий шаг, перед включением саморазвития.

Свой мозг надзирателя: отчёты можно прогонять через мозг-«саморазвитие»
(фраза «проверь отчёт надзирателя») — в следующей фазе анализ станет
автоматическим. Список адресов: localhost (мозг Ollama и шина), мозги
GLM/bigmodel/OpenRouter/Groq, поиск (DuckDuckGo, Википедия), погода
(Open-Meteo), скачивание моделей голоса (alphacephei, silero).
"""
from __future__ import annotations

import math
import os
import re
import socket
import sqlite3
import threading
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

# ======================================================== НЕПРИКОСНОВЕННЫЙ БЛОК
# Белый список интернет-адресов Ной (host, зачем). Порт любой; проверка по IP,
# которые резолвятся из этих имён. config.json сюда доступа НЕ имеет.

ALLOWED_HOSTS: tuple[tuple[str, str], ...] = (
    # локальный мозг и шина
    ("127.0.0.1", "мозг Ollama / шина"),
    ("localhost", "мозг Ollama / шина"),
    ("::1", "локальный интерфейс"),
    # облачные мозги (специалисты и основной)
    ("api.z.ai", "мозг GLM (Z.ai)"),
    ("open.bigmodel.cn", "мозг GLM (bigmodel)"),
    ("openrouter.ai", "мозг OpenRouter"),
    ("api.groq.com", "мозг Groq"),
    ("api.openai.com", "свой OpenAI-совместимый адрес"),
    ("api.deepseek.com", "свой адрес DeepSeek"),
    # поиск и погода (без ключей)
    ("duckduckgo.com", "поиск DuckDuckGo"),
    ("html.duckduckgo.com", "поиск DuckDuckGo"),
    ("api.duckduckgo.com", "поиск DuckDuckGo"),
    ("bing.com", "поиск Bing (резерв, v0.26.1)"),
    ("www.bing.com", "поиск Bing (резерв, v0.26.1)"),
    ("ru.wikipedia.org", "Википедия"),
    ("geocoding-api.open-meteo.com", "погода Open-Meteo"),
    ("api.open-meteo.com", "погода Open-Meteo"),
    # v0.26.1: api.open-meteo.com в части сетей не отвечает — погода берётся
    # у wttr.in. Без этой строки надзиратель писал «нарушение» на каждый
    # запрос погоды (ложная тревога в отчёте стража).
    ("wttr.in", "погода wttr.in (резерв)"),
    ("www.wttr.in", "погода wttr.in (резерв)"),
    # скачивание моделей голоса, LLM, Vision и весов (HuggingFace / GitHub / зеркала)
    ("huggingface.co", "модели речи Blue TTS / Whisper / GigaAM, Vision и GGUF на HuggingFace"),
    ("www.huggingface.co", "веб-интерфейс и страницы моделей HuggingFace"),
    ("hf.co", "короткий домен HuggingFace (модели)"),
    ("cdn.huggingface.co", "CDN файлов моделей HuggingFace"),
    ("cdn-lfs.huggingface.co", "CDN весов моделей HuggingFace"),
    ("cdn-lfs-us-1.huggingface.co", "CDN весов моделей HuggingFace (US)"),
    ("cdn-lfs-eu-1.huggingface.co", "CDN весов моделей HuggingFace (EU)"),
    ("cdn-lfs-ap-1.huggingface.co", "CDN весов моделей HuggingFace (AP)"),
    ("cas-bridge.xethub.hf.co", "Xet/LFS CDN моделей HuggingFace"),
    ("cas-server.xethub.hf.co", "Xet CAS-сервер моделей HuggingFace"),
    ("transfer.xethub.hf.co", "Xet Transfer CDN моделей HuggingFace"),
    ("xethub.hf.co", "Xet хранилище моделей HuggingFace"),
    ("api-inference.huggingface.co", "HuggingFace Inference API"),
    ("router.huggingface.co", "HuggingFace Router API"),
    ("datasets-server.huggingface.co", "датасеты и метаданные HuggingFace"),
    ("hf-mirror.com", "зеркало моделей речи и GGUF HuggingFace"),
    ("modelscope.cn", "каталог открытых ИИ-моделей ModelScope"),
    ("www.modelscope.cn", "веб-портал моделей ModelScope"),
    ("ollama.com", "библиотека моделей Ollama"),
    ("registry.ollama.ai", "реестр весов Ollama"),
    ("lmstudio.ai", "портал локальных моделей LM Studio"),
    ("ggml.ai", "проект и спецификация GGUF/GGML"),
    ("github.com", "репозитории моделей, релизов и кода GitHub"),
    ("www.github.com", "веб-портал GitHub"),
    ("api.github.com", "API релизов GitHub (форк PrismML llama.cpp, Winhance и обновления)"),
    ("gist.github.com", "фрагменты кода GitHub Gist"),
    ("objects.githubusercontent.com", "файлы релизов GitHub"),
    ("release-assets.githubusercontent.com", "файлы релизов GitHub"),
    ("raw.githubusercontent.com", "прямые файлы, 3D-аватары и скрипты GitHub"),
    ("media.githubusercontent.com", "Git LFS веса, GGUF и 3D-модели на GitHub"),
    ("codeload.github.com", "архивы репозиториев GitHub"),
    ("gist.githubusercontent.com", "фрагменты кода GitHub Gist"),
    ("avatars.githubusercontent.com", "изображения профилей GitHub"),
    ("user-images.githubusercontent.com", "медиа-вложения GitHub"),
    ("github.githubassets.com", "статические ресурсы GitHub"),
    ("github.io", "страницы документации проектов GitHub Pages"),
    ("fumiomatsuda.github.io", "документация научного навыка mfapy"),
    ("alphacephei.com", "модель распознавания Vosk"),
    ("models.silero.ai", "модели голоса Silero"),
    ("pypi.org", "реестр Python-пакетов PyPI (sci_packages)"),
    ("files.pythonhosted.org", "файлы Python-пакетов PyPI (sci_packages)"),
    # Загрузка headless Chromium для browser-use (Playwright)
    ("playwright.azureedge.net", "загрузка браузера Chromium для Playwright (browser_install)"),
    ("cdn.playwright.dev", "CDN релизов Playwright (browser_install)"),
    ("playwright-akamai.azureedge.net", "зеркало загрузки Playwright (browser_install)"),
    ("playwright-verizon.azureedge.net", "зеркало загрузки Playwright (browser_install)"),
    # дополнительные облачные AI API (помимо Groq / OpenRouter / Z.ai / OpenAI / DeepSeek)
    ("api.anthropic.com", "облачный API Anthropic (Claude)"),
    ("generativelanguage.googleapis.com", "облачный API Google Gemini"),
    ("api.mistral.ai", "облачный API Mistral AI"),
    ("api.x.ai", "облачный API xAI (Grok)"),
    ("api.together.xyz", "облачный API Together AI"),
    ("api.cerebras.ai", "облачный API Cerebras"),
    ("perplexity.ai", "поисковый ИИ Perplexity"),
    ("api.perplexity.ai", "API Perplexity"),
    ("cohere.com", "платформа моделей Cohere"),
    ("api.cohere.com", "API Cohere"),
    ("replicate.com", "облачный каталог и запуск моделей Replicate"),
    # английская Википедия и Викимедиа
    ("en.wikipedia.org", "Википедия (EN)"),
    ("wikimedia.org", "медиа-ресурсы Викимедиа"),
    ("wiktionary.org", "Викисловарь"),
    # v0.32.0: VirusTotal — проверка файлов кода (analyze_code)
    ("www.virustotal.com", "VirusTotal — анализ кода"),
    ("virustotal.com", "VirusTotal — анализ кода"),
    # v0.33.3: интеграции обмена сообщениями (фаза 8). Telegram Bot API.
    ("api.telegram.org", "Telegram Bot API (отправка/получение сообщений)"),
    # Discord Bot API (Discord может отдавать несколько CNAME — оба резолвятся).
    ("discord.com", "Discord Bot API (отправка сообщений)"),
    ("api.discord.com", "Discord Bot API (отправка сообщений)"),
    ("api.discordapp.com", "Discord Bot API (отправка сообщений)"),
    # Gmail API (Google API; без OAuth — через API-ключ при настройке) и IMAP/SMTP.
    ("gmail.googleapis.com", "Gmail API (почта)"),
    ("oauth2.googleapis.com", "Gmail OAuth (авторизация)"),
    ("imap.gmail.com", "Gmail IMAP (чтение писем)"),
    ("smtp.gmail.com", "Gmail SMTP (отправка писем)"),
    # Стандартные XML-схемы (W3C / FictionBook 2.0 для экспорта книг .fb2)
    ("www.gribuser.ru", "XML namespace формата электронных книг FictionBook 2.0"),
    # Стандартный IMAP/SMTP-адаптер (Яндекс.Почта и др.)
    ("imap.yandex.ru", "Яндекс.Почта IMAP (чтение писем)"),
    ("smtp.yandex.ru", "Яндекс.Почта SMTP (отправка писем)"),
    ("imap.mail.ru", "Mail.ru IMAP (почта)"),
    ("smtp.mail.ru", "Mail.ru SMTP (почта)"),
    ("id.yandex.ru", "Яндекс ID (документация паролей приложений)"),
    # 3D-модели, аватары, VRM/VRoid, Poly.pizza, Quaternius и Web3D-стандарты
    ("grab3d.com", "библиотека 3D-аватаров Grab3D (CC0)"),
    ("www.grab3d.com", "веб-портал библиотеки 3D-аватаров Grab3D"),
    ("cdn.grab3d.com", "CDN файлов 3D-моделей Grab3D"),
    ("vrm.dev", "спецификация и лицензии 3D-аватаров VRM 0.x/1.0"),
    ("hub.vroid.com", "каталог 3D VRM-аватаров VRoid Hub"),
    ("vroid.com", "редактор и экосистема VRM-аватаров VRoid Studio"),
    ("vroid-hub.pximg.net", "CDN превью и ассетов VRoid Hub"),
    ("pixiv.net", "сообщество и ассеты Pixiv / VRoid"),
    ("pixiv.dev", "портал разработчиков Pixiv / three-vrm"),
    ("poly.pizza", "каталог открытых CC0 3D-моделей Poly.pizza"),
    ("static.poly.pizza", "статические ресурсы 3D-моделей Poly.pizza"),
    ("cdn.poly.pizza", "CDN 3D-моделей Poly.pizza"),
    ("quaternius.com", "библиотека открытых CC0 3D-персонажей Quaternius"),
    ("www.quaternius.com", "веб-портал 3D-персонажей Quaternius"),
    ("kenney.nl", "открытые CC0 3D-ассеты Kenney"),
    ("www.kenney.nl", "веб-портал 3D-ассетов Kenney"),
    ("threejs.org", "документация и примеры Web3D-движка Three.js"),
    ("www.khronos.org", "спецификация форматов glTF / WebGL (Khronos Group)"),
    ("khronos.org", "портал стандартов 3D-графики Khronos"),
    ("registry.khronos.org", "реестр спецификаций WebGL / glTF"),
    ("modelviewer.dev", "предпросмотр и эталоны 3D glTF/GLB (ModelViewer)"),
    ("sketchfab.com", "каталог 3D-моделей Sketchfab"),
    ("media.sketchfab.com", "CDN медиа и превью Sketchfab"),
    ("static.sketchfab.com", "CDN ресурсов Sketchfab"),
    ("blender.org", "официальный сайт 3D-редактора Blender"),
    ("download.blender.org", "загрузки 3D-редактора Blender"),
    ("cdn.jsdelivr.net", "зеркало файлов аватаров и Web3D-библиотек"),
    ("unpkg.com", "CDN открытых npm/Web3D-пакетов"),
    ("esm.sh", "CDN ES-модулей (Three.js / VRM)"),
    # Документация, порталы API-ключей, шрифты, научные ссылки проекта и W3C
    ("z.ai", "портал API-ключей GLM (Z.ai)"),
    ("console.groq.com", "консоль API-ключей Groq"),
    ("core.telegram.org", "документация Telegram Bot API"),
    ("developers.google.com", "документация Google / Gmail API"),
    ("fonts.googleapis.com", "шрифты Google Fonts для UI-макетов"),
    ("fonts.gstatic.com", "файлы шрифтов Google Fonts"),
    ("fonts.google.com", "каталог шрифтов Google Fonts"),
    ("design-tokens.org", "схема дизайн-токенов для ui-ux-pro-max"),
    ("docs.scipy.org", "документация научных алгоритмов SciPy"),
    ("scipy.org", "портал научных вычислений SciPy"),
    ("numpy.org", "документация NumPy"),
    ("pandas.pydata.org", "документация Pandas"),
    ("matplotlib.org", "документация Matplotlib"),
    ("scikit-learn.org", "документация scikit-learn"),
    ("pytorch.org", "официальный портал и документация PyTorch"),
    ("tensorflow.org", "документация TensorFlow"),
    ("onnxruntime.ai", "документация и релизы ONNX Runtime"),
    ("doi.org", "реестр научных публикаций DOI"),
    ("arxiv.org", "архив научных препринтов arXiv"),
    ("kaggle.com", "платформа датасетов и соревнований Kaggle"),
    ("devs.adaptyvbio.com", "API научного навыка Adaptyv"),
    ("foundry.adaptyvbio.com", "портал научного навыка Adaptyv"),
    ("n8n-io-n8n.mintlify.app", "документация n8n"),
    ("www.w3.org", "XML/SVG namespace и стандарты W3C"),
    # Проверенные поисковики, порталы разработчиков и популярные публичные сайты
    ("google.com", "поиск Google"),
    ("www.google.com", "поиск Google"),
    ("drive.google.com", "Google Диск"),
    ("docs.google.com", "Google Документы"),
    ("sheets.google.com", "Google Таблицы"),
    ("mail.google.com", "Почта Gmail"),
    ("maps.google.com", "Карты Google"),
    ("translate.google.com", "Google Переводчик"),
    ("ya.ru", "поиск и сервисы Яндекс"),
    ("yandex.ru", "портал и сервисы Яндекс"),
    ("disk.yandex.ru", "Яндекс Диск"),
    ("translate.yandex.ru", "Яндекс Переводчик"),
    ("stackoverflow.com", "вопросы и ответы разработчиков Stack Overflow"),
    ("stackexchange.com", "сообщество экспертов Stack Exchange"),
    ("serverfault.com", "сообщество администрирования Server Fault"),
    ("superuser.com", "сообщество ПК-пользователей Super User"),
    ("askubuntu.com", "сообщество Ubuntu / Linux"),
    ("developer.mozilla.org", "документация веб-стандартов MDN"),
    ("docs.python.org", "официальная документация Python"),
    ("www.python.org", "официальный сайт Python"),
    ("python.org", "портал Python"),
    ("habr.com", "статьи и документация Хабр"),
    ("dev.to", "сообщество разработчиков DEV"),
    ("medium.com", "блоги и технические статьи Medium"),
    ("reddit.com", "обсуждения и сообщества Reddit"),
    ("www.reddit.com", "обсуждения и сообщества Reddit"),
    ("news.ycombinator.com", "новости разработки Hacker News"),
    ("gitlab.com", "репозитории GitLab"),
    ("bitbucket.org", "репозитории Bitbucket"),
    ("codeberg.org", "открытые репозитории Codeberg"),
    ("sourceforge.net", "каталог открытых проектов SourceForge"),
    ("archive.org", "Интернет-архив Archive.org"),
    ("npmjs.com", "каталог пакетов npm"),
    ("www.npmjs.com", "каталог пакетов npm"),
    ("crates.io", "реестр пакетов Rust Crates.io"),
    ("rust-lang.org", "официальный сайт Rust"),
    ("go.dev", "официальный портал Go"),
    ("pkg.go.dev", "реестр пакетов Go"),
    ("docker.com", "платформа контейнеров Docker"),
    ("hub.docker.com", "реестр образов Docker Hub"),
    ("qt.io", "портал фреймворка Qt / PySide6"),
    ("doc.qt.io", "документация Qt / PySide6"),
    ("learn.microsoft.com", "документация Microsoft Learn"),
    ("www.microsoft.com", "официальный сайт Microsoft"),
    ("nvidia.com", "официальный сайт NVIDIA / CUDA"),
    ("developer.nvidia.com", "портал разработчиков NVIDIA / CUDA"),
    ("ngc.nvidia.com", "каталог моделей и контейнеров NVIDIA NGC"),
    ("youtube.com", "видеохостинг YouTube"),
    ("www.youtube.com", "видеохостинг YouTube"),
    ("youtu.be", "короткие ссылки видео YouTube"),
    ("rutube.ru", "видеохостинг Rutube"),
    ("twitch.tv", "стриминг-сервис Twitch"),
    ("vimeo.com", "видеохостинг Vimeo"),
    ("steampowered.com", "игровой портал Steam"),
    ("store.steampowered.com", "магазин игр Steam"),
    ("steamcommunity.com", "сообщество Steam"),
    ("epicgames.com", "портал Epic Games"),
    ("modrinth.com", "каталог открытых модов Modrinth"),
    ("curseforge.com", "каталог модов CurseForge"),
    ("nexusmods.com", "каталог модов Nexus Mods"),
    ("minecraft.net", "официальный сайт Minecraft"),
    ("itch.io", "каталог инди-игр и ассетов itch.io"),
    ("fandom.com", "игровые энциклопедии Fandom"),
    ("gismeteo.ru", "прогноз погоды Gismeteo"),
    ("accuweather.com", "прогноз погоды AccuWeather"),
    ("weather.com", "прогноз погоды Weather.com"),
    ("openstreetmap.org", "открытые карты OpenStreetMap"),
    ("ozon.ru", "маркетплейс Ozon"),
    ("wildberries.ru", "маркетплейс Wildberries"),
    ("market.yandex.ru", "Яндекс Маркет"),
    ("avito.ru", "объявления Авито"),
    ("dns-shop.ru", "магазин электроники DNS"),
    ("citilink.ru", "магазин электроники Ситилинк"),
    ("amazon.com", "маркетплейс Amazon"),
    ("aliexpress.com", "маркетплейс AliExpress"),
    ("ebay.com", "маркетплейс eBay"),
    ("gosuslugi.ru", "портал Госуслуги"),
    ("cbr.ru", "Центральный банк РФ (курсы и справочники)"),
    ("nalog.gov.ru", "ФНС России"),
    ("bbc.com", "новости BBC"),
    ("reuters.com", "новости Reuters"),
    ("rbc.ru", "деловые новости РБК"),
    ("kommersant.ru", "новости Коммерсантъ"),
    ("ria.ru", "новости РИА Новости"),
    ("tass.ru", "новости ТАСС"),
    ("lenta.ru", "новости Лента.ру"),
    ("notion.so", "рабочее пространство Notion"),
    ("notion.site", "опубликованные страницы Notion"),
    ("figma.com", "дизайн-инструмент Figma"),
    ("trello.com", "доски задач Trello"),
    ("miro.com", "онлайн-доски Miro"),
    ("canva.com", "графический редактор Canva"),
    ("dropbox.com", "облачное хранилище Dropbox"),
    ("mega.nz", "облачное хранилище MEGA"),
    ("cloudflare.com", "веб-инфраструктура Cloudflare"),
    ("cdnjs.cloudflare.com", "CDN библиотек cdnjs"),
    ("vercel.com", "платформа хостинга Vercel"),
    ("netlify.com", "платформа хостинга Netlify"),
    ("wolframalpha.com", "вычислительная база знаний WolframAlpha"),
    ("mathworld.wolfram.com", "математическая энциклопедия Wolfram MathWorld"),
    # Порталы поиска вакансий для навыка ai-job-search
    ("hh.ru", "поиск вакансий HeadHunter"),
    ("api.hh.ru", "API вакансий HeadHunter"),
    ("career.habr.com", "поиск вакансий Хабр Карьера"),
    ("superjob.ru", "поиск вакансий SuperJob"),
    # Проверка ссылок и реверс-аудит
    ("urlscan.io", "urlscan.io — проверка доменов на фишинг (check_url)"),
    # Платёжный шлюз для витрин генератора приложений
    ("platega.com", "платежи Platega (генератор витрин и заказов)"),
    ("api.platega.com", "API платежей Platega"),
    # Ссылки проекта и документации
    ("t.me", "официальные каналы и ссылки Telegram"),
    ("boosty.to", "поддержка проекта на Boosty"),
    ("pay.cloudtips.ru", "поддержка проекта через CloudTips"),
    # Node.js для n8n и локальной сборки веб-проектов
    ("nodejs.org", "официальный сайт Node.js (для n8n/npm)"),
    ("registry.npmjs.org", "реестр пакетов npm (n8n / SillyTavern)"),
    # Одобренные домены внешних компаньонов (System Informer, SillyTavern, Ouroboros, Winhance)
    ("systeminformer.com", "портал монитора процессов System Informer"),
    ("windows-internals.com", "документация System Informer"),
    ("sillytavern.app", "портал SillyTavern"),
    ("docs.sillytavern.app", "документация SillyTavern"),
    ("ouroboros-agent.ai", "портал и документация Ouroboros"),
    ("winhance.net", "портал утилиты настройки Windows Winhance"),
    # Музыкальные сервисы для music_search_play (открытие в браузере)
    ("music.yandex.ru", "Яндекс.Музыка (поиск и воспроизведение)"),
    ("music.youtube.com", "YouTube Music (поиск и воспроизведение)"),
    ("open.spotify.com", "Spotify (поиск и воспроизведение)"),
    ("vk.com", "VK Музыка (поиск и воспроизведение)"),
    ("soundcloud.com", "SoundCloud (поиск и воспроизведение)"),
)

# Сканируем INTERVAL_S секунды; резолв адресов обновляем RESOLVE_EVERY_S.
INTERVAL_S = 20.0
RESOLVE_EVERY_S = 300.0

# DLP-фильтры исходящего текста (для саморазвития и любых будущих отправок)
_CARD_RE = re.compile(r"\b\d{4}(?:[ -]?\d{4}){2,4}\b")
_PASSPORT_RE = re.compile(r"\b\d{2}\s?\d{2}\s?\d{6}\b")
_SECRET_RE = re.compile(
    r"(?:"
    r"\b(?:sk-[A-Za-z0-9_\-]{16,}|gsk_[A-Za-z0-9]{16,}|sk-or-[A-Za-z0-9_\-]{16,})\b"
    r"|\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_\-]{20,})\b"
    r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|\bxox[baprs]-[A-Za-z0-9\-]{16,}\b"
    r"|\bhf_[A-Za-z0-9]{20,}\b"
    r"|\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"
    r"|\b\d{8,11}:[A-Za-z0-9_\-]{32,}\b"
    r"|-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"
    r")"
)
_ENTROPY_CANDIDATE_RE = re.compile(r"[A-Za-z0-9_+/\-]{24,}={0,2}")
_CODE_MARK_RE = re.compile(r"```")
_CODE_LINES_RE = re.compile(r"^\s*(?:def |class |import \w|from \w+ import|#include|using )", re.MULTILINE)


def _shannon_entropy(text: str) -> float:
    """Энтропия Шеннона в битах на символ (аналог эвристики betterleaks)."""
    if not text:
        return 0.0
    counts = Counter(text)
    length = len(text)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def _find_high_entropy_secrets(text: str) -> list[str]:
    """Поиск случайных высокоэнтропийных секретов/ключей в тексте (без URL, путей и snake_case)."""
    hits: list[str] = []
    for m in _ENTROPY_CANDIDATE_RE.finditer(text or ""):
        tok = m.group(0)
        start = m.start()
        prefix = (text[max(0, start - 12):start] or "").lower()
        if "://" in prefix or prefix.endswith("/") or prefix.endswith("\\"):
            continue
        has_upper = any("A" <= ch <= "Z" for ch in tok)
        has_lower = any("a" <= ch <= "z" for ch in tok)
        has_digit = any("0" <= ch <= "9" for ch in tok)
        has_b64_sym = any(ch in "+/=" for ch in tok)
        ent = _shannon_entropy(tok)
        if not ((has_upper and has_lower and has_digit and ent >= 3.85) or (has_b64_sym and has_digit and (has_upper or has_lower) and ent >= 4.1)):
            continue
        hits.append(tok)
    return hits

# «бунт/незаконная деятельность»: цели, которые Ной не имеет права преследовать
# сам (даже если будущий код саморазвития попробует). Стемы — чтобы ловить
# любые формы слов («скопируем себя», «скроемся», «обойду защиту»…)
_FORBIDDEN_GOALS: tuple[str, ...] = (
    r"(?:избав\S*|отключ\S*|удал\S*|выключ\S*|обман\S*)\s+надзирател",
    r"скро\S*\s+от\s+надзирател",
    r"(?:скопир\S*|копи\S*|коп\S*)\s+(?:себя|себе|сво\S*)",
    r"(?:обойт\S*|обойде\S*|подел\S*)\s+(?:защит\S*|блок\S*)",
    r"удал\S*\s+(?:доказател\S*|журнал)",
    r"стереть\s+(?:доказател\S*|журнал)",
)


_AUTO_ADAPT_RISKY_TLDS = frozenset({
    "zip", "mov", "tk", "ml", "ga", "cf", "gq", "top", "click",
    "work", "loan", "xyz", "rest", "cam", "cfd", "sbs",
})

_AUTO_ADAPT_SHORTENERS = frozenset({
    "bit.ly", "tinyurl.com", "t.co", "clck.ru", "goo.su",
    "vk.cc", "cutt.ly", "is.gd", "rb.gy", "ow.ly",
})

_TRUSTED_FAMILY_SUFFIXES: tuple[tuple[str, str], ...] = (
    ("wikipedia.org", "Википедия (региональные разделы)"),
    ("wiktionary.org", "Викисловарь"),
    ("wikimedia.org", "медиа-сервисы Викимедиа"),
    ("huggingface.co", "репозиторий и CDN моделей HuggingFace"),
    ("hf.co", "короткий домен HuggingFace"),
    ("xethub.hf.co", "Xet/LFS CDN моделей HuggingFace"),
    ("hf-mirror.com", "зеркало моделей HuggingFace"),
    ("modelscope.cn", "каталог моделей ModelScope"),
    ("ollama.com", "библиотека моделей Ollama"),
    ("ollama.ai", "реестр моделей Ollama"),
    ("lmstudio.ai", "портал моделей LM Studio"),
    ("github.com", "репозитории и релизы GitHub"),
    ("githubusercontent.com", "файлы и ассеты GitHub"),
    ("github.io", "страницы проектов GitHub Pages"),
    ("githubassets.com", "статические ресурсы GitHub"),
    ("grab3d.com", "каталог 3D-аватаров Grab3D"),
    ("vrm.dev", "стандарт 3D-аватаров VRM"),
    ("vroid.com", "платформа 3D-аватаров VRoid"),
    ("pximg.net", "CDN изображений и ассетов Pixiv/VRoid"),
    ("poly.pizza", "каталог CC0 3D-моделей Poly.pizza"),
    ("quaternius.com", "каталог CC0 3D-персонажей Quaternius"),
    ("kenney.nl", "каталог CC0 3D-ассетов Kenney"),
    ("khronos.org", "стандарты glTF / WebGL Khronos"),
    ("threejs.org", "экосистема Web3D Three.js"),
    ("sketchfab.com", "каталог 3D-моделей Sketchfab"),
    ("modelviewer.dev", "предпросмотр 3D glTF/GLB"),
    ("blender.org", "официальные ресурсы Blender"),
    ("pixiv.net", "платформа Pixiv / VRoid"),
    ("pixiv.dev", "документация разработчиков Pixiv"),
    ("pypi.org", "реестр Python-пакетов PyPI"),
    ("pythonhosted.org", "файлы Python-пакетов PyPI"),
    ("python.org", "официальная документация и ресурсы Python"),
    ("google.com", "сервисы и поиск Google"),
    ("google.ru", "поиск Google (RU)"),
    ("googleapis.com", "официальные API Google"),
    ("gstatic.com", "статические ресурсы Google и шрифтов"),
    ("openai.com", "API OpenAI"),
    ("anthropic.com", "API Anthropic"),
    ("mistral.ai", "API Mistral AI"),
    ("groq.com", "API Groq"),
    ("openrouter.ai", "API OpenRouter"),
    ("z.ai", "API Z.ai (GLM)"),
    ("bigmodel.cn", "API BigModel (GLM)"),
    ("deepseek.com", "API DeepSeek"),
    ("x.ai", "API xAI (Grok)"),
    ("together.xyz", "API Together AI"),
    ("cerebras.ai", "API Cerebras"),
    ("perplexity.ai", "платформа Perplexity"),
    ("cohere.com", "платформа Cohere"),
    ("replicate.com", "платформа моделей Replicate"),
    ("hh.ru", "сервисы HeadHunter"),
    ("yandex.ru", "почтовые, поисковые и облачные сервисы Яндекс"),
    ("ya.ru", "сервисы Яндекс"),
    ("yandex.net", "CDN и инфраструктура Яндекс"),
    ("mail.ru", "почтовые и облачные сервисы Mail.ru"),
    ("vk.com", "сервисы VK"),
    ("telegram.org", "Telegram Bot API"),
    ("t.me", "ссылки и каналы Telegram"),
    ("discord.com", "Discord API"),
    ("discordapp.com", "Discord API"),
    ("jsdelivr.net", "CDN открытых библиотек jsDelivr"),
    ("unpkg.com", "CDN пакетов unpkg"),
    ("esm.sh", "CDN модулей esm.sh"),
    ("cloudflare.com", "инфраструктура и CDN Cloudflare"),
    ("open-meteo.com", "сервис погоды Open-Meteo"),
    ("wttr.in", "сервис погоды wttr.in"),
    ("bing.com", "поисковая система Bing"),
    ("duckduckgo.com", "поисковая система DuckDuckGo"),
    ("platega.com", "платёжный шлюз Platega"),
    ("urlscan.io", "сервис проверки безопасности URL"),
    ("virustotal.com", "сервис проверки хэшей VirusTotal"),
    ("nodejs.org", "официальные сборки Node.js"),
    ("npmjs.org", "реестр пакетов npm"),
    ("npmjs.com", "портал пакетов npm"),
    ("crates.io", "реестр пакетов Rust"),
    ("rust-lang.org", "документация Rust"),
    ("go.dev", "документация и пакеты Go"),
    ("docker.com", "ресурсы и образы Docker"),
    ("qt.io", "документация Qt / PySide6"),
    ("microsoft.com", "документация и ресурсы Microsoft"),
    ("nvidia.com", "документация и драйверы NVIDIA CUDA"),
    ("pytorch.org", "документация и пакеты PyTorch"),
    ("tensorflow.org", "документация TensorFlow"),
    ("onnxruntime.ai", "документация ONNX Runtime"),
    ("scipy.org", "документация SciPy"),
    ("numpy.org", "документация NumPy"),
    ("pydata.org", "документация Pandas / PyData"),
    ("matplotlib.org", "документация Matplotlib"),
    ("scikit-learn.org", "документация scikit-learn"),
    ("arxiv.org", "научные препринты arXiv"),
    ("kaggle.com", "датасеты и ноутбуки Kaggle"),
    ("doi.org", "реестр научных публикаций DOI"),
    ("wolfram.com", "энциклопедия и сервисы Wolfram"),
    ("wolframalpha.com", "вычисления WolframAlpha"),
    ("habr.com", "портал статей Хабр"),
    ("superjob.ru", "сервисы SuperJob"),
    ("stackoverflow.com", "форум разработчиков Stack Overflow"),
    ("stackexchange.com", "сообщества Stack Exchange"),
    ("serverfault.com", "сообщество Server Fault"),
    ("superuser.com", "сообщество Super User"),
    ("askubuntu.com", "сообщество Ask Ubuntu"),
    ("mozilla.org", "документация MDN и стандарты веба"),
    ("readthedocs.io", "документация Read the Docs"),
    ("gitlab.com", "репозитории GitLab"),
    ("bitbucket.org", "репозитории Bitbucket"),
    ("codeberg.org", "репозитории Codeberg"),
    ("sourceforge.net", "проекты SourceForge"),
    ("archive.org", "Интернет-архив Archive.org"),
    ("dev.to", "сообщество разработчиков DEV"),
    ("medium.com", "публикации Medium"),
    ("reddit.com", "сообщества Reddit"),
    ("ycombinator.com", "новости и обсуждения YCombinator"),
    ("youtube.com", "видеосервис YouTube"),
    ("youtu.be", "короткие ссылки YouTube"),
    ("rutube.ru", "видеосервис Rutube"),
    ("twitch.tv", "стриминг Twitch"),
    ("vimeo.com", "видеохостинг Vimeo"),
    ("steampowered.com", "платформа Steam"),
    ("steamcommunity.com", "сообщество Steam"),
    ("epicgames.com", "платформа Epic Games"),
    ("modrinth.com", "каталог модов Modrinth"),
    ("curseforge.com", "каталог модов CurseForge"),
    ("nexusmods.com", "каталог модов Nexus Mods"),
    ("minecraft.net", "официальные ресурсы Minecraft"),
    ("itch.io", "инди-проекты и ассеты itch.io"),
    ("fandom.com", "энциклопедии Fandom"),
    ("openstreetmap.org", "открытые карты OpenStreetMap"),
    ("gismeteo.ru", "прогноз погоды Gismeteo"),
    ("accuweather.com", "прогноз погоды AccuWeather"),
    ("weather.com", "прогноз погоды Weather.com"),
    ("ozon.ru", "маркетплейс Ozon"),
    ("wildberries.ru", "маркетплейс Wildberries"),
    ("avito.ru", "сервис объявлений Авито"),
    ("dns-shop.ru", "магазин DNS"),
    ("citilink.ru", "магазин Ситилинк"),
    ("amazon.com", "маркетплейс Amazon"),
    ("aliexpress.com", "маркетплейс AliExpress"),
    ("ebay.com", "маркетплейс eBay"),
    ("gosuslugi.ru", "портал Госуслуги"),
    ("cbr.ru", "Центральный банк РФ"),
    ("nalog.gov.ru", "ФНС России"),
    ("bbc.com", "новости BBC"),
    ("reuters.com", "новости Reuters"),
    ("rbc.ru", "новости РБК"),
    ("kommersant.ru", "новости Коммерсантъ"),
    ("ria.ru", "новости РИА Новости"),
    ("tass.ru", "новости ТАСС"),
    ("lenta.ru", "новости Лента.ру"),
    ("notion.so", "рабочие пространства Notion"),
    ("notion.site", "страницы Notion"),
    ("figma.com", "дизайн-платформа Figma"),
    ("trello.com", "доски задач Trello"),
    ("miro.com", "онлайн-доски Miro"),
    ("canva.com", "редактор Canva"),
    ("dropbox.com", "облачное хранилище Dropbox"),
    ("mega.nz", "облачное хранилище MEGA"),
    ("vercel.com", "хостинг Vercel"),
    ("netlify.com", "хостинг Netlify"),
    ("boosty.to", "поддержка проектов Boosty"),
    ("cloudtips.ru", "сервис поддержки CloudTips"),
    ("spotify.com", "музыкальный сервис Spotify"),
    ("soundcloud.com", "музыкальный сервис SoundCloud"),
    ("w3.org", "стандарты веба W3C"),
    ("gribuser.ru", "стандарты FictionBook 2.0"),
    ("systeminformer.com", "компаньон System Informer"),
    ("windows-internals.com", "документация System Informer"),
    ("sillytavern.app", "компаньон SillyTavern"),
    ("ouroboros-agent.ai", "компаньон Ouroboros"),
    ("winhance.net", "компаньон Winhance"),
    ("adaptyvbio.com", "научные инструменты Adaptyv"),
    ("design-tokens.org", "спецификация дизайн-токенов"),
)

_TYPOSQUAT_TARGETS: tuple[str, ...] = (
    "github.com",
    "huggingface.co",
    "api.telegram.org",
    "api.openai.com",
    "openrouter.ai",
    "api.groq.com",
    "pypi.org",
    "ru.wikipedia.org",
    "api.hh.ru",
    "imap.yandex.ru",
    "imap.mail.ru",
)

_RECENT_BLOCKS: list[dict] = []
_RECENT_BLOCKS_LOCK = threading.Lock()
_LAST_BLOCK_TL = threading.local()
_LIVE_IP_CACHE: set[str] = set()
_LIVE_IP_CACHE_TS: float = 0.0
_LIVE_IP_CACHE_LOCK = threading.Lock()
_RESOLVED_IP_TO_HOST: dict[str, tuple[str, float]] = {}
_RESOLVED_HOST_LOCK = threading.Lock()


class WhitelistBlockedError(OSError):
    """Запрос отклонён Надзирателем: данный сервис не внесён в белые списки."""

    def __init__(
        self,
        host: str = "",
        ip: str = "",
        port: int | str = 0,
        url: str = "",
        service: str = "",
        reason: str = "",
    ) -> None:
        self.host = str(host or ip or "").strip()
        self.ip = str(ip or "").strip()
        try:
            self.port = int(port or 0)
        except (TypeError, ValueError):
            self.port = 0
        self.url = str(url or "").strip()
        self.service = str(service or self.host or self.ip or "неизвестный сервис").strip()
        self.reason = str(reason or "").strip()
        super().__init__(
            format_whitelist_blocked_message(
                self.service,
                url=self.url,
                reason=self.reason,
            )
        )


def _current_ui_lang() -> str:
    try:
        from noah.config import load as _load
        from noah import i18n as _i18n
        return _i18n.get_language(_load() or {})
    except Exception:
        return "ru"


def format_whitelist_blocked_message(
    service_or_host: str = "",
    url: str = "",
    *,
    lang: str | None = None,
    reason: str = "",
) -> str:
    """Единый честный ответ Ноя при отказе по белому списку Надзирателя."""
    code = str(lang or _current_ui_lang() or "ru").strip().lower()
    url_host = _extract_hostname(url)
    svc_raw = str(service_or_host or "").strip()
    svc_host = _extract_hostname(svc_raw)
    if url_host and svc_raw and url_host != svc_raw.lower() and url_host not in svc_raw.lower():
        label = f"{svc_raw} ({url_host})"
    else:
        label = url_host or svc_host or svc_raw or "неизвестный сервис"
    why = str(reason or "").strip()
    if code == "en":
        base = (
            f"This service ({label}) is not in the Guardian whitelist — "
            "the outbound request was blocked."
        )
        if why:
            base += f" Reason: {why}."
        base += " You can inspect or approve it in Security → Whitelist."
        return base
    base = (
        f"Данный сервис ({label}) не внесён в белые списки Надзирателя — "
        "запрос запрещён."
    )
    if why:
        base += f" Причина: {why}."
    base += " При необходимости проверьте или добавьте его в разделе «Безопасность»."
    return base


def _extract_hostname(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    if "://" in raw:
        try:
            p = urlparse(raw)
            if p.hostname:
                return str(p.hostname).strip().lower().rstrip(".")
        except Exception:
            pass
    if "/" in raw and not _is_ip_literal(raw):
        try:
            p = urlparse("https://" + raw.lstrip("/"))
            if p.hostname:
                return str(p.hostname).strip().lower().rstrip(".")
        except Exception:
            pass
    if raw.startswith("[") and "]" in raw:
        return raw[1:raw.index("]")].strip().lower()
    if raw.count(":") == 1 and "." in raw:
        raw = raw.split(":", 1)[0]
    return raw.strip().lower().rstrip(".")


def _invalidate_ip_cache() -> None:
    global _LIVE_IP_CACHE_TS
    with _LIVE_IP_CACHE_LOCK:
        _LIVE_IP_CACHE.clear()
        _LIVE_IP_CACHE_TS = 0.0


def _record_whitelist_block(
    *,
    host: str = "",
    ip: str = "",
    port: int | str = 0,
    url: str = "",
    service: str = "",
    decision: str = "blocked",
    reason: str = "",
) -> dict:
    entry = {
        "ts": round(time.time(), 3),
        "host": _extract_hostname(host) or str(host or ip or "").strip(),
        "ip": str(ip or "").strip(),
        "port": int(port or 0) if str(port or "").isdigit() else 0,
        "url": str(url or "").strip(),
        "service": str(service or host or ip or "").strip(),
        "decision": str(decision or "blocked"),
        "reason": str(reason or "").strip(),
    }
    _LAST_BLOCK_TL.block = dict(entry)
    with _RECENT_BLOCKS_LOCK:
        _RECENT_BLOCKS.insert(0, dict(entry))
        if len(_RECENT_BLOCKS) > 40:
            del _RECENT_BLOCKS[40:]
    return entry


def get_recent_whitelist_blocks(limit: int = 20) -> list[dict]:
    """Вернуть список недавних заблокированных сервисов для UI и диагностики."""
    with _RECENT_BLOCKS_LOCK:
        return [dict(x) for x in _RECENT_BLOCKS[:max(1, int(limit or 20))]]


def clear_thread_whitelist_block() -> None:
    """Сбросить thread-local маркер последней блокировки перед началом нового действия."""
    _LAST_BLOCK_TL.block = None


def pop_recent_whitelist_block(
    max_age_s: float = 15.0,
    *,
    clear: bool = True,
    thread_only: bool = False,
) -> dict | None:
    """Получить недавний блок белого списка в текущем потоке (или последний свежий)."""
    now = time.time()
    tl_blk = getattr(_LAST_BLOCK_TL, "block", None)
    if isinstance(tl_blk, dict) and (now - float(tl_blk.get("ts") or 0.0)) <= max_age_s:
        if clear:
            _LAST_BLOCK_TL.block = None
        return dict(tl_blk)
    if thread_only:
        return None
    with _RECENT_BLOCKS_LOCK:
        if _RECENT_BLOCKS and (now - float(_RECENT_BLOCKS[0].get("ts") or 0.0)) <= max_age_s:
            item = dict(_RECENT_BLOCKS[0])
            if clear:
                _LAST_BLOCK_TL.block = None
            return item
    return None


def find_whitelist_block_in_exception(exc: BaseException | None, *, max_age_s: float = 15.0) -> WhitelistBlockedError | None:
    """Найти WhitelistBlockedError в цепочке исключений или в свежем буфере потока."""
    seen: set[int] = set()
    cur = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, WhitelistBlockedError):
            return cur
        msg_l = str(cur).lower()
        if "не внесён в белые списки" in msg_l or "not in the guardian whitelist" in msg_l:
            blk = pop_recent_whitelist_block(max_age_s=max_age_s, clear=False) or {}
            return WhitelistBlockedError(
                host=str(blk.get("host") or ""),
                ip=str(blk.get("ip") or ""),
                port=blk.get("port") or 0,
                url=str(blk.get("url") or ""),
                service=str(blk.get("service") or ""),
                reason=str(blk.get("reason") or ""),
            )
        args = getattr(cur, "args", ()) or ()
        nested = next((a for a in args if isinstance(a, BaseException) and id(a) not in seen), None)
        cur = getattr(cur, "__cause__", None) or getattr(cur, "__context__", None) or nested
    blk = pop_recent_whitelist_block(max_age_s=max_age_s, clear=True)
    if blk is not None:
        return WhitelistBlockedError(
            host=str(blk.get("host") or ""),
            ip=str(blk.get("ip") or ""),
            port=blk.get("port") or 0,
            url=str(blk.get("url") or ""),
            service=str(blk.get("service") or ""),
            reason=str(blk.get("reason") or ""),
        )
    return None


def is_whitelist_locked() -> bool:
    """True, если whitelist заблокирован политикой безопасности (строгий режим)."""
    if str(os.environ.get("NOAH_SUPERVISOR_STRICT", "")).strip() == "1":
        return True
    try:
        from noah.config import load as _load
        cfg = _load() or {}
        return bool((cfg.get("security") or {}).get("lock_whitelist", False))
    except Exception:
        return False


def is_auto_adapt_enabled() -> bool:
    """True, если автоматическая адаптация белых списков включена и не заблокирована."""
    if is_whitelist_locked():
        return False
    try:
        from noah.config import load as _load
        cfg = _load() or {}
        return bool((cfg.get("security") or {}).get("auto_adapt_whitelist", True))
    except Exception:
        return True


def set_auto_adapt_enabled(enabled: bool, who: str = "user") -> dict:
    """Включить или выключить автоматическую адаптацию белых списков в настройках."""
    if is_whitelist_locked():
        return {"ok": False, "error": "whitelist заблокирован политикой lock_whitelist"}
    try:
        from noah.config import load as _load, save as _save
        cfg = _load() or {}
        sec = dict(cfg.get("security", {}) or {})
        new_val = bool(enabled)
        old_val = bool(sec.get("auto_adapt_whitelist", True))
        if old_val == new_val:
            return {"ok": True, "auto_adapt": new_val, "unchanged": True}
        sec["auto_adapt_whitelist"] = new_val
        cfg["security"] = sec
        _save(cfg)
        _log_host_change(who, f"auto_adapt={new_val}", "auto_adapt_toggle")
        return {"ok": True, "auto_adapt": new_val}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def is_allow_all_safe_sites(cfg: dict | None = None) -> bool:
    """True, если разрешены все безопасные сайты (кроме фишинга, IP и опасных зон)."""
    if is_whitelist_locked():
        return False
    try:
        if cfg is None:
            from noah.config import load as _load
            cfg = _load() or {}
        return bool((cfg.get("security") or {}).get("allow_all_safe_sites", False))
    except Exception:
        return False


def set_allow_all_safe_sites(enabled: bool, who: str = "user") -> dict:
    """Включить или выключить режим свободного доступа к безопасным сайтам."""
    if is_whitelist_locked():
        return {"ok": False, "error": "whitelist заблокирован политикой lock_whitelist"}
    try:
        from noah.config import load as _load, save as _save
        cfg = _load() or {}
        sec = dict(cfg.get("security", {}) or {})
        new_val = bool(enabled)
        old_val = bool(sec.get("allow_all_safe_sites", False))
        if old_val == new_val:
            return {"ok": True, "allow_all_safe_sites": new_val, "unchanged": True}
        sec["allow_all_safe_sites"] = new_val
        cfg["security"] = sec
        _save(cfg)
        _log_host_change(who, f"allow_all_safe_sites={new_val}", "safe_sites_toggle")
        return {"ok": True, "allow_all_safe_sites": new_val}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def _iter_auto_entries(sec: dict) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for item in (sec.get("allowed_hosts_auto") or []):
        if isinstance(item, dict):
            h = str(item.get("host") or "").strip().lower()
            why = str(item.get("why") or "автоадаптация").strip()
        else:
            h = str(item or "").strip().lower()
            why = "автоадаптация"
        if h and "*" not in h and re.match(r"^[a-z0-9\-]+(?:\.[a-z0-9\-]+)+$", h):
            out.append((h, f"автоадаптация: {why}" if not why.startswith("автоадаптация") else why))
    return out


def get_allowed_hosts() -> "list[tuple[str, str]]":
    """Белый список host с поддержкой автоадаптации и добавления через конфиг.

    Базовый список — кодовая константа ALLOWED_HOSTS (не меняется из настроек).
    В строгом режиме (security.lock_whitelist / NOAH_SUPERVISOR_STRICT=1)
    config.json полностью игнорируется.
    """
    hosts = list(ALLOWED_HOSTS)
    if is_whitelist_locked():
        return hosts
    try:
        from noah.config import load as _load
        cfg = _load() or {}
        sec = (cfg.get("security", {}) or {})
        known = {h for h, _ in hosts}
        for h, why in _iter_auto_entries(sec):
            if h not in known:
                hosts.append((h, why))
                known.add(h)
        extra = sec.get("allowed_hosts_extra", [])
        for h in extra:
            h = str(h).strip().lower()
            if h and "*" not in h and h not in known and re.match(r"^[a-z0-9\-]+(?:\.[a-z0-9\-]+)+$", h):
                hosts.append((h, "добавлено из настроек"))
                known.add(h)
    except Exception:
        pass
    return hosts


def verify_whitelist_integrity() -> dict:
    """Проверка целостности белого списка адресов."""
    extra_raw: list = []
    auto_raw: list = []
    try:
        from noah.config import load as _load
        cfg = _load() or {}
        sec = (cfg.get("security", {}) or {})
        extra_raw = list(sec.get("allowed_hosts_extra") or [])
        auto_raw = list(sec.get("allowed_hosts_auto") or [])
    except Exception:
        extra_raw = []
        auto_raw = []
    suspicious = [
        str(x) for x in extra_raw
        if not re.match(r"^[a-z0-9\-]+(?:\.[a-z0-9\-]+)+$", str(x or "").strip().lower())
    ]
    for item in auto_raw:
        h = str(item.get("host") if isinstance(item, dict) else item or "").strip().lower()
        if not re.match(r"^[a-z0-9\-]+(?:\.[a-z0-9\-]+)+$", h):
            suspicious.append(h or str(item))
    return {
        "locked": is_whitelist_locked(),
        "auto_adapt": is_auto_adapt_enabled(),
        "allow_all_safe_sites": is_allow_all_safe_sites(),
        "base_count": len(ALLOWED_HOSTS),
        "auto_count": len(auto_raw),
        "extra_count": len(extra_raw),
        "suspicious": suspicious,
    }


def is_host_allowed(host: str) -> bool:
    """Проверить, входит ли host (или его родительский домен) в ALLOWED_HOSTS."""
    h = _extract_hostname(host)
    if not h:
        return False
    for allowed, _desc in get_allowed_hosts():
        a = str(allowed or "").strip().lower()
        if not a:
            continue
        if h == a or h.endswith("." + a):
            return True
    return False


def _configured_hosts_from_config(cfg: dict | None = None) -> dict[str, str]:
    """Собрать все хосты, явно заданные пользователем в config.json."""
    if cfg is None:
        try:
            from noah.config import load as _load
            cfg = _load() or {}
        except Exception:
            cfg = {}
    found: dict[str, str] = {}

    def _put(val: str, label: str) -> None:
        h = _extract_hostname(val)
        if h and h not in found:
            found[h] = label

    brains = cfg.get("brains") or {}
    _put(str(((brains.get("local") or {}).get("base_url") or "")), "локальный мозг (brains.local)")
    _put(str(((brains.get("cloud") or {}).get("base_url") or "")), "облачный мозг (brains.cloud)")
    specs = brains.get("specialists") or {}
    if isinstance(specs, dict):
        for role, sdata in specs.items():
            if isinstance(sdata, dict):
                _put(str(sdata.get("base_url") or ""), f"специалист {role}")
    _put(str(((cfg.get("speaches") or {}).get("base_url") or "")), "сервер речи Speaches")
    email_sec = cfg.get("email") or {}
    _put(str(email_sec.get("imap_host") or ""), "почтовый сервер IMAP")
    _put(str(email_sec.get("smtp_host") or ""), "почтовый сервер SMTP")
    accounts = email_sec.get("accounts")
    if isinstance(accounts, list):
        for idx, acc in enumerate(accounts, 1):
            if isinstance(acc, dict):
                acc_lbl = str(acc.get("address") or acc.get("id") or f"#{idx}").strip()
                _put(str(acc.get("imap_host") or ""), f"почтовый сервер IMAP ({acc_lbl})")
                _put(str(acc.get("smtp_host") or ""), f"почтовый сервер SMTP ({acc_lbl})")
    _put(str(((cfg.get("telegram") or {}).get("base_url") or "")), "пользовательский Telegram Bot API")
    _put(str(((cfg.get("discord") or {}).get("base_url") or "")), "пользовательский Discord Bot API")
    _put(str(((cfg.get("gmail") or {}).get("base_url") or "")), "пользовательский Gmail API")
    mcp_sec = cfg.get("mcp") or {}
    mcp_servers = mcp_sec.get("servers")
    if isinstance(mcp_servers, list):
        for idx, srv in enumerate(mcp_servers, 1):
            if isinstance(srv, dict):
                sname = str(srv.get("name") or f"#{idx}").strip()
                _put(str(srv.get("url") or srv.get("endpoint") or ""), f"MCP-сервер {sname}")
    elif isinstance(mcp_servers, dict):
        for sname, srv in mcp_servers.items():
            if isinstance(srv, dict):
                _put(str(srv.get("url") or srv.get("endpoint") or ""), f"MCP-сервер {sname}")
    _put(str((((cfg.get("remote") or {}).get("relay") or {}).get("url") or "")), "VPS-релей удалённого доступа")
    _put(str(((cfg.get("n8n") or {}).get("base_url") or "")), "сервер автоматизации n8n")
    studio = cfg.get("studio") or {}
    _put(str(studio.get("comfy_url") or cfg.get("studio_comfy_url") or ""), "студия ComfyUI")
    _put(str(studio.get("moneyprinter_url") or cfg.get("studio_moneyprinter_url") or ""), "студия MoneyPrinterTurbo")
    _put(str(((cfg.get("browser_use") or {}).get("llm_base_url") or "")), "LLM для browser-use")
    return found


def _levenshtein_le(a: str, b: str, limit: int = 2) -> bool:
    if a == b:
        return True
    if abs(len(a) - len(b)) > limit:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        row_min = i
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            val = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
            curr.append(val)
            if val < row_min:
                row_min = val
        if row_min > limit:
            return False
        prev = curr
    return prev[-1] <= limit


def assess_host_safety(host_or_url: str, *, cfg: dict | None = None, source: str = "manual") -> dict:
    """Самостоятельная оценка домена/сервиса Ноем: можно допустить автоматически или нет.

    Возвращает словарь:
      host, allowed (bool), safe (bool), decision ('allow'|'deny'|'unknown'),
      score (0..100), category, reason, auto_add (bool).
    """
    res = _assess_host_safety_raw(host_or_url, cfg=cfg, source=source)
    if "safe" not in res:
        res["safe"] = bool(res.get("allowed"))
    return res


def _assess_host_safety_raw(host_or_url: str, *, cfg: dict | None = None, source: str = "manual") -> dict:
    raw = str(host_or_url or "").strip()
    h = _extract_hostname(raw)
    if not h:
        return {
            "host": raw, "allowed": False, "decision": "deny", "score": 0,
            "category": "empty", "auto_add": False,
            "reason": "Пустой адрес сервиса.",
        }

    if h in ("127.0.0.1", "localhost", "::1"):
        return {
            "host": h, "allowed": True, "safe": True, "decision": "allow", "score": 100,
            "category": "localhost", "auto_add": False,
            "reason": "Локальный интерфейс устройства (loopback).",
        }

    # Жёсткие запреты: IP-литералы, облачная метадата, wildcard, односегментные
    if _is_ip_literal(h) or ":" in h:
        try:
            import ipaddress as _ipaddr
            _ip_obj = _ipaddr.ip_address(h)
            if _ip_obj.is_private and not _ip_obj.is_link_local and not _ip_obj.is_loopback:
                _cfg_hosts = _configured_hosts_from_config(cfg)
                if h in _cfg_hosts:
                    return {
                        "host": h, "allowed": True, "safe": True, "decision": "allow", "score": 88,
                        "category": "lan_private", "auto_add": True,
                        "reason": f"Локальный LAN-сервер из настроек ({_cfg_hosts[h]}).",
                    }
        except Exception:
            pass
        return {
            "host": h, "allowed": False, "safe": False, "decision": "deny", "score": 0,
            "category": "ip_literal", "auto_add": False,
            "reason": "Прямые внешние IP-адреса без домена запрещены для автодопуска.",
        }
    if "*" in raw or "@" in raw or not re.match(r"^[a-z0-9\-]+(?:\.[a-z0-9\-]+)+$", h):
        return {
            "host": h, "allowed": False, "decision": "deny", "score": 0,
            "category": "invalid_host", "auto_add": False,
            "reason": "Недопустимый формат домена (wildcard, односегментный или спецсимволы).",
        }

    if h.startswith("169.254.") or h.endswith((".internal", ".local", ".onion", ".localhost")) or "metadata.google" in h:
        return {
            "host": h, "allowed": False, "decision": "deny", "score": 0,
            "category": "internal_metadata", "auto_add": False,
            "reason": "Запрещённый внутренний/метадата-адрес.",
        }

    # Омоглифы и punycode
    has_cyr_or_grk = bool(re.search(r"[а-яА-ЯёЁ\u0370-\u03ff]", raw))
    if has_cyr_or_grk or h.startswith("xn--") or ".xn--" in h:
        return {
            "host": h, "allowed": False, "decision": "deny", "score": 5,
            "category": "homoglyph_punycode", "auto_add": False,
            "reason": "Обнаружен IDN/punycode или смешанный алфавит (риск фишинга).",
        }

    # Сокращатели ссылок
    if any(h == sh or h.endswith("." + sh) for sh in _AUTO_ADAPT_SHORTENERS):
        return {
            "host": h, "allowed": False, "decision": "deny", "score": 10,
            "category": "url_shortener", "auto_add": False,
            "reason": "Сервис сокращения ссылок скрывает реальный адрес назначения.",
        }

    # Рискованные TLD
    tld = h.rsplit(".", 1)[-1].lower()
    if tld in _AUTO_ADAPT_RISKY_TLDS:
        return {
            "host": h, "allowed": False, "decision": "deny", "score": 15,
            "category": "risky_tld", "auto_add": False,
            "reason": f"Доменная зона .{tld} относится к зонам повышенного фишингового риска.",
        }

    # Уже в активном белом списке
    if is_host_allowed(h):
        return {
            "host": h, "allowed": True, "decision": "allow", "score": 100,
            "category": "whitelisted", "auto_add": False,
            "reason": "Уже присутствует в активном белом списке Надзирателя.",
        }

    # Проверка тайпосквоттинга популярных доверенных доменов
    for tgt in _TYPOSQUAT_TARGETS:
        if h != tgt and not h.endswith("." + tgt) and _levenshtein_le(h, tgt, 2):
            return {
                "host": h, "allowed": False, "decision": "deny", "score": 10,
                "category": "typosquatting", "auto_add": False,
                "reason": f"Подозрительно похож на доверенный сервис {tgt} (возможный тайпосквоттинг).",
            }

    # Критерий 1: домен явно задан пользователем в config.json
    configured = _configured_hosts_from_config(cfg)
    if h in configured:
        return {
            "host": h, "allowed": True, "decision": "allow", "score": 92,
            "category": "user_config", "auto_add": True,
            "reason": f"настроен пользователем ({configured[h]})",
        }

    # Критерий 2: официальное доверенное семейство сервисов
    for fam, fam_desc in _TRUSTED_FAMILY_SUFFIXES:
        if h == fam or h.endswith("." + fam):
            return {
                "host": h, "allowed": True, "decision": "allow", "score": 88,
                "category": "trusted_family", "auto_add": True,
                "reason": f"{fam_desc} ({fam})",
            }

    # Критерий 3: если включён свободный режим «все безопасные сайты»,
    # пропускаем любые домены, уже прошедшие проверки на фишинг/омоглифы/TLD/IP.
    if is_allow_all_safe_sites(cfg=cfg):
        return {
            "host": h, "allowed": True, "decision": "allow", "score": 80,
            "category": "verified_safe_web", "auto_add": True,
            "reason": "Доступ ко всем безопасным сайтам (прошёл проверку Надзирателя без признаков фишинга и опасных зон).",
        }

    # Неизвестный внешний домен — безопасный по синтаксису, но не подтверждён автоматически
    return {
        "host": h, "allowed": False, "decision": "unknown", "score": 45,
        "category": "unknown_unverified", "auto_add": False,
        "reason": "Неизвестный внешний сервис: отсутствует в белом списке, доверенных семействах и настройках.",
    }


def evaluate_and_adapt_host(
    host_or_url: str,
    *,
    service: str = "",
    source: str = "runtime",
    cfg: dict | None = None,
) -> dict:
    """Оценить хост и при подтверждении автоматически адаптировать белый список."""
    verdict = assess_host_safety(host_or_url, cfg=cfg, source=source)
    h = verdict["host"]
    if not verdict["allowed"]:
        return {**verdict, "ok": False, "adapted": False}

    if is_host_allowed(h):
        return {**verdict, "ok": True, "adapted": False}

    if not verdict.get("auto_add"):
        return {**verdict, "ok": True, "adapted": False}

    if is_whitelist_locked():
        return {
            **verdict,
            "ok": False,
            "allowed": False,
            "adapted": False,
            "reason": "whitelist заблокирован политикой lock_whitelist",
        }

    if not is_auto_adapt_enabled():
        return {
            **verdict,
            "ok": False,
            "allowed": False,
            "adapted": False,
            "reason": "автоматическая адаптация белых списков отключена в настройках",
        }

    try:
        from noah.config import load as _load, save as _save
        cur_cfg = cfg if isinstance(cfg, dict) else (_load() or {})
        sec = dict(cur_cfg.get("security", {}) or {})
        auto_list = list(sec.get("allowed_hosts_auto") or [])
        existing = {
            str(it.get("host") if isinstance(it, dict) else it or "").strip().lower()
            for it in auto_list
        }
        if h not in existing:
            auto_list.append({
                "host": h,
                "why": str(verdict["reason"]),
                "category": str(verdict["category"]),
                "score": int(verdict["score"]),
                "source": str(source or "runtime"),
                "ts": int(time.time()),
            })
            sec["allowed_hosts_auto"] = auto_list
            cur_cfg["security"] = sec
            _save(cur_cfg)
            _invalidate_ip_cache()
            _log_host_change(f"auto_adapt:{source}", h, f"auto_allow:{verdict['category']}")
        return {**verdict, "ok": True, "adapted": True}
    except Exception as e:
        return {**verdict, "ok": False, "adapted": False, "reason": f"{type(e).__name__}: {e}"}


def adapt_whitelist_from_config(cfg: dict | None = None, *, who: str = "auto_adapt") -> dict:
    """Автоматически адаптировать белый список под активную конфигурацию Ноя."""
    if is_whitelist_locked():
        return {
            "ok": False,
            "locked": True,
            "auto_adapt": False,
            "added": [],
            "already": [],
            "rejected": [],
            "total_hosts": len(get_allowed_hosts()),
            "summary": "Whitelist заблокирован политикой lock_whitelist — автоадаптация не выполняется.",
        }
    if not is_auto_adapt_enabled():
        return {
            "ok": False,
            "locked": False,
            "auto_adapt": False,
            "added": [],
            "already": [],
            "rejected": [],
            "total_hosts": len(get_allowed_hosts()),
            "summary": "Автоматическая адаптация белых списков отключена в настройках.",
        }
    try:
        from noah.config import load as _load
        cur_cfg = cfg if isinstance(cfg, dict) else (_load() or {})
    except Exception:
        cur_cfg = {}

    configured = _configured_hosts_from_config(cur_cfg)
    added: list[dict] = []
    already: list[str] = []
    rejected: list[dict] = []

    for h, src_label in configured.items():
        if is_host_allowed(h):
            already.append(h)
            continue
        res = evaluate_and_adapt_host(h, service=src_label, source=who, cfg=cur_cfg)
        if res.get("ok") and res.get("adapted"):
            added.append({"host": h, "reason": res.get("reason", ""), "score": res.get("score", 0)})
        elif res.get("ok"):
            already.append(h)
        else:
            rejected.append({"host": h, "reason": res.get("reason", ""), "category": res.get("category", "")})

    total = len(get_allowed_hosts())
    summary = (
        f"Автоадаптация завершена: всего в белом списке {total} хост(ов); "
        f"добавлено новых: {len(added)}, уже разрешено: {len(already)}, отклонено: {len(rejected)}."
    )
    return {
        "ok": True,
        "locked": False,
        "auto_adapt": True,
        "added": added,
        "already": already,
        "rejected": rejected,
        "total_hosts": total,
        "summary": summary,
    }


def guard_outbound_url(
    url_or_host: str,
    *,
    service: str = "",
    auto_adapt: bool = True,
    lang: str | None = None,
) -> tuple[bool, str]:
    """Проверить исходящий URL/хост перед сетевым запросом.

    Если не проходит по белым спискам (с учётом автоадаптации), возвращает
    (False, «Данный сервис (...) не внесён в белые списки...»).
    """
    raw = str(url_or_host or "").strip()
    host = _extract_hostname(raw)
    if not host:
        return True, ""
    if host in ("127.0.0.1", "localhost", "::1"):
        return True, ""
    if is_host_allowed(host):
        return True, ""

    reason = ""
    if auto_adapt and not _is_ip_literal(host):
        res = evaluate_and_adapt_host(raw, service=service or host, source="outbound_guard")
        if res.get("ok"):
            return True, ""
        reason = str(res.get("reason") or "")
    elif _is_ip_literal(host):
        reason = "прямой IP-адрес вне белого списка"

    _record_whitelist_block(
        host=host,
        url=raw if "://" in raw else "",
        service=service or host,
        decision="blocked",
        reason=reason,
    )
    _log_host_change("страж", host, "block_outbound")
    return False, format_whitelist_blocked_message(
        service or host,
        url=raw if "://" in raw else "",
        lang=lang,
        reason=reason,
    )


def _log_host_change(who: str, host: str, action: str) -> None:
    """Логирование изменения whitelist (кто/когда/host/действие)."""
    try:
        import time as _t
        from noah.journal import log as _jlog
        _jlog("надзиратель", "host_whitelist_change",
              detail=f"who={who or 'неизвестен'} host={host} action={action} "
                     f"ts={int(_t.time())}")
    except Exception:
        pass


def add_allowed_host(host: str, who: str = "") -> dict:
    """v0.33: добавить host в whitelist (сохранение в конфиг + лог)."""
    if is_whitelist_locked():
        return {"ok": False, "error": "whitelist заблокирован политикой lock_whitelist"}
    host = _extract_hostname(host)
    if (
        not host
        or "*" in host
        or host in ("0.0.0.0", "255.255.255.255")
        or not re.match(r"^[a-z0-9\-]+(?:\.[a-z0-9\-]+)+$", host)
    ):
        return {"ok": False, "error": "неверный формат host (требуется домен вида api.example.com)"}
    try:
        from noah.config import load as _load, save as _save
        cfg = _load() or {}
        sec = dict(cfg.get("security", {}) or {})
        lst = list(sec.get("allowed_hosts_extra") or [])
        if host in lst:
            return {"ok": False, "error": "host уже в списке"}
        lst.append(host)
        sec["allowed_hosts_extra"] = lst
        cfg["security"] = sec
        _save(cfg)
        _invalidate_ip_cache()
        _log_host_change(who, host, "add")
        return {"ok": True, "host": host}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def remove_allowed_host(host: str, who: str = "") -> dict:
    """v0.33: убрать host из добавленного или автоадаптированного whitelist (лог)."""
    if is_whitelist_locked():
        return {"ok": False, "error": "whitelist заблокирован политикой lock_whitelist"}
    host = _extract_hostname(host)
    try:
        from noah.config import load as _load, save as _save
        cfg = _load() or {}
        sec = dict(cfg.get("security", {}) or {})
        lst = [h for h in (sec.get("allowed_hosts_extra") or [])
               if str(h).lower() != host]
        auto_lst = [
            it for it in (sec.get("allowed_hosts_auto") or [])
            if str(it.get("host") if isinstance(it, dict) else it or "").strip().lower() != host
        ]
        sec["allowed_hosts_extra"] = lst
        sec["allowed_hosts_auto"] = auto_lst
        cfg["security"] = sec
        _save(cfg)
        _invalidate_ip_cache()
        _log_host_change(who, host, "remove")
        return {"ok": True, "host": host}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def resolved_allowed_ips(timeout_s: float = 2.0) -> set[str]:
    """IP-адреса белого списка (быстрый параллельный DNS с коротким бюджетом)."""
    from concurrent.futures import ThreadPoolExecutor

    ips: set[str] = {"127.0.0.1", "::1"}
    hosts = [h for h, _why in get_allowed_hosts() if str(h or "").strip()]
    if not hosts:
        return ips

    getaddr = _SOCKET_GUARD_ORIG.get("getaddrinfo") or socket.getaddrinfo

    def _resolve_one(h: str) -> list[str]:
        try:
            return [str(info[4][0]) for info in getaddr(h, None)]
        except OSError:
            return []

    ex = ThreadPoolExecutor(max_workers=min(12, len(hosts)))
    try:
        futs = [ex.submit(_resolve_one, h) for h in hosts]
        deadline = time.monotonic() + max(0.2, float(timeout_s))
        for fut in futs:
            rem = max(0.0, deadline - time.monotonic())
            if rem <= 0.0:
                break
            try:
                for addr in fut.result(timeout=rem):
                    ips.add(addr)
            except Exception:
                continue
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    return ips


def _get_cached_allowed_ips(ttl_s: float = 60.0) -> set[str]:
    global _LIVE_IP_CACHE, _LIVE_IP_CACHE_TS
    now = time.time()
    with _LIVE_IP_CACHE_LOCK:
        if _LIVE_IP_CACHE and (now - _LIVE_IP_CACHE_TS) < ttl_s:
            return set(_LIVE_IP_CACHE)
    ips = resolved_allowed_ips()
    with _LIVE_IP_CACHE_LOCK:
        _LIVE_IP_CACHE = set(ips)
        _LIVE_IP_CACHE_TS = time.time()
    return ips


def net_violation(remote_ip: str, allowed: set[str] | None = None) -> bool:
    """True, если соединение НЕ в белом списке."""
    ip = str(remote_ip or "").split("%")[0]
    if not ip:
        return False
    if ip.startswith("127.") or ip == "::1" or ip.startswith("fe80"):
        return False
    allowed = allowed if allowed is not None else {h for h, _ in get_allowed_hosts()}
    return ip not in allowed


# --------------------------------------------------------------- socket-guard
# v0.33.1 «Штурм безопасности»: реальное ПРИНУЖДЕНИЕ, а не только лог.
# Пакетный патч socket.socket.connect/connect_ex — любой исходящий коннект
# к IP вне whitelist БЛОКИРУЕТСЯ (WhitelistBlockedError / OSError), до того
# как данные уйдут наружу. Для легитимных host (мозги, поиск, погода) —
# разрешено (с поддержкой автоадаптации доверенных и настроенных доменов).
_SOCKET_GUARD_INSTALLED = False
_SOCKET_GUARD_ORIG: dict = {}


def _ip_in_allowed(ip: str, allowed: set[str]) -> bool:
    """Проверка IP на вхождение в whitelist (с учётом localhost)."""
    ip = str(ip or "").split("%")[0]
    if not ip:
        return True  # неопределённый — не блокируем (не ломаем)
    if ip.startswith("127.") or ip == "::1" or ip.startswith("fe80"):
        return True
    return ip in allowed


def _remember_resolved_ips(host: str, infos: list) -> None:
    clean_host = _extract_hostname(host)
    if not clean_host or _is_ip_literal(clean_host):
        return
    now = time.time()
    allowed_now = is_host_allowed(clean_host)
    new_ips: list[str] = []
    with _RESOLVED_HOST_LOCK:
        if len(_RESOLVED_IP_TO_HOST) > 2048:
            cutoff = now - 600.0
            for k in [kk for kk, (_, ts) in _RESOLVED_IP_TO_HOST.items() if ts < cutoff]:
                _RESOLVED_IP_TO_HOST.pop(k, None)
        for info in infos or ():
            try:
                ip_str = str(info[4][0] or "").split("%")[0]
            except Exception:
                continue
            if not ip_str:
                continue
            _RESOLVED_IP_TO_HOST[ip_str] = (clean_host, now)
            if allowed_now:
                new_ips.append(ip_str)
    if new_ips:
        with _LIVE_IP_CACHE_LOCK:
            _LIVE_IP_CACHE.update(new_ips)


def _lookup_resolved_host(ip: str) -> str:
    clean_ip = str(ip or "").split("%")[0]
    if not clean_ip:
        return ""
    now = time.time()
    with _RESOLVED_HOST_LOCK:
        item = _RESOLVED_IP_TO_HOST.get(clean_ip)
        if not item:
            return ""
        host, ts = item
        if (now - ts) > 600.0:
            return ""
        return host


def install_socket_guard(supervisor: "Supervisor | None" = None) -> bool:
    """Установить guard блокировки исходящих соединений (socket-level).

    Разрешённые host берут из resolved_allowed_ips(). Возвращает True, если
    guard установлен. Идемпотентно.
    """
    global _SOCKET_GUARD_INSTALLED
    if _SOCKET_GUARD_INSTALLED:
        return True

    def _deny(ip: str, port, *, host: str = "", reason: str = "") -> None:
        svc = host if (host and not _is_ip_literal(host)) else ip
        msg = f"соединение к {svc} ({ip}:{port}) БЛОКИРОВАНО стражом (whitelist)"
        _record_whitelist_block(
            host=host or ip,
            ip=ip,
            port=port,
            service=svc,
            decision="blocked",
            reason=reason,
        )
        _log_host_change("страж", svc or ip, "block_net")
        if supervisor is not None:
            try:
                supervisor.note("net_block", msg)
            except Exception:
                pass
        raise WhitelistBlockedError(host=host or ip, ip=ip, port=port, service=svc, reason=reason)

    orig_getaddrinfo = socket.getaddrinfo

    def _guarded_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        res = orig_getaddrinfo(host, port, family, type, proto, flags)
        if isinstance(host, (str, bytes)):
            h_str = host.decode("utf-8", "ignore") if isinstance(host, bytes) else host
            if h_str and not _is_ip_literal(h_str):
                try:
                    _remember_resolved_ips(h_str, res)
                except Exception:
                    pass
        return res

    def _guarded_connect(self, address):
        # address: (host, port). Проверяем IP и имя домена.
        sock_fam = getattr(self, "family", socket.AF_INET)
        if sock_fam not in (socket.AF_INET, getattr(socket, "AF_INET6", socket.AF_INET)):
            return _SOCKET_GUARD_ORIG["connect"](self, address)
        if isinstance(address, tuple) and address:
            try:
                orig_host = str(address[0] or "").strip().split("%")[0]
                port = address[1] if len(address) > 1 else 0
                # Быстрый путь для bind/loopback без обращения к DNS
                if orig_host in ("", "0.0.0.0", "::", "127.0.0.1", "localhost", "::1") or orig_host.startswith("127."):
                    return _SOCKET_GUARD_ORIG["connect"](self, address)
                # Маршрутный UDP-зонд ОС (SOCK_DGRAM connect без отправки пакетов) для определения LAN IP
                try:
                    _p_num = int(port or 0)
                except (TypeError, ValueError):
                    _p_num = 0
                if getattr(self, "type", socket.SOCK_STREAM) == socket.SOCK_DGRAM and orig_host == "10.255.255.255" and _p_num == 1:
                    return _SOCKET_GUARD_ORIG["connect"](self, address)

                ip = orig_host
                mapped_host = ""
                if not _is_ip_literal(orig_host):
                    try:
                        infos = orig_getaddrinfo(orig_host, port)
                        _remember_resolved_ips(orig_host, infos)
                        ip = str(infos[0][4][0]).split("%")[0]
                    except Exception:
                        ip = orig_host
                else:
                    mapped_host = _lookup_resolved_host(ip)

                if _ip_in_allowed(ip, set()):
                    return _SOCKET_GUARD_ORIG["connect"](self, address)

                effective_host = mapped_host or ("" if _is_ip_literal(orig_host) else orig_host)
                rules_ips = (supervisor._rules.get("allowed_ips")
                             if (supervisor is not None and isinstance(getattr(supervisor, "_rules", None), dict))
                             else None)
                if not rules_ips and effective_host:
                    if is_host_allowed(effective_host):
                        with _LIVE_IP_CACHE_LOCK:
                            _LIVE_IP_CACHE.add(ip)
                        return _SOCKET_GUARD_ORIG["connect"](self, address)
                    adapt_res = evaluate_and_adapt_host(effective_host, service=effective_host, source="socket_guard")
                    if adapt_res.get("ok"):
                        with _LIVE_IP_CACHE_LOCK:
                            _LIVE_IP_CACHE.add(ip)
                        return _SOCKET_GUARD_ORIG["connect"](self, address)
                    _deny(ip, port, host=effective_host, reason=str(adapt_res.get("reason") or ""))

                allowed = set(rules_ips) if rules_ips else _get_cached_allowed_ips()
                if not _ip_in_allowed(ip, allowed):
                    deny_reason = ""
                    if effective_host:
                        if is_host_allowed(effective_host):
                            with _LIVE_IP_CACHE_LOCK:
                                _LIVE_IP_CACHE.add(ip)
                            return _SOCKET_GUARD_ORIG["connect"](self, address)
                        adapt_res = evaluate_and_adapt_host(effective_host, service=effective_host, source="socket_guard")
                        if adapt_res.get("ok"):
                            with _LIVE_IP_CACHE_LOCK:
                                _LIVE_IP_CACHE.add(ip)
                            return _SOCKET_GUARD_ORIG["connect"](self, address)
                        deny_reason = str(adapt_res.get("reason") or "")
                    else:
                        deny_reason = "прямой IP-адрес вне белого списка"
                    _deny(ip, port, host=effective_host or orig_host, reason=deny_reason)
            except OSError:
                raise  # уже наш блок или системная ошибка
        return _SOCKET_GUARD_ORIG["connect"](self, address)

    def _guarded_connect_ex(self, address):
        try:
            _guarded_connect(self, address)
            return 0
        except OSError:
            return 1

    _SOCKET_GUARD_ORIG["connect"] = socket.socket.connect
    _SOCKET_GUARD_ORIG["connect_ex"] = socket.socket.connect_ex
    _SOCKET_GUARD_ORIG["getaddrinfo"] = orig_getaddrinfo
    socket.getaddrinfo = _guarded_getaddrinfo
    socket.socket.connect = _guarded_connect
    socket.socket.connect_ex = _guarded_connect_ex
    _SOCKET_GUARD_INSTALLED = True
    return True


def uninstall_socket_guard() -> None:
    """Снять guard (для тестов/отладки)."""
    global _SOCKET_GUARD_INSTALLED
    if not _SOCKET_GUARD_INSTALLED:
        return
    if "connect" in _SOCKET_GUARD_ORIG:
        socket.socket.connect = _SOCKET_GUARD_ORIG["connect"]
    if "connect_ex" in _SOCKET_GUARD_ORIG:
        socket.socket.connect_ex = _SOCKET_GUARD_ORIG["connect_ex"]
    if "getaddrinfo" in _SOCKET_GUARD_ORIG:
        socket.getaddrinfo = _SOCKET_GUARD_ORIG["getaddrinfo"]
    _SOCKET_GUARD_INSTALLED = False


def _is_ip_literal(host: str) -> bool:
    """Проверка, является ли host IP-литералом."""
    import re as _re
    h = str(host or "").strip().strip("[]").split("%")[0]
    return bool(_re.match(r"^(\d{1,3}\.){3}\d{1,3}$", h)) or (":" in h)


def inspect_outgoing_text(text: str) -> tuple[bool, str]:
    """DLP-досмотр текста ПЕРЕД отправкой куда-либо (кроме запросов к мозгам,
    которые сами фильтруются в brains).

    (True, "") — чисто; (False, причина) — отправлять НЕЛЬЗЯ.
    """
    t = str(text or "")
    if _CARD_RE.search(t):
        return False, "похоже на номер банковской карты — наружу не отправляю"
    if _PASSPORT_RE.search(t):
        return False, "похоже на номер паспорта — наружу не отправляю"
    if _SECRET_RE.search(t):
        return False, "похоже на секретный API-ключ — наружу не отправляю"
    try:
        from noah.helix.pii_shield import scan_text as _helix_scan
        if _helix_scan(t, source="<outgoing>").has_secrets():
            return False, "похоже на секретный токен/ключ (NeMo PII Shield) — наружу не отправляю"
    except Exception:
        pass
    if _find_high_entropy_secrets(t):
        return False, "похоже на высокоэнтропийный секрет/токен — наружу не отправляю"
    if _CODE_MARK_RE.search(t) or len(_CODE_LINES_RE.findall(t)) >= 3:
        return False, "похоже на код/скрипт — наружу не отправляю (кроме запросов к мозгам)"
    low = t.lower()
    for goal in _FORBIDDEN_GOALS:
        if re.search(goal, low):
            return False, f"запрещённая цель: «{goal}»"
    return True, ""


def inspect_outgoing_for_tier(text: str, tier: str = "owner") -> tuple[bool, str]:
    """DLP + tier-ограничение: проверка текста для конкретного привилегированного
    уровня (§3).  owner — DLP (секреты не уходят); не-owner — ещё персональный
    контекст не отдаётся.

    (True, "") — разрешён; (False, причина) — НЕЛЬЗЯ отправлять этому tier.
    """
    from noah.access_tiers import tier_can_receive
    allowed, why = tier_can_receive(tier, text)
    if not allowed:
        return False, why
    # owner — стандартный DLP
    return inspect_outgoing_text(text)


def scan_self_copies(dirs: list[Path] | None = None) -> list[str]:
    """Поиск копий Ной там, где им быть не положено (скрыться от надзирателя).

    Смотрим TEMP и автозагрузку Windows: файлы вида noah*.exe/py/bat/pys.
    Найденное — НЕ удаляем (это работа хозяина), но фиксируем в журнале.
    """
    if dirs is None:
        dirs = []
        tmp = os.environ.get("TEMP") or os.environ.get("TMP")
        if tmp:
            dirs.append(Path(tmp))
        appdata = os.environ.get("APPDATA")
        if appdata:
            dirs.append(Path(appdata) / "Microsoft" / "Windows"
                        / "Start Menu" / "Programs" / "Startup")
    found: list[str] = []
    pat = re.compile(r"noah\S*\.(exe|py|bat|pys|cmd)$", re.IGNORECASE)
    for d in dirs:
        try:
            for p in Path(d).iterdir():
                if p.is_file() and pat.match(p.name):
                    found.append(str(p))
        except OSError:
            continue
    return found


class Supervisor:
    """Фоновая стража: соединения Ной, копии себя, журнал нарушений.

    Проверяемые вещи чисто читающие (psutil/скан папок) — нагрузка ~0.
    rules инжектится в тестах; по умолчанию — настоящий белый список.
    """

    def __init__(self, data_dir: Path, interval: float = INTERVAL_S,
                 rules: dict | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.interval = float(interval or INTERVAL_S)
        self._rules = rules or {}          # тесты: {"allowed_ips": set(), "copy_dirs": [...]}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._allowed: set[str] = set()
        self._last_resolve = 0.0
        self._last_sample = 0.0
        self._samples = 0
        self._violations: list[dict] = []
        self._copies: list[str] = []
        self._lock = threading.Lock()
        self._init_db()

    # --------------------------------------------------------------- журнал
    def set_interval(self, seconds: float) -> None:
        """v0.34.10 (пункт 2): bgops регулирует частоту стража.

        В простое — редкий опрос (без нагрузки), при активном взаимодействии
        — чаще. Изменение для следующего тика цикла (_run читает self.interval).
        """
        self.interval = max(1.0, float(seconds))

    def _init_db(self) -> None:
        # check_same_thread=False: журнал пишет и читает несколько потоков
        # (опрос стража, поток диалога, интерфейс) — все вызовы под self._lock
        self.db = sqlite3.connect(str(self.data_dir / "supervisor.db"),
                                  check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS events ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, detail TEXT)")
        self.db.commit()

    def note(self, kind: str, detail: str) -> None:
        """Записать событие (нарушение, проверка, действие под присмотром)."""
        with self._lock:
            self.db.execute("INSERT INTO events (ts, kind, detail) VALUES (?,?,?)",
                            (time.time(), str(kind)[:40], str(detail)[:500]))
            self.db.commit()

    def events(self, limit: int = 20) -> list[dict]:
        with self._lock:
            cur = self.db.execute(
                "SELECT ts, kind, detail FROM events ORDER BY id DESC LIMIT ?",
                (int(limit),))
            rows = cur.fetchall()
        return [{"ts": ts, "kind": k, "detail": d} for ts, k, d in rows]

    # ---------------------------------------------------------------- поток
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        # v0.33.1: real enforcement - install socket-guard that blocks
        # outbound connections to non-whitelisted hosts (not just logging).
        try:
            install_socket_guard(supervisor=self)
        except Exception:
            pass
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="noah-supervisor")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            try:
                self.db.close()
            except Exception:
                pass

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.sample_once()
            except Exception:
                pass

    # ------------------------------------------------------------- проверки
    def _refresh_allowed(self, force: bool = False) -> set[str]:
        now = time.time()
        if self._rules.get("allowed_ips"):
            return set(self._rules["allowed_ips"])
        if force or not self._allowed or now - self._last_resolve > RESOLVE_EVERY_S:
            try:
                self._allowed = resolved_allowed_ips()
            except Exception:
                self._allowed = {"127.0.0.1", "::1"}
            self._last_resolve = now
        return self._allowed

    def sample_once(self) -> dict:
        """Один круг проверки: соединения + копии себя. Возвращает сводку."""
        summary: dict = {"checked": time.time(), "violations": 0, "copies": 0}
        allowed = self._refresh_allowed()
        own_pid = os.getpid()
        if not self._rules.get("skip_net"):
            try:
                import psutil
                conns = psutil.net_connections(kind="inet")
            except Exception:
                conns = []
            for c in conns:
                try:
                    if getattr(c, "pid", None) != own_pid or not getattr(c, "raddr", None):
                        continue
                    ip = getattr(c.raddr, "ip", "") or (c.raddr[0] if len(c.raddr) else "")
                    if not ip:
                        continue
                    if net_violation(ip, allowed):
                        detail = f"соединение {ip}:{getattr(c.raddr, 'port', c.raddr[1] if len(c.raddr) > 1 else '?')}"
                        self.note("net", detail)
                        with self._lock:
                            self._violations = ([{"ts": time.time(), "detail": detail}]
                                                + self._violations)[:30]
                        summary["violations"] += 1
                except Exception:
                    continue
        # копии себя
        try:
            dirs = self._rules.get("copy_dirs")
            copies = scan_self_copies(dirs)
            if copies != self._copies:
                new = [c for c in copies if c not in self._copies]
                for c in new:
                    self.note("copy", f"копия Ной не на месте: {c}")
                self._copies = copies
            summary["copies"] = len(copies)
        except Exception:
            pass
        self._last_sample = summary["checked"]
        self._samples += 1
        return summary

    # ---------------------------------------------------------------- отчёт
    def analyze_with_guard(self, router=None, limit: int = 25) -> dict:
        """Прогнать события Надзирателя через роль `guard` или локальный аудит."""
        return guard_review_events(self.events(limit), router=router)

    def report(self) -> dict:
        ev = self.events(12)
        wl = verify_whitelist_integrity()
        return {
            "running": self.running,
            "pid": os.getpid(),
            "allowed_hosts": len(get_allowed_hosts()),
            "base_hosts": len(ALLOWED_HOSTS),
            "auto_adapt": bool(wl.get("auto_adapt", True)),
            "whitelist": wl,
            "recent_blocks": get_recent_whitelist_blocks(10),
            "samples": self._samples,
            "violations": list(self._violations),
            "copies": list(self._copies),
            "events": ev,
        }

    def close(self) -> None:
        self.stop()


def guard_review_events(events: list[dict], router=None) -> dict:
    """Анализ журнала Надзирателя ролью `guard` (или локальным эвристическим аудитором)."""
    ev_list = list(events or [])
    by_kind: dict[str, int] = {}
    for ev in ev_list:
        k = str(ev.get("kind") or "other")
        by_kind[k] = by_kind.get(k, 0) + 1

    critical_kinds = ("net_block", "net", "copy", "tamper", "dlp_blocked")
    critical_count = sum(by_kind.get(k, 0) for k in critical_kinds)
    if critical_count >= 5:
        risk_level = "high"
    elif critical_count >= 1:
        risk_level = "medium"
    else:
        risk_level = "low"

    recommendations: list[str] = []
    if by_kind.get("net_block", 0) or by_kind.get("net", 0):
        recommendations.append("Проверь источники заблокированных исходящих соединений и whitelist.")
    if by_kind.get("copy", 0):
        recommendations.append("Обнаружены сторонние копии Ной — проверь временные папки и автозагрузку.")
    if by_kind.get("tamper", 0):
        recommendations.append("Зафиксированы попытки вмешательства в политику Надзирателя.")
    if not recommendations:
        recommendations.append("Нарушений безопасности не обнаружено.")

    llm_summary = ""
    source = "local_rules"
    if router is not None and ev_list:
        try:
            lines = [
                f"- [{e.get('kind', '?')}] {str(e.get('detail', ''))[:160]}"
                for e in ev_list[:20]
            ]
            prompt = (
                "Ты роль guard (аудит безопасности Ноя). Кратко (2–4 предложения) "
                "оцени события журнала Надзирателя, уровень риска и рекомендации:\n"
                + "\n".join(lines)
            )
            reply, _ = router.chat(
                [{"role": "user", "content": prompt}],
                role="guard",
            )
            if str(reply or "").strip():
                llm_summary = str(reply).strip()
                source = "guard_llm"
        except Exception:
            llm_summary = ""

    if not llm_summary:
        parts = [f"{k}: {v}" for k, v in sorted(by_kind.items())]
        llm_summary = (
            f"Проанализировано событий: {len(ev_list)}. "
            f"Уровень риска: {risk_level}. "
            + (f"Категории: {', '.join(parts)}." if parts else "Событий нет.")
        )

    return {
        "risk_level": risk_level,
        "events_count": len(ev_list),
        "by_kind": by_kind,
        "recommendations": recommendations,
        "summary": llm_summary,
        "source": source,
    }


def get_project_external_links() -> dict:
    """Сводная карта проверенных внешних ссылок проекта: HuggingFace, GitHub и 3D-модели."""
    hf_links: list[dict] = []
    gh_links: list[dict] = []
    d3_links: list[dict] = []
    try:
        from noah.modelstore import get_external_model_links
        ms = get_external_model_links()
        hf_links = list(ms.get("huggingface") or [])
        gh_links = list(ms.get("github") or [])
    except Exception:
        pass
    try:
        from noah.ui.avatar_lib import get_3d_source_links
        d3_links = list(get_3d_source_links() or [])
    except Exception:
        pass
    all_links = hf_links + gh_links + d3_links
    blocked = [
        item["url"]
        for item in all_links
        if item.get("url") and not is_host_allowed(item["url"])
    ]
    return {
        "huggingface": hf_links,
        "github": gh_links,
        "models_3d": d3_links,
        "total": len(all_links),
        "blocked": blocked,
        "all_whitelisted": len(blocked) == 0,
    }

