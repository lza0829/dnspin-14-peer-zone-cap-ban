import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";

const 全部区 = ["Z-A", "Z-B"];

function 格式化时(ts) {
  if (!ts) return "—";
  try {
    return new Date(Number(ts) * 1000).toLocaleString("zh-CN", { hour12: false });
  } catch {
    return String(ts);
  }
}

/**
 * 上限灯带：灯的亮灭/空闲画法只来自本区上限账（已用/上限）。
 * 邻票提交结果只进借禁条与样张拒行，绝不参与灯的空闲绘制——
 * 即「上限灯先灭掉邻票空闲画法」。
 */
export function 上限灯带({ 账 = [], 紧凑 = false }) {
  if (!账.length) return <div className="灯空">上限账加载中…</div>;
  return (
    <div className={`灯组${紧凑 ? " 紧凑" : ""}`}>
      {账.map((r) => {
        const 满 = Number(r.已用) >= Number(r.上限);
        return (
          <div key={r.本区号} className={`上限灯卡 ${满 ? "灯满卡" : "灯余卡"}`}>
            <span className={`灯点 ${满 ? "灯满" : "灯余"}`} aria-label={满 ? "上限已满" : "尚有余量"} />
            <div className="灯体">
              <div className="灯区号">
                本区号 <b>{r.本区号}</b>
                {r.区名 ? <span className="灯区名">（{r.区名}）</span> : null}
              </div>
              <div className="灯数">
                <b>{r.已用}</b><span> / {r.上限}</span>
              </div>
              <div className="灯注">
                {满 ? "上限已满 · 邻票禁借" : `余量 ${r.上限 - r.已用} · 只认本区账`}
                {" · "}借禁 {r.借禁条数 ?? 0} 条
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export default function 邻区借禁面板() {
  const [账, set账] = useState([]);
  const [条目, set条目] = useState([]);
  const [样张, set样张] = useState([]);
  const [样果, set样果] = useState(null);
  const [本区号, set本区号] = useState("Z-A");
  const [邻区号, set邻区号] = useState("Z-N1");
  const [票型, set票型] = useState("邻");
  const [票号, set票号] = useState("");
  const [过滤区, set过滤区] = useState("Z-A");
  const [反馈, set反馈] = useState(null);
  const [错, set错] = useState("");
  const [忙, set忙] = useState(false);

  const 刷账 = () => api("/api/邻区禁借/账").then(set账).catch((e) => set错(e.message));
  const 刷条 = () =>
    api(`/api/邻区禁借/借禁条?本区号=${encodeURIComponent(本区号)}`)
      .then(set条目)
      .catch((e) => set错(e.message));
  const 刷样张 = () =>
    api("/api/邻区禁借/样张")
      .then((d) => set样张(d.样张 || []))
      .catch((e) => set错(e.message));

  useEffect(() => {
    刷账();
    刷条();
    刷样张();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    刷条();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [本区号]);

  const 提交 = async () => {
    set错("");
    set反馈(null);
    set忙(true);
    try {
      const body = { 本区号, 票型, 票号: 票号 || undefined };
      body.邻区号 = 票型 === "邻" ? 邻区号 : 本区号;
      const r = await api("/api/邻区禁借/入口", {
        method: "POST",
        body: JSON.stringify(body),
      });
      set反馈(r);
      set票号("");
      await Promise.all([刷账(), 刷条()]);
    } catch (e) {
      set错(e.message);
    } finally {
      set忙(false);
    }
  };

  const 跑验收 = async () => {
    set错("");
    set忙(true);
    try {
      const r = await api("/api/邻区禁借/跑样张", {
        method: "POST",
        body: JSON.stringify({}),
      });
      set样果(r);
      await Promise.all([刷账(), 刷条()]);
    } catch (e) {
      set错(e.message);
    } finally {
      set忙(false);
    }
  };

  const 样表行 = useMemo(() => {
    const by号 = new Map();
    if (样果) for (const x of 样果.行 || []) by号.set(x.样号, x.结果);
    return 样张
      .filter((s) => 过滤区 === "全部" || s.本区号 === 过滤区)
      .map((s) => ({ ...s, 果: by号.get(s.样号) || null }));
  }, [样张, 样果, 过滤区]);

  const 样拒数 = 样表行.filter((s) => s.果 && !s.果.ok && s.果.错码 === "邻区借上限").length;

  return (
    <section className="卡 邻禁卡">
      <h2>
        邻区禁借容
        <small className="副标">邻票不得耗本区上限 · 借禁条与上限账同事务 · 判定与问询同入口失败闭</small>
      </h2>

      <上限灯带 账={账} />
      <p className="灯规">
        上限灯只画<b>本区上限账</b>（已用/上限）；邻票空闲画法已灭——邻票提交只产生拒行与借禁条，
        不画空闲、不抬已用。析情屏上限灯与此同画法。
        <Link className="链接" to="/">去析情屏看同灯</Link>
      </p>

      <div className="表单行">
        <label className="字段">
          <span>本区号</span>
          <input value={本区号} onChange={(e) => set本区号(e.target.value.trim())} />
        </label>
        <label className="字段">
          <span>票型</span>
          <select value={票型} onChange={(e) => set票型(e.target.value)}>
            <option value="邻">邻票</option>
            <option value="本">本区自用</option>
          </select>
        </label>
        {票型 === "邻" && (
          <label className="字段">
            <span>邻区号</span>
            <input value={邻区号} onChange={(e) => set邻区号(e.target.value.trim())} />
          </label>
        )}
        <label className="字段 宽">
          <span>票号（可空，自动生成）</span>
          <input value={票号} placeholder="例如 页面-邻-01" onChange={(e) => set票号(e.target.value)} />
        </label>
        <button onClick={提交} disabled={忙}>{忙 ? "判定中…" : "提交区票"}</button>
        <button className="珀" onClick={跑验收} disabled={忙}>跑14样张验收</button>
        <button className="次" onClick={() => { 刷账(); 刷条(); 刷样张(); }}>刷新</button>
      </div>

      {错 && <div className="错">{错}</div>}
      {反馈 && (
        <div className={反馈.ok ? "借禁反馈 反馈绿" : "借禁反馈 反馈红"}>
          {反馈.ok ? (
            <>
              🟢 本区自用放行：本区号 <b>{反馈.本区号}</b>，已用 <b>{反馈.已用}</b>/{反馈.上限}
              （自用后已用 +1 已入账，余量 {反馈.余量}）
            </>
          ) : (
            <>
              🔴 邻票拒行：错码 <b>{反馈.错码}</b>（前缀 {反馈.前缀}）｜借禁号 <b>{反馈.条号}</b>
              ｜本区号 <b>{反馈.本区号}</b>｜邻区号 <b>{反馈.邻区号}</b>
              ｜本区已用 {反馈.已用}/{反馈.上限}（邻票未抬）
            </>
          )}
        </div>
      )}

      <h3 className="小节题">
        借禁条
        <span className="题注">按本区号 {本区号} 过滤 · 借禁号与本区号同屏 · 通道仅「上限账」</span>
      </h3>
      <div className="表滚">
        <table>
          <thead>
            <tr>
              <th>条号（借禁号）</th>
              <th>本区号</th>
              <th>邻区号</th>
              <th>票号</th>
              <th>错码</th>
              <th>前缀</th>
              <th>通道</th>
              <th>因</th>
              <th>时</th>
            </tr>
          </thead>
          <tbody>
            {条目.length === 0 && (
              <tr><td colSpan={9} className="空行">本区号 {本区号} 暂无借禁条（邻票被拒后在此落条）</td></tr>
            )}
            {条目.map((r) => (
              <tr key={r.条号} className="借禁行">
                <td className=" mono">{r.条号}</td>
                <td><b>{r.本区号}</b></td>
                <td>{r.邻区号}</td>
                <td className="mono">{r.票号}</td>
                <td><span className="码签">{r.错码}</span></td>
                <td>{r.前缀}</td>
                <td>{r.通道}</td>
                <td>{r.因}</td>
                <td>{格式化时(r.时)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3 className="小节题">
        借禁验收 14 样张
        <label className="区筛">
          按本区号过滤
          <select value={过滤区} onChange={(e) => set过滤区(e.target.value)}>
            <option value="Z-A">Z-A（8 行）</option>
            <option value="Z-B">Z-B（6 行）</option>
            <option value="全部">全部（14 行）</option>
          </select>
        </label>
        {样果 && <span className="验收统计">本轮拒行 {样拒数}/{样表行.length}（全库 {样果.拒行数}/{样果.总数}）</span>}
      </h3>
      <div className="表滚">
        <table>
          <thead>
            <tr>
              <th>样号</th>
              <th>本区号</th>
              <th>邻区号</th>
              <th>底料票号</th>
              <th>期望错码</th>
              <th>验收结果</th>
              <th>借禁条号</th>
            </tr>
          </thead>
          <tbody>
            {样表行.map((s) => (
              <tr key={s.样号} className={s.果 && !s.果.ok ? "拒行" : s.果?.ok ? "误绿行" : ""}>
                <td>{s.样号}</td>
                <td><b>{s.本区号}</b></td>
                <td>{s.邻区号}</td>
                <td className="mono">{s.票号}</td>
                <td>{s.期望错码}</td>
                <td>
                  {!s.果 ? (
                    <span className="待跑">待跑（点「跑14样张验收」）</span>
                  ) : s.果.ok ? (
                    <span className="误绿">误绿！</span>
                  ) : (
                    <span className="码签">{s.果.前缀}/{s.果.错码}</span>
                  )}
                </td>
                <td className="mono">{s.果?.条号 || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
