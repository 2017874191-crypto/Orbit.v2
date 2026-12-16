"""Inject a deliberately wrong slice implementation for one local process."""

import runpy
import sys
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from more_itertools import SequenceView  # noqa: E402


def always_list(self, index):
    if isinstance(index, slice):
        return list(self._target)[index]
    return self._target[index]


# No source files are edited. The patched class only lives in this process.
SequenceView.__getitem__ = always_list
example = SequenceView(deque("ABCD"))[-2:]
if example != ["C", "D"]:
    raise RuntimeError("Counterexample must pass the original example")
print("只看用户示例，结果正确。", example)
try:
    runpy.run_path(str(Path(__file__).with_name("check_sequence_view.py")))
except AssertionError as exc:
    source, key = exc.args[0]
    expected = source[key]
    actual = SequenceView(source)[key]
    if not isinstance(source, tuple) or type(actual) is type(expected):
        raise
    print(f"回归测试拦截了错误补丁。元组切片应返回 {type(expected).__name__}，实际返回 {type(actual).__name__}。")
else:
    raise SystemExit("Regression check failed to reject the injected change")
