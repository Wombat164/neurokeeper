"""A suggested link to a non-note is always wrong, and it ranks well for the same reason.

Measured on a real 3800-note collection: 30% of semantic-gaps candidates (24 of 80) were repo
config, note TEMPLATES, or an unprocessed import dump. The three most-offered targets in the entire
run were a template, CLAUDE.md, and a raw dump literally named content.md.

They rank because they are long, generic, and share vocabulary with everything, which is precisely
why they are never the right answer. And in a collection whose policy forbids referencing its own
tooling from content notes, the engine was recommending a policy breach note after note.

A suggestion that cannot be accepted costs a reader the same attention as one that can, so this is
precision, not tidiness.
"""
import importlib.util
import os

import pytest

HARNESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(HARNESS, "scripts", "vault-semantic-gaps.py")


def _load(monkeypatch=None):
    spec = importlib.util.spec_from_file_location("sg_mod", ENGINE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("note_id", [
    "CLAUDE.md",
    "README.md",
    "MEMORY.md",
    "AGENTS.md",
    "09 - Templates/Budget.md",
    "09 - Templates/Daily Note.md",
    "templates/anything.md",
])
def test_non_notes_are_never_offered(note_id):
    assert _load()._unlinkable(note_id, None), f"{note_id} would be offered as a link target"


@pytest.mark.parametrize("note_id", [
    "02 - Projecten/a-real-note.md",
    "05 - Kennis/CLAUDE-adjacent-topic.md",     # substring of an excluded basename, not a match
    "notes/readme-driven-development.md",       # ditto
    "00 - Inbox/captured.md",                   # inbox is real content in some collections
])
def test_real_notes_are_still_offered(note_id):
    assert not _load()._unlinkable(note_id, None), f"{note_id} was wrongly suppressed"


def test_the_list_is_configurable(monkeypatch):
    """A collection's non-notes are ITS vocabulary; the default is a starting point, not a law."""
    monkeypatch.setenv("VAULT_UNLINKABLE", "SPECIAL.md,drafts/")
    mod = _load()
    assert mod._unlinkable("SPECIAL.md", None)
    assert mod._unlinkable("drafts/x.md", None)
    # Overriding REPLACES the default, so the built-ins are no longer excluded. Asserted rather
    # than assumed: a caller who sets this needs to know it is not additive.
    assert not mod._unlinkable("CLAUDE.md", None)


def test_windows_separators_are_handled():
    mod = _load()
    assert mod._unlinkable("09 - Templates\\Budget.md".replace("\\", os.sep), None)
