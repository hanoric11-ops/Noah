"""Opt-in, read-only adapter for the pinned llmfit CLI protocol."""
from __future__ import annotations

import json
import math
import os
import subprocess
from dataclasses import dataclass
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


def _run(executable: Path, *args: str) -> bytes:
    # Drain a fixed maximum, without a shell or an unbounded stderr buffer.
    with subprocess.Popen([str(executable), *args], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0) as proc:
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
        recommendations.append(Recommendation(name, quant, context,
                                               _number(row.get('memory_required_gb'), 0.001, 1_000_000),
                                               fit, _number(row.get('score'), 0, 100)))
    return tuple(recommendations)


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
