# -*- coding: utf-8 -*-
"""交付 test_本区自用绿.py —— 联调第二拍：本区自用绿，已用 +1 可断言。

用夹具 peer_quota_ok（本区配额健康：上限 10、已用 3）：
1. 本票走同一入口放行，ok=True，已用由 3 → 4（+1 可断言）；
2. 上限账流水落「成」+1，账实核对通过、核对位「通过」、灯态「余」；
3. 自用不写借禁条（借禁有无=False）——自用授权来自上限账余量；
4. 余量耗尽后本票也被满拒，已用不得越上限；
5. 寿期扫废只动正负缓存格，绝不扣本区上限（正缓存格旁听）。

可直接运行：``python test_本区自用绿.py``，或 ``pytest tests/test_本区自用绿.py``。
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
from app.modules import 析钉栈  # noqa: E402


def test_本区自用放行_已用加一():
    with 借禁.peer_quota_ok(上限=10, 已用=3) as q:
        c = q.c
        r = 借禁.入口问询(
            c, 本区号="Z-A", 票型=借禁.票型_本, 票号="自用-001",
        )
        assert r["ok"] is True and r["绿"] is True
        assert r["错码"] is None and r["前缀"] is None
        # —— 自用后已用 +1，可断言 ——
        assert r["已用"] == 4 and r["上限"] == 10 and r["余量"] == 6
        账 = c.execute("SELECT 已用,上限 FROM 区上限账 WHERE 本区号='Z-A'").fetchone()
        assert 账["已用"] == q.已用初 + 1 == 4
        assert 借禁.合法已用(c, "Z-A") == 4

        流水 = c.execute(
            "SELECT * FROM 上限账流水 WHERE 票号='自用-001'"
        ).fetchone()
        assert 流水 is not None
        assert 流水["变动"] == 1 and 流水["态"] == "成" and 流水["票型"] == "本"
        assert 流水["条号"] is None  # 自用不挂借禁条

        k = 借禁.借禁核对(c, "Z-A")
        assert k["账实一致"] is True
        assert k["核对位"] == "通过"
        assert k["灯态"] == "余" and k["借禁有无"] is False
        assert k["已用"] == 4 and k["上限"] == 10

        h = c.execute("SELECT 命中态 FROM 命中账 WHERE 问号='自用-001'").fetchone()
        assert h is not None and h["命中态"] == "本区自用放行"
        p = c.execute("SELECT 态 FROM 问询池 WHERE 问号='自用-001'").fetchone()
        assert p["态"] == "放行-本区自用"


def test_自用连加至满_满拒不越界():
    with 借禁.peer_quota_ok(上限=2, 已用=1) as q:
        c = q.c
        r1 = 借禁.入口问询(c, 本区号="Z-A", 票型="本", 票号="自用-a")
        r2 = 借禁.入口问询(c, 本区号="Z-A", 票型="本", 票号="自用-b")
        assert r1["ok"] is True and r1["已用"] == 2
        assert r2["ok"] is False and r2["错码"] == 借禁.错码_本区已满
        assert c.execute(
            "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
        ).fetchone()[0] == 2  # 绝不越上限
        k = 借禁.借禁核对(c, "Z-A")
        assert k["灯态"] == "满" and k["核对位"] == "通过"  # 账实仍一致


def test_寿期扫废不扣本区上限():
    with 借禁.peer_quota_ok(上限=10, 已用=3) as q:
        c = q.c
        r = 借禁.入口问询(c, 本区号="Z-A", 票型="本", 票号="自用-扫")
        assert r["ok"] and r["已用"] == 4

        # 底座缓存主链同库：造一条已过期正格，跑寿期扫废
        析钉栈.初始化(c)
        c.execute(
            "INSERT INTO 正缓存格(格号,名键,应答摘要,TTL秒,入时,态) "
            "VALUES(?,?,?,?,?,?)",
            ("正-旧-1", "svc.local", "ab12", 1, 0, "活"),
        )
        c.commit()
        s = 析钉栈.扫废到期(c, 现在=999999)
        assert s["废正"] >= 1
        # 寿期扫只把缓存格置废，上限账已用一分不扣
        assert c.execute(
            "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
        ).fetchone()[0] == 4
        废格 = c.execute(
            "SELECT 态 FROM 正缓存格 WHERE 格号='正-旧-1'"
        ).fetchone()
        assert 废格["态"] == "废"
        k = 借禁.借禁核对(c, "Z-A")
        assert k["已用"] == 4 and k["账实一致"] is True


def test_正缓存格旁听_不驱动上限灯():
    with 借禁.peer_quota_ok(上限=10, 已用=3) as q:
        c = q.c
        析钉栈.初始化(c)
        # 有一条活正格，但上限账余量充足；灯只认账，不认缓存格画法
        c.execute(
            "INSERT INTO 正缓存格(格号,名键,应答摘要,TTL秒,入时,态) "
            "VALUES(?,?,?,?,?,?)",
            ("正-旁-1", "api.edge", "cd34", 120, 1000, "活"),
        )
        c.commit()
        k = 借禁.借禁核对(c, "Z-A")
        assert k["灯态"] == "余" and k["余量"] == 7  # 10-3，与缓存格无关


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
    print(f"\ntest_本区自用绿：{总数 - 失败}/{总数} 通过")
    sys.exit(1 if 失败 else 0)
