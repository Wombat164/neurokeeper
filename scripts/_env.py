"""Environment config that is present but meaningless is NOT configured.

ADR-0002 gives four exit values, and 2 means NOT CONFIGURED: "the setting was never made, or the
config is invalid". The engines only ever implemented the first half. A value that is present and
cannot possibly be true was accepted and used.

Two shapes hit this in a live deployment and neither raised anything:

  * An unexpanded template. A harness settings file declared its paths as `${PROJECT_DIR}/...`.
    That token is expanded for hook commands but not for the environment block, so every engine
    received the literal string as a path. The engines that could fall back to the working
    directory did; a record-index engine returned zero records for two days where it now returns
    several hundred; and the dispatcher was the only component that complained, because it happened
    to check.
  * A stale absolute path. Same class, different cause: valid when written, naming nothing now
    after a moved checkout, a renamed directory or a changed drive letter.

The dispatcher's existing message is the model this generalises, and its reasoning is the whole
point: "Continuing would report your external engines as absent rather than as misconfigured."
Absent and misconfigured are different answers and only one of them is safe to act on.

The empty-result path is the dangerous one. An engine reporting "nothing found" over a scope that
silently collapsed to zero is indistinguishable, in its output, from an engine that examined
everything and found it clean. Every downstream consumer reads the second meaning.

Upstreamed from a private adapter where it has been running since 2026-08-18. See issue #51.
"""
import os
import re
import sys

# `${VAR}` is the shape a shell or a settings file leaves behind when nobody expanded it.
# `%VAR%` is the Windows equivalent. Neither can ever be a real path.
TEMPLATE_RE = re.compile(r"\$\{[^}]*\}|%[A-Za-z_][A-Za-z0-9_]*%")


def looks_expanded(value) -> bool:
    """False when the value still carries an unexpanded variable reference, or is empty."""
    return bool(value) and not TEMPLATE_RE.search(value)


def env_value(key: str, default=None):
    """A plain (non-path) setting, with unexpanded templates treated as unset."""
    raw = os.environ.get(key)
    return raw if looks_expanded(raw) else default


def env_path(key: str, default=None, *, must_exist: bool = True):
    """A path-valued setting. Returns `default` when the value is unusable.

    `must_exist` is on by default and is the half that catches the stale path. A setting naming
    something that is not there is not configuration; it is a leftover. Callers that legitimately
    name a path to be CREATED should pass must_exist=False.
    """
    raw = os.environ.get(key)
    if not looks_expanded(raw):
        return default
    if must_exist and not os.path.exists(raw):
        return default
    return raw


def require_env_path(key: str, *, what: str, must_exist: bool = True) -> str:
    """Same, but a missing or unusable value exits 2 NOT CONFIGURED and says which case it was.

    The three cases are reported separately on purpose. "You never set this" and "you set this to
    something that cannot be true" both mean do not trust this run, but only the second one tells
    the operator there is a typo to go and fix.
    """
    raw = os.environ.get(key)
    if raw is None or raw == "":
        sys.stderr.write(f"NOT CONFIGURED: {key} is not set.\n  It should name {what}.\n")
        sys.exit(2)
    if not looks_expanded(raw):
        sys.stderr.write(
            f"NOT CONFIGURED: {key} still contains an unexpanded variable reference.\n"
            f"  value: {raw}\n"
            f"  It should name {what}. This usually means a settings file wrote a template that\n"
            f"  nothing expanded before the process started.\n")
        sys.exit(2)
    if must_exist and not os.path.exists(raw):
        sys.stderr.write(
            f"NOT CONFIGURED: {key} names a path that does not exist.\n"
            f"  value: {raw}\n"
            f"  It should name {what}. Refusing rather than continuing: a run over a scope that\n"
            f"  collapsed to nothing reports the same clean result as a run that found nothing wrong.\n")
        sys.exit(2)
    return raw


def describe(*keys: str) -> list:
    """(key, value, verdict) for each key, for a diagnostics or doctor line.

    Verdict is one of: ok, unset, unexpanded, missing-path. Deliberately does not exit, so a health
    check can report every bad setting in one pass instead of dying on the first.
    """
    out = []
    for key in keys:
        raw = os.environ.get(key)
        if raw is None or raw == "":
            out.append((key, raw, "unset"))
        elif not looks_expanded(raw):
            out.append((key, raw, "unexpanded"))
        elif not os.path.exists(raw):
            out.append((key, raw, "missing-path"))
        else:
            out.append((key, raw, "ok"))
    return out
