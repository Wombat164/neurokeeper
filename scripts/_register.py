#!/usr/bin/env python3
# @capability:  register-lib
# @portability: L1a-generic
# @status:      library
"""Shared loader for the identifier register (ADR-0005).

One file, three consumers: the conformance lint, the author-time guard, and correlate's parent
inheritance. This module owns loading, validation and the provenance rules, so the three cannot
drift into disagreeing about what an entry means.

The provenance rules are here rather than in each consumer on purpose. `source` is the LIMIT ON
ENFORCEMENT, and a limit re-implemented three times is a limit that will be applied twice.
"""
import os

import _env

try:
    import yaml
except ImportError:                                     # pragma: no cover
    yaml = None

SOURCES = ("decided", "harvested", "inferred")

# What each provenance class permits. Read these as a single table rather than as scattered ifs:
#   enforce  may a guard BLOCK on it
#   fix      may a fixer rewrite a document toward it
#   assert_  may a message state the document is wrong, rather than hedging toward the register
ENFORCEMENT = {
    "decided":   {"enforce": True,  "fix": True,  "assert_": True},
    "harvested": {"enforce": True,  "fix": False, "assert_": False},
    "inferred":  {"enforce": False, "fix": False, "assert_": False},
}


class RegisterError(Exception):
    """The register was named and could not be used. Never swallowed into an empty register."""


def register_path():
    """The register path, or "" when the setting is unusable rather than merely absent.

    A value carrying an unexpanded `${VAR}`, or naming a file that is not there, is treated as
    unset. It used to be passed through to the loader, which then failed and left the caller
    reporting an empty index. An empty index and a collection with no records look identical in
    every downstream report. See issue #51.
    """
    # must_exist=False is deliberate and was learned by breaking a test. Two cases that look
    # alike are not alike:
    #   an unexpanded ${VAR}  -> the setting was never really made, so treat it as unset;
    #   a real path that is not there -> the setting WAS made and is WRONG, and this module's
    #   contract is that a register named and unusable raises rather than degrading to empty.
    # Defaulting must_exist=True here silently converted the second case into the first, which is
    # the very silent-empty-index failure issue #51 exists to prevent, introduced backwards.
    return _env.env_path("IDENTIFIER_REGISTER", default="", must_exist=False) or ""


class Register:
    def __init__(self, data, path):
        self.path = path
        self.tiers = list(data.get("tiers") or [])
        self.tier_fields = dict(data.get("tier_fields") or {})
        self.entities = {}
        self.alias_to_id = {}
        raw = data.get("entities") or {}
        if not isinstance(raw, dict):
            raise RegisterError("entities: must be a mapping of identifier -> {tier, source, ...}")
        for ident, body in raw.items():
            body = body or {}
            src = body.get("source")
            if src not in SOURCES:
                raise RegisterError(
                    f"entity {ident!r}: source must be one of {', '.join(SOURCES)}, got {src!r}. "
                    f"Provenance is the limit on enforcement (ADR-0005), so an entry without it "
                    f"cannot be weighted and is refused rather than assumed decided.")
            tier = body.get("tier")
            if self.tiers and tier not in self.tiers:
                raise RegisterError(f"entity {ident!r}: tier {tier!r} is not in the declared tiers "
                                    f"{self.tiers}")
            self.entities[str(ident)] = {"tier": tier, "source": src,
                                         "aliases": list(body.get("aliases") or [])}
            for a in self.entities[str(ident)]["aliases"]:
                self.alias_to_id[str(a).lower()] = str(ident)
        # A register may also declare aliases centrally, as one `alias -> canonical` map, rather
        # than per entity. Both shapes are real: per-entity keeps a name beside the thing it names,
        # a central map is what you get when the spellings were collected before the entities were.
        # Reading only the first shape meant a register using the second lost EVERY alias silently,
        # and the alias class is the one exact matching cannot see -- so the check would have looked
        # present and caught nothing.
        central = data.get("aliases") or {}
        if isinstance(central, dict):
            for alias, canonical in central.items():
                canonical = str(canonical)
                if canonical not in self.entities:
                    # Named a target that does not exist. Refused rather than mapped, because an
                    # alias pointing at nothing would resolve values to an identifier the register
                    # cannot describe, and every downstream verdict about them would be invented.
                    raise RegisterError(
                        f"alias {alias!r} -> {canonical!r}: no such entity. Either add the entity "
                        f"or drop the alias; an alias to nothing resolves values to an identifier "
                        f"nothing can be said about.")
                self.alias_to_id.setdefault(str(alias).lower(), canonical)
                self.entities[canonical]["aliases"].append(str(alias))
        elif central:
            raise RegisterError("aliases: must be a mapping of alias -> canonical identifier")

        self.edges = []
        for e in data.get("edges") or []:
            if not all(k in e for k in ("from", "type", "to")):
                raise RegisterError(f"edge {e!r}: needs from, type and to")
            self.edges.append({"from": str(e["from"]), "type": str(e["type"]), "to": str(e["to"])})

    # --- lookup ---------------------------------------------------------------------------------

    def resolve(self, value):
        """Return (identifier, how) for a raw value: exact, alias, or (None, None)."""
        v = str(value).strip()
        if v in self.entities:
            return v, "exact"
        hit = self.alias_to_id.get(v.lower())
        if hit:
            return hit, "alias"
        return None, None

    def parents(self, ident):
        """Ancestors of `ident` following `parent` edges, nearest first. Cycle-safe."""
        out, seen, cur = [], {ident}, ident
        while True:
            nxt = next((e["to"] for e in self.edges
                        if e["type"] == "parent" and e["from"] == cur), None)
            if not nxt or nxt in seen:
                return out
            out.append(nxt)
            seen.add(nxt)
            cur = nxt

    # --- provenance -----------------------------------------------------------------------------

    def rules(self, ident):
        ent = self.entities.get(ident)
        return ENFORCEMENT.get((ent or {}).get("source", "inferred"), ENFORCEMENT["inferred"])

    def phrase(self, ident):
        """How a message about this entry should be worded.

        A `harvested` entry may be wrong about the world: it was typed by rule from what the
        collection already contained. Asserting that the DOCUMENT is wrong, when the register is the
        weaker party, is how a register stops being questioned and starts being obeyed.
        """
        src = (self.entities.get(ident) or {}).get("source", "inferred")
        if src == "decided":
            return "the register says"
        if src == "harvested":
            return "the register (harvested, so possibly wrong here) suggests"
        return "the register (inferred by a tool, never enforced) guesses"


def load(path=None):
    """Load the register, or raise. Absent config is the caller's business, not a silent empty one."""
    p = path or register_path()
    if not p:
        raise RegisterError("IDENTIFIER_REGISTER is not set")
    if yaml is None:
        raise RegisterError("pyyaml is required to read an identifier register")
    if not os.path.isfile(p):
        raise RegisterError(
            f"register named but not found at {p}. This is an error rather than an empty register: "
            f"a scan against nothing reports zero findings, and zero findings reads as conformant.")
    try:
        data = yaml.safe_load(open(p, encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as e:
        raise RegisterError(f"register at {p} could not be read: {e}")
    return Register(data, p)
