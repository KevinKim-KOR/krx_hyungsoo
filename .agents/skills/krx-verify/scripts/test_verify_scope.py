"""임시 Git 저장소만 사용하는 검증 도구·훅 시험."""

from contextlib import ExitStack, contextmanager
from functools import partial
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import verify_scope as scope

TOOL_ROOT = Path(__file__).resolve().parents[4]
CALENDAR = "state/market_meta/krx_trading_days_2027.csv"
CALENDAR_BYTES = b"date,source\r\n2027-01-04,USER_CONFIRMED\r\n"
EXCLUDED_CHANGE = ": 읽기 제외된 변경 또는 입력"
records_calendar = unittest.skipUnless(
    scope.NO_FOLLOW, "링크 없이 여는 기능이 없는 환경은 거래일 파일을 기록하지 않음"
)
SPEC = importlib.util.spec_from_file_location(
    "krx_verify_hook", TOOL_ROOT / ".codex/hooks/krx_verify.py"
)
hook = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(hook)


class VerificationToolsTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="krx-verify-test-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name).resolve()
        self.repo = self.directory / "repo"
        self.repo.mkdir()
        self.storage = self.directory / "evidence"
        self.path = scope.record_path(self.repo, "session-a", self.storage)
        self.command("init", "-q")
        self.command("config", "user.name", "검증 도구 시험")
        self.command("config", "user.email", "verify-test@example.invalid")
        self.command("config", "core.hooksPath", str(self.directory / "empty-hooks"))
        self.command("config", "core.autocrlf", "false")
        self.write("app/example.py", "answer = 1\n")
        self.write("docs/result.md", "줄 수: 1\n")
        self.command("add", "app/example.py", "docs/result.md")
        self.command("commit", "-qm", "시험용 기준")

    def command(self, *arguments):
        subprocess.run(
            ["git", "-C", str(self.repo), *arguments],
            check=True,
            capture_output=True,
            timeout=10,
        )

    def move_head_only(self):
        """stage와 작업 파일은 그대로 두고 HEAD 커밋만 바꾼다."""
        self.command("commit", "-q", "--amend", "--only", "-m", "바뀐 설명")

    def write(self, relative, text):
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def begin(self):
        return scope.start(self.repo, self.path, ["docs/result.md"])

    def stop(self, message="종합 판정: VERIFIED", **extra):
        payload = {
            "hook_event_name": "Stop",
            "session_id": "session-a",
            "cwd": str(self.repo),
            "last_assistant_message": message,
            "stop_hook_active": False,
        }
        payload.update(extra)
        return hook.evaluate(payload, self.repo, self.storage)

    def test_staged_and_worktree_are_measured_separately(self):
        self.write("app/example.py", "answer = 2\n")
        self.command("add", "app/example.py")
        self.write("app/example.py", "answer = 3\n")
        record = self.begin()
        facts = record["snapshot"]["files"]["app/example.py"]
        self.assertEqual(facts["status"], "MM")
        self.assertEqual(facts["file"]["lines"], 1)
        self.assertTrue(facts["index"])
        self.assertEqual(
            record["snapshot"]["totals"], {"staged": 1, "unstaged": 1, "untracked": 0}
        )

    def test_clean_source_becoming_modified_is_detected(self):
        self.begin()
        self.write("app/example.py", "answer = 2\n")
        self.assertEqual(scope.check(self.repo, self.path)[2], ["app/example.py"])
        with self.assertRaises(scope.ScopeError):
            scope.finish(self.repo, self.path, "VERIFIED")

    def test_only_staging_changes_also_invalidate_the_scope(self):
        self.write("app/example.py", "answer = 2\n")
        self.begin()
        self.command("add", "app/example.py")
        self.assertEqual(scope.check(self.repo, self.path)[2], ["app/example.py"])

    def test_head_change_is_detected(self):
        self.begin()
        self.command("commit", "--allow-empty", "-qm", "시험 HEAD 변경")
        self.assertIn("HEAD 변경", scope.check(self.repo, self.path)[2])

    def test_new_untracked_source_is_detected(self):
        self.begin()
        self.write("app/new.py", "answer = 2\n")
        self.assertEqual(scope.check(self.repo, self.path)[2], ["app/new.py"])

    def test_rename_with_spaces_keeps_destination_and_origin(self):
        self.command("mv", "app/example.py", "app/renamed file.py")
        snapshot = self.begin()["snapshot"]
        self.assertEqual(
            snapshot["files"]["app/renamed file.py"]["from"], "app/example.py"
        )
        self.assertEqual(snapshot["totals"]["staged"], 1)

    def test_tracked_deletion_is_included(self):
        self.command("rm", "app/example.py")
        self.assertTrue(
            self.begin()["snapshot"]["files"]["app/example.py"]["file"]["deleted"]
        )

    def test_line_count_uses_wc_l_convention(self):
        self.write("app/example.py", "first\nsecond")
        self.assertEqual(
            self.begin()["snapshot"]["files"]["app/example.py"]["file"]["lines"], 1
        )

    def test_document_correction_is_explicitly_accepted(self):
        self.begin()
        self.write("docs/result.md", "줄 수: 2\n")
        with self.assertRaises(scope.ScopeError):
            scope.finish(self.repo, self.path, "VERIFIED")
        record = scope.finish(
            self.repo, self.path, "VERIFIED", ["docs/result.md"], "줄 수 실측 정정"
        )
        self.assertEqual(
            record["doc_corrections"], {"docs/result.md": "줄 수 실측 정정"}
        )
        self.assertEqual(scope.check(self.repo, self.path)[2], [])

    def test_document_correction_cannot_accept_code(self):
        self.write("app/example.py", "answer = 2\n")
        self.begin()
        self.write("app/example.py", "answer = 3\n")
        with self.assertRaises(scope.ScopeError):
            scope.finish(self.repo, self.path, "VERIFIED", ["app/example.py"], "정정")

    def test_document_correction_requires_reason(self):
        self.begin()
        self.write("docs/result.md", "줄 수: 2\n")
        with self.assertRaises(scope.ScopeError):
            scope.finish(self.repo, self.path, "VERIFIED", ["docs/result.md"])

    def test_new_document_is_not_an_existing_document_correction(self):
        self.begin()
        self.write("docs/new.md", "새 문서\n")
        with self.assertRaises(scope.ScopeError):
            scope.finish(self.repo, self.path, "VERIFIED", ["docs/new.md"], "정정")

    def test_document_deletion_cannot_be_accepted(self):
        self.begin()
        self.command("rm", "docs/result.md")
        with self.assertRaises(scope.ScopeError):
            scope.finish(self.repo, self.path, "VERIFIED", ["docs/result.md"], "정정")

    def test_active_record_cannot_be_silently_overwritten(self):
        self.begin()
        with self.assertRaises(scope.ScopeError):
            self.begin()
        scope.finish(self.repo, self.path, "BLOCKED")
        self.assertEqual(self.begin()["phase"], "verifying")

    def test_no_record_and_missing_input_are_explicit_errors(self):
        with self.assertRaises(scope.ScopeError):
            scope.check(self.repo, self.path)
        with self.assertRaises(scope.ScopeError):
            scope.start(self.repo, self.path, ["docs/missing.md"])
        with self.assertRaises(scope.ScopeError):
            scope.start(self.repo, self.path, [])

    def test_live_and_user_files_are_never_opened(self):
        forbidden = [
            "state/live.sqlite",
            "logs/runtime.log",
            "znotes/note.txt",
            ".env",
            scope.USER_DOCUMENT,
        ]
        for name in forbidden:
            self.write(name, "읽으면 안 되는 시험 값\n")
        original = Path.read_bytes

        def guarded_read(path):
            if path.relative_to(self.repo).as_posix() in forbidden:
                raise AssertionError("금지 파일 내용 접근")
            return original(path)

        with patch.object(Path, "read_bytes", guarded_read):
            record = self.begin()
        for name in forbidden:
            self.assertNotIn(name, record["snapshot"]["files"])
        self.assertEqual(record["snapshot"]["problems"], [])

    def test_changed_tracked_live_file_blocks_pass_without_reading_it(self):
        self.write("state/fixture.txt", "원본\n")
        self.command("add", "state/fixture.txt")
        self.command("commit", "-qm", "시험 추적 파일")
        self.write("state/fixture.txt", "변경\n")
        self.assertTrue(self.begin()["snapshot"]["problems"])
        with self.assertRaises(scope.ScopeError):
            scope.finish(self.repo, self.path, "VERIFIED")

    def write_bytes(self, relative, content):
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    @contextmanager
    def opened_files(self):
        """실제로 열린 일반 파일의 (장치, inode)를 모은다."""
        opened, original_open, original_os_open = set(), io.open, os.open
        original_fstat = os.fstat

        def note(descriptor):
            facts = original_fstat(descriptor)
            if stat.S_ISREG(facts.st_mode):
                opened.add((facts.st_dev, facts.st_ino))

        def noted_open(file, *args, **kwargs):
            handle = original_open(file, *args, **kwargs)
            if not isinstance(file, int) and "r" in (args[0] if args else "r"):
                note(handle.fileno())
            return handle

        def noted_os_open(*args, **kwargs):
            descriptor = original_os_open(*args, **kwargs)
            note(descriptor)
            return descriptor

        with patch("io.open", noted_open), patch("builtins.open", noted_open):
            with patch("os.open", noted_os_open):
                yield opened

    @contextmanager
    def reading_guard(self, forbidden):
        """금지 파일을 열거나 Git으로 내용을 꺼내면 실패하게 한다."""
        paths = {os.fspath(self.repo / name) for name in forbidden}
        # 어떤 경로로 열어도 잡도록 실제 파일(장치·inode)로 비교한다.
        targets = {
            (facts.st_dev, facts.st_ino)
            for facts in (os.stat(path) for path in paths if os.path.isfile(path))
        }
        original_open, original_os_open, original_git = io.open, os.open, scope.git
        original_fstat = os.fstat

        def forbidden_target(descriptor):
            facts = original_fstat(descriptor)
            return (facts.st_dev, facts.st_ino) in targets

        def guarded_open(file, *args, **kwargs):
            handle = original_open(file, *args, **kwargs)
            if not isinstance(file, int) and forbidden_target(handle.fileno()):
                handle.close()
                raise AssertionError("금지 파일 열기: " + os.fspath(file))
            return handle

        def guarded_os_open(file, *args, **kwargs):
            descriptor = original_os_open(file, *args, **kwargs)
            if forbidden_target(descriptor):
                os.close(descriptor)
                raise AssertionError("금지 파일 열기: " + os.fspath(file))
            return descriptor

        def guarded_git(repo, *args):
            command = next(value for value in args if not value.startswith("-"))
            if command not in {"status", "ls-files", "diff", "rev-parse"}:
                raise AssertionError("Git으로 내용 접근: " + " ".join(args))
            if command == "diff" and "--name-only" not in args:
                raise AssertionError("Git으로 내용 접근: " + " ".join(args))
            return original_git(repo, *args)

        with patch("io.open", guarded_open), patch("builtins.open", guarded_open):
            with patch("os.open", guarded_os_open):
                with patch.object(scope, "git", guarded_git):
                    yield

    def capture_without_reading(self, forbidden):
        with self.reading_guard(forbidden):
            return scope.capture(self.repo, [])

    def assert_pass_refused(self):
        self.begin()
        with self.assertRaises(scope.ScopeError):
            scope.finish(self.repo, self.path, "VERIFIED")
        scope.finish(self.repo, self.path, "BLOCKED")

    @records_calendar
    def test_submitted_yearly_calendars_are_recorded_and_can_pass(self):
        expected, blobs = {}, {}
        for year in ("1999", "2027", "2031"):
            name = f"state/market_meta/krx_trading_days_{year}.csv"
            content = b"date\r\n" + year.encode() + b"-01-04\r\n\xff"
            self.write_bytes(name, content)
            self.command("add", name)
            expected[name] = (hashlib.sha256(content).hexdigest(), len(content))
            header = b"blob " + str(len(content)).encode() + b"\0"
            blobs[name] = hashlib.sha1(header + content).hexdigest()
        snapshot = self.begin()["snapshot"]
        for name, (digest, size) in expected.items():
            facts = snapshot["files"][name]
            self.assertEqual(facts["file"], {"sha256": digest, "bytes": size})
            self.assertEqual(facts["status"], "A ")
            self.assertEqual(facts["index"], [f"100644 {blobs[name]} 0"])
            self.assertIn(name, snapshot["head_changes"])
        self.assertEqual((snapshot["omitted"], snapshot["problems"]), ([], []))
        record = scope.finish(self.repo, self.path, "VERIFIED")
        self.assertEqual(record["verdict"], "VERIFIED")
        self.assertEqual(self.stop(), {})

    @records_calendar
    def test_corrected_calendar_changes_the_recorded_hash(self):
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", CALENDAR)
        self.command("commit", "-qm", "시험 거래일 파일")
        self.assertNotIn(CALENDAR, scope.capture(self.repo, [])["files"])
        digests = []
        for content in (CALENDAR_BYTES + b"a", CALENDAR_BYTES + b"b"):
            self.write_bytes(CALENDAR, content)
            self.command("add", CALENDAR)
            facts = scope.capture(self.repo, [])["files"][CALENDAR]
            self.assertEqual(facts["status"], "M ")
            self.assertEqual(
                facts["file"]["sha256"], hashlib.sha256(content).hexdigest()
            )
            digests.append(facts["file"]["sha256"])
        self.assertNotEqual(*digests)

    @records_calendar
    def test_calendar_change_after_begin_is_detected(self):
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", CALENDAR)
        self.begin()
        self.write_bytes(CALENDAR, CALENDAR_BYTES + b"x")
        self.command("add", CALENDAR)
        self.assertEqual(scope.check(self.repo, self.path)[2], [CALENDAR])
        with self.assertRaises(scope.ScopeError):
            scope.finish(self.repo, self.path, "VERIFIED")

    @records_calendar
    def test_calendar_different_from_submission_blocks_until_resolved(self):
        mismatch = CALENDAR + ": 제출본(stage)과 작업 파일이 다름"
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", "--intent-to-add", CALENDAR)
        self.assertEqual(scope.capture(self.repo, [])["problems"], [mismatch])
        self.command("add", CALENDAR)
        self.assertEqual(scope.capture(self.repo, [])["problems"], [])
        self.write_bytes(CALENDAR, CALENDAR_BYTES + b"x")
        self.assertEqual(scope.capture(self.repo, [])["problems"], [mismatch])
        self.assert_pass_refused()
        # Git 상태에 드러나지 않는 차이도 바이트로 잡는다.
        self.command("update-index", "--assume-unchanged", CALENDAR)
        self.assertEqual(scope.status_entries(self.repo)[CALENDAR]["status"], "A ")
        self.assertEqual(scope.capture(self.repo, [])["problems"], [mismatch])
        self.command("update-index", "--no-assume-unchanged", CALENDAR)
        self.command("add", CALENDAR)
        self.assertEqual(scope.capture(self.repo, [])["problems"], [])

    @unittest.skipIf(os.name == "nt", "Windows 실행 권한 표시에 의존하지 않음")
    def test_calendar_mode_different_from_submission_blocks(self):
        self.command("config", "core.fileMode", "true")
        path = self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", CALENDAR)
        path.chmod(0o755)
        self.assertEqual(scope.status_entries(self.repo)[CALENDAR]["status"], "AM")
        self.assertTrue(scope.capture(self.repo, [])["problems"])

    @records_calendar
    def test_other_excluded_paths_stay_blocked_without_reading(self):
        forbidden = [
            ".env",
            "state/market/market_data.sqlite",
            "state/market_meta/krx_etf_basic_20260927.csv",
            "state/market_meta/krx_trading_days_2027.csv-wal",
            "state/market_meta/krx_trading_days_2027.csv.bak",
            "state/market_meta/nyse_holidays_2027.csv",
            "state/three_push/previews/holdings_selection_preview_latest.json",
            "x/state/market_meta/krx_trading_days_2027.csv",
            # 비슷한 이름 · 다른 폴더 · 잘못된 연도
            "state/krx_trading_days_2027.csv",
            "state/market/krx_trading_days_2027.csv",
            "state/market_meta/krx_trading_days_.csv",
            "state/market_meta/krx_trading_days_20270.csv",
            "state/market_meta/krx_trading_days_202a.csv",
            "state/market_meta/krx_trading_days_227.csv",
            "state/market_meta/krx_trading_days_٢٠٢٧.csv",
            "state/market_meta/krx_trading_days_2028.CSV",
            "state/market_meta/krx_trading_days_2028_csv",
            "state/market_meta/my_krx_trading_days_2028.csv",
            "state/market_meta/old/krx_trading_days_2028.csv",
        ]
        if os.name != "nt":
            forbidden.append("state/market_meta/krx_trading_days_2029.csv\n")
        for name in forbidden:
            self.write(name, "읽으면 안 되는 시험 값\n")
            self.command("add", "-f", "--", name)
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", CALENDAR)
        snapshot = self.capture_without_reading(forbidden)
        self.assertEqual(list(snapshot["files"]), [CALENDAR])
        self.assertEqual(snapshot["omitted"], sorted(forbidden))
        self.assertEqual(
            snapshot["problems"], [name + EXCLUDED_CHANGE for name in sorted(forbidden)]
        )
        self.assertEqual(snapshot["head_changes"], [CALENDAR])
        self.assert_pass_refused()

    def test_untracked_or_unchanged_calendar_is_not_read(self):
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        snapshot = self.capture_without_reading([CALENDAR])
        self.assertEqual((snapshot["files"], snapshot["omitted"]), ({}, [CALENDAR]))
        self.command("add", CALENDAR)
        self.command("commit", "-qm", "시험 거래일 파일")
        snapshot = self.capture_without_reading([CALENDAR])
        self.assertEqual((snapshot["files"], snapshot["omitted"]), ({}, []))
        # 변경이 없는 파일은 입력으로 지정해도 예외가 아니다.
        snapshot = scope.capture(self.repo, [CALENDAR])
        self.assertEqual(
            (snapshot["files"], snapshot["problems"]),
            ({}, [CALENDAR + EXCLUDED_CHANGE]),
        )
        with self.assertRaises(scope.ScopeError):
            scope.start(self.repo, self.path, [CALENDAR])

    @unittest.skipIf(os.name == "nt", "Windows 심볼릭 링크 생성 권한에 의존하지 않음")
    def test_symlinked_calendar_keeps_the_existing_block(self):
        outside = self.directory / "outside"
        outside.mkdir()
        target = outside / Path(CALENDAR).name
        target.write_bytes(CALENDAR_BYTES)
        path = self.repo / CALENDAR
        blocked = [CALENDAR + EXCLUDED_CHANGE]

        path.parent.mkdir(parents=True)
        path.symlink_to(target)
        self.command("add", CALENDAR)
        with self.subTest("링크를 stage"):
            snapshot = self.capture_without_reading([CALENDAR])
            self.assertEqual((snapshot["files"], snapshot["problems"]), ({}, blocked))
        path.unlink()
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        with self.subTest("링크를 stage한 뒤 일반 파일로 교체"):
            snapshot = self.capture_without_reading([CALENDAR])
            self.assertEqual((snapshot["files"], snapshot["problems"]), ({}, blocked))
        self.command("add", CALENDAR)
        path.unlink()
        path.symlink_to(target)
        with self.subTest("stage 뒤 파일을 링크로 교체"):
            snapshot = self.capture_without_reading([CALENDAR])
            self.assertEqual((snapshot["files"], snapshot["problems"]), ({}, blocked))
        for parent in (path.parent, path.parent.parent):
            with self.subTest("상위 폴더 링크", parent=parent.name):
                shutil.rmtree(self.repo / "state")
                mirror = outside / parent.name
                inner = mirror / path.relative_to(parent)
                inner.parent.mkdir(parents=True, exist_ok=True)
                inner.write_bytes(CALENDAR_BYTES)
                parent.parent.mkdir(parents=True, exist_ok=True)
                parent.symlink_to(mirror, target_is_directory=True)
                snapshot = self.capture_without_reading([CALENDAR])
                self.assertNotIn(CALENDAR, snapshot["files"])
                self.assertIn(blocked[0], snapshot["problems"])
                parent.unlink()
                (self.repo / "state").mkdir(exist_ok=True)

    @records_calendar
    def test_replaced_git_object_cannot_hide_a_different_submission(self):
        other = CALENDAR_BYTES + b"x"
        self.write_bytes(CALENDAR, other)
        self.command("add", CALENDAR)
        fake = scope.capture(self.repo, [])["files"][CALENDAR]["index"][0].split()[1]
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", CALENDAR)
        real = scope.capture(self.repo, [])["files"][CALENDAR]["index"][0].split()[1]
        self.command("replace", real, fake)
        self.assertEqual(scope.capture(self.repo, [])["problems"], [])
        self.command("update-index", "--assume-unchanged", CALENDAR)
        self.write_bytes(CALENDAR, other)
        self.assertEqual(scope.status_entries(self.repo)[CALENDAR]["status"], "A ")
        self.assertTrue(scope.capture(self.repo, [])["problems"])
        self.assert_pass_refused()

    def finish_with_change(self, moment, change):
        """finish가 파일·Git에 접근하는 moment번째 순간 직전에 change를 실행한다.

        돌려주는 값: 접근 횟수, 통과 기록이 남았는지, 변경 전에 이미 저장됐는지.
        통과 기록이 없으면 반드시 오류로 끝나야 한다.
        """
        count, saved_before_change = 0, False

        def wrap(original):
            def wrapped(*args, **kwargs):
                nonlocal count, saved_before_change
                count += 1
                if count == moment:
                    record = json.loads(self.path.read_text(encoding="utf-8"))
                    saved_before_change = record["phase"] == "finished"
                    change()
                return original(*args, **kwargs)

            return wrapped

        targets = [(os, "open"), (os, "fdopen"), (os, "replace"), (scope, "git")]
        with ExitStack() as stack:
            for owner, name in targets:
                stack.enter_context(
                    patch.object(owner, name, wrap(getattr(owner, name)))
                )
            try:
                scope.finish(self.repo, self.path, "VERIFIED")
                raised = False
            except scope.ScopeError:
                raised = True
        passed = scope.read_record(self.path)["phase"] == "finished"
        self.assertNotEqual(passed, raised)
        return count, passed, saved_before_change

    @records_calendar
    def test_change_before_the_record_is_saved_never_leaves_a_pass(self):
        other = "state/market_meta/krx_etf_basic_20260927.csv"
        path = self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.write(other, "원본\n")
        self.command("add", CALENDAR, other)
        self.command("commit", "-qm", "시험 추적 파일")
        base = scope.git(self.repo, "rev-parse", "HEAD").strip()
        outside, kept = self.directory / "outside", self.directory / "kept"
        target = outside / "copy.csv"
        submitted = CALENDAR_BYTES + b"2027-01-05,USER_CONFIRMED\r\n"
        path.write_bytes(submitted)
        self.command("add", CALENDAR)
        self.begin()
        begun = self.path.read_bytes()

        def prepare():
            shutil.rmtree(self.repo / "state", ignore_errors=True)
            shutil.rmtree(outside, ignore_errors=True)
            shutil.rmtree(kept, ignore_errors=True)
            kept.unlink(missing_ok=True)
            self.command("reset", "-q", "--hard", base)
            path.write_bytes(submitted)
            self.command("add", CALENDAR)
            self.path.write_bytes(begun)

        def link_to_moved(place):
            place.rename(kept)
            place.symlink_to(kept)

        def link_to_copy(place):
            nonlocal target
            place.rename(kept)
            target = outside / place.name / path.relative_to(place)
            target.parent.mkdir(parents=True)
            target.write_bytes(submitted)
            place.symlink_to(outside / place.name)

        def restage():
            path.write_bytes(submitted + b"x")
            self.command("add", CALENDAR)

        changes = {
            "작업 파일 수정": lambda: path.write_bytes(submitted + b"x"),
            "stage 해제": lambda: self.command("reset", "-q", CALENDAR),
            "다른 내용으로 다시 stage": restage,
            "제외 대상 추적 해제": lambda: self.command("rm", "-q", "--cached", other),
            "일반 파일 수정": lambda: self.write("app/example.py", "answer = 2\n"),
            "거래일까지 커밋": lambda: self.command("commit", "-qm", "끼어든 커밋"),
            "HEAD만 이동": self.move_head_only,
        }
        for place in (path, path.parent, path.parent.parent):
            for link in (link_to_moved, link_to_copy):
                changes[f"{place.name} {link.__name__}"] = partial(link, place)
        for label, change in changes.items():
            moment, late = 0, 0
            # 저장 전의 모든 순간과 저장 뒤의 처음 몇 순간을 확인한다.
            while late < 3:
                moment += 1
                with self.subTest(label, moment=moment):
                    prepare()
                    with self.opened_files() as opened:
                        count, passed, saved = self.finish_with_change(moment, change)
                    self.assertGreaterEqual(count, moment)
                    self.assertFalse(passed and not saved)
                    if target.exists():
                        facts = target.stat()
                        self.assertNotIn((facts.st_dev, facts.st_ino), opened)
                late += saved
            self.assertGreater(moment, 12)
        prepare()
        self.assertEqual(self.finish_with_change(0, None)[1], True)

    @records_calendar
    def test_new_calendar_unstaged_during_finish_never_leaves_a_pass(self):
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        saved, moment = False, 0
        while not saved:
            moment += 1
            self.command("add", CALENDAR)
            self.path.unlink(missing_ok=True)
            self.begin()
            _, passed, saved = self.finish_with_change(
                moment, lambda: self.command("rm", "-q", "--cached", CALENDAR)
            )
            self.assertFalse(passed and not saved, moment)
        self.assertGreater(moment, 12)

    @records_calendar
    def test_interrupted_finish_does_not_leave_a_new_pass(self):
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", CALENDAR)
        begun = self.begin()
        original = scope.capture
        # 두 번째 측정 때는 아직 통과 기록이 없고, 세 번째 때 멈추면 되돌린다.
        for stop, phase in ((2, "verifying"), (3, "finished")):
            calls = []

            def interrupt(*args):
                calls.append(args)
                if len(calls) == stop:
                    self.assertEqual(scope.read_record(self.path)["phase"], phase)
                    raise KeyboardInterrupt
                return original(*args)

            with self.subTest(stop=stop), patch.object(scope, "capture", interrupt):
                with self.assertRaises(KeyboardInterrupt):
                    scope.finish(self.repo, self.path, "VERIFIED")
                self.assertEqual(scope.read_record(self.path), begun)

    @records_calendar
    def test_every_kind_of_passing_finish_is_confirmed(self):
        doc = "docs/result.md"
        accepted = (["docs/result.md"], "줄 수 실측 정정")
        cases = [(verdict, (), False) for verdict in sorted(scope.PASS_VERDICTS)]
        cases += [("VERIFIED", accepted, False), ("VERIFIED", (), True)]
        original = scope.write_record
        for verdict, arguments, finished_before in cases:
            for again in ("stage 해제", "입력 문서 다시 수정", "HEAD만 이동"):
                with self.subTest(verdict, accepted=bool(arguments), change=again):
                    self.command("reset", "-q", "--hard")
                    self.write_bytes(CALENDAR, CALENDAR_BYTES)
                    self.command("add", CALENDAR)
                    self.path.unlink(missing_ok=True)
                    self.begin()
                    if finished_before:
                        scope.finish(self.repo, self.path, verdict)
                    if arguments:
                        self.write(doc, "줄 수: 2\n")
                    before = scope.read_record(self.path)
                    calls = []

                    def change_then_save(path, value):
                        if not calls:
                            if again == "stage 해제":
                                self.command("rm", "-q", "--cached", CALENDAR)
                            elif again == "HEAD만 이동":
                                self.move_head_only()
                            else:
                                self.write(doc, "줄 수: 3\n")
                        calls.append(value["phase"])
                        original(path, value)

                    with patch.object(scope, "write_record", change_then_save):
                        with self.assertRaises(scope.ScopeError):
                            scope.finish(self.repo, self.path, verdict, *arguments)
                    self.assertEqual(calls[0], "finished")
                    self.assertEqual(scope.read_record(self.path), before)

    @records_calendar
    def test_repository_folder_link_is_not_followed(self):
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        link = self.directory / "linked-repo"
        link.symlink_to(self.repo, target_is_directory=True)
        self.assertEqual(scope.read_without_links(self.repo, CALENDAR), CALENDAR_BYTES)
        self.assertIsNone(scope.read_without_links(link, CALENDAR))

    @records_calendar
    def test_calendar_in_sha256_repository_is_compared_with_its_blob(self):
        self.repo = self.directory / "sha256"
        self.repo.mkdir()
        try:
            self.command("init", "-q", "--object-format=sha256")
        except subprocess.CalledProcessError:
            self.skipTest("sha256 저장소를 지원하지 않는 Git")
        self.command("config", "user.name", "검증 도구 시험")
        self.command("config", "user.email", "verify-test@example.invalid")
        self.command("config", "core.autocrlf", "false")
        self.command("commit", "--allow-empty", "-qm", "시험용 기준")
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", CALENDAR)
        snapshot = scope.capture(self.repo, [])
        self.assertEqual(snapshot["problems"], [])
        self.assertEqual(len(snapshot["files"][CALENDAR]["index"][0].split()[1]), 64)

    def test_measurement_without_calendar_asks_git_the_same_as_before(self):
        self.write("app/example.py", "answer = 2\n")
        with patch.object(scope, "git", wraps=scope.git) as asked:
            scope.capture(self.repo, [])
        self.assertEqual(
            [call.args[1:] for call in asked.call_args_list],
            [
                ("status", "--porcelain=v1", "-z", "--untracked-files=all"),
                ("ls-files", "--stage", "-z"),
                ("rev-parse", "HEAD"),
                ("diff", "--name-only", "-z", "HEAD"),
            ],
        )

    def test_finish_without_calendar_measures_once_as_before(self):
        self.begin()
        with patch.object(scope, "capture", wraps=scope.capture) as measured:
            scope.finish(self.repo, self.path, "VERIFIED")
        self.assertEqual(measured.call_count, 1)

    def test_calendar_is_not_recorded_where_links_cannot_be_refused(self):
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", CALENDAR)
        with patch.object(scope, "NO_FOLLOW", False):
            snapshot = self.capture_without_reading([CALENDAR])
        self.assertEqual(snapshot["files"], {})
        self.assertEqual(snapshot["problems"], [CALENDAR + EXCLUDED_CHANGE])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "이름 있는 파이프가 있는 환경만 확인")
    def test_calendar_replaced_by_pipe_is_blocked_without_waiting(self):
        path = self.write_bytes(CALENDAR, b"")
        self.command("add", CALENDAR)
        path.unlink()
        os.mkfifo(path)
        snapshot = scope.capture(self.repo, [])
        self.assertNotIn(CALENDAR, snapshot["files"])
        self.assertTrue(snapshot["problems"])

    def test_deleted_calendar_keeps_the_existing_block(self):
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", CALENDAR)
        self.command("commit", "-qm", "시험 거래일 파일")
        self.command("rm", CALENDAR)
        self.assertEqual(
            scope.capture(self.repo, [])["problems"], [CALENDAR + EXCLUDED_CHANGE]
        )
        self.assert_pass_refused()

    @records_calendar
    def test_calendar_does_not_let_hidden_excluded_changes_pass(self):
        older = "state/market_meta/krx_trading_days_2026.csv"
        other = "state/market_meta/krx_etf_basic_20260927.csv"
        body = b"".join(b"2026-01-%02d,row\r\n" % day for day in range(1, 29))
        self.write_bytes(older, body)
        self.write_bytes(other, body[::-1])
        self.command("add", older, other)
        self.command("commit", "-qm", "시험 추적 파일")
        base = scope.git(self.repo, "rev-parse", "HEAD").strip()

        def reset():
            self.command("config", "--unset-all", "status.renames")
            self.command("reset", "-q", "--hard", base)
            self.command("clean", "-qfd")

        def submit(content=CALENDAR_BYTES):
            self.write_bytes(CALENDAR, content)
            self.command("add", CALENDAR)

        def untrack(name):
            self.command("rm", "-q", "--cached", name)
            submit()

        def move_out(name):
            self.command("mv", name, "app/moved.csv")
            submit()

        def move_in(name):
            self.command("mv", name, CALENDAR)

        def copy_and_move(name):
            self.command("config", "status.renames", "copies")
            content = (self.repo / name).read_bytes()
            self.command("rm", "-q", name)
            self.write_bytes("zz/later.csv", content)
            self.command("add", "zz/later.csv")
            submit(content)
            self.assertEqual(scope.status_entries(self.repo)[CALENDAR]["status"], "C ")

        for name in (older, other):
            for hide in (untrack, move_out, move_in, copy_and_move):
                with self.subTest(hide=hide.__name__, name=name):
                    self.command("config", "status.renames", "true")
                    hide(name)
                    snapshot = self.capture_without_reading([name])
                    self.assertIn(CALENDAR, snapshot["files"])
                    self.assertEqual(snapshot["problems"], [name + EXCLUDED_CHANGE])
                    self.assert_pass_refused()
                reset()

    @records_calendar
    def test_calendar_does_not_let_ignored_submodule_change_pass(self):
        nested = [
            "-C",
            "state/sub",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t.invalid",
        ]
        self.command("init", "-q", "state/sub")
        self.command(*nested, "commit", "--allow-empty", "-qm", "하위 기준")
        self.write(
            ".gitmodules",
            '[submodule "sub"]\n\tpath = state/sub\n\turl = ./sub\n\tignore = all\n',
        )
        self.command("add", "-f", ".gitmodules", "state/sub")
        self.command("commit", "-qm", "시험 하위 저장소")
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", CALENDAR)
        self.assertEqual(scope.capture(self.repo, [])["problems"], [])
        self.command(*nested, "commit", "--allow-empty", "-qm", "하위 이동")
        self.assertEqual(list(scope.status_entries(self.repo)), [CALENDAR])
        self.assertEqual(
            scope.capture(self.repo, [])["problems"], ["state/sub" + EXCLUDED_CHANGE]
        )
        self.assert_pass_refused()

    @records_calendar
    def test_calendar_does_not_let_replaced_head_hide_excluded_change(self):
        other = "state/market_meta/krx_etf_basic_20260927.csv"
        self.write(other, "원본\n")
        self.command("add", other)
        self.command("commit", "-qm", "시험 추적 파일")
        self.write(other, "변경\n")
        self.command("add", other)
        changed = scope.git(self.repo, "write-tree").strip()
        head = scope.git(self.repo, "rev-parse", "HEAD^{tree}").strip()
        self.command("replace", head, changed)
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", CALENDAR)
        self.assertEqual(list(scope.status_entries(self.repo)), [CALENDAR])
        snapshot = self.capture_without_reading([other])
        self.assertEqual(snapshot["problems"], [other + EXCLUDED_CHANGE])
        self.assert_pass_refused()

    @records_calendar
    def test_similar_ordinary_file_does_not_block_the_calendar(self):
        self.write_bytes("research/draft.csv", CALENDAR_BYTES)
        self.command("add", "research/draft.csv")
        self.command("commit", "-qm", "시험 초안")
        (self.repo / CALENDAR).parent.mkdir(parents=True)
        self.command("mv", "research/draft.csv", CALENDAR)
        snapshot = scope.capture(self.repo, [])
        self.assertEqual(snapshot["problems"], [])
        self.assertEqual(snapshot["files"][CALENDAR]["from"], "research/draft.csv")

    @unittest.skipIf(os.name == "nt", "Windows 실행 권한 표시에 의존하지 않음")
    def test_executable_regular_calendar_is_recorded(self):
        self.write_bytes(CALENDAR, CALENDAR_BYTES).chmod(0o755)
        self.command("add", CALENDAR)
        self.command("update-index", "--chmod=+x", CALENDAR)
        snapshot = scope.capture(self.repo, [])
        self.assertEqual(snapshot["problems"], [])
        self.assertTrue(snapshot["files"][CALENDAR]["index"][0].startswith("100755 "))

    @unittest.skipIf(
        os.name == "nt" or (hasattr(os, "getuid") and os.getuid() == 0),
        "읽기 권한을 막을 수 있는 환경에서만 확인",
    )
    def test_unreadable_calendar_can_still_be_recorded_as_blocked(self):
        folder = self.write_bytes(CALENDAR, CALENDAR_BYTES).parent
        self.command("add", CALENDAR)
        self.addCleanup(folder.chmod, 0o755)
        folder.chmod(0)
        self.assertIn(CALENDAR + EXCLUDED_CHANGE, self.begin()["snapshot"]["problems"])
        self.assertEqual(
            scope.finish(self.repo, self.path, "BLOCKED")["verdict"], "BLOCKED"
        )

    def test_conflicted_calendar_keeps_the_existing_block(self):
        self.write_bytes(CALENDAR, CALENDAR_BYTES)
        self.command("add", CALENDAR)
        self.command("commit", "-qm", "시험 거래일 파일")
        self.command("branch", "other")
        for branch, tail in ((None, b"a"), ("other", b"b")):
            if branch:
                self.command("checkout", "-q", branch)
            self.write_bytes(CALENDAR, CALENDAR_BYTES + tail)
            self.command("commit", "-qam", "시험 갈래")
        with self.assertRaises(subprocess.CalledProcessError):
            self.command("merge", "-")
        self.assertEqual(scope.status_entries(self.repo)[CALENDAR]["status"], "UU")
        snapshot = self.capture_without_reading([CALENDAR])
        self.assertEqual(snapshot["problems"], [CALENDAR + EXCLUDED_CHANGE])
        # 한쪽 단계만 남은 충돌도 같다.
        blob = scope.git(self.repo, "rev-parse", "HEAD:" + CALENDAR).strip()
        for stage in ("2", "3"):
            self.command("rm", "-q", "--cached", "-f", CALENDAR)
            subprocess.run(
                ["git", "-C", str(self.repo), "update-index", "--index-info"],
                input=f"100644 {blob} {stage}\t{CALENDAR}\n".encode(),
                check=True,
                capture_output=True,
                timeout=10,
            )
            snapshot = self.capture_without_reading([CALENDAR])
            self.assertEqual(snapshot["problems"], [CALENDAR + EXCLUDED_CHANGE])

    def test_user_owned_document_in_index_blocks_pass_without_reading_it(self):
        self.write(scope.USER_DOCUMENT, "사용자 소유 시험 문서\n")
        self.command("add", scope.USER_DOCUMENT)
        original = Path.read_bytes

        def guarded_read(path):
            if path == self.repo / scope.USER_DOCUMENT:
                raise AssertionError("사용자 문서 내용 접근")
            return original(path)

        with patch.object(Path, "read_bytes", guarded_read):
            self.assertTrue(self.begin()["snapshot"]["problems"])
            with self.assertRaises(scope.ScopeError):
                scope.finish(self.repo, self.path, "VERIFIED")

    def test_forbidden_input_and_traversal_are_refused(self):
        for name in (".env", scope.USER_DOCUMENT, "../outside.md", "/etc/passwd"):
            with self.subTest(name=name), self.assertRaises(scope.ScopeError):
                scope.start(self.repo, self.path, [name])

    @unittest.skipIf(os.name == "nt", "Windows 심볼릭 링크 생성 권한에 의존하지 않음")
    def test_symlink_file_and_directory_do_not_expose_the_target(self):
        secret = self.directory / "secret.txt"
        secret.write_text("읽으면 안 됨", encoding="utf-8")
        (self.repo / "app/link.py").symlink_to(secret)
        (self.repo / "linked").symlink_to(self.directory, target_is_directory=True)
        self.assertIn("problem", scope.file_facts(self.repo, "app/link.py"))
        self.assertIn("problem", scope.file_facts(self.repo, "linked/secret.txt"))

    def test_private_evidence_is_outside_repo_and_session_scoped(self):
        self.begin()
        other = scope.record_path(self.repo, "session-b", self.storage)
        self.assertIsNone(scope.read_record(other))
        self.assertFalse(self.path.is_relative_to(self.repo))
        if os.name != "nt":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        with self.assertRaises(scope.ScopeError):
            scope.record_path(self.repo, "session-a", self.repo / "evidence")
        with self.assertRaises(scope.ScopeError):
            scope.record_path(self.repo, "", self.storage)

    def test_corrupt_record_is_not_treated_as_missing(self):
        self.begin()
        self.path.write_text("invalid-json", encoding="utf-8")
        with self.assertRaises(scope.ScopeError):
            scope.read_record(self.path)

    def test_structurally_invalid_json_is_not_accepted(self):
        self.begin()
        self.path.write_text('{"phase":"verifying","inputs":[]}', encoding="utf-8")
        with self.assertRaises(scope.ScopeError):
            scope.read_record(self.path)

    def test_untracked_source_is_reported_as_not_deliverable(self):
        self.write("app/new.py", "answer = 2\n")
        self.assertIn("Git 비추적", " ".join(self.begin()["snapshot"]["problems"]))
        with self.assertRaises(scope.ScopeError):
            scope.finish(self.repo, self.path, "VERIFIED")

    def test_unresolved_merge_cannot_be_recorded_as_verified(self):
        original = scope.git

        def with_conflict(repo, *args):
            if args[:1] == ("status",):
                return "UU app/example.py\0"
            return original(repo, *args)

        with patch.object(scope, "git", with_conflict):
            self.assertIn("병합 충돌", " ".join(self.begin()["snapshot"]["problems"]))
            with self.assertRaises(scope.ScopeError):
                scope.finish(self.repo, self.path, "VERIFIED")

    def test_configured_commands_run_the_same_hook(self):
        config = json.loads(
            (TOOL_ROOT / ".codex/hooks.json").read_text(encoding="utf-8")
        )
        payload = json.dumps(
            {"hook_event_name": "SessionStart", "session_id": "session-a"}
        )
        for event in ("SessionStart", "Stop"):
            entry = config["hooks"][event][0]["hooks"][0]
            self.assertEqual(entry["type"], "command")
            self.assertLessEqual(entry["timeout"], 10)
            command = entry["command"].replace(
                "$(git rev-parse --show-toplevel)", str(TOOL_ROOT)
            )
            mac_result = subprocess.run(
                command,
                shell=True,
                input=payload,
                text=True,
                capture_output=True,
                timeout=10,
            )
            self.assertEqual(mac_result.returncode, 0, mac_result.stderr)
            expected = json.loads(mac_result.stdout)
            windows_argv = shlex.split(entry["commandWindows"])
            windows_argv[0] = sys.executable
            windows_argv[2] = windows_argv[2].replace(
                "root = subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], "
                "text=True).strip()",
                "root = " + repr(str(TOOL_ROOT)),
            )
            # Windows용 Python 인자를 확인한다. Windows 셸 실행 검사는 아니다.
            windows_result = subprocess.run(
                windows_argv, input=payload, text=True, capture_output=True, timeout=10
            )
            self.assertEqual(windows_result.returncode, 0, windows_result.stderr)
            self.assertEqual(json.loads(windows_result.stdout), expected)

    def test_hook_does_not_affect_ordinary_answers(self):
        self.begin()
        self.write("app/example.py", "answer = 2\n")
        self.assertEqual(self.stop("질문에 대한 일반 답변입니다."), {})
        self.assertEqual(self.stop("다음 단계에서 VERIFIED 여부를 확인합니다."), {})
        self.assertEqual(self.stop("종합 판정: REJECTED"), {})

    def test_hook_does_not_activate_for_unstarted_or_other_sessions(self):
        self.assertEqual(self.stop(), {})
        self.begin()
        self.assertEqual(self.stop(session_id="session-b"), {})

    def test_hook_requires_finished_record_for_pass_report(self):
        self.begin()
        self.assertEqual(self.stop()["decision"], "block")
        scope.finish(self.repo, self.path, "VERIFIED")
        self.assertEqual(self.stop(), {})

    def test_hook_checks_final_report_matches_record(self):
        self.begin()
        scope.finish(self.repo, self.path, "VERIFIED_WITH_NOTES")
        self.assertEqual(self.stop()["decision"], "block")
        self.assertEqual(self.stop("**VERIFIED_WITH_NOTES**"), {})

    def test_hook_catches_source_change_after_finish(self):
        self.begin()
        scope.finish(self.repo, self.path, "VERIFIED")
        self.write("app/example.py", "answer = 2\n")
        result = self.stop()
        self.assertEqual(result["decision"], "block")
        self.assertIn("app/example.py", result["reason"])

    def test_hook_does_not_loop_on_its_own_continuation(self):
        self.begin()
        self.assertEqual(self.stop(stop_hook_active=True), {})

    def test_session_start_only_gives_small_routing_context(self):
        result = hook.evaluate(
            {"hook_event_name": "SessionStart"}, self.repo, self.storage
        )
        self.assertIn("$krx-verify", result["hookSpecificOutput"]["additionalContext"])
        self.assertFalse(self.storage.exists())

    def test_cli_missing_session_reports_error_in_json(self):
        environment = os.environ.copy()
        environment.pop("CODEX_THREAD_ID", None)
        result = subprocess.run(
            [
                sys.executable,
                str(Path(scope.__file__)),
                "check",
                "--repo",
                str(self.repo),
            ],
            env=environment,
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--session-id", json.loads(result.stdout)["error"])

    def test_cli_begin_check_finish_and_document_correction(self):
        environment = dict(os.environ, TMPDIR=str(self.directory))

        def run_cli(*args):
            result = subprocess.run(
                [
                    sys.executable,
                    str(Path(scope.__file__)),
                    *args,
                    "--repo",
                    str(self.repo),
                    "--session-id",
                    "cli-fixture",
                ],
                env=environment,
                capture_output=True,
                text=True,
                timeout=10,
            )
            return result.returncode, json.loads(result.stdout)

        self.assertEqual(run_cli("begin", "--input", "docs/result.md")[0], 0)
        self.assertEqual(run_cli("check"), (0, {"changes": [], "problems": []}))
        self.write("docs/result.md", "줄 수: 2\n")
        self.assertEqual(run_cli("finish", "--verdict", "VERIFIED")[0], 2)
        code, record = run_cli(
            "finish",
            "--verdict",
            "VERIFIED",
            "--accept-doc",
            "docs/result.md",
            "--doc-reason",
            "줄 수 실측 정정",
        )
        self.assertEqual(code, 0)
        self.assertEqual(record["verdict"], "VERIFIED")
        self.assertEqual(run_cli("check")[0], 0)


if __name__ == "__main__":
    unittest.main()
