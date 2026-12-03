import React from "react";
import { NavLink, Route, Routes } from "react-router-dom";
import 析情屏 from "./pages/析情屏.jsx";
import 问询池 from "./pages/问询池.jsx";
import 正缓存格 from "./pages/正缓存格.jsx";
import 负缓存格 from "./pages/负缓存格.jsx";
import 寿期扫 from "./pages/寿期扫.jsx";
import 权威源 from "./pages/权威源.jsx";
import 命中账 from "./pages/命中账.jsx";
import 析核对 from "./pages/析核对.jsx";

const 链 = [
  ["/", "析情屏"],
  ["/问询池", "问询池"],
  ["/正缓存格", "正缓存格"],
  ["/负缓存格", "负缓存格"],
  ["/寿期扫", "寿期扫"],
  ["/权威源", "权威源"],
  ["/命中账", "命中账"],
  ["/析核对", "析核对"],
];

export default function App() {
  return (
    <div className="壳">
      <aside className="轨">
        <div className="品牌">析钉<small>DNSPIN</small></div>
        {链.map(([to, name]) => (
          <NavLink key={to} to={to} end={to === "/"} className={({ isActive }) => (isActive ? "亮" : "")}>
            {name}
          </NavLink>
        ))}
      </aside>
      <main className="主">
        <Routes>
          <Route path="/" element={<析情屏 />} />
          <Route path="/问询池" element={<问询池 />} />
          <Route path="/正缓存格" element={<正缓存格 />} />
          <Route path="/负缓存格" element={<负缓存格 />} />
          <Route path="/寿期扫" element={<寿期扫 />} />
          <Route path="/权威源" element={<权威源 />} />
          <Route path="/命中账" element={<命中账 />} />
          <Route path="/析核对" element={<析核对 />} />
        </Routes>
      </main>
    </div>
  );
}
