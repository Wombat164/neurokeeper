"""An artefact must not silently replace one produced differently (issue #55).

The loss this guards against: a diagnostic run with a smaller item limit and one stage disabled
overwrote a full report, and the replacement looked healthy while reporting zero findings of a
category the real report had found one of. Both runs exited 0.

The tests below spend most of their effort on the cases where the guard must NOT fire, because a
guard that refuses everything would pass a test suite that only checks it refuses.
"""
import importlib.util
import io
import json
import pathlib

import pytest

HERE = pathlib.Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("nk_prov", HERE / "scripts" / "_provenance.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


prov = _load()


def _write(path, provenance, payload=None):
    path.write_text(json.dumps({"provenance": provenance, "items": payload or []}),
                    encoding="utf-8")


def test_same_invocation_produces_the_same_fingerprint():
    a = prov.build("eng", inputs=["a", "b"], flags={"top": 40, "parse": True})
    b = prov.build("eng", inputs=["b", "a"], flags={"parse": True, "top": 40})
    assert a["fingerprint"] == b["fingerprint"], "input and flag ORDER must not change identity"


@pytest.mark.parametrize("flags", [
    {"top": 3, "parse": True},
    {"top": 40, "parse": False},
    {"top": 40, "parse": True, "since": "2026-01-01"},
])
def test_any_artefact_changing_flag_changes_the_fingerprint(flags):
    base = prov.build("eng", inputs=["a"], flags={"top": 40, "parse": True})
    assert prov.build("eng", inputs=["a"], flags=flags)["fingerprint"] != base["fingerprint"]


def test_item_limit_is_inside_the_fingerprint():
    """Deliberate. It looks cosmetic and it decides which rows a reader ever sees."""
    a = prov.build("eng", inputs=["a"], flags={"top": 40})
    b = prov.build("eng", inputs=["a"], flags={"top": 3})
    assert a["fingerprint"] != b["fingerprint"]


def test_guard_allows_writing_when_nothing_is_there(tmp_path):
    p = tmp_path / "r.json"
    assert prov.guard(str(p), prov.build("eng")) is None


def test_guard_allows_an_identical_rerun(tmp_path):
    """Idempotence: re-running the same thing is not a conflict."""
    p = tmp_path / "r.json"
    a = prov.build("eng", inputs=["x"], flags={"top": 40})
    _write(p, a)
    assert prov.guard(str(p), prov.build("eng", inputs=["x"], flags={"top": 40})) is None


def test_guard_allows_overwriting_an_artefact_with_no_provenance(tmp_path):
    """The first run after adopting this must not fail for everyone."""
    p = tmp_path / "r.json"
    p.write_text(json.dumps({"items": []}), encoding="utf-8")
    assert prov.guard(str(p), prov.build("eng")) is None


def test_guard_allows_overwriting_an_unreadable_artefact(tmp_path):
    p = tmp_path / "r.json"
    p.write_text("this is not json", encoding="utf-8")
    assert prov.guard(str(p), prov.build("eng")) is None


def test_guard_refuses_a_different_invocation_and_names_the_flags(tmp_path):
    """The headline case, replaying the exact loss: fewer rows, one stage off."""
    p = tmp_path / "r.json"
    _write(p, prov.build("eng", inputs=["x"], flags={"top": 40, "parse_attachments": True}))
    buf = io.StringIO()
    with pytest.raises(SystemExit) as exc:
        prov.guard(str(p), prov.build("eng", inputs=["x"],
                                      flags={"top": 3, "parse_attachments": False}), stream=buf)
    assert exc.value.code == 1
    msg = buf.getvalue()
    assert "REFUSING to overwrite" in msg
    assert "--top: was 40, now 3" in msg
    assert "--parse-attachments: was True, now False" in msg


def test_guard_refuses_when_the_inputs_differ(tmp_path):
    p = tmp_path / "r.json"
    _write(p, prov.build("eng", inputs=["corpus-a"]))
    buf = io.StringIO()
    with pytest.raises(SystemExit):
        prov.guard(str(p), prov.build("eng", inputs=["corpus-b"]), stream=buf)
    assert "inputs:" in buf.getvalue()


def test_force_overrides_the_refusal(tmp_path):
    p = tmp_path / "r.json"
    _write(p, prov.build("eng", flags={"top": 40}))
    assert prov.guard(str(p), prov.build("eng", flags={"top": 3}), force=True) is None


def test_engine_hash_changes_identity(tmp_path):
    a_file, b_file = tmp_path / "a.py", tmp_path / "b.py"
    a_file.write_text("print(1)", encoding="utf-8")
    b_file.write_text("print(2)", encoding="utf-8")
    a = prov.build("eng", engine_file=str(a_file))
    b = prov.build("eng", engine_file=str(b_file))
    assert a["engine_sha"] != b["engine_sha"]
    assert a["fingerprint"] != b["fingerprint"]


def test_missing_engine_file_does_not_raise(tmp_path):
    p = prov.build("eng", engine_file=str(tmp_path / "gone.py"))
    assert p["engine_sha"] is None


def test_render_line_is_one_line_and_names_the_run():
    line = prov.render_line(prov.build("eng", flags={"top": 40, "parse": True, "quiet": False}))
    assert "\n" not in line
    assert "top 40" in line and "parse True" in line
    assert "quiet" not in line, "false and empty flags are noise in a header line"
