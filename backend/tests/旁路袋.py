# -*- coding: utf-8 -*-
"""旁路袋（与「借禁工程袋」``app/modules/邻区禁借容`` 分开放）。

这里模拟旧的旁路区票路径：不经过 :func:`邻区禁借容.入口问询`，
直接写问询池、甚至直接改本区上限账。

验收用途：
* 旁路区票串不进借禁判定流——不产生借禁条、不抬借禁水位；
* 旁路票号没有借禁条，低层借抬必被「无条抬已用」拦下；
* 旁路直抬账不留流水，会被 ``借禁核对.账实一致`` 抓住，
  证明旁路顶替不了借禁水位与账实核对。
"""
from __future__ import annotations

import time
import sqlite3


def 旁路灌区票(c: sqlite3.Connection, *, 票号: str, 本区号: str, 邻区号: str,
              态: str = "待处理") -> dict[str, str]:
    """旧旁路：直接往问询池插一行区票（主写表被旁路直写）。"""
    ts = time.time()
    名键 = f"旁路区票:{本区号}:{邻区号}"
    c.execute(
        "INSERT INTO 问询池(问号,名键,态,入时) VALUES(?,?,?,?)",
        (票号, 名键, 态, ts),
    )
    c.commit()
    return {"票号": 票号, "名键": 名键, "态": 态}


def 旁路直抬本账(c: sqlite3.Connection, *, 本区号: str, 增量: int = 1,
                 票号: str | None = None) -> dict:
    """旧旁路：直接 UPDATE 本区已用，不写流水、不写借禁条（砍半式抬账）。"""
    ts = time.time()
    c.execute(
        "UPDATE 区上限账 SET 已用=已用+?, 版本=版本+1, 更新时=? WHERE 本区号=?",
        (增量, ts, 本区号),
    )
    c.commit()
    已用 = c.execute("SELECT 已用 FROM 区上限账 WHERE 本区号=?", (本区号,)).fetchone()[0]
    return {"ok": True, "票号": 票号 or f"旁路抬-{ts}", "已用": 已用}
