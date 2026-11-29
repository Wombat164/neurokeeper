"""The two env consumers that caused the 2026-08-18 outage, and the distinction I got wrong.

Two cases look alike and are not:

  * an unexpanded `${VAR}` means the setting was never really made -> treat as unset,
  * a real path that is not there means the setting WAS made and is WRONG.

Which of those may degrade to a fallback depends on the consumer's contract, not on a global
policy. `_register` promises that a register named and unusable raises rather than becoming an
empty index; defaulting must_exist=True there silently converted case two into case one, which is
the same silent-empty-index failure issue #51 exists to prevent, introduced backwards. A test
caught it. These tests pin the distinction so it cannot be re-broken.
"""
import os
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = HERE / "scripts"

SNIPPET = """
import os, sys
sys.path.insert(0, {scripts!r})
import importlib.util
spec = importlib.util.spec_from_file_location({mod!r}, {path!r})
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
print({expr})
"""


def _probe(module, path, expr, env_overrides):
    code = SNIPPET.format(scripts=str(SCRIPTS), mod=module,
                          path=str(SCRIPTS / (module + ".py")), expr=expr)
    e = dict(os.environ)
    for k, v in env_overrides.items():
        if v is None:
            e.pop(k, None)
        else:
            e[k] = v
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=e)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def test_register_path_drops_an_unexpanded_template(tmp_path):
    out = _probe("_register", None, "m.register_path()",
                 {"IDENTIFIER_REGISTER": "${PROJECT_DIR}/register.yaml"})
    assert out == ""


def test_register_path_KEEPS_a_missing_but_real_path(tmp_path):
    """The case I broke. Named and wrong must stay loud, so the loader can raise."""
    target = str(tmp_path / "not-there.yaml")
    out = _probe("_register", None, "m.register_path()",
                 {"IDENTIFIER_REGISTER": target})
    # compare as paths: repr() doubles backslashes on Windows and a substring test on the repr
    # fails for reasons that have nothing to do with the behaviour under test
    assert pathlib.Path(out) == pathlib.Path(target),         "a named-but-missing register must survive to the loader, not become empty"


def test_vault_falls_back_when_the_root_is_a_template(tmp_path):
    """The outage: `or os.getcwd()` only caught empty, and a template is truthy."""
    out = _probe("_vault_lib", None, "m.VAULT", {"VAULT_ROOT": "${CLAUDE_PROJECT_DIR}"})
    assert "${" not in out
    assert os.path.isdir(out)


def test_vault_falls_back_when_the_root_is_stale(tmp_path):
    """Same class, different cause: valid when written, naming nothing after a moved checkout."""
    out = _probe("_vault_lib", None, "m.VAULT", {"VAULT_ROOT": str(tmp_path / "moved-away")})
    assert os.path.isdir(out)


def test_vault_uses_a_real_root_when_given_one(tmp_path):
    out = _probe("_vault_lib", None, "m.VAULT", {"VAULT_ROOT": str(tmp_path)})
    assert pathlib.Path(out) == tmp_path
