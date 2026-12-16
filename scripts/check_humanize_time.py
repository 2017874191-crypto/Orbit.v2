"""Check large time differences in a trusted copy of humanize."""

import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from humanize.time import _abs_timedelta, naturaltime, precisedelta  # noqa: E402

now = dt.datetime(2000, 1, 1)
try:
    future = naturaltime(dt.datetime(9999, 12, 31), when=now)
    for delta in (
        dt.timedelta(days=-800000),
        dt.timedelta(microseconds=-1),
        dt.timedelta(),
        dt.timedelta(days=1, seconds=9),
        dt.timedelta.min,
    ):
        if _abs_timedelta(delta) != abs(delta):
            raise AssertionError(delta)
    if "from now" not in future or naturaltime(now - dt.timedelta(seconds=30), when=now) != "30 seconds ago":
        raise AssertionError("time direction changed")
    large = precisedelta(dt.timedelta(days=-800000))
    if large != "2,191 years, 9 months and 10 days":
        raise AssertionError(large)
except OverflowError:
    print("时间差计算溢出，无法显示相隔数千年的日期")
    raise SystemExit(1) from None
print(f"公元 9999 年的日期可正常显示（{future}）")
print("5 组时间差、过去与未来方向及大跨度格式检查通过")
