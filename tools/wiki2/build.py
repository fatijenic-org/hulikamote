"""
Wiki 2.0 builder: docs/wiki2/entries.json  ->  hulikamote_dashboard/lib/features/wiki2/data/wiki2_content.g.dart

The entries are written by people in plain words. Two things in them are NOT typed by hand, so they cannot drift from the code:

  1. Numbers:    {{value:hulikamote_backend/yolo_inference.py:CONFIDENCE_THRESHOLD}}   becomes the number that is in the code now
  2. Citations:  "cites": [{"file": "...", "symbol": "TrackLedger", "note": "..."}]     becomes the real line number and a short excerpt

An entry may also list "constants": {"BACK_TOL": "hulikamote_backend/engine/track_guard.py:BACK_TOL"}: the diagrams read these.
When a symbol cannot be found, the cite is marked "moved" (the page shows it) and this script prints a warning.

Run from the repo root:   hulikamote_backend/venv/Scripts/python.exe tools/wiki2/build.py
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "wiki2" / "entries.json"
TARGET = ROOT / "hulikamote_dashboard" / "lib" / "features" / "wiki2" / "data" / "wiki2_content.g.dart"
EXCERPT_LINES = 12

_files: dict[str, list[str]] = {}
warnings: list[str] = []


def lines_of(rel: str) -> list[str] | None:
    if rel not in _files:
        path = ROOT / rel
        _files[rel] = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else None
    return _files[rel]


def find_symbol(rel: str, symbol: str) -> int | None:
    """1-based line of the definition of `symbol` (def / class / assignment / Dart class or method), or None."""
    text = lines_of(rel)
    if text is None:
        return None
    name = re.escape(symbol)
    patterns = [
        rf"^\s*(async\s+def|def|class|abstract class|enum|mixin)\s+{name}\b",           # python and dart definitions
        rf"^\s*(static\s+)?(final\s+|const\s+)?[\w<>\[\]?, ]*\s{name}\s*[:=(]",           # NAME = / NAME: / dart method / field
        rf"^\s*{name}\s*[:=]",
    ]
    for pattern in patterns:
        for i, line in enumerate(text):
            if re.search(pattern, line):
                return i + 1
    return None


def read_value(rel: str, name: str):
    """The literal assigned to `name` somewhere in the file (a number or a short text), or None."""
    text = lines_of(rel)
    if text is None:
        return None
    literal = r"(-?[0-9][0-9_]*(?:\.[0-9]+)?|\"[^\"]*\"|'[^']*')"
    # NAME = 1 | NAME: float = 1 | "NAME": 1 | NAME=1   and   NAME = float(os.environ.get("X", "0.25"))
    rx = re.compile(rf"\b{re.escape(name)}[\"']?(?:\s*:\s*[A-Za-z_\[\], |]+)?\s*[:=]\s*{literal}")
    env = re.compile(rf"\b{re.escape(name)}\s*=\s*\w+\(os\.environ\.get\([^,]+,\s*[\"']([0-9.]+)[\"']\)")
    for line in text:
        m = rx.search(line) or env.search(line)
        if m:
            raw = m.group(1).replace("_", "")
            if raw[0] in "\"'":
                return raw[1:-1]
            number = float(raw)
            return int(number) if number.is_integer() and "." not in raw else number
    return None


def show(value) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def fill_values(text: str, where: str) -> str:
    def swap(m):
        rel, name = m.group(1), m.group(2)
        value = read_value(rel, name)
        if value is None:
            warnings.append(f"{where}: no value for {name} in {rel}")
            return "?"
        return show(value)
    return re.sub(r"\{\{value:([^:}]+):([A-Za-z0-9_]+)\}\}", swap, text)


def resolve_cite(entry_id: str, cite: dict) -> dict:
    rel, symbol = cite["file"], cite["symbol"]
    out = {"file": rel, "symbol": symbol, "note": fill_values(cite.get("note", ""), entry_id), "line": 0, "code": "", "moved": False}
    line = find_symbol(rel, symbol)
    if line is None:
        out["moved"] = True
        warnings.append(f"{entry_id}: {rel} :: {symbol} not found")
        return out
    text = lines_of(rel)
    count = int(cite.get("lines", EXCERPT_LINES))
    marker = cite.get("from_text")                                  # start the excerpt at the first line after the symbol that has this text
    if marker:
        for i in range(line - 1, len(text)):
            if marker in text[i]:
                line = i + 1
                break
        else:
            warnings.append(f"{entry_id}: '{marker}' not found after {symbol} in {rel}")
    chunk = text[line - 1: line - 1 + count]
    while chunk and not chunk[-1].strip():
        chunk.pop()
    margin = min((len(l) - len(l.lstrip()) for l in chunk if l.strip()), default=0)      # drop the common indent
    out["line"] = line
    out["code"] = "\n".join(l[margin:].rstrip() for l in chunk)
    return out


def build() -> dict:
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    result = []
    for e in data["entries"]:
        eid = e["id"]
        entry = {
            "id": eid, "title": e["title"], "area": e["area"], "summary": fill_values(e["summary"], eid),
            "lead": fill_values(e.get("lead", ""), eid),
            "sections": [
                {"h": s["h"], "text": fill_values(s["text"], eid), "diagram": s.get("diagram", ""),
                 "code": resolve_cite(eid, s["code"]) if s.get("code") else None}
                for s in e.get("sections", [])
            ],
            "terms": [{"term": t[0], "means": fill_values(t[1], eid)} for t in e.get("terms", [])],
            "diagram": e.get("diagram", ""),
            "related": e.get("related", []),
            "cites": [resolve_cite(eid, c) for c in e.get("cites", [])],
            "constants": {},
        }
        for key, ref in e.get("constants", {}).items():
            rel, name = ref.rsplit(":", 1)
            value = read_value(rel, name)
            if value is None:
                warnings.append(f"{eid}: constant {key} ({ref}) not found")
            else:
                entry["constants"][key] = value
        result.append(entry)
    return {"areas": data["areas"], "entries": result}


def main() -> int:
    content = build()
    raw = json.dumps(content, ensure_ascii=False, indent=1).replace("'''", "\\u0027\\u0027\\u0027")   # three quotes would end the Dart string
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(
        "// GENERATED by tools/wiki2/build.py from docs/wiki2/entries.json - do not edit by hand.\n"
        "// ignore_for_file: lines_longer_than_80_chars\n\n"
        f"const String wiki2Json = r'''{raw}''';\n",
        encoding="utf-8",
    )
    print(f"wrote {TARGET.relative_to(ROOT)}: {len(content['entries'])} entries, "
          f"{sum(len(e['cites']) for e in content['entries'])} citations")
    for w in warnings:
        print("WARNING:", w)
    return 1 if warnings else 0


if __name__ == "__main__":
    sys.exit(main())
