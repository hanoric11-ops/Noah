# Уведомления о сторонних компонентах и лицензиях (Third-Party Notices)

Ниже перечислены сторонние библиотеки, файлы и ресурсы, входящие в состав
проекта или его дистрибутива (включая сборки `Noah.exe` и `NoahMobile.apk`),
лицензии которых требуют сохранения уведомлений об авторских правах.

---

## 1. Встроенные компоненты интерфейса и визуализации

- **Three.js** (`three@0.187.0`) — MIT License  
  Copyright © 2010–2026 three.js authors  
  Расположение: `noah/ui/web3d/vendor/` · текст лицензии: `noah/ui/web3d/vendor/LICENSES.txt`

- **@pixiv/three-vrm** (`3.6.1`) — MIT License  
  Copyright (c) 2019–2026 pixiv Inc.  
  Расположение: `noah/ui/web3d/vendor/` · текст лицензии: `noah/ui/web3d/vendor/LICENSES.txt`

- **Встроенные открытые 3D-модели персонажей (`noah/ui/web3d/models/`)**:
  - `robot-expressive.glb` (**RobotExpressive**) — **CC0 1.0 Universal (Public Domain)**, Tomás Laulhé / Quaternius, выражения Don McCurdy (`mrdoob/three.js`)
  - `avatar-cat.glb`, `avatar-dragon.glb` — **CC0 1.0 Universal (Public Domain)**, Quaternius / Poly.pizza
  - `aria-vrm1.vrm` (`VRM1_Constraint_Twist_Sample.vrm`) — **VRM Public License 1.0**, pixiv Inc.
  - `seed-san.vrm` (**Seed-san**) — **VRM Public License 1.0**, VirtualCast, Inc.
  - `sample-a.vrm`, `sample-c.vrm` (**VRoid AvatarSample_A / C**) — **VRoid Studio Sample Model License** (pixiv Inc., свободное использование и распространение с соблюдением условий лицензии)

---

## 2. Встроенные наборы навыков и вспомогательных материалов (`docs/skills/`)

- **Scientific Agent Skills** — MIT License  
  Copyright (c) K-Dense Inc.  
  Специализированные научные навыки в `docs/skills/` (см. метаданные
  `skill-author: K-Dense Inc.` в соответствующих `SKILL.md`).

- **mfapy** (в составе навыка `docs/skills/13c-metabolic-flux/`) — MIT License  
  Copyright (c) 2018 Fumio Matsuda  
  Текст лицензии: `docs/skills/13c-metabolic-flux/assets/mfapy-license.txt`

- **pacsomatic skill** (в составе навыка `docs/skills/pacsomatic/`) — MIT License  
  Copyright (c) 2026 Beifang Niu  
  Текст лицензии: `docs/skills/pacsomatic/LICENSE`

- **UI/UX Pro Max Skill** (`docs/skills/ui-ux-pro-max/`) — MIT License  
  Copyright (c) 2024 Next Level Builder (`nextlevelbuilder/ui-ux-pro-max-skill`)  
  Текст лицензии: `docs/skills/ui-ux-pro-max/LICENSE`

- **NVIDIA NeMo Helix (`NVIDIA-NeMo/nemo-helix`)** — Apache License 2.0  
  Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES  
  Адаптированные алгоритмы и навыки (PII/Secret Shield, I/O Guardrails и Jailbreak Detection, Compass Trace Analyst, Evals SDK / Eval Author, Agent Hardener War-Game, Switchyard Routing, Prompt Master + GA Optimizer, Safe Synthesizer):  
  Расположение: `noah/helix/`, `noah/actions/helix.py`, `docs/skills/nemo-helix-*/SKILL.md`

- **dev-3.0 (`h0x91b/dev-3.0`)** — Apache License 2.0  
  Адаптированные архитектурные и UI-паттерны (атомарная запись с ретраями на Windows, координационная аренда файлов `FileLeaseTable`, параллельные read-only охотники за багами `bug_hunters`, самодостаточная HTML-оболочка артефактов, интерактивный просмотрщик с инлайн-комментариями и визуальной разметкой скриншотов `P/B/A`, шпаргалка клавиш `Ctrl+/` и режим подсказок по экрану `ScreenHelpController`):  
  Расположение: `noah/atomic_io.py`, `noah/file_leases.py`, `noah/artifacts.py`, `noah/actions/code_review.py`, `noah/ui/artifact_viewer.py`

---

## 3. Среда выполнения и системные зависимости (`runtime/`, `requirements.txt`, `Noah.exe`)

В дистрибутиве Windows (`runtime/`, `Noah.exe`) и списке зависимостей
используются сторонние пакеты с открытыми лицензиями:

- **Python 3.12** — Python Software Foundation License Version 2 (`runtime/LICENSE.txt`)
- **Qt for Python / PySide6** — GNU Lesser General Public License v3 (LGPLv3) / GPLv3  
  Используется динамически подключаемая библиотека Qt. Пользователь сохраняет
  права, предусмотренные условиями LGPLv3 (в том числе на замену или
  повторную компоновку библиотек Qt).
- **ONNX Runtime** (`onnxruntime`) — MIT License, Microsoft Corporation
- **NumPy** (`numpy`) — BSD-3-Clause License
- **Pillow** (`Pillow`) — Historical Permission Notice and Disclaimer (HPND / MIT-CMU)
- **sounddevice** (`sounddevice`) — MIT License
- **websockets** (`websockets`) — BSD-3-Clause License
- **requests** (`requests`) — Apache License 2.0
- **psutil** (`psutil`) — BSD-3-Clause License
- **send2trash** (`send2trash`) — BSD-3-Clause License
- **mss** (`mss`) — MIT License
- **python-docx**, **openpyxl**, **python-pptx**, **fpdf2** — MIT License
- **pypdf** (`pypdf`) — BSD-3-Clause License
- **pycaw**, **comtypes** (Windows) — MIT License
- **ruaccent**, **blue-onnx** — открытые лицензии соответствующих авторов

---

## 4. Компоненты Android (`android/`)

- **JSON-java (`org.json`)** — Public Domain / JSON License
- **JUnit 4** (только модульные тесты) — Eclipse Public License 1.0

---

## 5. Опционально загружаемые ресурсы (не включены в дистрибутив)

При явном выборе пользователем Ной может загружать в локальную папку данных
следующие внешние модели и ресурсы на условиях их правообладателей:

- **Каталог 3D-моделей Grab3D** — CC0 1.0 Universal (Public Domain)
- **llama.cpp / PrismML** — MIT License
- **GigaAM-v3 (ONNX)** — MIT License
- **faster-whisper / CTranslate2** — MIT License
- **Blue TTS v3** — условия правообладателя модели
