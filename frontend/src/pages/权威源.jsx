import React, { useEffect, useState } from "react";
import { api } from "../api.js";

export default function 权威源() {
  const [源, set源] = useState([]);
  const [答, set答] = useState([]);
  const [错, set错] = useState("");
  const 刷 = async () => {
    set源(await api("/api/列表/权威源"));
    set答(await api("/api/列表/权威答"));
  };
  useEffect(() => { 刷().catch((e) => set错(e.message)); }, []);
  const 刷回 = async () => {
    set错("");
    try {
      await api("/api/权威刷新回填", { method: "POST", body: JSON.stringify({ 名键: "svc.local" }) });
      await 刷();
    } catch (e) { set错(e.message); }
  };
  const cols = 答[0] ? Object.keys(答[0]) : [];
  return (
    <div className="卡">
      <h2>权威源</h2>
      <div className="行">
        <button className="珀" onClick={刷回}>权威刷新回填</button>
        <button className="次" onClick={() => 刷().catch((e) => set错(e.message))}>刷新</button>
      </div>
      {错 && <div className="错">{错}</div>}
      <p>源：{源.map((r) => `${r.源号}/${r.态}`).join(" · ") || "无"}</p>
      <table>
        <thead><tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr></thead>
        <tbody>
          {答.map((r, i) => (
            <tr key={i}>{cols.map((c) => <td key={c}>{String(r[c])}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
