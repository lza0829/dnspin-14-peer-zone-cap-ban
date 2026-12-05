# -*- coding: utf-8 -*-
"""交付 test_邻票抬本红.py —— 联调第一拍：邻票抬本，只能红。

故事位：seed 本区已满（Z-A 上限 4、已用 4），邻区票走区票问询唯一入口，
试图把本区已用抬上去；旧缺陷是账被抬、借禁条栏空。

正确契约（本文件逐条断言）：
1. 邻票结果为红：ok=False、错码=邻区借上限、前缀=借禁；
2. 本区已用绝不被抬（仍 == 上限），账上无邻票非零变动流水；
3. 借禁条同事务落库，含本区号、邻区号、条号，通道只留「上限账」一条；
4. 核对位四件套：本区号、借禁有无、已用、上限；
5. 邻票键与本区问询键拆开；双通道并记即错；
6. 旁路区票串不进借禁水位，无条低层借抬被失败闭拦下。

可直接运行：``python test_邻票抬本红.py``（仅需标准库），
也可：``pytest tests/test_邻票抬本红.py``。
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
from 旁路袋 import 旁路灌区票  # noqa: E402


def test_邻票抬本_满账不抬且出借禁条():
    with 借禁.peer_quota_ok(上限=4, 已用=4) as q:
        c = q.c
        r = 借禁.入口问询(
            c, 本区号=q.本区号, 邻区号=q.邻区号, 票型=借禁.票型_邻,
            票号="红-邻-001",
        )
        # —— 红：错码与前缀 ——
        assert r["ok"] is False and r["红"] is True
        assert r["错码"] == 借禁.错码_邻区借上限 == "邻区借上限"
        assert r["前缀"] == 借禁.前缀_借禁 == "借禁"
        assert r["本区号"] == "Z-A" and r["邻区号"] == "Z-N1"
        # 条号自带本/邻区号，借禁号与本区号可同屏核对
        assert r["条号"] and "Z-A" in r["条号"] and "Z-N1" in r["条号"]

        # —— 核对位：本区号 / 借禁有无 / 已用 / 上限 ——
        k = 借禁.借禁核对(c, q.本区号)
        assert k["本区号"] == "Z-A"
        assert k["借禁有无"] is True and k["借禁条数"] == 1
        assert k["已用"] == 4 and k["上限"] == 4          # 已用没被邻票抬上去
        assert k["灯态"] == "满" and k["灯依据"] == "本区上限账"
        assert k["核对位"] == "通过"

        # —— 借禁条三要素 + 单通道 ——
        条 = c.execute("SELECT * FROM 借禁条 WHERE 票号=?", ("红-邻-001",)).fetchone()
        assert 条 is not None
        assert 条["本区号"] == "Z-A"
        assert 条["邻区号"] == "Z-N1"
        assert 条["条号"] == r["条号"]
        assert 条["错码"] == "邻区借上限" and 条["前缀"] == "借禁"
        assert 条["通道"] == 借禁.通道_上限账

        # —— 上限账没有任何邻票非零抬账 ——
        assert c.execute(
            "SELECT COUNT(*) FROM 上限账流水 WHERE 票型='邻' AND 变动<>0"
        ).fetchone()[0] == 0
        账 = c.execute("SELECT 已用,上限 FROM 区上限账 WHERE 本区号='Z-A'").fetchone()
        assert 账["已用"] == 4 and 账["上限"] == 4

        # —— 问询池主写、命中账旁听 ——
        p = c.execute("SELECT 态 FROM 问询池 WHERE 问号=?", ("红-邻-001",)).fetchone()
        assert p is not None and p["态"] == "拒-邻区借上限"
        h = c.execute("SELECT 命中态 FROM 命中账 WHERE 问号=?", ("红-邻-001",)).fetchone()
        assert h is not None and h["命中态"] == "邻区借上限拒"


def test_邻票键与本区问询键拆开():
    with 借禁.peer_quota_ok(上限=20, 已用=2) as q:
        c = q.c
        邻 = 借禁.入口问询(
            c, 本区号="Z-A", 邻区号="Z-N2", 票型="邻", 票号="键-邻-01",
        )
        本 = 借禁.入口问询(
            c, 本区号="Z-A", 票型="本", 票号="键-本-01",
        )
        assert 邻["ok"] is False and 邻["错码"] == "邻区借上限"
        assert 本["ok"] is True and 本["已用"] == 3
        # 名键里票型段与邻区段各自独立，邻票键绝不复用本区问询键
        assert 邻["名键"] == "区票:邻:Z-A:Z-N2"
        assert 本["名键"] == "区票:本:Z-A:Z-A"
        assert 邻["票号"] != 本["票号"]
        n = c.execute(
            "SELECT COUNT(*) FROM 问询池 WHERE 问号 IN ('键-邻-01','键-本-01')"
        ).fetchone()[0]
        assert n == 2


def test_双通道并记即错且入口拒绝重复记条():
    with 借禁.peer_quota_ok() as q:
        c = q.c
        r = 借禁.入口问询(
            c, 本区号="Z-A", 邻区号="Z-N1", 票型="邻", 票号="双-001",
        )
        assert r["条号"]
        借禁.验单通道(c, "双-001")  # 仅账通道一条，不报错

        # 模拟缺陷实现又从「问询池入口拒位」通道并记一条
        c.execute(
            "INSERT INTO 借禁条(条号,本区号,邻区号,票号,错码,前缀,通道,因,时) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            ("借禁-第二通道-1", "Z-A", "Z-N1", "双-001",
             "邻区借上限", "借禁", 借禁.通道_入口拒位, "并记", 借禁._now()),
        )
        c.commit()
        with 借禁.须违规("双通道并记"):
            借禁.验单通道(c, "双-001")

        # 合法写口本身拒绝第二通道
        with 借禁.须违规("只留一条通道"):
            借禁.写借禁条(
                c, 本区号="Z-A", 邻区号="Z-N1", 票号="双-002",
                通道=借禁.通道_入口拒位,
            )

        # 同一票号重复过入口：失败闭，不得再记一条
        with 借禁.须违规("重复记条"):
            借禁.入口问询(
                c, 本区号="Z-A", 邻区号="Z-N1", 票型="邻", 票号="双-001",
            )
        assert 借禁.借禁水位(c, "Z-A") == 2  # 正经条 1 + 注入的第二通道 1


def test_旁路区票串不进借禁水位():
    with 借禁.peer_quota_ok() as q:
        c = q.c
        旁路灌区票(c, 票号="旁路-001", 本区号="Z-A", 邻区号="Z-N3")
        旁路灌区票(c, 票号="旁路-002", 本区号="Z-A", 邻区号="Z-N4")
        # 旁路只直写问询池：无借禁条、不动上限账
        assert 借禁.借禁水位(c, "Z-A") == 0
        assert c.execute(
            "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
        ).fetchone()[0] == q.已用初
        # 旁路票没有借禁条，低层借抬被「无条抬已用」拦下
        with 借禁.须违规("无条抬已用"):
            借禁.邻借抬已用(
                c, 本区号="Z-A", 邻区号="Z-N3", 票号="旁路-001",
            )
        # 正经入口的邻票仍只记一条账通道借禁条
        r = 借禁.入口问询(
            c, 本区号="Z-A", 邻区号="Z-N3", 票型="邻", 票号="正-001",
        )
        assert r["错码"] == "邻区借上限"
        assert 借禁.借禁水位(c, "Z-A") == 1
        assert c.execute(
            "SELECT COUNT(*) FROM 借禁条 WHERE 通道='上限账'"
        ).fetchone()[0] == 1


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
    print(f"\ntest_邻票抬本红：{总数 - 失败}/{总数} 通过")
    sys.exit(1 if 失败 else 0)
