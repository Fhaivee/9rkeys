"""Runnable check for deliver(): a dead bridge must not swallow the warning.

    python scripts/check-deliver.py    # exits 0 when the contract holds

Contract under test (recap.py:216): deliver() never raises, always shows the
message on stdout, and returns 1 so cron sees the failure.
"""
import contextlib
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import recap


def run(send_impl, note="key sudah dimatikan"):
    recap.send = send_impl
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = recap.deliver("SUMMARY", note)
    return code, out.getvalue(), err.getvalue()


def boom(text):
    raise OSError("bridge down")


code, out, err = run(boom)
assert code == 1, f"expected exit 1 on dead bridge, got {code}"
assert "SUMMARY" in out, "message must still reach stdout when the bridge is dead"
assert "bridge down" in err, err
assert "notifikasi gagal" in err, err

code, out, err = run(lambda text: ["ok"])
assert code == 0, f"expected exit 0 on live bridge, got {code}"
assert "ok" in out and err == "", (out, err)

print("check-deliver: ok")
