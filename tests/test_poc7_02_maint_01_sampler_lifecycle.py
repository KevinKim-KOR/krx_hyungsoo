"""POC7-02-MAINT-01 — 로컬 요약 실행기의 GPU 표본 스레드(Sampler) 종료 처리(설계 V1 · 검증자 r1 F1 · F2 · r2 F3).

중단 · 예외 · 표본 시작 중 · 멈추는 중 Ctrl+C 에도 그 실행이 소유한 표본 스레드가 끝나고 자식을 더 띄우지 않는지,
결과 상태 · 기록 모양 · 원래 중단 · 예외 · 종료 대기가 그대로인지 본다. 시험은 남은 스레드를 세기만 한다(정리 훅 없음).
준비물은 POC7-02 흐름 시험 · 회복 시험에서 가져다 쓴다.
"""

from __future__ import annotations

import inspect
import signal
import sys
import threading
import time

import pytest

from app.review_summary import runner_win as RW
from tests import test_poc7_02_review_summary as M
from tests import test_poc7_02_review_summary_recovery as R

ollama, tools, root, packed = M.ollama, M.tools, M.root, M.packed
run_win, result, _chats = M.run_win, M.result, R._chats


# ── POC7-02-MAINT-01 표본 스레드 종료 — 중단 · 예외에도 그 실행의 Sampler 를 멈춘다(정리 훅 없음) ──


def _samplers() -> set:
    return {t for t in threading.enumerate() if isinstance(t, RW.io.Sampler)}


def _counting(tools, tmp_path):
    """표본을 뜰 때마다 한 줄 남기는 가짜 nvidia-smi — 실행이 끝난 뒤에도 자식을 띄우는지 센다."""
    calls = tmp_path / "smi_calls.txt"
    body = (
        'case "$1" in *name*) echo "NVIDIA GeForce RTX 4070 SUPER, 566.36, 12282";;\n'
        f'  *) echo x >> "{calls}"; echo "57, 7400";;\nesac\n'
    )
    return {**tools, "smi": M.tool(tmp_path, "smi_count", body)}, calls


def _spawns(calls) -> int:
    return len(calls.read_text().splitlines()) if calls.exists() else 0


def _settled(before: set, calls) -> None:
    """실행이 끝난 뒤 — 이 실행의 표본 스레드가 없고, 표본 간격(1초)의 두 배 넘게 지켜봐도 자식을 더 띄우지 않는다."""
    assert not _samplers() - before
    seen = _spawns(calls)
    time.sleep(2.5)
    assert _spawns(calls) == seen


@pytest.mark.parametrize(
    "where", ["trial_start", "trial_call", "main_call", "main_call_no_sampler"]
)
def test_sampler_stops_when_interrupted(
    packed, ollama, tools, tmp_path, monkeypatch, where
):
    """두 재현 경로(합성 점검 호출 중 · 본 호출 중 중단)와 표본 시작 직후 중단 — 끝나면 이 실행의 표본
    스레드가 없고 자식도 더 띄우지 않는다. 중단 결과 · 호출 횟수 · 기록 모양은 그대로(AC1 · AC2).
    표본을 못 띄운 실행은 멈출 것이 없다 — 시작 실패 기록만 남는다(지금처럼)."""
    _cid, _bd, win = packed
    tools, calls = _counting(tools, tmp_path)
    n, made = {"chat": 0, "start": 0}, []
    real_chat, real_start = RW.io.Ollama.chat, RW.io.Sampler.start
    main = where.startswith("main_call")

    def chat(self, body):
        n["chat"] += 1
        if (where == "trial_call" and n["chat"] == 1) or (main and n["chat"] == 3):
            raise KeyboardInterrupt
        return real_chat(self, body)

    def start(self):
        n["start"] += 1
        made.append(self)
        if where == "main_call_no_sampler":
            raise RuntimeError("스레드를 못 띄움")
        real_start(self)
        # 합성 점검은 Ctrl+C 를 미루지 않는다 — 표본 시작 직후 눌림
        if where == "trial_start" and n["start"] == 1:
            raise KeyboardInterrupt

    monkeypatch.setattr(RW.io.Ollama, "chat", chat)
    monkeypatch.setattr(RW.io.Sampler, "start", start)
    before = _samplers()
    with pytest.raises(KeyboardInterrupt):
        run_win(win, ollama, tools)
    _settled(before, calls)
    # 정지 신호는 스레드가 살아 있는지와 상관없이 건다(못 띄운 표본 포함 · 검증자 r1 F1)
    assert made and all(s.halt.is_set() for s in made)
    res = result(win)
    calls_made = {"trial_start": 0, "trial_call": 1}.get(where, 3)
    assert res["status"] == RW.INTERRUPTED and n["chat"] == calls_made
    rec = res["main" if main else "trial"]
    # 중단 기록 모양 그대로(표본 · 진단을 더하지 않음)
    no_start = {"gpu_sampler": "RuntimeError: 스레드를 못 띄움"}
    assert "gpu_samples" not in rec
    assert rec.get("diag_errors") == (no_start if where.endswith("sampler") else None)
    rd = win / "result_1"
    assert (rd / RW.MAIN_STARTED).exists() == main
    assert not (rd / RW.MAIN_RAW).exists()


@pytest.mark.parametrize("ctrl_c_while_stopping", [False, True])
def test_sampler_stops_on_runner_error_and_keeps_the_error(
    packed, ollama, tools, monkeypatch, ctrl_c_while_stopping
):
    """본 호출 뒤 원문 쓰기에서 OSError 아닌 예외 — 표본을 멈추고 결과는 지금처럼 실행기 오류 · 원래 문구.
    멈추는 사이 누른 Ctrl+C(본 요약은 미뤄 둔 상태)도 원래 예외를 중단으로 바꾸지 않는다(AC2)."""
    _cid, _bd, win = packed
    real_finish, n = RW.io.Sampler.finish, {"k": 0}

    def bad_write(path, data):
        raise ValueError("원문 쓰기 이상")

    def finish(self):
        n["k"] += 1
        # 1 = 합성 점검(정상) · 2 = 본 요약(예외 뒤 finally)
        if ctrl_c_while_stopping and n["k"] == 2:
            signal.raise_signal(signal.SIGINT)
        return real_finish(self)

    monkeypatch.setattr(RW, "write_x", bad_write)
    monkeypatch.setattr(RW.io.Sampler, "finish", finish)
    before = _samplers()
    assert run_win(win, ollama, tools) == 2
    assert not _samplers() - before and n["k"] == 2
    res = result(win)
    assert (
        res["status"] == RW.RUNNER_ERROR
        and res["error"] == "ValueError: 원문 쓰기 이상"
    )
    assert "gpu_samples" not in res["main"] and _chats(ollama) == 3


def test_sampler_stop_failure_does_not_hide_the_interrupt(
    packed, ollama, tools, monkeypatch
):
    """중단 뒤 표본 멈춤이 실패해도 결과는 중단 그대로 — 실패는 진단 기록에만 남는다(AC2)."""
    _cid, _bd, win = packed
    real_chat, real_finish = RW.io.Ollama.chat, RW.io.Sampler.finish
    n = {"chat": 0, "finish": 0}

    def chat(self, body):
        n["chat"] += 1
        if n["chat"] == 3:
            raise KeyboardInterrupt
        return real_chat(self, body)

    def finish(self):
        n["finish"] += 1
        out = real_finish(self)
        if n["finish"] == 2:
            raise RuntimeError("표본 멈춤 실패")
        return out

    monkeypatch.setattr(RW.io.Ollama, "chat", chat)
    monkeypatch.setattr(RW.io.Sampler, "finish", finish)
    with pytest.raises(KeyboardInterrupt):
        run_win(win, ollama, tools)
    res = result(win)
    assert res["status"] == RW.INTERRUPTED and n == {"chat": 3, "finish": 2}
    assert res["main"]["diag_errors"] == {"gpu_samples": "RuntimeError: 표본 멈춤 실패"}


# ── 검증자 r1 F1 · F2 — 표본 시작 · 멈춤 도중 실제 Ctrl+C 신호(합성 점검은 호출 중에만 바로 끊음) ──


def _ctrl_c_when_sampler_thread_made(monkeypatch, which: int) -> None:
    """which 번째 표본 스레드를 OS 에 만든 직후 · 준비 신호 전에 실제 Ctrl+C 신호(검증자 r1 F1 지점).

    새 스레드는 0.3초 뒤에 준비 신호를 건다 — 그사이 `is_alive()` 는 거짓이다(검증자 재현 상태를 늘 만든다)."""
    real, n = threading._start_new_thread, {"k": 0}

    def start_new(fn, args, *rest):
        if not isinstance(getattr(fn, "__self__", None), RW.io.Sampler):
            return real(fn, args, *rest)
        n["k"] += 1
        if n["k"] != which:
            return real(fn, args, *rest)

        def late(*a):
            time.sleep(0.3)
            fn(*a)

        out = real(late, args, *rest)
        signal.raise_signal(signal.SIGINT)
        return out

    monkeypatch.setattr(threading, "_start_new_thread", start_new)


def _ctrl_c_before_trial_halt(monkeypatch) -> None:
    """합성 점검 표본(첫 Sampler)의 정지 신호를 처음 걸기 직전에 실제 Ctrl+C 신호(검증자 r1 F2 지점)."""
    real_init, n = RW.io.Sampler.__init__, {"made": 0, "set": 0}

    class Halt(threading.Event):
        def set(self) -> None:
            n["set"] += 1
            if n["set"] == 1:
                signal.raise_signal(signal.SIGINT)
            super().set()

    def init(self, *a, **k):
        real_init(self, *a, **k)
        n["made"] += 1
        if n["made"] == 1:
            self.halt = Halt()

    monkeypatch.setattr(RW.io.Sampler, "__init__", init)


@pytest.mark.parametrize("which", [1, 2])
def test_ctrl_c_while_sampler_thread_starts(
    packed, ollama, tools, tmp_path, monkeypatch, which
):
    """F1 — 합성 점검(1)은 시작을 마치고 모델을 부르기 전에 멈추고, 본 요약(2)은 지금처럼 미뤄 받은 원문을 쓴 뒤
    멈춘다. 둘 다 끝나면 표본 스레드 · 자식 생성이 없고 Ctrl+C 처리기는 원래대로다."""
    _cid, _bd, win = packed
    tools, calls = _counting(tools, tmp_path)
    handler, before = signal.getsignal(signal.SIGINT), _samplers()
    _ctrl_c_when_sampler_thread_made(monkeypatch, which)
    with pytest.raises(KeyboardInterrupt):
        run_win(win, ollama, tools)
    monkeypatch.undo()
    _settled(before, calls)
    assert signal.getsignal(signal.SIGINT) is handler
    assert result(win)["status"] == RW.INTERRUPTED
    assert _chats(ollama) == (0 if which == 1 else 3)
    assert (win / "result_1" / RW.MAIN_RAW).exists() == (which == 2)


@pytest.mark.parametrize("first", ["call_interrupted", "normal_stop"])
def test_ctrl_c_while_trial_sampler_stops(
    packed, ollama, tools, tmp_path, monkeypatch, first
):
    """F2 — 합성 점검 표본에 정지 신호를 걸기 직전 Ctrl+C. 호출 중 중단 뒤 정리 중이면 정리를 끝내고 원래 중단
    그대로 · 정상 멈춤 중이면 받은 값을 다 쓴 뒤 멈춘다. 끝나면 표본 스레드 · 자식 생성이 없다."""
    _cid, _bd, win = packed
    tools, calls = _counting(tools, tmp_path)
    real_chat, n = RW.io.Ollama.chat, {"k": 0}

    def chat(self, body):
        n["k"] += 1
        if first == "call_interrupted" and n["k"] == 1:
            raise KeyboardInterrupt
        return real_chat(self, body)

    monkeypatch.setattr(RW.io.Ollama, "chat", chat)
    _ctrl_c_before_trial_halt(monkeypatch)
    handler, before = signal.getsignal(signal.SIGINT), _samplers()
    with pytest.raises(KeyboardInterrupt):
        run_win(win, ollama, tools)
    monkeypatch.undo()
    _settled(before, calls)
    assert signal.getsignal(signal.SIGINT) is handler
    res = result(win)
    received = first == "normal_stop"
    assert res["status"] == RW.INTERRUPTED and _chats(ollama) == int(received)
    assert ("ended_at" in res["trial"]) == received
    assert ("gpu_samples" in res["trial"]) == received


def _trial_call_line() -> int:
    """generate 안 모델 호출 줄(코드에서 읽음)."""
    src, first = inspect.getsourcelines(RW.generate)
    return first + next(i for i, s in enumerate(src) if "ol.chat(" in s)


def _ctrl_c_at_trial_line(target: int):
    """합성 점검 generate(첫 호출)에서 target 줄을 실행하기 직전에 실제 Ctrl+C 신호(검증자 r2 F3 지점).

    모델 호출 줄까지 실제로 지나간 줄 번호도 적는다(다음 시험 지점)."""
    code, hi = RW.generate.__code__, _trial_call_line()
    st = {"calls": 0, "fired": False, "seen": []}

    def local(frame, event, arg):
        if event == "line" and frame.f_lineno <= hi:
            st["seen"].append(frame.f_lineno)
            if frame.f_lineno == target and not st["fired"]:
                st["fired"] = True
                signal.raise_signal(signal.SIGINT)
        return local

    def glob(frame, event, arg):
        if event == "call" and frame.f_code is code:
            st["calls"] += 1
            return local if st["calls"] == 1 else None
        return None

    return glob, st


def test_ctrl_c_before_trial_call_sends_no_request(packed, ollama, tools, tmp_path):
    """F3 — 합성 점검에서 모델을 부르기 전 어느 줄에서 누른 Ctrl+C 도 그 요청을 막는다(요청 0 · 받은 값 없음 ·
    표본 스레드 0 · Ctrl+C 처리기 원래대로). 모델 호출 줄부터 누르고, 그 전까지 실제로 지나간 줄을 하나씩 다 누른다."""
    _cid, bd, _win = packed
    tools, calls = _counting(tools, tmp_path)
    handler, before, prev = signal.getsignal(signal.SIGINT), _samplers(), sys.gettrace()
    hi = _trial_call_line()
    targets, k = [hi], 0
    while k < len(targets):
        line, win = targets[k], M.unzip(bd, tmp_path / f"win_{k}")
        tracer, st = _ctrl_c_at_trial_line(line)
        sent = _chats(ollama)
        sys.settrace(tracer)
        try:
            with pytest.raises(KeyboardInterrupt):
                run_win(win, ollama, tools)
        finally:
            sys.settrace(prev)
        if k == 0:
            targets += sorted(set(st["seen"]) - {hi})
        assert st["fired"] and _chats(ollama) == sent, line
        assert not _samplers() - before, line
        assert signal.getsignal(signal.SIGINT) is handler, line
        res = result(win)
        assert res["status"] == RW.INTERRUPTED and "ended_at" not in res["trial"], line
        k += 1
    assert len(targets) > 5
    _settled(before, calls)


def test_ctrl_c_during_trial_call_still_stops_at_once(
    packed, ollama, tools, tmp_path, monkeypatch
):
    """합성 점검 모델 호출 중 실제 Ctrl+C 는 지금처럼 바로 끊는다(모델 요청 0 · 받은 값 없음) — 표본은 멈춘다."""
    _cid, _bd, win = packed
    tools, calls = _counting(tools, tmp_path)
    real_chat = RW.io.Ollama.chat

    def chat(self, body):
        signal.raise_signal(signal.SIGINT)
        return real_chat(self, body)

    monkeypatch.setattr(RW.io.Ollama, "chat", chat)
    handler, before = signal.getsignal(signal.SIGINT), _samplers()
    with pytest.raises(KeyboardInterrupt):
        run_win(win, ollama, tools)
    monkeypatch.undo()
    _settled(before, calls)
    assert signal.getsignal(signal.SIGINT) is handler
    res = result(win)
    assert res["status"] == RW.INTERRUPTED and _chats(ollama) == 0
    assert "ended_at" not in res["trial"] and "gpu_samples" not in res["trial"]


@pytest.mark.parametrize("interrupt", [False, True])
def test_stuck_sampler_is_waited_once_per_call(
    packed, ollama, tools, monkeypatch, interrupt
):
    """표본이 nvidia-smi 에서 멈춰 join 이 시간을 넘겨도 한 번 부를 때 한 번만 기다린다(종료 시간 계약 그대로)
    · 중단이면 그 한 번 뒤 중단으로 끝난다. 풀어 주면 스레드는 halt 를 보고 스스로 끝난다."""
    _cid, _bd, win = packed
    gate, stuck, n, finished = threading.Event(), {"on": False}, {"k": 0}, []
    real_chat, real_gs = RW.io.Ollama.chat, RW.io.gpu_sample
    real_finish, real_join = RW.io.Sampler.finish, threading.Thread.join

    def chat(self, body):
        n["k"] += 1
        # 토큰 세기부터 — 합성 점검 표본은 이미 멈춤 · 본 요약 표본이 nvidia-smi 에서 멈춰 있게
        stuck["on"] = stuck["on"] or n["k"] == 2
        if interrupt and n["k"] == 3:
            raise KeyboardInterrupt
        return real_chat(self, body)

    def gpu_sample(smi):
        if stuck["on"]:
            gate.wait(20)
        return real_gs(smi)

    def finish(self):
        finished.append(self)
        return real_finish(self)

    monkeypatch.setattr(RW.io.Ollama, "chat", chat)
    monkeypatch.setattr(RW.io, "gpu_sample", gpu_sample)
    monkeypatch.setattr(RW.io.Sampler, "finish", finish)
    monkeypatch.setattr(
        RW.io.Sampler, "join", lambda s, timeout=None: real_join(s, 0.2)
    )
    before = _samplers()
    if interrupt:
        with pytest.raises(KeyboardInterrupt):
            run_win(win, ollama, tools)
    else:
        run_win(win, ollama, tools)
        assert "gpu_samples" in result(win)["main"]  # 정상 경로 — 받은 뒤 한 번 멈춤
    left = _samplers() - before
    assert len(finished) == 2 and left and all(t.halt.is_set() for t in left)
    gate.set()
    for t in left:
        real_join(t, 5)
    assert not _samplers() - before
