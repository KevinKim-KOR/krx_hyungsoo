"""POC8-09 AC5 보완 — 윈도우 PC 에서 서버 시작 · 잠금 · OCI 수집본 받기(app/windows_compat.py).

맥 · 리눅스에서는 `tests/_fake_windows`(윈도우판에 없는 것을 없앤 파이썬)를 자식 프로세스에 끼워 본다.
전부 tmp 폴더 · 가짜 ssh · scp(실제 접속 0).
실제 윈도우에서는 가짜를 끼우지 않고 진짜 잠금 · 작업 개체 · 가상환경 python.exe 로 돈다. 고장을 지어내거나 가짜 ssh · scp 가
필요한 시험(`mac_only`)은 건너뛴다(PC 확인용):
    .\\.venv\\Scripts\\python.exe -m pytest --noconftest -q tests/test_poc8_09_windows.py
"""

from __future__ import annotations

import errno
import io
import json
import os
import subprocess
import sys
import tarfile
import time
from datetime import timedelta
from pathlib import Path

import pytest

from app import oci_flow_import as ofi
from app import windows_child as CH
from app import windows_compat as WC
from app.forward_auto import runner
from app.ml_evidence import store, transfer
from tests.test_poc6_05_evidence_store import T0, FakeRemote, daily_run, win

REAL_RUN_PULL = ofi.run_pull  # conftest 가 실제 pull 을 막기 전(수집 시점) 원본
REPO = Path(__file__).resolve().parents[1]
FAKE = REPO / "tests" / "_fake_windows"
WIN = sys.platform == "win32"
mac_only = pytest.mark.skipif(
    WIN, reason="가짜 윈도우 · 셸 스크립트 도구 · 링크가 필요함"
)


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    return env | {
        "PYTHONPATH": str(REPO) if WIN else f"{FAKE}{os.pathsep}{REPO}",
        "PYTHONDONTWRITEBYTECODE": "1",
        **extra,
    }


def win_py(code: str, *args: str, **extra: str) -> str:
    """가짜 윈도우 파이썬에서 돌린다 · 실패하면 그 오류를 그대로 보인다."""
    r = subprocess.run(
        [sys.executable, "-c", code, *args],
        cwd=REPO,
        env=_env(**extra),
        capture_output=True,
        text=True,
        errors="replace",  # 오류 기록은 그쪽 기본 글자(한국어 윈도우)로 나온다
        timeout=120,
    )
    assert r.returncode == 0, r.stderr[-3000:]
    return r.stdout


def _tool(folder: Path, name: str, body: str) -> None:
    folder.mkdir(exist_ok=True)
    p = folder / name
    p.write_text(f"#!{sys.executable} -E\n{body}", encoding="utf-8")
    p.chmod(0o755)


# ── 맥북 · OCI 에서는 아무것도 바꾸지 않음 ─────────────────────────────────────


@mac_only
def test_nothing_changes_where_fcntl_exists():
    import fcntl

    assert WC.ON is False and fcntl is not WC.FCNTL
    out = subprocess.run(
        [
            sys.executable,
            "-c",
            "import os; a = (os.O_NOFOLLOW, os.O_NONBLOCK)\n"
            "import app.api, fcntl, app.windows_compat as W\n"
            "print(fcntl is W.FCNTL, a == (os.O_NOFOLLOW, os.O_NONBLOCK),"
            " 'windows_child' in dir(W))",
        ],
        cwd=REPO,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.stdout.split() == ["False", "True", "False"], out.stderr[-2000:]


def test_install_keeps_what_is_already_there(monkeypatch):
    import fcntl

    flags = (os.O_NOFOLLOW, os.O_NONBLOCK)
    WC.install()
    assert (os.O_NOFOLLOW, os.O_NONBLOCK) == flags and sys.modules["fcntl"] is fcntl


@mac_only
def test_mac_still_uses_its_own_child_runner(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(
        runner,
        "run_child",
        lambda argv, **k: seen.append(k)
        or runner.Child(0, {"status": "OK"}, False, "", ""),
    )
    monkeypatch.setattr(CH, "run_child", lambda *a, **k: pytest.fail("윈도우판"))
    assert REAL_RUN_PULL(root=tmp_path).state == "ok" and len(seen) == 1


# ── 서버 · 명령 입구 ───────────────────────────────────────────────────────────


def test_server_and_commands_load_without_fcntl():
    """형수님 PC 재현 — 고치기 전에는 첫 줄에서 `No module named 'fcntl'`."""
    out = win_py(
        "import app.api, fcntl, os, sys\n"
        "from app import windows_compat as W\n"
        "assert W.ON and fcntl is W.FCNTL and os.O_NOFOLLOW == 0 == os.O_NONBLOCK\n"
        "ours = [m for m in sys.modules if m.startswith('app.')]\n"
        "assert ours.index('app.windows_compat') < ours.index('app.config'), ours[:5]\n"
        "print(len(app.api.app.routes))"
    )
    from app.api import app

    assert int(out) == len(app.routes)


@pytest.mark.parametrize(
    "module",
    [
        "app.selection_compare_job",
        "app.candidate_input_writes",
        "scripts.run_ml_evidence",
        "scripts.refresh_market_timeseries",
        "scripts.ingest_krx_timeseries",
    ],
)
def test_each_entry_brings_the_stand_in_by_itself(module):
    win_py(f"import {module}, fcntl\nfrom app import windows_compat as W\nassert W.ON")


def test_modules_the_server_loads_later_also_load():
    """요청 안에서 뒤늦게 불러오는 잠금 모듈 — 서버가 켜진 뒤에만 드러나는 자리."""
    win_py(
        "import app.api, importlib\n"
        "for m in ('app.candidate_compare.flow', 'app.candidate_scoring.flow',\n"
        "          'app.candidate_scoring.forward', 'app.candidate_scoring.gate',\n"
        "          'app.entry_timing.flow', 'app.forward_auto.status', 'app.forward_auto.runner',\n"
        "          'app.regime_compare.forward_records', 'app.ml_evidence.transfer'):\n"
        "    importlib.import_module(m)"
    )


# ── 잠금 — flock 과 같은 답 ────────────────────────────────────────────────────

LOCK_CASE = """
import os, subprocess, sys
from pathlib import Path
import app.windows_compat
import fcntl
p = Path(sys.argv[1]); EX = fcntl.LOCK_EX | fcntl.LOCK_NB
def take(f, op=EX):
    try: fcntl.flock(f, op); return True
    except BlockingIOError: return False
a, b = os.open(p, os.O_RDWR | os.O_CREAT), os.open(p, os.O_RDONLY)
got = [take(a), take(b), take(b, fcntl.LOCK_SH | fcntl.LOCK_NB)]   # 잡음 · 다른 손잡이는 못 잡음
fcntl.flock(b, fcntl.LOCK_UN)                                      # 잡지 않은 쪽이 풀어도 그대로
got.append(take(b))
fcntl.flock(a, fcntl.LOCK_UN); got.append(take(b))                 # 풀면 잡힘
os.close(b); os.lseek(a, 5, os.SEEK_SET); got.append(take(a))      # 닫아도 풀림 · 파일 자리와 관계없음
os.lseek(a, 9, os.SEEK_SET); fcntl.flock(a, fcntl.LOCK_UN)         # 다른 자리에 있어도 잡은 것을 푼다
b = os.open(p, os.O_RDWR); got.append(take(b)); os.close(b); os.close(a)
with open(p, 'a', encoding='utf-8') as fh:                         # 파일 객체 · 글이 든 파일
    fh.write('x' * 20); fh.flush(); got.append(take(fh))
    c = os.open(p, os.O_RDWR); got.append(take(c)); os.close(c)
print(got)
"""


def test_stand_in_lock_answers_like_flock(tmp_path):
    want = [True, False, False, False, True, True, True, True, False]
    assert win_py(LOCK_CASE, str(tmp_path / "a")).strip() == str(want)
    real = subprocess.run(  # 같은 순서를 진짜 fcntl 로 — 답이 같아야 한다
        [sys.executable, "-c", LOCK_CASE, str(tmp_path / "b")],
        cwd=REPO,
        env=dict(os.environ, PYTHONPATH=str(REPO)),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert real.stdout.strip() == str(want), real.stderr


def test_unusable_file_is_not_read_as_busy(tmp_path):
    """닫힌 파일 · 기다리는 잠금 — '다른 곳이 쓰는 중'(BlockingIOError)으로 알리지 않는다."""
    out = win_py(
        "import os, sys, app.windows_compat as W, fcntl\n"
        "fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT)\n"
        "for op in (fcntl.LOCK_EX, fcntl.LOCK_EX | fcntl.LOCK_NB, fcntl.LOCK_UN):\n"
        "    try: fcntl.flock(fd, op); print('잡음')\n"
        "    except Exception as e: print(type(e).__name__, isinstance(e, OSError))\n"
        "    if op == fcntl.LOCK_EX: os.close(fd)",
        str(tmp_path / "a"),
        PYTHONIOENCODING="utf-8",
    )
    assert out.splitlines() == ["NotImplementedError False"] + ["LockBroken False"] * 2


def test_store_lock_and_writer_lock_keep_their_contract(tmp_path):
    out = win_py(
        """
import subprocess, sys
from pathlib import Path
from app import candidate_input_writes as W
from app.ml_evidence import store
r = Path(sys.argv[1]); db = r / 'm.sqlite'
got = []
with store.file_lock(r / '.x.lock') as a, store.file_lock(r / '.x.lock') as b: got += [a, b]
with store.file_lock(r / '.x.lock') as a: got.append(a)
got.append(W.writer_alive(db))
fd = W._open_lock(db); got += [W._try_lock(fd), W.writer_alive(db)]
# 다른 프로세스에서도 '쓰는 중'으로 보이고, 잡은 프로세스가 끝나면 풀린다
other = ('import sys; from pathlib import Path; from app import candidate_input_writes as W;'
         ' print(W.writer_alive(Path(sys.argv[1])))')
cmd = [sys.executable, '-c', other, str(db)]
run = lambda: subprocess.run(cmd, capture_output=True, text=True).stdout.strip()
got.append(run()); W.os.close(fd); got.append(run())
print(got)
""",
        str(tmp_path),
    )
    assert out.strip() == str([True, False, True, False, True, True, "True", "False"])


@mac_only
@pytest.mark.parametrize("fake", [True, False])
def test_link_at_the_lock_place_is_refused_on_both(tmp_path, fake):
    real, db = tmp_path / "elsewhere", tmp_path / "m.sqlite"
    real.write_text("x")
    (tmp_path / "m.sqlite.write.lock").symlink_to(real)
    code = """
import errno, sys
from pathlib import Path
from app import candidate_input_writes as W
for f in (W._open_lock, W.writer_alive):
    try: f(Path(sys.argv[1])); print('열림')
    except OSError as e: print(e.errno == errno.ELOOP)
"""
    if fake:
        out = win_py(code, str(db))
    else:
        out = subprocess.run(
            [sys.executable, "-c", code, str(db)],
            cwd=REPO,
            env=dict(os.environ, PYTHONPATH=str(REPO)),
            capture_output=True,
            text=True,
        ).stdout
    assert out.split() == ["True", "True"]


# ── 자식 실행 ─────────────────────────────────────────────────────────────────


# 가상환경의 python.exe 처럼 진짜 파이썬을 또 띄우고 기다리는 껍데기
LAUNCHER = f"""
import subprocess, sys
sys.exit(subprocess.run([{sys.executable!r}, *sys.argv[1:]]).returncode)
"""


def _run_child(
    tmp_path: Path,
    code: str,
    timeout: float,
    direct: bool = False,
    watch: str = "",
    **extra: str,
) -> dict:
    """run_child 의 결과 · `watch` = 돌아온 직후 서버가 살아 있는 채로 이 파일이 아직 커지는지(`grows`).

    서버가 끝난 뒤에 보면 운영체제가 손잡이를 닫으며 정리해 준 것과 구분되지 않는다.
    """
    if direct:  # 껍데기 없이 진짜 파이썬을 바로
        python = sys._base_executable if WIN else sys.executable
    elif WIN:  # 가상환경의 python.exe 가 바로 그 껍데기다
        python = sys.executable
    else:
        _tool(tmp_path / "bin", "python", LAUNCHER)
        python = str(tmp_path / "bin" / "python")
    (tmp_path / "bin").mkdir(exist_ok=True)
    out = win_py(
        "import json, sys\nfrom pathlib import Path\n"
        "from app import windows_child as W, windows_compat\n"
        "try:\n"
        "    c = W.run_child([sys.argv[3], '-c', sys.argv[1]], cwd=Path.cwd(),"
        " timeout_s=float(sys.argv[2]), grace_s=5)\n"
        "    print(json.dumps([c.rc, c.result, c.timed_out, c.stdout_tail, c.stderr_tail]))\n"
        "except W.ChildError: print('[]')\n"
        "if sys.argv[4]:\n"
        "    import os, time\n"
        "    a = os.path.getsize(sys.argv[4]); time.sleep(0.4)\n"
        "    print(os.path.getsize(sys.argv[4]) > a)",
        code,
        str(timeout),
        python,
        watch,
        FAKE_JOBS=str(tmp_path / "bin"),
        LC_ALL="ko_KR.eucKR",  # 윈도우 한국어판처럼 기본 글자가 UTF-8 이 아닐 때
        PYTHONCOERCECLOCALE="0",
        **extra,
    )
    got, *grows = out.splitlines()
    c = dict(zip(("rc", "result", "timed_out", "out", "err"), json.loads(got)))
    return c | {"grows": grows == ["True"]} if watch else c


def _grows(path: Path) -> bool:
    """남은 전송이 지금도 쓰고 있나."""
    before = path.stat().st_size
    time.sleep(0.4)
    return path.stat().st_size > before


def test_child_result_keeps_korean_text(tmp_path):
    c = _run_child(
        tmp_path,
        "import sys, app.windows_compat\n"
        'print(\'RESULT \' + \'{"status": "CHECK_REQUIRED", "error": "OCI 목록 조회 실패 — ✓"}\')\n'
        "sys.exit(2)",
        30,
    )
    assert c["rc"] == 2 and c["timed_out"] is False, c
    assert c["result"] == {
        "status": "CHECK_REQUIRED",
        "error": "OCI 목록 조회 실패 — ✓",
    }


WRITER = """
import sys, time
for _ in range(2000):
    open(sys.argv[1], 'a').write('x'); time.sleep(0.02)
"""


def _leaves_a_writer(f: Path, then: str) -> str:
    return (
        "import os, subprocess, sys, time, app.windows_compat\n"
        f"subprocess.Popen([sys.executable, '-c', {WRITER!r}, {str(f)!r}])\n"
        f"while not os.path.exists({str(f)!r}): time.sleep(0.02)\n" + then
    )


@pytest.mark.parametrize("direct", [False, True])
@pytest.mark.parametrize(
    "how,broken", [("0", ""), ("9", ""), ("9", "CloseHandle=noop")]
)
def test_nothing_is_left_after_the_child_ends_by_itself(tmp_path, how, broken, direct):
    """자식이 스스로 끝나거나 죽은 뒤 전송만 남는 경우 — 잠금은 이미 풀렸으므로 전송도 끝내야 한다."""
    f = tmp_path / "f"
    code = _leaves_a_writer(f, f"os._exit({how})")
    c = _run_child(tmp_path, code, 30, direct, str(f), FAKE_JOB=broken)
    assert c["rc"] == int(how) and c["timed_out"] is False
    assert not c["grows"]


@mac_only
@pytest.mark.parametrize(
    "broken", ["TerminateJobObject", "QueryInformationJobObject,CloseHandle"]
)
def test_dead_child_and_one_broken_step_still_ends_the_writer(tmp_path, broken):
    """자식이 죽어 잠금이 이미 풀린 때 — 한 가지가 고장 나도 기다리지 않고 다른 길로 바로 끝낸다."""
    f, t = tmp_path / "f", time.monotonic()
    code = _leaves_a_writer(f, "os._exit(9)")
    c = _run_child(tmp_path, code, 30, watch=str(f), FAKE_JOB=broken)
    assert c == {"grows": False}  # ChildError
    assert time.monotonic() - t < 6 < CH.KILL_WAIT_S


LOCKED = """
import os, subprocess, sys, time, app.windows_compat
from pathlib import Path
from app.ml_evidence import store
with store.file_lock(Path({lock!r})) as ok:
    assert ok; subprocess.Popen([sys.executable, '-c', {writer!r}, {f!r}])
    time.sleep({sleep})
"""


@pytest.mark.parametrize("direct", [False, True])
def test_timeout_ends_the_transfer_and_frees_the_lock(tmp_path, direct):
    """맥(가짜) · 실제 윈도우 어디서나 — 잠금을 쥔 자식이 시간을 넘기면 전송까지 끝나고 잠금이 풀린다."""
    f, lock = tmp_path / "f", tmp_path / ".pull.lock"
    code = LOCKED.format(lock=str(lock), writer=WRITER, f=str(f), sleep=30)
    c = _run_child(tmp_path, code, 12 if WIN else 4, direct, str(f))
    assert c["timed_out"] is True and f.stat().st_size > 0, c
    assert not c["grows"]
    with store.file_lock(lock) as free:
        assert free


def _ended(f: Path, lock: Path) -> None:
    """잠금을 잡을 수 있고, 그 뒤 이전 전송이 남아 계속 쓰지 않는다."""
    with store.file_lock(lock, wait_s=10) as free:
        assert free
        time.sleep(0.2)
        assert not _grows(f)


def _start(tmp_path: Path, args: list[str], f: Path) -> subprocess.Popen:
    p = subprocess.Popen(args, cwd=REPO, env=_env(FAKE_JOBS=str(tmp_path)))
    end = time.monotonic() + 30
    while not f.exists() and time.monotonic() < end:
        time.sleep(0.05)
    assert f.exists()
    return p


def test_killed_server_takes_everything_with_it(tmp_path):
    """서버가 갑자기 죽음 — 정리 코드가 돌지 못해도 운영체제가 손잡이를 닫으며 받기 프로그램과 전송을 끝낸다."""
    f, lock = tmp_path / "f", tmp_path / ".pull.lock"
    code = LOCKED.format(lock=str(lock), writer=WRITER, f=str(f), sleep=30)
    server = (
        "import sys\nfrom pathlib import Path\n"
        "from app import windows_child as W, windows_compat\n"
        "W.run_child([sys.executable, '-c', sys.argv[1]], cwd=Path.cwd(),"
        " timeout_s=60, grace_s=5)"
    )
    p = _start(tmp_path, [sys.executable, "-c", server, code], f)
    p.kill()
    p.wait()
    _ended(f, lock)


@pytest.mark.parametrize("nested", [False, True])
def test_killed_lock_holder_takes_its_transfer_with_it(tmp_path, nested):
    """잠금을 쥔 프로그램만 죽고 부모는 아무 정리도 하지 않음 — 운영체제가 전송을 끝낸다(r8 F1).

    `nested` = 서버의 묶음 안에서 돈 때처럼 묶음이 둘 겹친 채. 서버의 묶음은 확인이 끝날 때까지 열려 있다.
    """
    f, lock = tmp_path / "f", tmp_path / ".pull.lock"
    code = "from app import windows_compat; windows_compat.hold_transfers()\n"
    code += LOCKED.format(lock=str(lock), writer=WRITER, f=str(f), sleep=30)
    out = win_py(
        "import contextlib, json, os, subprocess, sys, time\n"
        "from pathlib import Path\n"
        "from app import windows_compat, windows_child as W\n"
        "from app.ml_evidence import store\n"
        "f, lock, nested, python, code = Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:]\n"
        "env = dict(os.environ, **({W.JOB_ENV: 'krx_outer'} if nested else {}))\n"
        "size = lambda: f.stat().st_size\n"
        "with W._job('krx_outer') if nested else contextlib.nullcontext():\n"
        "    p = subprocess.Popen([python, '-c', code], env=env)\n"
        "    while not f.exists() and p.poll() is None: time.sleep(0.05)\n"
        "    a = size(); time.sleep(0.4); before = size() > a\n"
        "    p.kill(); p.wait()\n"
        "    with store.file_lock(lock, wait_s=10) as free:\n"
        "        time.sleep(0.2); a = size(); time.sleep(0.4)\n"
        "        print(json.dumps([before, free, size() > a]))",
        str(f),
        str(lock),
        "1" if nested else "",
        sys._base_executable if WIN else sys.executable,  # 껍데기의 도움 없이
        code,
        FAKE_JOBS=str(tmp_path),
    )
    assert json.loads(out) == [True, True, False]


@pytest.mark.parametrize("code", [0, 7])
def test_holding_the_transfers_keeps_the_exit_code_and_output(tmp_path, code):
    """안쪽 묶음에는 받기 프로그램 자신도 들어 있다 — 정상 종료의 종료 코드와 출력이 그대로 온다."""
    child = (
        "import sys; from app import windows_compat, windows_child\n"
        "windows_compat.hold_transfers(); windows_compat.hold_transfers()\n"
        "print('묶음', len(windows_child._held)); sys.exit(int(sys.argv[1]))"
    )
    out = win_py(
        "import sys; from pathlib import Path\n"
        "from app import windows_compat, windows_child as W\n"
        "c = W.run_child([sys.executable, '-c', sys.argv[1], sys.argv[2]],"
        " cwd=Path.cwd(), timeout_s=60, grace_s=5)\n"
        "print(ascii([c.rc, c.timed_out, c.stdout_tail.strip()]))",
        child,
        str(code),
        FAKE_JOBS=str(tmp_path),
    )
    assert out.strip() == ascii([code, False, "묶음 1"])


@mac_only
def test_a_group_that_cannot_be_closed_is_logged(tmp_path):
    out = win_py(
        "import logging, sys; from app import windows_child as W\n"
        "logging.basicConfig(stream=sys.stdout, format='%(levelname)s %(message)s')\n"
        "with W._job('x'): pass",
        FAKE_JOBS=str(tmp_path),
        FAKE_JOB="CloseHandle",
        PYTHONIOENCODING="utf-8",
    )
    assert out.startswith("ERROR 자식 묶음 닫기 실패(윈도우 오류 ")


def test_child_that_never_joined_is_ended_too(tmp_path):
    """묶음에 들어가기 전에 멈춘 자식(일을 시작하지 않음) — 직접 띄운 것을 끝내고 시간 초과로 알린다."""
    t = time.monotonic()
    c = _run_child(tmp_path, "import time; time.sleep(20)", 1)
    assert c["timed_out"] is True and time.monotonic() - t < 15
    assert c["rc"] is not None  # 끝난 것을 보고 돌아왔다


def test_count_goes_to_zero_only_after_our_handle_is_released(monkeypatch):
    """윈도우 문서: 남은 수는 끝난 것의 참조가 모두 풀린 뒤 줄어든다 — 우리 손잡이부터 놓는다."""
    import types

    held = [1]
    handle = types.SimpleNamespace(Close=held.clear)
    p = types.SimpleNamespace(poll=lambda: 0, _handle=handle)
    monkeypatch.setattr(CH, "_left", lambda k, job: len(held))
    monkeypatch.setattr(CH, "KILL_WAIT_S", 0.2)
    CH._end(types.SimpleNamespace(TerminateJobObject=lambda j, c: 1), 1, p)
    assert held == []


def test_job_structures_have_the_sizes_windows_expects():
    import ctypes

    sizes = [ctypes.sizeof(x) for x in (CH._Basic, CH._Limits, CH._Accounting)]
    assert sizes == [64, 144, 48]
    assert (CH._Basic.LimitFlags.offset, CH._Accounting.ActiveProcesses.offset) == (
        16,
        40,
    )


# ── 갱신의 '받기' 단계 끝까지 ──────────────────────────────────────────────────

SSH = """
import os, shlex, subprocess, sys, tarfile, time
cmd, slow = sys.argv[-1], os.environ.get('FAKE_SLOW')
if os.environ.get('FAKE_SSH') == 'down': sys.exit(255)
if cmd.endswith('scripts/run_ml_evidence.py list-runs'):
    env = {k: v for k, v in os.environ.items() if not k.startswith('PYTHON')}
    cli = [sys.executable, 'scripts/run_ml_evidence.py', '--root', os.environ['FAKE_OCI']]
    sys.exit(subprocess.run([*cli, 'list-runs'], env=env).returncode)
tar, base = 'tar -cf - -C / -- ', 'home/ubuntu/krx_hyungsoo/state/ml/evidence/'
assert cmd.startswith(tar), cmd
if slow:  # 끝나지 않는 전송 — 잠금을 쥔 받기 프로그램과 이 ssh 의 번호를 남기고 머문다
    with open(slow + '.new', 'w') as fh: fh.write(f'{os.getppid()} {os.getpid()}')
    os.rename(slow + '.new', slow); time.sleep(60)
with tarfile.open(fileobj=sys.stdout.buffer, mode='w|') as t:
    for name in shlex.split(cmd[len(tar):]):
        assert name.startswith(base), name
        t.add(os.path.join(os.environ['FAKE_OCI'], name[len(base):]), arcname=name)
"""
SCP = "import sys; sys.exit('윈도우에서는 scp 를 쓰지 않는다')"


def _pull(
    tmp_path: Path,
    pc: Path,
    oci: Path,
    timeout: float = 150,
    direct: bool = False,
    after: str = "",
    **extra: str,
) -> list:
    """서버의 받기 단계 · `after` = 서버가 살아 있는 채로 이어서 볼 것(`seen` 에 담음)."""
    b = tmp_path / "bin"
    for name, body in (("ssh", SSH), ("scp", SCP), ("python", LAUNCHER)):
        _tool(b, name, body)
    out = win_py(
        "import json, sys\nfrom pathlib import Path\nimport app.api\n"
        "from app import oci_flow_import as O, windows_child as W\n"
        "sys.executable, W.KILL_WAIT_S = sys.argv[2], 3\n"
        "r = O.run_pull(root=Path(sys.argv[1]), timeout_s=float(sys.argv[3]))\n"
        f"seen = []\n{after}\n"
        "print(json.dumps([r.state, r.reason, *seen]))",
        str(pc),
        sys.executable if direct else str(b / "python"),
        str(timeout),
        FAKE_JOBS=str(b),
        PATH=f"{b}{os.pathsep}{os.environ['PATH']}",
        OCI_SSH_TARGET="oci-test",
        FAKE_OCI=str(oci),
        LC_ALL="ko_KR.eucKR",
        PYTHONCOERCECLOCALE="0",
        **extra,
    )
    return json.loads(out.strip().splitlines()[-1])


def _tree(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and p.name not in ("receipt.json", "catalog.jsonl")
    }


@mac_only
def test_refresh_pull_gives_the_same_files_as_the_mac(tmp_path):
    oci, pc, mac = tmp_path / "oci", tmp_path / "pc", tmp_path / "mac"
    daily_run(oci, T0, T0, [win("A", 1, "x")])
    assert _pull(tmp_path, pc, oci) == ["ok", None]
    later = T0 + timedelta(days=1)
    daily_run(oci, later, later, [win("A", 2, "y"), win("B", 3, "z")])
    assert _pull(tmp_path, pc, oci) == ["ok", None]  # 두 번째는 새 묶음만
    r = transfer.pull(root=mac, remote=FakeRemote(oci), now=later)
    assert r["status"] == "OK" and len(r["pulled"]) == 2
    assert _tree(pc) == _tree(mac)
    runs, problems = store.list_runs(pc)
    assert len(runs) == 2 and problems == []
    assert all(x.receipt["site"] == "PC" for x in runs)


@mac_only
@pytest.mark.parametrize(
    "busy,on,calls,no",
    [
        (4, True, 5, errno.EACCES),
        (9, True, 5, errno.EACCES),
        (1, False, 1, errno.EACCES),
        (1, True, 1, errno.ENOSPC),  # 다른 오류는 기다려도 풀리지 않는다
    ],
)
def test_folder_busy_for_a_moment_is_tried_again_only_on_windows(
    tmp_path, monkeypatch, busy, on, calls, no
):
    """백신이 방금 쓴 파일을 보는 동안 묶음 폴더의 이름 바꾸기가 거절되는 경우."""
    oci, pc, seen, real = tmp_path / "oci", tmp_path / "pc", [], os.rename
    daily_run(oci, T0, T0, [win("A", 1, "x")])

    def rename(a, b):
        seen.append(b)
        if len(seen) <= busy:
            raise OSError(no, "refused")
        real(a, b)

    monkeypatch.setattr(os, "rename", rename)
    monkeypatch.setattr(WC, "ON", on)
    monkeypatch.setattr(WC, "hold_transfers", lambda: None)
    monkeypatch.setattr(WC, "SETTLE_S", (0, 0, 0, 0))
    ok = busy < calls
    if ok:
        assert transfer.pull(root=pc, remote=FakeRemote(oci), now=T0)["status"] == "OK"
    else:
        with pytest.raises(OSError):
            transfer.pull(root=pc, remote=FakeRemote(oci), now=T0)
    assert len(seen) == calls and len(store.list_runs(pc)[0]) == int(ok)
    assert not list((pc / "runs").glob(".*"))  # 쓰다 만 폴더를 남기지 않음


@mac_only
def test_unreachable_oci_and_running_pull_keep_their_reason(tmp_path):
    oci, pc = tmp_path / "oci", tmp_path / "pc"
    daily_run(oci, T0, T0, [win("A", 1, "x")])
    assert _pull(tmp_path, pc, oci, FAKE_SSH="down") == [
        "unreachable",
        ofi.PULL_TEXT["unreachable"],
    ]
    with store.file_lock(pc / transfer.PULL_LOCK) as ok:
        assert ok
        assert _pull(tmp_path, pc, oci) == ["busy", ofi.PULL_TEXT["busy"]]
    assert store.list_runs(pc)[0] == []


# ── 검증자 r7 ~ r9 F1 — 잠금이 풀린 뒤에는 아무도 임시 칸에 쓰지 않는다 ─────────

# 잠금을 쥐고 40개씩 계속 받는 프로그램. ssh · scp 자리만 바꿔 끼운다 — ssh 는 내용을 넘기고, scp 는 진짜처럼
# 스스로 파일을 쓰는 다른 프로그램이다
RECEIVER = """
import io, itertools, subprocess, sys, tarfile
from pathlib import Path
from app import windows_compat
from app.ml_evidence import store, transfer
work = Path(sys.argv[1])
paths = [f'{transfer.REMOTE_EVIDENCE}/objects/{i:02d}' for i in range(40)]
raw = io.BytesIO()
with tarfile.open(fileobj=raw, mode='w') as t:
    for p in paths:
        m = tarfile.TarInfo(p.lstrip('/')); m.size = 50000; t.addfile(m, io.BytesIO(b'x' * m.size))
COPY = '''
import itertools, os, sys
for p in itertools.cycle(sys.argv[2:]):  # 큰 파일을 받는 중 — 끊길 때까지 쓴다
    with open(os.path.join(sys.argv[1], p[-2:]), 'wb', buffering=0) as fh:
        for _ in range(50): fh.write(b'x' * 1000)
'''
def run(argv, **_):
    if argv[0] == 'scp':
        return subprocess.run([sys.executable, '-c', COPY, argv[-1], *paths])
    return subprocess.CompletedProcess(argv, 0, raw.getvalue())
windows_compat.hold_transfers()
with store.file_lock(work / '.pull.lock') as ok:
    assert ok
    for _ in itertools.count(): transfer.Remote('oci', runner=run).scp_from(paths, work / 'in', 60)
"""


def test_nothing_is_written_once_the_lock_is_free(tmp_path):
    """받는 도중 받기 프로그램만 죽고 정리는 하나도 없음 — 쉬지 않고 두드려 잠금을 잡은 순간 뒤의 쓰기가 0(r9 F1)."""
    box, late = tmp_path / "in", []
    box.mkdir()
    python = sys._base_executable if WIN else sys.executable
    for i in range(8):
        for f in box.iterdir():
            f.unlink()
        p = subprocess.Popen(
            [python, "-c", RECEIVER, str(tmp_path)],
            cwd=REPO,
            env=_env(FAKE_JOBS=str(tmp_path)),
        )
        while len(list(box.iterdir())) < 40 and p.poll() is None:
            time.sleep(0.01)
        time.sleep(0.007 * i)  # 쓰는 도중의 여러 순간
        assert p.poll() is None
        p.kill()
        free = False
        while not free:
            with store.file_lock(tmp_path / ".pull.lock") as free:
                got = time.time_ns()
                if (
                    free and WIN
                ):  # 윈도우는 파일을 닫을 때 고친 시각을 매긴다 — 내용으로 본다
                    before = {f.name: f.read_bytes() for f in box.iterdir()}
                    time.sleep(0.2)
                    now = {f.name: f.read_bytes() for f in box.iterdir()}
                    late += [n for n in now if now[n] != before.get(n)]
                elif free:
                    time.sleep(0.2)
                    late += [
                        f.name for f in box.iterdir() if f.stat().st_mtime_ns > got
                    ]
        p.wait()
        for f in tmp_path.glob("krx_*"):
            f.unlink()  # 가짜 묶음의 기록
    assert late == []


def _tar(names: list[str], cut: int = 0) -> bytes:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as t:
        for n in names:
            m = tarfile.TarInfo(n)
            m.size = 3000
            t.addfile(m, io.BytesIO(n[-1].encode() * m.size))
    return raw.getvalue()[: cut or None]


@pytest.mark.parametrize(
    "rc,raw,want_rc,files",
    [
        (0, _tar(["a/1", "a/2"]), 0, "12"),
        (2, _tar(["a/1"]), 2, "1"),  # 그쪽에 없는 것이 있음
        (0, _tar(["a/1"]), 1, "1"),  # 됐다면서 빠짐
        (0, _tar(["a/1", "a/2", "b/2", "../x"]), 0, "12"),  # 달라고 하지 않은 것
        (0, _tar(["a/1", "a/2"], 5000), 1, "1"),  # 둘째 내용 중간에서 끊김
        (0, _tar(["a/1", "a/2"], 3700), 1, "1"),  # 둘째 머리에서 끊김
        (255, b"", 255, ""),
        (0, b"", 1, ""),
        (0, b"no tar", 1, ""),
    ],
    ids=range(9),
)
def test_windows_receive_writes_only_whole_files_it_asked_for(
    tmp_path, monkeypatch, rc, raw, want_rc, files
):
    monkeypatch.setattr(WC, "ON", True)
    seen, box = [], tmp_path / "in"
    box.mkdir()

    def run(argv, **kw):
        seen.append((argv, kw["timeout"]))
        return subprocess.CompletedProcess(argv, rc, raw)

    r = transfer.Remote("oci", ["-i", "k"], run)
    assert r.scp_from(["/a/1", "/a/2"], box, 7) == want_rc
    assert {f.name: f.read_bytes() for f in box.iterdir()} == {
        n: n.encode() * 3000 for n in files
    }
    ((argv, timeout),) = seen
    assert (argv[0], argv[-2:], timeout) == (
        "ssh",
        ["oci", "tar -cf - -C / -- a/1 a/2"],
        7,
    )
    assert str(tmp_path) not in " ".join(argv)  # ssh 는 PC 의 자리를 모른다


def test_one_file_that_cannot_be_written_is_only_that_file(tmp_path, monkeypatch):
    """백신 등이 한 파일의 쓰기를 거절 — 받기를 멈추지 않고 그 파일만 못 받은 것으로 남긴다(scp 때와 같음)."""
    oci, pc, real = tmp_path / "oci", tmp_path / "pc", Path.write_bytes
    daily_run(oci, T0, T0, [win("A", 1, "x")])
    later = T0 + timedelta(days=1)
    daily_run(oci, later, later, [win("B", 2, "y")])
    monkeypatch.setattr(WC, "ON", True)
    monkeypatch.setattr(WC, "hold_transfers", lambda: None)
    fake, refused = FakeRemote(oci), []

    def ssh(argv, **kw):
        cmd = argv[-1]
        if not cmd.startswith("tar "):
            return subprocess.CompletedProcess(argv, *fake.ssh(cmd, 60))
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w") as t:
            for n in cmd.split(" -- ")[1].split():
                t.add(fake._map("/" + n), arcname=n)
        return subprocess.CompletedProcess(argv, 0, raw.getvalue())

    def write(self, data):
        if ".incoming" in str(self) and self.parent.name == "objects" and not refused:
            refused.append(self.name)
            raise PermissionError(errno.EACCES, "refused")
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", write)
    remote = transfer.Remote("oci", [], ssh)
    r = transfer.pull(root=pc, remote=remote, now=later)
    assert (r["status"], r["objects_downloaded"], len(r["pulled"])) == (
        "CHECK_REQUIRED",
        1,
        1,
    )
    assert len(refused) == 1
    again = transfer.pull(root=pc, remote=remote, now=later)  # 다시 받으면 이어진다
    assert (again["status"], len(again["pulled"])) == ("OK", 1)


def test_mac_still_receives_with_scp(tmp_path, monkeypatch):
    monkeypatch.setattr(WC, "ON", False)
    seen = []

    def run(argv, **kw):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, b"")

    assert transfer.Remote("oci", [], run).scp_from(["/a/1"], tmp_path, 7) == 0
    assert (seen[0][:2], seen[0][-2:]) == (["scp", "-q"], ["oci:/a/1", f"{tmp_path}/"])


# 서버가 살아 있는 채로 — [잠금을 잡았나, 이전 ssh 가 남아 있나]. 처음은 돌아온 직후, 다음은 잠금을 쥔 받기
# 프로그램만 먼저 죽은 뒤
LOOK = """
import os, signal, time
from app.ml_evidence import store, transfer
holder, ssh = map(int, open(os.environ['FAKE_SLOW']).read().split())
def alive():
    try: os.kill(ssh, 0)
    except ProcessLookupError: return False
    return True
def look(wait):
    with store.file_lock(Path(sys.argv[1]) / transfer.PULL_LOCK, wait_s=wait) as ok:
        time.sleep(0.3); seen.append([ok, alive()])
look(1)  # 끝내라는 신호가 닿는 동안은 기다림 — 받기가 살아 있으면 1초 뒤에도 잡혀 있다
try: os.kill(holder, signal.SIGKILL)
except ProcessLookupError: pass
look(5)
"""


@mac_only
@pytest.mark.parametrize(
    "broken,state,free,direct",  # direct = 가상환경 껍데기를 거치지 않고 바로 띄움
    [
        ("", "timeout", True, False),
        ("", "timeout", True, True),
        ("CloseHandle", "timeout", True, False),  # 이미 다 끝남을 세어 보았다
        # 끝내기 · 세기가 실패 — '시간 초과'가 아니라 실행 실패 · 닫힐 때 운영체제가 끝낸다
        ("TerminateJobObject", "failed", True, False),
        ("QueryInformationJobObject", "failed", True, False),
        ("TerminateJobObject=noop", "failed", True, False),
        # 서버가 무엇으로도 못 끝냄 — 전송이 남은 동안은 잠금도 잡혀 있다
        ("TerminateJobObject,CloseHandle", "failed", False, False),
        ("TerminateJobObject,CloseHandle", "failed", False, True),
        ("TerminateJobObject=noop,CloseHandle=noop", "failed", False, True),
    ],
)
def test_lock_stays_held_until_the_pull_is_gone_and_ssh_does_not_linger(
    tmp_path, broken, state, free, direct
):
    oci, pc, f = tmp_path / "oci", tmp_path / "pc", tmp_path / "slow"
    daily_run(oci, T0, T0, [win("A", 1, "x")])
    got = _pull(tmp_path, pc, oci, 6, direct, LOOK, FAKE_SLOW=str(f), FAKE_JOB=broken)
    assert got == [state, ofi.PULL_TEXT[state], [free, not free], [True, False]]
    assert store.list_runs(pc)[0] == []


@mac_only
@pytest.mark.parametrize(
    "broken",
    ["CreateJobObjectW", "SetInformationJobObject", "AssignProcessToJobObject"],
)
def test_pull_by_command_does_not_start_when_it_cannot_hold_its_transfers(
    tmp_path, broken
):
    """터미널에서 직접 부른 받기도 같다 — 전송의 수명을 묶지 못하면 잠금도 전송도 시작하지 않는다."""
    oci, pc, b = tmp_path / "oci", tmp_path / "pc", tmp_path / "bin"
    daily_run(oci, T0, T0, [win("A", 1, "x")])
    for name, body in (("ssh", SSH), ("scp", SCP)):
        _tool(b, name, body)
    r = subprocess.run(
        [sys.executable, "scripts/run_ml_evidence.py", "--root", str(pc), "pull"],
        cwd=REPO,
        env=_env(
            FAKE_JOBS=str(b),
            FAKE_JOB=broken,
            PATH=f"{b}{os.pathsep}{os.environ['PATH']}",
            OCI_SSH_TARGET="oci-test",
            FAKE_OCI=str(oci),
        ),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode == 1 and '"status": "FAILED"' in r.stdout, r.stdout + r.stderr
    assert not (pc / transfer.PULL_LOCK).exists()


@mac_only
@pytest.mark.parametrize(
    "broken",
    [
        "CreateJobObjectW",
        "SetInformationJobObject",
        "OpenJobObjectW",
        "AssignProcessToJobObject",
    ],
)
def test_transfer_does_not_start_outside_a_job(tmp_path, broken):
    oci, pc, f = tmp_path / "oci", tmp_path / "pc", tmp_path / "slow"
    daily_run(oci, T0, T0, [win("A", 1, "x")])
    got = _pull(tmp_path, pc, oci, 20, FAKE_SLOW=str(f), FAKE_JOB=broken)
    assert got == ["failed", ofi.PULL_TEXT["failed"]]
    assert not f.exists() and not (pc / transfer.PULL_LOCK).exists()


# ── 검증자 r7 F2 — 잠금 오류는 '다른 가져오기 진행 중'이 아니다 ────────────────


@mac_only
@pytest.mark.parametrize("no", [5, 6, 19, 87, 167, 1117])  # 윈도우 오류 번호
def test_broken_lock_is_a_failure_not_a_running_pull(tmp_path, no):
    oci, pc = tmp_path / "oci", tmp_path / "pc"
    daily_run(oci, T0, T0, [win("A", 1, "x")])
    got = _pull(tmp_path, pc, oci, FAKE_LOCK_ERROR=str(no))
    assert got == ["failed", ofi.PULL_TEXT["failed"]]
    out = win_py(
        "import sys\nfrom pathlib import Path\n"
        "from app import candidate_input_writes as W\n"
        "db = Path(sys.argv[1])\n"
        "for f in (lambda: W._try_lock(W._open_lock(db)), lambda: W.writer_alive(db)):\n"
        "    try: print(f())\n"
        "    except OSError: print('확인 불가')",  # 부르는 쪽(gate · 갱신 상태)이 OSError 로 가른다
        str(tmp_path / "m.sqlite"),
        FAKE_LOCK_ERROR=str(no),
    )
    assert out.split("\n")[:2] == ["확인 불가"] * 2


# ── 검증자 r8 F3 — 잠금 · 풀기의 오류 뒤에도 파일을 닫고, 부르는 쪽의 말로 알린다 ─


@mac_only
@pytest.mark.parametrize("which", ["FAKE_LOCK_ERROR", "FAKE_UNLOCK_ERROR"])
@pytest.mark.parametrize("no", [5, 1117])
def test_lock_errors_leave_no_open_file_and_stay_unknown(tmp_path, which, no):
    """시세 잠금을 쓰는 네 곳 × 네 번 — 열린 파일이 늘지 않고, 판정은 예외가 아니라 '확인 불가'다."""
    db = tmp_path / "m.sqlite"
    out = win_py(
        """
import json, os, sqlite3, sys
from pathlib import Path
from app import candidate_input_writes as W, market_timeseries_refresh_state_store as TS
from app.candidate_scoring import gate
db, breaks = Path(sys.argv[1]), sys.argv[2]
no = os.environ.pop(breaks)
def manual():
    with W.manual_write(db, 'krx_ingest', own_state=True, wait=0) as run: run.status = 'ok'
manual(); W.cleanup_dead(db, 'r0')                                  # 고장 전에는 됨 · 줄을 만든다
row = TS.read_state(db_path=db, scope=TS.REFRESH_SCOPE) or TS.TimeseriesRefreshStateRow()
row.last_attempt_status = 'running'; TS.write_state(row, db_path=db, scope=TS.REFRESH_SCOPE)
def judge():
    con = sqlite3.connect(db)
    try: return gate.read_rows(con, db)['error']
    finally: con.close()
def fds():  # 이 잠금 파일을 연 채로 남은 것
    n, at = 0, os.stat(W.lock_path(db))
    for i in range(200):
        try: n += os.path.samestat(os.fstat(i), at)
        except OSError: pass
    return n
os.environ[breaks] = no
got = []
stale = lambda: TS.normalize_running_to_failed(db_path=db)
for f in (judge, stale, manual, lambda: W.cleanup_dead(db, 'r1')):
    for _ in range(4):
        try: a = f()
        except OSError as e: a = type(e).__name__
    got.append([str(a), fds()])
print(json.dumps(got, ensure_ascii=False))
""",
        str(db),
        which,
        PYTHONIOENCODING="utf-8",
        **{which: str(no)},
    )
    judge, stale, manual, cleanup = json.loads(out)
    assert judge[0].startswith("상태 줄 · OSError: 잠금 확인 실패"), judge
    assert stale[0] == "False"  # 살아 있는지 모르면 줄을 건드리지 않는다
    if which == "FAKE_LOCK_ERROR":
        assert (manual[0], cleanup[0]) == ("OSError", "OSError")
    assert [x[1] for x in (judge, stale, manual, cleanup)] == [0] * 4


@mac_only
def test_every_other_lock_reports_an_error_as_an_error(tmp_path):
    """두 연구의 실행 잠금 · 정기 실행 확인 · 받기 잠금 — '진행 중'으로 읽지 않고 파일도 남기지 않는다."""
    out = win_py(
        """
import json, os, sys
from pathlib import Path
import app.windows_compat
from app.candidate_compare import flow as A
from app.entry_timing import flow as B
from app.forward_auto import status as C
from app.ml_evidence import store
r = Path(sys.argv[1]); (r / '.auto.lock').write_text('')
got = []
for f in (lambda: A.run_lock(r).__enter__(), lambda: B.run_lock(r).__enter__(),
          lambda: C.tick_running(r), lambda: store.file_lock(r / '.x').__enter__()):
    before = len(os.listdir('/dev/fd'))
    try: a = f()
    except Exception as e: a = type(e).__name__
    got.append([str(a), len(os.listdir('/dev/fd')) - before])
print(json.dumps(got))
""",
        str(tmp_path),
        FAKE_LOCK_ERROR="1117",
    )
    assert json.loads(out) == [["LockBroken", 0]] * 4
