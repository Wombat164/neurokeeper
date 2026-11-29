#!/usr/bin/env python3
# @capability:  gate-liveness
# @compute:     deterministic
# @effect:      read-only
# @engine:      scripts/gate-liveness.py
# @prompt:      (none)
# @adapters:    cli, ci
# @portability: L1a-generic
# @forbidden:   n/a
# @audit:       none
# @status:      active
# @doc:         wiki/content/reference/index.md
"""gate-liveness.py -- prove each gate still fires, by making it catch a planted fault.

A gate that has never been observed to refuse is not known to work. Every clean run it produces is
consistent with two states the operator cannot tell apart: "checked and found nothing" and "did not
check". This suite has been in the second state at least five times in one week:

  - a publish gate whose term list was annotated per its own auditor's requirement; the gate's
    parser did not strip the annotation, every pattern went dead, and it reported "no denylisted
    terms found" while the auditor on the same file reported all 142 entries live
  - a fork detector keying severity on a string constant the code never emits, so it reported clean
    unconditionally
  - an auditor never wired to its config in one deployment, so it had never run at all
  - an aggregate roll-up reporting OK with 2 of its 5 sub-checks skipped for missing config
  - four engines forked into a second deployment, drifted behind, erroring never

None of those was a logic bug in a detector. Each was a detector that had stopped being reachable,
and unit tests did not see it because unit tests construct the world the gate expects.

SO THIS RUNS THE GATE THE WAY THE DEPLOYMENT RUNS IT, against a fixture containing a fault it
exists to catch, and asserts it refuses AND names the subject. That is a proof test, in the
functional-safety sense: you make the demand happen rather than waiting for it.

UNPROVEN IS NOT PASSING. A gate with no canary is reported as UNPROVEN and counted separately. A
liveness harness that quietly skipped what it could not test would be the very defect it exists to
find.

Canaries are declared in a manifest (`--manifest`, default `config.example/gate-canaries.yaml`):

    - gate: skill-refs-lint          # engine name, as the dispatcher knows it
      args: ["--check"]              # how the deployment invokes it
      fixture: skill-refs            # directory under the fixture root
      expect_exit: 1                 # what refusal looks like
      expect_names: ["ghost.sh"]     # substrings that MUST appear in the output

Exit: 0 every declared canary fired correctly
      1 at least one gate FAILED to fire, or fired without naming its subject
      2 NOT CONFIGURED (no manifest)
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def _load_manifest(path):
    try:
        import yaml
    except ImportError:
        sys.stderr.write("gate-liveness: pyyaml required to read the canary manifest\n")
        sys.exit(3)
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or []


def _gates_with_a_check():
    """Every engine exposing a --check gate, so coverage is measured against reality.

    Read from the engines themselves rather than from a list, because a hand-maintained list of
    what needs proving is one more thing that can silently fall behind what exists.
    """
    out = []
    for fn in sorted(os.listdir(HERE)):
        if not fn.endswith(".py") or fn.startswith("_"):
            continue
        try:
            with open(os.path.join(HERE, fn), encoding="utf-8", errors="replace") as fh:
                if '"--check"' in fh.read():
                    out.append(fn[:-3])
        except OSError:
            continue
    return out


def run_canary(c, fixture_root, timeout=180):
    """Run one gate against its planted fault. Returns (state, detail)."""
    gate, args = c.get("gate"), list(c.get("args") or ["--check"])
    script = os.path.join(HERE, c.get("engine") or f"{gate}.py")
    if not os.path.isfile(script):
        return "ERROR", f"engine file not found: {script}"
    fixture = os.path.join(fixture_root, c["fixture"]) if c.get("fixture") else None
    if fixture and not os.path.isdir(fixture):
        return "ERROR", f"fixture directory missing: {fixture}"

    env = dict(os.environ)
    for k, v in (c.get("env") or {}).items():
        env[k] = v.replace("{fixture}", fixture or "").replace("{root}", ROOT)
    argv = [a.replace("{fixture}", fixture or "").replace("{root}", ROOT) for a in args]

    try:
        r = subprocess.run([sys.executable, script] + argv, capture_output=True, text=True,
                           env=env, timeout=timeout, errors="replace")
    except subprocess.TimeoutExpired:
        return "FAIL", f"timed out after {timeout}s"

    want = int(c.get("expect_exit", 1))
    blob = (r.stdout or "") + (r.stderr or "")
    if r.returncode != want:
        # THE headline failure: the gate saw a planted fault and did not refuse.
        return "DEAD", (f"exit {r.returncode}, expected {want}. The gate did not refuse a fault it "
                        f"exists to catch.")
    missing = [n for n in (c.get("expect_names") or []) if n not in blob]
    if missing:
        # It refused, but a refusal nobody can act on is the other half of the same defect.
        return "MUTE", f"refused correctly but never named: {missing}"
    # "refused with exit 0" is a contradiction, and this engine's whole product is a verdict a
    # person will quote. An informational engine is expected to exit 0 and still name what it
    # found; a gate is expected to refuse. Say which happened. Issue #52.
    verb = "refused" if r.returncode else "reported"
    return "LIVE", f"{verb} with exit {r.returncode} and named its subject"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", default=os.path.join(ROOT, "config.example",
                                                       "gate-canaries.yaml"))
    ap.add_argument("--fixtures", default=os.path.join(HERE, "fixtures", "canaries"))
    ap.add_argument("--check", action="store_true", help="Exit 1 if any declared canary fails.")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if not os.path.isfile(args.manifest):
        sys.stderr.write(f"gate-liveness: NOT CONFIGURED (no manifest at {args.manifest})\n")
        return 2

    canaries = _load_manifest(args.manifest)
    # Match on BOTH the dispatcher name and the engine filename: a canary declared as `ref-audit`
    # covers `vault-ref-audit.py`, and counting those as two gates would overstate the gap.
    declared = set()
    for c in canaries:
        declared.add(c.get("gate"))
        eng = c.get("engine")
        if eng:
            declared.add(eng[:-3] if eng.endswith(".py") else eng)
    all_gates = _gates_with_a_check()
    unproven = [g for g in all_gates if g not in declared]

    results = []
    for c in canaries:
        state, detail = run_canary(c, args.fixtures)
        results.append({"gate": c.get("gate"), "state": state, "detail": detail})

    bad = [r for r in results if r["state"] in ("DEAD", "MUTE", "FAIL", "ERROR")]

    if args.json:
        json.dump({"engine": "gate-liveness",
                   "counts": {"declared": len(results), "live": len(results) - len(bad),
                              "failed": len(bad), "unproven": len(unproven),
                              "gates_total": len(all_gates)},
                   "results": results, "unproven": unproven}, sys.stdout, indent=1)
        print()
    else:
        for r in sorted(results, key=lambda x: (x["state"] != "LIVE", x["gate"] or "")):
            print(f"  [{r['state']:5}] {r['gate']:24} {r['detail']}")
        if unproven:
            print(f"\n  UNPROVEN ({len(unproven)}): no canary declared, so nothing is known about "
                  f"whether these still fire:")
            for g in unproven:
                print(f"    - {g}")
        print(f"\ngate-liveness: {len(results) - len(bad)}/{len(results)} declared canaries live; "
              f"{len(unproven)} of {len(all_gates)} gates UNPROVEN.")
        print("  UNPROVEN is not passing. It is the state this engine exists to make visible.")
    return 1 if (bad and args.check) else 0


if __name__ == "__main__":
    sys.exit(main())
