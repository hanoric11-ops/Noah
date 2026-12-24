#!/usr/bin/env python3
"""Сборка Ной в установочный инсталлятор (Inno Setup) и портативный exe.

Архитектура сборки:
- собирает каталог `dist/Noah/` с `Noah.exe` и отдельными DLL (PyInstaller `--onedir`,
  чтобы динамические библиотеки LGPLv3 Qt6/PySide6 оставались заменяемыми, а GPL-модуль
  `av`/FFmpeg исключён через `--exclude-module av`);
- генерирует фирменные 24-bit BMP-баннеры (`wizard_banner.bmp`, `wizard_small.bmp`),
  лицензию с обязательным отказом от ответственности (RU/EN) и многостраничный
  мастер `build/Noah_Setup.iss` с выбором пути установки, папки моделей ИИ,
  профилем подбора моделей и настройками удобства;
- при наличии Inno Setup (`ISCC.exe`) компилирует красивый установочный файл
  `dist/Noah-Setup-v<версия>.exe`.

Использование:
    python scripts/build_exe.py                    # сборка exe (+ инсталлятор, если есть ISCC)
    python scripts/build_exe.py --require-installer# строгая сборка exe + Noah-Setup-*.exe
    python scripts/build_exe.py --compile-installer# скомпилировать установщик из готового dist/Noah/Noah.exe
    python scripts/build_exe.py --console          # сборка с консолью (для отладки)
    python scripts/build_exe.py --dry-run          # генерация version/config/баннеров/iss без PyInstaller
    python scripts/build_exe.py --installer        # сгенерировать build/Noah_Setup.iss и ассеты
    python scripts/build_exe.py --clean            # очистить временные файлы сборки
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import pkgutil
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _check_env() -> list[str]:
    """Проверка окружения сборки. Возвращает список проблем (пусто — OK)."""
    problems: list[str] = []
    if sys.version_info < (3, 10):
        problems.append(f"Python {sys.version.split()[0]} — нужно 3.10+")
    import importlib.util
    if importlib.util.find_spec("PyInstaller") is None:
        problems.append("PyInstaller не установлен: pip install pyinstaller")
    return problems


def _clean_artifacts() -> int:
    """Удалить временные файлы сборки (build/, dist/, *.spec)."""
    n = 0
    for rel in ("build", "dist"):
        p = ROOT / rel
        if p.exists():
            shutil.rmtree(p, ignore_errors=True)
            n += 1
    for spec in ROOT.glob("*.spec"):
        try:
            spec.unlink()
            n += 1
        except OSError:
            pass
    return n


def _parse_version_quad(version_str: str) -> tuple[int, int, int, int]:
    """Преобразовать строку версии вроде '0.38.0' в кортеж (0, 38, 0, 0)."""
    nums = [int(m) for m in re.findall(r"\d+", str(version_str or "0.0.0"))][:4]
    while len(nums) < 4:
        nums.append(0)
    return (nums[0], nums[1], nums[2], nums[3])


def _render_vs_version_info(version_str: str) -> str:
    """Сформировать валидный PyInstaller VSVersionInfo(...) с версией Ноя."""
    vquad = _parse_version_quad(version_str)
    ver_s = ".".join(str(x) for x in vquad)
    return (
        "# UTF-8\n"
        "VSVersionInfo(\n"
        "  ffi=FixedFileInfo(\n"
        f"    filevers={vquad},\n"
        f"    prodvers={vquad},\n"
        "    mask=0x3F,\n"
        "    flags=0x0,\n"
        "    OS=0x40004,\n"
        "    fileType=0x1,\n"
        "    subtype=0x0,\n"
        "    date=(0, 0)\n"
        "  ),\n"
        "  kids=[\n"
        "    StringFileInfo([\n"
        "      StringTable(\n"
        "        '040904B0',\n"
        "        [\n"
        "          StringStruct('CompanyName', 'Noah Assistant'),\n"
        "          StringStruct('FileDescription', 'Noah Personal AI Assistant'),\n"
        f"          StringStruct('FileVersion', '{ver_s}'),\n"
        "          StringStruct('InternalName', 'Noah'),\n"
        "          StringStruct('OriginalFilename', 'Noah.exe'),\n"
        "          StringStruct('ProductName', 'Noah'),\n"
        f"          StringStruct('ProductVersion', '{version_str}'),\n"
        "        ]\n"
        "      )\n"
        "    ]),\n"
        "    VarFileInfo([VarStruct('Translation', [0x0409, 1200])])\n"
        "  ]\n"
        ")\n"
    )


def _write_sanitized_default_config(out_path: Path) -> Path:
    """Подготовить очищенный config.default.json без личных ключей и профилей."""
    from noah.config import DEFAULTS
    from scripts.prepare_release import sanitize_commercial_config

    # Never import settings from the machine that builds the installer.
    clean = sanitize_commercial_config(DEFAULTS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_path


def _write_solid_bmp(path: Path, width: int, height: int, top_rgb: tuple[int, int, int], bot_rgb: tuple[int, int, int]) -> None:
    """Запасной генератор валидного 24-bit BMP на чистом stdlib (если Pillow недоступен)."""
    row_stride = (width * 3 + 3) & ~3
    pad = row_stride - width * 3
    pixel_data = bytearray()
    for y_rev in range(height):
        y = height - 1 - y_rev
        t = y / max(1, height - 1)
        r = int(top_rgb[0] * (1 - t) + bot_rgb[0] * t)
        g = int(top_rgb[1] * (1 - t) + bot_rgb[1] * t)
        b = int(top_rgb[2] * (1 - t) + bot_rgb[2] * t)
        row = bytes((b, g, r)) * width + b"\x00" * pad
        pixel_data.extend(row)
    file_size = 54 + len(pixel_data)
    header = struct.pack(
        "<2sIHHI",
        b"BM",
        file_size,
        0,
        0,
        54,
    ) + struct.pack(
        "<IIIHHIIIIII",
        40,
        width,
        height,
        1,
        24,
        0,
        len(pixel_data),
        2835,
        2835,
        0,
        0,
    )
    path.write_bytes(header + bytes(pixel_data))


def _load_pil_font(size: int, bold: bool = True):
    """Подобрать читаемый TTF-шрифт для кириллицы/латиницы на Windows и Linux."""
    from PIL import ImageFont

    candidates = (
        [
            r"C:\Windows\Fonts\seguisb.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        ]
    )
    for fp in candidates:
        if os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


def generate_installer_assets(build_dir: Path | None = None, version_str: str | None = None) -> dict[str, Path]:
    """Сгенерировать маркетинговые 24-bit BMP баннеры и тексты соглашения RU/EN."""
    if not version_str:
        from noah import __version__ as version_str
    bdir = Path(build_dir) if build_dir else (ROOT / "build")
    bdir.mkdir(parents=True, exist_ok=True)

    banner_path = bdir / "wizard_banner.bmp"
    small_path = bdir / "wizard_small.bmp"
    lic_ru_path = bdir / "LICENSE_DISCLAIMER_RU.txt"
    lic_en_path = bdir / "LICENSE_DISCLAIMER_EN.txt"

    # 1. Лицензия и явный отказ от ответственности (RU + EN)
    lic_ru = f"""НОЙ (Noah AI Assistant) v{version_str}
ЛИЦЕНЗИОННОЕ СОГЛАШЕНИЕ И ОТКАЗ ОТ ОТВЕТСТВЕННОСТИ

Перед установкой внимательно прочитайте условия использования программы.

1. ОБЩИЕ ПОЛОЖЕНИЯ И ОТКАЗ ОТ ОТВЕТСТВЕННОСТИ
Программа «Ной» предоставляется по принципу «КАК ЕСТЬ» (AS IS), без каких-либо прямых или подразумеваемых гарантий пригодности для конкретных целей.

• Разработчик и правообладатели НЕ НЕСУТ ОТВЕТСТВЕННОСТИ за любые действия, команды, изменения файлов, запуск приложений, сетевые запросы или иные последствия, совершённые программой автоматически либо по запросу пользователя (включая решения локальных и облачных языковых моделей).
• Пользователь самостоятельно оценивает последствия любых операций, контролирует подтверждение рискованных действий (подсистема «Надзиратель») и несёт полную ответственность за сохранность своих файлов, паролей, ключей API и резервных копий.
• Ни при каких обстоятельствах разработчик не отвечает за прямой, косвенный, случайный или иной ущерб, потерю данных или упущенную выгоду, возникшие вследствие установки или эксплуатации программы.

2. ЛОКАЛЬНАЯ ОБРАБОТКА И МОДЕЛИ ИИ
• По умолчанию Ной ориентирован на локальную работу: диалоги, память, файлы и распознавание речи обрабатываются на вашем компьютере.
• Вы сами выбираете путь установки, каталог хранения ИИ-моделей и режим работы (умный автоподбор, лёгкий режим, максимум качества или только облако).

3. ЛИЦЕНЗИЯ И УСЛОВИЯ ИСПОЛЬЗОВАНИЯ
Исходный код проекта распространяется по лицензии Noah Personal Non-Commercial License (для личного некоммерческого использования; допускается модификация кода физическими лицами при обязательном сохранении упоминания проекта Noah и автора @hanoric1). В состав входят сторонние открытые компоненты (Qt6/PySide6 LGPLv3, fpdf2 LGPLv3, Apache-2.0, MIT, BSD, MPL-2.0); пользователь вправе заменять динамически подключаемые библиотеки Qt6 в каталоге установки в соответствии с LGPLv3 (см. файлы LICENSE, THIRD_PARTY_NOTICES.md и папку LICENSES в каталоге программы).

Отмечая «Я принимаю условия соглашения», вы подтверждаете, что ознакомились с данным отказом от ответственности и полностью с ним согласны.
"""
    lic_en = f"""NOAH AI ASSISTANT v{version_str}
END-USER LICENSE AGREEMENT & DISCLAIMER OF LIABILITY

Please read the terms below carefully before installing Noah.

1. DISCLAIMER OF LIABILITY
Noah is provided strictly "AS IS", without warranty of any kind, express or implied.

• The developer and contributors BEAR NO RESPONSIBILITY OR LIABILITY for any actions, commands, file modifications, system changes, network requests, or outcomes performed by the software automatically or at the user's instruction (including outputs generated by local or cloud AI models).
• You are solely responsible for reviewing and confirming sensitive operations (via the Guardian safety system), protecting your API keys, and maintaining backups of your data.
• In no event shall the developer be liable for any direct, indirect, incidental, or consequential damages arising from installing or using this software.

2. LOCAL-FIRST DESIGN & STORAGE
• You choose the installation directory, the storage folder for AI models (GGUF / Vision / Speech), and your preferred resource profile during setup.

3. LICENSE & THIRD-PARTY NOTICES
Distributed under the Noah Personal Non-Commercial License (personal non-commercial use only; private individuals may modify the source code for personal non-commercial use provided attribution to Noah / @hanoric1 and all license notices are preserved). Includes dynamically linked third-party open-source components such as Qt6/PySide6 (LGPLv3) and fpdf2 (LGPLv3), whose shared libraries remain user-replaceable under LGPLv3 (see LICENSE, THIRD_PARTY_NOTICES.md, and the LICENSES directory).

By selecting "I accept the agreement", you confirm that you accept this disclaimer and all terms above.
"""
    lic_ru_path.write_text(lic_ru.replace("\n", "\r\n"), encoding="utf-8-sig")
    lic_en_path.write_text(lic_en.replace("\n", "\r\n"), encoding="utf-8-sig")

    # 2. Красочные 24-bit BMP-баннеры для мастера Inno Setup
    try:
        from PIL import Image, ImageDraw, ImageFilter

        # --- Главный левый баннер (246x459 — чёткий HiDPI для modern wizard 164x314)
        bw, bh = 246, 459
        banner = Image.new("RGBA", (bw, bh), (8, 8, 22, 255))
        bdraw = ImageDraw.Draw(banner)

        # Вертикальный градиент глубокого космоса
        for y in range(bh):
            t = y / max(1, bh - 1)
            r = int(8 + 18 * (1 - abs(t - 0.35) * 1.4))
            g = int(8 + 14 * (t * 0.7))
            b = int(22 + 34 * (1 - t * 0.45))
            bdraw.line([(0, y), (bw, y)], fill=(max(6, r), max(8, g), max(18, b), 255))

        # Неоновые свечения (фиолет сверху слева + циан в центре)
        glow_layer = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow_layer)
        gdraw.ellipse((-40, -30, 220, 220), fill=(139, 92, 246, 115))
        gdraw.ellipse((45, 75, 275, 295), fill=(34, 211, 238, 68))
        gdraw.ellipse((-20, 320, 210, 480), fill=(109, 40, 217, 75))
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(34))
        banner = Image.alpha_composite(banner, glow_layer)
        bdraw = ImageDraw.Draw(banner)

        # Декоративные орбиты нейросети (сдвинуты вверх, чтобы текст ниже был на чистом фоне)
        bdraw.arc((40, 12, 206, 178), 25, 305, fill=(167, 139, 250, 92), width=2)
        bdraw.arc((54, 26, 192, 164), 145, 35, fill=(56, 189, 248, 96), width=1)

        # Логотип Ноя (сфера) вверху по центру
        logo_src = ROOT / "Noah.png"
        if logo_src.is_file():
            try:
                logo = Image.open(logo_src).convert("RGBA")
                logo = logo.resize((94, 94), Image.Resampling.LANCZOS)
                lx = (bw - 94) // 2
                ly = 48
                ring = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
                rdraw = ImageDraw.Draw(ring)
                rdraw.ellipse((lx - 10, ly - 10, lx + 104, ly + 104), fill=(139, 92, 246, 110))
                ring = ring.filter(ImageFilter.GaussianBlur(14))
                banner = Image.alpha_composite(banner, ring)
                banner.paste(logo, (lx, ly), logo)
                bdraw = ImageDraw.Draw(banner)
            except Exception:
                pass

        # Заголовок, glassmorphism-пилюля версии и маркетинговые карточки возможностей
        f_title = _load_pil_font(25, bold=True)
        f_sub = _load_pil_font(11, bold=True)
        f_item = _load_pil_font(11, bold=False)
        f_foot = _load_pil_font(10, bold=True)

        title_txt = "NOAH AI"
        tb = bdraw.textbbox((0, 0), title_txt, font=f_title)
        tw = tb[2] - tb[0]
        bdraw.text(((bw - tw) // 2, 174), title_txt, font=f_title, fill=(244, 243, 255, 255))

        ver_txt = f"v{version_str}  •  WINDOWS EDITION"
        vb = bdraw.textbbox((0, 0), ver_txt, font=f_sub)
        vw = vb[2] - vb[0]
        px1 = max(14, (bw - vw) // 2 - 14)
        px2 = min(bw - 14, (bw + vw) // 2 + 14)
        pill_overlay = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        pdraw = ImageDraw.Draw(pill_overlay)
        pdraw.rounded_rectangle((px1, 210, px2, 234), radius=12, fill=(139, 92, 246, 78), outline=(167, 139, 250, 195), width=1)
        banner = Image.alpha_composite(banner, pill_overlay)
        bdraw = ImageDraw.Draw(banner)
        bdraw.text(((bw - vw) // 2, 215), ver_txt, font=f_sub, fill=(232, 226, 255, 255))

        # Градиентная полоса-разделитель
        for x in range(28, bw - 28):
            frac = (x - 28) / max(1, bw - 56)
            rc = int(139 * (1 - frac) + 34 * frac)
            gc = int(92 * (1 - frac) + 211 * frac)
            bc = int(246 * (1 - frac) + 238 * frac)
            bdraw.point((x, 252), fill=(rc, gc, bc, 220))
            bdraw.point((x, 253), fill=(rc, gc, bc, 150))

        features = (
            ((56, 189, 248, 255), "Локальный ИИ без облака"),
            ((167, 139, 250, 255), "Живой 3D-аватар и голос"),
            ((52, 211, 153, 255), "Зрение ПК и Надзиратель"),
            ((244, 114, 182, 255), "Пульт для Android и веб"),
        )
        fy = 272
        cards_overlay = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        cdraw = ImageDraw.Draw(cards_overlay)
        for _dot_col, _feat_txt in features:
            cdraw.rounded_rectangle((14, fy, bw - 14, fy + 32), radius=9, fill=(20, 19, 46, 185), outline=(139, 92, 246, 105), width=1)
            fy += 38
        banner = Image.alpha_composite(banner, cards_overlay)
        bdraw = ImageDraw.Draw(banner)
        fy = 272
        for dot_col, feat_txt in features:
            bdraw.ellipse((24, fy + 11, 34, fy + 21), fill=dot_col)
            bdraw.text((42, fy + 9), feat_txt, font=f_item, fill=(235, 233, 252, 255))
            fy += 38

        foot_txt = "УМНЫЙ АССИСТЕНТ ДЛЯ ПК"
        fb = bdraw.textbbox((0, 0), foot_txt, font=f_foot)
        fw = fb[2] - fb[0]
        bdraw.text(((bw - fw) // 2, bh - 26), foot_txt, font=f_foot, fill=(148, 163, 184, 220))
        bdraw.rectangle((0, bh - 4, bw, bh), fill=(139, 92, 246, 255))
        banner.convert("RGB").save(banner_path, format="BMP")

        # --- Маленький верхний правый баннер (110x110 — чёткий 2x для 55x55)
        sw, sh = 110, 110
        small = Image.new("RGBA", (sw, sh), (12, 11, 26, 255))
        sglow = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
        sgdraw = ImageDraw.Draw(sglow)
        sgdraw.ellipse((10, 10, 100, 100), fill=(139, 92, 246, 120))
        sglow = sglow.filter(ImageFilter.GaussianBlur(14))
        small = Image.alpha_composite(small, sglow)
        if logo_src.is_file():
            try:
                logo_sm = Image.open(logo_src).convert("RGBA").resize((76, 76), Image.Resampling.LANCZOS)
                small.paste(logo_sm, ((sw - 76) // 2, (sh - 76) // 2), logo_sm)
            except Exception:
                pass
        sdraw = ImageDraw.Draw(small)
        sdraw.rounded_rectangle((2, 2, sw - 3, sh - 3), radius=18, outline=(139, 92, 246, 175), width=2)
        small.convert("RGB").save(small_path, format="BMP")
    except Exception:
        _write_solid_bmp(banner_path, 246, 459, (12, 10, 32), (34, 20, 74))
        _write_solid_bmp(small_path, 110, 110, (16, 14, 42), (76, 29, 149))

    return {
        "banner": banner_path,
        "small": small_path,
        "license_ru": lic_ru_path,
        "license_en": lic_en_path,
    }


def write_installer_script(version_str: str | None = None) -> Path:
    """Сгенерировать красочный многостраничный Inno Setup скрипт build/Noah_Setup.iss."""
    if not version_str:
        from noah import __version__ as version_str
    bdir = ROOT / "build"
    bdir.mkdir(parents=True, exist_ok=True)
    generate_installer_assets(build_dir=bdir, version_str=version_str)

    out = bdir / "Noah_Setup.iss"
    icon_line = "SetupIconFile=..\\Noah.ico\n" if (ROOT / "Noah.ico").is_file() else ""
    extra_files_lines: list[str] = []
    for fname in ("Noah.ico", "LICENSE", "THIRD_PARTY_NOTICES.md"):
        if (ROOT / fname).is_file():
            extra_files_lines.append(f'Source: "..\\{fname}"; DestDir: "{{app}}"; Flags: ignoreversion')
    if (ROOT / "LICENSES").is_dir():
        extra_files_lines.append('Source: "..\\LICENSES\\*"; DestDir: "{app}\\LICENSES"; Flags: ignoreversion recursesubdirs createallsubdirs')
    extra_files_block = ("\n".join(extra_files_lines) + "\n") if extra_files_lines else ""

    iss_tpl = r'''; Inno Setup script for Noah v__VERSION__
[Setup]
AppId={{8A9D5F24-6E41-4A1E-9C35-48E72A93D038}}
AppName=Ной — Локальный ИИ-ассистент
AppVerName=Ной (Noah AI) v__VERSION__
AppVersion=__VERSION__
AppPublisher=Noah Assistant
DefaultDirName={localappdata}\Noah
DefaultGroupName=Ной (Noah AI)
AllowNoIcons=yes
DisableWelcomePage=no
DisableDirPage=no
DisableProgramGroupPage=no
ShowLanguageDialog=yes
LicenseFile=LICENSE_DISCLAIMER_RU.txt
__ICON_LINE__UninstallDisplayIcon={app}\Noah.exe
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
OutputDir=..\dist
OutputBaseFilename=Noah-Setup-v__VERSION__
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
WizardResizable=yes
WizardImageFile=wizard_banner.bmp
WizardSmallImageFile=wizard_small.bmp
WizardImageStretch=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"; LicenseFile: "LICENSE_DISCLAIMER_RU.txt"
Name: "english"; MessagesFile: "compiler:Default.isl"; LicenseFile: "LICENSE_DISCLAIMER_EN.txt"

[CustomMessages]
russian.WelcomeHeadline=Добро пожаловать в Ной v__VERSION__!
russian.WelcomeBody=Ной — ваш персональный локальный ИИ-ассистент для Windows.%n%n• Общение, код, документы и голос работают прямо на вашем ПК.%n• Живой 3D-аватар (Сфера Ноя и 39 моделей), зрение экрана и Надзиратель.%n• Мобильный пульт управления для Android по Wi-Fi и VPS-релею.%n%nДалее вы сможете принять условия и отказ от ответственности, выбрать папку установки, диск для моделей ИИ и рекомендуемый профиль.
english.WelcomeHeadline=Welcome to Noah AI v__VERSION__!
english.WelcomeBody=Noah is your local-first personal AI assistant for Windows.%n%n• Chat, coding, documents, vision and voice run directly on your PC.%n• Live 3D Avatar, Guardian security shield and Android remote control.%n%nNext, please review the disclaimer, choose your install folder, AI models drive and recommended setup profile.
russian.ModelsDirTitle=Папка для моделей ИИ (GGUF, зрение и голос)
russian.ModelsDirSub=Укажите диск и каталог для хранения скачиваемых нейросетей (рекомендуется не менее 8–12 ГБ свободного места).
russian.ModelsDirText=По умолчанию модели сохраняются рядом с программой, но их можно вынести на другой быстрый диск (например, D:\Noah\models), чтобы не занимать системный раздел.
russian.ModelsDirLabel=Каталог хранения моделей:
english.ModelsDirTitle=AI Models Storage Folder
english.ModelsDirSub=Choose where downloaded GGUF, vision and speech models will be stored (8–12 GB free space recommended).
english.ModelsDirText=You may keep models inside the application directory or place them on another drive (e.g. D:\Noah\models).
english.ModelsDirLabel=Models folder:
russian.ProfileTitle=Режим и подбор моделей ИИ
russian.ProfileSub=Выберите, как Ной настроит нейросети при первом запуске.
russian.ProfileText=Этот профиль можно в любой момент изменить в Настройках программы.
russian.ProfRec=Умный автоподбор под ваш ПК (Рекомендуется) — Ной определит CPU/RAM/GPU и подберёт оптимальный комплект
russian.ProfLite=Лёгкий режим (ноутбуки / слабый ПК без GPU) — компактные быстрые модели до 2.6 ГБ
russian.ProfPerf=Максимальное качество (мощный ПК от 16 ГБ RAM и GPU) — расширенный контекст и старшие модели
russian.ProfManual=Ручной / только облачный режим — без автоматической загрузки локальных моделей при старте
english.ProfileTitle=AI Model Preset & Auto-Tuning
english.ProfileSub=Choose how Noah configures local AI models on first launch.
english.ProfileText=You can change this preset anytime in Settings.
english.ProfRec=Smart hardware auto-selection (Recommended)
english.ProfLite=Lightweight preset (laptops / CPU-only, compact models)
english.ProfPerf=High-quality preset (16+ GB RAM / dedicated GPU)
english.ProfManual=Manual / Cloud-only (skip automatic multi-GB model downloads)
russian.UxTitle=Рекомендуемые настройки удобства
russian.UxSub=Выберите функции, которые будут включены сразу после первого запуска.
russian.UxText=Рекомендуем оставить отмеченные пункты — они делают работу с Ноем максимально комфортной и безопасной.
russian.UxAvatar=Запускать с живым 3D-аватаром поверх окон
russian.UxRemote=Включить встроенный мобильный пульт (доступ со смартфона Android)
russian.UxGuard=Включить автоадаптацию белых списков Надзирателя (безопасная сеть)
english.UxTitle=Recommended Comfort & Safety Options
english.UxSub=Select features to enable right away on first launch.
english.UxText=Recommended defaults are pre-selected for the best experience.
english.UxAvatar=Show live 3D Avatar overlay on startup
english.UxRemote=Enable built-in Mobile Remote Server (Android companion)
english.UxGuard=Enable Guardian auto-adaptive network whitelist
russian.TaskDesktop=Создать ярлык на Рабочем столе
russian.TaskAutostart=Запускать Ной свёрнутым в трей при входе в Windows
russian.LaunchNoah=Запустить Ной сейчас
english.TaskDesktop=Create a desktop shortcut
english.TaskAutostart=Launch Noah minimized to tray on Windows startup
english.LaunchNoah=Launch Noah now

[Tasks]
Name: "desktopicon"; Description: "{cm:TaskDesktop}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "{cm:TaskAutostart}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\Noah\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
__EXTRA_FILES__
[Icons]
Name: "{group}\Ной (Noah AI)"; Filename: "{app}\Noah.exe"
Name: "{group}\Удалить Ной"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Ной (Noah AI)"; Filename: "{app}\Noah.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "NoahAI"; ValueData: """{app}\Noah.exe"" --hidden"; Flags: uninsdeletevalue; Tasks: autostart

[UninstallDelete]
Type: files; Name: "{app}\installer_prefs.json"
Type: files; Name: "{commonappdata}\Noah\installer_prefs.json"
Type: filesandordirs; Name: "{app}\data\boot"
Type: filesandordirs; Name: "{app}\logs"

[Run]
Filename: "{app}\Noah.exe"; Description: "{cm:LaunchNoah}"; Flags: nowait postinstall skipifsilent

[Code]
var
  ModelsDirPage: TInputDirWizardPage;
  ProfilePage: TInputOptionWizardPage;
  UxOptionsPage: TInputOptionWizardPage;
  LastDefaultModelsDir: String;

function JsonEscape(const S: String): String;
begin
  Result := S;
  StringChangeEx(Result, '\', '\\', True);
  StringChangeEx(Result, '"', '\"', True);
end;

function BoolToJson(const V: Boolean): String;
begin
  if V then
    Result := 'true'
  else
    Result := 'false';
end;

function SelectedProfileKey(): String;
begin
  case ProfilePage.SelectedValueIndex of
    1: Result := 'lite';
    2: Result := 'performance';
    3: Result := 'manual';
  else
    Result := 'recommended';
  end;
end;

function SelectedProfileLabel(): String;
begin
  case ProfilePage.SelectedValueIndex of
    1: Result := CustomMessage('ProfLite');
    2: Result := CustomMessage('ProfPerf');
    3: Result := CustomMessage('ProfManual');
  else
    Result := CustomMessage('ProfRec');
  end;
end;

procedure InitializeWizard();
begin
  WizardForm.WelcomeLabel1.Caption := CustomMessage('WelcomeHeadline');
  WizardForm.WelcomeLabel2.Caption := CustomMessage('WelcomeBody');
  WizardForm.LicenseAcceptedRadio.Checked := False;
  WizardForm.LicenseNotAcceptedRadio.Checked := True;

  ModelsDirPage := CreateInputDirPage(
    wpSelectDir,
    CustomMessage('ModelsDirTitle'),
    CustomMessage('ModelsDirSub'),
    CustomMessage('ModelsDirText'),
    False,
    ''
  );
  ModelsDirPage.Add(CustomMessage('ModelsDirLabel'));
  LastDefaultModelsDir := '';
  ModelsDirPage.Values[0] := '';

  ProfilePage := CreateInputOptionPage(
    ModelsDirPage.ID,
    CustomMessage('ProfileTitle'),
    CustomMessage('ProfileSub'),
    CustomMessage('ProfileText'),
    True,
    False
  );
  ProfilePage.Add(CustomMessage('ProfRec'));
  ProfilePage.Add(CustomMessage('ProfLite'));
  ProfilePage.Add(CustomMessage('ProfPerf'));
  ProfilePage.Add(CustomMessage('ProfManual'));
  ProfilePage.SelectedValueIndex := 0;

  UxOptionsPage := CreateInputOptionPage(
    ProfilePage.ID,
    CustomMessage('UxTitle'),
    CustomMessage('UxSub'),
    CustomMessage('UxText'),
    False,
    False
  );
  UxOptionsPage.Add(CustomMessage('UxAvatar'));
  UxOptionsPage.Add(CustomMessage('UxRemote'));
  UxOptionsPage.Add(CustomMessage('UxGuard'));
  UxOptionsPage.Values[0] := True;
  UxOptionsPage.Values[1] := True;
  UxOptionsPage.Values[2] := True;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  { Silent installs have no interaction: keep the same defaults without
    entering the optional custom wizard pages. Normal installs still show them. }
  Result := WizardSilent and ((PageID = ModelsDirPage.ID) or
    (PageID = ProfilePage.ID) or (PageID = UxOptionsPage.ID));
end;

procedure CurPageChanged(CurPageID: Integer);
var
  CurDef: String;
begin
  if CurPageID = ModelsDirPage.ID then
  begin
    CurDef := AddBackslash(WizardDirValue) + 'models';
    if (Trim(ModelsDirPage.Values[0]) = '') or (ModelsDirPage.Values[0] = LastDefaultModelsDir) then
      ModelsDirPage.Values[0] := CurDef;
    LastDefaultModelsDir := CurDef;
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
var
  S, ModelsDisp: String;
begin
  S := '';
  if MemoDirInfo <> '' then
    S := S + MemoDirInfo + NewLine + NewLine;
  ModelsDisp := Trim(ModelsDirPage.Values[0]);
  if ModelsDisp = '' then
    ModelsDisp := AddBackslash(WizardDirValue) + 'models';
  S := S + CustomMessage('ModelsDirLabel') + NewLine + Space + ModelsDisp + NewLine + NewLine;
  S := S + CustomMessage('ProfileTitle') + ':' + NewLine + Space + SelectedProfileLabel() + NewLine + NewLine;
  if MemoGroupInfo <> '' then
    S := S + MemoGroupInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then
    S := S + MemoTasksInfo + NewLine + NewLine;
  Result := S;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ModelsPath, JsonPayload, AppPrefsPath, CommonDir, CommonPrefsPath: String;
begin
  if CurStep = ssPostInstall then
  begin
    ModelsPath := Trim(ModelsDirPage.Values[0]);
    if ModelsPath = '' then
      ModelsPath := ExpandConstant('{app}\models');
    ForceDirectories(ModelsPath);

    JsonPayload :=
      '{' + #13#10 +
      '  "disclaimer_accepted": true,' + #13#10 +
      '  "disclaimer_version": "v__VERSION__",' + #13#10 +
      '  "models_dir": "' + JsonEscape(ModelsPath) + '",' + #13#10 +
      '  "setup_profile": "' + SelectedProfileKey() + '",' + #13#10 +
      '  "show_avatar": ' + BoolToJson(UxOptionsPage.Values[0]) + ',' + #13#10 +
      '  "remote_enabled": ' + BoolToJson(UxOptionsPage.Values[1]) + ',' + #13#10 +
      '  "auto_adapt_whitelist": ' + BoolToJson(UxOptionsPage.Values[2]) + #13#10 +
      '}' + #13#10;

    AppPrefsPath := ExpandConstant('{app}\installer_prefs.json');
    SaveStringToFile(AppPrefsPath, JsonPayload, False);

    CommonDir := ExpandConstant('{commonappdata}\Noah');
    if ForceDirectories(CommonDir) then
    begin
      CommonPrefsPath := CommonDir + '\installer_prefs.json';
      SaveStringToFile(CommonPrefsPath, JsonPayload, False);
    end;
  end;
end;
'''
    iss = (
        iss_tpl
        .replace("__VERSION__", version_str)
        .replace("__ICON_LINE__", icon_line)
        .replace("__EXTRA_FILES__", extra_files_block)
    )
    out.write_text(iss, encoding="utf-8-sig")
    return out


def _collect_all_noah_submodules() -> list[str]:
    """Собрать все подмодули noah.*, чтобы ни один динамический импорт не пропал в exe."""
    mods = ["noah"]
    pkg_dir = ROOT / "noah"
    if pkg_dir.is_dir():
        for mod_info in pkgutil.walk_packages([str(pkg_dir)], prefix="noah."):
            mods.append(mod_info.name)
    return sorted(set(mods))


_NATIVE_DLL_NAMES = ("noah_native_io.dll", "noah_native_index.dll", "noah_game_layer.dll", "noah_native_text.dll")


def _native_binary_arguments(native_dir: Path) -> list[str]:
    """Accept only the explicitly requested build's four native DLLs."""
    from scripts.pack_windows_release import _linked

    if not native_dir.is_dir() or _linked(native_dir):
        raise ValueError("Native DLL directory is missing or linked.")
    args = []
    for name in _NATIVE_DLL_NAMES:
        file = native_dir / name
        if _linked(file) or not file.is_file() or not file.stat().st_size:
            raise ValueError(f"Missing, empty or linked native DLL: {name}")
        args.extend(("--add-binary", f"{file.resolve()}{os.pathsep}native/build"))
    return args


def prepare_build_inputs(console: bool = False, native_dir: Path | None = None) -> tuple[list[str], Path, Path]:
    """Подготовить артефакты и собрать команду PyInstaller (без запуска сборки)."""
    from noah import __version__ as _v

    launcher = ROOT / "run_noah.py"
    ver_file = ROOT / "build" / "noah_version.txt"
    ver_file.parent.mkdir(parents=True, exist_ok=True)
    ver_text = _render_vs_version_info(_v)
    ast.parse(ver_text)
    ver_file.write_text(ver_text, encoding="utf-8")

    cfg_default = _write_sanitized_default_config(ROOT / "build" / "config.default.json")

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onedir", "--name", "Noah",
        "--noconfirm", "--clean",
        "--exclude-module", "av",
        "--version-file", str(ver_file),
    ]
    cmd.append("--console" if console else "--windowed")

    ico = ROOT / "Noah.ico"
    if ico.is_file():
        cmd += ["--icon", str(ico)]

    explicit_hidden = (
        "noah",
        "noah.actions",
        "noah.brains",
        "noah.mind",
        "noah.mind.memory",
        "noah.mind.evolution",
        "noah.selfdev_evolution_core",
        "noah.selfdev_evolution_protocol",
        "noah.selfdev_evolution_worker",
        "noah.mind.modules",
        "noah.mind.finetune",
        "noah.mind.knowledge",
        "noah.context_manager",
        "noah.user_isolation",
        "noah.speaches_client",
        "noah.ui",
        "noah.actions.voice_studio",
        "noah.remote",
        "noah.remote.relay_client",
        "noah.remote.telegram_bridge",
        "noah.remote.sync",
        "noah.agents",
        "noah.code_action",
        "noah.ipw",
        "noah.mcp_bridge",
        "noah.gateway",
        "noah.personas",
        "noah.game_bridge",
        "noah.voice_director",
        "noah.skill_forge",
        "noah.cli_hands",
        "noah.gui_agent",
        "noah.model_optimizer",
        "noah.exo_cluster",
        "noah.payments",
        "noah.ipc",
        "noah.i18n",
        "noah.i18n.strings",
        "noah.supervisor_worker",
        "noah.support",
        "noah.voice",
        "noah.voice_engine",
        "noah.wake",
        "noah.g2p_ru",
        "noah._blue_shim",
        "noah.stt_gigaam",
        "noah.accents",
        "noah.voice_human",
        "noah.actions.studio",
        "noah.actions.appgen",
        "noah.actions.archmap",
        "noah.actions.cleanup",
        "noah.actions.email_imap",
        "noah.actions.gmail",
        "noah.actions.n8n",
        "noah.actions.job_search",
        "noah.actions.system",
        "noah.actions.system_os",
        "noah.actions.files",
        "noah.actions.vision",
        "noah.actions.office",
        "noah.actions.sandbox",
        "noah.actions.browser_use",
        "noah.actions.security_audit",
        "noah.actions.code_review",
        "noah.actions.brain",
        "noah.actions.game_saves",
        "noah.actions.helix",
        "noah.helix",
        "noah.ui.avatar",
        "noah.ui.avatar_lib",
        "faster_whisper",
        "ctranslate2",
        "tokenizers",
        "numpy",
        "requests",
        "PIL",
        "docx",
        "openpyxl",
        "pptx",
        "pypdf",
        "fpdf",
        "PySide6.QtSvg",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebChannel",
        "websockets",
        "sounddevice",
        "onnxruntime",
        "ruaccent",
    )
    all_hidden = list(dict.fromkeys(list(explicit_hidden) + _collect_all_noah_submodules()))
    for hidden in all_hidden:
        cmd += ["--hidden-import", hidden]

    # Сохраняем структуру каталогов внутри _MEIPASS (docs/skills -> docs/skills и т.п.)
    for res in ("docs/skills", "docs/assets", "noah/templates", "noah/ui/web3d", "assets", "LICENSES"):
        p = ROOT / res
        if p.exists():
            cmd += ["--add-data", f"{res}{os.pathsep}{res}"]
    for root_file in ("VERSION.txt", "Noah.ico", "Noah.png", "LICENSE", "THIRD_PARTY_NOTICES.md"):
        p = ROOT / root_file
        if p.is_file():
            cmd += ["--add-data", f"{root_file}{os.pathsep}."]
    cmd += ["--add-data", f"{cfg_default}{os.pathsep}."]

    # Бинарники llama.cpp, квантователь и опциональный qwentts-cli в _MEIPASS/bin/ (если собраны рядом)
    for bname in ("llama-server.exe", "llama-server", "llama-quantize.exe", "llama-quantize", "qwentts-cli.exe", "qwentts-cli"):
        bpath = ROOT / "bin" / bname
        if bpath.is_file():
            cmd += ["--add-data", f"bin/{bname}{os.pathsep}bin"]

    if native_dir is not None:
        cmd.extend(_native_binary_arguments(native_dir))
    cmd.append(str(launcher))
    return cmd, ver_file, cfg_default


def find_iscc() -> Path | None:
    """Найти компилятор Inno Setup (ISCC.exe)."""
    env_p = str(os.environ.get("NOAH_ISCC_PATH") or "").strip()
    if env_p and Path(env_p).is_file():
        return Path(env_p)
    which_p = shutil.which("iscc") or shutil.which("ISCC")
    if which_p:
        return Path(which_p)
    for cand in (
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files (x86)\Inno Setup 5\ISCC.exe"),
    ):
        if cand.is_file():
            return cand
    return None


def _excluded_media_files(bundle: Path) -> list[Path]:
    from scripts.pack_windows_release import _linked, is_excluded_media_member

    if _linked(bundle):
        raise ValueError("linked build output directory")
    result = []
    for path in bundle.rglob('*'):
        if _linked(path):
            raise ValueError("linked file or directory in build output")
        if path.is_file() and is_excluded_media_member(path.relative_to(bundle).as_posix()):
            result.append(path)
    return result


def _strip_excluded_media(bundle: Path) -> int:
    files = _excluded_media_files(bundle)
    for path in files:
        path.unlink()
    return len(files)


def compile_installer(iss_path: Path | None = None, *, require: bool = False) -> tuple[bool, str, Path | None]:
    """Скомпилировать build/Noah_Setup.iss в настоящий Noah-Setup-v<версия>.exe."""
    from noah import __version__ as _v

    iss = Path(iss_path) if iss_path else write_installer_script(_v)
    if not iss.is_file():
        return False, f"Inno Setup скрипт не найден: {iss}", None

    exe_payload = ROOT / "dist" / "Noah" / "Noah.exe"
    if not exe_payload.is_file():
        return False, f"Внутренний файл Noah.exe не найден для упаковки в инсталлятор: {exe_payload}", None

    try:
        if _excluded_media_files(exe_payload.parent):
            return False, "В загрузочном каталоге остались исключённые медиабиблиотеки; пересоберите Noah.exe.", None
    except (OSError, ValueError):
        return False, "Невозможно проверить состав загрузочного каталога Windows.", None

    iscc = find_iscc()
    if iscc is None:
        msg = "ISCC.exe (Inno Setup 6) не найден — установщик не скомпилирован (оставлен build/Noah_Setup.iss)."
        return (False if require else True), msg, None

    proc = subprocess.run(
        [str(iscc), str(iss)],
        cwd=str(iss.parent),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=1800,
    )
    if proc.returncode != 0:
        combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()
        return False, "Ошибка компиляции Inno Setup:\n" + "\n".join(combined[-40:]), None

    setup_exe = ROOT / "dist" / f"Noah-Setup-v{_v}.exe"
    if not setup_exe.is_file() or setup_exe.stat().st_size < 1_000_000:
        return False, f"Инсталлятор не создан или повреждён: {setup_exe}", None

    size_mb = setup_exe.stat().st_size / (1024 * 1024)
    return True, f"Установщик готов: {setup_exe} ({size_mb:.1f} МБ)", setup_exe


def build(console: bool = False, dry_run: bool = False, require_installer: bool = False,
          native_dir: Path | None = None) -> tuple[bool, str]:
    """Сборка внутреннего exe и (при наличии Inno Setup) установочного инсталлятора."""
    launcher = ROOT / "run_noah.py"
    if not launcher.is_file():
        return False, f"Сборка: лаунчер не найден — {launcher}"

    try:
        cmd, ver_file, cfg_default = prepare_build_inputs(console=console, native_dir=native_dir)
    except ValueError as exc:
        return False, f"Сборка: {exc}"
    iss_path = write_installer_script()

    if dry_run:
        return True, (
            "Dry-run сборки готов:\n"
            f"• VSVersionInfo: {ver_file}\n"
            f"• Чистый config.default.json: {cfg_default}\n"
            f"• Inno Setup скрипт: {iss_path}\n"
            f"• Баннеры и лицензия: {ROOT / 'build'}\n"
            f"• Команда: {' '.join(cmd)}"
        )

    problems = _check_env()
    if problems:
        return False, "Сборка недоступна:\n" + "\n".join(f"• {p}" for p in problems)

    proc = subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=3600,
    )
    if proc.returncode != 0:
        combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()
        return False, ("Сборка завершилась с ошибкой:\n" + "\n".join(combined[-40:]))

    exe = ROOT / "dist" / "Noah" / ("Noah.exe" if os.name == "nt" else "Noah")
    runtime_note = ""
    try:
        from noah.runtime_check import build_manifest, runtime_dir
        if runtime_dir().is_dir():
            mpath = build_manifest(force=True)
            runtime_note = f"Манифест runtime: {mpath}"
        else:
            runtime_note = "Манифест runtime: папка runtime/ отсутствует (для сборки onedir не требуется)"
    except Exception as exc:
        runtime_note = f"Манифест runtime не построен: {exc}"

    exe_bytes = exe.stat().st_size if exe.exists() else 0
    bundle_dir = exe.parent
    # PyInstaller hooks can collect native libraries even when the owning
    # Python module is excluded. Strip only the distribution's denylisted files
    # from this freshly generated output before either installer or ZIP sees it.
    try:
        excluded_media_count = _strip_excluded_media(bundle_dir)
    except (OSError, ValueError):
        return False, "Сборка остановлена: не удалось исключить медиабиблиотеки из каталога Windows."
    bundle_bytes = (
        sum(p.stat().st_size for p in bundle_dir.rglob("*") if p.is_file())
        if bundle_dir.is_dir()
        else exe_bytes
    )
    size_mb = bundle_bytes / (1024 * 1024)
    integrity = "✅"
    ok_build = True
    if not exe.exists():
        integrity = "❌ exe не создан"
        ok_build = False
    elif exe_bytes < 100_000 or size_mb < 1:
        integrity = "❌ сборка слишком мала (возможно, повреждена)"
        ok_build = False
    try:
        if exe.exists() and exe.stat().st_size > 0:
            exe.read_bytes()[0:1]
    except OSError as _e:
        integrity = f"❌ exe не читается: {_e}"
        ok_build = False
    try:
        from noah import __version__ as _v
        version_note = f"Версия: v{_v}"
    except Exception:
        version_note = "Версия: не определена"

    inst_ok, inst_msg, _setup_path = compile_installer(iss_path, require=require_installer)
    if not inst_ok:
        ok_build = False

    report = (
        f"Сборка готова: {exe} ({size_mb:.1f} МБ).\n"
        f"{version_note} · целостность: {integrity}\n"
        f"{runtime_note}\n"
        f"Исключено файлов медиабиблиотек: {excluded_media_count}.\n"
        f"Инсталлятор Inno Setup: {iss_path}\n"
        f"{inst_msg}\n"
        f"Запуск: Noah-Setup-v...exe (установка) или python run_noah.py в исходниках."
    )
    return ok_build, report


def main() -> int:
    ap = argparse.ArgumentParser(description="Сборка установщика Ной и одного exe")
    ap.add_argument("--console", action="store_true",
                    help="собрать с консольным окном (для диагностики)")
    ap.add_argument("--dry-run", action="store_true",
                    help="подготовить конфиг, VSVersionInfo, баннеры и Inno Setup скрипт без запуска PyInstaller")
    ap.add_argument("--installer", action="store_true",
                    help="только сгенерировать Inno Setup скрипт build/Noah_Setup.iss и ассеты")
    ap.add_argument("--compile-installer", action="store_true",
                    help="скомпилировать build/Noah_Setup.iss в dist/Noah-Setup-*.exe")
    ap.add_argument("--require-installer", action="store_true",
                    help="требовать успешную компиляцию инсталлятора (для релизного CI)")
    ap.add_argument("--native-dir", type=Path, help="bundle the four DLLs from an explicit native Release build")
    ap.add_argument("--clean", action="store_true",
                    help="очистить build/, dist/ и *.spec")
    args = ap.parse_args()

    if args.clean:
        n = _clean_artifacts()
        print(f"Очищено объектов сборки: {n}")
        return 0

    if args.installer:
        iss = write_installer_script()
        print(f"Инсталлятор Inno Setup записан: {iss}")
        return 0

    if args.compile_installer:
        ok, msg, _ = compile_installer(require=True)
        print(msg)
        return 0 if ok else 1

    ok, report = build(
        console=args.console,
        dry_run=args.dry_run,
        require_installer=args.require_installer,
        native_dir=args.native_dir,
    )
    print(report)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
