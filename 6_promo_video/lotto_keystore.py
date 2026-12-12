r"""로또대장 쇼츠용 비밀 보관함 (Windows DPAPI, 현재 Windows 사용자 전용).

유튜브 OAuth 클라이언트와 로그인 토큰을 이 폴더의 .keys\<이름>.dpapi 에 암호화해 둡니다.
같은 PC·같은 Windows 사용자만 풀 수 있고, 값은 화면·로그·평문 파일 어디에도 남기지 않습니다.
(.keys 폴더는 .gitignore 로 GitHub 에 올라가지 않습니다)

'설교 원고 검토' 프로그램의 keystore.py 와 같은 방식(DPAPI, UTF-16LE, 16진수 문자열)이라
그 프로그램 보관함의 파일도 읽을 수 있습니다 (read_file).
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
from pathlib import Path

STORE = Path(__file__).resolve().parent / ".keys"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _crypt(fn, data: bytes) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    inp = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    if not fn(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError(f"DPAPI 오류 (코드 {ctypes.GetLastError()})")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def _path(name: str) -> Path:
    return STORE / f"{name}.dpapi"


def has(name: str) -> bool:
    return _path(name).exists()


def put(name: str, value: str) -> None:
    value = value.strip()
    if not value:
        raise ValueError(f"{name}: 빈 값은 저장하지 않아요")
    STORE.mkdir(parents=True, exist_ok=True)
    blob = _crypt(ctypes.windll.crypt32.CryptProtectData, value.encode("utf-16-le"))
    _path(name).write_text(blob.hex(), encoding="ascii")


def read_file(p: Path) -> str | None:
    if not p.exists():
        return None
    raw = bytes.fromhex(p.read_text(encoding="ascii").strip())
    return _crypt(ctypes.windll.crypt32.CryptUnprotectData, raw).decode("utf-16-le").strip()


def get(name: str) -> str | None:
    return read_file(_path(name))


def delete(name: str) -> None:
    _path(name).unlink(missing_ok=True)
