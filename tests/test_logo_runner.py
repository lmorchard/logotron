import os
import sys
import time

import logotron.logo_runner as logo_runner_mod
from logotron.config import Config
from logotron.logo_runner import LogoRunner


def test_render_timeout_kills_process_group(tmp_path, monkeypatch):
    pid_file = tmp_path / "grandchild.pid"
    fake_renderer = tmp_path / "fake_render.py"
    fake_renderer.write_text(
        f"""import subprocess, sys, time
from pathlib import Path
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
Path({str(pid_file)!r}).write_text(str(child.pid))
time.sleep(30)
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(logo_runner_mod, "RENDER_SCRIPT", fake_renderer)

    cfg = Config(
        node_bin=sys.executable,
        render_timeout_sec=1,
        db_path=":memory:",
    )
    runner = LogoRunner(cfg)

    t0 = time.monotonic()
    res = runner.render("fd 50", tmp_path / "out.mp4", work_dir=tmp_path / "work")
    elapsed = time.monotonic() - t0

    assert not res.ok
    assert "timed out after 1s" in res.error
    assert elapsed < 5.0

    grandchild_pid = int(pid_file.read_text().strip())
    # Wait briefly for kernel to finalize SIGKILL delivery on grandchild
    dead = False
    for _ in range(20):
        try:
            os.kill(grandchild_pid, 0)
        except ProcessLookupError:
            dead = True
            break
        time.sleep(0.05)
    assert dead, f"grandchild pid {grandchild_pid} survived render timeout"
