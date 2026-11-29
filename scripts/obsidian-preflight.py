#!/usr/bin/env python3
# @capability:  obsidian-preflight
# @compute:     deterministic
# @effect:      read-only
# @engine:      scripts/obsidian-preflight.py
# @prompt:      (none)
# @adapters:    cli
# @portability: L1a-generic
# @forbidden:   n/a
# @audit:       none
# @status:      active
# @doc:         wiki/content/reference/index.md
"""Obsidian preflight gate. Run BEFORE any `obsidian` CLI call.

The `obsidian` binary is Obsidian itself (Electron). With no running
instance, a "CLI call" BOOTS the full app instead of failing fast
(verified 2026-07-04; root cause of the historical silent stalls).
Contract: no component may call the obsidian CLI without this gate passing.

Output: one line, MODE=ipc-ok | MODE=gui-closed
Exit:   0 = safe to call the CLI (via Bash tool, timeout-wrapped)
        1 = do NOT call the CLI; use the headless fallback or skip

Stdlib only, <1s, no obsidian invocation (that would defeat the point).
"""
import os
import subprocess
import sys


def obsidian_running() -> bool:
    if os.name == "nt":
        try:
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq Obsidian.exe", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=10,
            ).stdout
            return "Obsidian.exe" in out
        except Exception:
            return False
    try:
        return subprocess.run(
            ["pgrep", "-x", "obsidian"], capture_output=True, timeout=10
        ).returncode == 0
    except Exception:
        return False


def main() -> int:
    quiet = "--quiet" in sys.argv
    if obsidian_running():
        print("MODE=ipc-ok")
        if not quiet:
            print("# GUI is running. Call the CLI from the Bash tool only, "
                  "always as: timeout 60-120 obsidian ...")
            print("# Reminder: GUI open means NO bulk writes (linter corruption risk).")
        return 0
    print("MODE=gui-closed")
    if not quiet:
        harness = os.environ.get(
            "CLAUDE_HARNESS_DIR",
            os.path.expanduser("~/Projects/neurokeeper"),
        )
        print("# Obsidian is NOT running. Do NOT call the obsidian CLI "
              "(it would boot the app / stall).")
        print("# Headless fallback (run from the vault root):")
        print(f'#   python "{harness}/scripts/vault-doctor.py"')
        print(f'#   python "{harness}/scripts/vault-ref-audit.py"')
        print("# Or skip the CLI step and note it in the output.")
        print("# GUI closed also means bulk writes are SAFE now.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
