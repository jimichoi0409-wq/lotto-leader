"""로또대장 홍보 쇼츠(9:16, 100~120초) 자동 제작기

하루에 한 그룹(4개 언어)씩 만듭니다. A그룹(한국어·영어·일본어·스페인어) → 다음 날 B그룹(프랑스어·독일어·
포르투갈어·베트남어) → 다시 A그룹 ... 순서로 번갈아 고릅니다 (promo_config.json 의 groups).

하는 일 (언어마다):
  1) 안드로이드 에뮬레이터를 9:16 화면(1080x1920)으로 맞춥니다.
  2) 앱 소스의 자동 시연(integration_test/promo_demo_test.dart)을 실행하며 화면을 녹화합니다.
     ① 언어 선택 ② 복권 선택 ③ 포함 1개·제외 1~3개 번호 ④ 패턴 필터 무작위로 하나씩 적용(8~10개)
     ⑤ 추출 개수 입력 → 번호 추출 → 보내기.  고르는 번호·필터·개수는 날짜·언어마다 달라집니다.
  3) 녹화 영상에 검은색 반투명 설명 상자·터치 표시·①~⑤ 정리 화면·다운로드 화면·배경음악을 붙입니다.
  4) 바탕화면\\로또리더영상\\<날짜>_<그룹>그룹\\ 에 영상과 유튜브 제목·설명(영상정보.json)을 저장합니다.
  5) --upload 를 주면 유튜브에 올립니다 (youtube_upload.py, 채널 로그인이 되어 있어야 함).

사용법 (PowerShell, 이 폴더에서) — 보통은 바탕화면 '로또리더 영상 만들기' 아이콘으로 실행:
  python make_shorts.py                    # 오늘 차례인 그룹
  python make_shorts.py --group A          # A그룹으로 지정
  python make_shorts.py --langs ko         # 한 언어만 (시험용)
  python make_shorts.py --upload           # 만든 뒤 유튜브에 바로 올리기
  python make_shorts.py --compose-only     # 녹화는 건너뛰고 마지막 녹화로 다시 합성
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
APP = PROJECT / "1_app_flutter" / "lotto_app"
WORK = HERE / "work"
CONFIG = json.loads((HERE / "promo_config.json").read_text(encoding="utf-8"))

ALL_LANGS = ["ko", "en", "ja", "es", "fr", "de", "pt", "vi"]
LANG_KO = {"ko": "한국어", "en": "영어", "ja": "일본어", "es": "스페인어", "fr": "프랑스어",
           "de": "독일어", "pt": "포르투갈어", "vi": "베트남어"}

W, H = 1080, 1920
FPS = 30
RECAP_SEC = 6.5   # ①~⑤ 정리 화면
END_SEC = 5.5     # 다운로드 화면
XF = 0.4          # 화면 넘어갈 때 겹치는 시간
TARGET_MIN, TARGET_MAX = (float(x) for x in CONFIG.get("length_sec", [100, 120]))
BRAND_YELLOW = (253, 224, 70)
DARK = (40, 39, 39)

WIN_FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
CAP_FONTS = {
    # 설명 상자(libass)용: (파일, 글꼴 이름)
    "ko": (WIN_FONTS / "NotoSansKR-Bold.ttf", "Noto Sans KR"),
    "ja": (WIN_FONTS / "NotoSansJP-Bold.ttf", "Noto Sans JP"),
    "latin": (WIN_FONTS / "NotoSans-Bold.ttf", "Noto Sans"),
}
APP_FONT_KO = APP / "assets" / "fonts" / "esamanru Bold.ttf"   # 끝 화면의 '로또대장' (앱과 같은 글꼴)


def cap_font(lang: str) -> tuple[Path, str]:
    return CAP_FONTS.get(lang, CAP_FONTS["latin"])


def log(msg: str) -> None:
    print(msg, flush=True)


# ---------------------------------------------------------------- 폴더·진행 기록
def desktop() -> Path:
    """Windows 가 알려 주는 실제 바탕화면 폴더 (OneDrive 로 옮겨진 경우 포함)."""
    try:
        import uuid
        guid = uuid.UUID("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}")
        g = (ctypes.c_byte * 16).from_buffer_copy(guid.bytes_le)
        buf = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(buf)) == 0:
            p = Path(buf.value)
            ctypes.windll.ole32.CoTaskMemFree(buf)
            return p
    except Exception:  # noqa: BLE001
        pass
    return Path.home() / "Desktop"


OUT_ROOT = desktop() / CONFIG.get("output_folder", "로또리더영상")
STATE_FILE = OUT_ROOT / "_진행기록.json"
LOCK_FILE = OUT_ROOT / "_작업중.lock"


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"history": []}


def next_group() -> str:
    """마지막으로 만든 그룹의 다음 그룹 (처음이면 A)."""
    groups = list(CONFIG["groups"])
    hist = load_state().get("history", [])
    if not hist:
        return groups[0]
    last = hist[-1]["group"]
    return groups[(groups.index(last) + 1) % len(groups)] if last in groups else groups[0]


def record_made(group: str, day: str, folder: Path, langs: list[str]) -> None:
    st = load_state()
    st.setdefault("history", []).append({"date": day, "group": group, "langs": langs, "folder": folder.name,
                                         "made_at": datetime.now().isoformat(timespec="seconds")})
    st["history"] = st["history"][-200:]
    STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def group_folder(day: str, group: str) -> Path:
    return OUT_ROOT / f"{day}_{group}그룹"


def seed_for(day: str, lang: str) -> int:
    return int(hashlib.md5(f"{day}:{lang}".encode()).hexdigest()[:7], 16)


# ---------------------------------------------------------------- 도구 찾기
def find_tools() -> dict[str, str]:
    sdk = Path(
        os.environ.get("ANDROID_HOME")
        or os.environ.get("ANDROID_SDK_ROOT")
        or Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk"
    )
    tools = {
        "adb": str(sdk / "platform-tools" / "adb.exe"),
        "emulator": str(sdk / "emulator" / "emulator.exe"),
        "flutter": shutil.which("flutter") or shutil.which("flutter.bat") or "",
        "ffmpeg": shutil.which("ffmpeg") or "",
        "ffprobe": shutil.which("ffprobe") or "",
    }
    missing = [k for k, v in tools.items() if not v or not Path(v).exists()]
    if missing:
        sys.exit(f"[중단] 필요한 프로그램을 찾지 못했습니다: {', '.join(missing)}")
    return tools


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---------------------------------------------------------------- 에뮬레이터
class Device:
    def __init__(self, tools: dict[str, str], avd: str):
        self.t = tools
        self.avd = avd
        self.serial = ""
        self.started = False

    def adb(self, *args: str, check: bool = True, timeout: int = 60) -> str:
        cmd = [self.t["adb"]] + (["-s", self.serial] if self.serial else []) + list(args)
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, creationflags=NO_WINDOW)
        if check and r.returncode != 0:
            raise RuntimeError(f"adb {' '.join(args)} 실패: {r.stderr.strip()}")
        return r.stdout

    def connect(self) -> None:
        lines = self.adb("devices").splitlines()[1:]
        emus = [l.split()[0] for l in lines if l.strip().endswith("\tdevice") and l.startswith("emulator-")]
        if emus:
            self.serial = emus[0]
            log(f"에뮬레이터 연결됨: {self.serial}")
            return
        log(f"에뮬레이터({self.avd})를 켭니다. 1~2분 걸릴 수 있습니다...")
        # 이 PC 에서는 스냅샷 복원·GPU 가속으로 켜면 에뮬레이터가 꺼져서, 새로 부팅 + 소프트웨어 그래픽 + 4GB 메모리.
        WORK.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([self.t["emulator"], "-avd", self.avd, "-no-boot-anim", "-no-audio",
                          "-no-snapshot", "-gpu", "swiftshader_indirect", "-memory", "4096"],
                         stdout=open(WORK / "emulator.log", "w"), stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        self.started = True
        end = time.time() + 300
        while time.time() < end:
            time.sleep(3)
            lines = self.adb("devices", check=False).splitlines()[1:]
            emus = [l.split()[0] for l in lines if l.strip().endswith("\tdevice") and l.startswith("emulator-")]
            if emus:
                self.serial = emus[0]
                if self.adb("shell", "getprop", "sys.boot_completed", check=False).strip() == "1":
                    time.sleep(5)
                    log(f"에뮬레이터 준비 완료: {self.serial}")
                    return
        sys.exit("[중단] 에뮬레이터가 켜지지 않았습니다. Android Studio에서 Pixel_8 을 한 번 직접 켜 보세요.")

    def prepare_display(self) -> None:
        self.adb("shell", "wm", "size", "1080x1920")
        self.adb("shell", "wm", "density", "420")
        # 상태 표시줄 정리 (시계 12:00, 배터리 가득, 알림 아이콘 숨김)
        self.adb("shell", "settings", "put", "global", "sysui_demo_allowed", "1", check=False)
        demo = [
            ["enter"],
            ["clock", "-e", "hhmm", "1200"],
            ["battery", "-e", "level", "100", "-e", "plugged", "false"],
            ["network", "-e", "wifi", "show", "-e", "level", "4", "-e", "mobile", "hide"],
            ["notifications", "-e", "visible", "false"],
        ]
        for d in demo:
            self.adb("shell", "am", "broadcast", "-a", "com.android.systemui.demo",
                     "-e", "command", *d, check=False)

    def restore_display(self) -> None:
        if not self.serial:
            return
        self.adb("shell", "am", "broadcast", "-a", "com.android.systemui.demo",
                 "-e", "command", "exit", check=False)
        self.adb("shell", "wm", "size", "reset", check=False)
        self.adb("shell", "wm", "density", "reset", check=False)

    def shutdown(self) -> None:
        if self.serial and self.started:
            log("에뮬레이터를 끕니다.")
            self.adb("emu", "kill", check=False)


# ---------------------------------------------------------------- 녹화
def record_language(dev: Device, lang: str, wdir: Path, seed: int) -> None:
    wdir.mkdir(parents=True, exist_ok=True)
    events: list[dict] = []
    ready, ended = threading.Event(), threading.Event()

    dev.adb("logcat", "-c", check=False)
    logcat = subprocess.Popen([dev.t["adb"], "-s", dev.serial, "logcat", "-v", "raw", "-s", "flutter:I"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                              encoding="utf-8", errors="replace", creationflags=NO_WINDOW)

    def close_share_sheet() -> None:
        dev.adb("shell", "input", "keyevent", "4", check=False)   # 뒤로 → 공유 창 닫기

    def read_log() -> None:
        assert logcat.stdout
        for line in logcat.stdout:
            if "PROMO_EVT " not in line:
                continue
            try:
                e = json.loads(line.split("PROMO_EVT ", 1)[1].strip())
            except json.JSONDecodeError:
                continue
            events.append(e)
            if e["k"] == "ready":
                ready.set()
            elif e["k"] == "share":
                threading.Timer(3.2, close_share_sheet).start()
            elif e["k"] == "end":
                ended.set()

    threading.Thread(target=read_log, daemon=True).start()

    drive_log = open(wdir / "flutter_drive.log", "w", encoding="utf-8")
    log(f"[{lang}] 앱 빌드·실행 중 (처음에는 몇 분 걸립니다)...")
    drive = subprocess.Popen(
        [dev.t["flutter"], "drive", "--profile",
         "--driver=test_driver/integration_test.dart",
         "--target=integration_test/promo_demo_test.dart",
         "-d", dev.serial,
         f"--dart-define=PROMO_LANG={lang}", f"--dart-define=PROMO_SEED={seed}",
         "--dart-define=SCREENSHOT_MODE=true"],
        cwd=APP, stdout=drive_log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)

    end = time.time() + 1500
    while not ready.wait(2):
        if drive.poll() is not None or time.time() > end:
            logcat.kill()
            raise RuntimeError(f"[{lang}] 시연이 시작되지 않았습니다. 기록: {wdir / 'flutter_drive.log'}")

    # 휴대폰 화면 녹화는 한 번에 최대 3분이라, 끝날 때까지 여러 조각으로 이어서 녹화합니다.
    stop_flag = "/sdcard/promo_stop"
    dev.adb("shell", f"rm -f {stop_flag} /sdcard/promo_{lang}_*.mp4", check=False)
    loop = (f"i=0; while [ ! -f {stop_flag} ]; do echo SEG $i $(date +%s%N); "
            f"screenrecord --bit-rate 16000000 --time-limit 170 /sdcard/promo_{lang}_$i.mp4; "
            f"i=$((i+1)); done; echo DONE")
    rec = subprocess.Popen([dev.t["adb"], "-s", dev.serial, "shell", loop],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, creationflags=NO_WINDOW)
    segs: list[dict] = []

    def read_segs() -> None:
        assert rec.stdout
        for line in rec.stdout:
            parts = line.split()
            if len(parts) == 3 and parts[0] == "SEG":
                segs.append({"file": f"raw_{parts[1]}.mp4", "t0": int(parts[2]) / 1e6})

    seg_reader = threading.Thread(target=read_segs, daemon=True)
    seg_reader.start()
    log(f"[{lang}] 녹화 시작")

    if not ended.wait(900):
        log(f"[{lang}] 경고: 시연 끝 신호가 오지 않아 녹화를 멈춥니다.")
    time.sleep(1.0)
    dev.adb("shell", f"touch {stop_flag}", check=False)
    dev.adb("shell", "pkill", "-INT", "screenrecord", check=False)
    try:
        rec.wait(30)
    except subprocess.TimeoutExpired:
        rec.kill()
    seg_reader.join(5)
    time.sleep(2)
    for old in wdir.glob("raw*.mp4"):
        old.unlink()
    size = 0
    for sg in segs:
        dest = wdir / sg["file"]
        dev.adb("pull", f"/sdcard/promo_{lang}_{sg['file'][4:]}", str(dest), timeout=180)
        size += dest.stat().st_size
    dev.adb("shell", f"rm -f {stop_flag} /sdcard/promo_{lang}_*.mp4", check=False)

    try:
        rc = drive.wait(180)
    except subprocess.TimeoutExpired:
        drive.kill()
        rc = -1
    drive_log.close()
    logcat.kill()
    (wdir / "events.json").write_text(json.dumps({"segs": segs, "events": events, "seed": seed},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")
    status = "성공" if rc == 0 else f"종료 코드 {rc} (기록 확인: flutter_drive.log)"
    log(f"[{lang}] 녹화 완료 ({len(segs)}조각, {size / 1e6:.1f}MB), 시연 {status}")
    if rc != 0 and not ended.is_set():
        raise RuntimeError(f"[{lang}] 시연이 끝까지 진행되지 않았습니다. 기록: {wdir / 'flutter_drive.log'}")


# ---------------------------------------------------------------- 글자·그림 도우미
def wrap(text: str, font: ImageFont.FreeTypeFont, max_w: int, cjk: bool) -> list[str]:
    out: list[str] = []
    for para in text.split("\n"):
        units = list(para) if cjk else para.split(" ")
        sep = "" if cjk else " "
        line = ""
        for u in units:
            cand = (line + sep + u) if line else u
            if font.getlength(cand) <= max_w or not line:
                line = cand
            else:
                out.append(line)
                line = u
        out.append(line)
    return out


def fmt_num(n: int, lang: str) -> str:
    s = f"{int(n):,}"
    if lang in ("de", "es", "pt", "vi"):
        return s.replace(",", ".")
    if lang == "fr":
        return s.replace(",", "\u202f")
    return s


def ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int(sec % 3600 // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def ass_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("{", "(").replace("}", ")")


def ass_head(fname: str) -> str:
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Box,Arial,20,&H00000000,&H00000000,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
Style: Txt,{fname},80,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,2,0,5,30,30,30,1
Style: Tap,Arial,20,&H70FFFFFF,&H70FFFFFF,&H30303030,&H00000000,0,0,0,0,100,100,0,0,1,4,0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def box_rows(t0: float, t1: float, lines: list[str], cy: int, lang: str) -> list[str]:
    """참고 이미지처럼 화면 가로 전체의 검은색 반투명 상자 + 흰 글씨 (둘째 줄은 노란색)."""
    fpath, _ = cap_font(lang)
    cjk = lang == "ja"
    max_w = W - 110
    # libass 는 글꼴의 (위+아래 여백) 높이를 크기로 맞춰서, Noto 글꼴은 숫자보다 약 0.7배로 보입니다.
    m = 0.72
    chosen = None
    for size1 in (136, 128, 120, 112, 104, 96, 88):
        size2 = int(size1 * 0.74)
        f1 = ImageFont.truetype(str(fpath), int(size1 * m))
        f2 = ImageFont.truetype(str(fpath), int(size2 * m))
        l1 = wrap(lines[0], f1, max_w, cjk)
        l2 = wrap(lines[1], f2, max_w, cjk) if len(lines) > 1 and lines[1] else []
        if len(l1) == 1 and len(l2) <= 1:
            chosen = (size1, size2, l1, l2)
            break
    if chosen is None:   # 한 줄에 안 들어가면 작은 크기로 줄바꿈
        size1, size2 = 96, 72
        l1 = wrap(lines[0], ImageFont.truetype(str(fpath), int(size1 * m)), max_w, cjk)
        l2 = wrap(lines[1], ImageFont.truetype(str(fpath), int(size2 * m)), max_w, cjk) \
            if len(lines) > 1 and lines[1] else []
    else:
        size1, size2, l1, l2 = chosen
    text_h = (len(l1) * size1 + len(l2) * size2) * 0.86
    bh = int(text_h + 90)
    y0 = int(cy - bh / 2)
    fade = "\\fad(200,250)"
    rect = f"m 0 0 l {W} 0 l {W} {bh} l 0 {bh}"
    txt = f"{{\\fs{size1}}}" + "\\N".join(ass_escape(x) for x in l1)
    if l2:
        txt += f"\\N{{\\fs{size2}\\c&H46E0FD&}}" + "\\N".join(ass_escape(x) for x in l2)
    return [
        f"Dialogue: 0,{ass_time(t0)},{ass_time(t1)},Box,,0,0,0,,"
        f"{{\\an7\\pos(0,{y0})\\1c&H000000&\\1a&H5A&\\bord0\\shad0{fade}\\p1}}{rect}",
        f"Dialogue: 1,{ass_time(t0)},{ass_time(t1)},Txt,,0,0,0,,{{\\an5\\pos({W // 2},{cy}){fade}}}{txt}",
    ]


# ---------------------------------------------------------------- 합성 계획 (계산 대기 잘라내기)
WAIT_KEEP_HEAD = 1.3  # "적용"을 누른 뒤 계산 중 화면을 보여 주는 시간(초)
WAIT_KEEP_TAIL = 0.8  # 결과가 나오기 직전 남겨 두는 시간(초)
RESULT_KEYS = {"filter", "filterAll", "filterBulk", "filterUndo", "incexDone", "result"}


def plan_cuts(events: list[dict], start: float, stop: float) -> list[tuple[float, float]]:
    """보여 줄 구간 목록(기기 시각 ms). 계산이 오래 걸린 부분의 가운데를 잘라냅니다."""
    cuts = []
    last_tap = None
    for e in events:
        if e["k"] == "tap" and e.get("for") in ("apply", "extract"):
            last_tap = e["u"]
        elif e["k"] in RESULT_KEYS and last_tap is not None:
            a, b = last_tap + WAIT_KEEP_HEAD * 1000, e["u"] - WAIT_KEEP_TAIL * 1000
            if b - a > 500:
                cuts.append((a, b))
            last_tap = None
    keep, cur = [], start
    for a, b in cuts:
        if a > cur:
            keep.append((cur, min(a, stop)))
        cur = max(cur, b)
    if cur < stop:
        keep.append((cur, stop))
    return [(a, b) for a, b in keep if b - a > 30]


def probe(tools: dict[str, str], f: Path) -> tuple[int, int, float]:
    r = subprocess.run([tools["ffprobe"], "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height:format=duration", "-of", "json", str(f)],
                       capture_output=True, text=True, creationflags=NO_WINDOW)
    j = json.loads(r.stdout)
    s = j["streams"][0]
    return int(s["width"]), int(s["height"]), float(j["format"]["duration"])


def caption_boxes(events: list[dict], cap: dict, lang: str) -> list[tuple[float, float, list[str], int]]:
    """(시작 기기시각 ms, 보여 줄 실제 시간 초, [큰 줄, 작은 줄], 상자 가운데 y)"""
    f = lambda n: fmt_num(int(n), lang)  # noqa: E731
    out = []
    for e in events:
        k = e["k"]
        if k == "step":
            out.append((e["u"], 2.9, cap[f"s{e['i']}"], 960))
        elif k == "incexDone":
            inc = ", ".join(map(str, e.get("inc", [])))
            exc = ", ".join(map(str, e.get("exc", [])))
            l1, l2 = cap["incex"]
            out.append((e["u"] + 150, 1.9, [l1.format(inc=inc, exc=exc), l2.format(b=f(e["to"]))], 1500))
        elif k == "filtersDone" and e.get("count", 0):
            l1, l2 = cap["filters"]
            out.append((e["u"] + 100, 2.5, [l1.format(k=e["count"]), l2.format(a=f(e["from"]), b=f(e["n"]))], 960))
        elif k == "result":
            l1, l2 = cap["result"]
            out.append((e["u"] + 150, 2.6, [l1.format(n=e["n"]), l2], 1580))
    return out


def build_ass(path: Path, lang: str, cap: dict, events: list[dict], tf, out_len: float,
              dpr: float, rec_w: int, rec_h: int) -> None:
    _, fname = cap_font(lang)
    rows: list[str] = []
    boxes = caption_boxes(events, cap, lang)
    starts = [tf(u) for u, *_ in boxes]
    for i, (u, dur, lines, cy) in enumerate(boxes):
        t0 = starts[i]
        t1 = tf(u + dur * 1000)
        if i + 1 < len(boxes):
            t1 = min(t1, starts[i + 1] - 0.05)
        t1 = min(t1, out_len - 0.1)
        if t1 - t0 < 0.6:
            continue
        rows += box_rows(t0, t1, lines, cy, lang)

    sx, sy = W / rec_w, H / rec_h
    circle = "m -40 0 b -40 -22 -22 -40 0 -40 b 22 -40 40 -22 40 0 b 40 22 22 40 0 40 b -22 40 -40 22 -40 0"
    for e in events:
        if e["k"] != "tap":
            continue
        t = tf(e["u"])
        if t < 0 or t > out_len:
            continue
        x = e["x"] * dpr * sx
        y = e["y"] * dpr * sy
        rows.append(f"Dialogue: 2,{ass_time(t)},{ass_time(t + 0.55)},Tap,,0,0,0,,"
                    f"{{\\an5\\pos({x:.0f},{y:.0f})\\fad(60,300)\\t(0,550,\\fscx135\\fscy135)\\p1}}{circle}")
    path.write_text(ass_head(fname) + "\n".join(rows) + "\n", encoding="utf-8-sig")


def build_recap_ass(path: Path, lang: str, cap: dict) -> None:
    """①~⑤ 정리 화면: 제목과 다섯 줄이 차례로 나타납니다."""
    _, fname = cap_font(lang)
    fpath, _ = cap_font(lang)
    rows = []
    title_size = 124
    f_title = ImageFont.truetype(str(fpath), int(title_size * 0.72))
    while f_title.getlength(cap["recap_title"]) > W - 120 and title_size > 72:
        title_size -= 6
        f_title = ImageFont.truetype(str(fpath), int(title_size * 0.72))
    end = ass_time(RECAP_SEC + 1)
    rows.append(f"Dialogue: 1,0:00:00.15,{end},Txt,,0,0,0,,"
                f"{{\\an5\\pos({W // 2},470)\\fs{title_size}\\c&H46E0FD&\\fad(300,0)}}{ass_escape(cap['recap_title'])}")
    disc = "m -52 0 b -52 -29 -29 -52 0 -52 b 29 -52 52 -29 52 0 b 52 29 29 52 0 52 b -29 52 -52 29 -52 0"
    # 다섯 줄 모두 같은 크기: 가장 긴 줄이 들어가는 크기로
    size = 96
    while size > 56 and max(ImageFont.truetype(str(fpath), int(size * 0.72)).getlength(x)
                            for x in cap["recap"]) > W - 400:
        size -= 4
    for i, text in enumerate(cap["recap"]):
        y = 690 + i * 190
        t0 = ass_time(0.5 + i * 0.38)
        rows.append(f"Dialogue: 1,{t0},{end},Box,,0,0,0,,"
                    f"{{\\an7\\pos(190,{y})\\1c&H46E0FD&\\1a&H00&\\bord0\\shad0\\fad(250,0)\\p1}}{disc}")
        rows.append(f"Dialogue: 2,{t0},{end},Txt,,0,0,0,,"
                    f"{{\\an5\\pos(190,{y})\\fs84\\c&H272828&\\bord0\\fad(250,0)}}{i + 1}")
        rows.append(f"Dialogue: 2,{t0},{end},Txt,,0,0,0,,"
                    f"{{\\an4\\pos(285,{y})\\fs{size}\\fad(250,0)}}{ass_escape(text)}")
    path.write_text(ass_head(fname) + "\n".join(rows) + "\n", encoding="utf-8-sig")


def make_recap_bg(frame: Path, path: Path) -> None:
    img = Image.open(frame).convert("RGB").resize((W, H), Image.LANCZOS)
    img = img.filter(ImageFilter.GaussianBlur(22))
    dark = Image.new("RGB", (W, H), (0, 0, 0))
    Image.blend(img, dark, 0.62).save(path)


def make_endcard(path: Path, lang: str, cap: dict) -> None:
    """다운로드 방법 화면: 아이콘, 앱 이름, 'Google Play에서 검색' + 검색창, 무료 다운로드, 안내 문구."""
    img = Image.new("RGB", (W, H), BRAND_YELLOW)
    d = ImageDraw.Draw(img)
    fpath, _ = cap_font(lang)
    name = cap["app_name"]
    name_font = APP_FONT_KO if (lang == "ko" and APP_FONT_KO.exists()) else fpath
    icon_src = PROJECT / "5_store_assets" / "play_store_icon_512.png"
    # 아이콘(로고): 200px (2026-12-13 사용자 요청으로 400px 에서 50% 축소). 앱 이름 위치는 그대로.
    s = 200
    top = 650 - s - 40
    if icon_src.exists():
        icon = Image.open(icon_src).convert("RGBA").resize((s, s), Image.LANCZOS)
        mask = Image.new("L", icon.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, s, s), radius=45, fill=255)
        x = (W - s) // 2
        sh = Image.new("L", (W, H), 0)
        ImageDraw.Draw(sh).rounded_rectangle((x + 4, top + 9, x + s + 4, top + s + 9), radius=45, fill=120)
        img.paste((150, 130, 20), (0, 0), sh.filter(ImageFilter.GaussianBlur(10)))
        img.paste(icon, (x, top), mask)
    d.text((W / 2, 700), name, font=ImageFont.truetype(str(name_font), 108), fill=DARK, anchor="mt")
    # Google Play 에서 검색
    d.text((W / 2, 900), cap["dl1"], font=ImageFont.truetype(str(fpath), 54), fill=DARK, anchor="mt")
    # 검색창 모양
    bx0, by0, bx1, by1 = 110, 1000, W - 110, 1150
    sh = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh).rounded_rectangle((bx0 + 4, by0 + 10, bx1 + 4, by1 + 10), radius=75, fill=90)
    img.paste((170, 150, 30), (0, 0), sh.filter(ImageFilter.GaussianBlur(12)))
    d.rounded_rectangle((bx0, by0, bx1, by1), radius=75, fill=(255, 255, 255))
    # 돋보기는 왼쪽 그대로, 앱 이름만 검색창 가운데에
    cx, cy = bx0 + 85, (by0 + by1) // 2
    d.ellipse((cx - 26, cy - 30, cx + 18, cy + 14), outline=(95, 99, 104), width=7)
    d.line((cx + 12, cy + 8, cx + 34, cy + 30), fill=(95, 99, 104), width=9)
    d.text(((bx0 + bx1) / 2, cy), name, font=ImageFont.truetype(str(fpath), 60),
           fill=(32, 33, 36), anchor="mm")
    # 무료 다운로드 버튼
    f_btn = ImageFont.truetype(str(fpath), 56)
    tw = f_btn.getlength(cap["dl2"])
    pw = max(560, int(tw + 160))
    d.rounded_rectangle(((W - pw) // 2, 1250, (W + pw) // 2, 1380), radius=65, fill=(20, 20, 20))
    d.text((W / 2, 1315), cap["dl2"], font=f_btn, fill=(255, 255, 255), anchor="mm")
    # 안내 문구
    f_small = ImageFont.truetype(str(fpath), 36)
    y = 1560
    for ln in wrap(cap["disclaimer"], f_small, 920, lang == "ja"):
        d.text((W / 2, y), ln, font=f_small, fill=(70, 65, 40), anchor="mt")
        y += 54
    img.save(path)


# ---------------------------------------------------------------- 배경음악
def pick_bgm(seed: int, need_sec: float, avoid: set[str]) -> dict | None:
    """바탕화면 '쇼츠 만들기'(blog-auto-post) 의 BGM 폴더에서, 그 프로그램이 검사해 통과시킨 곡만 고릅니다."""
    folder = Path(CONFIG.get("bgm_folder", "")).expanduser()
    if not folder.is_dir():
        return None
    check = folder / "bgm_check.json"
    items: list[dict] = []
    if check.exists():
        data = json.loads(check.read_text(encoding="utf-8"))
        for v in data.values():
            if (isinstance(v, dict) and v.get("approved") and float(v.get("usable_sec", 0)) >= need_sec + 1
                    and (folder / v["file"]).exists()):
                items.append(v)
    if not items:
        return None
    items.sort(key=lambda v: v["file"])
    fresh = [v for v in items if v["file"] not in avoid] or items
    v = random.Random(seed).choice(fresh)
    return {"path": str(folder / v["file"]), "file": v["file"], "title": v.get("title", ""),
            "artist": v.get("artist", ""), "start": float(v.get("start_sec", 0.0))}


# ---------------------------------------------------------------- 합성
def make_thumbnail(tools: dict[str, str], lang: str, wdir: Path, out: Path) -> Path:
    """썸네일: 앱을 실행하면 처음 보이는 첫 페이지(홈) 화면 — 그 영상의 언어·복권으로 바뀐 직후, 설명 상자 없이.

    녹화 원본에서 복권을 고른 뒤(gamePicked) 화면이 자리 잡은 순간을 1080x1920 JPG(2MB 이하)로 저장합니다.
    """
    data = json.loads((wdir / "events.json").read_text(encoding="utf-8"))
    by = {e["k"]: e for e in data["events"]}
    after = next((e for e in data["events"] if e["k"] == "step" and e.get("i") == 3), None)
    if "gamePicked" in by:
        u = by["gamePicked"]["u"] + 1500
        if after:
            u = min(u, after["u"] - 150)
    else:
        u = by["open"]["u"] + 1500
    for sg in data["segs"]:
        t = (u - sg["t0"]) / 1000
        if t >= 0 and (wdir / sg["file"]).exists():
            _, _, ln = probe(tools, wdir / sg["file"])
            if t <= ln:
                break
    else:
        raise RuntimeError(f"[{lang}] 썸네일로 쓸 장면을 녹화에서 찾지 못했습니다.")
    out.parent.mkdir(parents=True, exist_ok=True)
    for q in (2, 4, 7):
        subprocess.run([tools["ffmpeg"], "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(wdir / sg["file"]),
                        "-frames:v", "1", "-vf", "scale=1080:1920:flags=lanczos", "-q:v", str(q), str(out)],
                       check=True)
        if out.stat().st_size < 1_900_000:
            break
    return out


def compose(tools: dict[str, str], lang: str, wdir: Path, out: Path, cap: dict, bgm: dict | None) -> dict:
    data = json.loads((wdir / "events.json").read_text(encoding="utf-8"))
    events, segs = data["events"], data["segs"]
    meta = next(e for e in events if e["k"] == "meta")
    by = {e["k"]: e for e in events}
    if "open" not in by or not segs:
        raise RuntimeError(f"[{lang}] 시연 기록이 불완전합니다 (events.json)")
    for sg in segs:
        sg["w"], sg["h"], sg["len"] = probe(tools, wdir / sg["file"])
        sg["t1"] = sg["t0"] + sg["len"] * 1000
    rec_w, rec_h = segs[0]["w"], segs[0]["h"]

    start = by["open"]["u"] - 300
    stop = min(by["end"]["u"] + 200 if "end" in by else segs[-1]["t1"], segs[-1]["t1"])
    keep = plan_cuts(events, start, stop)
    pieces = []
    for a, b in keep:
        for i, sg in enumerate(segs):
            lo, hi = max(a, sg["t0"]), min(b, sg["t1"])
            if hi - lo > 30:
                pieces.append((i, lo, hi))
    if not pieces:
        raise RuntimeError(f"[{lang}] 녹화 영상과 시연 기록의 시각이 맞지 않습니다.")

    def shown_before(u: float) -> float:
        return sum(max(0.0, min(u, hi) - lo) for _, lo, hi in pieces) / 1000

    outro = RECAP_SEC + END_SEC - 2 * XF
    app_len = shown_before(float("inf"))
    speed = 1.0
    if app_len + outro > TARGET_MAX - 1:
        speed = app_len / (TARGET_MAX - 2 - outro)
    elif app_len + outro < TARGET_MIN + 1:
        speed = app_len / (TARGET_MIN + 2 - outro)
    if not 0.85 <= speed <= 1.3:
        log(f"[{lang}] 참고: 길이를 맞추려면 속도 {speed:.2f}배가 필요해 0.85~1.3배로 제한합니다.")
        speed = min(1.3, max(0.85, speed))
    out_len = app_len / speed
    total = out_len + outro
    tf = lambda u: shown_before(u) / speed  # noqa: E731

    build_ass(wdir / "captions.ass", lang, cap, events, tf, out_len, meta["dpr"], rec_w, rec_h)
    build_recap_ass(wdir / "recap.ass", lang, cap)
    # 마지막 화면을 흐리게 해서 정리 화면 배경으로
    li, _, lhi = pieces[-1]
    last_t = max(0.0, min((lhi - segs[li]["t0"]) / 1000 - 0.2, segs[li]["len"] - 1.0))
    subprocess.run([tools["ffmpeg"], "-y", "-loglevel", "error", "-ss", f"{last_t:.3f}", "-i", segs[li]["file"],
                    "-frames:v", "1", "last.png"], cwd=wdir, creationflags=NO_WINDOW)
    make_recap_bg(wdir / "last.png", wdir / "recap_bg.png")
    make_endcard(wdir / "endcard.png", lang, cap)
    fonts = wdir / "fonts"
    if fonts.exists():
        shutil.rmtree(fonts)
    fonts.mkdir()
    shutil.copy(cap_font(lang)[0], fonts / cap_font(lang)[0].name)

    n = len(segs)
    inputs = [x for sg in segs for x in ("-i", sg["file"])]
    inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{RECAP_SEC:.3f}", "-i", "recap_bg.png",
               "-loop", "1", "-framerate", str(FPS), "-t", f"{END_SEC:.3f}", "-i", "endcard.png"]
    if bgm:
        vol = float(CONFIG.get("bgm_volume", 0.32))
        inputs += ["-i", bgm["path"]]
        audio = (f"[{n + 2}:a]atrim=start={bgm['start']:.3f}:duration={total:.3f},asetpts=PTS-STARTPTS,"
                 f"volume={vol},afade=t=in:d=0.8,afade=t=out:st={total - 2.5:.3f}:d=2.5,"
                 f"aresample=48000,aformat=channel_layouts=stereo[a]")
    else:
        inputs += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        audio = f"[{n + 2}:a]anull[a]"

    cuts = []
    for j, (i, lo, hi) in enumerate(pieces):
        a, b = (lo - segs[i]["t0"]) / 1000, (hi - segs[i]["t0"]) / 1000
        cuts.append(f"[{i}:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,"
                    f"fps={FPS},scale={rec_w}:{rec_h},setsar=1[p{j}]")
    joined = "".join(f"[p{j}]" for j in range(len(pieces)))
    graph = ";".join([
        *cuts,
        f"{joined}concat=n={len(pieces)}:v=1:a=0,setpts=PTS/{speed:.5f},fps={FPS},"
        f"scale={W}:{H}:flags=lanczos,setsar=1,ass=captions.ass:fontsdir=fonts,"
        f"format=yuv420p,settb=AVTB[main]",
        f"[{n}:v]fps={FPS},scale={W}:{H},setsar=1,ass=recap.ass:fontsdir=fonts,format=yuv420p,settb=AVTB[recap]",
        f"[{n + 1}:v]fps={FPS},scale={W}:{H},setsar=1,format=yuv420p,settb=AVTB[end]",
        f"[main][recap]xfade=transition=fade:duration={XF}:offset={out_len - XF:.3f}[m1]",
        f"[m1][end]xfade=transition=fade:duration={XF}:offset={out_len + RECAP_SEC - 2 * XF:.3f}[v]",
        audio,
    ])
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [tools["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error", *inputs,
           "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high",
           "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k",
           "-t", f"{total:.3f}", "-movflags", "+faststart", str(out.resolve())]
    r = subprocess.run(cmd, cwd=wdir, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError(f"[{lang}] 영상 합성 실패:\n{r.stderr[-2000:]}")
    log(f"[{lang}] 완성: {out.name} ({total:.1f}초" + (f", 속도 {speed:.2f}배" if speed != 1 else "") + ")")

    inc = by.get("incexDone", {})
    return {"file": out.name, "seconds": round(total, 1), "speed": round(speed, 3), "seed": data.get("seed"),
            "game": meta.get("game"),
            "choices": {"include": inc.get("inc"), "exclude": inc.get("exc"),
                        "filters": by.get("filtersDone", {}).get("count"), "extract": by.get("result", {}).get("n")},
            "bgm": {k: bgm[k] for k in ("file", "title", "artist")} if bgm else None}


# ---------------------------------------------------------------- 유튜브 제목·설명
def youtube_text(lang: str, day: str, bgm: dict | None) -> dict:
    meta = json.loads((HERE / "youtube_meta.json").read_text(encoding="utf-8"))
    m = meta[lang]
    titles = m["titles"]
    # 같은 그룹은 이틀에 한 번 만들어지므로, 만들 때마다 다음 제목으로 돌아갑니다.
    title = titles[(date.fromisoformat(day).toordinal() // 2) % len(titles)]
    music = ""
    if bgm:
        music = "\n" + meta["music_line"][lang].format(title=bgm["title"], artist=bgm["artist"])
    body = m["body"].replace("{play}", meta["play_url"]).replace("{music}", music).rstrip()
    body += "\n\n" + " ".join(m["tags"])
    return {"title": title, "description": body, "tags": [t.lstrip("#") for t in m["tags"]]}


def write_guide(folder: Path, info: dict) -> None:
    md = [f"# 로또대장 쇼츠 — {info['date']} {info['group']}그룹", "",
          "- 자동 업로드: 바탕화면 '로또리더 영상 만들기' → **유튜브에 올리기** (채널 로그인 필요)",
          "- 직접 올릴 때: YouTube Studio → 만들기 → 동영상 업로드, 아래 제목·설명을 붙여 넣기",
          "- 아동용 아님 · 변경/합성 콘텐츠 아님(실제 앱 화면 녹화)", ""]
    for lang, v in info["videos"].items():
        yt = v["youtube"]
        md += [f"## {LANG_KO[lang]} — `{v['file']}` ({v['seconds']:.0f}초)", "",
               "**제목**", "```", yt["title"], "```", "**설명**", "```", yt["description"], "```", ""]
    (folder / "업로드_안내.md").write_text("\n".join(md), encoding="utf-8")


# ---------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description="로또대장 홍보 쇼츠 자동 제작")
    ap.add_argument("--group", default="auto", help="auto(오늘 차례) / A / B")
    ap.add_argument("--langs", default="", help="쉼표로 구분 (지정하면 그룹 대신 이 언어만)")
    ap.add_argument("--day", default=date.today().isoformat(), help="날짜 (기본 오늘)")
    ap.add_argument("--upload", action="store_true", help="만든 뒤 유튜브에 올리기")
    ap.add_argument("--privacy", default="", help="public / unlisted / private (기본: 설정 파일)")
    ap.add_argument("--compose-only", action="store_true", help="녹화 없이 work 폴더의 녹화로 다시 합성")
    ap.add_argument("--thumbs-only", action="store_true",
                    help="녹화·합성 없이 그 날짜·그룹 폴더의 썸네일만 다시 만듦 (work 폴더의 녹화 사용)")
    ap.add_argument("--keep-emulator", action="store_true", help="끝난 뒤 에뮬레이터를 끄지 않음")
    ap.add_argument("--log", action="store_true", help="진행 기록을 로또리더영상\\_기록 폴더에 파일로 남김 (예약 실행용)")
    args = ap.parse_args()
    if args.log or sys.stdout is None:   # 예약 작업(pythonw)으로 실행되면 화면이 없어 파일로 남깁니다
        logdir = OUT_ROOT / "_기록"
        logdir.mkdir(parents=True, exist_ok=True)
        f = open(logdir / f"{datetime.now():%Y-%m-%d_%H%M}.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = f

    groups = CONFIG["groups"]
    group = next_group() if args.group == "auto" else args.group.upper()
    if group not in groups:
        sys.exit(f"[중단] 없는 그룹: {group} (가능: {', '.join(groups)})")
    langs = [l.strip() for l in args.langs.split(",") if l.strip()] or list(groups[group])
    bad = [l for l in langs if l not in ALL_LANGS]
    if bad:
        sys.exit(f"[중단] 지원하지 않는 언어: {bad}")

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    if args.thumbs_only:
        folder = group_folder(args.day, group)
        info_path = folder / "영상정보.json"
        if not info_path.exists():
            sys.exit(f"[중단] 영상 폴더가 없습니다: {folder}")
        info = json.loads(info_path.read_text(encoding="utf-8"))
        tools = find_tools()
        for lang in langs:
            if lang not in info["videos"] or not (WORK / lang / "events.json").exists():
                log(f"[{lang}] 영상 또는 녹화가 없어 건너뜁니다.")
                continue
            th = make_thumbnail(tools, lang, WORK / lang, folder / f"lottoleader_{lang}_썸네일.jpg")
            info["videos"][lang]["thumbnail"] = th.name
            log(f"[{lang}] 썸네일: {th.name} ({th.stat().st_size // 1024}KB)")
        info_path.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        return
    if LOCK_FILE.exists() and time.time() - LOCK_FILE.stat().st_mtime < 3 * 3600:
        sys.exit("[중단] 다른 영상 만들기가 진행 중입니다. (3시간 넘게 남아 있으면 _작업중.lock 을 지우세요)")
    LOCK_FILE.write_text(str(os.getpid()), encoding="utf-8")

    folder = group_folder(args.day, group)
    log(f"=== {args.day} {group}그룹: {', '.join(LANG_KO[l] for l in langs)} ===")
    log(f"저장 위치: {folder}")
    tools = find_tools()
    caps = json.loads((HERE / "captions.json").read_text(encoding="utf-8"))
    info_path = folder / "영상정보.json"
    info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else \
        {"date": args.day, "group": group, "videos": {}}

    dev = Device(tools, CONFIG.get("avd", "Pixel_8"))
    failed: list[str] = []
    used_bgm: set[str] = {v["bgm"]["file"] for v in info["videos"].values() if v.get("bgm")}
    try:
        if not args.compose_only:
            dev.connect()
            dev.prepare_display()
        for lang in langs:
            wdir = WORK / lang
            seed = seed_for(args.day, lang)
            try:
                if not args.compose_only:
                    record_language(dev, lang, wdir, seed)
                elif not (wdir / "events.json").exists():
                    log(f"[{lang}] 녹화가 없어 건너뜁니다.")
                    continue
                bgm = pick_bgm(seed, TARGET_MAX + 2, used_bgm)
                if bgm:
                    used_bgm.add(bgm["file"])
                else:
                    log(f"[{lang}] 참고: 배경음악 폴더를 찾지 못해 음악 없이 만듭니다.")
                v = compose(tools, lang, wdir, folder / f"lottoleader_{lang}.mp4", caps[lang], bgm)
                v["youtube"] = youtube_text(lang, args.day, bgm)
                try:
                    v["thumbnail"] = make_thumbnail(tools, lang, wdir, folder / f"lottoleader_{lang}_썸네일.jpg").name
                except Exception as e:  # noqa: BLE001  썸네일이 없어도 영상은 올림
                    log(f"[{lang}] 참고: 썸네일을 만들지 못했습니다 ({e})")
                info["videos"][lang] = v
                folder.mkdir(parents=True, exist_ok=True)
                info_path.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
            except Exception as e:  # noqa: BLE001  한 언어가 실패해도 나머지는 계속
                failed.append(lang)
                log(f"[{lang}] 실패: {e}")
    finally:
        if not args.compose_only:
            dev.restore_display()
            if CONFIG.get("close_emulator_after", True) and not args.keep_emulator:
                dev.shutdown()
        LOCK_FILE.unlink(missing_ok=True)

    if info["videos"]:
        write_guide(folder, info)
        if not args.langs and not args.compose_only:
            record_made(group, args.day, folder, sorted(info["videos"]))
    log(f"\n완료: {folder}" + (f"  (실패: {', '.join(failed)})" if failed else ""))

    if args.upload and info["videos"]:
        import youtube_upload
        st = youtube_upload.status()
        if not (st["logged_in"] and st["channel"]):
            log("유튜브 채널이 아직 연결되지 않아 올리지 않았어요 (관리 화면 '유튜브 연결').")
        else:
            youtube_upload.upload_folder(folder, args.privacy or None)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
