"""Windowless launcher for the Windows Task Scheduler task "MetaculusBot" (every 30 min).

    .venv\\Scripts\\pythonw.exe scheduled_run.py                      normal run (minibench)
    .venv\\Scripts\\pythonw.exe scheduled_run.py --mode seasonal      other bot.py arguments pass through

Output goes to logs/local_YYYY-MM-DD.log. Mode: arguments > BOT_MODE in .env > minibench.
Pause: disable the task, or create a file named PAUSE in this folder.
"""

import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
LOGS = ROOT / "logs"
TIMEOUT_S = 50 * 60
KEEP_DAYS = 60


def _kill_tree(pid: int) -> None:
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


def main() -> int:
    LOGS.mkdir(exist_ok=True)
    for old in LOGS.glob("local_*.log"):
        if time.time() - old.stat().st_mtime > KEEP_DAYS * 86400:
            old.unlink()
    with open(LOGS / f"local_{datetime.now():%Y-%m-%d}.log", "a", encoding="utf-8") as log:

        def say(text: str) -> None:
            log.write(f"##### {datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")
            log.flush()

        if (ROOT / "PAUSE").exists():
            say("SKIPPED: PAUSE file present")
            return 0
        args = sys.argv[1:]
        if "--mode" not in args:
            args = ["--mode", dotenv_values(ROOT / ".env").get("BOT_MODE") or "minibench", *args]
        say(f"START {' '.join(args)}")
        proc = subprocess.Popen(
            [str(ROOT / ".venv" / "Scripts" / "python.exe"), "bot.py", *args],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            code = proc.wait(timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            _kill_tree(proc.pid)
            say(f"TIMEOUT after {TIMEOUT_S // 60} min, stopped")
            return 2
        say(f"END exit={code}")
        return code


if __name__ == "__main__":
    sys.exit(main())
