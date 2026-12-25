"""Failure alerts for the PC runner: decides what is wrong after each run and shows a message window.

    .venv\\Scripts\\python.exe alerts.py        shows a test window

Every alert is also written to logs/ALERTS.log. State (repeat limits, streaks) is in logs/alert_state.json.
Texts never contain keys or raw error messages.
"""

import ctypes
import json
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

LOGS = Path(__file__).resolve().parent / "logs"
STATE = LOGS / "alert_state.json"
REPEAT_S = 6 * 3600  # the same alert at most once per 6 h
LOW_USD, EMPTY_USD = 5.0, 1.0
GAP_S, GAP_MAX_S = 2 * 3600, 48 * 3600  # runs are every 30 min; longer than 48 h = switched off on purpose


def notify(title: str, text: str) -> bool:
    """Message window that stays until OK is pressed. Not a toast: those are hidden while "do not disturb" is on.
    Windows itself owns the window, so the launcher does not wait and can exit."""
    MB_ICONWARNING, MB_SETFOREGROUND, MB_TOPMOST = 0x30, 0x10000, 0x40000
    CURRENT_SESSION = 0xFFFFFFFF
    answer = wintypes.DWORD()
    t, m = ctypes.create_unicode_buffer(title), ctypes.create_unicode_buffer(text)
    send = ctypes.WinDLL("wtsapi32").WTSSendMessageW
    send.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, wintypes.DWORD, wintypes.LPWSTR, wintypes.DWORD,
                     wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.BOOL]
    return bool(send(None, CURRENT_SESSION, t, ctypes.sizeof(t) - 2, m, ctypes.sizeof(m) - 2,
                     MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST, 0, ctypes.byref(answer), False))


def openrouter_balance(key: str) -> float | None:
    import requests

    try:
        r = requests.get("https://openrouter.ai/api/v1/credits", headers={"Authorization": f"Bearer {key.strip()}"}, timeout=30)
        d = r.json()["data"]
        return float(d["total_credits"]) - float(d["total_usage"])
    except Exception:
        return None


def decide(state: dict, code: int, status: dict | None, balance: float | None, timed_out: bool, now: float) -> list[tuple[str, str]]:
    """Updates `state` and returns the alerts (kind, text) to show now."""
    found: list[tuple[str, str]] = []
    last = state.get("last_run")
    if last and GAP_S < now - last < GAP_MAX_S:
        found.append(("gap", f"봇이 약 {(now - last) / 3600:.0f}시간 동안 실행되지 않았습니다. PC가 꺼졌거나 로그아웃됐을 수 있습니다."))
    state["last_run"] = now

    if timed_out:
        found.append(("timeout", "봇이 50분 넘게 끝나지 않아 멈췄습니다. 놓친 문제가 있을 수 있습니다."))
    crashed = status is None and code != 0 and not timed_out
    state["crashes"] = state.get("crashes", 0) + 1 if crashed else 0
    if state["crashes"] >= 2:  # one failed connection is common; the next run is 30 min later
        found.append(("crash", f"봇이 {state['crashes']}번 연속으로 시작하지 못했습니다. 접속 열쇠나 인터넷 문제일 수 있습니다."))

    if status:
        if status.get("failed"):
            found.append(("failed", f"문제 {status['failed']}개를 제출하지 못했습니다. (성공 {status.get('ok', 0)}개)"))
        if status.get("no_research"):
            found.append(("no_research", f"문제 {status['no_research']}개를 자료 조사 없이 예측했습니다."))
        if status.get("ok"):
            state["partial"] = state.get("partial", 0) + 1 if status.get("partial") else 0
            if state["partial"] >= 2:
                found.append(("partial", "제출은 됐지만 일부 AI가 계속 오류를 냅니다."))

    if balance is not None:
        if balance <= EMPTY_USD:
            found.append(("empty", f"OpenRouter 잔액이 거의 없습니다(${balance:.2f}). 곧 예측이 멈춥니다."))
        elif balance <= LOW_USD:
            found.append(("low", f"OpenRouter 잔액이 ${balance:.2f} 남았습니다. 충전이 필요합니다."))

    sent = state.setdefault("sent", {})
    due = [(k, t) for k, t in found if now - sent.get(k, 0) >= REPEAT_S]
    for k, _ in due:
        sent[k] = now
    return due


def after_run(code: int, status_file: Path, key: str, timed_out: bool = False) -> list[str]:
    """Called by scheduled_run.py. Returns one log line per alert."""
    try:
        status = json.loads(status_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        status = None
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    due = decide(state, code, status, openrouter_balance(key) if key else None, timed_out, time.time())
    STATE.write_text(json.dumps(state), encoding="utf-8")
    lines = []
    if due:
        shown = notify("메타큘러스 봇 알림", "\n".join(t for _, t in due))
        for k, t in due:
            lines.append(f"ALERT {k}: {t}" + ("" if shown else " (window could not be shown)"))
        with open(LOGS / "ALERTS.log", "a", encoding="utf-8") as f:
            f.writelines(f"{datetime.now():%Y-%m-%d %H:%M} {x}\n" for x in lines)
    return lines


if __name__ == "__main__":
    print("shown:", notify("메타큘러스 봇 알림 (시험)", "알림이 잘 보이는지 확인하는 시험입니다. 고장이 아닙니다."))
