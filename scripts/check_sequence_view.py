"""Behavioral regression check for more-itertools SequenceView (run from a trusted package copy)."""

import sys
from collections import deque
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from more_itertools import SequenceView  # noqa: E402

items = deque(["A", "B", "C", "D"])
view = SequenceView(items)
try:
    print("最近两项", view[-2:])
except TypeError as exc:
    print(f"取最近两项失败 • {type(exc).__name__}: {exc}")
    raise SystemExit(1) from None
count = 0
for source in (deque(range(7)), deque(), tuple(range(6)), range(7), "abcdef", list(range(8))):
    wrapped = SequenceView(source)
    expected = list(source) if isinstance(source, deque) else source
    for indices in product([None, -11, -1, 0, 3, 11], [None, -9, -1, 0, 1, 8], [None, -3, -1, 1, 2, 5]):
        key = slice(*indices)
        actual = wrapped[key]
        if type(actual) is not type(expected[key]) or actual != expected[key]:
            raise AssertionError((source, key))
        count += 1
    try:
        wrapped[::0]
    except ValueError:
        pass
    else:
        raise AssertionError("zero step accepted")
items.append("E")
if view[-1] != "E" or view[-2:] != ["D", "E"]:
    raise AssertionError("stale view")
print(f"{count:,} 组切片通过，零步长与实时更新检查通过")
