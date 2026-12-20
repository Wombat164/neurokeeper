# ADR-0007: every engine accounts for what it was asked to do

Status: proposed, 2026-12-20. Issue #54.

## Context

Engines report what they did and stay silent on what they were asked to do. Four defects in one week were one
defect: a cap of 25 that silently dropped 183 eligible documents; a declined format recorded with no count and no
name; a summary saying 12 over a list of 4, with no way to tell a scoping difference from a bug; and an audit script,
written to measure the first defect, that sampled from a pool three quarters of which were never candidates. The
last one was made inside the instrument built to catch the mistake, by someone looking for it. Discipline did not
survive contact with the problem, so a convention is not enough.

The mechanism exists: `scripts/_coverage.py` holds a per-stage `Ledger` with the invariant
`scope == examined + skipped`, and three kinds of skip that must never be merged:

- **limit**: a cap, timeout or budget stopped work that was otherwise eligible (raise it and the work happens);
- **declined**: eligible, but could not be processed (unsupported, unreadable, refused by policy);
- **not-a-candidate**: never in this stage's population (filtered upstream). Not a gap; counting it as one is the
  fourfold inflation above.

Two engines use it (`graph`, `pattern-liveness`). Of the 28 built-in engines, 20 have a code path that caps, limits
or skips items. What is missing is the rule that makes the rest adopt it, and a check that the rule holds.

## Decision

1. **Every engine declares its coverage in its header**: `# @coverage: ledger` when it narrows its input in any way
   (a cap, a filter, a skip, a format it declines), or `# @coverage: none (<why>)` when it examines everything it
   is given, with the reason (for example `none (reads one file)`). The value is read like every other header, so
   `--info` and the capability registry show it.
2. **An engine that declares `ledger` reports it in every output mode**:
   - `--json` carries `"coverage": [ledger.to_dict(), ...]`, one entry per stage;
   - the text report ends with `render_line()` per stage, on every run, whether or not anything was skipped (an
     opt-in nobody remembers to pass is indistinguishable from no processing);
   - a ledger that does not balance is an engine error (exit 2 with the stage named), never a smaller number.
3. **The contract is tested, not asked for.** A test reads every engine's header: a missing `@coverage` fails. For
   each engine declaring `ledger`, a fixture run with `--json` must return a `coverage` list whose every stage
   balances and names a reason for every skip. An engine that skips and does not say so fails its own contract.
4. **Roll-out in order of harm**, one merge request per batch, each with its fixture:
   1. engines whose numbers people quote or gate on: `doctor`, `ref-audit`, `memory-consolidate`, `egress-gate`,
      `custody-audit`, `path-audit`, `gate-liveness`;
   2. engines that write: `relink`, `frontmatter-fix`, `name-reconcile`, `set-note-type`, `tag-reconcile`;
   3. the rest.
   Until an engine is converted it declares `# @coverage: pending`, which the test accepts and the registry lists,
   so the gap is visible and shrinks rather than hiding.
5. **Principle P10** is added to `docs/principles.md`: "A result with no denominator is not a result", enforced by
   the test in point 3.

## Consequences

- Reports get one line longer per stage. That line is the point: it is what lets a reader tell 25 of 25 from 25 of
  208.
- Composed results (doctor) aggregate the stages of the engines they run, so a skipped check can never read as a
  passing one.
- A third-party engine on `NEUROKEEPER_ENGINE_PATH` is not held to the test, but `--info` shows whether it declares
  coverage, and `pending` or nothing at all is visible to whoever calls it.
- The cost is real: 26 engines to convert, each with a fixture. The order above puts it where a wrong number costs
  most.

## Not decided here

- Whether `limit` skips should change an engine's exit code. Today a cap is informational; making it a finding is a
  per-engine choice, recorded when that engine converts.
- A machine-readable coverage stream for CI dashboards beyond `--json`.
