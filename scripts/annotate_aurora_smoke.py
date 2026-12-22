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


if __name__ == "__main__":
    print(*annotations(Path(sys.argv[1])), sep="\n")
