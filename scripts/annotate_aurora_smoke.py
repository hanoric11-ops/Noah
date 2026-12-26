"""Emit CI annotations without including tracebacks or machine-specific paths."""
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def annotations(path: Path) -> list[str]:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return ["::error::Windows UI smoke did not produce a readable test report."]
    result = []
    for case in root.iter("testcase"):
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        if problem is None:
            continue
        name = case.get("name", "")
        name = name if re.fullmatch(r"test_[a-z0-9_]+(?:\[(?:window|tray)\])?", name) else "collection or setup"
        lines = re.findall(r"(?:^|\n)\s*tests[/\\]test_panel_smoke\.py:(\d+):", problem.text or "")
        location = "file=tests/test_panel_smoke.py"
        if lines:
            location += f",line={lines[-1]}"
        result.append(f"::error {location}::Windows UI smoke failed: {name}")
    return result or ["::error::Windows UI smoke did not complete successfully."]


def panel_exit_annotation(output: str) -> list[str]:
    panel_cases = re.findall(r"^tests/test_panel_smoke\.py::(test_[a-z0-9_]+)", output, re.M)
    if panel_cases:
        result = [f"::error file=tests/test_panel_smoke.py::Panel run exited unsuccessfully; last case logged: {panel_cases[-1]}."]
        current = re.split(r"^Current thread [^\n]*\n", output, flags=re.M)
        if len(current) > 1:
            frame = re.search(r'File "[^"\n]*[/\\]((?:noah|tests)[/\\][a-zA-Z0-9_/\\]+\.py)", line (\d+)', current[-1])
            if frame:
                source, line = frame.groups()
                source = source.replace("\\", "/")
                result.append(f"::error file={source},line={line}::First repository frame on the crashed thread.")
        return result
    return []


def suite_annotations(path: Path, log: Path) -> list[str]:
    try:
        output = log.read_text(encoding="utf-8", errors="replace")
    except OSError:
        output = ""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        if re.search(r"\bTimeout \([0-9:]+\)!", output):
            return ["::error::Full pytest suite timed out before producing a report."]
        return panel_exit_annotation(output) or ["::error::Full pytest suite did not produce a readable test report."]
    result = []
    for case in root.iter("testcase"):
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        if problem is None:
            continue
        module = case.get("classname", "")
        name = case.get("name", "").split("[", 1)[0]
        parts = module.split(".")
        location = ""
        if parts[:1] == ["tests"] and all(re.fullmatch(r"[a-zA-Z0-9_]+", part) for part in parts):
            for index in range(len(parts), 1, -1):
                source = "/".join(parts[:index]) + ".py"
                if (Path(__file__).resolve().parents[1] / source).is_file():
                    location = f" file={source}"
                    pattern = r"(?:^|\n)\s*" + re.escape(source).replace(r"/", r"[/\\]") + r":(\d+):"
                    lines = re.findall(pattern, problem.text or "")
                    if lines:
                        location += f",line={lines[-1]}"
                    break
        name = name if re.fullmatch(r"test_[a-zA-Z0-9_]+", name) else "collection or setup"
        result.append(f"::error{location}::Full pytest suite failed: {name}")
        if len(result) == 10:
            break
    if result:
        return result
    return panel_exit_annotation(output) or ["::error::Full pytest suite did not complete successfully."]


if __name__ == "__main__":
    report = Path(sys.argv[1])
    result = suite_annotations(report, Path(sys.argv[2])) if len(sys.argv) > 2 else annotations(report)
    print(*result, sep="\n")
