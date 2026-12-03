import React, { useEffect, useState } from "react";
import { api } from "../api.js";

export default function 析核对() {
  const [k, setK] = useState(null);
  const [错, set错] = useState("");
  const 刷 = () => api("/api/析核对").then(setK).catch((e) => set错(e.message));
  useEffect(() => { 刷(); }, []);
  const 半截 = async () => {
    set错("");
    try {
      await api("/api/半截回填", { method: "POST", body: "{}" });
      刷();
    } catch (e) { set错(e.message); }
  };
  return (
    <div className="卡">
      <h2>析核对</h2>
      <div className="行">
        <button className="珀" onClick={刷}>再核一次</button>
        <button className="次" onClick={半截}>半截回填</button>
      </div>
      {错 && <div className="错">{错}</div>}
      {k && (
        <ul className="徽">
          <li><b>{k.核对位}</b><span>核对位</span></li>
          <li><b>{k.正格活}</b><span>正格活</span></li>
          <li><b>{k.负格活}</b><span>负格活</span></li>
          <li><b>{k.权威可答}</b><span>权威可答</span></li>
          <li><b>{k.命中行}</b><span>命中行</span></li>
          <li><b>{String(k.半截脏)}</b><span>半截脏</span></li>
        </ul>
      )}
    </div>
  );
}
