"""윈도우판 자식 실행 — 맥북의 프로세스 그룹 자리에 윈도우 '작업 개체'(job object)를 쓴다(POC8-09 r7 F1).

약속(POC6-17 판정 §2-4 — 시간 초과 때 하위 전송까지 끝내고 거둔다). '잠금이 풀린 뒤 쓰지 않는다'(§2-3)의 근거는 여기가 아니라
`ml_evidence/transfer.py` 다: 윈도우에서 임시 칸에 쓰는 것은 잠금을 쥔 프로세스 하나뿐이고 ssh 는 PC 파일을 쓰지 않는다(r9 F1)

```text
묶음     둘을 겹친다. 바깥 = 서버가 만들어 시간 초과 때 끝내고 세는 것 · 안쪽 = 잠금을 쥔 자식이 스스로 만드는 것
들어감   자식은 일(잠금 · 전송)을 시작하기 전에 스스로 묶음에 들어간다(`join`) · 못 들어가면 시작하지 않는다
         그 뒤에 띄운 ssh 도 같은 묶음이다(가상환경의 python.exe 는 진짜 파이썬을 또 띄우므로 밖에서 넣지 않는다)
끝냄     시간 초과 · 정상 종료 · 자식이 죽음 · 서버 중단 모두 묶음을 통째로 끝내고, 남은 수 0 을 세어 본 뒤 돌아온다
못 끝냄  끝내지 못했거나 세지 못했으면 `ChildError` — '시간 초과'로 돌려주지 않는다 · 잠금을 쥔 자식만 골라 죽이지도 않는다
수명     안쪽 묶음의 손잡이는 잠금을 쥔 자식만 쥐고 닫지 않는다 — 자식이 어떤 까닭으로 죽든 운영체제가 손잡이를 닫으며
         ssh 를 끝낸다(KILL_ON_JOB_CLOSE) · 정리 함수가 모두 실패해도 이전 ssh 가 남아 돌지 않는다(r8 F1)
서버 죽음  바깥 묶음도 같은 설정이라 운영체제가 모두 끝낸다(자식이 `join` 에서 연 손잡이를 못 닫은 때는 빼고 · 그때도 잠금은
         자식이 죽을 때까지 잡혀 있다)
```
맥북 · OCI 는 이 모듈을 쓰지 않는다(`forward_auto.runner.run_child` 그대로).
"""

from __future__ import annotations

import contextlib
import ctypes
import logging
import os
import subprocess
import tempfile
import time
import uuid
from ctypes import c_int, c_int64, c_size_t, c_uint32, c_uint64, c_void_p, c_wchar_p
from pathlib import Path
from typing import Any, Iterator, Optional

logger = logging.getLogger(__name__)

JOB_ENV = "KRX_WINDOWS_JOB"
KILL_WAIT_S = 10.0
OUTSIDE_WAIT_S = 2.0  # 묶음이 빈 뒤 python.exe 껍데기가 스스로 끝나기를 기다림
KILL_ON_CLOSE = 0x2000
ASSIGN = 0x0001
CLASS_ACCOUNTING, CLASS_LIMITS = 1, 9


class ChildError(RuntimeError):
    """자식 묶음을 만들지 · 들어가지 · 끝내지 못했다."""


class _Basic(ctypes.Structure):  # JOBOBJECT_BASIC_LIMIT_INFORMATION
    _fields_ = [
        ("PerProcessUserTimeLimit", c_int64),
        ("PerJobUserTimeLimit", c_int64),
        ("LimitFlags", c_uint32),
        ("MinimumWorkingSetSize", c_size_t),
        ("MaximumWorkingSetSize", c_size_t),
        ("ActiveProcessLimit", c_uint32),
        ("Affinity", c_size_t),
        ("PriorityClass", c_uint32),
        ("SchedulingClass", c_uint32),
    ]


class _Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
    _fields_ = [
        ("Basic", _Basic),
        ("IoInfo", c_uint64 * 6),
        ("ProcessMemoryLimit", c_size_t),
        ("JobMemoryLimit", c_size_t),
        ("PeakProcessMemoryUsed", c_size_t),
        ("PeakJobMemoryUsed", c_size_t),
    ]


class _Accounting(ctypes.Structure):  # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
    _fields_ = [
        ("Times", c_int64 * 4),
        ("TotalPageFaultCount", c_uint32),
        ("TotalProcesses", c_uint32),
        ("ActiveProcesses", c_uint32),
        ("TotalTerminatedProcesses", c_uint32),
    ]


_CALLS = {
    "CreateJobObjectW": (c_void_p, [c_void_p, c_wchar_p]),
    "OpenJobObjectW": (c_void_p, [c_uint32, c_int, c_wchar_p]),
    "SetInformationJobObject": (c_int, [c_void_p, c_int, c_void_p, c_uint32]),
    "QueryInformationJobObject": (
        c_int,
        [c_void_p, c_int, c_void_p, c_uint32, c_void_p],
    ),
    "AssignProcessToJobObject": (c_int, [c_void_p, c_void_p]),
    "TerminateJobObject": (c_int, [c_void_p, c_uint32]),
    "GetCurrentProcess": (c_void_p, []),
    "CloseHandle": (c_int, [c_void_p]),
    # 잠금(`windows_compat`) — 손잡이 · 자리(아래 · 위) · 길이(아래 · 위)
    "LockFile": (c_int, [c_void_p, c_uint32, c_uint32, c_uint32, c_uint32]),
    "UnlockFile": (c_int, [c_void_p, c_uint32, c_uint32, c_uint32, c_uint32]),
}


def api() -> Any:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, (res, args) in _CALLS.items():
        f = getattr(k, name)
        f.restype, f.argtypes = res, args
    return k


def _ok(value: Any, what: str) -> Any:
    if not value:
        raise ChildError(f"{what} 실패(윈도우 오류 {ctypes.get_last_error()})")
    return value


def _create(k: Any, name: Optional[str]) -> int:
    """마지막 손잡이가 닫히면 운영체제가 안의 것을 모두 끝내는 묶음."""
    job = _ok(k.CreateJobObjectW(None, name), "자식 묶음 만들기")
    info = _Limits()
    info.Basic.LimitFlags = KILL_ON_CLOSE
    size = ctypes.sizeof(info)
    try:
        _ok(
            k.SetInformationJobObject(job, CLASS_LIMITS, ctypes.byref(info), size),
            "자식 묶음 설정",
        )
    except ChildError:
        _close(k, job)
        raise
    return job


def _enter(k: Any, job: int) -> None:
    _ok(k.AssignProcessToJobObject(job, k.GetCurrentProcess()), "자식 묶음에 들어가기")


def _close(k: Any, job: int) -> None:
    # 못 닫아도 멈추지 않는다 — 남은 것이 있으면 잠금은 그 자식이 쥐고 있다
    if not k.CloseHandle(job):
        logger.error("자식 묶음 닫기 실패(윈도우 오류 %s)", ctypes.get_last_error())


def join() -> None:
    """부모가 만든 묶음에 이 프로세스를 넣는다 — `windows_compat` 이 불러올 때(일을 시작하기 전) 한 번."""
    name = os.environ.pop(JOB_ENV, None)
    if name is None:
        return
    k = api()
    job = _ok(k.OpenJobObjectW(ASSIGN, 0, name), "자식 묶음 열기")
    try:
        _enter(k, job)
    finally:
        _close(k, job)


_held: list[int] = []  # 이 프로세스의 안쪽 묶음 — 프로세스가 끝날 때까지 닫지 않는다


def hold_transfers() -> None:
    """앞으로 띄울 것(ssh)의 수명을 이 프로세스에 묶는다 — 잠금을 잡기 전에 · 실패하면 시작하지 않는다."""
    if _held:
        return
    k = api()
    job = _create(k, None)
    try:
        _enter(k, job)
    except ChildError:
        _close(k, job)
        raise
    _held.append(job)


@contextlib.contextmanager
def _job(name: str) -> Iterator[tuple[Any, int]]:
    k = api()
    job = _create(k, name)
    try:
        yield k, job
    finally:
        _close(k, job)


def _left(k: Any, job: int) -> int:
    info = _Accounting()
    size = ctypes.sizeof(info)
    _ok(
        k.QueryInformationJobObject(
            job, CLASS_ACCOUNTING, ctypes.byref(info), size, None
        ),
        "남은 자식 세기",
    )
    return info.ActiveProcesses


def _end(k: Any, job: int, p: subprocess.Popen) -> None:
    """묶음에 남은 것이 0 이고 직접 띄운 것도 끝났을 때만 돌아온다 — 아니면 ChildError.

    끝내기를 불렀다는 사실이 아니라 '남은 수 0'이 근거다. 스스로 다 끝난 묶음에는 끝내기를 부르지 않는다.
    """
    start, killed = time.monotonic(), False
    while True:
        done = p.poll() is not None
        if done and hasattr(p, "_handle"):
            p._handle.Close()  # 남은 수는 '끝난 것의 참조가 모두 풀린 뒤' 줄어든다(윈도우 문서) — 우리 손잡이도 참조
        try:
            left = _left(k, job)
        except ChildError:
            k.TerminateJobObject(job, 1)  # 셀 수 없어도 끝내기는 해 본다
            raise
        if done and not left:
            return
        spent = time.monotonic() - start
        if spent > KILL_WAIT_S:
            raise ChildError(f"자식이 끝나지 않음(남은 수 {left})")
        if left:  # 실패하면 기다리지 않는다 — 손잡이를 닫는 것이 두 번째 끝내기다
            _ok(k.TerminateJobObject(job, 1), "자식 묶음 끝내기")
        elif not killed and spent > OUTSIDE_WAIT_S:
            p.kill()  # 묶음에 들어간 적이 없는 것 = 아직 일을 시작하지 않음
            killed = True
        time.sleep(0.05)


def run_child(argv: list[str], *, cwd: Path, timeout_s: float, grace_s: float) -> Any:
    """자식의 끝만 기다린다(출력은 임시 파일). `grace_s` 는 맥북판과 부르는 모양을 맞춘 것 — 윈도우는 바로 끝낸다."""
    from app.forward_auto.runner import Child, parse_result

    name = f"krx_{uuid.uuid4().hex}"
    # 자식의 한글 출력이 윈도우 기본 글자(cp949)로 나오지 않게 — 부모는 UTF-8 로 읽는다
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", JOB_ENV: name}
    with (
        tempfile.TemporaryFile() as fo,
        tempfile.TemporaryFile() as fe,
        _job(name) as (k, job),
    ):
        p = subprocess.Popen(argv, cwd=str(cwd), env=env, stdout=fo, stderr=fe)
        timed_out = False
        try:
            p.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:  # 끝난 뒤 남은 손자 · 서버가 끊길 때도 같은 길
            _end(k, job, p)
        fo.seek(0)
        fe.seek(0)
        text = fo.read().decode("utf-8", "replace")
        etext = fe.read().decode("utf-8", "replace")
    return Child(
        p.returncode, parse_result(text), timed_out, text[-2000:], etext[-2000:]
    )
