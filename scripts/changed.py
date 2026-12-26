#!/usr/bin/env python3
"""Prints the apps that differ from a commit, as JSON. Without a commit, or when the scripts or the schema changed: all of them."""
import json, subprocess, sys

from common import APPS, slugs

base = sys.argv[1] if len(sys.argv) > 1 else ""
names = slugs([])
if base.strip("0"):
    files = subprocess.run(["git", "diff", "--name-only", f"{base}...HEAD"], text=True, stdout=subprocess.PIPE, check=True).stdout.split("\n")
    if not any(f.startswith(("scripts/", "schema/", ".github/workflows/")) or f == "requirements.txt" for f in files):
        names = sorted({f.split("/")[1] for f in files if f.startswith("apps/")} & {p.name for p in APPS.iterdir()})
print(json.dumps(names))
