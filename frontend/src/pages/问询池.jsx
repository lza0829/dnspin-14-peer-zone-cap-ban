import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import 邻区借禁面板 from "./邻区借禁面板.jsx";

export default function 问询池() {
  const [rows, setRows] = useState([]);
  const [错, set错] = useState("");
  const 刷 = () => api("/api/列表/问询池").then(setRows).catch((e) => set错(e.message));
  useEffect(() => { 刷(); }, []);
  const cols = rows[0] ? Object.keys(rows[0]) : [];
  return (
    <div className="页叠">
      {/* 上限灯先灭邻票空闲画法，再挂邻区禁借容模块（同页同入口） */}
      <邻区借禁面板 />

      <div className="卡">
        <h2>问询池 · 主写全量</h2>
        <p className="副">区票问询与底座查询入同一问询池；邻票拒行态为「拒-邻区借上限」，自用放行态为「放行-本区自用」。区目录旁听、命中账旁听。</p>
        <div className="行"><button className="次" onClick={刷}>刷新问询池</button></div>
        {错 && <div className="错">{错}</div>}
        <div className="表滚">
          <table>
            <thead><tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i} className={String(r.态 || "").includes("邻区借上限") ? "拒行" : ""}>
                  {cols.map((c) => <td key={c}>{String(r[c])}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
