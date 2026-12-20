"""The state of the git checkout the engines run from (#81), without touching the network.

With an editable install or a plugin clone, the engines that exist are whatever the checkout's branch holds. A clone
left on an old feature branch makes every engine added since answer 'unknown engine', which looks exactly like a
capability that was never built. This reports the branch and how far it is from its upstream, as last fetched: it
never fetches, so a health check stays offline, and the line says so.
"""
from __future__ import annotations

import os
import subprocess


def _git(root: str, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def checkout_state(path: str) -> dict | None:
    """None when `path` is not inside a git work tree (an installed wheel, or no git on PATH)."""
    root = _git(path, "rev-parse", "--show-toplevel")
    if not root:
        return None
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD") or "?"
    upstream = _git(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}")
    default = _git(root, "rev-parse", "--abbrev-ref", "origin/HEAD")            # e.g. origin/main, when known
    compare = upstream or default
    behind = ahead = None
    if compare:
        counts = _git(root, "rev-list", "--left-right", "--count", f"{compare}...HEAD")
        if counts and len(counts.split()) == 2:
            behind, ahead = (int(x) for x in counts.split())
    dirty = bool(_git(root, "status", "--porcelain", "--untracked-files=no"))
    default_branch = default.split("/", 1)[1] if default and "/" in default else None
    advisory = []
    if branch == "HEAD":
        advisory.append("detached HEAD")
    elif default_branch and branch != default_branch:
        advisory.append(f"not the default branch ({default_branch})")
    if behind:
        advisory.append(f"{behind} behind {compare}")
    return {"root": os.path.normpath(root), "branch": branch, "compare": compare, "behind": behind,
            "ahead": ahead, "dirty": dirty, "advisory": advisory}


def describe(state: dict) -> str:
    """One line: engine source: PATH on branch B, N behind U, M ahead (as last fetched), working tree clean|dirty."""
    parts = [f"engine source: {state['root']} on branch {state['branch']}"]
    if state["compare"] and state["behind"] is not None:
        parts.append(f"{state['behind']} behind {state['compare']}, {state['ahead']} ahead (as last fetched)")
    else:
        parts.append("no upstream to compare with")
    parts.append("working tree " + ("dirty" if state["dirty"] else "clean"))
    return ", ".join(parts)
