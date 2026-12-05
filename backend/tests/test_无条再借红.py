# -*- coding: utf-8 -*-
"""交付 test_无条再借红.py —— 联调第四拍：无条再借，失败闭只能红。

围绕「无条抬已用即错」与「借禁条是拒禁凭证而非借额授权」：
1. 无条号、票号也查不到借禁条 → 低层邻借抬账抛 借禁违规（因含「无条抬已用」），
   已用不变、不产生条；
2. 给了伪造条号但查无此条 → 同样红；
3. 先经入口拿到真实借禁条，再拿该条去抬账 → 仍以「有禁仍抬」红；
4. 半写回滚清残之后，再借走入口仍是邻区借上限红，账不被抬。

可直接运行：``python test_无条再借红.py``，或 ``pytest tests/test_无条再借红.py``。
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

_后端目录 = Path(__file__).resolve().parents[1]
_测试目录 = Path(__file__).resolve().parent
for _p in (str(_后端目录), str(_测试目录)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.modules import 邻区禁借容 as 借禁  # noqa: E402


def test_无条抬已用必红且账不动():
    with 借禁.peer_quota_ok(上限=8, 已用=3) as q:
        c = q.c
        with 借禁.须违规("无条抬已用"):
            借禁.邻借抬已用(
                c, 本区号="Z-A", 邻区号="Z-N2", 票号="再借-无条-1",
            )
        assert c.execute(
            "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
        ).fetchone()[0] == 3
        assert 借禁.借禁水位(c, "Z-A") == 0


def test_伪造条号查无此条亦红():
    with 借禁.peer_quota_ok() as q:
        c = q.c
        with 借禁.须违规("无条"):
            借禁.邻借抬已用(
                c, 本区号="Z-A", 邻区号="Z-N1",
                票号="再借-伪造条", 条号="借禁-Z-A-Z-N1-不存在xyz",
            )
        assert c.execute(
            "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
        ).fetchone()[0] == q.已用初
        assert 借禁.借禁水位(c, "Z-A") == 0


def test_有条在案仍不得抬_条不是借额授权():
    with 借禁.peer_quota_ok() as q:
        c = q.c
        r = 借禁.入口问询(
            c, 本区号="Z-A", 邻区号="Z-N1", 票型="邻", 票号="先禁-001",
        )
        assert r["ok"] is False and r["错码"] == "邻区借上限"
        条号 = r["条号"]
        # 拿着在案借禁条再去抬本区已用：借禁条证明的是「禁」，不是「准借」
        with 借禁.须违规("有禁仍抬"):
            借禁.邻借抬已用(
                c, 本区号="Z-A", 邻区号="Z-N1", 票号="先禁-001", 条号=条号,
            )
        assert c.execute(
            "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
        ).fetchone()[0] == q.已用初
        assert 借禁.借禁水位(c, "Z-A") == 1


def test_清残后无条再借_入口补判仍红():
    with 借禁.peer_quota_torn() as q:
        c = q.c
        回 = 借禁.清借禁残(c, "Z-A")
        assert 回["清回滚流水"] >= 1
        before = c.execute(
            "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
        ).fetchone()[0]
        assert before == q.已用初 == 4
        r = 借禁.入口问询(
            c, 本区号="Z-A", 邻区号="Z-N4", 票型="邻", 票号="无条再借-002",
        )
        assert r["ok"] is False
        assert r["错码"] == "邻区借上限" and r["前缀"] == "借禁"
        assert r["条号"] and "Z-A" in r["条号"] and "Z-N4" in r["条号"]
        assert c.execute(
            "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
        ).fetchone()[0] == before
        k = 借禁.借禁核对(c, "Z-A")
        assert k["核对位"] == "通过" and k["借禁条数"] == 1


if __name__ == "__main__":
    import inspect

    失败 = 0
    总数 = 0
    for 名, fn in sorted(globals().items()):
        if 名.startswith("test_") and callable(fn) and not inspect.signature(fn).parameters:
            总数 += 1
            try:
                fn()
                print(f"[绿] {名}")
            except Exception:  # noqa: BLE001
                失败 += 1
                print(f"[红] {名}")
                traceback.print_exc()
    print(f"\ntest_无条再借红：{总数 - 失败}/{总数} 通过")
    sys.exit(1 if 失败 else 0)
