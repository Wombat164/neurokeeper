#!/usr/bin/env python3
# @capability:  env-doctor
# @compute:     deterministic
# @effect:      read-only (mutating only under --fix)
# @engine:      scripts/env-doctor.py
# @prompt:      (none)
# @adapters:    cli
# @portability: L1a-generic
# @forbidden:   n/a
# @audit:       none
# @status:      active
# @doc:         wiki/content/reference/index.md
"""Check that this machine has what the engines need, and say exactly how to fix it.

WHY THIS EXISTS (2026-08-21). The engines degrade politely when an optional
format library is absent: a PDF's markings go unread, a .msg corpus is skipped,
an .xls file reports as a loss rather than a document. Politeness is right at
the point of failure and wrong as a standing condition, because a silent
degradation reads exactly like a clean result. An operator on a fresh machine
gets a report saying nothing was found, and nothing tells them the reason is a
missing wheel rather than an empty corpus.

That is not hypothetical. A work PC ran the vault for months with NINE
of these absent. It surfaced only when someone ran the test suite by hand and
worked backwards from five failures, one of which was masked by a second bug.
The cost of finding it was a session; the cost of declaring it is this file.

The manifest below is therefore the single source of truth for what the engines
can be asked to read, and it is the same list pyproject.toml exposes as extras.
Adding a format means adding a row here.

Usage:
    python scripts/env-doctor.py            # report, exit non-zero if degraded
    python scripts/env-doctor.py --fix      # install what is missing, then re-check
    python scripts/env-doctor.py --json     # machine-readable, for hooks
    python scripts/env-doctor.py --quiet    # one summary line (session banners)

Exit: 0 fully equipped | 1 optional capability missing | 3 core missing
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import subprocess
import sys

EXIT_OK, EXIT_DEGRADED, EXIT_CORE = 0, 1, 3

# (import name, pip name, group, what its absence actually costs you)
# The third field is a GROUP so pyproject extras and this file cannot drift:
# every group here must exist as an extra there.
MANIFEST = [
    ("yaml",       "pyyaml",         "core",   "all site config; engines refuse to run without it"),
    ("docx",       "python-docx",    "office", ".docx bodies read as a loss, not a document"),
    ("openpyxl",   "openpyxl",       "office", ".xlsx sheets, and markings held in print footers"),
    ("pptx",       "python-pptx",    "office", ".pptx slide text"),
    ("xlrd",       "xlrd",           "office", "legacy .xls (the pre-2007 files in old dossiers)"),
    ("lxml",       "lxml",           "office", "docx/xml surgery and the render lints"),
    ("olefile",    "olefile",        "office", "OLE sniffing; without it a corrupt file looks empty"),
    ("pymupdf",    "PyMuPDF",        "pdf",    "PDF text and margin markings; the OCR gate"),
    ("PIL",        "Pillow",         "pdf",    "image handling and render size reporting"),
    ("extract_msg", "extract-msg",   "mail",   "Outlook .msg; msg-triage refuses to start"),
    ("bs4",        "beautifulsoup4", "mail",   "HTML mail bodies"),
    ("dateparser", "dateparser",     "mail",   "deadline phrases stay raw strings"),
    ("quotequail", "quotequail",     "mail",   "quoted-reply boundaries fall back to regex"),
    ("markitdown", "markitdown",     "mail",   "the gated attachment-parsing pass"),
    ("magika",     "magika",         "mail",   "content-based type sniffing for unlabelled attachments"),
]

# Import name -> the module that supersedes it. PyMuPDF renamed its module: `import
# fitz` still works but warns, and the warning lands on stdout in front of a JSON
# payload, which is its own small disaster. Probe the new name and accept the old.
ALIASES = {"pymupdf": ("pymupdf", "fitz")}

WINDOWS_ONLY = {"win32com.client": "pywin32"}


def probe(import_name: str) -> bool:
    for candidate in ALIASES.get(import_name, (import_name,)):
        try:
            importlib.import_module(candidate)
            return True
        except Exception:
            continue
    return False


def harness_dir() -> tuple[str, bool]:
    """Where the shared core is expected, and whether it is actually there."""
    env = os.environ.get("CLAUDE_HARNESS_DIR")
    if env:
        return env, os.path.isdir(os.path.join(env, "scripts"))
    default = os.path.join(os.path.expanduser("~"), "Projects", "neurokeeper")
    return default, os.path.isdir(os.path.join(default, "scripts"))


def audit() -> dict:
    missing = [row for row in MANIFEST if not probe(row[0])]
    hpath, hok = harness_dir()
    try:
        from _checkout import checkout_state
        checkout = checkout_state(os.path.dirname(os.path.abspath(__file__)))
    except ImportError:
        checkout = None
    return {
        "checkout": checkout,
        "python": sys.version.split()[0],
        "python_ok": sys.version_info >= (3, 9),
        "harness_path": hpath,
        "harness_present": hok,
        "checked": len(MANIFEST),
        "missing": [
            {"module": m, "pip": p, "group": g, "cost": c} for m, p, g, c in missing
        ],
        "core_missing": [p for m, p, g, c in missing if g == "core"],
    }


def install(pip_names: list[str]) -> int:
    if not pip_names:
        return 0
    # python -m pip, never a bare `pip` shim: on a locked-down Windows box pip.exe
    # is frequently blocked by policy while the module is not.
    cmd = [sys.executable, "-m", "pip", "install", *pip_names]
    print("+ " + " ".join(cmd))
    return subprocess.call(cmd)


def render(state: dict, quiet: bool) -> None:
    miss = state["missing"]
    if quiet:
        if not miss and state["harness_present"]:
            print(f"env-doctor: {state['checked']}/{state['checked']} capabilities present")
        else:
            groups = sorted({m["group"] for m in miss})
            bits = []
            if miss:
                bits.append(f"{len(miss)} missing ({', '.join(groups)})")
            if not state["harness_present"]:
                bits.append("no harness checkout")
            print("env-doctor: " + "; ".join(bits) + " -- run: python -m neurokeeper env-doctor --fix")
        return

    print(f"python           {state['python']}"
          + ("" if state["python_ok"] else "   TOO OLD, need >= 3.9"))
    print(f"harness checkout {state['harness_path']}"
          + ("" if state["harness_present"] else "   MISSING"))
    if not state["harness_present"]:
        print("    fix: git clone <neurokeeper remote> " + state["harness_path"])
        print("         or set CLAUDE_HARNESS_DIR to an existing checkout")
    if state.get("checkout"):
        from _checkout import describe
        print(describe(state["checkout"]))
        if state["checkout"]["advisory"]:
            tail = (" Engines added upstream since are missing here: pull, or switch to the default branch."
                    if state["checkout"]["behind"] else "")
            print("    advisory: " + "; ".join(state["checkout"]["advisory"]) + "." + tail)
    print(f"capabilities     {state['checked'] - len(miss)}/{state['checked']} present")

    if not miss:
        print("\nnothing missing. Every format the engines claim to read, they can read.")
        return

    print("\nmissing, and what each absence costs:")
    for m in miss:
        flag = "CORE" if m["group"] == "core" else m["group"]
        print(f"  [{flag:6}] {m['pip']:16} {m['cost']}")
    print("\nfix:\n  python -m pip install " + " ".join(m["pip"] for m in miss))
    print("  (or re-run this with --fix)")


def main() -> int:
    ap = argparse.ArgumentParser(description="Check engine prerequisites on this machine.")
    ap.add_argument("--fix", action="store_true", help="pip install whatever is missing, then re-check")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--quiet", action="store_true", help="one summary line, for session banners")
    args = ap.parse_args()

    state = audit()

    if args.fix and state["missing"]:
        rc = install([m["pip"] for m in state["missing"]])
        if rc != 0:
            print(f"env-doctor: pip exited {rc}; nothing re-checked", file=sys.stderr)
            return EXIT_CORE
        state = audit()          # re-audit rather than assume the install worked

    if args.json:
        print(json.dumps(state, indent=2))
    else:
        render(state, args.quiet)

    if state["core_missing"] or not state["python_ok"]:
        return EXIT_CORE
    if state["missing"] or not state["harness_present"]:
        return EXIT_DEGRADED
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
