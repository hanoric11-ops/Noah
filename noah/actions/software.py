"""Curated Windows software commands. Search never installs anything."""
from dataclasses import dataclass
from pathlib import Path
import os
import re
import subprocess

from .registry import Action, register, runtime_authorized


@dataclass(frozen=True)
class Package:
    name: str
    id: str
    publisher: str
    purpose: str
    aliases: tuple[str, ...]
    strengths: str
    limitation: str


_PACKAGES = (
    Package('7-Zip', '7zip.7zip', 'Igor Pavlov', 'архиватор', ('7zip', 'winrar', 'архиватор', 'archive'),
            'создание архивов 7z и ZIP', 'не создаёт архивы RAR'),
    Package('GIMP', 'GIMP.GIMP.3', 'The GIMP Team', 'растровый редактор',
            ('photoshop', 'фотошоп', 'фоторедактор', 'photo editor', 'графический редактор'),
            'ретушь, слои, обработка фотографий', 'не обещает полной совместимости с проектами Photoshop'),
    Package('Krita', 'KDE.Krita', 'KDE', 'рисование и иллюстрация',
            ('photoshop', 'фотошоп', 'рисование', 'иллюстрация', 'digital painting', 'графический редактор'),
            'цифровая живопись, кисти, работа с планшетом', 'не заменяет специализированный редактор фотографий'),
    Package('VLC', 'VideoLAN.VLC', 'VideoLAN', 'медиаплеер', ('vlc', 'медиаплеер', 'видеоплеер', 'media player'),
            'воспроизведение локального видео и аудио', 'не предназначен для видеомонтажа'),
)


def _match(query: str, *, alternatives: bool) -> list[Package]:
    key = query.strip().casefold().replace('ё', 'е')
    keys = {key} | {part.strip() for part in re.split(r'[,;]|\s+(?:и|или|and|or|vs\.?)\s+', key)}
    return [p for p in _PACKAGES if keys.intersection({p.name.casefold(), p.id.casefold()})
            or (alternatives and keys.intersection(p.aliases))]


def _winget() -> Path | None:
    if os.name != 'nt' or not os.environ.get('LOCALAPPDATA'):
        return None
    path = Path(os.environ['LOCALAPPDATA']) / 'Microsoft' / 'WindowsApps' / 'winget.exe'
    return path if path.is_file() else None


def _invoke(exe: Path, verb: str, package: Package, timeout: int) -> int:
    argv = [str(exe), verb, '--id', package.id, '--exact', '--source', 'winget',
            '--disable-interactivity']
    if verb == 'install':
        argv += ['--scope', 'user', '--silent', '--accept-source-agreements']
    return subprocess.run(argv, timeout=timeout, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, check=False, shell=False).returncode


def find_software(query: str) -> str:
    """Search this small offline catalog by name, ID, or known alternative."""
    rows = _match(query, alternatives=True)
    if not rows:
        return 'В локальном каталоге нет совпадений. Ничего не скачано и не установлено.'
    lines = [f'{p.name} ({p.id}), {p.publisher} — {p.purpose}. '
             f'Подходит для: {p.strengths}. Ограничение: {p.limitation}.' for p in rows]
    if len(rows) > 1:
        lines.append('Для установки выберите один точный ID; автоматически ничего не выбрано.')
    return '\n'.join(lines)


def install_software(package_id: str) -> str:
    package = next((p for p in _PACKAGES if p.id == package_id), None)
    if package is None:
        return 'Выберите точный ID из локального каталога. Ничего не установлено.'
    if not runtime_authorized("install_software"):
        return 'Установка не запущена: требуется отдельное подтверждение пользователя.'
    exe = _winget()
    if exe is None:
        return 'WinGet недоступен. Ной не будет скачивать установщик из другого источника.'
    try:
        existing = _invoke(exe, 'list', package, 25)
        if existing == 0:
            return f'{package.name} уже обнаружен WinGet; установка не запускалась.'
        # WinGet APPINSTALLER_CLI_ERROR_NO_APPLICATIONS_FOUND (signed or unsigned).
        if existing & 0xffffffff != 0x8a150014:
            return f'Не удалось проверить наличие {package.name} (код {existing}); установка не запускалась.'
        code = _invoke(exe, 'install', package, 180)
        if code != 0:
            return f'WinGet не завершил установку {package.name} (код {code}).'
        if _invoke(exe, 'list', package, 25) != 0:
            return f'WinGet завершился успешно, но наличие {package.name} не подтверждено.'
        return f'{package.name} установлен и обнаружен WinGet. Автозапуск не выполнялся.'
    except (OSError, subprocess.TimeoutExpired):
        return 'Не удалось завершить проверку WinGet. Проверьте наличие программы перед повтором.'


def _details(args: dict) -> list[str]:
    package = next((p for p in _PACKAGES if p.id == args.get('package_id')), None)
    if package is None:
        return ['Неизвестный ID; установка не будет запущена.']
    return [f'{package.name} ({package.id}) — {package.publisher}',
            'Источник: WinGet Community Repository. Запрос установки для текущего пользователя.',
            'WinGet может скачать установщик; Ной не запускает установленную программу.']


register(Action(name='find_software', description='Найти и сравнить программы по имени, назначению или известному аналогу в небольшом локальном каталоге. Ничего не устанавливает.',
                parameters={'type': 'object', 'properties': {'query': {'type': 'string'}}, 'required': ['query']},
                risk='safe', func=find_software))
register(Action(name='install_software', description='Установить выбранную программу по точному ID из find_software через WinGet. Требует подтверждения.',
                parameters={'type': 'object', 'properties': {'package_id': {'type': 'string', 'enum': [p.id for p in _PACKAGES]}},
                            'required': ['package_id']}, risk='confirm', func=install_software, details_fn=_details,
                risk_policy=lambda _args, _cfg: 'confirm', policy_locked=True,
                enforce_authorization=True, rememberable=False))


# Only these fixed paths are supported; no PATH, shortcuts, shell, or file arguments.
_LAUNCH_PATHS = {
    '7zip.7zip': ('7-Zip', '7zFM.exe'),
    'GIMP.GIMP.3': ('GIMP 3', 'bin', 'gimp-3.0.exe'),
    'KDE.Krita': ('Krita (x64)', 'bin', 'krita.exe'),
    'VideoLAN.VLC': ('VideoLAN', 'VLC', 'vlc.exe'),
}


def _package(package_id: str) -> Package | None:
    return next((p for p in _PACKAGES if p.id == package_id), None)


def _inventory(package: Package) -> str:
    exe = _winget()
    if exe is None:
        return 'unavailable'
    try:
        code = _invoke(exe, 'list', package, 25)
    except (OSError, subprocess.TimeoutExpired):
        return 'unavailable'
    if code == 0:
        return 'present'
    if code & 0xffffffff == 0x8a150014:
        return 'absent'
    return 'unavailable'


def check_software(package_id: str) -> str:
    package = _package(package_id)
    if package is None:
        return 'Выберите точный ID из локального каталога.'
    state = _inventory(package)
    return {'present': f'{package.name} обнаружен в инвентаре WinGet.',
            'absent': f'{package.name} не найден в инвентаре WinGet.',
            'unavailable': f'Не удалось проверить наличие {package.name} через WinGet.'}[state]


def _launch_target(package: Package) -> Path | None:
    if os.name != 'nt':
        return None
    for key in ('ProgramW6432', 'ProgramFiles', 'ProgramFiles(x86)'):
        raw = os.environ.get(key)
        if not raw:
            continue
        root = Path(raw)
        if not root.is_absolute() or root.drive.startswith('\\'):
            continue
        candidate = root.joinpath(*_LAUNCH_PATHS[package.id])
        try:
            # Refuse any path that resolves elsewhere (including junctions).
            if candidate.resolve(strict=True) == candidate and candidate.is_file():
                return candidate
        except (OSError, RuntimeError):
            continue
    return None


def open_software(package_id: str) -> str:
    package = _package(package_id)
    if package is None:
        return 'Выберите точный ID из локального каталога.'
    if not runtime_authorized('open_software'):
        return 'Запуск не выполнен: требуется отдельное подтверждение пользователя.'
    if _inventory(package) != 'present':
        return f'Наличие {package.name} не подтверждено WinGet. Ничего не запущено.'
    target = _launch_target(package)
    if target is None:
        return f'{package.name} обнаружен WinGet, но исполняемый файл не найден по поддерживаемому пути. Ничего не запущено.'
    try:
        subprocess.Popen([str(target)], cwd=str(target.parent), shell=False,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return f'Не удалось запустить {package.name}.'
    return f'Процесс {package.name} запущен; открытие окна не проверялось.'


def _open_details(args: dict) -> list[str]:
    package = _package(args.get('package_id', ''))
    if package is None:
        return ['Неизвестный ID; ничего не будет запущено.']
    return [f'{package.name} ({package.id}) — отдельный запуск без аргументов.',
            'Только после проверки WinGet и только из известного пути в Program Files.',
            'Ничего не устанавливается и не скачивается этим действием.']


_PACKAGE_SCHEMA = {'type': 'object', 'properties': {'package_id': {
    'type': 'string', 'enum': [p.id for p in _PACKAGES]}}, 'required': ['package_id']}
register(Action(name='check_software', description='Проверить наличие выбранной программы в инвентаре WinGet по точному ID.',
                parameters=_PACKAGE_SCHEMA, risk='safe', func=check_software))
register(Action(name='open_software', description='Открыть явно запрошенную программу из каталога; не устанавливает.',
                parameters=_PACKAGE_SCHEMA, risk='confirm', func=open_software, details_fn=_open_details,
                risk_policy=lambda _args, _cfg: 'confirm', policy_locked=True,
                enforce_authorization=True, rememberable=False))
