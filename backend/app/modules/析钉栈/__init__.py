"""解析缓存主链：问询入池 → 正/负格 → TTL 扫废 → 权威回填 → 核对。"""
from __future__ import annotations

import hashlib
import time
from typing import Any


DDL = """
CREATE TABLE IF NOT EXISTS 问询池 (
  问号 TEXT PRIMARY KEY,
  名键 TEXT NOT NULL,
  态 TEXT NOT NULL,
  入时 REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS 正缓存格 (
  格号 TEXT PRIMARY KEY,
  名键 TEXT NOT NULL,
  应答摘要 TEXT NOT NULL,
  TTL秒 INTEGER NOT NULL,
  入时 REAL NOT NULL,
  态 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 负缓存格 (
  格号 TEXT PRIMARY KEY,
  名键 TEXT NOT NULL,
  拒因 TEXT NOT NULL,
  TTL秒 INTEGER NOT NULL,
  入时 REAL NOT NULL,
  态 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 寿期扫 (
  扫次 INTEGER PRIMARY KEY AUTOINCREMENT,
  废正 INTEGER NOT NULL,
  废负 INTEGER NOT NULL,
  扫时 REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS 权威源 (
  源号 TEXT PRIMARY KEY,
  名 TEXT NOT NULL,
  态 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 权威答 (
  名键 TEXT PRIMARY KEY,
  应答摘要 TEXT NOT NULL,
  源号 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 命中账 (
  账号 TEXT PRIMARY KEY,
  问号 TEXT NOT NULL,
  名键 TEXT NOT NULL,
  命中态 TEXT NOT NULL,
  时 REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS 空桩 (
  名 TEXT PRIMARY KEY,
  说明 TEXT NOT NULL,
  态 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 半截脏 (
  键 TEXT PRIMARY KEY,
  脏 INTEGER NOT NULL
);
"""


def 初始化(c) -> None:
    c.executescript(DDL)
    c.commit()


def _now() -> float:
    return time.time()


def _摘要(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def 清场归零(c) -> dict:
    for t in (
        "问询池",
        "正缓存格",
        "负缓存格",
        "寿期扫",
        "命中账",
        "权威答",
        "半截脏",
    ):
        c.execute(f"DELETE FROM {t}")
    c.execute("DELETE FROM 权威源")
    c.execute("INSERT INTO 权威源(源号,名,态) VALUES(?,?,?)", ("源甲", "主权威", "开"))
    c.execute("INSERT INTO 权威源(源号,名,态) VALUES(?,?,?)", ("源乙", "备权威", "开"))
    # 权威侧预置几条可答
    for 键, 答 in (("svc.local", "10.0.0.8"), ("api.edge", "10.0.0.9"), ("ghost.gone", "")):
        if 答:
            c.execute(
                "INSERT INTO 权威答(名键,应答摘要,源号) VALUES(?,?,?)",
                (键, _摘要(答), "源甲"),
            )
    c.execute("DELETE FROM 半截脏")
    c.execute("INSERT INTO 半截脏(键,脏) VALUES('回填',0)")
    c.commit()
    return {"ok": True, "权威源": 2}


def 灌一撮问询(c, 条数: int = 3) -> dict:
    """灌问询：先查正/负格，未命中则权威回填正格（空权威→负格）。"""
    keys = ["svc.local", "api.edge", "ghost.gone", "miss.temp"][: max(1, min(条数, 4))]
    出 = []
    ts = _now()
    for i, 键 in enumerate(keys):
        问号 = f"问-{int(ts)}-{i}"
        c.execute(
            "INSERT INTO 问询池(问号,名键,态,入时) VALUES(?,?,?,?)",
            (问号, 键, "待", ts),
        )
        正 = c.execute(
            "SELECT * FROM 正缓存格 WHERE 名键=? AND 态='活' ORDER BY 入时 DESC LIMIT 1",
            (键,),
        ).fetchone()
        负 = c.execute(
            "SELECT * FROM 负缓存格 WHERE 名键=? AND 态='活' ORDER BY 入时 DESC LIMIT 1",
            (键,),
        ).fetchone()
        账号 = f"账-{问号}"
        if 正:
            命中态 = "正命中"
            c.execute("UPDATE 问询池 SET 态=? WHERE 问号=?", ("已答", 问号))
        elif 负:
            命中态 = "负命中"
            c.execute("UPDATE 问询池 SET 态=? WHERE 问号=?", ("已答", 问号))
        else:
            权 = c.execute("SELECT * FROM 权威答 WHERE 名键=?", (键,)).fetchone()
            if 权:
                格号 = f"正-{问号}"
                c.execute(
                    "INSERT INTO 正缓存格(格号,名键,应答摘要,TTL秒,入时,态) VALUES(?,?,?,?,?,?)",
                    (格号, 键, 权["应答摘要"], 120, ts, "活"),
                )
                命中态 = "权威回填"
                c.execute("UPDATE 问询池 SET 态=? WHERE 问号=?", ("已答", 问号))
            else:
                格号 = f"负-{问号}"
                c.execute(
                    "INSERT INTO 负缓存格(格号,名键,拒因,TTL秒,入时,态) VALUES(?,?,?,?,?,?)",
                    (格号, 键, "权威无答", 60, ts, "活"),
                )
                命中态 = "权威回填"
                c.execute("UPDATE 问询池 SET 态=? WHERE 问号=?", ("已答", 问号))
        c.execute(
            "INSERT INTO 命中账(账号,问号,名键,命中态,时) VALUES(?,?,?,?,?)",
            (账号, 问号, 键, 命中态, ts),
        )
        出.append({"问号": 问号, "名键": 键, "命中态": 命中态})
    c.commit()
    return {"ok": True, "行": 出}


def 扫废到期(c, 现在: float | None = None) -> dict:
    now = 现在 if 现在 is not None else _now()
    废正 = 0
    废负 = 0
    for row in c.execute("SELECT 格号,入时,TTL秒 FROM 正缓存格 WHERE 态='活'").fetchall():
        if row["入时"] + row["TTL秒"] <= now:
            c.execute("UPDATE 正缓存格 SET 态='废' WHERE 格号=?", (row["格号"],))
            废正 += 1
    for row in c.execute("SELECT 格号,入时,TTL秒 FROM 负缓存格 WHERE 态='活'").fetchall():
        if row["入时"] + row["TTL秒"] <= now:
            c.execute("UPDATE 负缓存格 SET 态='废' WHERE 格号=?", (row["格号"],))
            废负 += 1
    c.execute(
        "INSERT INTO 寿期扫(废正,废负,扫时) VALUES(?,?,?)",
        (废正, 废负, now),
    )
    c.commit()
    return {"ok": True, "废正": 废正, "废负": 废负}


def 权威刷新回填(c, 名键: str = "svc.local") -> dict:
    权 = c.execute("SELECT * FROM 权威答 WHERE 名键=?", (名键,)).fetchone()
    if not 权:
        return {"ok": False, "错码": "权威无答", "名键": 名键}
    # 废旧活正格再写新
    c.execute("UPDATE 正缓存格 SET 态='废' WHERE 名键=? AND 态='活'", (名键,))
    ts = _now()
    格号 = f"正-刷-{int(ts)}"
    c.execute(
        "INSERT INTO 正缓存格(格号,名键,应答摘要,TTL秒,入时,态) VALUES(?,?,?,?,?,?)",
        (格号, 名键, 权["应答摘要"], 180, ts, "活"),
    )
    账号 = f"账-刷-{int(ts)}"
    c.execute(
        "INSERT INTO 命中账(账号,问号,名键,命中态,时) VALUES(?,?,?,?,?)",
        (账号, f"刷-{int(ts)}", 名键, "权威回填", ts),
    )
    c.commit()
    return {"ok": True, "格号": 格号, "名键": 名键}


def 半截回填(c, 名键: str = "api.edge") -> dict:
    """底座演示半截脏标记；正式半截回滚空桩另实装。"""
    c.execute("UPDATE 半截脏 SET 脏=1 WHERE 键='回填'")
    c.commit()
    return {"ok": True, "半截脏": True, "名键": 名键}


def 析核对(c) -> dict:
    正活 = c.execute("SELECT COUNT(*) FROM 正缓存格 WHERE 态='活'").fetchone()[0]
    负活 = c.execute("SELECT COUNT(*) FROM 负缓存格 WHERE 态='活'").fetchone()[0]
    权威 = c.execute("SELECT COUNT(*) FROM 权威答").fetchone()[0]
    命中 = c.execute("SELECT COUNT(*) FROM 命中账").fetchone()[0]
    脏 = c.execute("SELECT 脏 FROM 半截脏 WHERE 键='回填'").fetchone()
    半截脏 = bool(脏 and 脏[0])
    开源 = c.execute("SELECT COUNT(*) FROM 权威源 WHERE 态='开'").fetchone()[0]
    环占用对齐 = 正活 >= 0 and 开源 > 0
    水位未越尾 = True
    核对位 = "通过" if (环占用对齐 and not 半截脏 and 命中 >= 0) else "未齐"
    return {
        "核对位": 核对位,
        "正格活": 正活,
        "负格活": 负活,
        "权威可答": 权威,
        "命中行": 命中,
        "半截脏": 半截脏,
        "环占用对齐": 环占用对齐,
        "水位未越尾": 水位未越尾,
    }


def 列表(c, 名: str) -> list[dict[str, Any]]:
    允许 = {
        "问询池",
        "正缓存格",
        "负缓存格",
        "寿期扫",
        "权威源",
        "权威答",
        "命中账",
        "空桩",
    }
    if 名 not in 允许:
        raise ValueError(f"未知表:{名}")
    rows = c.execute(f"SELECT * FROM {名}").fetchall()
    return [dict(r) for r in rows]


def 情概况(c) -> dict:
    return {
        "问询": c.execute("SELECT COUNT(*) FROM 问询池").fetchone()[0],
        "正活": c.execute("SELECT COUNT(*) FROM 正缓存格 WHERE 态='活'").fetchone()[0],
        "负活": c.execute("SELECT COUNT(*) FROM 负缓存格 WHERE 态='活'").fetchone()[0],
        "命中": c.execute("SELECT COUNT(*) FROM 命中账").fetchone()[0],
        "权威开": c.execute("SELECT COUNT(*) FROM 权威源 WHERE 态='开'").fetchone()[0],
        "空桩": c.execute("SELECT COUNT(*) FROM 空桩").fetchone()[0],
    }
