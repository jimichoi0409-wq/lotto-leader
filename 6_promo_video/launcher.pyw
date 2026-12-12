"""바탕화면 '로또리더 영상 만들기' 아이콘이 여는 관리 화면 (pythonw 로 실행 → 검은 창 없음).

- 오늘 차례인 그룹(A/B 번갈아)을 보여 주고, 버튼 하나로 4개 언어 쇼츠를 만듭니다.
- 만든 뒤 유튜브에 바로 올리거나, 나중에 '유튜브에 올리기'로 올릴 수 있습니다.
- 유튜브 연결(처음 한 번): OAuth 클라이언트 가져오기 → 채널 로그인.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_shorts as ms  # noqa: E402
import schedule_task as st  # noqa: E402
import youtube_upload as yu  # noqa: E402

PY = Path(sys.executable).with_name("python.exe")
if not PY.exists():
    PY = Path(sys.executable)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PRIVACY = {"공개": "public", "일부 공개(링크)": "unlisted", "비공개": "private"}
YELLOW = "#FDE046"


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.proc: subprocess.Popen | None = None
        self.q: queue.Queue[str] = queue.Queue()
        root.title("로또리더 영상 만들기")
        root.geometry("780x780")
        root.minsize(680, 600)
        try:
            root.iconbitmap(str(HERE / "assets" / "lottoleader.ico"))
        except tk.TclError:
            pass
        font = ("맑은 고딕", 10)
        root.option_add("*Font", font)

        head = tk.Frame(root, bg=YELLOW)
        head.pack(fill="x")
        tk.Label(head, text="로또대장 홍보 쇼츠 만들기", bg=YELLOW, font=("맑은 고딕", 15, "bold")).pack(
            side="left", padx=14, pady=10)

        # ---- 그룹
        box = ttk.LabelFrame(root, text=" 오늘 만들 영상 ")
        box.pack(fill="x", padx=12, pady=(10, 4))
        self.group = tk.StringVar(value="auto")
        self.auto_label = tk.StringVar()
        ttk.Radiobutton(box, textvariable=self.auto_label, value="auto", variable=self.group).grid(
            row=0, column=0, columnspan=3, sticky="w", padx=8, pady=3)
        for i, (g, langs) in enumerate(ms.CONFIG["groups"].items()):
            names = "·".join(ms.LANG_KO[l] for l in langs)
            ttk.Radiobutton(box, text=f"{g}그룹 ({names})", value=g, variable=self.group).grid(
                row=1 + i, column=0, columnspan=3, sticky="w", padx=8, pady=1)
        self.history = tk.StringVar()
        ttk.Label(box, textvariable=self.history, foreground="#555").grid(
            row=9, column=0, columnspan=3, sticky="w", padx=8, pady=(4, 6))

        # ---- 유튜브 옵션
        opt = ttk.Frame(root)
        opt.pack(fill="x", padx=12, pady=2)
        self.upload_after = tk.BooleanVar(value=False)
        self.upload_chk = ttk.Checkbutton(opt, text="만든 뒤 유튜브에 바로 올리기", variable=self.upload_after)
        self.upload_chk.pack(side="left")
        ttk.Label(opt, text="   공개 설정").pack(side="left")
        self.privacy = tk.StringVar(value=next(k for k, v in PRIVACY.items()
                                               if v == yu.YT.get("privacy", "public")))
        ttk.Combobox(opt, textvariable=self.privacy, values=list(PRIVACY), width=14, state="readonly").pack(
            side="left", padx=6)

        # ---- 버튼
        btns = ttk.Frame(root)
        btns.pack(fill="x", padx=12, pady=8)
        self.run_btn = ttk.Button(btns, text="▶ 영상 만들기", command=self.make)
        self.run_btn.pack(side="left")
        self.up_btn = ttk.Button(btns, text="⬆ 유튜브에 올리기 (가장 최근 폴더)", command=self.upload)
        self.up_btn.pack(side="left", padx=6)
        ttk.Button(btns, text="📂 영상 폴더 열기", command=self.open_folder).pack(side="left", padx=6)
        self.stop_btn = ttk.Button(btns, text="■ 멈추기", command=self.stop, state="disabled")
        self.stop_btn.pack(side="right")

        # ---- 유튜브 연결
        yb = ttk.LabelFrame(root, text=" 유튜브 연결 (처음 한 번) ")
        yb.pack(fill="x", padx=12, pady=4)
        self.yt_state = tk.StringVar()
        ttk.Label(yb, textvariable=self.yt_state).pack(anchor="w", padx=8, pady=(4, 2))
        row = ttk.Frame(yb)
        row.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Button(row, text="설교 프로그램의 OAuth 같이 쓰기", command=self.import_sermon).pack(side="left")
        ttk.Button(row, text="OAuth 파일 가져오기…", command=self.import_file).pack(side="left", padx=6)
        ttk.Button(row, text="유튜브 채널 로그인", command=self.login).pack(side="left")

        # ---- 매일 자동 실행
        sb = ttk.LabelFrame(root, text=" 매일 자동 실행 ")
        sb.pack(fill="x", padx=12, pady=4)
        self.sched_state = tk.StringVar()
        ttk.Label(sb, textvariable=self.sched_state).pack(side="left", padx=8, pady=6)
        ttk.Button(sb, text="끄기", command=self.sched_off).pack(side="right", padx=6)
        ttk.Button(sb, text="켜기", command=self.sched_on).pack(side="right")
        self.sched_time = tk.StringVar(value="09:00")
        ttk.Combobox(sb, textvariable=self.sched_time, width=6, state="readonly",
                     values=[f"{h:02d}:00" for h in range(5, 24)]).pack(side="right", padx=6)
        ttk.Label(sb, text="시각").pack(side="right")

        # ---- 진행 기록
        self.text = tk.Text(root, height=18, wrap="word", bg="#1e1e1e", fg="#e8e8e8", insertbackground="white",
                            font=("Consolas", 10))
        self.text.pack(fill="both", expand=True, padx=12, pady=(6, 12))
        self.refresh()
        root.after(150, self.drain)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

    # ------------------------------------------------------------ 표시
    def refresh(self) -> None:
        g = ms.next_group()
        names = "·".join(ms.LANG_KO[l] for l in ms.CONFIG["groups"][g])
        self.auto_label.set(f"자동 — 오늘 차례: {g}그룹 ({names})")
        hist = ms.load_state().get("history", [])
        if hist:
            h = hist[-1]
            self.history.set(f"마지막으로 만든 영상: {h['date']} {h['group']}그룹 ({h.get('made_at', '')[11:16]})")
        else:
            self.history.set("아직 만든 영상이 없어요. 처음에는 A그룹부터 만듭니다.")
        try:
            s = yu.status()
            ch = s["channel"]
            if s["logged_in"] and ch:
                self.yt_state.set(f"✅ 연결된 채널: {ch['title']} {ch.get('handle') or ''}")
            elif s["client"]:
                self.yt_state.set("OAuth 클라이언트 있음 → '유튜브 채널 로그인'을 눌러 로또대장 채널로 로그인하세요.")
            else:
                self.yt_state.set("아직 연결 안 됨 — 채널을 만든 뒤 OAuth 클라이언트를 가져오고 로그인하세요 (사용법.md).")
            ready = bool(s["logged_in"] and ch)
        except Exception as e:  # noqa: BLE001
            self.yt_state.set(f"유튜브 상태를 확인하지 못했어요: {type(e).__name__}")
            ready = False
        try:
            nxt = st.status()
            self.sched_state.set(f"켜짐 — 다음 실행: {nxt} (차례인 그룹을 만들고, 유튜브가 연결돼 있으면 올림)"
                                 if nxt else "꺼짐 — 켜면 매일 그 시각에 차례인 그룹을 자동으로 만듭니다 (PC 가 켜져 있을 때)")
        except Exception:  # noqa: BLE001
            self.sched_state.set("예약 상태를 확인하지 못했어요")
        self.upload_chk.configure(state="normal" if ready else "disabled")
        self.up_btn.configure(state="normal" if ready and not self.proc else "disabled")
        if not ready:
            self.upload_after.set(False)

    def write(self, s: str) -> None:
        self.text.insert("end", s if s.endswith("\n") else s + "\n")
        self.text.see("end")

    def drain(self) -> None:
        try:
            while True:
                self.write(self.q.get_nowait())
        except queue.Empty:
            pass
        self.root.after(150, self.drain)

    # ------------------------------------------------------------ 실행
    def run(self, args: list[str], title: str) -> None:
        if self.proc:
            messagebox.showinfo("진행 중", "이미 작업이 진행 중이에요.")
            return
        self.write(f"\n▶ {title}")
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
        self.proc = subprocess.Popen([str(PY), "-X", "utf8", "-u", *args], cwd=str(HERE), env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        self.run_btn.configure(state="disabled")
        self.up_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")

        def pump() -> None:
            assert self.proc and self.proc.stdout
            for line in self.proc.stdout:
                self.q.put(line.rstrip("\n"))
            rc = self.proc.wait()
            self.q.put("✔ 끝났어요." if rc == 0 else f"✖ 끝났지만 문제가 있었어요 (코드 {rc}). 위 기록을 확인하세요.")
            self.proc = None
            self.root.after(0, self.done)

        threading.Thread(target=pump, daemon=True).start()

    def done(self) -> None:
        self.run_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.refresh()

    def make(self) -> None:
        g = self.group.get()
        args = ["make_shorts.py", "--group", g]
        if self.upload_after.get():
            args += ["--upload", "--privacy", PRIVACY[self.privacy.get()]]
        self.run(args, "영상 만들기 (4개 언어, 30~40분 걸려요. 그동안 에뮬레이터 화면은 건드리지 마세요)")

    def upload(self) -> None:
        self.run(["youtube_upload.py", "upload", "--privacy", PRIVACY[self.privacy.get()]], "유튜브에 올리기")

    def login(self) -> None:
        self.run(["youtube_upload.py", "login"], "유튜브 채널 로그인 (브라우저가 열립니다)")

    def import_sermon(self) -> None:
        if messagebox.askyesno("OAuth 같이 쓰기",
                               "'설교 원고 검토' 프로그램이 쓰는 구글 클라우드 OAuth 클라이언트를 복사해 같이 씁니다.\n"
                               "로그인은 따로 하므로 바이블리더 채널과 섞이지 않아요.\n"
                               "(같은 프로젝트라 하루 유튜브 업로드 한도를 나눠 씁니다)\n\n계속할까요?"):
            self.run(["youtube_upload.py", "import-sermon-client"], "설교 프로그램 OAuth 클라이언트 복사")

    def import_file(self) -> None:
        p = filedialog.askopenfilename(title="내려받은 OAuth 클라이언트 JSON", filetypes=[("JSON", "*.json")])
        if p:
            self.run(["youtube_upload.py", "import-client", p], "OAuth 클라이언트 가져오기")

    def sched_on(self) -> None:
        try:
            nxt = st.on(self.sched_time.get())
            self.write(f"매일 자동 실행을 켰어요. 다음 실행: {nxt}")
        except SystemExit as e:
            messagebox.showerror("매일 자동 실행", str(e))
        self.refresh()

    def sched_off(self) -> None:
        st.off()
        self.write("매일 자동 실행을 껐어요.")
        self.refresh()

    def open_folder(self) -> None:
        ms.OUT_ROOT.mkdir(parents=True, exist_ok=True)
        os.startfile(str(ms.OUT_ROOT))  # noqa: S606

    def stop(self) -> None:
        if self.proc and messagebox.askyesno("멈추기", "진행 중인 작업을 멈출까요? (만들던 영상은 저장되지 않아요)"):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True,
                           creationflags=NO_WINDOW)
            ms.LOCK_FILE.unlink(missing_ok=True)
            self.write("■ 멈췄어요.")

    def on_close(self) -> None:
        if self.proc and not messagebox.askyesno("닫기", "작업이 진행 중이에요. 멈추고 닫을까요?"):
            return
        if self.proc:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True,
                           creationflags=NO_WINDOW)
            ms.LOCK_FILE.unlink(missing_ok=True)
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()
