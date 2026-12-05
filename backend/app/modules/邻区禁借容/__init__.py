"""邻区禁借容：邻票不得耗本区上限；借禁条与本区上限账同事务。

职责边界（本袋＝借禁工程袋，全部判定与记账都在这里）：

* 唯一判定入口 :func:`入口问询` 与问询同入口、失败闭：
  - 本票（票属区＝本区号）：本区上限账有余量才放行，``已用 + 1``，
    账、流水、问询池主写、命中账旁听在同一事务内落库。
  - 邻票（邻区号 != 本区号）：**绝不抬本区已用**；同一事务写一条
    借禁条（含本区号、邻区号、条号，通道固定为 ``上限账``）与一条
    零变动上限账流水，问询池落 ``拒-邻区借上限``，返回错码
    ``邻区借上限``、前缀 ``借禁``。
* 借禁条只留 ``上限账`` 一条通道；同票号出现 ``问询池入口拒位``
  等第二通道并记时，:func:`验单通道` 判 ``双通道并记即错``。
* 低层借抬路径 :func:`邻借抬已用` 永远失败闭：无条 → ``无条抬已用``；
  有条（借禁条在案）→ ``有禁仍抬``。借禁条是拒禁凭证，不是借额授权。
* :func:`清借禁残` / :func:`半写回滚` 回收砍半残账（半写流水回滚、
  残标记清除），砍半的 +1 不许冒充合法抬账。

旁路（直接写问询池 / 直接改账的旧路径）在 ``backend/tests/旁路袋.py``
里单独模拟，与本袋分开放；旁路既不产生借禁水位，也顶替不了借禁条。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

# ── 词表（错码 / 前缀 / 通道 / 票型）──────────────────────────────────────
错码_邻区借上限 = "邻区借上限"
错码_本区已满 = "本区上限已满"
前缀_借禁 = "借禁"

通道_上限账 = "上限账"          # 借禁条唯一保留通道：与本区上限账同事务
通道_入口拒位 = "问询池入口拒位"  # 另一条候选通道；与账通道并记即错

票型_本 = "本"
票型_邻 = "邻"

默认本区号 = "Z-A"
默认邻区号 = "Z-N1"
默认邻区表 = ["Z-N1", "Z-N2", "Z-N3", "Z-N4"]
样张本区号 = ["Z-A", "Z-B"]

# 借禁验收 14 样张：全部是邻票拒行，按本区号过滤。
# 数据名只使用中性区号/样号，不把跨区串格、池容故事写进料名。
内置样张: list[dict[str, str]] = [
    {"样号": "Y01", "本区号": "Z-A", "邻区号": "Z-N1", "票号": "样-Y01", "期望错码": 错码_邻区借上限},
    {"样号": "Y02", "本区号": "Z-A", "邻区号": "Z-N2", "票号": "样-Y02", "期望错码": 错码_邻区借上限},
    {"样号": "Y03", "本区号": "Z-A", "邻区号": "Z-N3", "票号": "样-Y03", "期望错码": 错码_邻区借上限},
    {"样号": "Y04", "本区号": "Z-A", "邻区号": "Z-N4", "票号": "样-Y04", "期望错码": 错码_邻区借上限},
    {"样号": "Y05", "本区号": "Z-A", "邻区号": "Z-N1", "票号": "样-Y05", "期望错码": 错码_邻区借上限},
    {"样号": "Y06", "本区号": "Z-A", "邻区号": "Z-N2", "票号": "样-Y06", "期望错码": 错码_邻区借上限},
    {"样号": "Y07", "本区号": "Z-A", "邻区号": "Z-N3", "票号": "样-Y07", "期望错码": 错码_邻区借上限},
    {"样号": "Y08", "本区号": "Z-A", "邻区号": "Z-N4", "票号": "样-Y08", "期望错码": 错码_邻区借上限},
    {"样号": "Y09", "本区号": "Z-B", "邻区号": "Z-N1", "票号": "样-Y09", "期望错码": 错码_邻区借上限},
    {"样号": "Y10", "本区号": "Z-B", "邻区号": "Z-N2", "票号": "样-Y10", "期望错码": 错码_邻区借上限},
    {"样号": "Y11", "本区号": "Z-B", "邻区号": "Z-N3", "票号": "样-Y11", "期望错码": 错码_邻区借上限},
    {"样号": "Y12", "本区号": "Z-B", "邻区号": "Z-N4", "票号": "样-Y12", "期望错码": 错码_邻区借上限},
    {"样号": "Y13", "本区号": "Z-B", "邻区号": "Z-N2", "票号": "样-Y13", "期望错码": 错码_邻区借上限},
    {"样号": "Y14", "本区号": "Z-B", "邻区号": "Z-N4", "票号": "样-Y14", "期望错码": 错码_邻区借上限},
]

DDL = """
CREATE TABLE IF NOT EXISTS 区目录 (
  区号 TEXT PRIMARY KEY,
  区名 TEXT NOT NULL,
  角标 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 区上限账 (
  本区号 TEXT PRIMARY KEY,
  上限 INTEGER NOT NULL,
  已用 INTEGER NOT NULL DEFAULT 0,
  版本 INTEGER NOT NULL DEFAULT 0,
  更新时 REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS 上限账流水 (
  流水号 TEXT PRIMARY KEY,
  本区号 TEXT NOT NULL,
  变动 INTEGER NOT NULL,
  变动后 INTEGER NOT NULL,
  票号 TEXT NOT NULL,
  票型 TEXT NOT NULL,
  条号 TEXT,
  通道 TEXT NOT NULL,
  态 TEXT NOT NULL,
  时 REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS 借禁条 (
  条号 TEXT PRIMARY KEY,
  本区号 TEXT NOT NULL,
  邻区号 TEXT NOT NULL,
  票号 TEXT NOT NULL,
  错码 TEXT NOT NULL,
  前缀 TEXT NOT NULL,
  通道 TEXT NOT NULL,
  因 TEXT NOT NULL DEFAULT '',
  时 REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_借禁条_本 ON 借禁条(本区号);
CREATE INDEX IF NOT EXISTS idx_借禁条_票 ON 借禁条(票号);
CREATE TABLE IF NOT EXISTS 半写残 (
  残键 TEXT PRIMARY KEY,
  票号 TEXT NOT NULL,
  本区号 TEXT NOT NULL,
  残说明 TEXT NOT NULL,
  时 REAL NOT NULL
);
-- 与底座析钉栈共用的主写/旁听表，IF NOT EXISTS 保证本袋可独立建库。
CREATE TABLE IF NOT EXISTS 问询池 (
  问号 TEXT PRIMARY KEY,
  名键 TEXT NOT NULL,
  态 TEXT NOT NULL,
  入时 REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS 命中账 (
  账号 TEXT PRIMARY KEY,
  问号 TEXT NOT NULL,
  名键 TEXT NOT NULL,
  命中态 TEXT NOT NULL,
  时 REAL NOT NULL
);
"""


class 借禁违规(ValueError):
    """邻区借上限判定/记账违规；消息统一带 ``借禁`` 前缀。"""

    def __init__(self, 消息: str, *, 因: str = "", 错码: str = 错码_邻区借上限,
                 前缀: str = 前缀_借禁,
                 本区号: str | None = None, 邻区号: str | None = None, 票号: str | None = None):
        self.因 = 因 or 消息
        self.错码 = 错码
        self.前缀 = 前缀
        self.本区号 = 本区号
        self.邻区号 = 邻区号
        self.票号 = 票号
        段 = [f"{前缀}:{错码}:{消息}"]
        if 因 and 因 != 消息:
            段.append(f"因={因}")
        if 本区号:
            段.append(f"本区号={本区号}")
        if 邻区号:
            段.append(f"邻区号={邻区号}")
        if 票号:
            段.append(f"票号={票号}")
        super().__init__(" | ".join(段))


@contextmanager
def 须违规(因包含: str | None = None) -> Iterator[None]:
    """测试辅助：断言块内必须抛 :class:`借禁违规`，且消息含指定片段。"""
    try:
        yield
    except 借禁违规 as e:
        if 因包含 and 因包含 not in (str(e) + e.因):
            raise AssertionError(f"违规原因应含 {因包含!r}，实际：{e}") from e
    else:
        raise AssertionError("应当抛出借禁违规（失败闭），但调用成功返回")


def _now() -> float:
    return time.time()


def _hex() -> str:
    return uuid.uuid4().hex[:12]


def 初始化(c: sqlite3.Connection) -> None:
    """建表（幂等）。调用方负责事务归属；本函数提交一次。"""
    c.executescript(DDL)
    c.commit()


def 载入样张(路径: str | Path | None = None) -> list[dict[str, str]]:
    """读 14 张借禁验收样张；找不到夹具文件时回退内置同一份。"""
    候选: list[Path] = []
    if 路径:
        候选.append(Path(路径))
    env = os.environ.get("预置目录")
    if env:
        候选.append(Path(env) / "借禁样张.json")
    候选.append(Path(__file__).resolve().parents[4] / "fixtures" / "借禁样张.json")
    for p in 候选:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list) and len(data) >= 14:
                return data
        except (OSError, json.JSONDecodeError):
            continue
    return [dict(r) for r in 内置样张]


def 种子区目录(c: sqlite3.Connection, 区表: list[tuple[str, str, str]] | None = None) -> None:
    区表 = 区表 or [
        (默认本区号, "A区", "本账"),
        ("Z-B", "B区", "本账"),
        ("Z-N1", "邻一", "邻"),
        ("Z-N2", "邻二", "邻"),
        ("Z-N3", "邻三", "邻"),
        ("Z-N4", "邻四", "邻"),
    ]
    ts = _now()
    for 区号, 区名, 角标 in 区表:
        c.execute(
            "INSERT OR IGNORE INTO 区目录(区号,区名,角标) VALUES(?,?,?)",
            (区号, 区名, 角标),
        )
    c.commit()


def 种子上限账(c: sqlite3.Connection, 本区号: str, 上限: int, 已用: int, *,
              带期初流水: bool = True, 时: float | None = None) -> None:
    """写/重置一个本区上限账，并补一条期初流水（账实核对的基线）。"""
    ts = 时 if 时 is not None else _now()
    if 已用 < 0 or 上限 < 0 or 已用 > 上限:
        raise 借禁违规("种子配额越界", 错码="种子参数")
    c.execute(
        "INSERT INTO 区上限账(本区号,上限,已用,版本,更新时) VALUES(?,?,?,1,?) "
        "ON CONFLICT(本区号) DO UPDATE SET 上限=excluded.上限, 已用=excluded.已用, "
        "版本=区上限账.版本+1, 更新时=excluded.更新时",
        (本区号, 上限, 已用, ts),
    )
    if 带期初流水:
        # 确定性流水号：同区重复种子不会叠加期初基线。
        c.execute(
            "INSERT OR IGNORE INTO 上限账流水(流水号,本区号,变动,变动后,票号,票型,条号,通道,态,时) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (f"期初-{本区号}", 本区号, 已用, 已用, "期初", 票型_本, None,
             通道_上限账, "期初", ts),
        )
    c.commit()


def 种子本区已满(c: sqlite3.Connection, 本区号: str = 默认本区号, *,
                 上限: int = 4, 邻区表: list[str] | None = None) -> None:
    """seed 场景：本区上限已满（已用==上限）。"""
    种子区目录(c, [(本区号, f"{本区号}区", "本账")] +
              [(z, f"{z}区", "邻") for z in (邻区表 or 默认邻区表)])
    种子上限账(c, 本区号, 上限, 上限)


def 种子样张环境(c: sqlite3.Connection, 样张: list[dict[str, str]] | None = None) -> list[dict[str, str]]:
    """把 14 样张涉及的本区号都种成「本区已满」，并登记全部区目录。"""
    样张 = 样张 or 载入样张()
    区集: dict[str, set[str]] = {}
    for r in 样张:
        区集.setdefault(r["本区号"], set()).add(r["邻区号"])
    目录 = []
    for 本, 邻s in 区集.items():
        目录.append((本, f"{本}区", "本账"))
        for 邻 in sorted(邻s):
            目录.append((邻, f"{邻}区", "邻"))
    种子区目录(c, 目录)
    for 本 in 区集:
        种子上限账(c, 本, 上限=4, 已用=4)
    return 样张


@contextmanager
def 开库(路径: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """开一个已建表的库连接；``路径`` 为 None 时用临时文件库，退出即删。"""
    临时目录: str | None = None
    if 路径 is None:
        临时目录 = tempfile.mkdtemp(prefix="dnspin-邻禁-")
        路径 = Path(临时目录) / "借禁.db"
    c = sqlite3.connect(str(路径), timeout=10.0)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=8000")
    try:
        初始化(c)
        yield c
    finally:
        c.close()
        if 临时目录:
            shutil.rmtree(临时目录, ignore_errors=True)


class 夹具句:
    """peer_quota_ok / peer_quota_torn 夹具句柄。"""

    def __init__(self, c: sqlite3.Connection, 路径: Path, 本区号: str, 邻区号: str,
                 上限: int, 已用初: int, 临时目录: str | None = None, **extra: Any):
        self.c = c
        self.路径 = 路径
        self.本区号 = 本区号
        self.邻区号 = 邻区号
        self.上限 = 上限
        self.已用初 = 已用初
        self.临时目录 = 临时目录
        self.__dict__.update(extra)

    def 新连接(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.路径), timeout=10.0)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA busy_timeout=8000")
        return c

    def close(self) -> None:
        try:
            self.c.close()
        finally:
            if self.临时目录:
                shutil.rmtree(self.临时目录, ignore_errors=True)

    def __enter__(self) -> "夹具句":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


@contextmanager
def peer_quota_ok(路径: str | Path | None = None, 本区号: str = 默认本区号,
                  邻区号: str = 默认邻区号, 上限: int = 20, 已用: int = 2) -> Iterator[夹具句]:
    """夹具 peer_quota_ok：本区配额健康（有余量），自用可绿、已用 +1 可断言。"""
    临时目录 = None
    if 路径 is None:
        临时目录 = tempfile.mkdtemp(prefix="peer_quota_ok-")
        路径 = Path(临时目录) / "借禁.db"
    p = Path(路径)
    c = sqlite3.connect(str(p), timeout=10.0)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=8000")
    try:
        初始化(c)
        种子区目录(c)
        种子上限账(c, 本区号, 上限, 已用)
        yield 夹具句(c, p, 本区号, 邻区号, 上限, 已用, 临时目录)
    finally:
        c.close()
        if 临时目录:
            shutil.rmtree(临时目录, ignore_errors=True)


@contextmanager
def peer_quota_torn(路径: str | Path | None = None, 本区号: str = 默认本区号,
                    邻区号: str = 默认邻区号, 上限: int = 6, 已用: int = 4,
                    残票号: str = "TORN-邻-001") -> Iterator[夹具句]:
    """夹具 peer_quota_torn：砍半现场——账已被邻票抬 +1，借禁条栏空、留半写残。"""
    临时目录 = None
    if 路径 is None:
        临时目录 = tempfile.mkdtemp(prefix="peer_quota_torn-")
        路径 = Path(临时目录) / "借禁.db"
    p = Path(路径)
    c = sqlite3.connect(str(p), timeout=10.0)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=8000")
    try:
        初始化(c)
        种子区目录(c)
        种子上限账(c, 本区号, 上限, 已用)
        造半写残(c, 本区号=本区号, 邻区号=邻区号, 票号=残票号, 抬变动=1)
        yield 夹具句(c, p, 本区号, 邻区号, 上限, 已用, 临时目录,
                    残票号=残票号, 残后已用=已用 + 1)
    finally:
        c.close()
        if 临时目录:
            shutil.rmtree(临时目录, ignore_errors=True)


# ── 核心判定入口 ────────────────────────────────────────────────────────────

def 归一票型(本区号: str, 邻区号: str | None, 票型: str | None) -> str:
    if 票型 in (票型_本, 票型_邻):
        return 票型
    if 邻区号 and str(邻区号).strip() != str(本区号).strip():
        return 票型_邻
    return 票型_本


def _票名键(票型: str, 本区号: str, 邻区号: str | None) -> str:
    邻 = 邻区号 or 本区号
    return f"区票:{票型}:{本区号}:{邻}"


def 写借禁条(c: sqlite3.Connection, *, 本区号: str, 邻区号: str, 票号: str,
             条号: str | None = None, 通道: str = 通道_上限账, 因: str = "",
             现在: float | None = None) -> str:
    """写借禁条的唯一合法写口；通道只允许 ``上限账``。"""
    if 通道 != 通道_上限账:
        raise 借禁违规(f"借禁条只留一条通道（{通道_上限账}），不得走 {通道}",
                     因="通道非法", 本区号=本区号, 邻区号=邻区号, 票号=票号)
    ts = 现在 if 现在 is not None else _now()
    条号 = 条号 or f"借禁-{本区号}-{邻区号}-{_hex()}"
    c.execute(
        "INSERT INTO 借禁条(条号,本区号,邻区号,票号,错码,前缀,通道,因,时) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (条号, 本区号, 邻区号, 票号, 错码_邻区借上限, 前缀_借禁, 通道, 因, ts),
    )
    return 条号


def 验单通道(c: sqlite3.Connection, 票号: str) -> None:
    """同一票号的借禁条只能有一个通道；双通道并记即错。"""
    rows = c.execute("SELECT DISTINCT 通道 FROM 借禁条 WHERE 票号=?", (票号,)).fetchall()
    通道集 = {r[0] for r in rows}
    if len(通道集) > 1:
        raise 借禁违规(f"同一票号 {票号} 双通道并记：{sorted(通道集)}",
                     因="双通道并记", 票号=票号)


def 入口问询(c: sqlite3.Connection, *, 本区号: str, 票号: str | None = None,
             邻区号: str | None = None, 票型: str | None = None,
             名键: str | None = None, 现在: float | None = None) -> dict[str, Any]:
    """区票问询唯一入口：判定与问询同入口，失败闭。

    返回领域结果字典（HTTP 层永远 200，红/绿看 ``ok`` 与 ``错码``）；
    参数缺失或本区账缺失等不可判定情形抛 :class:`借禁违规`。
    """
    ts = 现在 if 现在 is not None else _now()
    本 = str(本区号 or "").strip()
    if not 本:
        raise 借禁违规("入口缺本区号，失败闭", 因="缺本区号")
    邻 = str(邻区号).strip() if 邻区号 else None
    型 = 归一票型(本, 邻, 票型)
    if 型 == 票型_邻 and not 邻:
        邻 = 本  # 显式邻票却没给邻区号：无法构成跨区，按失败闭处理
        raise 借禁违规("邻票缺邻区号，失败闭", 因="邻票缺邻区号", 本区号=本)
    票号 = str(票号 or f"票-{型}-{本}-{int(ts * 1000)}-{_hex()}")
    键 = 名键 or _票名键(型, 本, 邻)

    账 = c.execute("SELECT * FROM 区上限账 WHERE 本区号=?", (本,)).fetchone()
    if 账 is None:
        raise 借禁违规(f"本区上限账缺失：{本}，失败闭", 因="本区账缺失", 本区号=本, 票号=票号)

    try:
        if 型 == 票型_邻:
            return _拒邻票(c, 账=账, 本=本, 邻=邻 or 本, 票号=票号, 键=键, ts=ts)
        return _放本票(c, 账=账, 本=本, 票号=票号, 键=键, ts=ts)
    except 借禁违规:
        c.rollback()
        raise
    except Exception:
        c.rollback()
        raise


def _写池与账(c: sqlite3.Connection, *, 票号: str, 键: str, 池态: str,
              命中态: str, ts: float) -> None:
    c.execute(
        "INSERT INTO 问询池(问号,名键,态,入时) VALUES(?,?,?,?)",
        (票号, 键, 池态, ts),
    )
    c.execute(
        "INSERT INTO 命中账(账号,问号,名键,命中态,时) VALUES(?,?,?,?,?)",
        (f"账-{票号}", 票号, 键, 命中态, ts),
    )


def _拒邻票(c: sqlite3.Connection, *, 账: sqlite3.Row, 本: str, 邻: str,
            票号: str, 键: str, ts: float) -> dict[str, Any]:
    # 同票号不得重复记条（防重复通道/重复抬判）
    旧条 = c.execute("SELECT COUNT(*) FROM 借禁条 WHERE 票号=?", (票号,)).fetchone()[0]
    if 旧条:
        raise 借禁违规("同票号已记借禁条，不得重复并记", 因="重复记条",
                     本区号=本, 邻区号=邻, 票号=票号)
    # 关键不变量：邻票路径不 UPDATE 区上限账.已用。
    条号 = 写借禁条(
        c, 本区号=本, 邻区号=邻, 票号=票号,
        因="邻票不得耗本区上限（本区已满仍不得抬）", 现在=ts,
    )
    # 上限账通道留一条零变动流水：账与条同事务、可对账。
    c.execute(
        "INSERT INTO 上限账流水(流水号,本区号,变动,变动后,票号,票型,条号,通道,态,时) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (f"流水-{_hex()}", 本, 0, 账["已用"], 票号, 票型_邻, 条号,
         通道_上限账, "邻拒", ts),
    )
    _写池与账(c, 票号=票号, 键=键, 池态=f"拒-{错码_邻区借上限}",
             命中态="邻区借上限拒", ts=ts)
    c.commit()
    return {
        "ok": False, "红": True,
        "错码": 错码_邻区借上限, "前缀": 前缀_借禁,
        "因": "邻票不得耗本区上限",
        "条号": 条号, "本区号": 本, "邻区号": 邻, "票号": 票号, "名键": 键,
        "已用": 账["已用"], "上限": 账["上限"], "借禁有无": True,
        "通道": 通道_上限账,
    }


def _放本票(c: sqlite3.Connection, *, 账: sqlite3.Row, 本: str,
             票号: str, 键: str, ts: float) -> dict[str, Any]:
    # 条件更新守住上限：只有 已用<上限 才 +1，rowcount=0 即已满。
    cur = c.execute(
        "UPDATE 区上限账 SET 已用=已用+1, 版本=版本+1, 更新时=? "
        "WHERE 本区号=? AND 已用<上限",
        (ts, 本),
    )
    if cur.rowcount == 0:
        _写池与账(c, 票号=票号, 键=键, 池态=f"满拒-{错码_本区已满}",
                  命中态="本区满拒", ts=ts)
        c.commit()
        return {
            "ok": False, "红": True, "错码": 错码_本区已满, "前缀": "上限",
            "因": "本区上限已满，自用也无可放余量",
            "本区号": 本, "票号": 票号, "名键": 键,
            "已用": 账["上限"], "上限": 账["上限"], "借禁有无": False,
        }
    新账 = c.execute("SELECT 已用,上限 FROM 区上限账 WHERE 本区号=?", (本,)).fetchone()
    c.execute(
        "INSERT INTO 上限账流水(流水号,本区号,变动,变动后,票号,票型,条号,通道,态,时) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (f"流水-{_hex()}", 本, 1, 新账["已用"], 票号, 票型_本, None,
         通道_上限账, "成", ts),
    )
    _写池与账(c, 票号=票号, 键=键, 池态="放行-本区自用",
             命中态="本区自用放行", ts=ts)
    c.commit()
    return {
        "ok": True, "绿": True, "错码": None, "前缀": None,
        "本区号": 本, "票号": 票号, "名键": 键,
        "已用": 新账["已用"], "上限": 新账["上限"],
        "余量": 新账["上限"] - 新账["已用"], "借禁有无": False,
    }


# ── 低层抬账守卫（无条抬已用即错 / 有条仍抬亦错）──────────────────────────

def 合法已用(c: sqlite3.Connection, 本区号: str) -> int:
    """由期初 + 已成交流水重算的合法已用（半写/回滚流水不计）。"""
    row = c.execute(
        "SELECT COALESCE(SUM(变动),0) AS s FROM 上限账流水 "
        "WHERE 本区号=? AND 态 IN ('期初','成')",
        (本区号,),
    ).fetchone()
    return int(row["s"])


def 借禁水位(c: sqlite3.Connection, 本区号: str | None = None) -> int:
    """借禁水位＝在案借禁条条数；旁路直写不产生水位。"""
    if 本区号:
        return c.execute("SELECT COUNT(*) FROM 借禁条 WHERE 本区号=?", (本区号,)).fetchone()[0]
    return c.execute("SELECT COUNT(*) FROM 借禁条").fetchone()[0]


def 邻借抬已用(c: sqlite3.Connection, *, 本区号: str, 邻区号: str, 票号: str,
              条号: str | None = None) -> None:
    """邻区借上限的低层抬账路径：任何情况下都失败闭，绝不改账。

    * 给了条号但查无此条，或没给条号且该票号无在案条 → ``无条抬已用``；
    * 查到在案借禁条 → 条本身就是拒禁凭证，仍抬 → ``有禁仍抬``。
    """
    账 = c.execute("SELECT 1 FROM 区上限账 WHERE 本区号=?", (本区号,)).fetchone()
    if 账 is None:
        raise 借禁违规(f"本区上限账缺失：{本区号}，失败闭", 因="本区账缺失",
                     本区号=本, 邻区号=邻区号, 票号=票号)
    条 = None
    if 条号:
        条 = c.execute("SELECT * FROM 借禁条 WHERE 条号=?", (条号,)).fetchone()
        if 条 is None:
            raise 借禁违规(f"条号 {条号} 查无借禁条，无条抬已用即错",
                         因="无条抬已用", 本区号=本区号, 邻区号=邻区号, 票号=票号)
    else:
        条 = c.execute(
            "SELECT * FROM 借禁条 WHERE 票号=? ORDER BY 时 DESC LIMIT 1", (票号,)
        ).fetchone()
    if 条 is None:
        raise 借禁违规("邻票借抬本区已用但无借禁条，无条抬已用即错",
                     因="无条抬已用", 本区号=本区号, 邻区号=邻区号, 票号=票号)
    raise 借禁违规("借禁条在案，邻票仍不得耗本区上限（有禁仍抬）",
                 因="有禁仍抬", 本区号=本区号, 邻区号=邻区号, 票号=票号)


def 抬已用(c: sqlite3.Connection, 本区号: str, 增量: int = 1, *,
           票号: str, 票型: str = 票型_本, 邻区号: str | None = None,
           条号: str | None = None) -> dict[str, Any]:
    """上限账唯一的低层改账口：本票走条件增量；邻票一律转失败闭守卫。"""
    if 票型 == 票型_邻:
        邻借抬已用(c, 本区号=本区号, 邻区号=邻区号 or 本区号,
                  票号=票号, 条号=条号)
        return {}  # 理论不可达（守卫必抛）
    if 增量 != 1:
        raise 借禁违规("自用抬账增量只允许 +1", 因="增量非法", 本区号=本区号, 票号=票号)
    ts = _now()
    cur = c.execute(
        "UPDATE 区上限账 SET 已用=已用+?, 版本=版本+1, 更新时=? "
        "WHERE 本区号=? AND 已用+?<=上限",
        (增量, ts, 本区号, 增量),
    )
    if cur.rowcount == 0:
        c.rollback()
        return {"ok": False, "错码": 错码_本区已满, "本区号": 本区号}
    新 = c.execute("SELECT 已用,上限 FROM 区上限账 WHERE 本区号=?", (本区号,)).fetchone()
    c.execute(
        "INSERT INTO 上限账流水(流水号,本区号,变动,变动后,票号,票型,条号,通道,态,时) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (f"流水-{_hex()}", 本区号, 增量, 新["已用"], 票号, 票型_本, None,
         通道_上限账, "成", ts),
    )
    c.commit()
    return {"ok": True, "已用": 新["已用"], "上限": 新["上限"]}


# ── 半写残 / 回滚 / 清残 ───────────────────────────────────────────────────

def 造半写残(c: sqlite3.Connection, *, 本区号: str = 默认本区号, 邻区号: str = 默认邻区号,
             票号: str = "TORN-邻-001", 抬变动: int = 1) -> dict[str, Any]:
    """造出「砍半」现场：旧旁路式非原子写把账抬了、借禁条却没写，留残标记。

    仅供夹具与 ``scripts/借禁条半写.py`` 清残演示；生产入口不会产生此态。
    """
    ts = _now()
    c.execute("UPDATE 区上限账 SET 已用=已用+?, 版本=版本+1, 更新时=? WHERE 本区号=?",
              (抬变动, ts, 本区号))
    新 = c.execute("SELECT 已用 FROM 区上限账 WHERE 本区号=?", (本区号,)).fetchone()[0]
    c.execute(
        "INSERT INTO 上限账流水(流水号,本区号,变动,变动后,票号,票型,条号,通道,态,时) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (f"流水-半写-{_hex()}", 本区号, 抬变动, 新, 票号, 票型_邻, None,
         "旁路", "半写", ts),
    )
    c.execute(
        "INSERT INTO 半写残(残键,票号,本区号,残说明,时) VALUES(?,?,?,?,?)",
        (f"借禁条缺失-{票号}", 票号, 本区号, "账已抬、借禁条未写（砍半）", ts),
    )
    c.commit()
    return {"ok": True, "票号": 票号, "已用后": 新, "残": True}


def 清借禁残(c: sqlite3.Connection, 本区号: str | None = None) -> dict[str, Any]:
    """清残/回滚：把态='半写' 的抬账流水反向冲回，销半写残标记。

    整个清残在一个事务里；返回前后已用与清理计数。
    """
    ts = _now()
    前 = {r["本区号"]: r["已用"] for r in c.execute("SELECT 本区号,已用 FROM 区上限账")}
    q = "SELECT 流水号,本区号,变动 FROM 上限账流水 WHERE 态='半写'"
    args: list[Any] = []
    if 本区号:
        q += " AND 本区号=?"
        args.append(本区号)
    残流水 = c.execute(q, args).fetchall()
    回滚数 = 0
    for r in 残流水:
        c.execute(
            "UPDATE 区上限账 SET 已用=MAX(0,已用-?), 版本=版本+1, 更新时=? WHERE 本区号=?",
            (r["变动"], ts, r["本区号"]),
        )
        c.execute("UPDATE 上限账流水 SET 态='已回滚' WHERE 流水号=?", (r["流水号"],))
        回滚数 += 1
    if 本区号:
        c.execute("DELETE FROM 半写残 WHERE 本区号=?", (本区号,))
    else:
        c.execute("DELETE FROM 半写残")
    清残标记 = 回滚数  # 每条半写流水对应一条残标记（演示态）
    c.commit()
    后 = {r["本区号"]: r["已用"] for r in c.execute("SELECT 本区号,已用 FROM 区上限账")}
    return {
        "ok": True,
        "清回滚流水": 回滚数,
        "清半写残": 清残标记,
        "已用前": 前.get(本区号) if 本区号 else 前,
        "已用后": 后.get(本区号) if 本区号 else 后,
    }


def 半写回滚(c: sqlite3.Connection, 本区号: str = 默认本区号) -> dict[str, Any]:
    """test_借禁半写回滚 / 脚本清残的正式入口：清残后出核对位。"""
    报告 = 清借禁残(c, 本区号)
    核对 = 借禁核对(c, 本区号)
    return {**报告, "核对": 核对}


# ── 核对 / 查询 ────────────────────────────────────────────────────────────

def 通道异常清单(c: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = c.execute(
        "SELECT 票号, GROUP_CONCAT(DISTINCT 通道) AS 通道集, COUNT(*) AS 条数 "
        "FROM 借禁条 GROUP BY 票号 HAVING COUNT(DISTINCT 通道)>1"
    ).fetchall()
    return [dict(r) for r in rows]


def 借禁核对(c: sqlite3.Connection, 本区号: str = 默认本区号) -> dict[str, Any]:
    """核对位：交本区号、借禁有无、已用、上限（附账实一致与灯态）。"""
    账 = c.execute("SELECT * FROM 区上限账 WHERE 本区号=?", (本区号,)).fetchone()
    if 账 is None:
        raise 借禁违规(f"本区上限账缺失：{本区号}", 因="本区账缺失", 本区号=本区号)
    借禁条数 = 借禁水位(c, 本区号)
    合法 = 合法已用(c, 本区号)
    账实一致 = (int(账["已用"]) == 合法) and 0 <= int(账["已用"]) <= int(账["上限"])
    异常 = 通道异常清单(c)
    核对位 = "通过" if (账实一致 and not 异常) else "未齐"
    return {
        "本区号": 本区号,
        "借禁有无": 借禁条数 > 0,
        "借禁条数": 借禁条数,
        "已用": int(账["已用"]),
        "上限": int(账["上限"]),
        "余量": int(账["上限"]) - int(账["已用"]),
        "灯态": "满" if int(账["已用"]) >= int(账["上限"]) else "余",
        "灯依据": "本区上限账",
        "账实一致": 账实一致,
        "通道异常": 异常,
        "核对位": 核对位,
    }


def 列表账(c: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = c.execute(
        "SELECT a.本区号, a.上限, a.已用, a.版本, a.更新时, d.区名, d.角标, "
        "(SELECT COUNT(*) FROM 借禁条 j WHERE j.本区号=a.本区号) AS 借禁条数 "
        "FROM 区上限账 a LEFT JOIN 区目录 d ON d.区号=a.本区号 ORDER BY a.本区号"
    ).fetchall()
    return [dict(r) for r in rows]


def 列表借禁条(c: sqlite3.Connection, 本区号: str | None = None) -> list[dict[str, Any]]:
    if 本区号:
        rows = c.execute(
            "SELECT * FROM 借禁条 WHERE 本区号=? ORDER BY 时 DESC, 条号 DESC", (本区号,)
        ).fetchall()
    else:
        rows = c.execute("SELECT * FROM 借禁条 ORDER BY 时 DESC, 条号 DESC").fetchall()
    return [dict(r) for r in rows]


def 跑样张(c: sqlite3.Connection, 样张: list[dict[str, str]] | None = None,
           运行号: str | None = None) -> dict[str, Any]:
    """逐张跑 14 样张；每张都走同一入口，返回逐行结果（前端按本区号过滤）。"""
    样张 = 样张 or 载入样张()
    种子样张环境(c, 样张)
    运行号 = 运行号 or f"{int(_now() * 1000)}-{_hex()}"
    行 = []
    for r in 样张:
        票号 = f"{r['票号']}-{运行号}" if 运行号 else r["票号"]
        try:
            果 = 入口问询(
                c, 本区号=r["本区号"], 邻区号=r["邻区号"], 票型=票型_邻,
                票号=票号, 现在=_now(),
            )
            行.append({**r, "运行票号": 票号, "结果": 果})
        except 借禁违规 as e:
            行.append({**r, "运行票号": 票号, "结果": {
                "ok": False, "错码": e.错码, "前缀": e.前缀, "因": e.因,
                "本区号": r["本区号"], "邻区号": r["邻区号"], "条号": None,
            }})
    拒行 = [x for x in 行 if not x["结果"].get("ok") and x["结果"].get("错码") == 错码_邻区借上限]
    return {"ok": True, "运行号": 运行号, "总数": len(行), "拒行数": len(拒行), "行": 行}
