"""Protect a machine-readable stdout contract from native code that does not know about it.

The engines promise that under `--json` the whole of stdout parses, and callers are told to scrape
stdout and never the human-readable lines. A C-level library breaks that promise without raising
anything at the Python level: on a large run a PDF backend wrote

    MuPDF error: syntax error: cannot find ExtGState resource 'pgf@CA0.5'

straight onto file descriptor 1, ahead of the machine summary. The engine completed normally, wrote
correct report files and exited 0. Only the caller broke, on json.load.

That failure mode is unpleasant precisely because it is invisible from inside: no exception, right
files, right exit code, contract violated. Any wrapper following the documented advice crashes on a
run the engine considers successful.

Redirecting `sys.stdout` is not enough and is the obvious wrong fix: native code writes to the file
DESCRIPTOR, not to the Python object. This redirects fd 1 itself, so it works for libraries not yet
imported and ones not yet chosen.

The captured text is not thrown away. Silently discarding a library's diagnostics would trade a
loud contract violation for a quiet loss of exactly the messages that explain a bad extraction.

See issue #56.
"""
import contextlib
import os
import sys
import tempfile


@contextlib.contextmanager
def fd_captured(to_stream=None, *, enabled: bool = True):
    """Redirect OS-level stdout for the block; re-emit what was written to `to_stream`.

    `to_stream` defaults to stderr, which is where narration belongs under the machine-output
    contract. Pass enabled=False to make this a no-op, so a caller can wrap unconditionally and
    decide by flag rather than by branching around the with-statement.

    Yields a callable returning what has been captured so far, for callers that would rather
    record the noise than print it.
    """
    if not enabled:
        yield lambda: ""
        return

    sink = to_stream if to_stream is not None else sys.stderr
    tmp = tempfile.TemporaryFile(mode="w+b")
    saved = None
    try:
        sys.stdout.flush()
        saved = os.dup(1)
        os.dup2(tmp.fileno(), 1)

        def captured_so_far():
            sys.stdout.flush()
            pos = tmp.tell()
            tmp.seek(0)
            data = tmp.read()
            tmp.seek(pos)
            return data.decode("utf-8", "replace")

        yield captured_so_far
    finally:
        try:
            sys.stdout.flush()
        except ValueError:
            pass
        if saved is not None:
            os.dup2(saved, 1)
            os.close(saved)
        try:
            tmp.seek(0)
            noise = tmp.read().decode("utf-8", "replace")
        except (OSError, ValueError):
            noise = ""
        tmp.close()
        if noise.strip():
            # Re-emitted, not discarded. These lines are often the only explanation for a bad
            # extraction, and losing them would trade a loud failure for a quiet one.
            sink.write(noise if noise.endswith("\n") else noise + "\n")


def json_safe(enabled: bool = True):
    """Convenience alias reading as intent at the call site: `with json_safe(args.json): ...`."""
    return fd_captured(enabled=enabled)
