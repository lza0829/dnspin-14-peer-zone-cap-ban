# -*- coding: utf-8 -*-
"""pytest 夹具：peer_quota_ok / peer_quota_torn。

四个交付测试文件为了能 ``python test_xxx.py`` 直接跑，内部用
``邻区禁借容.peer_quota_ok()`` 上下文工厂；这里再以同名 pytest 夹具
暴露给 pytest 用例与外部验收用例，两种入口拿到的是同一套种子状态。
"""
import sys
from pathlib import Path

_后端目录 = Path(__file__).resolve().parents[1]
if str(_后端目录) not in sys.path:
    sys.path.insert(0, str(_后端目录))

import pytest  # noqa: E402

from app.modules import 邻区禁借容 as 借禁  # noqa: E402


@pytest.fixture
def peer_quota_ok():
    """本区配额健康：上限 20、已用 2，自用放行后已用 +1 可断言。"""
    with 借禁.peer_quota_ok() as q:
        yield q


@pytest.fixture
def peer_quota_torn():
    """砍半现场：账被邻票抬 +1、借禁条栏空、留半写残，供回滚清残。"""
    with 借禁.peer_quota_torn() as q:
        yield q
