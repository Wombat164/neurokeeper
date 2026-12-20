"""What an engine is, without running it, and which engine fits a task (#82).

As a collection's tooling grows past a few dozen entry points, the common failure is not a missing tool but a
tool nobody finds, which then gets rebuilt. Two cheap answers, both read from what every engine already carries
(its `# @key:` header and its docstring), so no engine has to opt in and none is executed:

  info(path)              capability, what it does, usage, exit codes, effect, compute, status
  search(query, engines)  engines ranked by token overlap between the task in plain words and each description

Deterministic: no model, no network. The same text in gives the same ranking out.
"""
import ast
import math
import os
import re
from collections import Counter

HEADER_KEYS = ("capability", "compute", "effect", "adapters", "portability", "status", "doc")
_WORD = re.compile(r"[a-z0-9]+")
# Words that say nothing about which engine fits: dropped from both the query and the descriptions.
_STOP = frozenset("a an and are as at be by for from has have in is it its of on or that the this to was were "
                  "what when which with without not no do does can my me i you your all any".split())


def _headers(text):
    found = {}
    for line in text.splitlines()[:40]:
        s = line.strip()
        m = re.match(r"#\s*@([a-z_]+):\s*(.*)$", s)
        if m and m.group(1) not in found:
            found[m.group(1)] = m.group(2).strip()
    return found


def _docstring(text):
    try:
        return ast.get_docstring(ast.parse(text)) or ""
    except (SyntaxError, ValueError):
        return ""


def _lines_after(doc, label):
    """The indented block after a line that starts with `label` (e.g. 'Usage', 'Exit')."""
    out, grab = [], False
    for line in doc.splitlines():
        if line.strip().lower().startswith(label.lower()):
            grab = True
            rest = line.split(":", 1)[1].strip() if ":" in line else ""
            if rest:
                out.append(rest)
            continue
        if grab:
            if line.strip() and not line.startswith((" ", "\t")):
                break
            if line.strip():
                out.append(line.strip())
    return out


def info(path, name=None):
    """A short self-description of the engine at `path`, from its header and docstring."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError as exc:
        return {"name": name, "path": path, "error": f"cannot read: {exc}"}
    head, doc = _headers(text), _docstring(text)
    paras = [p.strip() for p in re.split(r"\n\s*\n", doc) if p.strip()]
    summary = paras[0] if paras else ""
    # "vault-ref-audit.py -- does X" and "egress-gate: does X": the file name says nothing the name does not.
    summary = re.sub(r"^[\w.\-]+(?:\.py)?\s*(?:--|:)\s+", "", summary, count=1)
    return {
        "name": name or os.path.splitext(os.path.basename(path))[0],
        "path": path,
        **{k: head.get(k) for k in HEADER_KEYS},
        "summary": " ".join(summary.split()),
        "usage": _lines_after(doc, "Usage"),
        "exit": _lines_after(doc, "Exit"),
        "env": sorted(set(re.findall(r"\b(?:VAULT|NEUROKEEPER|HARNESS|EGRESS|MEMORY|CLAUDE)_[A-Z0-9_]+\b", text))),
    }


def render(d):
    """The --info text: one screen, the same fields for every engine."""
    if d.get("error"):
        return f"{d['name']}: {d['error']}"
    lines = [f"{d['name']}  ({d.get('capability') or 'no capability header'})", ""]
    if d["summary"]:
        lines += [d["summary"], ""]
    for k in ("effect", "compute", "status", "adapters", "doc"):
        if d.get(k):
            lines.append(f"{k + ':':<10} {d[k]}")
    if d["env"]:
        lines.append(f"{'env:':<10} {', '.join(d['env'])}")
    for label, key in (("usage", "usage"), ("exit", "exit")):
        if d[key]:
            lines.append(f"{label + ':':<10} {d[key][0]}")
            lines += [f"{'':<10} {x}" for x in d[key][1:8]]
    lines.append(f"{'source:':<10} {d['path']}")
    return "\n".join(lines)


def _tokens(text):
    return [w for w in _WORD.findall((text or "").lower().replace("-", " ")) if w not in _STOP and len(w) > 1]


def search(query, engines, top=5):
    """[(score, name, summary)] best first. BM25 over name (weighted), capability, summary and docstring."""
    docs = {}
    for name, path in engines.items():
        d = info(path, name)
        if d.get("error"):
            continue
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                body = _docstring(fh.read())
        except OSError:
            body = ""
        words = _tokens(name) * 3 + _tokens(d.get("capability")) * 2 + _tokens(d["summary"]) * 2 + _tokens(body)
        docs[name] = (Counter(words), len(words), d["summary"])
    q = list(dict.fromkeys(_tokens(query)))
    if not q or not docs:
        return []
    n, avg = len(docs), sum(L for _, L, _ in docs.values()) / len(docs)
    df = {t: sum(1 for c, _, _ in docs.values() if t in c) for t in q}
    k1, b = 1.2, 0.75
    scored = []
    for name, (c, L, summary) in docs.items():
        s = 0.0
        for t in q:
            if c[t]:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * c[t] * (k1 + 1) / (c[t] + k1 * (1 - b + b * L / avg))
        if s > 0:
            scored.append((round(s, 3), name, summary))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return scored[:top]
