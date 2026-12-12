"""매일 자동 실행 (Windows 작업 스케줄러) 켜기·끄기.

  python schedule_task.py status
  python schedule_task.py on --time 09:00     # 매일 그 시각에 차례인 그룹을 만들고, 유튜브가 연결돼 있으면 올림
  python schedule_task.py off

PC 가 켜져 있고 로그인된 상태에서만 실행됩니다 (그 시각에 꺼져 있으면 그날은 건너뛰고, 다음 실행 때 다음 그룹을 만듭니다).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASK = "LottoLeader_Shorts_Daily"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(["schtasks", *args], capture_output=True, text=True, encoding="mbcs", errors="replace",
                          creationflags=NO_WINDOW)


def status() -> str | None:
    """켜져 있으면 다음 실행 시각 문자열, 꺼져 있으면 None."""
    r = _run(["/Query", "/TN", TASK, "/FO", "LIST"])
    if r.returncode != 0:
        return None
    for line in r.stdout.splitlines():
        if ":" in line and ("Next Run Time" in line or "다음 실행 시간" in line):
            return line.split(":", 1)[1].strip()
    return "켜짐"


def on(time_hhmm: str = "09:00") -> str:
    pyw = Path(sys.executable).with_name("pythonw.exe")
    if not pyw.exists():
        pyw = Path(sys.executable)
    tr = f'"{pyw}" -X utf8 "{HERE / "make_shorts.py"}" --upload --log'
    r = _run(["/Create", "/TN", TASK, "/TR", tr, "/SC", "DAILY", "/ST", time_hhmm, "/F"])
    if r.returncode != 0:
        raise SystemExit(f"예약 작업을 만들지 못했어요: {r.stderr.strip() or r.stdout.strip()}")
    return status() or "켜짐"


def off() -> None:
    _run(["/Delete", "/TN", TASK, "/F"])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "on":
        t = sys.argv[sys.argv.index("--time") + 1] if "--time" in sys.argv else "09:00"
        print(f"매일 자동 실행을 켰어요. 다음 실행: {on(t)}")
    elif cmd == "off":
        off()
        print("매일 자동 실행을 껐어요.")
    else:
        s = status()
        print(f"매일 자동 실행: {'켜짐, 다음 실행 ' + s if s else '꺼짐'}")
