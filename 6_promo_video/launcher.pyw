"""바탕화면 '로또리더 영상 만들기' 아이콘이 여는 관리 화면 (pythonw 로 실행 → 검은 창 없음).

- 오늘 차례인 그룹(A/B 번갈아)을 보여 주고, 버튼 하나로 4개 언어 쇼츠를 만듭니다.
- 만든 뒤 유튜브에 바로 올리거나, 나중에 '유튜브에 올리기'로 올릴 수 있습니다.
- 유튜브 연결(처음 한 번): OAuth 클라이언트 가져오기 → 채널 로그인.
- 언어별 채널 설명·영상 제목·설명·해시태그를 편집하고, 채널 설명을 8개 언어로 채널에 반영합니다.
- 썸네일: 영상마다 앱 첫 화면(그 언어·복권)으로 자동으로 만들어 올릴 때 적용합니다.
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
        root.geometry("780x860")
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

        # ---- 언어별 설명
        db = ttk.LabelFrame(root, text=" 채널·영상 설명 (언어별) ")
        db.pack(fill="x", padx=12, pady=4)
        ttk.Label(db, text="8개 언어마다 채널 설명 · 영상 제목 · 영상 설명 · 해시태그를 따로 넣습니다.",
                  foreground="#555").pack(anchor="w", padx=8, pady=(4, 2))
        row = ttk.Frame(db)
        row.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Button(row, text="✏ 설명·해시태그 편집…", command=self.edit_texts).pack(side="left")
        self.ch_btn = ttk.Button(row, text="⬆ 채널 설명 올리기 (8개 언어)", command=self.push_channel)
        self.ch_btn.pack(side="left", padx=6)
        self.sync_btn = ttk.Button(row, text="↻ 올린 영상 다시 맞추기", command=self.sync_uploaded)
        self.sync_btn.pack(side="left")
        ttk.Label(db, text="'다시 맞추기': 이미 올린 영상마다 그 언어의 제목·설명·해시태그·언어 설정과 썸네일(앱 첫 화면)을 "
                           "다시 적용하고, 채널 설명도 다시 반영합니다.", foreground="#555", wraplength=740).pack(
            anchor="w", padx=8, pady=(0, 6))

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
        self.ch_btn.configure(state="normal" if ready and not self.proc else "disabled")
        self.sync_btn.configure(state="normal" if ready and not self.proc else "disabled")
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
        self.ch_btn.configure(state="disabled")
        self.sync_btn.configure(state="disabled")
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

    def push_channel(self) -> None:
        if messagebox.askyesno("채널 설명 올리기",
                               "channel_meta.json 의 언어별 채널 설명을 유튜브 채널에 반영합니다.\n"
                               "(지금 채널 설명은 이 내용으로 바뀝니다)\n\n계속할까요?"):
            self.run(["youtube_upload.py", "channel"], "채널 설명 올리기 (8개 언어)")

    def sync_uploaded(self) -> None:
        self.run(["youtube_upload.py", "sync"], "올린 영상 다시 맞추기 (제목·설명·해시태그·언어·썸네일 + 채널 설명)")

    def edit_texts(self) -> None:
        TextEditor(self.root, self.write)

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


class TextEditor:
    """언어별 채널 설명 · 영상 제목 3개 · 영상 설명 · 해시태그 편집 창."""

    def __init__(self, parent: tk.Tk, say):
        self.say = say
        self.meta_path, self.ch_path = HERE / "youtube_meta.json", HERE / "channel_meta.json"
        self.meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
        self.ch = json.loads(self.ch_path.read_text(encoding="utf-8"))
        self.langs = list(ms.LANG_KO)
        self.cur: str | None = None
        w = self.win = tk.Toplevel(parent)
        w.title("채널·영상 설명 편집 (언어별)")
        w.geometry("820x860")
        w.transient(parent)

        top = ttk.Frame(w)
        top.pack(fill="x", padx=12, pady=(10, 4))
        ttk.Label(top, text="언어").pack(side="left")
        self.lang = tk.StringVar()
        cb = ttk.Combobox(top, textvariable=self.lang, state="readonly", width=16,
                          values=[f"{ms.LANG_KO[l]} ({l})" for l in self.langs])
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self.show(self.langs[cb.current()]))
        ttk.Button(top, text="닫기", command=self.close).pack(side="right")
        ttk.Button(top, text="💾 저장", command=self.save).pack(side="right", padx=6)
        ttk.Button(top, text="영상 설명 미리보기", command=self.preview).pack(side="right")

        cf = ttk.LabelFrame(w, text=" 채널 ")
        cf.pack(fill="x", padx=12, pady=4)
        r = ttk.Frame(cf)
        r.pack(fill="x", padx=6, pady=(4, 0))
        ttk.Label(r, text="채널 이름 (번역 언어에서 보이는 이름)").pack(side="left")
        self.ch_title = tk.StringVar()
        self.ch_title_e = ttk.Entry(r, textvariable=self.ch_title, width=40)
        self.ch_title_e.pack(side="left", padx=6)
        self.ch_desc = tk.Text(cf, height=10, wrap="word")
        self.ch_desc.pack(fill="x", padx=6, pady=4)
        r = ttk.Frame(cf)
        r.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Label(r, text="채널 키워드 (모든 언어 공통)").pack(side="left")
        self.keywords = tk.StringVar(value=self.ch.get("keywords", ""))
        ttk.Entry(r, textvariable=self.keywords).pack(side="left", fill="x", expand=True, padx=6)

        vf = ttk.LabelFrame(w, text=" 영상 (이 언어로 만든 쇼츠) ")
        vf.pack(fill="both", expand=True, padx=12, pady=4)
        ttk.Label(vf, text="제목 3개 — 만들 때마다 돌아가며 씁니다 (100자 이하)", foreground="#555").pack(
            anchor="w", padx=6, pady=(4, 0))
        self.titles = [tk.StringVar() for _ in range(3)]
        for v in self.titles:
            ttk.Entry(vf, textvariable=v).pack(fill="x", padx=6, pady=1)
        ttk.Label(vf, text="설명 — {play} 는 Google Play 주소, {music} 는 배경음악 출처로 자동으로 바뀝니다. "
                           "해시태그는 설명 맨 끝에 자동으로 붙습니다.",
                  foreground="#555", wraplength=760).pack(anchor="w", padx=6, pady=(6, 0))
        self.body = tk.Text(vf, height=11, wrap="word")
        self.body.pack(fill="both", expand=True, padx=6, pady=4)
        r = ttk.Frame(vf)
        r.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Label(r, text="해시태그 (띄어쓰기로 구분)").pack(side="left")
        self.tags = tk.StringVar()
        ttk.Entry(r, textvariable=self.tags).pack(side="left", fill="x", expand=True, padx=6)

        cb.current(0)
        self.show(self.langs[0])
        w.protocol("WM_DELETE_WINDOW", self.close)

    def keep(self) -> None:
        """지금 보이는 언어의 입력값을 메모리에 반영."""
        l = self.cur
        if not l:
            return
        c = self.ch["languages"].setdefault(l, {})
        if l != self.ch.get("default_lang", "ko"):
            c["title"] = self.ch_title.get().strip()
        c["description"] = self.ch_desc.get("1.0", "end").rstrip()
        m = self.meta[l]
        m["titles"] = [v.get().strip() for v in self.titles if v.get().strip()] or m["titles"]
        m["body"] = self.body.get("1.0", "end").rstrip()
        tags = [t if t.startswith("#") else "#" + t for t in self.tags.get().split()]
        m["tags"] = tags
        self.ch["keywords"] = self.keywords.get().strip()

    def show(self, lang: str) -> None:
        self.keep()
        self.cur = lang
        c = self.ch["languages"].get(lang, {})
        default = lang == self.ch.get("default_lang", "ko")
        self.ch_title.set("(기본 언어 — 채널 이름은 유튜브 스튜디오에서 바꿉니다)" if default else c.get("title", ""))
        self.ch_title_e.configure(state="disabled" if default else "normal")
        self.ch_desc.delete("1.0", "end")
        self.ch_desc.insert("1.0", c.get("description", ""))
        m = self.meta[lang]
        for i, v in enumerate(self.titles):
            v.set(m["titles"][i] if i < len(m["titles"]) else "")
        self.body.delete("1.0", "end")
        self.body.insert("1.0", m["body"])
        self.tags.set(" ".join(m["tags"]))

    def problems(self) -> list[str]:
        out = []
        for l in self.langs:
            m, c = self.meta[l], self.ch["languages"].get(l, {})
            name = ms.LANG_KO[l]
            if any(len(t) > 100 for t in m["titles"]):
                out.append(f"{name}: 제목이 100자를 넘어요")
            if "<" in m["body"] + c.get("description", "") or ">" in m["body"] + c.get("description", ""):
                out.append(f"{name}: 유튜브는 설명에 < > 를 받지 않아요 (자동으로 ‹ › 로 바꿔 올립니다)")
            if len(c.get("description", "")) > 1000:
                out.append(f"{name}: 채널 설명이 1,000자를 넘어요 (유튜브 제한)")
            if len(m["tags"]) > 15:
                out.append(f"{name}: 해시태그가 15개를 넘으면 유튜브가 모든 해시태그를 무시해요")
        return out

    def save(self) -> bool:
        self.keep()
        bad = self.problems()
        if bad and any("넘" in b for b in bad):
            messagebox.showerror("저장 안 됨", "\n".join(bad), parent=self.win)
            return False
        self.meta_path.write_text(json.dumps(self.meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        self.ch_path.write_text(json.dumps(self.ch, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        self.say("설명·해시태그를 저장했어요. 영상 설명은 다음에 올리는 영상부터, 채널 설명은 '채널 설명 올리기'를 누르면 반영돼요.")
        if bad:
            messagebox.showinfo("저장했어요", "\n".join(bad), parent=self.win)
        return True

    def preview(self) -> None:
        self.keep()
        l = self.cur or "ko"
        m = self.meta[l]
        music = "\n" + self.meta["music_line"][l].format(title="(곡 이름)", artist="(아티스트)")
        body = m["body"].replace("{play}", self.meta["play_url"]).replace("{music}", music).rstrip()
        body += "\n\n" + " ".join(m["tags"])
        pv = tk.Toplevel(self.win)
        pv.title(f"영상 설명 미리보기 — {ms.LANG_KO[l]}")
        pv.geometry("620x560")
        t = tk.Text(pv, wrap="word")
        t.pack(fill="both", expand=True, padx=8, pady=8)
        t.insert("1.0", f"[제목 예] {m['titles'][0]}\n\n{body}")
        t.configure(state="disabled")

    def close(self) -> None:
        self.keep()
        saved_meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
        saved_ch = json.loads(self.ch_path.read_text(encoding="utf-8"))
        if (saved_meta != self.meta or saved_ch != self.ch) and messagebox.askyesno(
                "저장", "고친 내용을 저장할까요?", parent=self.win):
            if not self.save():
                return
        self.win.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()
