"""POC8-09 AC5 보완 — 윈도우 PC 에서도 서버와 OCI 수집본 받기가 돌게 하는 보충. 맥북 · OCI 에서는 아무것도 바꾸지 않는다.

파이썬 윈도우판에는 `fcntl` · `os.O_NOFOLLOW` · `os.O_NONBLOCK` · `os.killpg` 가 없다. 이것을 쓰는 파일 중
`ml_evidence/store.py` · `entry_timing/protocol.py` · `candidate_compare/flow.py` 는 마감한 연구의 기록에
코드 해시로 남아 있어 고치지 않는다. 그래서 파일마다 갈래를 넣지 않고 빠진 것만 여기서 채운다.

```text
fcntl         flock 만 있는 대역을 `sys.modules` 에 넣는다 = LockFile(파일 첫 바이트 · 기다리지 않음)
              다른 곳이 잡고 있으면 flock 처럼 BlockingIOError · 파일을 닫거나 프로세스가 끝나면 운영체제가 푼다
              그 밖의 오류는 `LockBroken` — `store.file_lock` 은 OSError 를 모두 '다른 곳이 쓰는 중'으로 읽기 때문(r7 F2)
              msvcrt.locking 은 접근 거부 · 장치 오류까지 경합과 같은 번호(EACCES)로 알려 쓰지 않는다
os.O_*        없는 표시를 0 으로 둔다(링크를 따라가지 않는 확인은 부르는 쪽이 `refuse_link` 로 따로 한다)
자식 실행     `app/windows_child.py` — 여기서는 받기 자식이 부모의 묶음에 들어가고(`join`), 잠금을 잡기 전에
              전송의 수명을 자기에게 묶게만 한다(`hold_transfers`)
settle        백신 · 색인이 방금 쓴 파일을 보는 동안 윈도우가 폴더 이름 바꾸기를 거절하면 잠깐 뒤 다시 한다
```
서버(`app/api.py`) · 받기 명령 · 별도 프로세스 입구는 다른 app 모듈보다 먼저 이 모듈을 불러온다.
"""

from __future__ import annotations

import ctypes
import errno
import os
import sys
import time
import types
from pathlib import Path
from typing import Any, Callable, Union

ON = sys.platform == "win32"
FLAGS = ("O_NOFOLLOW", "O_NONBLOCK")
SETTLE_S = (0.1, 0.3, 1.0, 2.0)
ERROR_LOCK_VIOLATION, ERROR_NOT_LOCKED = 33, 158


class LockBroken(RuntimeError):
    """잠금이 되는지조차 알 수 없음 — '다른 곳이 쓰는 중'이 아니다."""


def _flock(file: Any, op: int) -> None:
    """`fcntl.flock` 과 같은 약속 — 이 저장소가 쓰는 '기다리지 않는 잠금'과 '풀기'만 있다.

    flock 과 다른 것
      · 공유 잠금(LOCK_SH)도 혼자 쓰는 잠금이다 — 둘이 동시에 확인하면 하나는 '바쁨'으로 본다. 쓰는 곳은 맥북에서만
        돌리는 `forward_auto` 의 실행 중 확인뿐이다
      · 이미 잡은 손잡이로 또 잡으면 '바쁨'이다(이 저장소에는 그런 곳이 없다)
      · 잡힌 동안 다른 곳은 그 파일의 첫 바이트를 읽지도 못한다(잠금 파일은 비어 있고 아무도 읽지 않는다)
    """
    import msvcrt

    from app import windows_child

    fd = file if isinstance(file, int) else file.fileno()
    if not op & (FCNTL.LOCK_UN | FCNTL.LOCK_NB):
        raise NotImplementedError("윈도우에서는 기다리는 잠금을 쓰지 않음")
    try:
        handle = msvcrt.get_osfhandle(fd)
    except OSError as e:
        raise LockBroken(f"잠금 확인 실패({e})") from e
    k, unlock = windows_child.api(), op & FCNTL.LOCK_UN
    if (k.UnlockFile if unlock else k.LockFile)(handle, 0, 0, 1, 0):
        return
    error = ctypes.get_last_error()
    if unlock and error == ERROR_NOT_LOCKED:
        return  # 잡지 않은 잠금을 푸는 것은 flock 도 그냥 지나간다
    if not unlock and error == ERROR_LOCK_VIOLATION:
        raise BlockingIOError(errno.EWOULDBLOCK, "다른 곳이 잠금을 잡고 있음")
    raise LockBroken(f"잠금 확인 실패(윈도우 오류 {error})")


FCNTL = types.ModuleType("fcntl", "윈도우용 대역(app.windows_compat) — flock 만")
vars(FCNTL).update(LOCK_SH=1, LOCK_EX=2, LOCK_NB=4, LOCK_UN=8, flock=_flock)


def install() -> None:
    """빠진 것만 채운다 — 이미 있는 것은 그대로 둔다."""
    sys.modules.setdefault("fcntl", FCNTL)
    for name in FLAGS:
        if not hasattr(os, name):
            setattr(os, name, 0)


def refuse_link(path: Union[str, Path]) -> None:
    """O_NOFOLLOW 가 없는 곳에서 같은 거절을 한다 — 있는 곳(맥북 · OCI)은 여는 순간 운영체제가 거절한다."""
    if not os.O_NOFOLLOW and os.path.islink(path):
        raise OSError(errno.ELOOP, "링크는 열지 않음", str(path))


def settle(work: Callable[[], Any]) -> Any:
    """권한 오류면 잠깐 뒤 다시 한다(모두 다섯 번) — 다른 오류와 맥북 · OCI 는 처음 그대로 올린다."""
    for wait in SETTLE_S if ON else ():
        try:
            return work()
        except PermissionError:
            time.sleep(wait)
    return work()


def hold_transfers() -> None:
    """잠금을 잡기 전에 부른다 — 잠금을 쥔 프로세스가 어떻게 죽든 운영체제가 그 전송도 끝낸다(맥북 · OCI 는 그대로)."""
    if ON:
        windows_child.hold_transfers()


if ON:
    from app import windows_child

    install()
    windows_child.join()
