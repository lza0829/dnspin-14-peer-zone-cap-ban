from app.db import 连接, 库路径
from app.modules import 析钉栈


def setup_function():
    if 库路径.exists():
        库路径.unlink()
    c = 连接()
    析钉栈.初始化(c)
    析钉栈.清场归零(c)
    c.close()


def test_灌问询回填正格():
    c = 连接()
    r = 析钉栈.灌一撮问询(c, 3)
    assert r["ok"]
    正 = c.execute("SELECT COUNT(*) FROM 正缓存格 WHERE 态='活'").fetchone()[0]
    assert 正 >= 1
    c.close()


def test_扫废到期():
    c = 连接()
    析钉栈.灌一撮问询(c, 2)
    # 把活格 TTL 打成已过期
    c.execute("UPDATE 正缓存格 SET 入时=0, TTL秒=1 WHERE 态='活'")
    c.commit()
    r = 析钉栈.扫废到期(c, 现在=999999)
    assert r["废正"] >= 1
    c.close()


def test_析核对通过():
    c = 连接()
    析钉栈.灌一撮问询(c, 2)
    k = 析钉栈.析核对(c)
    assert k["核对位"] == "通过"
    c.close()
