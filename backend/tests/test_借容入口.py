# -*- coding: utf-8 -*-
"""借容入口单测（单独文件）：覆盖邻区借上限的唯一入口与验收样张。

内容：
* 借禁 14 样张：逐张过入口，按本区号过滤邻票拒行（Z-A 8 行 / Z-B 6 行），
  每行都必须是 错码=邻区借上限、前缀=借禁、条含本区号+邻区号+条号；
* 入口失败闭：缺本区号、本区账缺失一律拒；
* 单通道：双通道并记即错；
* 真并发：线程同窗对撞，邻票只能红、自用全绿、账实一致；
* 旁路隔离：旁路袋直写顶替不了借禁水位；
* HTTP 入口/核对/借禁条/样张/跑样张端点走一遍（需 fastapi+httpx，缺失则跳过）；
* 一个 pytest 夹具用例，验证 conftest 的 peer_quota_ok 夹具同名可用。

运行：``pytest tests/test_借容入口.py`` 或 ``python test_借容入口.py``。
"""
from __future__ import annotations

import sys
import tempfile
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

_后端目录 = Path(__file__).resolve().parents[1]
_测试目录 = Path(__file__).resolve().parent
for _p in (str(_后端目录), str(_测试目录)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.modules import 邻区禁借容 as 借禁  # noqa: E402
from 旁路袋 import 旁路灌区票, 旁路直抬本账  # noqa: E402


def test_样张底料正好14条且全为邻票():
    样张 = 借禁.载入样张()
    assert len(样张) == 14
    assert {r["本区号"] for r in 样张} == {"Z-A", "Z-B"}
    for r in 样张:
        assert r["邻区号"] != r["本区号"]
        assert r["期望错码"] == "邻区借上限"
    assert sum(1 for r in 样张 if r["本区号"] == "Z-A") == 8
    assert sum(1 for r in 样张 if r["本区号"] == "Z-B") == 6
    # 夹具文件与内置兜底同一份
    夹具路径 = Path(__file__).resolve().parents[2] / "fixtures" / "借禁样张.json"
    assert 夹具路径.exists()
    import json
    盘上 = json.loads(夹具路径.read_text(encoding="utf-8"))
    assert len(盘上) == 14


def test_十四样张按本区号过滤邻票拒行():
    样张 = 借禁.载入样张()
    with 借禁.开库() as c:
        借禁.种子样张环境(c, 样张)
        结果 = {}
        for r in 样张:
            结果[r["样号"]] = 借禁.入口问询(
                c, 本区号=r["本区号"], 邻区号=r["邻区号"],
                票型="邻", 票号=r["票号"], 现在=1_700_000_000 + int(r["样号"][1:]),
            )
        # 验收过滤画法：按本区号筛邻票拒行
        for 本, 期望数 in (("Z-A", 8), ("Z-B", 6)):
            拒行 = [
                (r, 结果[r["样号"]]) for r in 样张
                if r["本区号"] == 本 and not 结果[r["样号"]]["ok"]
                and 结果[r["样号"]]["错码"] == "邻区借上限"
            ]
            assert len(拒行) == 期望数
            for 样, 果 in 拒行:
                assert 果["前缀"] == "借禁"
                assert 果["本区号"] == 本 and 果["邻区号"] == 样["邻区号"]
                assert 果["条号"] and 本 in 果["条号"] and 样["邻区号"] in 果["条号"]
                条 = c.execute(
                    "SELECT * FROM 借禁条 WHERE 条号=?", (果["条号"],)
                ).fetchone()
                assert 条 is not None
                assert 条["本区号"] == 本 and 条["邻区号"] == 样["邻区号"]
                assert 条["通道"] == "上限账" and 条["前缀"] == "借禁"
                # 每条拒行都没有抬账
                assert c.execute(
                    "SELECT 已用 FROM 区上限账 WHERE 本区号=?", (本,)
                ).fetchone()[0] == 4
        assert 借禁.借禁水位(c) == 14
        assert c.execute(
            "SELECT COUNT(DISTINCT 条号) FROM 借禁条"
        ).fetchone()[0] == 14
        k_a = 借禁.借禁核对(c, "Z-A")
        k_b = 借禁.借禁核对(c, "Z-B")
        assert k_a["借禁条数"] == 8 and k_b["借禁条数"] == 6
        assert k_a["核对位"] == "通过" and k_b["核对位"] == "通过"


def test_跑样张批量端点函数14拒():
    with 借禁.开库() as c:
        out = 借禁.跑样张(c, 运行号="验收-001")
        assert out["总数"] == 14 and out["拒行数"] == 14
        assert all(x["结果"]["错码"] == "邻区借上限" for x in out["行"])
        assert 借禁.借禁水位(c) == 14
        # 同库再跑一轮（不同运行号、不同票号）不撞键、不叠期初
        out2 = 借禁.跑样张(c, 运行号="验收-002")
        assert out2["拒行数"] == 14 and 借禁.借禁水位(c) == 28
        assert 借禁.借禁核对(c, "Z-A")["账实一致"] is True


def test_入口失败闭_缺本区号与无账区():
    with 借禁.peer_quota_ok() as q:
        c = q.c
        with 借禁.须违规("缺本区号"):
            借禁.入口问询(c, 本区号="  ", 票型="本")
        with 借禁.须违规("本区上限账缺失"):
            借禁.入口问询(c, 本区号="Z-UNKNOWN", 邻区号="Z-N1", 票型="邻", 票号="无账-1")
        # 失败闭不得留下任何票/条
        assert c.execute("SELECT COUNT(*) FROM 问询池 WHERE 问号='无账-1'").fetchone()[0] == 0
        assert 借禁.借禁水位(c) == 0


def test_入口失败闭_邻票缺邻区号():
    with 借禁.peer_quota_ok() as q:
        c = q.c
        with 借禁.须违规("邻票缺邻区号"):
            借禁.入口问询(c, 本区号="Z-A", 票型="邻", 票号="缺邻-1")


def test_单通道守卫_双通道并记即错():
    with 借禁.peer_quota_ok() as q:
        c = q.c
        借禁.入口问询(c, 本区号="Z-A", 邻区号="Z-N1", 票型="邻", 票号="通道-1")
        # 直接注入第二通道并记
        c.execute(
            "INSERT INTO 借禁条(条号,本区号,邻区号,票号,错码,前缀,通道,因,时) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            ("条-第二", "Z-A", "Z-N1", "通道-1", "邻区借上限", "借禁",
             "问询池入口拒位", "并记", 借禁._now()),
        )
        c.commit()
        异常 = 借禁.通道异常清单(c)
        assert any(x["票号"] == "通道-1" and "上限账" in x["通道集"]
                   and "问询池入口拒位" in x["通道集"] for x in 异常)
        with 借禁.须违规("双通道并记"):
            借禁.验单通道(c, "通道-1")
        k = 借禁.借禁核对(c, "Z-A")
        assert k["核对位"] == "未齐" and k["通道异常"]


def test_旁路顶替不了借禁水位与账实核对():
    with 借禁.peer_quota_ok(上限=10, 已用=2) as q:
        c = q.c
        for i in range(5):
            旁路灌区票(c, 票号=f"旁路-批-{i}", 本区号="Z-A",
                      邻区号=[f"Z-N{(i % 4) + 1}"])
        # 旁路直抬账（不留流水/条）→ 账实核对立刻抓出
        旁路直抬本账(c, 本区号="Z-A", 增量=2, 票号="旁路-抬-1")
        k = 借禁.借禁核对(c, "Z-A")
        assert k["已用"] == 4 and k["账实一致"] is False and k["核对位"] == "未齐"
        # 旁路再多次也不产生借禁水位
        assert 借禁.借禁水位(c, "Z-A") == 0
        with 借禁.须违规("无条抬已用"):
            借禁.邻借抬已用(c, 本区号="Z-A", 邻区号="Z-N1", 票号="旁路-批-0")
        # 正经入口一条邻拒后，水位只认工程袋的条
        r = 借禁.入口问询(c, 本区号="Z-A", 邻区号="Z-N1", 票型="邻", 票号="正-水位-1")
        assert r["错码"] == "邻区借上限"
        assert 借禁.借禁水位(c, "Z-A") == 1


def test_真并发邻票只能红自用全绿():
    with 借禁.peer_quota_ok(上限=20, 已用=2) as q:
        邻数, 本数 = 16, 6
        屏障 = threading.Barrier(邻数 + 本数)
        结果: list[tuple[str, dict]] = []
        锁 = threading.Lock()

        def 跑(kind: str, i: int) -> None:
            c = q.新连接()
            try:
                屏障.wait(timeout=15)  # 所有线程同窗释放
                if kind == "邻":
                    r = 借禁.入口问询(
                        c, 本区号="Z-A", 邻区号=f"Z-N{(i % 4) + 1}",
                        票型="邻", 票号=f"并发-邻-{i:02d}",
                    )
                else:
                    r = 借禁.入口问询(
                        c, 本区号="Z-A", 票型="本", 票号=f"并发-本-{i:02d}",
                    )
                with 锁:
                    结果.append((kind, r))
            finally:
                c.close()

        with ThreadPoolExecutor(max_workers=邻数 + 本数) as ex:
            futs = [ex.submit(跑, "邻", i) for i in range(邻数)]
            futs += [ex.submit(跑, "本", i) for i in range(本数)]
            for f in futs:
                f.result(timeout=30)

        邻果 = [r for k, r in 结果 if k == "邻"]
        本果 = [r for k, r in 结果 if k == "本"]
        assert len(邻果) == 邻数
        assert all((not r["ok"]) and r["错码"] == "邻区借上限" for r in 邻果), 邻果
        assert len(本果) == 本数
        assert all(r["ok"] for r in 本果), 本果
        # 真并发下各自用票拿到的已用是连续的 3..8（顺序不绑定票号）
        assert sorted(r["已用"] for r in 本果) == list(range(2 + 1, 2 + 本数 + 1))
        k = 借禁.借禁核对(q.c, "Z-A")
        assert k["已用"] == 2 + 本数 == 8
        assert k["借禁条数"] == 邻数
        assert k["账实一致"] is True and k["核对位"] == "通过"
        assert c_计数(q, "借禁条") == 邻数


def c_计数(q, 表: str) -> int:
    c = q.新连接()
    try:
        return c.execute(f"SELECT COUNT(*) FROM {表}").fetchone()[0]
    finally:
        c.close()


def test_pytest夹具peer_quota_ok(peer_quota_ok):  # noqa: F811 - 由 conftest 注入
    q = peer_quota_ok
    assert q.本区号 == "Z-A" and q.上限 == 20 and q.已用初 == 2
    r = 借禁.入口问询(q.c, 本区号="Z-A", 票型="本", 票号="夹具-自用")
    assert r["ok"] is True and r["已用"] == 3


def test_http邻区禁借入口与核对端点():
    try:
        from fastapi.testclient import TestClient
        from app.main import app
        import app.db as dbmod
        import sqlite3 as _sq
    except Exception as e:  # 无 fastapi/httpx 的精简环境跳过 HTTP 层
        print(f"[跳过] HTTP 端点用例（依赖缺失）：{e}")
        return

    with tempfile.TemporaryDirectory(prefix="dnspin-http-") as d:
        库 = Path(d) / "析钉.db"
        with patch.object(dbmod, "库路径", 库):
            with TestClient(app) as client:
                r = client.get("/api/邻区禁借/核对", params={"本区号": "Z-A"})
                assert r.status_code == 200, r.text
                k = r.json()
                assert k["本区号"] == "Z-A" and k["已用"] == 4 and k["上限"] == 4
                assert k["灯态"] == "满" and k["借禁有无"] is False

                r = client.post("/api/邻区禁借/入口", json={
                    "本区号": "Z-A", "邻区号": "Z-N1", "票型": "邻", "票号": "http-邻-1",
                })
                assert r.status_code == 200, r.text
                j = r.json()
                assert j["ok"] is False and j["错码"] == "邻区借上限"
                assert j["前缀"] == "借禁" and j["条号"] and "Z-A" in j["条号"]

                r = client.get("/api/邻区禁借/借禁条", params={"本区号": "Z-A"})
                assert r.status_code == 200
                rows = r.json()
                assert len(rows) == 1 and rows[0]["条号"] == j["条号"]
                assert rows[0]["本区号"] == "Z-A" and rows[0]["邻区号"] == "Z-N1"

                # 本区已满：自用也满拒
                r = client.post("/api/邻区禁借/入口", json={
                    "本区号": "Z-A", "票型": "本", "票号": "http-本-满",
                })
                assert r.json()["错码"] == "本区上限已满"

                # 种一个健康区，HTTP 自用绿、已用 +1
                cc = _sq.connect(str(库))
                cc.row_factory = _sq.Row
                借禁.种子上限账(cc, "Z-H", 10, 2)
                cc.close()
                r = client.post("/api/邻区禁借/入口", json={
                    "本区号": "Z-H", "票型": "本", "票号": "http-本-绿",
                })
                j = r.json()
                assert j["ok"] is True and j["已用"] == 3 and j["上限"] == 10

                r = client.get("/api/邻区禁借/样张")
                assert r.status_code == 200 and len(r.json()["样张"]) == 14

                r = client.post("/api/邻区禁借/跑样张", json={"运行号": "http-验收"})
                j = r.json()
                assert r.status_code == 200 and j["总数"] == 14 and j["拒行数"] == 14

                r = client.post("/api/邻区禁借/清残", json={"本区号": "Z-A"})
                assert r.status_code == 200 and r.json()["ok"] is True


if __name__ == "__main__":
    import inspect

    失败 = 0
    总数 = 0
    for 名, fn in sorted(globals().items()):
        if not (名.startswith("test_") and callable(fn)):
            continue
        sig = inspect.signature(fn)
        if any(p.default is inspect.Parameter.empty and p.kind in
               (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY) for p in sig.parameters.values()):
            # 带 pytest 夹具参数的用例交给 pytest/conftest，精简 runner 不直跑
            print(f"[跳过] {名}（需 pytest 夹具）")
            continue
        总数 += 1
        try:
            fn()
            print(f"[绿] {名}")
        except Exception:  # noqa: BLE001
            失败 += 1
            print(f"[红] {名}")
            traceback.print_exc()
    print(f"\ntest_借容入口：{总数 - 失败}/{总数} 通过（夹具用例与 HTTP 用例见上）")
    sys.exit(1 if 失败 else 0)
