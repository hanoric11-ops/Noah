#!/usr/bin/env python3
"""Download the latest Windows Hardware Verify artifact into ignored workspace storage.

Requires the GitHub CLI (gh) to be installed and already authenticated. This
script never asks for credentials and does not delete existing reports.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = ROOT / ".arena" / "windows_visual_bench" / "reports"


def _gh(args: list[str], *, cwd: Path = ROOT) -> str:
    try:
        result = subprocess.run(
            ["gh", *args], cwd=str(cwd), text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )
    except FileNotFoundError:
        raise RuntimeError("GitHub CLI 'gh' не найден. Установите gh и войдите обычным способом.") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or f"gh exited with {result.returncode}").strip()
        raise RuntimeError(detail[:1800])
    return result.stdout


def _latest_run(workflow: str, branch: str = "") -> dict[str, Any]:
    args = [
        "run", "list", "--workflow", workflow, "--limit", "50",
        "--json", "databaseId,number,attempt,headBranch,createdAt,conclusion,status,url,displayTitle",
    ]
    if branch:
        args.extend(["--branch", branch])
    try:
        runs = json.loads(_gh(args))
    except json.JSONDecodeError:
        raise RuntimeError("gh вернул некорректный JSON списка workflow-запусков.") from None
    completed = [
        item for item in runs
        if isinstance(item, dict) and item.get("status") == "completed" and item.get("databaseId")
    ]
    if not completed:
        branch_note = f" для ветки {branch}" if branch else ""
        raise RuntimeError(f"Не найден завершённый запуск {workflow}{branch_note}.")
    completed.sort(key=lambda item: str(item.get("createdAt") or ""), reverse=True)
    return completed[0]


def _unique_directory(root: Path, run_id: int, attempt: int) -> Path:
    base = root / f"run-{run_id}-attempt-{attempt}"
    target = base
    suffix = 1
    while target.exists():
        target = root / f"{base.name}-{suffix}"
        suffix += 1
    target.mkdir(parents=True, exist_ok=False)
    return target


def fetch_reports(*, run: dict[str, Any], workflow: str, output_root: Path, artifact_name: str = "") -> Path:
    run_id = int(run.get("databaseId") or 0)
    if run_id <= 0:
        raise RuntimeError("GitHub run не содержит корректный databaseId.")
    run_number = int(run.get("number") or 0)
    attempt = int(run.get("attempt") or 1)
    default_name = f"noah-hardware-verify-{run_number}" if run_number else ""
    name = str(artifact_name or default_name).strip()
    if not name:
        raise RuntimeError("Не удалось определить имя hardware artifact; передайте --artifact-name.")

    output_root.mkdir(parents=True, exist_ok=True)
    destination = _unique_directory(output_root, run_id, attempt)
    metadata = {
        "workflow": workflow,
        "run_id": run_id,
        "run_number": run_number,
        "attempt": attempt,
        "branch": run.get("headBranch", ""),
        "created_at": run.get("createdAt", ""),
        "conclusion": run.get("conclusion", ""),
        "url": run.get("url", ""),
        "display_title": run.get("displayTitle", ""),
        "artifact_name": name,
        "downloaded_at": datetime.now(timezone.utc).isoformat(),
    }
    (destination / "run.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _gh(["run", "download", str(run_id), "--name", name, "--dir", str(destination)])
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--latest", action="store_true", help="Download the newest completed Hardware Verify run.")
    selection.add_argument("--run-id", type=int, help="Download a specific GitHub Actions run id.")
    parser.add_argument("--workflow", default="hardware-verify.yml", help="Workflow file or name (default: hardware-verify.yml).")
    parser.add_argument("--branch", default="", help="Limit --latest to a branch; default searches all branches.")
    parser.add_argument("--artifact-name", default="", help="Override artifact name if the workflow used a custom name.")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT), help="Report directory (default: ignored .arena/...).")
    args = parser.parse_args()

    try:
        if args.latest:
            run = _latest_run(args.workflow, args.branch)
        else:
            raw = _gh([
                "run", "view", str(args.run_id),
                "--json", "databaseId,number,attempt,headBranch,createdAt,conclusion,status,url,displayTitle",
            ])
            run = json.loads(raw)
        path = fetch_reports(
            run=run,
            workflow=args.workflow,
            output_root=Path(args.output_dir).expanduser().resolve(),
            artifact_name=args.artifact_name,
        )
    except (RuntimeError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"Windows report download failed: {exc}", file=sys.stderr)
        print("Если GitHub Actions quota артефактов исчерпана, используйте commit comment/run URL; повторный upload может быть отклонён.", file=sys.stderr)
        return 1

    print(f"Windows reports downloaded to: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
