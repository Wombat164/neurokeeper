# Changelog

All notable changes to neurokeeper are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/), and the project uses semantic versioning.
Full per-release notes: https://github.com/Wombat164/neurokeeper/releases

## [Unreleased]

## [0.14.1] - 2026-12-30

### Fixed
- **gate-liveness no longer reads a crash as a refusal.** A gate that ends in a traceback is ERROR with its last line,
  not MUTE or LIVE. Every canary now runs on its own copy of its fixture, so two runs at once cannot replace each
  other's output, which failed now and then on Windows.

## [0.14.0] - 2026-12-20

### Added
- **`neurokeeper <engine> --info` and `neurokeeper --search "<task>"`** (#82). Every engine, external ones included,
  describes itself from its header and docstring without running; search ranks engines for a task in plain words
  (BM25, no model). egress-gate gained its missing `@capability` header, and the capability registry is regenerated
  (it lacked ten engines that carry headers).
- **gate-liveness proves git-state gates** (#52). A canary may declare `setup` commands that plant its fault in a
  scratch repository at run time, with git's global config switched off; a failed setup is ERROR, never DEAD. New
  canaries for hooks-audit, path-audit and custody-audit: UNPROVEN drops from 7 of 13 gates to 4.
- **env-doctor names the branch the engines run from** (#81): `engine source: PATH on branch B, N behind U, M ahead
  (as last fetched), working tree clean|dirty`, with advice when the checkout is not on the default branch or is
  behind it. Offline: it never fetches. An `unknown engine` error adds the same line when the checkout is behind, as
  the engine may exist upstream.
- **hooks-audit notes harness hooks that swallow their own failure** (#83). For each Python script an agent
  harness's `.claude/settings*.json` hook runs, a broad `except` that exits 0 without a word is reported as a
  `silent-failure` note (advisory, never a finding): a guard that could not run otherwise looks like one that found
  nothing. The advice is to keep exit 0 and print one line saying why.

### Changed
- **ref-audit counts targets outside the collection apart** (#63). URLs, `file:///` URIs, UNC and drive paths and
  other schemes are `external_refs`, with a count per kind, instead of being dropped (or, for UNC paths, counted as
  broken). `broken_links` keeps its meaning and gains a per-folder breakdown. Both stay informational.

### Fixed
- **`kebabify` folds diacritics instead of dropping them** (#85). `name-reconcile --mode kebab` proposed
  `runion-quipe` for "réunion équipe"; it now proposes `reunion-equipe` (`ß` becomes `ss`, `æ` becomes `ae`, and so
  on). Only future proposals change; renames already applied stay as they are.
- **egress-gate passes a push with nothing new, and scans annotated tags** (#75). Pushing a tag for a commit the
  remote already has was blocked as "nothing to scan"; it now passes and says so. An annotated tag's message and
  tagger are scanned like a commit's. The pre-push hook no longer calls every refusal a denylist hit: the gate's own
  reason stands above its line.
- **custody-audit tests no longer depend on a local push** (#79). They set the remote-tracking ref directly, and the
  test helper fails loudly when a setup git command fails, so a broken fixture never reads as an engine defect.

## [0.13.0] - 2026-12-20

### Added
- **`relink`, a new engine that repairs wikilinks pointing at a renamed note** (#84). Dry run by default. A link is
  fixed only when exactly one note matches (exact title or alias, then a normalised match on stem, title or alias);
  `[[Old]]` becomes `[[new-stem|Old]]`, so the rendered text stays. Code, inline code and frontmatter are never
  touched, and forbidden zones are honoured.
- **`registry-generate` reads `HARNESS_SCAN`** (#80): a consumer names the folders to scan, so it can use the engine
  as it is instead of forking it.
- **Every release carries three bills of materials** (CycloneDX 1.6): an SBOM of the wheel and its locked runtime
  dependencies, a CBOM and an AIBOM. The release workflow builds them without a write token, verifies them with
  `tools/bom.py verify`, and attaches them to the GitHub Release. neurokeeper uses SHA-256 only as a content hash and
  calls no AI service, so the CBOM and AIBOM state that the product has none. `python tools/bom.py check` runs in CI so
  that stays true (#88).

### Changed
- **Faster CI** (#88): hash-locked CI requirements with pytest-xdist (`-n auto --dist loadgroup`), pip cache, a timeout on
  every job, superseded pull-request runs cancelled, and a small matrix on pull requests (each OS on Python 3.13, the 3.9
  floor on Linux). Pushes to `main`, tags, the merge queue and the weekly schedule run the full matrix. Job names are unchanged.

### Fixed
- **The Windows bootstrap works on a bare machine.** On a bare Windows 11 (Windows Sandbox) it installed nothing:
  without winget it stopped with a raw error; with winget every install failed on the Microsoft Store source and the
  script still exited 0; the Store's `python.exe` stub counted as Python; and the docs started it with `pwsh`, which a
  bare Windows lacks. It now runs on Windows PowerShell 5.1, installs winget when it is missing, installs from the
  winget source only, checks every install, and exits 0 only when python, git and node work (else it lists what is
  missing with the command for each). The runbook starts Windows from a ZIP download. CI never saw this because its
  image has every tool preinstalled: `tests/test_bootstrap_bare_windows.py` checks the script everywhere, and
  `bootstrap/test/sandbox/start-sandbox.ps1` reruns it on a bare Windows in Windows Sandbox.

## [0.12.1] - 2026-11-29

### Fixed
- **`ref-audit` no longer collects links from inline code or `~~~` fences** (#71). A note that documents link
  syntax ("validate every generated `[[wikilink]]`") was reported as a broken link. Code inside a link's own
  anchor text still counts, so `[[note#Using `init` safely]]` resolves.
- **`ref-audit` audits attachment folders as link targets, not sources** (#72). Saved web pages in an
  attachments folder flooded `broken_links` with root-relative paths and the orphan count with pages nobody
  links to. Default: the vault's own `VAULT_SCAN_EXCLUDE` folders that the audit still walks; override with
  `VAULT_REFAUDIT_SOURCE_EXCLUDE`. The report states `sources` and `source_excluded`, so two engines that count
  different populations say so. On a real 580-note vault: broken links 245 to 83, orphans 247 to 156.
- **`hooks-audit` reports a fallback dispatcher as information, not as shadowed** (#73): a `.git/hooks` script
  whose only line hands off to `<core.hooksPath>/<name>` keeps fresh clones gated. One that points at a missing
  hook is the new finding `fallback-broken`.

## [0.12.0] - 2026-11-29

### Changed (release preparation)
- **Everything is opt-in in `bootstrap.ps1`** (`-WithEverything` or `NEUROKEEPER_WITH_EVERYTHING=1`): an
  operator convenience, never a dependency of the engines.
- **`THIRD-PARTY-LICENSES.md` names the optional extras**, including the two copyleft ones (PyMuPDF,
  AGPL-3.0; extract-msg, GPL).
- **Line endings are LF by default** (`.gitattributes`); extensionless hooks committed with CRLF broke on
  Linux and macOS.
- **`tools/lexicon.deny.hashes` is no longer published.** Unsalted hashes of single words are a dictionary
  away from the words; keep a hashed denylist private or key it.
- **ADR-0004 refuses DLP verdicts and permission vocabulary**: engines detect shapes, policy belongs to the
  system that answers for it.

### Added
- **`memory-consolidate --verify-links BEFORE AFTER`.** Exits `1` if compacting an index lost any
  markdown link target, naming each one. Needs no memory store, so it works on an index kept
  anywhere. This splits an operation that was being done entirely by hand: **which hook survives a
  compression is editorial**, and no engine should arbitrate it, but **whether a pointer survived is
  not a judgement**. An index is a link table, and a lost target removes a memory from reach while
  the file still looks healthy and gets *smaller*, which reads as progress. Duplicate targets are
  counted rather than set-deduped, because a target listed twice and kept once has also lost a
  pointer; additions are reported and do not fail. The hand-rolled version this replaces matched
  bare `(...)` groups, so it read ordinary parenthetical prose as a link target and refused six
  correct rewrites. Scope is stated rather than implied: it sees inline `[text](target)` links only
  (images included); reference-style links and `[[wikilinks]]` are invisible to it, so the output
  names the link count it worked from and a 0-link "pass" is visible for the vacuous claim it is.
  An unreadable or non-UTF-8 file exits `3` (unreachable), never a verdict.
- **`memory-consolidate --help` / `-h`.** Prints the modes, options and exit codes, and needs no
  store: the moment you most need help is when the engine is refusing to run.
- **`memory-consolidate --lint` reports the link-markup floor** when the index is over its byte
  target, and says `UNREACHABLE by compression` when the links alone already exceed it. A 188-link
  index carries roughly 14KB of link markup before a word of hook text, so a 17.5KB target leaves
  about 19 characters per entry. Past that point "compress" means "delete knowledge", and a linter
  that says it every run is a linter that gets switched off. Demotion to an `archive-*` index is the
  lever there, and it is the operator's call, not a byte threshold's.

- **`parse_denylist`, `compile_denylist`, `dead_patterns` exported from `neurokeeper.lib`.** A
  denylist is read by the tool that ENFORCES it and the tool that AUDITS it, and those two must
  never parse differently. `denylist-audit` had the only correct parser and kept it private, so a
  consumer wrote its own.

  That consumer's parser did not strip the trailing `# example:` comment this format requires. When
  the list was annotated per the audit's own rule, the comment was compiled INTO every pattern and
  the enforcing gate silently stopped matching anything, while the audit reported all 142 entries
  live. The failure is invisible in exactly one direction: the optimistic tool is the one reporting.

  `compile_denylist` returns `[(compiled, source)]`, which is the shape an enforcing gate wants, so
  no consumer needs to re-derive which part of a line is the pattern. This is the how-to's own rule
  applied to itself: a helper an engine had to re-implement is a core bug.

### Changed
- **`memory-consolidate --check` and `--terse` carry the `--lint` finding count.** They reported
  only the defects they themselves counted, so `--check` printed `memory OK: 21KB, 0 defects` on a
  file for which `--lint`, in the same state, printed two cap breaches and 17 findings. Both were
  accurate about their own scope and the pair was useless: `--check` is the mode wired into
  automated health reporting, so its verdict is the one that gets seen. **Exit codes are
  unchanged**, index shape stays advisory. What a health line may claim is a separate question
  from what it is entitled to fail on. The count covers everything `--lint` reports as a finding:
  caveman shape findings plus size-target breaches. Counting only the shape findings would have
  left the original disagreement alive in a narrower form (an 18KB caveman-clean index claiming
  `0 defects` with no note while `--lint` reports a target breach on the same file).

### Fixed
- **`memory-consolidate` refuses unknown options instead of ignoring them.** `--help` used to fall
  through the argv loop and run the DEFAULT REPORT, and so did any typo: `--lnt` printed a full,
  healthy-looking analysis. A mode flag that is silently ignored is worse than one that does not
  exist, because its output is indistinguishable from success. Unknown options and stray positional
  arguments now exit `2` and name the offending word.
- **The doctor run-receipt could name a version other than the one that ran.** `_version()` preferred
  installed distribution metadata over the adjacent `pyproject.toml`. An EDITABLE install serves code
  straight from the checkout while pinning the version recorded at `pip install` time, so bumping the
  version and running the engine produced a receipt naming the PREVIOUS release while executing the
  new code. Observed doing exactly that, one release after the fact.

  A pyproject beside the engine now wins, because it means we are running from a checkout. Nothing
  changes for a wheel install, where no adjacent pyproject exists and the metadata is authoritative.
  The receipt exists to answer "what produced this report", and one that can name the wrong version
  is worse than none, because it is trusted.

## [0.11.2] - 2026-08-17

Three correctness fixes, all found by RUNNING the engines against a real collection rather than by
reading them. Two of the three were caught because an output contradicted itself or contradicted the
docstring above it.

### Fixed
- **`ref-audit`: a version number at the end of a note name was treated as a file extension.**
  `os.path.splitext` splits at the last dot unconditionally, so `SPF V9.0` yields ext `.0`, and the
  guard deciding whether that is really an extension accepted any alphanumeric run of 1-8
  characters. Every link to a note whose name ENDS in a version resolved to nothing.

  It was found the way this class should be found: the report contradicted itself. One note was
  listed as an orphan (no inbound links) AND as the target of 22 broken links, in the same run.

  An earlier fix targeted this same class but only covered a dot in the MIDDLE of a name, which the
  length bound already caught. The docstring above the guard claimed the case was handled.

  The rule is now "alphanumeric AND not purely numeric", not the tempting "must begin with a
  letter": `.7z` and `.3gp` are real extensions. The collection where this surfaced has no
  digit-leading extensions, so the easy fix would have looked correct there and quietly broken
  someone else's vault. Measured on that collection: broken links 2988 -> 2940, orphans 1666 ->
  1659.

- **`correlate --list-records` ignored `IDENTIFIER_REGISTER`.** The rest of the engine honours it;
  the index dump accepted only `--register` and errored when the env var alone was set. A correctly
  configured site therefore got record-number scoring during correlation and "needs --register with
  `identifier_patterns`" from the dump, which reads as "my register is broken" rather than "pass it
  twice". The flag still wins where both are given, and an unconfigured run still REFUSES rather
  than printing an empty index: "0 record identifiers" and "this collection has none" must not look
  alike.

- **`compile_patterns` promised bad entries were skipped and crashed on one.** It caught `re.error`
  only. A spec with a misspelled key leaves the pattern `None`, and `re.compile(None)` raises
  `TypeError`, so a single typo'd entry sank the whole run. Found by making that exact typo in a
  test fixture. The skipped entry is now named in the warning, because an unnamed skip is a silent
  loss.

## [0.11.1] - 2026-08-17

### Fixed
- **`_ingest_core` raised `TypeError` on import under Python 3.9**, the floor this package
  advertises. `datetime | None` in a signature is evaluated at import time and PEP 604 needs 3.10;
  `from __future__ import annotations` makes it a string. Every consumer on the advertised floor got
  an unusable module, so 0.11.0 is broken there and this release replaces it.

  The interesting part is how it shipped. The local suite passed (a newer interpreter), review
  passed, and the 3.9 rows of the CI matrix failed in plain sight -- read from a truncated view of
  the check list and merged as green. A rule that only one machine in the fleet can check is not a
  rule anyone can follow.

### Added
- **`tests/test_python_floor_syntax.py`: the floor is checkable on whatever interpreter you have.**
  An AST walk reports `X | Y` annotations evaluated at import in modules without the `__future__`
  import, so it fails on 3.14 exactly as it would on 3.9. The floor is READ from `requires-python`
  rather than hard-coded, and the gate is proved able to fire against a planted offender -- while
  staying quiet on value-level `a | b`, because a noisy gate is an ignored one.

## [0.11.0] - 2026-08-17

The release where the library stopped being read-only. Every item below was extracted from a private
consumer that had been carrying it, which is the second half of paying the core back that 0.10.0
started. The theme running through all of it: a primitive whose load-bearing property fails SILENTLY
when someone re-implements it, and therefore has to be exported rather than described.

### Added
- **`content_hash`, `normalise_marking`, `load_forbidden_zones`.** Small primitives with sharp
  edges, each carrying one property that fails SILENTLY when lost.

  `content_hash` separates its parts with a NUL, without which `("ab","c")` and `("a","bc")` hash
  identically and an idempotency ledger treats one item as a re-import of another.

  `normalise_marking` folds `TLP: Amber`, `tlp:amber` and `TLP  :  AMBER` to one form. A policy
  comparing raw strings treats those as three markings, which is how a rule permitting one quietly
  fails to permit the others.

  `load_forbidden_zones` completes a surface that shipped half-built: `in_forbidden_zone` and
  `safe_write(zones=...)` both existed with no way to LOAD a zones file, so every consumer parsed
  it themselves, and the parse is where the trap is. A rationale may follow the path after a single
  space, because zone paths contain single spaces; take the whole line as the path and every prefix
  match fails, which silently disables the entire write-ban while the loader still reports the
  right number of zones. A ban that is loaded, counted and inert is worse than one that is absent.

- **`_config.py`: layered configuration, engine defaults with a site config merged over them.**
  Every engine here ships defaults and lets a site override them, and each had grown its own way of
  doing it. Five functions that looked separate are one mechanism: read a YAML config, compile its
  patterns, merge them over defaults, and name the offending key in every complaint.

  ADDITIVE BY DEFAULT, because the common intent is "also match this", and a merge that silently
  discarded the built-ins would disable checks the engine advertises while reporting success.
  Replacement exists and must be asked for.

  EVERY COMPLAINT NAMES ITS KEY. The `where` argument threaded through all five is the whole
  design, tedious as it is at each call site: "bad regex" is a fact, "in people.members.vip: bad
  regex" is actionable.

  The failure it prevents is a typo'd section that silently does nothing. A config read, ignored
  and never mentioned is indistinguishable from one that worked, and the operator finds out when
  the rule they wrote never fires.

- **The Item contract and its projections**: `ITEM_FIELDS`, `make_item`, `correlation_envelope`,
  `read_gate_frontmatter`. One shape for "something ingested from outside", plus the projections
  that turn it into what a particular consumer wants.

  `correlation_envelope` matters most: it is the INPUT CONTRACT OF `correlate`, and it lived in a
  private consumer. Anyone using the published engine had to reverse-engineer the envelope from
  prose, and every new source reader was free to invent its own, which a correlation engine cannot
  distinguish from a worse corpus.

  It carries a MEASURED NEGATIVE RESULT, kept because the intuition it refutes is a good one:
  qualifying an item's title with its container looked like free retrieval signal and measured
  worse (ambiguous +7, correlated -6, anchored -1 over a 411-item corpus). Context that differs per
  chunk discriminates; a container name is identical across everything in it, so it manufactures
  ties. Pinned by a test so intuition does not undo it.

  `read_gate_frontmatter` keeps a distinction worth stating: a DETECTED MARKING IS NOT A
  CLASSIFICATION. A classification is an authority's assertion; a detected marking is a regex hit
  that fires as readily on text discussing markings as on text carrying them. Provenance and
  inherited marking stay separate fields, or a rule denying on inheritance denies everything.

- **`render_frontmatter` and `yaml_scalar`: the writer half of the frontmatter contract.** This
  library could READ frontmatter and not write it, so every engine emitting a note hand-rolled the
  other half and each copy learned the quoting edge cases separately or not at all. A parser
  without its writer is half a contract.

  The edge cases are not theoretical; both were found by emitting real note titles. A title
  carrying a control character cannot be saved by quoting, because YAML rejects the raw byte inside
  the quotes too, so whitespace folds and other C0 characters are dropped. A title starting with
  `- ` reads as a sequence entry no matter what follows, which a trigger list checking for `:` and
  friends misses.

  Output is deterministic and insertion-ordered, which is the load-bearing property: a re-render of
  unchanged input produces identical bytes, so a content hash can mean "someone edited this".
  Reorder the keys and every re-render reads as a hand-edit, which makes an idempotency ledger
  useless.

- **`report_name`: one definition of a report filename.** Three engines already agreed on
  `<engine>-[<source>-]<stamp>.<ext>`, each via its own f-string, so there was no behaviour to
  unify. What there was to unify is the ability to DRIFT: change the stamp in one and the others
  keep the old one, and a directory of reports stops sorting together with nothing reporting an
  error. Three literals is not much duplication; it is exactly enough for two to be edited and the
  third forgotten.

- **`tests/test_lib_surface_documented.py`: the documented surface is now gated.** The wiki-coverage
  gate checks CLI flags, which left the importable surface -- the one external engine authors are
  told to rely on -- unchecked, and it had already drifted. Both directions are enforced: a name
  exported and undocumented is a capability someone re-implements; a name documented and not
  exported is an `ImportError` in a consumer's repository, discovered at their runtime.

## [0.10.0] - 2026-08-17

The release where the private consumer paid the core back: three of the fixes below were found by wiring these engines into a real 3000-note collection and a real mail corpus, not by reading the code.

### Fixed
- **`safe_write` truncated the target before writing it.** It opened the destination directly, so a
  run interrupted between that and the last byte left a half-written or empty file. The engines it
  backs are bulk mutators walking thousands of notes, and the damage is to exactly the content the
  caller was trying to preserve. It now writes a temp file beside the target and `os.replace`s it,
  which is atomic on POSIX and on Windows for a same-directory rename; on failure the partial is
  removed and the original is left untouched. Verified by a test the previous implementation fails:
  the rename is made to raise and the original is asserted byte-identical.

### Added
- **`safe_write` gains `root`, `zones` and `allow_zones`**, all defaulting off so existing callers
  are unaffected. `root` makes the confinement boundary explicit instead of always the global vault,
  which is what an ingestion engine writing to a staging directory needs; `zones` refuses a write
  into a configured forbidden zone, with `allow_zones` as the deliberate override.

  Ported from a private consumer that had all three properties while this core had none of them.
  Worth stating plainly rather than quietly: the generic core was the weaker of the two
  implementations, because the private one is where the writes actually hurt.

### Fixed
- **`register-lint` reported OK over a scan of nothing.** A register that declares entities but no
  `tier_fields` names no frontmatter field, so the check watched nothing and still printed "OK:
  every declared identifier is used as the register describes (141 entities)". Found on a real
  register. It now reports NOT CONFIGURED, because a pass over nothing is the most expensive kind
  of green.
- **A central `alias -> canonical` map was ignored.** Aliases were read per entity only, so a
  register declaring them centrally lost every alias silently - and alias is the one class exact
  matching cannot see, which made the check look present while catching nothing. An alias naming a
  missing entity is now refused rather than mapped to nothing.
- **List and wikilink values were stringified and checked as single identifiers.** An empty list
  became the literal identifier `[]`, `[A, B]` became one nonexistent name instead of two real
  ones, and `[[A]]` never resolved to A. On a real 3000-note collection that was 418 findings of
  which 307 were artefacts; after the fix, 111 findings with all 95 enforceable ones unchanged. An
  empty value is ABSENT, not wrong - the same distinction the exit contract draws one layer down.
- **`register-lint` printed "this report never blocks" and exited 1 anyway.** The contradiction
  made it impossible to compose as an advisory member of an aggregate: the whole roll-up went red
  on findings the report itself calls non-blocking. Findings now exit 0 unless `--check` is passed,
  which is what turns the report into a gate.

### Changed
- **`register-lint` is composed into `doctor`** as an advisory member whenever
  `IDENTIFIER_REGISTER` is set. Identifier conformance is collection health; it contributes counts
  and can never fail the roll-up.

## [0.9.0] - 2026-08-16

Three engines that answer questions the tool could not answer before: how do I start, what stops a new contradiction entering, and what should link to what.

### Added
- **`init`** (closes #38): configure the tool for a collection, and be checkable about it. Adoption
  on an existing collection was documented; starting from nothing was not, and the result is worse
  than it looks - every engine skips cleanly when unconfigured, which is correct, so a fresh
  collection reports a clean bill of health while doing almost nothing. A newcomer cannot tell
  "correctly minimal" from "silently doing nothing", which is the same confusion between absent and
  empty that the exit contract fixes one layer down.
  It states the note count it can see **before** writing anything, because a wizard that silently
  scopes to the wrong root writes a config that reports clean forever and nobody can tell. That line
  earned itself: an early version counted the working directory instead of the collection, and the
  count is what made it visible.
  `--schema derive` drafts a schema from the vocabulary already in use - few distinct values become
  an enumerated axis, high-cardinality fields become open, since enumerating free text produces a
  schema that fails on nearly every note. Always written `provenance: harvested`, and it says in the
  file that it describes what the collection CONTAINS rather than what it should; promoting it
  silently would make this tool's reading of a collection into that collection's law. There is
  deliberately no `--register derive`, because identifiers are your canon and a tool that invents
  them has decided what they mean.
  It writes **config only** - no notes, no folders, no naming convention (ADR-0004) - prints every
  file it wrote with the variables that config needs, and ends on a real `doctor --check` rather
  than a claim of success.
- **`register-lint --guard`: the author-time guard** (closes #22). The whole-collection report never
  blocks, on purpose; this is the half that enforces, and it enforces only what your edit
  introduced. Findings on lines the change touched are reported in full with their remedy and
  block; findings elsewhere in the same document collapse to one count and do not. File-level
  scoping was too coarse for this: edit one line of a document carrying five old findings and all
  five would have been reported as yours, which is the documented way a linter gets switched off.
  `--hook` blocks with exit 2 for a `PostToolUse` hook, and is opt-in because 2 is also this
  engine's NOT-CONFIGURED code: a caller that cannot tell "blocked" from "no register configured"
  is a coin-flip. Only enforceable findings block, per ADR-0005 - stopping someone's work over an
  entry the tool merely inferred is how it loses the argument about whether it should exist.
  `--staged` / `--since` bring the same enforcement-scoping family to the report, with out-of-scope
  findings counted rather than discarded.
- **`semantic-gaps`** (closes #17): which existing notes should link to the one you just wrote.
  `ref-audit` asks whether every link resolves; this asks the question that actually costs a
  collection its value, namely whether the note you just added is connected to the notes already
  covering its subject. Structurally such a collection is perfect - every link resolves, nothing is
  orphaned - and the knowledge is still in two halves.
  It **reuses `correlate` rather than re-implementing it**. The obvious build, ranking by shared-term
  count, ranks by how common a word is: the note sharing "project" and "meeting" with everything
  outranks the one sharing a single rare identifier. A second scorer would also be a second set of
  answers to one question, and on the day they disagree neither is trustworthy.
  Already-linked notes are excluded in **both** directions, since the gap is symmetric and an engine
  that keeps suggesting what you already did teaches you to stop reading it. It never writes a link:
  a missing link is a gap someone may still find, a wrong one is an assertion the collection makes.
  Always exits 0 and stays out of the `doctor` composition, because a suggestion engine that can
  fail a health gate is one whose gate gets switched off.

### Changed
- **Enforcement scoping now has one implementation**, in `scripts/_scope.py`, used by both
  `ref-audit` and `register-lint`. It lived inside `ref-audit`, and a second copy in the guard would
  have been two engines answering "what changed" differently - which is how a pre-commit hook and
  its own CI job come to disagree about the same commit.

### Fixed
- **An untracked file was silently exempt from line-level scoping.** `git diff` reports a brand-new
  file as silence rather than as an error, so reading the empty result as "no lines changed" waved
  through the whole of the document most likely to be wrong. Untracked now means "cannot narrow",
  which is treated as every line in scope rather than none. Caught by its own test.

## [0.8.0] - 2026-08-16

The release that stops the core from being the only place an engine can live.

### Added
- **A plugin seam: engines can now live in someone else's repository.** `NEUROKEEPER_ENGINE_PATH`
  names directories the dispatcher searches, so `neurokeeper acme-owner-audit` runs an engine this
  project has never seen. It answers a question ADR-0004 kept creating: the core refuses
  domain-specific content, which left "add it upstream" as the wrong answer for most real needs and
  forking or vendoring as the worse ones. The directory is the manifest, because a name-to-path
  index file is a second surface that drifts. Only files carrying an `@capability` header register,
  so a helper module beside an engine does not become a phantom command, and a name that collides
  with a built-in is refused rather than resolved in either direction: a core engine quietly
  replaced would make every report from this tool untrustworthy.
- **`neurokeeper.lib`**, the stable import surface external engines build on, so nobody has to
  import a private `_module` that moves, or re-implement the frontmatter parse and the markdown
  walk. Divergent copies of those are exactly how two tools come to disagree about the same note.
- **External engines can join the `doctor` roll-up**, by opting in with a `@doctor: gate` or
  `@doctor: advisory` header and never automatically: being dispatchable must not mean "run this
  whenever someone asks about the health of my collection". Each engine in the report now carries
  an `origin`, because an operator reading a health summary is entitled to know whose engine
  produced which finding.
- **How-to: "Extend with your own engine"**, whose worked example is extracted from the page and
  executed by the test suite. A documented example that no longer runs is worse than none: it is a
  confident claim about the code that a reader will debug for an hour before doubting.
- **Example config for every file-shaped setting an engine reads**, plus a gate that keeps it that
  way. `custody-audit`, `vendor-audit` and the egress denylist shipped with no example between them,
  so a reader had to reverse-engineer the format from source. An engine that needs a config file
  nobody can see the shape of is an engine nobody adopts, which is the same class as an
  undocumented flag and now gets the same treatment. The denylist example is asserted to pass its
  own audit, since an example that would fail the check teaches a shape that does not work.

### Fixed
- **Two ways an external engine's failure could have been invisible**, both found by writing the
  tests. `argparse` exits 2 for an unrecognised flag and exit 2 already means NOT CONFIGURED, so an
  engine that never implemented `--check` would have been reported as a tidy skip while its entire
  subject went unchecked and the roll-up stayed green; that is now distinguished and reported as an
  error. And an engine declaring `advisory` while exiting 1 is a contract breach rather than an
  `ok`, since otherwise its only way of saying something is wrong would be swallowed by the
  participation level it declared for itself.
- **`--list` swallowed the one error discovery most needs to report.** A defensive `except
  SystemExit` meant that a `NEUROKEEPER_ENGINE_PATH` entry which does not exist produced a listing
  of the built-ins and silence about the external engines that had just gone missing, which reads
  as "you have none" rather than "your configuration is wrong".

### Changed
- **The bundled example vault now demonstrates the seam**, and CI proves it in both directions on
  every push: the external engine dispatches, composes into `doctor` tagged `origin: external`, and
  is then re-run against a shortened roster so the gate is observed FAILING. A detector only ever
  observed passing is not known to detect anything.

## [0.7.0] - 2026-08-16

### Added
- **`denylist-audit`**: audits the term list a scanning gate enforces, which nothing else did. A
  partially-listed identifier family certifies its own siblings, because the member that is caught
  is what makes the clean verdict on the others credible; given a register that check is fully
  deterministic. It also proves each entry still MATCHES something, after a real incident where
  narrowing a term produced a pattern containing a literal backspace that matched nothing at all.
  Standalone by design: it audits any term list, and composes with a scanning gate rather than
  depending on one.
- **`path-audit`**, closing the last open principle (O1, now P9). Reports what still points at a
  location the project has left: broken and stale worktrees, editable installs naming a path that is
  gone, dangling links, and a `core.hooksPath` pointing at nothing. Each finding carries its repair
  command. Prompted by renaming this repository, which silently broke both of its own worktrees.
- **Substrate awareness.** A probe reports whether the filesystem under a root can be trusted, and
  `doctor`'s run-receipt names it once per run. On synced mounts size and mtime are the sync
  client's answers rather than the author's.

### Fixed
- **`correlate`'s index cache could serve stale cards indefinitely on a synced mount.** The key was
  `(mtime, size)`; on those substrates an edited note can keep both, so the cache never invalidated
  and the run reported plausible output over an index that no longer matched the notes. The key is
  now a content hash wherever the probe distrusts metadata, and `CACHE_VERSION` is bumped because
  old entries are not comparable. Covered by a test that edits content while holding mtime and size
  fixed, and which fails against the previous behaviour.
- **The identifier register (ADR-0005)** and **`register-lint`**, its first consumer. One optional
  file at `IDENTIFIER_REGISTER` declares identifiers, their category, aliases, typed relations and
  provenance; the lint catches four classes structural validation cannot express: wrong-category,
  alias, compound and unknown. Report-only by design, because applying a new register to a mature
  collection produces hundreds of day-one findings and enforcement belongs to the diff-scoped guard.
- **`correlate` inherits a parent's matches** down `parent` edges when a register is
  configured, so an item naming a specific identifier reaches notes written at the level
  people actually write at. Scored below a direct hit and decaying with distance.
- **Provenance is the limit on enforcement**, not metadata. `decided` entries may be enforced and
  fixed; `harvested` may be enforced but never fixed, and messages hedge toward the register being
  wrong rather than the document; `inferred` is never enforced at all. Without that split, a name a
  tool invented becomes canonical by being the only spelling that passes a check, and the tool
  starts writing reality instead of describing it.
- **How-to: "Adopt on an existing collection"**, the case every actual user has and the one that
  existed only in the changelog. Someone installs on a mature collection, sees a number that looks
  like a verdict on them, and closes the terminal. The sequence that avoids that is baseline, gate
  on net-new, clear opportunistically, re-baseline and watch it shrink.
- **An `adoption:` summary line** on `ref-audit` when a baseline is in use: `N new, N baselined,
  N resolved`. One frame carrying the whole posture, that the past is not billed to you and the
  present cannot get worse.
- The quickstart demo now shows the MESSY case rather than a clean run, because a clean-vault demo
  cannot answer the objection every prospective user actually has. Every number on it comes from a
  real run over a generated 120-note collection with realistic decay: 257 findings on day one, 255
  baselined, then 2 new.
- **Wiki explanation, "Evidence and enforcement"**: the invariant every engine is shaped by, stated
  once instead of implied across an ADR, several roadmap items and one engine page. Both halves are
  load-bearing, and the second is the one usually dropped: no verdict stronger than its evidence,
  no enforcement stronger than its mandate.
- **ADR-0004, the substrate boundary**: where this project's edge falls, written as refusals. No OS
  provisioning, no generic machine-drift detection, no network fetch inside an engine (that one is
  structural: the CI-gate positioning depends on offline determinism), no scheduler introspection,
  no model-scored similarity in the core. Also records that a named market gap is not a mandate.

## [0.6.0] - 2026-08-16

### Added
- **`custody-audit`**: asks whether the substrate is actually kept, which no content check does.
  Four questions and nothing more: is each declared artifact tracked or deliberately ignored with a
  stated disposition; where the disposition is ignored-with-an-example, is there a current and
  committed encrypted counterpart; is HEAD on a declared remote (a local ref comparison, no
  network); and is this the canonical working copy. Scheduled work is checked by receipt freshness,
  never by introspecting systemd, cron or Task Scheduler.
- The quickstart demo card derives its version from the package at render time. It read
  "neurokeeper 0.4.0" while the package was at 0.6.0: `check-release` inspects prose pins and cannot
  see inside a rendered image, so the only safe version in a demo is one taken at render time.
- **`--staged`** completes the enforcement-scoping family beside `--since` and `--baseline`, on
  `ref-audit` and forwarded by `doctor`: scope findings to the git index, so a new rule reports what
  this commit introduces rather than the collection's whole history on day one. Out-of-scope
  findings are COUNTED and named (`pre_existing_out_of_scope`) rather than discarded, because a
  scoped run that prints nothing reads as a clean collection.
- **`hooks-audit`**: finds gates that look installed and do not run. Reports hooks that are
  untracked (a control only this machine has), shadowed by `core.hooksPath` (git stops reading
  `.git/hooks` once it is set, so anything left there is executable and dead), shipped but not
  wired, or pointed at a directory that is not there. Run against this repository it found its own
  staged-changes secret scan sitting shadowed in `.git/hooks`, which is now restored as a tracked
  hook that clones with the tree.

## [0.5.0] - 2026-08-16

### Added
- **`selftest`**: a negative control for the detectors themselves. Each engine ships a known-bad
  fixture and must find every defect planted in it, on demand, at the install site rather than only
  in the maintainer's CI. A fixture asserts `must_detect` AND `must_not_detect`, because a detector
  that reports everything also finds the planted defect. `--engine <name>` runs one fixture; exit 2
  means no fixture matched, which is deliberately not success. Runs in CI on every push.
- **`vendor-audit`**: reports when an upstream file MOVES underneath a copy you keep vendored on
  purpose. It never reports that the two files differ, because they always differ; that is the point
  of the copy. Reads a manifest at `VENDOR_MANIFEST` recording the upstream hash at reconciliation,
  and requires each entry to state `why_resident`. `--adopt` records a new baseline after a human
  reconciles. It deliberately does not auto-sync: pulling discards local config, pushing leaks
  consumer specifics into the core.
- **`docs/principles.md`**: the register these checks descend from, where every principle names the
  check that enforces it and an unenforced principle is listed as an OPEN ITEM rather than guidance.
- README quickstart GIF (install then `doctor`, showcasing the run-receipt) and an `example-vault`
  CI badge: a workflow runs `doctor --check` against the bundled `examples/vault/` on every push,
  dogfooding the tool and proving a clean install. The GIF is now a theme-aware SVG pair.

### Changed
- **Exit-code contract, and ADR-0002 amended to match.** `0` reached the subject (an empty subject
  is still reached), `2` NOT CONFIGURED (still a `doctor` skip, because declining a check is
  legitimate), `3` UNREACHABLE (configured and unreadable: an error that fails the roll-up).
  Previously a missing memory store exited 0, so "the path is wrong" and "there is nothing here"
  were the same signal, and `--terse` feeds a hook that stays silent on a zero exit.
- **`doctor` decides applicability by presence, not resolution.** Testing whether a configured path
  resolved meant a mistyped or moved store was reported as "required config not set", skipped, and
  rolled up green. If a value was supplied at all, the engine now runs and speaks for itself.
- **`memory-consolidate --candidates` requires a content signal.** A shared session identifier is a
  tiebreaker, never sufficient alone: two notes share a session because they share a clock, not a
  subject. On a 317-file store this moved output from 1846 pairs to 40, with the 1806 suppressed
  reported in the payload rather than dropped silently.
- **`check-release` reads the version references a human copies** (a pre-commit `rev:`, a workflow
  `uses:` ref, a status line) across README, `docs/` and `wiki/content/`. Prose that merely mentions
  a version is not a pin; changelog, ADR and roadmap files are skipped by name; a single line can be
  exempted with `<!-- pin-ok -->`. A pin whose tag does not exist yet prints a NOTE rather than
  failing, because bumping docs before tagging is the normal release order.
- Brand: new mark and wordmark, a tagline, and theme-aware README imagery.

### Fixed
- `memory-consolidate` raised `KeyError` on a store that exists but has no index file. An empty
  store is a legitimate new collection and now reports normally on exit 0.

## [0.3.5] - 2026-07-04

### Added
- Reusable audit substrate (`scripts/_audit.py`): an append-only, hash-chained log any mutating engine
  can write to for a tamper-evident record of what it applied, where each entry chains the prior one's
  hash so a silent after-the-fact edit or reorder is detectable. `frontmatter-fix --apply --audit-log
  <file>` is the first consumer. This is the audit-substrate half of R13; the memory-specific apply
  primitives (archive / merge / demote) are a scoped follow-up.
- `memory-consolidate --candidates`: deterministic MERGE and CONTRADICTION candidate detection over the
  memory store (filename-stem token overlap or a shared `originSessionId` for merges; feedback-rule pairs
  with a shared domain keyword plus opposite stance words for contradictions). A narrowing pre-filter for
  a gated judge, the same deterministic-first shape as the tag fuzzy-gate, on memory files. (Roadmap R14.)
- Findings IR + SARIF: `ref-audit --sarif` emits SARIF 2.1.0 (GitHub code-scanning) through a canonical
  Findings IR (`scripts/_findings.py`: `engine` / `rule` / `severity` / `path` / `line` / `message` /
  `fingerprint`), the single seam that future output formats (JUnit, a Bases view) render over instead
  of per-engine serializers. Composes with `--since` / `--baseline`; reuses the baseline fingerprints as
  SARIF `partialFingerprints`. (Roadmap R16.)
- `ref-audit --baseline <file>` / `--write-baseline <file>`: adopt the tool on a dirty vault by
  accepting the current findings as a baseline, then reporting (and gating `--check` on) only NET-NEW
  debt. Findings are fingerprinted by semantic identity (a broken link keys on its missing target, not
  the source path), so a note rename does not resurrect the baseline; the output nags with how many
  baselined findings are now resolved, so the baseline shrinks instead of ossifying. (Roadmap R19.)

## [0.3.4] - 2026-07-04

### Added
- `doctor` run-receipt: every run emits a `receipt` (`tool` / `version` / `root` / `files_scanned` /
  `engines_run` / `duration_ms`) in `--json` and as the human report's header line, so a wrong-root or
  0-file run fails loudly instead of passing as a silent green. (Roadmap R18.)
- `ref-audit --since <git-ref>` (and `doctor --since`, forwarded): report only findings for notes
  changed since a git ref, narrowing the `--check` gate to the diff for pre-commit / CI. The scan stays
  graph-global (a renamed target can break backlinks in unchanged files); only the surfaced findings and
  the gate are scoped. A bad ref or non-git tree exits 2 rather than silently scanning the wrong scope.
  (Roadmap R15.)

## [0.3.3] - 2026-07-04

### Added
- R20 wiki-coverage gate (`tests/test_wiki_coverage.py`): a deterministic test that fails CI when a
  user-facing engine or flag is missing from the wiki reference catalog, deriving ground truth from
  `cli.py`'s dispatch map and each engine's declared flags. Escape hatches: `INTERNAL` (plumbing
  subcommands) and `IGNORE_FLAGS`.
- Community-health files: `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1),
  issue templates, pull-request template, and `THIRD-PARTY-LICENSES.md`.
- PyPI distribution under the natural name `neurokeeper`, published via Trusted Publishing (OIDC,
  no stored tokens) on a published GitHub Release. Install with `pipx install neurokeeper` or run
  one-shot with `uvx neurokeeper`.

### Fixed
- `frontmatter-lint` / `taxonomy-inventory` (#3, secondary): the shared `md_files()` walker now skips
  dot-prefixed directories (`.obsidian`, `.git`, tool caches) the way Obsidian does, so notes under
  `.extractor_cache/` etc. no longer inflate `no_fm` and other counts. The #2 dot-dir skip had landed
  only in `ref-audit`'s own walk; this moves it into the shared walker for every consumer.
- Documented three flags that the coverage gate surfaced as undocumented: `name-reconcile --under`
  and `--no-exclusions`, and `frontmatter-fix --dates`.
- Corrected docs that wrongly stated the PyPI name `neurokeeper` was taken (it is unregistered and
  free); removed the obsolete "rename the distribution" guidance from RELEASING.md.

### Changed
- README refreshed (centered header, badges, nav, ASCII-clean prose); documentation version pins
  bumped to v0.3.2.

## [0.3.2] - 2026-07-04

### Added
- `memory-consolidate --lint` (R11): an advisory index compression + size-cap + link-integrity check
  for the always-loaded entrypoint index (200-line / 25KB cap, with headroom targets and context-aware
  exclusion of wikilink targets and backtick paths). Never blocks (exit 0).

### Fixed
- `frontmatter-lint --json` (#3): off-vocabulary paths now live at `offvocab.<field>.<value> = [paths]`
  (per value; count is the list length), and each value is the note's relpath. v0.3.1 emitted the
  containing directory, which was not actionable.

## [0.3.1] - 2026-07-04

### Fixed
- `ref-audit`: skip dot-prefixed directories by default (Obsidian semantics), so tool caches no longer
  inflate the orphan / dead-end / isolated counts (#2).
- `frontmatter-lint --json`: emit a `files` block with per-finding paths, actionable without a second
  pass (#3).
- `config.example`: `memory_bytes_budget` corrected to 25000, the real index load cap (#4).
- `memory-consolidate`: `BYTES_BUDGET` recalibrated from 45000 to 25000.

### Added
- Obsidian integration guide (`docs/obsidian-integration.md`) mapping each backend seam
  (LINK / METADATA / TAGS / STORE / GUARD) to the Obsidian adapter; the core stays backend-agnostic.
- Dependabot: weekly grouped pip + github-actions updates.

## [0.3.0] - 2026-06-28

### Changed
- Project renamed to **neurokeeper** (the prior name was taken on PyPI/npm and saturated on GitHub; a
  `vault*` name would have tied the project to Obsidian, against the backend-agnostic design). No
  functional changes in this release: the package, CLI command, plugin, and docs URLs were renamed.

## [0.2.2] and earlier

The earlier release line. See the GitHub releases for details.

[Unreleased]: https://github.com/Wombat164/neurokeeper/compare/v0.3.5...HEAD
[0.3.5]: https://github.com/Wombat164/neurokeeper/releases/tag/v0.3.5
[0.3.4]: https://github.com/Wombat164/neurokeeper/releases/tag/v0.3.4
[0.3.3]: https://github.com/Wombat164/neurokeeper/releases/tag/v0.3.3
[0.3.2]: https://github.com/Wombat164/neurokeeper/releases/tag/v0.3.2
[0.3.1]: https://github.com/Wombat164/neurokeeper/releases/tag/v0.3.1
[0.3.0]: https://github.com/Wombat164/neurokeeper/releases/tag/v0.3.0
