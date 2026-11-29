"""An artefact must know what produced it, and must not silently replace a different one.

Report paths are commonly derived from a date. Two runs on the same day therefore write to the same
path, and the second replaces the first without a word.

That is fine when the two runs are the same run. It is silent data loss when they are not, and the
disguise is good: a quick diagnostic invocation with a smaller item limit and one stage disabled
replaced a full report, and the replacement looked perfectly healthy while reporting zero findings
of a category the real report had found one of. Both runs succeeded. Both exited 0.

The fingerprint deliberately covers what was ASKED, not what came out. The question is never "did
the answer change" but "was this produced by the same engine, over the same inputs, under the same
flags". Two reports that disagree are interesting only once those three are known equal.

Upstreamed from a private adapter where it has been running since 2026-08-18. See issue #55.
"""
import hashlib
import json
import os
import sys


def file_sha(path, length: int = 12):
    """Short content hash, or None when the file cannot be read. Never raises."""
    try:
        with open(path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()[:length]
    except (OSError, TypeError):
        return None


def build(engine: str, *, engine_file=None, config_file=None, inputs=None,
          flags=None, extra=None) -> dict:
    """A provenance block for one run.

    `flags` should carry every flag that changes the ARTEFACT, and the judgement call there is
    worth stating: an item-limit flag looks cosmetic, since it changes how many rows are printed
    rather than the analysis. Include it anyway. It decides which rows a reader ever sees, and the
    data loss that motivated this carried exactly that flag. Presentation-only flags that change
    WHERE output goes rather than WHAT it says stay out.
    """
    prov = {
        "engine": engine,
        "engine_sha": file_sha(engine_file) if engine_file else None,
        "config": str(config_file) if config_file else None,
        "config_sha": file_sha(config_file) if config_file else None,
        "inputs": sorted(str(i) for i in (inputs or [])),
        "flags": dict(flags or {}),
    }
    if extra:
        prov["extra"] = dict(extra)
    ident = json.dumps({k: prov[k] for k in ("engine", "engine_sha", "config_sha",
                                             "inputs", "flags")}, sort_keys=True, default=str)
    prov["fingerprint"] = hashlib.sha256(ident.encode("utf-8")).hexdigest()[:16]
    return prov


def read_existing(path):
    """The provenance block of an artefact already at `path`, or None.

    A file that is unreadable, is not JSON, or predates provenance returns None and is treated as
    unprotected. Refusing to overwrite something we cannot identify would make the first run after
    adopting this module fail for everyone.
    """
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return (json.load(fh) or {}).get("provenance")
    except (OSError, ValueError):
        return None


def differences(old: dict, new: dict) -> list:
    """Human-readable list of what changed between two provenance blocks."""
    if not old:
        return []
    out = []
    for field in ("engine", "engine_sha", "config_sha", "inputs"):
        if old.get(field) != new.get(field):
            out.append(f"{field}: was {old.get(field)!r}, now {new.get(field)!r}")
    old_flags, new_flags = old.get("flags") or {}, new.get("flags") or {}
    for key in sorted(set(old_flags) | set(new_flags)):
        if old_flags.get(key) != new_flags.get(key):
            out.append(f"--{key.replace('_', '-')}: was {old_flags.get(key)!r}, "
                       f"now {new_flags.get(key)!r}")
    return out


def guard(path, prov: dict, *, force: bool = False, force_flag: str = "--force-report",
          alt_hint: str = "--out-dir", stream=None):
    """Exit 1 rather than replace an artefact produced by a different invocation.

    An identical invocation still overwrites, which is what keeps engines idempotent: re-running
    the same thing is not a conflict. Returns None when writing may proceed.
    """
    if force or not os.path.isfile(path):
        return
    old = read_existing(path)
    if not old or old.get("fingerprint") == prov.get("fingerprint"):
        return
    diffs = differences(old, prov)
    out = stream or sys.stderr
    out.write(
        f"REFUSING to overwrite {path}\n"
        f"  An existing artefact at this path was produced by a DIFFERENT invocation, so replacing\n"
        f"  it would silently discard something a decision may rest on.\n"
        + "".join(f"  {d}\n" for d in diffs)
        + f"  Re-run with {force_flag} to replace it, or {alt_hint} to write elsewhere.\n")
    sys.exit(1)


def render_line(prov: dict) -> str:
    """One-line human summary for a report header."""
    flags = prov.get("flags") or {}
    shown = ", ".join(f"{k} {v}" for k, v in sorted(flags.items()) if v not in (None, False))
    return (f"Run {prov.get('fingerprint')} | engine {prov.get('engine_sha')} | "
            f"config {prov.get('config_sha')}"
            + (f" | {shown}" if shown else "")
            + ". Two artefacts are comparable only if these match.")
