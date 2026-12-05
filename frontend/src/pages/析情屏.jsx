import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";
import { 上限灯带 } from "./邻区借禁面板.jsx";

export default function 析情屏() {
  const [g, setG] = useState(null);
  const [邻账, set邻账] = useState([]);
  const [错, set错] = useState("");
  const 刷 = () => api("/api/情概况").then(setG).catch((e) => set错(e.message));
  const 刷灯 = () => api("/api/邻区禁借/账").then(set邻账).catch(() => {});
  useEffect(() => { 刷(); 刷灯(); }, []);
  const 跑 = async (path) => {
    set错("");
    try {
      await api(path, { method: "POST", body: "{}" });
      await Promise.all([刷(), 刷灯()]);
    } catch (e) { set错(e.message); }
  };
  return (
    <div className="页叠">
      <div className="卡">
        <p className="英雄">析钉</p>
        <p className="副">查询入池，正负缓存落格，寿期扫废，权威回填对拍。</p>
        <div className="行">
          <button className="珀" onClick={() => 跑("/api/清场归零")}>清场归零</button>
          <button onClick={() => 跑("/api/灌一撮问询")}>灌一撮问询</button>
          <button className="次" onClick={() => { 刷(); 刷灯(); }}>刷新</button>
        </div>
        {错 && <div className="错">{错}</div>}
        {g && (
          <ul className="徽">
            <li><b>{g.问询}</b><span>问询</span></li>
            <li><b>{g.正活}</b><span>正格活</span></li>
            <li><b>{g.负活}</b><span>负格活</span></li>
            <li><b>{g.命中}</b><span>命中账</span></li>
            <li><b>{g.权威开}</b><span>权威开</span></li>
            <li><b>{g.空桩}</b><span>空桩</span></li>
          </ul>
        )}
      </div>

      {/* 析情屏上限灯与问询池同画法：只认本区上限账，邻票空闲画法已灭 */}
      <section className="卡 邻禁卡 灯屏卡">
        <h2>
          上限灯 · 析情屏同画
          <small className="副标">与问询池「邻区禁借容」共用同一灯带组件与同一本上限账</small>
        </h2>
        <上限灯带 账={邻账} />
        <p className="灯规">
          灯的亮/满/余只由<b>本区上限账</b>（已用/上限）决定；邻区票不耗本区上限、
          不画空闲，邻票拒行只落借禁条。寿期扫废只清过期正缓存格，<b>不扣上限账</b>。
          <Link className="链接" to="/问询池">去问询池提交区票 / 看借禁条与14样张</Link>
        </p>
      </section>
    </div>
  );
}
