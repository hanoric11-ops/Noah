"""Opt-in, read-only adapter for the pinned llmfit CLI protocol."""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from threading import Thread

SUPPORTED_VERSION = '1.1.26'
_MAX_OUTPUT = 256 * 1024
_LIMIT = 10
_TIMEOUT = 8


@dataclass(frozen=True)
class Recommendation:
    catalog_name: str
    quantization: str
    context: int
    memory_gb: float
    fit: str
    score: float
    ollama_name: str | None = None
    estimated_tps: float | None = None


# Preserve OS paths used for discovery and GPU utilities, not credentials,
# proxies, remote provider overrides, or dynamic library injection settings.
_OS_ENV = frozenset({
    'PATH', 'SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'PROGRAMFILES', 'PROGRAMFILES(X86)',
    'PROGRAMW6432', 'PROGRAMDATA', 'LOCALAPPDATA', 'APPDATA', 'USERPROFILE',
    'HOME', 'TEMP', 'TMP', 'TMPDIR', 'LANG', 'LC_ALL',
})


def _child_environment() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key.upper() in _OS_ENV}


def _run(executable: Path, *args: str) -> bytes:
    # Drain a fixed maximum, without a shell or an unbounded stderr buffer.
    with subprocess.Popen([str(executable), *args], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
                          env=_child_environment(), cwd=executable.parent) as proc:
        output = bytearray()

        def read() -> None:
            try:
                while len(output) <= _MAX_OUTPUT:
                    chunk = proc.stdout.read(min(8192, _MAX_OUTPUT + 1 - len(output)))
                    if not chunk:
                        break
                    output.extend(chunk)
            except OSError:
                pass

        reader = Thread(target=read, daemon=True)
        reader.start()
        reader.join(_TIMEOUT)
        if reader.is_alive() or len(output) > _MAX_OUTPUT:
            proc.kill()
            raise ValueError('llmfit output limit or timeout')
        try:
            if proc.wait(timeout=1):
                raise ValueError('llmfit command failed')
        except subprocess.TimeoutExpired:
            proc.kill()
            raise
        return bytes(output)


def _number(value: object, low: float, high: float) -> float:
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
        raise ValueError('invalid llmfit estimate')
    return float(value)


def _parse(output: bytes) -> tuple[Recommendation, ...]:
    result = json.loads(output)
    if not isinstance(result, dict) or 'error' in result or not isinstance(result.get('system'), dict):
        raise ValueError('invalid llmfit response')
    _number(result['system'].get('ram_gb'), 0.001, 1_000_000)
    rows = result.get('models')
    if not isinstance(rows, list) or len(rows) > _LIMIT:
        raise ValueError('invalid llmfit model list')
    recommendations = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('invalid llmfit model')
        name, quant = row.get('name'), row.get('best_quant')
        context, fit = row.get('effective_context_length'), row.get('fit_level')
        if (not all(isinstance(x, str) and 0 < len(x.strip()) <= 256 for x in (name, quant))
                or type(context) is not int or context <= 0
                or row.get('runtime') != 'llamacpp' or fit not in ('good', 'perfect')):
            raise ValueError('invalid llmfit recommendation')
        ollama = row.get('ollama_name')
        if ollama is not None and (not isinstance(ollama, str) or not 0 < len(ollama.strip()) <= 256):
            raise ValueError('invalid llmfit Ollama tag')
        speed = row.get("estimated_tps")
        try:
            speed = _number(speed, 0, 100000) if speed is not None else None
        except ValueError:
            speed = None
        recommendations.append(Recommendation(name, quant, context,
                                               _number(row.get('memory_required_gb'), 0.001, 1_000_000),
                                               fit, _number(row.get('score'), 0, 100), ollama, speed))
    return tuple(recommendations)


def discover_executable() -> Path | None:
    """Locate an existing installation without running or downloading it."""
    name = 'llmfit.exe' if os.name == 'nt' else 'llmfit'
    app = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]
    candidates = [app / 'tools' / name, app / name]
    # Search explicit absolute PATH entries; do not search the working directory implicitly.
    candidates.extend(Path(entry) / name for entry in os.get_exec_path() if Path(entry).is_absolute())
    for candidate in candidates:
        try:
            if candidate.is_file() and (os.name == 'nt' or os.access(candidate, os.X_OK)):
                return candidate.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
    return None


def recommend(executable: str | Path | None) -> tuple[Recommendation, ...] | None:
    """None means unavailable; an empty tuple means no qualifying recommendations.

    Only run a caller-approved absolute path; never discover or install tools.
    Catalog names are not installed engine IDs and must never select a model directly.
    """
    if not executable:
        return None
    try:
        path = Path(executable)
        if (not path.is_absolute() or not path.is_file()
                or (os.name == 'nt' and path.suffix.lower() != '.exe')):
            return None
        if _run(path, '--version').strip() != f'llmfit {SUPPORTED_VERSION}'.encode():
            return None
        return _parse(_run(path, '--no-dashboard', '--json', '--codes', 'recommend',
                           '-n', str(_LIMIT), '--runtime', 'llamacpp', '--min-fit', 'good'))
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        return None


@dataclass(frozen=True)
class InstalledRecommendation:
    model_id: str
    estimate: Recommendation


def match_installed(engine: str, recommendations: Iterable[Recommendation],
                    installed_ids: Iterable[str]) -> tuple[InstalledRecommendation, ...]:
    """Match exact engine IDs only, omitting conflicting estimates for one ID.

    This is presentation data. An ID match does not verify quantization or
    successful inference with the installed model and cannot authorize a switch.
    """
    if engine not in ('ollama', 'llamacpp'):
        return ()
    installed = {model_id for model_id in installed_ids if model_id not in ('', 'auto', 'noah-local')}
    matches: dict[str, Recommendation] = {}
    conflicts: set[str] = set()
    for estimate in recommendations:
        model_id = estimate.ollama_name if engine == 'ollama' else estimate.catalog_name
        if model_id is None or model_id not in installed:
            continue
        if model_id in matches and matches[model_id] != estimate:
            conflicts.add(model_id)
        matches.setdefault(model_id, estimate)
    return tuple(InstalledRecommendation(model_id, estimate) for model_id, estimate in matches.items()
                 if model_id not in conflicts)


@dataclass(frozen=True)
class RecommendationRow:
    estimate: Recommendation
    status: str
    installed_model_id: str | None = None
    model_context_limit: int | None = None
    running_context: int | None = None


@dataclass(frozen=True)
class RecommendationReport:
    status: str
    rows: tuple[RecommendationRow, ...] = ()
    endpoint: str | None = None
    server_model_ids: tuple[str, ...] = ()


def recommendation_report(engine: str, estimates: Iterable[Recommendation] | None,
                          installed_ids: Iterable[str] | None) -> RecommendationReport:
    """Build a read-only view; None inventory means it was not verified."""
    if engine not in ('ollama', 'llamacpp'):
        return RecommendationReport('unsupported_engine')
    if estimates is None:
        return RecommendationReport('llmfit_unavailable')
    estimates = tuple(dict.fromkeys(estimates))
    if not estimates:
        return RecommendationReport('no_recommendations')
    installed = None if installed_ids is None else set(installed_ids) - {'', 'auto', 'noah-local'}
    matched = ({item.model_id for item in match_installed(engine, estimates, installed)}
               if installed is not None else set())
    rows = []
    for estimate in estimates:
        candidate = estimate.ollama_name if engine == 'ollama' else estimate.catalog_name
        if not candidate:
            status = 'no_engine_id'
        elif installed is None:
            status = 'inventory_unavailable'
        elif candidate not in installed:
            status = 'not_installed'
        elif candidate not in matched:
            status = 'ambiguous'
        else:
            status = 'matched'
        rows.append(RecommendationRow(estimate, status, candidate if status == 'matched' else None))
    return RecommendationReport('ready', tuple(rows))


def inspect_local_models(executable: str | None, engine: str, base_url: str,
                         current_model: str) -> RecommendationReport:
    """Read estimates and inventory without editing any runtime or saved selection."""
    from noah.brains.local_catalog import discover_local_endpoint
    from noah.brains.local_context import detect_context

    if engine not in ('ollama', 'llamacpp'):
        return recommendation_report(engine, None, None)
    estimates = recommend(executable)
    inventory = None
    endpoint = base_url
    if estimates is not None or executable is None:
        try:
            endpoint, inventory = discover_local_endpoint(engine, base_url, current_model)
        except (OSError, ValueError):
            pass
    report = replace(recommendation_report(engine, estimates, inventory),
                     endpoint=endpoint if inventory is not None else None,
                     server_model_ids=tuple(inventory or ()))
    # Check only the first unambiguous installed result. Avoid a burst of
    # provider requests and never send a prompt or change the server settings.
    for index, row in enumerate(report.rows):
        if row.installed_model_id is None:
            continue
        try:
            limit, running = detect_context(engine, endpoint, row.installed_model_id)
        except (OSError, ValueError, AttributeError, TypeError):
            break
        checked = replace(row, model_context_limit=limit, running_context=running)
        return replace(report, rows=report.rows[:index] + (checked,) + report.rows[index + 1:])
    return report


def selectable_model_ids(engine: str, report: RecommendationReport) -> tuple[str, ...]:
    from noah.brains.local_model_probe import loopback_completion_url

    if not report.endpoint or not loopback_completion_url(report.endpoint, engine):
        return ()
    return tuple(dict.fromkeys(row.installed_model_id for row in report.rows
                               if row.status == 'matched' and row.installed_model_id
                               and not row.installed_model_id.lower().endswith(('-cloud', ':cloud'))))


def installed_choice_ids(engine: str, report: RecommendationReport) -> tuple[str, ...]:
    from noah.brains.local_model_probe import loopback_completion_url

    if not report.endpoint or not loopback_completion_url(report.endpoint, engine):
        return ()
    return tuple(dict.fromkeys((*selectable_model_ids(engine, report), *(
        model for model in report.server_model_ids if model and model == model.strip()
        and model.lower() not in ('auto', 'noah-local') and model.isprintable()
        and not model.lower().endswith(('-cloud', ':cloud'))))))


def manual_probe_target(engine: str, report: RecommendationReport) -> tuple[str, str] | None:
    models = selectable_model_ids(engine, report)
    return (report.endpoint, models[0]) if models else None


def _ranked_rows(report: RecommendationReport) -> tuple[RecommendationRow, ...]:
    """Rank the returned hardware-qualified candidates, not the entire catalog."""
    return tuple(sorted(report.rows, key=lambda row: (
        -(row.estimate.estimated_tps or 0), -row.estimate.score, row.estimate.memory_gb)))


def _ollama_install_tag(tag: str | None) -> str | None:
    """Display only explicit local registry tags; never turn catalog names into commands."""
    import re

    if not tag or not re.fullmatch(r'(?:[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*:[a-z0-9][a-z0-9._-]*', tag):
        return None
    return None if tag.endswith(('-cloud', ':cloud')) else tag


def report_text(report: RecommendationReport, engine: str = "") -> str:
    messages = {
        'unsupported_engine': 'Для этого движка рекомендации недоступны.',
        'llmfit_unavailable': f'llmfit недоступен. Проверьте выбранный файл и версию {SUPPORTED_VERSION}.',
        'no_recommendations': 'llmfit не нашёл подходящих вариантов.',
    }
    if report.status != 'ready':
        return messages[report.status]
    labels = {
        'matched': 'Совпала с установленной',
        'not_installed': 'Не найдена в каталоге сервера',
        'inventory_unavailable': 'Каталог сервера недоступен',
        'ambiguous': 'Неоднозначное совпадение',
        'no_engine_id': 'Нет ID для этого движка',
    }
    sections = ['Оценки llmfit, не результаты замера. Текущая модель не изменена.']
    sections.append('Выбрать здесь можно модель из каталога локального сервера. '
                    'Остальные модели: Настройки → локальный мозг → Модель → Обновить список.')
    if report.server_model_ids:
        sections.append(f'В каталоге сервера: {len(report.server_model_ids)}. Для моделей без точного совпадения скорость не сопоставлена.')
    ranked = _ranked_rows(report)
    fastest = next((row for row in ranked if (row.estimate.estimated_tps or 0) > 0), None)
    if fastest:
        sections.append(f'Самая быстрая из показанных: {fastest.estimate.catalog_name} — '
                        f'≈ {fastest.estimate.estimated_tps:.1f} ток/с.')
    sections.append('Кандидаты для этого ПК, по расчётной скорости. Скорость зависит от квантизации, '
                    'контекста и текущей нагрузки. Совместимость не означает, что файл уже скачан.')
    for row in ranked:
        estimate = row.estimate
        identity = f' ({row.installed_model_id})' if row.installed_model_id else ''
        context = f'{estimate.context:,}'.replace(',', ' ')
        lines = [estimate.catalog_name, f'{labels[row.status]}{identity}',
                 f'Оценка: {estimate.quantization} · {context} токенов · ≈ {estimate.memory_gb:g} ГБ памяти']
        fit = 'отлично' if estimate.fit == 'perfect' else 'хорошо'
        lines.append(f'Совместимость с железом: {fit}.')
        if row.status != 'matched' and engine == 'ollama':
            tag = _ollama_install_tag(estimate.ollama_name)
            lines.append(f'Вариант установки в Ollama: {tag} (тег из llmfit; доступность не проверена).'
                         if tag else 'Подтверждённого локального тега Ollama нет.')
        elif row.status != 'matched' and engine == 'llamacpp':
            lines.append(f'Для llama.cpp нужен GGUF с квантизацией {estimate.quantization}. '
                         'Конкретный файл и его доступность не проверены.')
        if estimate.estimated_tps is not None and estimate.estimated_tps > 0:
            lines.append(f'Расчётная скорость: ≈ {estimate.estimated_tps:.1f} ток/с (не замер).')
        else:
            lines.append('Расчётная скорость: нет данных.')
        if row.model_context_limit is not None:
            lines.append(f'Предел установленной модели: {row.model_context_limit} токенов.')
        if row.running_context is not None:
            lines.append(f'Текущий контекст сервера: {row.running_context} токенов.')
        limits = [limit for limit in (row.model_context_limit, row.running_context) if limit is not None]
        if limits and estimate.context > min(limits):
            lines.append('Оценка контекста llmfit выше подтверждённого предела.')
        elif row.installed_model_id is not None and not limits:
            lines.append('Контекст установленной модели не подтверждён.')
        sections.append('\n'.join(lines))
    return '\n\n'.join(sections)
