"""시험용 가짜 윈도우 — 맥 · 리눅스 파이썬에서 '윈도우판에 없는 것'을 없앤다(PYTHONPATH 로 자식까지 이어짐).

없앰   fcntl · resource 불러오기 · os.O_NOFOLLOW · os.O_NONBLOCK · os.killpg · 폴더를 os.open 으로 열기
넣음   kernel32 LockFile · UnlockFile(실제 flock 위에서 같은 오류 번호로)
       app.windows_compat 이 보는 sys.platform = win32
       kernel32 작업 개체(묶음 하나 = 맥의 프로세스 그룹 하나 · 이름 → 그룹 번호는 $FAKE_JOBS 폴더의 파일)
       프로세스가 어떻게 죽든 운영체제가 손잡이를 닫음 = 파이프의 쓰는 쪽이 닫히면 감시 프로세스가 그룹을 끝냄
고장   FAKE_LOCK_ERROR=5 → 잠금 · 풀기가 그 윈도우 오류로 실패(FAKE_UNLOCK_ERROR = 풀기만)
       FAKE_JOB=이름,이름 → 그 함수가 실패(0) · 이름=noop → 성공이라 하고 아무것도 안 함
그대로 os.name · pathlib · subprocess(맥판) — 경로 글자 · 프로세스 만들기는 흉내 내지 못한다(실제 PC 에서 확인).
"""

import asyncio  # noqa: F401  # 표준 모듈은 진짜 맥판으로 먼저 불러 둔다
import ctypes
import errno
import fcntl as _real
import getpass  # noqa: F401
import importlib.abc
import importlib.machinery
import os
import shutil
import signal
import subprocess
import sys
import tempfile  # noqa: F401
import types

GONE = ("fcntl", "resource")
_open, _killpg = os.open, os.killpg


def _take(fd):
    try:
        _real.flock(fd, _real.LOCK_EX | _real.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _free(fd):
    """아무도(이 손잡이도) 잡고 있지 않은가 — 같은 파일을 따로 열어 잡아 본다."""
    if hasattr(_real, "F_GETPATH"):
        path = _real.fcntl(fd, _real.F_GETPATH, bytes(1024)).rstrip(b"\0")
    else:
        path = os.readlink(f"/proc/self/fd/{fd}")
    other = _open(path, os.O_RDONLY)
    try:
        return _take(other)
    finally:
        os.close(other)


_last = [5]  # GetLastError


def _lock_file(unlock, fd, *place):
    """flock 과 다른 두 가지도 그대로 — 잡지 않은 자리를 풀면 158, 잡은 손잡이로 또 잡으면 33."""
    assert place == (0, 0, 1, 0)  # 늘 첫 바이트
    broken = os.environ.get("FAKE_LOCK_ERROR") or (
        unlock and os.environ.get("FAKE_UNLOCK_ERROR")
    )
    if broken:
        _last[0] = int(broken)
        return 0
    free = _free(fd)
    if free is unlock or not _take(fd):
        _last[0] = 158 if unlock else 33
        return 0
    if unlock:
        _real.flock(fd, _real.LOCK_UN)
    return 1


def LockFile(*args):
    return _lock_file(False, *args)


def UnlockFile(*args):
    return _lock_file(True, *args)


def _get_osfhandle(fd):
    os.fstat(fd)  # 닫힌 번호면 EBADF
    return fd


msvcrt = types.ModuleType("msvcrt")
msvcrt.get_osfhandle = _get_osfhandle


# ── kernel32 작업 개체 ─────────────────────────────────────────────────────────

_JOBS = {}  # 손잡이 → [그룹 번호를 적는 파일, 파이프의 쓰는 쪽(닫으면 끝내는 묶음만)]
_WATCH = """
import os, sys
sys.stdin.buffer.read()  # 쓰는 쪽이 닫힐 때까지 — 스스로 닫거나, 프로세스가 죽어 운영체제가 닫거나
try: os.killpg(int(open(sys.argv[1]).read()), 9)
except OSError: pass
"""
_watchers = []


def _group(job):
    try:
        with open(_JOBS[job][0]) as fh:
            return int(fh.read())
    except FileNotFoundError:
        return None  # 아무도 들어오지 않음


def _signal(job, sig):
    try:
        if (g := _group(job)) is not None:
            _killpg(g, sig)
            return True
    except (ProcessLookupError, PermissionError):  # 없음 · 맥은 끝난 것만 남으면 EPERM
        pass
    return False


def _new(name):
    name = name or f"krx_own_{os.getpid()}"
    _JOBS[len(_JOBS) + 1] = [os.path.join(os.environ["FAKE_JOBS"], name), None]
    return len(_JOBS)


def CreateJobObjectW(security, name):
    assert security is None
    return _new(name)


def SetInformationJobObject(job, kind, ref, size):
    info = ref._obj
    assert (kind, size) == (9, ctypes.sizeof(info)) and size == 144
    if info.Basic.LimitFlags == 0x2000:
        r, _JOBS[job][1] = os.pipe()  # 자식에게 이어지지 않는다(상속 안 함)
        cmd = [sys.executable, "-I", "-S", "-c", _WATCH, _JOBS[job][0]]
        _watchers.append(subprocess.Popen(cmd, stdin=r, start_new_session=True))
        os.close(r)
    return 1


def OpenJobObjectW(access, inherit, name):
    assert access == 0x0001 and not inherit
    return _new(name)


def GetCurrentProcess():
    return -1


def AssignProcessToJobObject(job, process):
    assert process == -1
    os.setpgid(0, 0)
    with open(_JOBS[job][0], "x") as fh:
        fh.write(str(os.getpgrp()))
    return 1


def TerminateJobObject(job, code):
    _signal(job, signal.SIGKILL)
    return 1


def QueryInformationJobObject(job, kind, ref, size, out):
    assert (kind, size) == (1, ctypes.sizeof(ref._obj)) and size == 48
    ref._obj.ActiveProcesses = int(_signal(job, 0))
    return 1


def CloseHandle(job):
    if _JOBS[job][1] is not None:
        _signal(job, signal.SIGKILL)
        os.close(_JOBS[job][1])
    return 1


def _call(real):
    def f(*args):
        assert len(args) == len(f.argtypes) and f.restype
        how = dict(
            x.partition("=")[::2] for x in os.environ.get("FAKE_JOB", "").split(",")
        ).get(real.__name__)
        return real(*args) if how is None else int(how == "noop")

    return f


def _win_dll(name, use_last_error=False):
    assert name == "kernel32" and use_last_error
    calls = (
        CreateJobObjectW,
        SetInformationJobObject,
        OpenJobObjectW,
        GetCurrentProcess,
        AssignProcessToJobObject,
        LockFile,
        UnlockFile,
        TerminateJobObject,
        QueryInformationJobObject,
        CloseHandle,
    )
    return types.SimpleNamespace(**{c.__name__: _call(c) for c in calls})


ctypes.WinDLL, ctypes.get_last_error = _win_dll, lambda: _last[0]


class _Loader(importlib.machinery.SourceFileLoader):
    def exec_module(self, module):
        keep, sys.platform = sys.platform, "win32"
        try:
            super().exec_module(module)
        finally:
            sys.platform = keep


class _Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name in GONE:
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        if name != "app.windows_compat":
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec is not None:
            spec.loader = _Loader(name, spec.origin)
        return spec


def _os_open(path, flags, mode=0o777, **kw):
    if os.path.isdir(path):
        raise PermissionError(errno.EACCES, "Permission denied", str(path))
    return _open(path, flags, mode, **kw)


for _n in GONE:
    sys.modules.pop(_n, None)
sys.modules["msvcrt"] = msvcrt
sys.meta_path.insert(0, _Finder())
os.open = _os_open
shutil._use_fd_functions = False  # 윈도우의 rmtree 는 폴더를 열지 않고 지운다
for _n in ("O_NOFOLLOW", "O_NONBLOCK", "killpg"):
    if hasattr(os, _n):
        delattr(os, _n)
