from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import 连接
from app.modules import 析钉栈, 邻区禁借容

api = APIRouter()


class 窗体(BaseModel):
    条数: int = Field(default=3, ge=1, le=8)
    名键: str = "svc.local"
    现在: float | None = None


class 区票窗体(BaseModel):
    本区号: str = Field(..., min_length=1)
    邻区号: str | None = None
    票型: str | None = None
    票号: str | None = None
    名键: str | None = None


class 样张窗体(BaseModel):
    运行号: str | None = None


class 清残窗体(BaseModel):
    本区号: str = 邻区禁借容.默认本区号


class 种子邻区窗体(BaseModel):
    本区号: str = 邻区禁借容.默认本区号
    上限: int = Field(default=4, ge=1, le=9999)
    已用: int | None = Field(default=None, ge=0)
    模式: str = "本区已满"  # 本区已满 | 配额健康


def _run(fn, *a, **kw):
    c = 连接()
    try:
        return fn(c, *a, **kw)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    finally:
        c.close()


@api.get("/api/健康")
def 健康():
    return {"ok": True, "名": "析钉"}


@api.get("/api/情概况")
def 情概况():
    return _run(析钉栈.情概况)


@api.get("/api/列表/{name}")
def 列表(name: str):
    return _run(析钉栈.列表, name)


@api.post("/api/清场归零")
def 清场归零():
    return _run(析钉栈.清场归零)


@api.post("/api/灌一撮问询")
def 灌一撮问询(body: 窗体):
    return _run(析钉栈.灌一撮问询, body.条数)


@api.post("/api/扫废到期")
def 扫废到期(body: 窗体):
    return _run(析钉栈.扫废到期, body.现在)


@api.post("/api/权威刷新回填")
def 权威刷新回填(body: 窗体):
    return _run(析钉栈.权威刷新回填, body.名键)


@api.post("/api/半截回填")
def 半截回填(body: 窗体):
    return _run(析钉栈.半截回填, body.名键)


@api.get("/api/析核对")
def 析核对():
    return _run(析钉栈.析核对)


# ── 邻区禁借容：邻票不得耗本区上限，借禁条与上限账同事务 ──────────────────

@api.get("/api/邻区禁借/账")
def 邻区上限账():
    """各区上限账＋借禁条数：上限灯的唯一数据来源。"""
    return _run(邻区禁借容.列表账)


@api.get("/api/邻区禁借/核对")
def 邻区核对(本区号: str = 邻区禁借容.默认本区号):
    """核对位：本区号、借禁有无、已用、上限。"""
    return _run(邻区禁借容.借禁核对, 本区号)


@api.get("/api/邻区禁借/借禁条")
def 邻区借禁条(本区号: str | None = None):
    """借禁条列表，可按本区号过滤（借禁号与本区号同屏）。"""
    return _run(邻区禁借容.列表借禁条, 本区号)


@api.get("/api/邻区禁借/样张")
def 邻区样张():
    """借禁验收 14 样张（按本区号过滤邻票拒行的底料）。"""
    return {"ok": True, "样张": 邻区禁借容.载入样张()}


@api.post("/api/邻区禁借/入口")
def 邻区入口(body: 区票窗体):
    """区票问询唯一入口：判定与问询同入口，失败闭。

    邻票被拒是业务红（HTTP 200，body.ok=false、错码=邻区借上限）；
    只有参数/账缺失等不可判定情形才由 _run 转 400。
    """
    return _run(
        邻区禁借容.入口问询,
        本区号=body.本区号,
        票号=body.票号,
        邻区号=body.邻区号,
        票型=body.票型,
        名键=body.名键,
    )


@api.post("/api/邻区禁借/跑样张")
def 邻区跑样张(body: 样张窗体):
    """14 样张逐张过入口，返回逐行结果供按本区号过滤验收。"""
    return _run(邻区禁借容.跑样张, 运行号=body.运行号)


@api.post("/api/邻区禁借/种子")
def 邻区种子(body: 种子邻区窗体):
    """手动种场景：本区已满（默认）或配额健康（自用绿）。"""
    def _种(c):
        邻区禁借容.初始化(c)
        if body.模式 == "配额健康":
            已用 = body.已用 if body.已用 is not None else max(0, body.上限 - 5)
            邻区禁借容.种子区目录(c)
            邻区禁借容.种子上限账(c, body.本区号, body.上限, 已用)
        else:
            邻区禁借容.种子本区已满(c, body.本区号, 上限=body.上限)
        return 邻区禁借容.借禁核对(c, body.本区号)
    return _run(_种)


@api.post("/api/邻区禁借/清残")
def 邻区清残(body: 清残窗体):
    """半写回滚/清残：冲回砍半流水、清半写残，回核对位。"""
    return _run(邻区禁借容.半写回滚, body.本区号)
