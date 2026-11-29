"""env-doctor's manifest and pyproject's extras must not drift.

Two lists describing the same fact will diverge; that is what lists do. The
manifest exists so a machine can be told what it is missing, and the extras
exist so pip can install it. If they disagree, the doctor certifies a machine
that `pip install neurokeeper[ingest]` did not actually equip, which is worse
than having no doctor: it converts an honest absence into a false all-clear.

So the coupling is asserted here rather than remembered.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

try:
    import tomllib                      # 3.11+
except ModuleNotFoundError:             # pragma: no cover
    tomllib = None

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_doctor():
    path = ROOT / "scripts" / "env-doctor.py"
    spec = importlib.util.spec_from_file_location("env_doctor", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["env_doctor"] = mod
    spec.loader.exec_module(mod)
    return mod


def _extras() -> dict[str, list[str]]:
    if tomllib is None:
        pytest.skip("tomllib needs python 3.11+")
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return data["project"]["optional-dependencies"]


def _norm(requirement: str) -> str:
    """'python-docx>=1.1' -> 'python-docx'; extras references are dropped."""
    for sep in (">=", "==", "~=", ">", "<", "["):
        requirement = requirement.split(sep)[0]
    return requirement.strip().lower()


def test_every_manifest_group_exists_as_an_extra():
    doctor = _load_doctor()
    extras = _extras()
    groups = {group for _, _, group, _ in doctor.MANIFEST if group != "core"}
    missing = groups - set(extras)
    assert not missing, f"manifest groups with no matching extra: {sorted(missing)}"


def test_every_manifest_package_is_installable_from_its_extra():
    doctor = _load_doctor()
    extras = _extras()
    for _, pip_name, group, _ in doctor.MANIFEST:
        if group == "core":
            continue
        declared = {_norm(r) for r in extras.get(group, [])}
        assert _norm(pip_name) in declared, (
            f"{pip_name} is checked by env-doctor under group '{group}' but is not "
            f"declared in [project.optional-dependencies].{group}"
        )


def test_every_extra_package_is_checked_by_the_doctor():
    """The other direction: an extra nobody verifies is an extra nobody installs."""
    doctor = _load_doctor()
    extras = _extras()
    checked = {_norm(p) for _, p, _, _ in doctor.MANIFEST}
    for group in ("office", "pdf", "mail"):
        for requirement in extras.get(group, []):
            name = _norm(requirement)
            assert name in checked, (
                f"{name} is declared in extra '{group}' but env-doctor never probes it, "
                f"so a machine missing it would still be reported healthy"
            )


def test_core_group_is_a_hard_requirement_not_an_extra():
    doctor = _load_doctor()
    if tomllib is None:                 # the 3.9 floor has no tomllib (public CI, PR #74)
        pytest.skip("tomllib needs python 3.11+")
    data_deps = {_norm(r) for r in
                 tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]}
    for _, pip_name, group, _ in doctor.MANIFEST:
        if group == "core":
            assert _norm(pip_name) in data_deps, (
                f"{pip_name} is marked core by env-doctor but is not in [project].dependencies"
            )


def test_audit_reports_a_module_that_cannot_exist(monkeypatch):
    """A missing package must be reported, not swallowed."""
    doctor = _load_doctor()
    monkeypatch.setattr(doctor, "MANIFEST",
                        [("nk_definitely_not_installed", "nk-nope", "mail", "test row")])
    state = doctor.audit()
    assert [m["pip"] for m in state["missing"]] == ["nk-nope"]
    assert state["core_missing"] == []


def test_pymupdf_alias_accepts_either_module_name():
    """PyMuPDF renamed fitz -> pymupdf; probing must accept the survivor."""
    doctor = _load_doctor()
    assert doctor.ALIASES["pymupdf"] == ("pymupdf", "fitz")
