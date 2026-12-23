# Уведомления о сторонних компонентах и лицензиях (Third-Party Notices)

Ниже перечислены сторонние библиотеки, файлы и ресурсы, входящие в состав
проекта или его дистрибутива (включая сборки `Noah.exe`, `Noah-Setup-v*.exe`,
переносимый архив и `NoahMobile.apk`), лицензии которых требуют сохранения
уведомлений об авторских правах и текстов лицензий.

Полные тексты используемых открытых лицензий и уведомлений размещены в
каталоге `LICENSES/` в корне репозитория и включаются в установочный и
переносимый дистрибутивы Ноя.

---

## 1. Встроенные компоненты интерфейса и 3D-визуализации

- **Three.js** (`three@0.187.0`) — MIT License (`LICENSES/MIT.txt`)
  Copyright © 2010–2026 three.js authors
  Расположение: `noah/ui/web3d/vendor/` · текст лицензии: `noah/ui/web3d/vendor/LICENSES.txt`

- **@pixiv/three-vrm** (`3.6.1`) — MIT License (`LICENSES/MIT.txt`)
  Copyright (c) 2019–2026 pixiv Inc.
  Расположение: `noah/ui/web3d/vendor/` · текст лицензии: `noah/ui/web3d/vendor/LICENSES.txt`

- **`aurora-companion.glb` (Ной — Aurora)** — оригинальная модель проекта, не сторонний компонент. Воспроизводимый исходник: `scripts/build_aurora_avatar.py`; применяется `LICENSE`.

- **Встроенные открытые 3D-модели персонажей (`noah/ui/web3d/models/`)**:
  - `robot-expressive.glb` (**RobotExpressive**) — **CC0 1.0 Universal (Public Domain)** (`LICENSES/CC0-1.0.txt`), Tomás Laulhé / Quaternius, выражения Don McCurdy (`mrdoob/three.js`)
  - `avatar-cat.glb`, `avatar-dragon.glb` — **CC0 1.0 Universal (Public Domain)**, Quaternius / Poly.pizza
  - `aria-vrm1.vrm` (`VRM1_Constraint_Twist_Sample.vrm`) — **VRM Public License 1.0**, pixiv Inc. (`https://vrm.dev/licenses/1.0/`, см. `LICENSES/VRM-Public-License-1.0-Notice.txt`)
  - `seed-san.vrm` (**Seed-san**) — **VRM Public License 1.0**, VirtualCast, Inc. (`https://vrm.dev/licenses/1.0/`, см. `LICENSES/VRM-Public-License-1.0-Notice.txt`)
  - *Примечание:* модели VRoid (`AvatarSample_A`, `AvatarSample_C` и др.) **не включены** в дистрибутив «из коробки» и скачиваются Ноем только по явному выбору пользователя (см. раздел 5 и `LICENSES/VRoid-AvatarSample-Notice.txt`).

---

## 2. Встроенные наборы навыков и адаптированные компоненты (`docs/skills/`, `noah/`)

- **Scientific Agent Skills** (`docs/skills/`) — MIT License (`LICENSES/MIT.txt`)
  Copyright (c) 2025 K-Dense Inc. (`https://github.com/K-Dense-AI/scientific-agent-skills`)
  Полное уведомление: `LICENSES/K-Dense-MIT-Notice.txt` и `docs/skills/THIRD_PARTY_SKILLS_NOTICE.md`.
  Примечание: поля `license` внутри отдельных `SKILL.md` указывают лицензию конкретного навыка либо описываемой им внешней библиотеки/инструмента.

- **mfapy** (в составе навыка `docs/skills/13c-metabolic-flux/`) — MIT License
  Copyright (c) 2018 Fumio Matsuda
  Текст лицензии: `docs/skills/13c-metabolic-flux/assets/mfapy-license.txt`

- **pacsomatic skill** (в составе навыка `docs/skills/pacsomatic/`) — MIT License
  Copyright (c) 2026 Beifang Niu
  Текст лицензии: `docs/skills/pacsomatic/LICENSE`

- **UI/UX Pro Max Skill** (`docs/skills/ui-ux-pro-max/`) — MIT License
  Copyright (c) 2024 Next Level Builder (`nextlevelbuilder/ui-ux-pro-max-skill`)
  Текст лицензии: `docs/skills/ui-ux-pro-max/LICENSE`

- **NVIDIA NeMo Helix (`NVIDIA-NeMo/nemo-helix`)** — Apache License 2.0 (`LICENSES/Apache-2.0.txt`)
  Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES
  Уведомление: `LICENSES/NVIDIA-NeMo-Helix-Notice.txt`
  Адаптированные алгоритмы и навыки (PII/Secret Shield, I/O Guardrails и Jailbreak Detection, Compass Trace Analyst, Evals SDK / Eval Author, Agent Hardener War-Game, Switchyard Routing, Prompt Master + GA Optimizer, Safe Synthesizer):
  Расположение: `noah/helix/`, `noah/actions/helix.py`, `docs/skills/nemo-helix-*/SKILL.md`

- **dev-3.0 (`h0x91b/dev-3.0`)** — Apache License 2.0 (`LICENSES/Apache-2.0.txt`)
  Уведомление: `LICENSES/dev-3.0-Notice.txt`
  Адаптированные архитектурные и UI-паттерны (атомарная запись с ретраями на Windows, координационная аренда файлов `FileLeaseTable`, роли read-only анализа `bug_hunters`, самодостаточная HTML-оболочка артефактов, интерактивный просмотрщик с разметкой `P/B/A`, шпаргалка клавиш и экранные подсказки):
  Расположение: `noah/atomic_io.py`, `noah/file_leases.py`, `noah/artifacts.py`, `noah/actions/code_review.py`, `noah/ui/artifact_viewer.py`

---

## 3. Среда выполнения, зависимости Python и Windows-дистрибутив (`requirements.txt`, `Noah.exe`)

В дистрибутиве Windows (`Noah-Setup-v*.exe`, сборка PyInstaller `--onedir`)
и списке зависимостей `requirements.txt` используются сторонние пакеты:

- **Python 3.12** — Python Software Foundation License Version 2 (`LICENSES/PSF-2.0.txt`)
- **Qt for Python / PySide6 / PySide6-Addons / shiboken6** — **GNU Lesser General Public License v3 (LGPL-3.0-only)** / GPL-2.0 / GPL-3.0 (`LICENSES/LGPL-3.0.txt`, `LICENSES/GPL-3.0.txt`)
  Ной использует динамически подключаемые библиотеки Qt6 (сборка `--onedir` в `dist/Noah/_internal/PySide6/`). Пользователь вправе изменять и заменять динамические библиотеки Qt/PySide6 на совместимые версии в соответствии с условиями LGPLv3.
- **fpdf2** — **GNU Lesser General Public License v3 (LGPL-3.0-only)** (`LICENSES/LGPL-3.0.txt`, `LICENSES/GPL-3.0.txt`)
- **certifi** — **Mozilla Public License 2.0 (MPL-2.0)** (`LICENSES/MPL-2.0.txt`)
  Исходный код модификаций файлов под MPL-2.0 доступен по upstream-репозиторию и может быть заменён пользователем.
- **tqdm** (опционально с HF-загрузчиком) — **MPL-2.0 AND MIT** (`LICENSES/MPL-2.0.txt`, `LICENSES/MIT.txt`)
- **requests**, **huggingface_hub**, **tokenizers**, **flatbuffers**, **hf-xet** — **Apache License 2.0** (`LICENSES/Apache-2.0.txt`)
- **packaging** — **Apache-2.0 OR BSD-2-Clause** (`LICENSES/Apache-2.0.txt`)
- **ONNX Runtime** (`onnxruntime`) — MIT License, Microsoft Corporation (`LICENSES/MIT.txt`)
- **BlueTTS (`blue-onnx`)** — MIT License, Maxim Melichov (`https://github.com/maxmelichov/BlueTTS`)
- **RUAccent (`ruaccent`)** — MIT License, Denis Petrov (`https://github.com/Den4ikAI/ruaccent`)
- **faster-whisper**, **CTranslate2** — MIT License (в сборках `Noah.exe` модуль PyAV / GPL-FFmpeg `av` явно исключён флагом `--exclude-module av`, используется только собственный WAV/PCM декодер Ноя)
- **sounddevice**, **mss**, **python-docx**, **openpyxl**, **python-pptx**, **pycaw**, **comtypes** — MIT License (`LICENSES/MIT.txt`)
- **Pillow** — Historical Permission Notice and Disclaimer (HPND / MIT-CMU)
- **PyAV** — BSD-3-Clause; видеокадры и кодеки для прямого эфира через FFmpeg. Нативные библиотеки в колёсах PyAV имеют отдельные лицензии; см. уведомления поставки [PyAV](https://github.com/PyAV-Org/PyAV).
- **aiortc** — BSD-3-Clause; прямой транспорт WebRTC. Источник: [aiortc](https://github.com/aiortc/aiortc).
- **pynput** — LGPL-3.0; ввод мыши и клавиатуры при явно разрешённом управлении ПК. Источник: [pynput](https://github.com/moses-palmer/pynput).
- **NumPy** — BSD-3-Clause (и совместимые компоненты 0BSD/MIT/Zlib/CC0) (`LICENSES/BSD-3-Clause.txt`)
- **websockets**, **psutil**, **send2trash**, **pypdf**, **idna**, **lxml**, **Jinja2**, **MarkupSafe** — BSD-3-Clause (`LICENSES/BSD-3-Clause.txt`)
- **Pygments**, **xlsxwriter** — BSD-2-Clause
- **typing_extensions** — Python Software Foundation License Version 2 (`LICENSES/PSF-2.0.txt`)

*Примечание о безопасности и лицензиях в Git:* встроенная папка `runtime/` и GPL-библиотеки `av`/`av.libs` (FFmpeg/x264/x265) **не хранятся** в репозитории и не включаются в сборку `Noah.exe` / `Noah-Setup-v*.exe`.

---

## 4. Компоненты Android (`android/`)

- **ZXing Android Embedded 4.3.0** и зависимость **ZXing Core** — Apache-2.0; локальное сканирование QR в NoahMobile, без сервиса распознавания. Источники: [journeyapps/zxing-android-embedded](https://github.com/journeyapps/zxing-android-embedded), [zxing/zxing](https://github.com/zxing/zxing). Для пакета проверить и включить notices всех фактически упакованных зависимостей.
- **python-qrcode 8.x** — BSD-3-Clause; формирование QR в настольной панели. Источник: [lincolnloop/python-qrcode](https://github.com/lincolnloop/python-qrcode).
- **JSON-java (`org.json`)** (только unit-тесты) — Public Domain / JSON License
- **JUnit 4** (только unit-тесты) — Eclipse Public License 1.0

---

## 5. Опционально загружаемые ресурсы (не включены в дистрибутив)

При явном выборе пользователем Ной может загружать в локальную папку данных
следующие внешние модели и ресурсы на условиях их правообладателей:

- **VRoid Studio Sample Models (`AvatarSample_A` / `anime-girl`, `AvatarSample_C` / `anime-boy`, `AvatarSample_B`, `Vita`, `Vivi` и др.)** — **VRoid Studio Sample Model License** (`pixiv Inc.`, `https://vroid.pixiv.help/hc/en-us/articles/4402394424089`, см. `LICENSES/VRoid-AvatarSample-Notice.txt`): не является CC0; бесплатное использование в качестве аватара и бесплатное распространение разрешены pixiv Inc., платное распространение самих файлов и перенос в сервисы создания персонажей запрещены.
- **Каталог 3D-моделей Grab3D и модели Quaternius (`prior-mindset-assets`)** — CC0 1.0 Universal (Public Domain)
- **llama.cpp / PrismML** — MIT License
- **GigaAM-v3 (ONNX)** — MIT License
- **Модели Whisper для faster-whisper / CTranslate2** — MIT License
- **Веса Blue TTS v3 (`notmax123/BlueV3-onnx`)** — условия правообладателя модели

## 6. Внешние интеграции и инструменты сборки

- **llmfit 1.1.26** (`AlexsJones/llmfit`, [MIT на теге v1.1.26](https://github.com/AlexsJones/llmfit/blob/v1.1.26/LICENSE)): `noah/brains/llmfit.py` вызывает отдельно установленный CLI. Код и бинарник llmfit в штатную сборку Ноя не включаются. При будущей поставке в комплекте сохраните точное upstream-уведомление вместе с бинарником.
- **GitHub Actions** (`actions/download-artifact`, `actions/github-script`, `actions/setup-python`, `actions/upload-artifact`): локальные копии под `.github/actions/`, MIT, GitHub, Inc. и участники; сохраняются вложенные `LICENSE`/`LICENSE.md`. Это компоненты репозитория CI, не приложения. Для ревизии исходного релиза нужны точные исходные refs и уведомления зависимостей внутри собранных Node-бандлов; одной лицензии оболочки недостаточно.
- **PyInstaller** и **Inno Setup**: инструменты местной сборки. Для опубликованного EXE/установщика фиксируйте точные версии, условия исключения PyInstaller для загрузчика и условия распространения артефакта Inno Setup для используемой версии.
- **Ollama, llama.cpp / PrismML, n8n, ComfyUI, SillyTavern, Tesseract, ClamAV, Hindsight**: внешние локальные процессы или тестовые интеграции, а не единый набор вшитых бинарников. Их собственные лицензии, лицензии установленных плагинов и моделей не переходят под лицензию Noah. Наличие проекта в обзоре интеграций не означает, что его исходники скопированы в Noah.

Этот документ — список известных компонентов, а не SBOM конкретной сборки и не юридическое заключение. Перед распространением проверьте фактический состав и условия согласно [чек-листу выпуска](docs/RELEASE_CHECKLIST.md). Лицензия Noah не ограничивает права, отдельно предоставленные лицензиями включённых сторонних компонентов.

Исключение для локальной Windows-сборки: `scripts/build_exe.py` может включить присутствующие в `bin/` исполняемые файлы llama.cpp и `qwentts-cli`. Если они попали в артефакт, внесите точную версию, источник сборки, лицензию, notices и транзитивные компоненты в инвентарь **до** публикации. По умолчанию отсутствие этих файлов не мешает сборке.

### Внешние upstream-проекты: сверка лицензий

Сверены названия лицензий в публичных upstream-репозиториях. Это справка для отдельно устанавливаемых компонентов, **не утверждение** о лицензии каждого их релизного файла, плагина, модели или SDK.

| Проект | Upstream-условия / источник |
| --- | --- |
| Ollama | [MIT](https://github.com/ollama/ollama/blob/main/LICENSE); теги моделей имеют собственные условия |
| llama.cpp / PrismML fork | [MIT у llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/LICENSE), [MIT у PrismML](https://github.com/PrismML-Eng/llama.cpp); готовые сборки могут содержать иные библиотеки |
| n8n | [Лицензия n8n](https://github.com/n8n-io/n8n/blob/master/LICENSE.md); условия разных компонент/редакций проверяются отдельно, не считать весь n8n MIT |
| ComfyUI | [GPL-3.0](https://github.com/Comfy-Org/ComfyUI/blob/master/LICENSE); расширения и веса проверяются отдельно |
| SillyTavern | [AGPL-3.0](https://github.com/SillyTavern/SillyTavern); карты персонажей и расширения имеют отдельные права |
| Tesseract | [Apache-2.0](https://github.com/tesseract-ocr/tesseract/blob/main/LICENSE); проверять происхождение языковых пакетов |
| ClamAV | [GPL-2.0 по upstream-метаданным](https://github.com/Cisco-Talos/clamav/blob/main/COPYING.txt); проверить точный релиз и базу сигнатур |
| Hindsight | [MIT](https://github.com/vectorize-io/hindsight); адаптер тестируется отдельно, сам сервис не поставляется |

Существуют разные виды участия: **включено в репозиторий**, **может попасть в конкретный бинарник**, **устанавливается отдельно**, **исследовано только как референс**. Материалы обзора `NOAH_INTEGRATION_REVIEW.md` относятся к последней группе, если фактическое включение кода или ресурсов не указано отдельно. Для авторских уведомлений адаптированных файлов важны исходные коммиты; отсутствие идентификатора исходной ревизии в старом переносе — пробел, а не доказательство отсутствия обязательств.

### Проверенные экземпляры Web3D

- `three.core.js`, `three.module.js` и `three-vrm.module.min.js` побайтно совпали с файлами npm-пакетов [`three@0.187.0`](https://registry.npmjs.org/three/-/three-0.187.0.tgz) и [`@pixiv/three-vrm@3.6.1`](https://registry.npmjs.org/@pixiv/three-vrm/-/three-vrm-3.6.1.tgz). Это проверка происхождения файлов, не аудит всех зависимостей Qt WebEngine.
- `robot-expressive.glb` совпал с [upstream RobotExpressive](https://github.com/mrdoob/three.js/tree/dc6e1634f733545c368362193f0be0725b603b1d/examples/models/gltf/RobotExpressive); README модели подтверждает CC0 и называет автора и модификации. `aria-vrm1.vrm` совпал с [примером pixiv](https://github.com/pixiv/three-vrm/blob/52e006029a3180f004a3fcbcdbfe2cb8ee193d89/packages/three-vrm/examples/models/VRM1_Constraint_Twist_Sample.vrm).
- Встроенные поля `aria-vrm1.vrm` и `seed-san.vrm` указывают VRM Public License 1.0 и разрешение на распространение. **Seed-san требует атрибуции**: VirtualCast, Inc. указан в галерее и в уведомлении. `seed-san.vrm` совпал с [официальным образцом VRM Consortium](https://github.com/vrm-c/vrm-specification/tree/94e82dd346fa6cf0337c4421728640e5252dd38e/samples/Seed-san), чей README подтверждает условия и автора.
- `avatar-cat.glb` и `avatar-dragon.glb` совпали с экземплярами [Prior Mindset Assets](https://github.com/khhvmc5g6f-eng/prior-mindset-assets/tree/70ba06ae239e559929f4d8f82438de6c69dc55c5). Его [`ATTRIBUTION.md`](https://github.com/khhvmc5g6f-eng/prior-mindset-assets/blob/70ba06ae239e559929f4d8f82438de6c69dc55c5/ATTRIBUTION.md) связывает файлы с Ultimate Monsters Bundle от Quaternius/Poly.pizza (CC0 1.0). Это подтверждает совпадение файлов и заявленную upstream-лицензию, но не происхождение локальных PNG-превью. `assets/sound_samples/tone_440hz.wav` теперь создаётся из `scripts/generate_audio_sample.py`: однотонный синус 440 Гц, без сторонних записей. Тест сверяет файл с результатом генератора побайтно.

### Точные исходные ревизии vendored GitHub Actions

На текущем дереве `action.yml` и все шесть используемых `dist/**/index.js` совпали по Git blob ID с этими upstream-ревизиями:

| Компонент | Исходная ревизия |
| --- | --- |
| `actions/download-artifact` | [`d3f86a106a0bac45b974a628896c90dbdf5c8093`](https://github.com/actions/download-artifact/tree/d3f86a106a0bac45b974a628896c90dbdf5c8093) (v4) |
| `actions/github-script` | [`f28e40c7f34bde8b3046d885e986cb6290c5673b`](https://github.com/actions/github-script/tree/f28e40c7f34bde8b3046d885e986cb6290c5673b) (v7) |
| `actions/setup-python` | [`a26af69be951a213d495a4c3e4e4022e16d87065`](https://github.com/actions/setup-python/tree/a26af69be951a213d495a4c3e4e4022e16d87065) (v5) |
| `actions/upload-artifact` | [`ea165f8d65b6e75b540449e92b4886f43607fa02`](https://github.com/actions/upload-artifact/tree/ea165f8d65b6e75b540449e92b4886f43607fa02) (v4) |

Ревизии дают путь к исходникам и lockfile. Они не заменяют проверку уведомлений зависимостей, попавших в сами Node-бандлы. GitHub Actions не входят в исходный ZIP приложения или в Windows/APK; вопрос их транзитивных лицензий актуален при открытии самого Git-репозитория.
