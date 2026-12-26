#!/usr/bin/env python3
"""Writes the table of apps into README.md. For maintainers, after a merge."""
from common import ROOT, settings_of, slugs

rows = ["| | App | |", "| --- | --- | --- |"]
for slug in slugs([]):
    s = settings_of(slug)
    logo = next(n for n in ("logo.svg", "logo.png") if (ROOT / "apps" / slug / n).exists())
    rows.append(f'| <img src="apps/{slug}/{logo}" width="24" height="24" alt=""> | [{s["name"]}](apps/{slug}) | {s["description"]} |')
readme = ROOT / "README.md"
head, rest = readme.read_text(encoding="utf-8").split("<!-- apps -->")
readme.write_text(head + "<!-- apps -->\n\n" + "\n".join(rows) + "\n\n<!-- /apps -->" + rest.split("<!-- /apps -->")[1], encoding="utf-8")
