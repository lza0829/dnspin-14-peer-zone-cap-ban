#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/邻区借上限对撞.py —— 邻票与自用同窗真并发对撞 + 联调四拍。

两件事：
1. 联调四拍（单库顺序，与四个交付测试同一条故事线）：
   邻票红 → 本区自用绿（已用+1）→ 借禁半写回滚 → 无条再借红。
2. 对撞窗口：用线程屏障让 N 张邻票与 M 张自用票在同一时间窗并发打同一个
   SQLite 库。验收不变量：
   - 每张邻票只能红（错码=邻区借上限、前缀=借禁），各落一条账通道借禁条；
   - 邻票全程不抬本区已用（无邻票非零流水）；
   - 每张自用票绿，最终已用 == 初值 + 成功自用数，账实一致；
   - 借禁条数 == 邻票数且条号唯一。

只依赖标准库与 backend/app/modules/邻区禁借容。
用法：python3 scripts/邻区借上限对撞.py [--邻票 24] [--自用 10]
退出码 0＝全部成立；否则 1。
"""
from __future__ import annotations

import argparse
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT / "backend"), str(_ROOT / "backend" / "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import sqlite3  # noqa: E402

from app.modules import 邻区禁借容 as 借禁  # noqa: E402

OK = "\033[32m✓绿\033[0m"
RED = "\033[31m✗红\033[0m"
BOLD = "\033[1m"
RESET = "\033[0m"


def _印(拍: str, msg: str) -> None:
    print(f"{BOLD}[{拍}]{RESET} {msg}")


def 联调四拍() -> int:
    坏 = 0

    # 拍 1：邻票红（seed 本区已满 4/4）
    try:
        with 借禁.peer_quota_ok(上限=4, 已用=4) as q:
            r = 借禁.入口问询(q.c, 本区号="Z-A", 邻区号="Z-N1",
                             票型="邻", 票号="联调-邻-01")
            k = 借禁.借禁核对(q.c, "Z-A")
            assert r["ok"] is False and r["错码"] == "邻区借上限" and r["前缀"] == "借禁"
            assert r["条号"] and k["已用"] == 4 and k["借禁条数"] == 1
        _印("拍1 邻票红", f"{OK} 邻票被拒 条号={r['条号']}；本区已用仍=4/上限=4")
    except Exception:
        坏 += 1
        _印("拍1 邻票红", f"{RED} 失败")
        traceback.print_exc()

    # 拍 2：本区自用绿（peer_quota_ok 健康配额 10/3）
    try:
        with 借禁.peer_quota_ok(上限=10, 已用=3) as q:
            r = 借禁.入口问询(q.c, 本区号="Z-A", 票型="本", 票号="联调-自用-01")
            assert r["ok"] is True and r["已用"] == 4 == q.已用初 + 1
            k = 借禁.借禁核对(q.c, "Z-A")
            assert k["账实一致"] and k["核对位"] == "通过"
        _印("拍2 自用绿", f"{OK} 自用放行 已用 3→4（+1 可断言），核对位=通过")
    except Exception:
        坏 += 1
        _印("拍2 自用绿", f"{RED} 失败")
        traceback.print_exc()

    # 拍 3：借禁条半写回滚（peer_quota_torn：账 4→5、条栏空）
    try:
        with 借禁.peer_quota_torn() as q:
            前 = 借禁.借禁核对(q.c, "Z-A")
            assert 前["账实一致"] is False and 前["已用"] == 5
            rep = 借禁.半写回滚(q.c, "Z-A")
            assert rep["清回滚流水"] >= 1 and rep["核对"]["已用"] == 4
            assert rep["核对"]["核对位"] == "通过"
        _印("拍3 半写回滚", f"{OK} 砍半账 5→4，半写流水冲回、残标记清，核对=通过")
    except Exception:
        坏 += 1
        _印("拍3 半写回滚", f"{RED} 失败")
        traceback.print_exc()

    # 拍 4：无条再借红（回滚后的 torn 库上，无条低层借抬必红）
    try:
        with 借禁.peer_quota_torn() as q:
            借禁.清借禁残(q.c, "Z-A")
            try:
                借禁.邻借抬已用(q.c, 本区号="Z-A", 邻区号="Z-N2", 票号="联调-无条-01")
                raise AssertionError("无条再借应当被拒")
            except 借禁.借禁违规 as e:
                assert "无条抬已用" in e.因
            r = 借禁.入口问询(q.c, 本区号="Z-A", 邻区号="Z-N2",
                             票型="邻", 票号="联调-再借-02")
            assert r["ok"] is False and r["错码"] == "邻区借上限"
            assert q.c.execute("SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'").fetchone()[0] == 4
        _印("拍4 无条再借红", f"{OK} 无条抬账被失败闭拦下；入口补判邻票红，已用仍=4")
    except Exception:
        坏 += 1
        _印("拍4 无条再借红", f"{RED} 失败")
        traceback.print_exc()

    return 坏


def 对撞窗口(邻票数: int, 自用数: int) -> int:
    坏 = 0
    with 借禁.peer_quota_ok(上限=20, 已用=2) as q:
        路径 = q.路径
        屏障 = threading.Barrier(邻票数 + 自用数)
        结果: list[tuple[str, dict, str | None]] = []
        锁 = threading.Lock()

        def 新连接() -> sqlite3.Connection:
            c = sqlite3.connect(str(路径), timeout=15.0)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA busy_timeout=15000")
            try:
                c.execute("PRAGMA journal_mode=WAL")
            except sqlite3.DatabaseError:
                pass
            return c

        def 跑(kind: str, i: int) -> None:
            c = 新连接()
            err = None
            try:
                屏障.wait(timeout=30)  # 邻票与自用同一窗口齐发
                if kind == "邻":
                    r = 借禁.入口问询(
                        c, 本区号="Z-A", 邻区号=f"Z-N{(i % 4) + 1}",
                        票型="邻", 票号=f"对撞-邻-{i:03d}",
                    )
                else:
                    r = 借禁.入口问询(
                        c, 本区号="Z-A", 票型="本", 票号=f"对撞-本-{i:03d}",
                    )
                with 锁:
                    结果.append((kind, r, None))
            except Exception as e:  # noqa: BLE001
                err = repr(e)
                with 锁:
                    结果.append((kind, {}, err))
            finally:
                c.close()

        print(f"\n{BOLD}── 对撞窗口：{邻票数} 邻票 + {自用数} 自用，线程屏障同窗 ──{RESET}")
        with ThreadPoolExecutor(max_workers=邻票数 + 自用数) as ex:
            futs = [ex.submit(跑, "邻", i) for i in range(邻票数)]
            futs += [ex.submit(跑, "本", i) for i in range(自用数)]
            for f in futs:
                f.result(timeout=60)

        邻果 = [(r, e) for k, r, e in 结果 if k == "邻"]
        本果 = [(r, e) for k, r, e in 结果 if k == "本"]

        邻异常 = [e for _, e in 邻果 if e]
        邻绿 = [r for r, e in 邻果 if not e and r.get("ok")]
        邻红 = [r for r, e in 邻果 if not e and not r.get("ok")
                and r.get("错码") == "邻区借上限" and r.get("前缀") == "借禁"]
        本异常 = [e for _, e in 本果 if e]
        本绿 = [r for r, e in 本果 if not e and r.get("ok")]
        本红 = [r for r, e in 本果 if not e and not r.get("ok")]

        条号集 = {r.get("条号") for r in 邻红}
        k = 借禁.借禁核对(q.c, "Z-A")
        邻非零 = q.c.execute(
            "SELECT COUNT(*) FROM 上限账流水 WHERE 票型='邻' AND 变动<>0"
        ).fetchone()[0]
        条总数 = 借禁.借禁水位(q.c, "Z-A")
        已用终 = q.c.execute(
            "SELECT 已用 FROM 区上限账 WHERE 本区号='Z-A'"
        ).fetchone()[0]

        print(f"邻票：应红 {邻票数}，实红 {len(邻红)}，误绿 {len(邻绿)}，异常 {len(邻异常)}")
        print(f"自用：应绿 {自用数}，实绿 {len(本绿)}，误红 {len(本红)}，异常 {len(本异常)}")
        print(f"借禁条：在案 {条总数}（邻票条号去重 {len(条号集)}）；"
              f"邻票非零抬账流水 {邻非零}")
        print(f"本区账：初值 {q.已用初} → 终值 {已用终}；"
              f"期望终值 {q.已用初 + len(本绿)}；核对位={k['核对位']}，账实一致={k['账实一致']}，灯态={k['灯态']}")

        if len(邻红) != 邻票数 or 邻绿 or 邻异常:
            坏 += 1
            print(f"{RED} 对撞失败：存在邻票未红/抛错（真并发邻票只能红）")
            for e in 邻异常[:5]:
                print("  异常:", e)
        if len(本绿) != 自用数 or 本红 or 本异常:
            坏 += 1
            print(f"{RED} 对撞失败：自用未全部绿")
            for e in 本异常[:5]:
                print("  异常:", e)
        if len(条号集) != 邻票数 or 条总数 != 邻票数:
            坏 += 1
            print(f"{RED} 对撞失败：借禁条数量/唯一性不对（应每邻票一条）")
        if 邻非零 != 0:
            坏 += 1
            print(f"{RED} 对撞失败：邻票产生了非零抬账流水")
        if 已用终 != q.已用初 + len(本绿) or not k["账实一致"]:
            坏 += 1
            print(f"{RED} 对撞失败：本区已用被邻票抬动或账实不符")
        if 坏 == 0:
            print(f"{OK} 对撞通过：真并发下邻票全部红且不耗本区上限，自用全部绿且 +1 入账")
        return 坏


def main() -> int:
    ap = argparse.ArgumentParser(description="邻区借上限对撞与联调四拍")
    ap.add_argument("--邻票", type=int, default=24)
    ap.add_argument("--自用", type=int, default=10)
    args = ap.parse_args()

    print("=" * 72)
    print(" dnspin 邻区借上限：联调四拍 + 同窗对撞")
    print("=" * 72)
    坏 = 联调四拍()
    坏 += 对撞窗口(args.邻票, args.自用)
    print("=" * 72)
    if 坏:
        print(f"{RED} 结论：存在 {坏} 组失败，验收不通过")
        return 1
    print(f"{OK} 结论：联调四拍与真并发对撞全部通过（邻票红 / 自用绿 / 半写回滚 / 无条再借红）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
