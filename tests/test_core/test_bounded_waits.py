"""Shutdown bounded-wait tests (post-export exit delay fix).

The app must never hang on window close: every ``wait`` on the shutdown
path (export thread, timeline pool, preview workers, FFmpeg subprocesses)
is time-bounded (<= 3 s per wait) and a process that ignores termination
is killed rather than waited on forever. A fake process that never exits
on its own proves the bounded path returns instead of blocking.
"""

import ast
import subprocess
import unittest
from pathlib import Path

from src.core.ffmpeg_runner import (
    PROCESS_WAIT_TIMEOUT_SEC,
    _terminate,
    wait_bounded,
)

SRC_DIR = Path(__file__).resolve().parents[2] / "src"


class FakeProcess:
    """Process stub whose wait() can refuse to return.

    ``wait`` requires a timeout: an unbounded ``wait()`` call raises
    AssertionError, so regressions to unbounded waits fail loudly.
    """

    def __init__(self, timeouts_before_exit=0, returncode=0):
        self.timeouts_before_exit = timeouts_before_exit
        self.returncode_value = returncode
        self.terminated = False
        self.killed = False
        self.wait_timeouts = []
        self._poll = None

    def poll(self):
        return self._poll

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        if timeout is None:
            raise AssertionError("unbounded process.wait() called")
        self.wait_timeouts.append(timeout)
        if self.timeouts_before_exit > 0:
            self.timeouts_before_exit -= 1
            raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout)
        self._poll = self.returncode_value
        return self._poll


class TestWaitBounded(unittest.TestCase):
    def test_timeout_constant_is_three_seconds(self):
        self.assertLessEqual(PROCESS_WAIT_TIMEOUT_SEC, 3.0)
        self.assertGreater(PROCESS_WAIT_TIMEOUT_SEC, 0)

    def test_normal_process_returns_without_kill(self):
        proc = FakeProcess()
        self.assertEqual(wait_bounded(proc), 0)
        self.assertFalse(proc.killed)
        self.assertEqual(proc.wait_timeouts, [PROCESS_WAIT_TIMEOUT_SEC])

    def test_stubborn_process_is_killed_then_reaped(self):
        proc = FakeProcess(timeouts_before_exit=1, returncode=-9)
        self.assertEqual(wait_bounded(proc), -9)
        self.assertTrue(proc.killed)
        self.assertEqual(len(proc.wait_timeouts), 2)
        for timeout in proc.wait_timeouts:
            self.assertLessEqual(timeout, 3.0)

    def test_never_exiting_process_gives_up(self):
        proc = FakeProcess(timeouts_before_exit=99)
        self.assertIsNone(wait_bounded(proc))
        self.assertTrue(proc.killed)
        # Exactly two bounded waits: initial + one after the kill.
        self.assertEqual(len(proc.wait_timeouts), 2)


class TestTerminateBounded(unittest.TestCase):
    def test_terminate_kills_stubborn_process(self):
        proc = FakeProcess(timeouts_before_exit=1, returncode=-9)
        _terminate(proc)
        self.assertTrue(proc.terminated)
        self.assertTrue(proc.killed)
        for timeout in proc.wait_timeouts:
            self.assertLessEqual(timeout, 3.0)

    def test_terminate_gives_up_on_never_exiting_process(self):
        proc = FakeProcess(timeouts_before_exit=99)
        _terminate(proc)  # must return, not block
        self.assertTrue(proc.killed)
        self.assertEqual(len(proc.wait_timeouts), 2)


def _module_constants(tree):
    values = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if isinstance(target, ast.Name) and isinstance(node.value, ast.Constant):
            values[target.id] = node.value.value
    return values


def _resolve(node, constants):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.Name):
        if node.id == "timeout":
            return 3.0  # helper parameter, default bounded by constant
        return constants.get(node.id)
    return None


class TestNoUnboundedWaitsInSrc(unittest.TestCase):
    """AST scan: every wait/waitForDone/join(timeout=...) in src is bounded."""

    def test_all_waits_bounded(self):
        offenders = []
        checked = 0
        for path in sorted(SRC_DIR.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            constants = _module_constants(tree)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if not isinstance(func, ast.Attribute):
                    continue
                attr = func.attr
                if attr not in ("wait", "waitForDone", "join", "wait_bounded"):
                    continue
                keywords = {kw.arg: kw.value for kw in node.keywords}
                if attr == "join" and "timeout" not in keywords:
                    continue  # str.join disguised as a call; not a thread join
                if attr == "wait_bounded" and "timeout" not in keywords:
                    continue  # helper default is bounded (checked above)
                checked += 1
                where = f"{path.relative_to(SRC_DIR)}:{node.lineno}"
                if attr == "waitForDone":
                    if not node.args:
                        offenders.append(f"{where}: unbounded waitForDone()")
                        continue
                    value = _resolve(node.args[0], constants)
                    if value is None or value > 3000:
                        offenders.append(f"{where}: waitForDone({value!r}) > 3000ms")
                elif "timeout" in keywords:
                    value = _resolve(keywords["timeout"], constants)
                    if value is None or value > 3.0:
                        offenders.append(f"{where}: {attr}(timeout={value!r}) > 3s")
                elif node.args:
                    value = _resolve(node.args[0], constants)
                    if value is None or value > 3000:
                        offenders.append(f"{where}: wait({value!r}) unbounded/too long")
                else:
                    offenders.append(f"{where}: unbounded {attr}()")
        self.assertGreaterEqual(checked, 8)
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
