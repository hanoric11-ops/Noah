#!/usr/bin/env python3
"""Run NoahMobile's JVM transport tests without Gradle or an Android SDK."""
from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "android/app/src"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--java", default="java")
    compiler = parser.add_mutually_exclusive_group()
    compiler.add_argument("--javac", default="javac")
    compiler.add_argument("--ecj", type=Path, help="Eclipse batch compiler JAR")
    parser.add_argument("--junit", type=Path, required=True)
    parser.add_argument("--hamcrest", type=Path, required=True)
    json_input = parser.add_mutually_exclusive_group(required=True)
    json_input.add_argument("--json-jar", type=Path)
    json_input.add_argument("--json-src", type=Path, help="directory containing the org/json Java sources")
    args = parser.parse_args()

    jars = [args.junit, args.hamcrest] + ([args.json_jar] if args.json_jar else [])
    for path in jars + ([args.ecj] if args.ecj else []):
        if not path.is_file():
            parser.error(f"missing JAR: {path}")
    sources = [SRC / "main/java/ru/noah/mobile/NoahTransport.java",
               SRC / "test/java/ru/noah/mobile/NoahTransportTest.java"]
    if args.json_src:
        json_sources = sorted(args.json_src.rglob("*.java"))
        if not any(p.name == "JSONObject.java" for p in json_sources):
            parser.error(f"JSONObject.java not found: {args.json_src}")
        sources.extend(json_sources)

    compiler_cmd = ([args.java, "-jar", str(args.ecj), "-17"] if args.ecj else
                    [args.javac, "--release", "17"])
    with tempfile.TemporaryDirectory(prefix="noah-android-jvm-") as out:
        compile_result = subprocess.run(
            [*compiler_cmd, "-proc:none", "-cp", os.pathsep.join(map(str, jars)),
             "-d", out, *map(str, sources)], check=False,
        )
        if compile_result.returncode:
            return compile_result.returncode
        return subprocess.run(
            [args.java, "-cp", os.pathsep.join([out, *map(str, jars)]),
             "org.junit.runner.JUnitCore", "ru.noah.mobile.NoahTransportTest"], check=False,
        ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
