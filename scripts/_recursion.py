"""Container recursion that is declared, bounded and counted.

An extractor declined a member as not-parseable. The format it declined was the tool's own primary
input format, nested one level inside itself: mail forwarded as an attachment to mail. Twenty-one
instances in one collection, and not in the tail either. The messages carrying them scored 93, 93,
92, 90, 87 and 86, which is the top of the ranking. Forwarding something as an attachment is
arguably a signal that the content matters, not that it does not.

The engine reads that format as its entire input. So this was never "a format we cannot handle".
It was recursion nobody had written, reported through a bucket named not-parseable, which reads
like a capability limit and is not.

This module is deliberately small and owns only the DANGEROUS part, which is not the reading:

  * a depth limit, declared rather than assumed, because a thread forwarded back and forth
    accumulates nesting quickly,
  * cycle protection by content identity, because a message can contain itself transitively and an
    unbounded walk over attacker-influenced input is its own problem,
  * a decline that is COUNTED and NAMED at the limit, so a bounded walk reports its boundary
    instead of quietly stopping.

Format knowledge stays with the extractor that owns it. See issue #57.
"""
import hashlib

DEFAULT_MAX_DEPTH = 2


class Budget:
    """Depth and cycle bookkeeping for one recursive expansion.

    Not a walker. The caller owns the walk, because only the caller knows how to open its own
    formats; this object answers one question, may I descend into this, and records why not.
    """

    def __init__(self, max_depth: int = DEFAULT_MAX_DEPTH, ledger=None,
                 kind_declined: str = "declined", kind_limit: str = "limit"):
        self.max_depth = int(max_depth)
        self.ledger = ledger
        self._kind_declined = kind_declined
        self._kind_limit = kind_limit
        self._seen = set()
        self.descended = 0
        self.refused_depth = 0
        self.refused_cycle = 0

    def identity(self, payload) -> str:
        """Content identity, so the same bytes under two names are one item."""
        if isinstance(payload, str):
            payload = payload.encode("utf-8", "replace")
        return hashlib.sha256(payload or b"").hexdigest()

    def may_descend(self, payload, depth: int, *, name=None) -> bool:
        """True when the caller may open this container. Records the reason when it may not.

        Both refusals go to the ledger as skips with a NAME, because the whole failure this module
        addresses was a decline that was counted without ever being named, so nobody could see that
        the declined format was the engine's own.
        """
        if depth >= self.max_depth:
            self.refused_depth += 1
            self._record(self._kind_limit,
                         f"nesting depth limit {self.max_depth} reached", name)
            return False
        ident = self.identity(payload)
        if ident in self._seen:
            self.refused_cycle += 1
            self._record(self._kind_declined, "already seen at another position", name)
            return False
        self._seen.add(ident)
        self.descended += 1
        return True

    def declined(self, reason: str, *, name=None) -> None:
        """The caller looked at a container and cannot open it. Counted, not silent."""
        self._record(self._kind_declined, reason, name)

    def _record(self, kind: str, reason: str, name) -> None:
        if self.ledger is not None:
            self.ledger.skipped(kind, reason, name=name)

    def to_dict(self) -> dict:
        return {
            "max_depth": self.max_depth,
            "descended": self.descended,
            "refused_depth_limit": self.refused_depth,
            "refused_cycle": self.refused_cycle,
        }

    def render_line(self) -> str:
        bits = [f"nested containers: {self.descended} opened (depth limit {self.max_depth})"]
        if self.refused_depth:
            bits.append(f"{self.refused_depth} not opened at the depth limit")
        if self.refused_cycle:
            bits.append(f"{self.refused_cycle} already seen elsewhere")
        return ", ".join(bits)
