#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/借禁条半写.py —— 借禁条半写清残工具。

复现「砍半」现场（上限账已被邻票抬 +1、借禁条没写、半写残标记在），
然后走与 ``test_借禁半写回滚.py`` 同一套 :func:`邻区禁借容.半写回滚`
清残：冲回半写流水、销半写残、出核对位，证明砍半的 +1 不会冒充抬账。

用法：
  python3 scripts/借禁条半写.py                 # 临时库：造残 → 清残 → 核对
  python3 scripts/借禁条半写.py --库 PATH       # 对指定库造残并清残
  python3 scripts/借禁条半写.py --库 PATH --仅清残
                                               # 不造残，只清已有半写残（运维清残）
  python3 scripts/借禁条半写.py --库 PATH --只造残
                                               # 只造残不清，供人工/对拍检查

只依赖标准库与 backend/app/modules/邻区禁借容。退出码 0＝清残后账实一致。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(_ROOT / "backend"))

from app.modules import 邻区禁借容 as 借禁  # noqa: E402

本区号 = 借禁.默认本区号
邻区号 = 借禁.默认邻区号
残票号 = "SCRIPT-TORN-邻-001"


def 开库(路径: Path) -> sqlite3.Connection:
    c = sqlite3.connect(str(路径), timeout=10.0)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=8000")
    借禁.初始化(c)
    if c.execute("SELECT COUNT(*) FROM 区上限账").fetchone()[0] == 0:
        借禁.种子区目录(c)
        借禁.种子上限账(c, 本区号, 上限=6, 已用=4)
    return c


def 打印核对(title: str, c: sqlite3.Connection) -> None:
    k = 借禁.借禁核对(c, 本区号)
    print(f"  [{title}] " + json.dumps(k, ensure_ascii=False))


def main() -> int:
    ap = argparse.ArgumentParser(description="借禁条半写清残")
    ap.add_argument("--库", dest="库路径", default=None, help="目标 SQLite 库路径；缺省用临时库")
    ap.add_argument("--仅清残", action="store_true", help="只执行清残/回滚，不造残")
    ap.add_argument("--只造残", action="store_true", help="只造半写残，不清理")
    args = ap.parse_args()

    临时目录 = None
    if args.库路径:
        库路径 = Path(args.库路径)
        库路径.parent.mkdir(parents=True, exist_ok=True)
    else:
        临时目录 = tempfile.mkdtemp(prefix="借禁条半写-")
        库路径 = Path(临时目录) / "借禁半写.db"
    print(f"库：{库路径}")

    c = 开库(库路径)
    try:
        if not args.仅清残:
            造 = 借禁.造半写残(
                c, 本区号=本区号, 邻区号=邻区号, 票号=残票号, 抬变动=1,
            )
            print(f"造半写残：{json.dumps(造, ensure_ascii=False)}")
            残条数 = c.execute("SELECT COUNT(*) FROM 半写残").fetchone()[0]
            条空 = c.execute(
                "SELECT COUNT(*) FROM 借禁条 WHERE 票号=?", (残票号,)
            ).fetchone()[0]
            print(f"  现场：半写残标记 {残条数} 条；残票借禁条 {条空} 条（应为 0＝条栏空）")
            打印核对("残态核对（应未齐）", c)

        if args.只造残:
            print("已按 --只造残 保留残态，未清理。")
            return 0

        print("执行清残/半写回滚 …")
        报告 = 借禁.半写回滚(c, 本区号)
        print("清残报告：" + json.dumps(报告, ensure_ascii=False))
        残余 = c.execute("SELECT COUNT(*) FROM 半写残").fetchone()[0]
        半写余 = c.execute(
            "SELECT COUNT(*) FROM 上限账流水 WHERE 态='半写'"
        ).fetchone()[0]
        打印核对("清后核对（应通过）", c)
        k = 报告["核对"]
        ok = (
            残余 == 0 and 半写余 == 0
            and k["账实一致"] is True and k["核对位"] == "通过"
            and k["已用"] == 4
        )
        if 临时目录:
            print(f"临时库保留在：{库路径}（可手工检查后删除目录 {临时目录}）")
        if ok:
            print("✓ 清残完成：砍半抬账已回滚，借禁条栏不再冒充水位，核对位=通过")
            return 0
        print("✗ 清残后仍有残或账实不符")
        return 1
    finally:
        c.close()


if __name__ == "__main__":
    sys.exit(main())
