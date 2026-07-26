#!/usr/bin/env python3
"""Fail a CI test run when pytest silently skipped any collected test."""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    args = parser.parse_args()

    if not args.report.is_file():
        parser.error(f"pytest report does not exist: {args.report}")

    root = ET.parse(args.report).getroot()
    cases = root.findall(".//testcase")
    if not cases:
        print("No pytest test cases were recorded.", file=sys.stderr)
        return 1

    skipped: list[str] = []
    for case in cases:
        skipped_node = case.find("skipped")
        if skipped_node is None:
            continue
        location = case.get("file") or case.get("classname") or "unknown"
        name = case.get("name") or "unknown"
        reason = skipped_node.get("message") or (skipped_node.text or "").strip()
        skipped.append(f"{location}::{name}: {reason or 'no reason recorded'}")

    if skipped:
        print("Blocking pytest skips are forbidden in CI:", file=sys.stderr)
        for item in skipped:
            print(f"- {item}", file=sys.stderr)
        return 1

    print(f"Verified {len(cases)} pytest cases: no skipped tests.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
