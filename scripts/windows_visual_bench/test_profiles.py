"""Fixed test commands exposed by the temporary Windows visual-QA bridge.

No caller-supplied shell, path, pytest selector, or environment variable is
accepted. The Windows agent asks for local approval before each profile runs.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import sys
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True)
class TestProfile:
    key: str
    label: str
    description: str
    argv: tuple[str, ...]
    timeout_seconds: int
    full_check: bool = False


TEST_PROFILES: Mapping[str, TestProfile] = MappingProxyType({
    "supervisor_ipc": TestProfile(
        key="supervisor_ipc",
        label="IPC Надзирателя",
        description="Контракт IPC, подпись/replay, совместимость и связанные тесты Надзирателя.",
        argv=(
            "-m", "pytest",
            "tests/test_supervisor_ipc_contract.py",
            "tests/test_stage2_hardening.py::test_21_guard_role_and_ipc_worker",
            "tests/test_stage2_hardening.py::test_21_install_service_and_action",
            "tests/test_supervisor.py",
            "tests/test_supervisor_whitelist.py",
            "-q", "--tb=short",
        ),
        timeout_seconds=300,
    ),
    "wake_native": TestProfile(
        key="wake_native",
        label="Native Core и wake PCM",
        description="Декодирование PCM16LE/RMS и регрессии Native Core/wake-listener.",
        argv=(
            "-m", "pytest",
            "tests/test_wake_pcm16_decode.py",
            "tests/test_block7_native_core_and_e2e.py",
            "-q", "--tb=short",
        ),
        timeout_seconds=360,
    ),
    "full_pytest": TestProfile(
        key="full_pytest",
        label="Полный pytest",
        description="Полный tests/ без пользовательских данных; дочерний процесс получает очищенное окружение.",
        argv=("-m", "pytest", "tests", "-q", "--tb=short"),
        timeout_seconds=900,
    ),
    "full_check": TestProfile(
        key="full_check",
        label="Аппаратная проверка + lint + pytest",
        description=(
            "scripts/ci_runner.py: аппаратные/UI-проверки, pyflakes и весь pytest. "
            "Загрузка моделей, запуск llama-server и изменение системной громкости отключены."
        ),
        argv=("scripts/ci_runner.py",),
        timeout_seconds=1800,
        full_check=True,
    ),
})


def get_test_profile(profile: object) -> TestProfile | None:
    """Return a known profile only for an exact string key."""
    if not isinstance(profile, str):
        return None
    return TEST_PROFILES.get(profile)


def build_test_command(profile: object, python_executable: str) -> list[str] | None:
    """Build an argv vector without shell parsing or caller-controlled pieces."""
    spec = get_test_profile(profile)
    if spec is None or not isinstance(python_executable, str) or not python_executable:
        return None
    return [python_executable, *spec.argv]


def build_test_environment(
    profile: object,
    *,
    base_env: Mapping[str, str],
    repo_root: Path,
    run_root: Path,
    artifacts_dir: Path,
) -> dict[str, str] | None:
    """Create an allowlisted child environment and isolate Noah's writable data.

    In particular, API keys, access tokens, proxy credentials, CI secrets,
    PYTHONHOME, and caller-controlled test selectors are not inherited.
    """
    spec = get_test_profile(profile)
    if spec is None:
        return None

    root = Path(repo_root).resolve()
    run_dir = Path(run_root).resolve()
    artifact_dir = Path(artifacts_dir).resolve()
    isolated_home = run_dir / "home"
    isolated_data = run_dir / "noah-data"
    isolated_temp = run_dir / "tmp"
    cache_dir = run_dir / "cache"
    for directory in (isolated_home, isolated_data, isolated_temp, cache_dir, artifact_dir):
        directory.mkdir(parents=True, exist_ok=True)

    keep = {
        "PATH", "SYSTEMROOT", "WINDIR", "PATHEXT", "COMSPEC",
        "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER",
        "PROCESSOR_LEVEL", "PROCESSOR_REVISION", "LANG", "LC_ALL", "LC_CTYPE",
    }
    env = {key: str(base_env[key]) for key in keep if base_env.get(key)}
    python_dir = str(Path(os.path.abspath(sys.executable)).parent)
    current_path = env.get("PATH", "")
    path_parts = [python_dir, str(root)]
    if current_path:
        path_parts.append(current_path)
    env["PATH"] = os.pathsep.join(path_parts)
    env.update({
        "HOME": str(isolated_home),
        "NOAH_DATA_DIR": str(isolated_data),
        "NOAH_CI_CACHE": str(run_dir / "cache"),
        "PYTHONPATH": str(root),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
        "PYTHONFAULTHANDLER": "1",
        "PYTHONNOUSERSITE": "1",
        "TEMP": str(isolated_temp),
        "TMP": str(isolated_temp),
        "VERIFY_ARTIFACTS_DIR": str(artifact_dir),
    })

    if os.name == "nt":
        env.update({
            "USERPROFILE": str(isolated_home),
            "APPDATA": str(isolated_home / "AppData" / "Roaming"),
            "LOCALAPPDATA": str(isolated_home / "AppData" / "Local"),
            "HOMEDRIVE": Path(isolated_home).drive or "C:",
            "HOMEPATH": str(isolated_home)[len(Path(isolated_home).drive):] or "\\",
        })
        for key in ("APPDATA", "LOCALAPPDATA"):
            Path(env[key]).mkdir(parents=True, exist_ok=True)

    if spec.full_check:
        env.update({
            "SWARM_PASS": "none",
            "VERIFY_RUN_HARDWARE": "1",
            "VERIFY_RUN_PYTEST": "1",
            "VERIFY_SETUP_PRISMML": "0",
            "VERIFY_DOWNLOAD_BONSAI": "0",
            "VERIFY_DOWNLOAD_TEST_MODEL": "0",
            "VERIFY_RUN_SERVER_TEST": "0",
            "VERIFY_VOLUME_STEP_PROBE": "0",
        })
    else:
        env["VERIFY_RUN_HARDWARE"] = "0"
        env["VERIFY_RUN_PYTEST"] = "1"
    return env
