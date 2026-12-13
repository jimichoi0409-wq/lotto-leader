"""로또대장 쇼츠 유튜브 자동 업로드 ('설교 원고 검토' 프로그램의 youtube_publish.py 방식을 따름).

하는 일:
  - 바탕화면\\로또리더영상\\<날짜>_<그룹>그룹\\ 의 영상들을 언어별 제목·설명·해시태그와 함께 YouTube Data API v3 로 올립니다.
  - 올린 기록은 그 폴더의 uploads.json 에 언어마다 바로 남겨, 다시 실행해도 같은 언어를 두 번 올리지 않습니다.
  - 올린 직후 실제 공개 상태를 다시 확인합니다. 감사(audit)를 받지 않은 Google Cloud 프로젝트에서 올린 영상은
    유튜브가 '비공개'로 잠글 수 있어서, 그런 영상은 🔒 로 알려 줍니다 (유튜브 스튜디오에서 공개로 바꾸거나 감사 신청).
  - 하루 업로드 한도에 걸리면 멈추고, 다음에 다시 실행하면 남은 언어만 올립니다.
  - 로그인한 채널을 기억해 두고, 올리기 전에 같은 채널인지 확인합니다 (다른 채널로 잘못 올리는 것 방지).

키·토큰: OAuth 클라이언트(LOTTO_OAUTH_CLIENT)와 로그인 토큰(LOTTO_YT_TOKEN)은 lotto_keystore(DPAPI)에만 둡니다.
화면·로그에 값을 출력하지 않습니다.

  python youtube_upload.py status                       # 설정 상태 (값은 보여 주지 않음)
  python youtube_upload.py import-client <client_secret.json>   # 새로 만든 OAuth 클라이언트 가져오기
  python youtube_upload.py import-sermon-client         # '설교 원고 검토'의 OAuth 클라이언트를 같이 쓰기
  python youtube_upload.py login                        # 브라우저에서 로또대장 채널 계정으로 로그인
  python youtube_upload.py upload [폴더] [--privacy public] [--dry-run]   # 폴더 생략 시 가장 최근 폴더
  python youtube_upload.py channel [--dry-run]         # channel_meta.json 의 언어별 채널 설명을 채널에 반영
  python youtube_upload.py sync [폴더]                  # 이미 올린 영상의 제목·설명·해시태그·언어·썸네일을 다시 맞춤
                                                         (폴더 생략 시 올린 기록이 있는 모든 폴더) + 채널 설명

영상 제목·설명·해시태그는 올리는 순간의 youtube_meta.json 으로 다시 만듭니다
(관리 화면 '설명·해시태그 편집'에서 고친 내용이 이미 만든 영상에도 적용됨).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lotto_keystore as keystore  # noqa: E402

CONFIG = json.loads((HERE / "promo_config.json").read_text(encoding="utf-8"))
YT = CONFIG.get("youtube", {})
# youtube.upload: 영상 올리기, youtube: 채널 설명(언어별 번역) 바꾸기·채널 확인
SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube"]
CLIENT_KEY, TOKEN_KEY = "LOTTO_OAUTH_CLIENT", "LOTTO_YT_TOKEN"
CHANNEL_FILE = keystore.STORE / "channel.json"
YT_LANG = {"ko": "ko", "en": "en", "ja": "ja", "es": "es", "fr": "fr", "de": "de", "pt": "pt-BR", "vi": "vi"}


def log(msg: str) -> None:
    print(msg, flush=True)


class QuotaExceeded(Exception):
    pass


# ---------------------------------------------------------------- 설정·로그인
def import_client(path: str) -> str:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    kind = next(iter(d))
    if kind != "installed":
        raise SystemExit(f"'데스크톱 앱' 종류의 OAuth 클라이언트가 필요해요 (지금 파일: {kind})")
    keystore.put(CLIENT_KEY, json.dumps(d))
    return d[kind].get("project_id", "")


def import_sermon_client() -> str:
    """'설교 원고 검토' 보관함의 OAuth 클라이언트를 복사합니다 (같은 PC·같은 Windows 사용자만 가능)."""
    src = Path(YT.get("sermon_client_file", "")).expanduser()
    raw = keystore.read_file(src)
    if not raw:
        raise SystemExit(f"설교 프로그램의 OAuth 클라이언트를 찾지 못했어요: {src}")
    d = json.loads(raw)
    keystore.put(CLIENT_KEY, json.dumps(d))
    return next(iter(d.values())).get("project_id", "")


def _client_config() -> dict | None:
    v = keystore.get(CLIENT_KEY)
    return json.loads(v) if v else None


def _creds():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    raw = keystore.get(TOKEN_KEY)
    if not raw:
        return None
    info = json.loads(raw)
    c = Credentials.from_authorized_user_info(info, info.get("scopes") or SCOPES)
    if not set(SCOPES) <= set(c.scopes or []):
        raise SystemExit("채널 설명 기능이 추가돼 권한이 바뀌었어요. '유튜브 채널 로그인'을 한 번 더 눌러 주세요.")
    if not c.valid and c.refresh_token:
        try:
            c.refresh(Request())
        except Exception as e:  # noqa: BLE001
            raise SystemExit("유튜브 로그인이 만료됐어요. '유튜브 채널 로그인'을 다시 눌러 주세요. "
                             f"({type(e).__name__})") from None
        keystore.put(TOKEN_KEY, c.to_json())
    return c


def _yt():
    from googleapiclient.discovery import build
    c = _creds()
    if not c:
        raise SystemExit("유튜브 채널 로그인이 필요해요 (python youtube_upload.py login)")
    return build("youtube", "v3", credentials=c, cache_discovery=False)


def my_channel(yt=None) -> dict | None:
    yt = yt or _yt()
    items = yt.channels().list(part="snippet", mine=True).execute().get("items", [])
    if not items:
        return None
    sn = items[0]["snippet"]
    return {"id": items[0]["id"], "title": sn["title"], "handle": sn.get("customUrl", "")}


def saved_channel() -> dict | None:
    if CHANNEL_FILE.exists():
        return json.loads(CHANNEL_FILE.read_text(encoding="utf-8"))
    return None


def login(open_browser: bool = True) -> str:
    from google_auth_oauthlib.flow import InstalledAppFlow
    cfg = _client_config()
    if not cfg:
        raise SystemExit("OAuth 클라이언트를 먼저 가져와 주세요 (사용법.md '유튜브 연결' 참고)")
    flow = InstalledAppFlow.from_client_config(cfg, SCOPES)
    log("브라우저가 열리면 로또대장 유튜브 채널의 구글 계정으로 로그인하고, 채널을 고르라고 하면 로또대장 채널을 고르세요.")
    c = flow.run_local_server(host="127.0.0.1", port=0, open_browser=open_browser, prompt="select_account consent",
                              authorization_prompt_message="" if open_browser else "LOGIN_URL {url}", success_message="로그인됐어요. 이 창을 닫아도 돼요.")
    keystore.put(TOKEN_KEY, c.to_json())
    ch = my_channel()
    if not ch:
        raise SystemExit("이 계정에 유튜브 채널이 없어요. 채널을 만든 뒤 다시 로그인해 주세요.")
    CHANNEL_FILE.parent.mkdir(parents=True, exist_ok=True)
    CHANNEL_FILE.write_text(json.dumps(ch, ensure_ascii=False), encoding="utf-8")
    return f"{ch['title']} ({ch['handle'] or '핸들 없음'})"


def status() -> dict:
    cfg = None
    try:
        cfg = _client_config()
    except Exception:  # noqa: BLE001
        pass
    ch = saved_channel()
    return {"client": bool(cfg), "client_project": next(iter(cfg.values())).get("project_id") if cfg else None,
            "logged_in": keystore.has(TOKEN_KEY), "channel": ch}


# ---------------------------------------------------------------- 올리기
def _clean(s: str) -> str:
    return s.replace("<", "‹").replace(">", "›").strip()   # 유튜브는 제목·설명에 < > 를 받지 않는다


def video_body(lang: str, yt_text: dict, privacy: str) -> dict:
    tags, total = [], 0
    for t in yt_text.get("tags", []):
        if total + len(t) + 2 > 450:
            break
        tags.append(t)
        total += len(t) + 2
    return {
        "snippet": {"title": _clean(yt_text["title"])[:100], "description": _clean(yt_text["description"])[:4900],
                    "tags": tags, "categoryId": str(YT.get("category_id", "28")),
                    # 영상 글자 언어와 음성 언어를 영상 언어로 지정 (안 하면 유튜브가 배경음악만 듣고 엉뚱한 언어로 추측)
                    "defaultLanguage": YT_LANG.get(lang, lang), "defaultAudioLanguage": YT_LANG.get(lang, lang)},
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False, "embeddable": True,
                   "containsSyntheticMedia": False},
    }


def upload_one(yt, path: Path, body: dict, progress=lambda p: None) -> dict:
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    media = MediaFileUpload(str(path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp, tries, last = None, 0, -1
    while resp is None:
        try:
            st, resp = req.next_chunk()
            if st and int(st.progress() * 100) // 25 != last:
                last = int(st.progress() * 100) // 25
                progress(int(st.progress() * 100))
        except HttpError as e:
            reason = str(e)
            if "quotaExceeded" in reason or "uploadLimitExceeded" in reason:
                raise QuotaExceeded(reason[:200]) from e
            if e.resp.status in (500, 502, 503, 504) and tries < 5:
                tries += 1
                time.sleep(2 ** tries)
                continue
            raise
    vid = resp["id"]
    time.sleep(3)
    info = yt.videos().list(part="status", id=vid).execute().get("items", [{}])[0].get("status", {})
    want = body["status"]["privacyStatus"]
    actual = info.get("privacyStatus")
    return {"videoId": vid, "privacy": actual, "locked": want in ("public", "unlisted") and actual == "private",
            "at": datetime.now().isoformat(timespec="seconds"), "title": body["snippet"]["title"]}


def fresh_text(lang: str, info: dict, v: dict) -> dict:
    """지금의 youtube_meta.json 으로 제목·설명·해시태그를 다시 만듭니다 (실패하면 만들 때 저장한 문구)."""
    try:
        from make_shorts import youtube_text
        return youtube_text(lang, info["date"], v.get("bgm"))
    except Exception:  # noqa: BLE001
        return v["youtube"]


# ---------------------------------------------------------------- 채널 설명
def channel_meta() -> dict:
    return json.loads((HERE / "channel_meta.json").read_text(encoding="utf-8"))


def channel_body(cur: dict, meta: dict) -> dict:
    """현재 채널 정보(cur)에 언어별 설명을 얹은 channels.update 요청 본문."""
    default = meta.get("default_lang", "ko")
    langs = meta["languages"]
    ch = dict((cur.get("brandingSettings") or {}).get("channel") or {})
    ch["description"] = _clean(langs[default]["description"])[:1000]
    if meta.get("keywords"):
        ch["keywords"] = meta["keywords"][:500]
    ch["defaultLanguage"] = YT_LANG.get(default, default)
    title = cur.get("snippet", {}).get("title", "")
    loc = {}
    for l, v in langs.items():
        code = YT_LANG.get(l, l)
        loc[code] = {"title": (v.get("title") or title)[:100] if l != default else title,
                     "description": _clean(v["description"])[:1000]}
    return {"id": cur["id"], "brandingSettings": {"channel": ch}, "localizations": loc}


def update_channel(dry_run: bool = False) -> None:
    meta = channel_meta()
    if dry_run:
        fake = {"id": "(채널 ID)", "snippet": {"title": "(지금 채널 이름)"}, "brandingSettings": {"channel": {}}}
        log(json.dumps(channel_body(fake, meta), ensure_ascii=False, indent=1))
        return
    yt = _yt()
    items = yt.channels().list(part="snippet,brandingSettings,localizations", mine=True).execute().get("items", [])
    if not items:
        raise SystemExit("로그인한 계정에 유튜브 채널이 없어요.")
    cur, saved = items[0], saved_channel()
    if saved and saved["id"] != cur["id"]:
        raise SystemExit(f"로그인한 채널({cur['snippet']['title']})이 연결한 채널({saved['title']})과 달라요. 바꾸지 않았어요.")
    body = channel_body(cur, meta)
    # 유튜브는 brandingSettings 를 다른 part 와 함께 바꾸지 못해서 두 번에 나눠 보냅니다 (기본 언어 먼저).
    yt.channels().update(part="brandingSettings",
                         body={"id": body["id"], "brandingSettings": body["brandingSettings"]}).execute()
    yt.channels().update(part="localizations",
                         body={"id": body["id"], "localizations": body["localizations"]}).execute()
    names = ", ".join(sorted(body["localizations"]))
    log(f"채널 설명을 바꿨어요: {cur['snippet']['title']} — 기본 {meta.get('default_lang', 'ko')}, 언어별 번역 {names}")
    log("유튜브에 반영되기까지 몇 분 걸릴 수 있어요.")


def set_thumbnail(yt, video_id: str, path: Path) -> str:
    """썸네일 적용. 돌려주는 값: 'ok' / 'unverified'(채널 전화 인증 필요) / 'error:...'"""
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    try:
        yt.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(path), mimetype="image/jpeg")).execute()
        return "ok"
    except HttpError as e:
        msg = str(e)
        if e.resp.status == 403 and ("forbidden" in msg.lower() or "permission" in msg.lower()):
            return "unverified"
        return "error:" + msg[-160:]


THUMB_HELP = ("맞춤 썸네일은 전화번호 인증을 마친 채널만 쓸 수 있어요. https://www.youtube.com/verify 에서 인증한 뒤 "
              "관리 화면 '올린 영상 다시 맞추기'를 누르면 썸네일이 적용돼요.")


def sync_folder(yt, folder: Path) -> None:
    """이미 올린 영상의 제목·설명·해시태그·언어를 지금의 youtube_meta.json 으로 다시 맞추고, 썸네일을 적용합니다."""
    up_path = folder / "uploads.json"
    if not up_path.exists():
        return
    info = json.loads((folder / "영상정보.json").read_text(encoding="utf-8"))
    ups = json.loads(up_path.read_text(encoding="utf-8"))
    log(f"=== 다시 맞추기: {folder.name} ===")
    for lang, u in ups.items():
        if lang.startswith("_") or not (u or {}).get("videoId") or lang not in info["videos"]:
            continue
        v, vid = info["videos"][lang], u["videoId"]
        body = video_body(lang, fresh_text(lang, info, v), u.get("privacy") or "public")
        items = yt.videos().list(part="snippet", id=vid).execute().get("items", [])
        if not items:
            log(f"[{lang}] 유튜브에서 영상을 찾지 못했어요 (지워졌을 수 있음): {vid}")
            continue
        snip = items[0]["snippet"]
        new = {**{k: snip[k] for k in ("title", "description", "categoryId") if k in snip}, **body["snippet"]}
        yt.videos().update(part="snippet", body={"id": vid, "snippet": new}).execute()
        u["title"] = new["title"]
        msg = f"[{lang}] 제목·설명·해시태그·언어({new['defaultLanguage']}) 적용"
        th = folder / (v.get("thumbnail") or f"lottoleader_{lang}_썸네일.jpg")
        if th.exists():
            r = set_thumbnail(yt, vid, th)
            u["thumbnail"] = r
            msg += {"ok": ", 썸네일 적용"}.get(r, ", 썸네일 못 함(채널 인증 필요)" if r == "unverified" else f", 썸네일 오류 {r}")
        log(msg + f": https://youtube.com/shorts/{vid}")
        up_path.write_text(json.dumps(ups, ensure_ascii=False, indent=1), encoding="utf-8")
    if any((u or {}).get("thumbnail") == "unverified" for k, u in ups.items() if not k.startswith("_")):
        log(THUMB_HELP)


def sync_all(folder: Path | None = None) -> None:
    yt = _yt()
    ch, saved = my_channel(yt), saved_channel()
    if saved and ch and saved["id"] != ch["id"]:
        raise SystemExit(f"로그인한 채널({ch['title']})이 연결한 채널({saved['title']})과 달라요. 바꾸지 않았어요.")
    from make_shorts import OUT_ROOT
    folders = [folder] if folder else sorted(d for d in OUT_ROOT.glob("20??-??-??_*그룹") if (d / "uploads.json").exists())
    for f in folders:
        sync_folder(yt, f)
    update_channel()


def latest_folder() -> Path | None:
    sys.path.insert(0, str(HERE))
    from make_shorts import OUT_ROOT
    dirs = sorted([d for d in OUT_ROOT.glob("20??-??-??_*그룹") if (d / "영상정보.json").exists()])
    return dirs[-1] if dirs else None


def upload_folder(folder: Path | None, privacy: str | None = None, dry_run: bool = False) -> dict:
    folder = folder or latest_folder()
    if not folder or not (folder / "영상정보.json").exists():
        raise SystemExit("올릴 영상 폴더를 찾지 못했어요.")
    if not YT.get("enabled", True):
        log("유튜브 업로드가 설정에서 꺼져 있어요 (promo_config.json youtube.enabled).")
        return {}
    privacy = privacy or YT.get("privacy", "public")
    info = json.loads((folder / "영상정보.json").read_text(encoding="utf-8"))
    up_path = folder / "uploads.json"
    ups = json.loads(up_path.read_text(encoding="utf-8")) if up_path.exists() else {}
    log(f"=== 유튜브 업로드: {folder.name} (공개 설정: {privacy}) ===")

    todo = [(l, v) for l, v in info["videos"].items() if not (ups.get(l) or {}).get("videoId")]
    for l, v in todo:
        v["youtube"] = fresh_text(l, info, v)
    for l in info["videos"]:
        if (ups.get(l) or {}).get("videoId"):
            log(f"[{l}] 이미 올림: https://youtube.com/shorts/{ups[l]['videoId']}")
    if not todo:
        log("새로 올릴 영상이 없어요.")
        return ups
    if dry_run:
        for l, v in todo:
            log(f"\n[{l}] {v['file']}\n" + json.dumps(video_body(l, v["youtube"], privacy), ensure_ascii=False, indent=1))
        return ups

    yt = _yt()
    ch, saved = my_channel(yt), saved_channel()
    if not ch:
        raise SystemExit("로그인한 계정에 유튜브 채널이 없어요.")
    if saved and saved["id"] != ch["id"]:
        raise SystemExit(f"로그인한 채널({ch['title']})이 처음 연결한 채널({saved['title']})과 달라요. "
                         "올리지 않았어요. 다시 로그인해 주세요.")
    log(f"채널: {ch['title']}")
    for lang, v in todo:
        path = folder / v["file"]
        if not path.exists():
            log(f"[{lang}] 영상 파일이 없어 건너뜀: {path.name}")
            continue
        log(f"[{lang}] 올리는 중: {v['youtube']['title']}")
        try:
            res = upload_one(yt, path, video_body(lang, v["youtube"], privacy),
                             progress=lambda p, l=lang: log(f"[{l}] {p}%"))
        except QuotaExceeded:
            ups.setdefault("_quota", []).append(datetime.now().isoformat(timespec="minutes"))
            up_path.write_text(json.dumps(ups, ensure_ascii=False, indent=1), encoding="utf-8")
            log("유튜브 하루 업로드 한도에 걸렸어요. 내일 다시 '유튜브에 올리기'를 누르면 남은 언어만 올려요.")
            break
        th = folder / (v.get("thumbnail") or f"lottoleader_{lang}_썸네일.jpg")
        if th.exists():
            res["thumbnail"] = set_thumbnail(yt, res["videoId"], th)
            if res["thumbnail"] != "ok":
                log(f"[{lang}] 썸네일은 적용하지 못했어요 ({res['thumbnail']}).")
        ups[lang] = res
        up_path.write_text(json.dumps(ups, ensure_ascii=False, indent=1), encoding="utf-8")
        mark = " 🔒 비공개로 잠김(아래 안내 참고)" if res["locked"] else ""
        log(f"[{lang}] 완료: https://youtube.com/shorts/{res['videoId']} ({res['privacy']}){mark}")
    if any((u or {}).get("thumbnail") == "unverified" for k, u in ups.items() if not k.startswith("_")):
        log(THUMB_HELP)
    if any((u or {}).get("locked") for k, u in ups.items() if not k.startswith("_")):
        log("\n🔒 일부 영상이 '비공개'로 잠겼어요. 감사(audit)를 받지 않은 Google Cloud 프로젝트에서 API 로 올리면 "
            "유튜브가 이렇게 잠급니다. 유튜브 스튜디오에서 공개로 바꾸거나, "
            "https://support.google.com/youtube/contact/yt_api_form 에서 감사를 신청하세요.")
    return ups


def main() -> None:
    ap = argparse.ArgumentParser(description="로또대장 쇼츠 유튜브 업로드")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("import-client")
    p.add_argument("path")
    sub.add_parser("import-sermon-client")
    p = sub.add_parser("login")
    p.add_argument("--no-browser", action="store_true", help="브라우저를 열지 않고 로그인 주소만 표시")
    sub.add_parser("logout")
    p = sub.add_parser("upload")
    p.add_argument("folder", nargs="?")
    p.add_argument("--privacy", default="")
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("sync")
    p.add_argument("folder", nargs="?")
    p = sub.add_parser("channel")
    p.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.cmd == "status":
        s = status()
        log(f"OAuth 클라이언트: {'있음 (프로젝트 ' + str(s['client_project']) + ')' if s['client'] else '없음'}")
        ch = s["channel"]
        log(f"채널 로그인: {'됨 - ' + ch['title'] if s['logged_in'] and ch else '안 됨'}")
    elif a.cmd == "import-client":
        log(f"가져왔어요 (프로젝트: {import_client(a.path)}). 내려받은 원본 파일은 지워도 됩니다.")
    elif a.cmd == "import-sermon-client":
        log(f"설교 프로그램의 OAuth 클라이언트를 같이 쓰도록 복사했어요 (프로젝트: {import_sermon_client()}).")
    elif a.cmd == "login":
        log(f"로그인 완료: {login(not a.no_browser)}")
    elif a.cmd == "logout":
        keystore.delete(TOKEN_KEY)
        CHANNEL_FILE.unlink(missing_ok=True)
        log("로그아웃했어요 (이 PC 에 저장된 로그인 정보 삭제).")
    elif a.cmd == "upload":
        upload_folder(Path(a.folder) if a.folder else None, a.privacy or None, a.dry_run)
    elif a.cmd == "sync":
        sync_all(Path(a.folder) if a.folder else None)
    elif a.cmd == "channel":
        update_channel(a.dry_run)


if __name__ == "__main__":
    main()
