"""로또대장 홍보 쇼츠(9:16, 100~120초) 자동 제작기

하는 일 (언어마다):
  1) 안드로이드 에뮬레이터를 9:16 화면(1080x1920)으로 맞춥니다.
  2) 앱 소스의 자동 시연(integration_test/promo_demo_test.dart)을 실행하며 화면을 녹화합니다.
     시연: 언어 → 복권 선택 → 많이/적게 나온 번호 → 필터를 하나씩 켜며 남은 조합 수 감소
           → 번호 제외·포함 → 번호 추출 → 기록 → 당첨번호
  3) 녹화 영상에 자막(해당 언어)·터치 표시·끝 화면을 붙여 쇼츠 영상(mp4)을 만듭니다.
  4) YouTube 제목·설명·해시태그와 2일 업로드 계획을 만듭니다.

사용법 (PowerShell, 이 폴더에서):
  python make_shorts.py                    # 8개 언어 전부
  python make_shorts.py --langs ko,en      # 일부 언어만
  python make_shorts.py --bgm music.mp3    # 배경음악 넣기 (저작권 걱정 없는 음악만)
  python make_shorts.py --compose-only     # 녹화는 건너뛰고 이미 녹화한 영상으로 다시 합성

결과: output\\<날짜>\\lottoleader_shorts_<언어>.mp4, 업로드_계획.md
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import date
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
APP = PROJECT / "1_app_flutter" / "lotto_app"
WORK = HERE / "work"
OUT_ROOT = HERE / "output"

ALL_LANGS = ["ko", "en", "ja", "es", "fr", "de", "pt", "vi"]

# ---- 화면 배치 (1080x1920) ----
W, H = 1080, 1920
PHONE_W = 780
PHONE_H = round(PHONE_W * 16 / 9)  # 1387
PHONE_X = (W - PHONE_W) // 2
PHONE_Y = 450
BEZEL = 16
PANEL = (40, 120, W - 40, 420)  # 자막 상자
END_SEC = 6.0
FPS = 30
TARGET_MIN, TARGET_MAX = 100.0, 120.0

BRAND_YELLOW = (253, 224, 70)
DARK = (40, 39, 39)

WIN_FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
FONTS = {
    # 언어: (파일, ASS 글꼴 이름)
    "ko": (APP / "assets" / "fonts" / "esamanru Bold.ttf", "esamanru"),
    "ja": (WIN_FONTS / "NotoSansJP-Bold.ttf", "Noto Sans JP"),
    "latin": (WIN_FONTS / "NotoSans-Bold.ttf", "Noto Sans"),
}
# 자막(libass)용 글꼴. 한국어는 libass 가 이사만루를 찾지 못해 Noto Sans KR 을 씁니다(끝 화면은 이사만루).
CAPTION_FONTS = {"ko": (WIN_FONTS / "NotoSansKR-Bold.ttf", "Noto Sans KR")}
APP_NAME = {"ko": "로또대장"}


def caption_font_for(lang: str) -> tuple[Path, str]:
    return CAPTION_FONTS.get(lang) or font_for(lang)


def font_for(lang: str) -> tuple[Path, str]:
    return FONTS.get(lang, FONTS["latin"])


def log(msg: str) -> None:
    print(msg, flush=True)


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
        "flutter": shutil.which("flutter") or "",
        "ffmpeg": shutil.which("ffmpeg") or "",
        "ffprobe": shutil.which("ffprobe") or "",
    }
    missing = [k for k, v in tools.items() if not v or not Path(v).exists()]
    if missing:
        sys.exit(f"[중단] 필요한 프로그램을 찾지 못했습니다: {', '.join(missing)}")
    return tools


# ---------------------------------------------------------------- 에뮬레이터
class Device:
    def __init__(self, tools: dict[str, str], avd: str):
        self.t = tools
        self.avd = avd
        self.serial = ""

    def adb(self, *args: str, check: bool = True, timeout: int = 60) -> str:
        cmd = [self.t["adb"]] + (["-s", self.serial] if self.serial else []) + list(args)
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout)
        if check and r.returncode != 0:
            raise RuntimeError(f"adb {' '.join(args)} 실패: {r.stderr.strip()}")
        return r.stdout

    def connect(self) -> None:
        lines = self.adb("devices").splitlines()[1:]
        devs = [l.split()[0] for l in lines if l.strip().endswith("\tdevice")]
        emus = [d for d in devs if d.startswith("emulator-")]
        if emus:
            self.serial = emus[0]
            log(f"에뮬레이터 연결됨: {self.serial}")
            return
        log(f"에뮬레이터({self.avd})를 켭니다. 1~2분 걸릴 수 있습니다...")
        # 이 PC 에서는 스냅샷 복원·GPU 가속으로 켜면 에뮬레이터가 꺼져서, 새로 부팅 + 소프트웨어 그래픽을 씁니다.
        WORK.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([self.t["emulator"], "-avd", self.avd, "-no-boot-anim", "-no-audio",
                          "-no-snapshot", "-gpu", "swiftshader_indirect", "-memory", "4096"],
                         stdout=open(WORK / "emulator.log", "w"), stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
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


# ---------------------------------------------------------------- 녹화
def record_language(dev: Device, lang: str, wdir: Path) -> None:
    wdir.mkdir(parents=True, exist_ok=True)
    events: list[dict] = []
    ready, ended = threading.Event(), threading.Event()

    dev.adb("logcat", "-c", check=False)
    logcat = subprocess.Popen([dev.t["adb"], "-s", dev.serial, "logcat", "-v", "raw", "-s", "flutter:I"],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                              encoding="utf-8", errors="replace")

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
         f"--dart-define=PROMO_LANG={lang}", "--dart-define=SCREENSHOT_MODE=true"],
        cwd=APP, stdout=drive_log, stderr=subprocess.STDOUT)

    end = time.time() + 1500
    while not ready.wait(2):
        if drive.poll() is not None or time.time() > end:
            logcat.kill()
            sys.exit(f"[중단] [{lang}] 시연이 시작되지 않았습니다. 기록: {wdir / 'flutter_drive.log'}")

    # 휴대폰 화면 녹화는 한 번에 최대 3분이라, 끝날 때까지 여러 조각으로 이어서 녹화합니다.
    # 조각마다 시작 시각(기기 시계)을 함께 기록해 두었다가 합성할 때 이어 붙입니다.
    stop_flag = "/sdcard/promo_stop"
    dev.adb("shell", f"rm -f {stop_flag} /sdcard/promo_{lang}_*.mp4", check=False)
    loop = (f"i=0; while [ ! -f {stop_flag} ]; do echo SEG $i $(date +%s%N); "
            f"screenrecord --bit-rate 16000000 --time-limit 170 /sdcard/promo_{lang}_$i.mp4; "
            f"i=$((i+1)); done; echo DONE")
    rec = subprocess.Popen([dev.t["adb"], "-s", dev.serial, "shell", loop],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert rec.stdout
    segs: list[dict] = []

    def read_segs() -> None:
        for line in rec.stdout:  # type: ignore[union-attr]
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
    (wdir / "events.json").write_text(json.dumps({"segs": segs, "events": events}, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    status = "성공" if rc == 0 else f"종료 코드 {rc} (기록 확인: flutter_drive.log)"
    log(f"[{lang}] 녹화 완료 ({len(segs)}조각, {size / 1e6:.1f}MB), 시연 {status}")


# ---------------------------------------------------------------- 그림 만들기
def rounded(draw: ImageDraw.ImageDraw, box, r, fill) -> None:
    draw.rounded_rectangle(box, radius=r, fill=fill)


def make_background(path: Path) -> None:
    img = Image.new("RGB", (W, H), BRAND_YELLOW)
    # 그림자
    shadow = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((PHONE_X - BEZEL + 6, PHONE_Y - BEZEL + 14, PHONE_X + PHONE_W + BEZEL + 6,
                          PHONE_Y + PHONE_H + BEZEL + 14), radius=70, fill=110)
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    img.paste((150, 130, 20), (0, 0), shadow)
    d = ImageDraw.Draw(img)
    rounded(d, (PHONE_X - BEZEL, PHONE_Y - BEZEL, PHONE_X + PHONE_W + BEZEL, PHONE_Y + PHONE_H + BEZEL),
            64, (25, 25, 25))
    # 자막 상자
    ps = Image.new("L", (W, H), 0)
    ImageDraw.Draw(ps).rounded_rectangle((PANEL[0] + 4, PANEL[1] + 10, PANEL[2] + 4, PANEL[3] + 10),
                                         radius=40, fill=70)
    img.paste((170, 150, 30), (0, 0), ps.filter(ImageFilter.GaussianBlur(12)))
    rounded(d, PANEL, 40, (255, 255, 255))
    img.save(path)


def make_frame(path: Path) -> None:
    """앱 화면 위에 덮는 테두리: 앱의 네모난 모서리를 둥글게 가립니다."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((PHONE_X - BEZEL, PHONE_Y - BEZEL, PHONE_X + PHONE_W + BEZEL, PHONE_Y + PHONE_H + BEZEL),
                        radius=64, fill=(25, 25, 25, 255))
    hole = Image.new("L", (W, H), 0)
    ImageDraw.Draw(hole).rounded_rectangle((PHONE_X, PHONE_Y, PHONE_X + PHONE_W, PHONE_Y + PHONE_H),
                                           radius=48, fill=255)
    alpha = img.getchannel("A")
    alpha.paste(0, (0, 0), hole)
    img.putalpha(alpha)
    img.save(path)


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


def make_endcard(path: Path, lang: str, cap: dict) -> None:
    img = Image.new("RGB", (W, H), BRAND_YELLOW)
    d = ImageDraw.Draw(img)
    fpath, _ = font_for(lang)
    icon_src = PROJECT / "5_store_assets" / "play_store_icon_512.png"
    if icon_src.exists():
        icon = Image.open(icon_src).convert("RGBA").resize((380, 380), Image.LANCZOS)
        mask = Image.new("L", icon.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, 380, 380), radius=86, fill=255)
        sh = Image.new("L", (W, H), 0)
        ImageDraw.Draw(sh).rounded_rectangle((350 + 8, 420 + 16, 730 + 8, 800 + 16), radius=86, fill=120)
        img.paste((150, 130, 20), (0, 0), sh.filter(ImageFilter.GaussianBlur(20)))
        img.paste(icon, (350, 420), mask)
    name = APP_NAME.get(lang, "Lotto Leader")
    f_name = ImageFont.truetype(str(fpath), 104)
    d.text((W / 2, 900), name, font=f_name, fill=DARK, anchor="mt")
    # Google Play 알약 버튼
    f_btn = ImageFont.truetype(str(fpath), 50)
    lines = wrap(cap["end_sub"], f_btn, 820, lang == "ja")
    bh = 70 * len(lines) + 70
    rounded(d, (110, 1110, W - 110, 1110 + bh), bh // 2 if len(lines) == 1 else 50, (20, 20, 20))
    for i, ln in enumerate(lines):
        d.text((W / 2, 1110 + 35 + i * 70), ln, font=f_btn, fill=(255, 255, 255), anchor="mt")
    # 안내 문구
    f_small = ImageFont.truetype(str(fpath), 36)
    y = 1440
    for ln in wrap(cap["disclaimer"], f_small, 900, lang == "ja"):
        d.text((W / 2, y), ln, font=f_small, fill=(70, 65, 40), anchor="mt")
        y += 54
    img.save(path)


# ---------------------------------------------------------------- 자막 (ASS)
def fmt_num(n: int, lang: str) -> str:
    s = f"{n:,}"
    if lang in ("es", "pt", "de", "vi"):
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
    return s.replace("\\", "").replace("{", "(").replace("}", ")")


def caption_lines(e: dict, cap: dict, lang: str) -> list[str] | None:
    k = e["k"]
    f = lambda n: fmt_num(int(n), lang)  # noqa: E731
    if k == "hook":
        return [cap["hook1"], cap["hook2"].format(n=f(e["n"]))]
    if k in ("lang", "games", "freq", "exclude", "include", "result", "history", "winners"):
        return [cap[k]]
    if k == "filters":
        return [cap["filters1"], cap["filters2"]]
    if k == "filter":
        line = cap["filter"].format(i=e["i"], title=e.get("title", ""))
        if e["from"] == e["to"]:  # 이 복권에서는 줄어든 조합이 없으면 숫자 줄은 생략
            return [line]
        return [line, cap["remain"].format(a=f(e["from"]), b=f(e["to"]))]
    if k == "filterAll":
        return [cap["filterAll"], cap["remain"].format(a=f(e["from"]), b=f(e["to"]))]
    if k == "excludeDone":
        return [cap["exclude"] + "  " + " · ".join(map(str, e.get("nums", []))),
                cap["remain"].format(a=f(e["from"]), b=f(e["to"]))]
    if k == "includeDone":
        return [cap["include"] + "  " + " · ".join(map(str, e.get("nums", []))),
                cap["remain"].format(a=f(e["from"]), b=f(e["to"]))]
    if k == "extractReady":
        return [cap["extract1"], cap["extract2"].format(n=f(e["n"]))]
    return None


def build_ass(path: Path, lang: str, cap: dict, events: list[dict], tf, out_len: float,
              dpr: float, rec_w: int, rec_h: int) -> None:
    fpath, fname = caption_font_for(lang)
    cjk = lang == "ja"
    max_w = PANEL[2] - PANEL[0] - 60
    measure = 0.9  # libass 는 같은 크기에서 Pillow 보다 글자가 조금 작게 나옵니다
    panel_h = PANEL[3] - PANEL[1] - 40

    def block(lines: list[str]) -> str:
        """첫 줄은 검정(제목), 둘째 줄은 빨강(조합 수). 상자에 맞게 글자 크기를 줄입니다."""
        for size1 in (60, 56, 52, 48, 44, 40, 36):
            size2 = int(size1 * 1.12)
            f1 = ImageFont.truetype(str(fpath), int(size1 * measure))
            f2 = ImageFont.truetype(str(fpath), int(size2 * measure))
            l1 = wrap(lines[0], f1, max_w, cjk)
            l2 = wrap(lines[1], f2, max_w, cjk) if len(lines) > 1 else []
            height = len(l1) * size1 * 1.25 + len(l2) * size2 * 1.25
            if height <= panel_h:
                break
        parts = [f"{{\\fs{size1}\\c&H282727&}}" + "\\N".join(ass_escape(x) for x in l1)]
        if l2:
            parts.append(f"{{\\fs{size2}\\c&H2828C6&}}" + "\\N".join(ass_escape(x) for x in l2))
        return "\\N".join(parts)

    caps = [(tf(e["u"]), caption_lines(e, cap, lang)) for e in events]
    caps = [(t, ls) for t, ls in caps if ls]
    cy = (PANEL[1] + PANEL[3]) // 2
    rows = []
    for i, (t, ls) in enumerate(caps):
        t_end = caps[i + 1][0] if i + 1 < len(caps) else out_len
        if t_end - t < 0.3:
            continue
        rows.append(f"Dialogue: 0,{ass_time(t)},{ass_time(t_end)},Cap,,0,0,0,,"
                    f"{{\\an5\\pos({W // 2},{cy})\\fad(180,0)}}{block(ls)}")

    sx = PHONE_W / rec_w
    sy = PHONE_H / rec_h
    circle = "m -40 0 b -40 -22 -22 -40 0 -40 b 22 -40 40 -22 40 0 b 40 22 22 40 0 40 b -22 40 -40 22 -40 0"
    for e in events:
        if e["k"] != "tap":
            continue
        t = tf(e["u"])
        if t < 0 or t > out_len:
            continue
        x = PHONE_X + e["x"] * dpr * sx
        y = PHONE_Y + e["y"] * dpr * sy
        if not (PHONE_X <= x <= PHONE_X + PHONE_W and PHONE_Y <= y <= PHONE_Y + PHONE_H):
            continue
        rows.append(f"Dialogue: 1,{ass_time(t)},{ass_time(t + 0.55)},Tap,,0,0,0,,"
                    f"{{\\an5\\pos({x:.0f},{y:.0f})\\fad(60,300)\\t(0,550,\\fscx135\\fscy135)\\p1}}{circle}")

    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{fname},56,&H00272828,&H00272828,&H00FFFFFF,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,40,40,40,1
Style: Tap,Arial,20,&H70FFFFFF,&H70FFFFFF,&H30303030,&H00000000,0,0,0,0,100,100,0,0,1,4,0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    path.write_text(head + "\n".join(rows) + "\n", encoding="utf-8-sig")


# ---------------------------------------------------------------- 합성
def probe(tools: dict[str, str], f: Path) -> tuple[int, int, float]:
    r = subprocess.run([tools["ffprobe"], "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height:format=duration", "-of", "json", str(f)],
                       capture_output=True, text=True)
    j = json.loads(r.stdout)
    s = j["streams"][0]
    return int(s["width"]), int(s["height"]), float(j["format"]["duration"])


WAIT_KEEP_HEAD = 1.4  # "적용"을 누른 뒤 계산 중 화면을 보여 주는 시간(초)
WAIT_KEEP_TAIL = 0.9  # 결과가 나오기 직전 남겨 두는 시간(초)
RESULT_KEYS = {"filter", "filterAll", "excludeDone", "includeDone", "result"}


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


def compose(tools: dict[str, str], lang: str, wdir: Path, out: Path, cap: dict, bgm: Path | None) -> float:
    data = json.loads((wdir / "events.json").read_text(encoding="utf-8"))
    events = data["events"]
    segs = data.get("segs") or [{"file": "raw.mp4", "t0": data["t0"]}]  # 예전 기록과도 호환
    meta = next(e for e in events if e["k"] == "meta")
    by = {e["k"]: e for e in events}
    if "hook" not in by:
        sys.exit(f"[중단] [{lang}] 시연 기록이 불완전합니다 (events.json)")
    for sg in segs:
        sg["w"], sg["h"], sg["len"] = probe(tools, wdir / sg["file"])
        sg["t1"] = sg["t0"] + sg["len"] * 1000
    rec_w, rec_h = segs[0]["w"], segs[0]["h"]

    start = by["hook"]["u"] - 400
    stop = min(by["end"]["u"] + 300 if "end" in by else segs[-1]["t1"], segs[-1]["t1"])
    keep = plan_cuts(events, start, stop)
    # 보여 줄 구간을 녹화 조각별로 나눕니다 (조각 사이 0.x초 빈틈은 건너뜀)
    pieces = []
    for a, b in keep:
        for i, sg in enumerate(segs):
            lo, hi = max(a, sg["t0"]), min(b, sg["t1"])
            if hi - lo > 30:
                pieces.append((i, lo, hi))
    if not pieces:
        sys.exit(f"[중단] [{lang}] 녹화 영상과 시연 기록의 시각이 맞지 않습니다.")

    def shown_before(u: float) -> float:
        """기기 시각 u 이전에 영상에 실제로 들어간 길이(초)"""
        return sum(max(0.0, min(u, hi) - lo) for _, lo, hi in pieces) / 1000

    app_len = shown_before(float("inf"))
    speed = 1.0
    if app_len + END_SEC > TARGET_MAX:
        speed = app_len / (TARGET_MAX - 2 - END_SEC)
    elif app_len + END_SEC < TARGET_MIN:
        speed = app_len / (TARGET_MIN + 2 - END_SEC)
    if not 0.85 <= speed <= 1.3:
        log(f"[{lang}] 경고: 길이를 맞추려면 속도 {speed:.2f}배가 필요해 0.85~1.3배로 제한합니다.")
        speed = min(1.3, max(0.85, speed))
    out_len = app_len / speed
    total = out_len + END_SEC - 0.5
    tf = lambda u: shown_before(u) / speed  # noqa: E731

    build_ass(wdir / "captions.ass", lang, cap, events, tf, out_len, meta["dpr"], rec_w, rec_h)
    make_background(wdir / "bg.png")
    make_frame(wdir / "frame.png")
    make_endcard(wdir / "endcard.png", lang, cap)
    fonts = wdir / "fonts"
    fonts.mkdir(exist_ok=True)
    shutil.copy(caption_font_for(lang)[0], fonts / caption_font_for(lang)[0].name)

    n = len(segs)
    inputs = [x for sg in segs for x in ("-i", sg["file"])]
    inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{out_len:.3f}", "-i", "bg.png",
              "-loop", "1", "-framerate", str(FPS), "-t", f"{out_len:.3f}", "-i", "frame.png",
              "-loop", "1", "-framerate", str(FPS), "-t", f"{END_SEC:.3f}", "-i", "endcard.png"]
    if bgm:
        inputs += ["-stream_loop", "-1", "-i", str(bgm.resolve())]
        audio = (f"[{n + 3}:a]atrim=duration={total:.3f},volume=0.55,"
                 f"afade=t=in:d=0.6,afade=t=out:st={total - 2.5:.3f}:d=2.5[a]")
    else:
        inputs += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        audio = f"[{n + 3}:a]anull[a]"

    cuts = []
    for j, (i, lo, hi) in enumerate(pieces):
        a, b = (lo - segs[i]["t0"]) / 1000, (hi - segs[i]["t0"]) / 1000
        cuts.append(f"[{i}:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS,"
                    f"fps={FPS},scale={rec_w}:{rec_h},setsar=1[p{j}]")
    joined = "".join(f"[p{j}]" for j in range(len(pieces)))
    graph = ";".join([
        *cuts,
        f"{joined}concat=n={len(pieces)}:v=1:a=0,setpts=PTS/{speed:.5f},"
        f"fps={FPS},scale={PHONE_W}:{PHONE_H}:flags=lanczos[app]",
        f"[{n}:v]format=rgba[bg]",
        f"[bg][app]overlay={PHONE_X}:{PHONE_Y}:shortest=1[v1]",
        f"[v1][{n + 1}:v]overlay=0:0:shortest=1,ass=captions.ass:fontsdir=fonts,"
        f"fps={FPS},format=yuv420p,settb=AVTB[main]",
        f"[{n + 2}:v]fps={FPS},format=yuv420p,settb=AVTB[end]",
        f"[main][end]xfade=transition=fade:duration=0.5:offset={out_len - 0.5:.3f}[v]",
        audio,
    ])
    cmd = [tools["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error", *inputs,
           "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high",
           "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-b:a", "192k",
           "-t", f"{total:.3f}", "-movflags", "+faststart", str(out.resolve())]
    r = subprocess.run(cmd, cwd=wdir, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        sys.exit(f"[중단] [{lang}] 영상 합성 실패:\n{r.stderr[-2000:]}")
    log(f"[{lang}] 완성: {out.name} ({total:.1f}초" + (f", 속도 {speed:.2f}배" if speed != 1 else "") + ")")
    return total


# ---------------------------------------------------------------- 업로드 계획
def write_plan(outdir: Path, made: dict[str, float]) -> None:
    meta = json.loads((HERE / "youtube_meta.json").read_text(encoding="utf-8"))
    names = {"ko": "한국어", "en": "영어", "ja": "일본어", "es": "스페인어", "fr": "프랑스어",
             "de": "독일어", "pt": "포르투갈어(브라질)", "vi": "베트남어"}
    md = ["# 로또대장 쇼츠 업로드 계획", "",
          "- YouTube Studio → 만들기 → 동영상 업로드 → 파일 선택",
          "- 1일차 4개는 바로 공개, 2일차 4개는 업로드할 때 **예약** 으로 다음 날 같은 시각을 지정하면 하루에 끝낼 수 있습니다.",
          "- 공개 대상: **아니요, 아동용이 아닙니다** · 변경/합성 콘텐츠: **아니요** (실제 앱 화면 녹화)",
          "- 동영상 언어와 제목·설명 언어를 해당 언어로 지정하세요.", ""]
    for day in (1, 2):
        md += [f"## {day}일차", ""]
        for lang in ALL_LANGS:
            m = meta.get(lang)
            if not m or m["day"] != day or lang not in made:
                continue
            body = m["body"].replace("{play}", meta["play_url"])
            md += [f"### {names[lang]} — `lottoleader_shorts_{lang}.mp4` ({made[lang]:.0f}초)", "",
                   "**제목**", "```", m["title"], "```", "**설명**", "```", body, "", " ".join(m["tags"]), "```", ""]
    (outdir / "업로드_계획.md").write_text("\n".join(md), encoding="utf-8")


# ---------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description="로또대장 홍보 쇼츠 자동 제작")
    ap.add_argument("--langs", default=",".join(ALL_LANGS), help="쉼표로 구분 (기본: 8개 전부)")
    ap.add_argument("--avd", default="Pixel_8", help="사용할 에뮬레이터 이름")
    ap.add_argument("--bgm", type=Path, help="배경음악 파일 (선택)")
    ap.add_argument("--compose-only", action="store_true", help="녹화 없이 work 폴더의 녹화로 다시 합성")
    args = ap.parse_args()

    langs = [l.strip() for l in args.langs.split(",") if l.strip()]
    bad = [l for l in langs if l not in ALL_LANGS]
    if bad:
        sys.exit(f"[중단] 지원하지 않는 언어: {bad} (가능: {ALL_LANGS})")
    if args.bgm and not args.bgm.exists():
        sys.exit(f"[중단] 배경음악 파일이 없습니다: {args.bgm}")

    tools = find_tools()
    caps = json.loads((HERE / "captions.json").read_text(encoding="utf-8"))
    outdir = OUT_ROOT / date.today().isoformat()
    outdir.mkdir(parents=True, exist_ok=True)

    dev = Device(tools, args.avd)
    made: dict[str, float] = {}
    try:
        if not args.compose_only:
            dev.connect()
            dev.prepare_display()
        for lang in langs:
            wdir = WORK / lang
            if not args.compose_only:
                record_language(dev, lang, wdir)
            elif not any(wdir.glob("raw*.mp4")):
                log(f"[{lang}] 녹화가 없어 건너뜁니다.")
                continue
            made[lang] = compose(tools, lang, wdir, outdir / f"lottoleader_shorts_{lang}.mp4", caps[lang], args.bgm)
    finally:
        if not args.compose_only:
            dev.restore_display()
    if made:
        write_plan(outdir, made)
        log(f"\n완료: {outdir}")


if __name__ == "__main__":
    main()
