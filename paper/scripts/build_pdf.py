"""Build paper/main.tex to paper/out/main.pdf with Tectonic and fail on real problems.

    python paper/scripts/build_pdf.py

Regenerates nothing: it first checks that paper/generated/ is current, then compiles. It fails on
a BibTeX error, an undefined reference or citation, or an overfull box wider than the limit, and
prints the page count. Tectonic is found on PATH, in TECTONIC, or in its default Windows folder.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

PAPER = Path(__file__).resolve().parents[1]
OUT = PAPER / "out"


def find_tectonic():
    candidates = [os.environ.get("TECTONIC"), shutil.which("tectonic")]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(str(Path(local) / "Programs" / "tectonic" / "tectonic.exe"))
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    raise SystemExit("tectonic not found: install it and put it on PATH or set TECTONIC")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-overfull-pt", type=float, default=2.0)
    args = parser.parse_args(argv)
    check = subprocess.run([sys.executable, str(PAPER / "scripts" / "make_tables.py"), "--check"])
    if check.returncode:
        raise SystemExit("paper/generated/ is stale: run paper/scripts/make_tables.py")
    OUT.mkdir(exist_ok=True)
    run = subprocess.run([find_tectonic(), "-X", "compile", "main.tex", "--keep-logs", "--outdir", str(OUT)],
                         cwd=PAPER, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if run.returncode:
        print(run.stdout[-3000:], run.stderr[-3000:], sep="\n")
        raise SystemExit("tectonic failed")
    log = (OUT / "main.log").read_text(encoding="utf-8", errors="replace")
    blg = (OUT / "main.blg").read_text(encoding="utf-8", errors="replace")
    problems = []
    if re.search(r"error message|Warning--", blg):
        problems.append("BibTeX reported a problem; see paper/out/main.blg")
    for pattern, label in ((r"Reference `([^']+)' on page", "undefined reference"),
                           (r"Citation `([^']+)' on page", "undefined citation"),
                           (r"Label `([^']+)' multiply defined", "duplicate label")):
        for name in sorted(set(re.findall(pattern, log))):
            problems.append(f"{label}: {name}")
    wide = [float(x) for x in re.findall(r"Overfull \\hbox \(([0-9.]+)pt too wide\)", log)]
    for width in wide:
        if width > args.max_overfull_pt:
            problems.append(f"overfull box {width}pt wide")
    pages = re.search(r"Output written on \S+ \((\d+) pages", log)
    print(f"pages: {pages.group(1) if pages else 'unknown'}")
    print(f"overfull boxes: {len(wide)} (widest {max(wide) if wide else 0}pt)")
    print(f"underfull boxes: {log.count('Underfull')}")
    print(f"pdf: {OUT / 'main.pdf'}")
    for problem in problems:
        print("PROBLEM:", problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
