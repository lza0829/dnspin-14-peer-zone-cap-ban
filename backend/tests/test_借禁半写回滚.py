# -*- coding: utf-8 -*-
"""交付 test_借禁半写回滚.py —— 联调第三拍：借禁条半写，回滚清残。

夹具 peer_quota_torn 造出砍半现场：旧旁路式非原子写把 Z-A 已用从 4
抬到 5（邻票 TORN-邻-001），但借禁条栏空、留「半写」流水与半写残标记。

断言：
1. 残态可被核对识别：账实不一致、核对位「未齐」——砍半的 +1 不许冒充抬；
2. 半写回滚/清残在一个事务内冲回流水、销残标记，已用恢复 4，核对「通过」；
3. 回滚后残票无条，低层再借仍被「无条抬已用」拦，入口重判邻票红并补条；
4. 正经入口在写入中途遇故障时整事务回滚：条/池/流水/账均无半截残留。

可直接运行：``python test_借禁半写回滚.py``，或 ``pytest tests/test_借禁半写回滚.py``。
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


class 故障连接:
    """连接代理：第 ``炸在`` 次 execute 起抛错，模拟写到一半被砍断。"""

    def __init__(self, real, 炸在: int = 4):
        self._real = real
        self._n = 0
        self._炸在 = 炸在

    def execute(self, sql, params=()):
        self._n += 1
        if self._n >= self._炸在:
            raise RuntimeError("注入：借禁条半写中断")
        return self._real.execute(sql, params)

    def __getattr__(self, name):
        # commit/rollback/row_factory 等全部委托真实连接
        return getattr(self._real, name)


def test_半写现场_账抬条空_核对未齐():
    with 借禁.peer_quota_torn() as q:
        c = q.c
        # 账已被邻票抬 +1
        assert c.execute(
            "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
        ).fetchone()[0] == q.已用初 + 1 == 5
        # 借禁条栏空：残票没有任何条
        assert c.execute(
            "SELECT COUNT(*) FROM 借禁条 WHERE 票号=?", (q.残票号,)
        ).fetchone()[0] == 0
        残 = c.execute("SELECT * FROM 半写残").fetchall()
        assert len(残) == 1 and 残[0]["票号"] == q.残票号
        半流水 = c.execute(
            "SELECT * FROM 上限账流水 WHERE 票号=?", (q.残票号,)
        ).fetchone()
        assert 半流水["态"] == "半写"
        assert 半流水["变动"] == 1 and 半流水["票型"] == "邻"
        assert 半流水["条号"] is None and 半流水["通道"] == "旁路"
        # 核对位必须报未齐：半写抬账冒充不了合法抬账
        k = 借禁.借禁核对(c, "Z-A")
        assert k["账实一致"] is False
        assert k["核对位"] == "未齐"
        assert k["已用"] == 5 and 借禁.合法已用(c, "Z-A") == q.已用初


def test_半写回滚_账实恢复核对通过():
    with 借禁.peer_quota_torn() as q:
        c = q.c
        r = 借禁.半写回滚(c, "Z-A")
        assert r["ok"] is True
        assert r["清回滚流水"] >= 1
        assert r["已用前"] == 5 and r["已用后"] == q.已用初 == 4
        assert c.execute(
            "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
        ).fetchone()[0] == 4
        assert c.execute(
            "SELECT 态 FROM 上限账流水 WHERE 票号=?", (q.残票号,)
        ).fetchone()["态"] == "已回滚"
        assert c.execute("SELECT COUNT(*) FROM 半写残").fetchone()[0] == 0
        k = 借禁.借禁核对(c, "Z-A")
        assert k["账实一致"] is True and k["核对位"] == "通过"
        assert k["已用"] == 4 and k["借禁条数"] == 0  # 回滚不补假条


def test_砍半后不许冒充抬_残票再借仍红():
    with 借禁.peer_quota_torn() as q:
        c = q.c
        借禁.半写回滚(c, "Z-A")
        # 残票始终无条：低层再借走无条守卫
        with 借禁.须违规("无条抬已用"):
            借禁.邻借抬已用(
                c, 本区号="Z-A", 邻区号="Z-N1", 票号=q.残票号,
            )
        # 入口对新票重新判定：邻票红、补一条账通道借禁条，账维持基线
        r = 借禁.入口问询(
            c, 本区号="Z-A", 邻区号="Z-N1", 票型="邻", 票号="残后-重判-01",
        )
        assert r["ok"] is False and r["错码"] == "邻区借上限"
        assert r["前缀"] == "借禁" and r["条号"]
        assert c.execute(
            "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
        ).fetchone()[0] == q.已用初 == 4
        assert 借禁.借禁水位(c, "Z-A") == 1


def test_同事务中途故障_整体回滚无半截残留():
    with 借禁.peer_quota_ok(上限=4, 已用=4) as q:
        real = q.c
        代理 = 故障连接(real, 炸在=4)
        try:
            借禁.入口问询(
                代理, 本区号="Z-A", 邻区号="Z-N1", 票型="邻", 票号="中断-001",
            )
            raise AssertionError("故障注入应当抛出")
        except RuntimeError as e:
            assert "半写中断" in str(e)

        # 另开连接读盘：借禁条 / 问询池 / 流水 / 已用全部回到调用前
        c2 = q.新连接()
        try:
            assert c2.execute(
                "SELECT COUNT(*) FROM 借禁条 WHERE 票号='中断-001'"
            ).fetchone()[0] == 0
            assert c2.execute(
                "SELECT COUNT(*) FROM 问询池 WHERE 问号='中断-001'"
            ).fetchone()[0] == 0
            assert c2.execute(
                "SELECT COUNT(*) FROM 上限账流水 WHERE 票号='中断-001'"
            ).fetchone()[0] == 0
            assert c2.execute(
                "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
            ).fetchone()[0] == 4
        finally:
            c2.close()
        # 原连接仍可正常使用（回滚后事务干净）
        k = 借禁.借禁核对(real, "Z-A")
        assert k["核对位"] == "通过" and k["借禁条数"] == 0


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
    print(f"\ntest_借禁半写回滚：{总数 - 失败}/{总数} 通过")
    sys.exit(1 if 失败 else 0)
