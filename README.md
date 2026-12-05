# 析钉 Dnspin

查询入池 → 正/负缓存 → TTL 扫废 → 权威刷新回填 → 命中对拍。

- 前端 http://127.0.0.1:7900
- 接口 http://127.0.0.1:12900

## 邻区借上限切片（交付验收）

现场：本区上限已满（seed `本区已满`，Z-A 4/4），但邻区票不得耗本区上限、
借禁条栏不得为空。不变量：错码 `邻区借上限`、前缀 `借禁`；借禁条必含
本区号、邻区号、条号；无条抬已用即错；借禁条只留「本区上限账」一条通道
（双通道并记即错）；上限账与借禁条同事务；判定与问询同入口、失败闭；
砍半后的残账不得冒充合法抬升。

### 交付物

- 四个指定单测（每个均可 `python3 <文件>` 独立运行，无需第三方依赖；亦可 pytest）：
  - `backend/tests/test_邻票抬本红.py`
  - `backend/tests/test_本区自用绿.py`
  - `backend/tests/test_借禁半写回滚.py`
  - `backend/tests/test_无条再借红.py`
- 借容入口单测单独文件：`backend/tests/test_借容入口.py`
  （14 样张按本区号过滤、批量端点、失败闭、旁路水位、真并发、pytest 夹具、HTTP）
- 两个脚本（仓库根 `scripts/`）：
  - `scripts/邻区借上限对撞.py` —— 联调四拍（邻票红 → 自用绿 → 半写回滚 → 无条再借红）
    ＋线程屏障同窗真并发对撞（默认 24 邻票 / 10 自用）
  - `scripts/借禁条半写.py` —— 半写残复现与清残回滚（`--库 PATH` / `--仅清残` / `--只造残`）
- 借禁工程袋：`backend/app/modules/邻区禁借容/__init__.py`
- 旁路袋（与工程袋分开放，生产代码不导入）：`backend/tests/旁路袋.py`
- 14 张验收样张：`fixtures/借禁样张.json`（Z-A 8 行 / Z-B 6 行）
- HTTP 路由：`backend/app/routers/核心.py` 的 `/api/邻区禁借/*`
- 前端：`frontend/src/pages/邻区借禁面板.jsx`（含共享 `上限灯带`），
  挂载于 `frontend/src/pages/问询池.jsx`（面板先于问询池主写表）与
  `frontend/src/pages/析情屏.jsx`（同一灯带、同一画法）

### 一键验收

```bash
# 四个指定测试（系统 python3 即可）
python3 backend/tests/test_邻票抬本红.py
python3 backend/tests/test_本区自用绿.py
python3 backend/tests/test_借禁半写回滚.py
python3 backend/tests/test_无条再借红.py

# 借容入口单测单独文件
python3 backend/tests/test_借容入口.py

# 联调四拍 + 真并发对撞（退出码 0 即全部成立）
python3 scripts/邻区借上限对撞.py

# 半写清残
python3 scripts/借禁条半写.py
```

pytest 全量（HTTP 用例需要 fastapi/httpx）：

```bash
python3 -m venv /tmp/dnspin-venv
/tmp/dnspin-venv/bin/pip install pytest fastapi httpx pydantic uvicorn
cd backend && /tmp/dnspin-venv/bin/python -m pytest tests/ -v
```

服务与前端：

```bash
cd backend && python3 -m uvicorn app.main:app --host 127.0.0.1 --port 12900
cd frontend && npm install && npm run dev      # http://127.0.0.1:7900，/api 代理到 12900
cd frontend && npm run build                    # 产出 dist/
docker compose up --build                       # 后端 :12900 + 前端 nginx :7900，fixtures 只读挂载
```

### 语义要点

- 邻票经唯一入口 `入口问询` 只落 `通道=上限账` 借禁条与零变动流水，返回
  `ok:false / 错码=邻区借上限 / 前缀=借禁`，已用绝不增加；
- 本区自用走条件更新 `已用<上限`，成功后已用 +1（可断言），满账返回
  `本区上限已满` 且不超支；
- `借禁核对` 暴露 `本区号 / 借禁有无 / 已用 / 上限 / 核对位`，账实一致按
  `上限账流水` 合法变动重算；
- `半写回滚` 冲回 `态=半写` 流水、销 `半写残` 标记，残票随后仍被无条守卫/入口判红；
- 旁路区票只入问询池（旁听），`旁路直抬本账` 不产生借禁水位，核对位判 `未齐`；
- 问询池是主写，区目录与命中账旁听；上限灯（两屏同一 `上限灯带`）只画本区
  上限账，邻票空闲画法已灭；TTL 寿期扫只清过期正缓存格，不扣上限。
