/* SPDX-License-Identifier: GPL-3.0-or-later
 * Unbolt shared suite presets — one identical Appearance page across
 * RootForge, Orbit, Hub and the PolyQon desktop shell. Shell-only, no phone writes. */
(function () {
  "use strict";
  var P = {"orbit":{"label":"Orbit Ice","radius":24,"dark":{"bg":"#0A0C14","bgAlt":"#0D1220","surface":"#131A2C","surfaceAlt":"#1A2438","surfaceHigh":"#24304C","line":"#36415C","text":"#F2F5FF","dim":"#9AA6C3","muted":"#6F7C94","primary":"#6F8CFF","onPrimary":"#08122B","secondary":"#B083FF","tertiary":"#4ADE80","a1":"#6F8CFF","a2":"#B083FF","a3":"#22D3EE","a4":"#4ADE80","a5":"#FFC46B","a6":"#FF7A59"},"light":{"bg":"#F4F6FB","bgAlt":"#EAEFF8","surface":"#FFFFFF","surfaceAlt":"#F2F5FF","surfaceHigh":"#E4E9F2","line":"#D9DCE3","text":"#1C1C1E","dim":"#5C6472","muted":"#8E8E93","primary":"#3B5BDB","onPrimary":"#FFFFFF","secondary":"#7B3FD4","tertiary":"#1B8A44","a1":"#3B5BDB","a2":"#7B3FD4","a3":"#00707F","a4":"#1B8A44","a5":"#8A5100","a6":"#C2410A"}},"obsidian":{"label":"Obsidian","radius":14,"dark":{"bg":"#08090A","bgAlt":"#0C0D0F","surface":"#121315","surfaceAlt":"#17181B","surfaceHigh":"#202226","line":"#2E3136","text":"#F5F5F2","dim":"#A3A39C","muted":"#6E6E68","primary":"#FFB454","onPrimary":"#1A1204","secondary":"#E6E6E6","tertiary":"#9ECE6A","a1":"#FFB454","a2":"#E6E6E6","a3":"#7DCFFF","a4":"#9ECE6A","a5":"#FF9E64","a6":"#F7768E"},"light":{"bg":"#F5F4EF","bgAlt":"#ECEAE2","surface":"#FFFFFF","surfaceAlt":"#F3F1E9","surfaceHigh":"#E7E4D9","line":"#D3CFC2","text":"#16171A","dim":"#55565C","muted":"#8A8B90","primary":"#8A5A00","onPrimary":"#FFFFFF","secondary":"#3B3D42","tertiary":"#3E6B18","a1":"#8A5A00","a2":"#3B3D42","a3":"#00607A","a4":"#3E6B18","a5":"#9A4A00","a6":"#A02030"}},"paper":{"label":"Paper","radius":20,"dark":{"bg":"#17150F","bgAlt":"#1C1A12","surface":"#211E16","surfaceAlt":"#2A2619","surfaceHigh":"#38321F","line":"#4C4529","text":"#F5EFDF","dim":"#C0B69E","muted":"#8E8570","primary":"#A5A1FF","onPrimary":"#10103A","secondary":"#E8C07A","tertiary":"#7FD1A8","a1":"#A5A1FF","a2":"#E8C07A","a3":"#79C7CF","a4":"#7FD1A8","a5":"#E8C07A","a6":"#E88C7A"},"light":{"bg":"#F6F2E9","bgAlt":"#EFEADF","surface":"#FFFFFF","surfaceAlt":"#FAF7F0","surfaceHigh":"#EFE9DC","line":"#DCD3C2","text":"#211D16","dim":"#5C5445","muted":"#8C8371","primary":"#3F3D9E","onPrimary":"#FFFFFF","secondary":"#8A5A2B","tertiary":"#2F6B4F","a1":"#3F3D9E","a2":"#7A4A16","a3":"#1F6B7A","a4":"#2F6B4F","a5":"#8A5100","a6":"#A33B24"}},"phosphor":{"label":"Phosphor","radius":8,"dark":{"bg":"#000000","bgAlt":"#030703","surface":"#07110A","surfaceAlt":"#0B1A0F","surfaceHigh":"#122B18","line":"#1E4A2A","text":"#C8FFD4","dim":"#6FCF8B","muted":"#3F8A56","primary":"#39FF6A","onPrimary":"#001605","secondary":"#B6FF6A","tertiary":"#22D3EE","a1":"#39FF6A","a2":"#B6FF6A","a3":"#22D3EE","a4":"#C8FFD4","a5":"#E8FF6A","a6":"#FF8F6A"},"light":{"bg":"#EFFBF2","bgAlt":"#E6F6EC","surface":"#FFFFFF","surfaceAlt":"#EAF7EF","surfaceHigh":"#DCF0E3","line":"#BFD9C8","text":"#10281A","dim":"#3F6B4F","muted":"#6E947E","primary":"#0E7A38","onPrimary":"#FFFFFF","secondary":"#3C7A00","tertiary":"#006B7A","a1":"#0E7A38","a2":"#3C7A00","a3":"#006B7A","a4":"#0B5C2A","a5":"#6B6B00","a6":"#A33B24"}},"sakura":{"label":"Sakura","radius":28,"dark":{"bg":"#1A0F18","bgAlt":"#21131E","surface":"#2A1826","surfaceAlt":"#35202F","surfaceHigh":"#452A3D","line":"#5C3A50","text":"#FFE9F3","dim":"#D9A8C0","muted":"#A87E93","primary":"#FF8FC7","onPrimary":"#2B0016","secondary":"#C49BFF","tertiary":"#FFC46B","a1":"#FF8FC7","a2":"#C49BFF","a3":"#8FD8FF","a4":"#FFC46B","a5":"#FFD08F","a6":"#FF7A8F"},"light":{"bg":"#FFF6FA","bgAlt":"#FFEDF5","surface":"#FFFFFF","surfaceAlt":"#FFF2F8","surfaceHigh":"#FFE3EF","line":"#F2CBDD","text":"#2B1220","dim":"#8A4F6B","muted":"#A87E93","primary":"#C2185B","onPrimary":"#FFFFFF","secondary":"#6A1FB0","tertiary":"#8A5100","a1":"#C2185B","a2":"#6A1FB0","a3":"#00607A","a4":"#8A5100","a5":"#A83B00","a6":"#A02030"}},"abyss":{"label":"Abyss","radius":20,"dark":{"bg":"#04121A","bgAlt":"#061A24","surface":"#0A2230","surfaceAlt":"#0E2C3C","surfaceHigh":"#12394C","line":"#1E5470","text":"#E0F7FF","dim":"#8FC4D6","muted":"#5E93A8","primary":"#22D3EE","onPrimary":"#00222B","secondary":"#6FB1FF","tertiary":"#4ADE80","a1":"#22D3EE","a2":"#6FB1FF","a3":"#8FE9FF","a4":"#4ADE80","a5":"#FFC46B","a6":"#FF8F7A"},"light":{"bg":"#EFFAFF","bgAlt":"#E4F4FC","surface":"#FFFFFF","surfaceAlt":"#EFF9FF","surfaceHigh":"#DDF1FB","line":"#C3E2EF","text":"#06232E","dim":"#3C6B7C","muted":"#6A93A3","primary":"#00708C","onPrimary":"#FFFFFF","secondary":"#005FC4","tertiary":"#067A35","a1":"#00708C","a2":"#005FC4","a3":"#00696B","a4":"#067A35","a5":"#8A5100","a6":"#B04020"}},"cobalt":{"label":"Cobalt","radius":12,"dark":{"bg":"#05070F","bgAlt":"#080B16","surface":"#0E1322","surfaceAlt":"#141B2E","surfaceHigh":"#1B2440","line":"#2A3350","text":"#EDF1FF","dim":"#B6C1E0","muted":"#7D89A8","primary":"#3B82F6","onPrimary":"#001A3D","secondary":"#FF6B6B","tertiary":"#22D3EE","a1":"#3B82F6","a2":"#FF6B6B","a3":"#22D3EE","a4":"#4ADE80","a5":"#FFC46B","a6":"#FF7A59"},"light":{"bg":"#F2F5FD","bgAlt":"#E9EEFA","surface":"#FFFFFF","surfaceAlt":"#EEF2FC","surfaceHigh":"#E0E8F8","line":"#C9D4EE","text":"#0B1226","dim":"#4C5872","muted":"#7B8698","primary":"#1D4ED8","onPrimary":"#FFFFFF","secondary":"#B3261E","tertiary":"#00708C","a1":"#1D4ED8","a2":"#B3261E","a3":"#00708C","a4":"#1B8A44","a5":"#8A5100","a6":"#C2410A"}},"ember":{"label":"Ember","radius":18,"dark":{"bg":"#120D0A","bgAlt":"#171009","surface":"#1E1512","surfaceAlt":"#2A1C17","surfaceHigh":"#38251D","line":"#433026","text":"#FFF2EC","dim":"#D4C0B5","muted":"#9C877B","primary":"#FF8A4C","onPrimary":"#2A0E00","secondary":"#FFC24D","tertiary":"#4ADE80","a1":"#FF8A4C","a2":"#FFC24D","a3":"#FF7AB6","a4":"#4ADE80","a5":"#FFC46B","a6":"#FF6B3D"},"light":{"bg":"#FDF5F1","bgAlt":"#F8EBE4","surface":"#FFFFFF","surfaceAlt":"#FAF0EA","surfaceHigh":"#F2E1D7","line":"#E5D3C8","text":"#1F1512","dim":"#6E5A50","muted":"#94807A","primary":"#C4471B","onPrimary":"#FFFFFF","secondary":"#8A5100","tertiary":"#1B8A44","a1":"#C4471B","a2":"#8A5100","a3":"#A3316F","a4":"#1B8A44","a5":"#8A5100","a6":"#B33A14"}},"moss":{"label":"Moss","radius":26,"dark":{"bg":"#070F0A","bgAlt":"#0A150E","surface":"#101C14","surfaceAlt":"#17281C","surfaceHigh":"#1F3525","line":"#2B4433","text":"#EAFBEF","dim":"#B4D6BF","muted":"#7C9C87","primary":"#8BE04E","onPrimary":"#0B2100","secondary":"#4ADE80","tertiary":"#5EE7FF","a1":"#8BE04E","a2":"#4ADE80","a3":"#5EE7FF","a4":"#4ADE80","a5":"#FFC46B","a6":"#FF7A59"},"light":{"bg":"#F3FAF4","bgAlt":"#E9F5EC","surface":"#FFFFFF","surfaceAlt":"#F0F9F1","surfaceHigh":"#E0F0E4","line":"#C8DECE","text":"#0C1F12","dim":"#476050","muted":"#75907F","primary":"#2F7A12","onPrimary":"#FFFFFF","secondary":"#067A35","tertiary":"#00708C","a1":"#2F7A12","a2":"#067A35","a3":"#00708C","a4":"#1B8A44","a5":"#8A5100","a6":"#C2410A"}},"icon_home":{"label":"Home Icon","radius":20,"dark":{"bg":"#0B070F","bgAlt":"#0F0A15","surface":"#160F1C","surfaceAlt":"#1C1424","surfaceHigh":"#261C31","line":"#422E56","text":"#F2F1F4","dim":"#B2A7BE","muted":"#847297","primary":"#B266FF","onPrimary":"#140A1F","secondary":"#8C66FF","tertiary":"#D966FF","a1":"#B266FF","a2":"#8C66FF","a3":"#D966FF","a4":"#668CFF","a5":"#99B2FF","a6":"#B399FF"},"light":{"bg":"#F7F6F8","bgAlt":"#F0EEF2","surface":"#FFFFFF","surfaceAlt":"#F5F4F6","surfaceHigh":"#EBE7EE","line":"#D6CEDE","text":"#21172B","dim":"#594969","muted":"#857693","primary":"#6B1BBB","onPrimary":"#FFFFFF","secondary":"#4524A8","tertiary":"#7E279B","a1":"#6B20B6","a2":"#4520B6","a3":"#9120B6","a4":"#2045B6","a5":"#2045B6","a6":"#4620B6"}},"icon_hub":{"label":"Hub Icon","radius":20,"dark":{"bg":"#0F070D","bgAlt":"#150A12","surface":"#1C0F19","surfaceAlt":"#241420","surfaceHigh":"#311C2C","line":"#562E4C","text":"#F4F1F3","dim":"#BEA7B8","muted":"#97728E","primary":"#FF66D9","onPrimary":"#1F0A1A","secondary":"#66FFFF","tertiary":"#66B2FF","a1":"#FF66D9","a2":"#66FFFF","a3":"#66B2FF","a4":"#668CFF","a5":"#66D9FF","a6":"#9999FF"},"light":{"bg":"#F8F6F8","bgAlt":"#F2EEF1","surface":"#FFFFFF","surfaceAlt":"#F6F4F5","surfaceHigh":"#EEE7EC","line":"#DECEDA","text":"#2B1726","dim":"#694961","muted":"#93768C","primary":"#BB1B94","onPrimary":"#FFFFFF","secondary":"#24A8A8","tertiary":"#27619B","a1":"#B62091","a2":"#20B6B6","a3":"#206BB6","a4":"#2045B6","a5":"#2091B6","a6":"#2020B6"}},"icon_orbit":{"label":"Orbit Icon","radius":20,"dark":{"bg":"#070D0F","bgAlt":"#0A1215","surface":"#0F191C","surfaceAlt":"#142024","surfaceHigh":"#1C2C31","line":"#2E4C56","text":"#F1F3F4","dim":"#A7B8BE","muted":"#728E97","primary":"#66D9FF","onPrimary":"#0A1A1F","secondary":"#66B2FF","tertiary":"#668CFF","a1":"#66D9FF","a2":"#66B2FF","a3":"#668CFF","a4":"#6666FF","a5":"#3399FF","a6":"#E64CE6"},"light":{"bg":"#F6F8F8","bgAlt":"#EEF1F2","surface":"#FFFFFF","surfaceAlt":"#F4F5F6","surfaceHigh":"#E7ECEE","line":"#CEDADE","text":"#17262B","dim":"#496169","muted":"#768C93","primary":"#1B94BB","onPrimary":"#FFFFFF","secondary":"#2466A8","tertiary":"#27449B","a1":"#2091B6","a2":"#206BB6","a3":"#2045B6","a4":"#2020B6","a5":"#206BB6","a6":"#B620B6"}},"icon_polyqon":{"label":"PolyQon Icon","radius":20,"dark":{"bg":"#0D070F","bgAlt":"#120A15","surface":"#190F1C","surfaceAlt":"#201424","surfaceHigh":"#2C1C31","line":"#4C2E56","text":"#F3F1F4","dim":"#B8A7BE","muted":"#8E7297","primary":"#D966FF","onPrimary":"#1A0A1F","secondary":"#994CE6","tertiary":"#734CE6","a1":"#D966FF","a2":"#994CE6","a3":"#734CE6","a4":"#4C99E6","a5":"#4C73E6","a6":"#20AFDF"},"light":{"bg":"#F8F6F8","bgAlt":"#F1EEF2","surface":"#FFFFFF","surfaceAlt":"#F5F4F6","surfaceHigh":"#ECE7EE","line":"#DACEDE","text":"#26172B","dim":"#614969","muted":"#8C7693","primary":"#941BBB","onPrimary":"#FFFFFF","secondary":"#6624A8","tertiary":"#44279B","a1":"#9120B6","a2":"#6B20B6","a3":"#4620B6","a4":"#206BB6","a5":"#2046B6","a6":"#2090B6"}},"icon_forge":{"label":"Forge Icon","radius":20,"dark":{"bg":"#0F0B07","bgAlt":"#150F0A","surface":"#1C160F","surfaceAlt":"#241C14","surfaceHigh":"#31261C","line":"#56422E","text":"#F4F2F1","dim":"#BEB2A7","muted":"#978572","primary":"#FF9933","onPrimary":"#1F140A","secondary":"#FF8000","tertiary":"#FFCC33","a1":"#FF9933","a2":"#FF8000","a3":"#FFCC33","a4":"#66B2FF","a5":"#668CFF","a6":"#66D9FF"},"light":{"bg":"#F8F7F6","bgAlt":"#F2F0EE","surface":"#FFFFFF","surfaceAlt":"#F6F5F4","surfaceHigh":"#EEEBE7","line":"#DED6CE","text":"#2B2117","dim":"#695949","muted":"#938576","primary":"#BB6B1B","onPrimary":"#FFFFFF","secondary":"#A86624","tertiary":"#9B7E27","a1":"#B66B20","a2":"#B66B20","a3":"#B69120","a4":"#206BB6","a5":"#2045B6","a6":"#2091B6"}},"icon_dev":{"label":"Dev Icon","radius":20,"dark":{"bg":"#070F0F","bgAlt":"#0A1515","surface":"#0F1C1C","surfaceAlt":"#142424","surfaceHigh":"#1C3131","line":"#2E5656","text":"#F1F4F4","dim":"#A7BEBE","muted":"#729797","primary":"#CCFFFF","onPrimary":"#0A1F1F","secondary":"#D966FF","tertiary":"#66D9FF","a1":"#CCFFFF","a2":"#D966FF","a3":"#66D9FF","a4":"#66B2FF","a5":"#9999FF","a6":"#B266FF"},"light":{"bg":"#F6F8F8","bgAlt":"#EEF2F2","surface":"#FFFFFF","surfaceAlt":"#F4F6F6","surfaceHigh":"#E7EEEE","line":"#CEDEDE","text":"#172B2B","dim":"#496969","muted":"#769393","primary":"#1BBBBB","onPrimary":"#FFFFFF","secondary":"#8724A8","tertiary":"#277E9B","a1":"#20B6B6","a2":"#9120B6","a3":"#2091B6","a4":"#206BB6","a5":"#2020B6","a6":"#6B20B6"}},"icon_unpaq":{"label":"Unpaq Icon","radius":20,"dark":{"bg":"#070D0F","bgAlt":"#0A1215","surface":"#0F191C","surfaceAlt":"#142024","surfaceHigh":"#1C2C31","line":"#2E4C56","text":"#F1F3F4","dim":"#A7B8BE","muted":"#728E97","primary":"#66D9FF","onPrimary":"#0A1A1F","secondary":"#B266FF","tertiary":"#66B2FF","a1":"#66D9FF","a2":"#B266FF","a3":"#66B2FF","a4":"#66FFFF","a5":"#D966FF","a6":"#668CFF"},"light":{"bg":"#F6F8F8","bgAlt":"#EEF1F2","surface":"#FFFFFF","surfaceAlt":"#F4F5F6","surfaceHigh":"#E7ECEE","line":"#CEDADE","text":"#17262B","dim":"#496169","muted":"#768C93","primary":"#1B94BB","onPrimary":"#FFFFFF","secondary":"#6624A8","tertiary":"#27619B","a1":"#2091B6","a2":"#6B20B6","a3":"#206BB6","a4":"#20B6B6","a5":"#9120B6","a6":"#2045B6"}}};
  var ORDER = ["orbit","obsidian","paper","phosphor","sakura","abyss","ember","moss","cobalt","icon_home","icon_hub","icon_orbit","icon_polyqon","icon_forge","icon_dev","icon_unpaq"];
  var ICONS = [["Original","#b083ff"],["Mint","#4ade80"],["Lava","#ff7a3c"],["Mono","#e8ecf5"]];
  var ACCENTS = ["#3787ff","#30d158","#ffb84d","#ff6a3d","#8b5cf6","#64d2ff"];
  function read(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function write(k, v) { try { localStorage.setItem(k, String(v)); } catch (e) {} }
  function rgba(hex, a) {
    var r=parseInt(hex.slice(1,3),16), g=parseInt(hex.slice(3,5),16), b=parseInt(hex.slice(5,7),16);
    return "rgba(" + r + "," + g + "," + b + "," + a + ")";
  }
  function darkOnly() { return document.documentElement.getAttribute("data-dark-only") === "1"; }
  function mode() {
    if (darkOnly()) return "dark";
    var m=read("polyqon.suite.mode"); return m==="light" ? "light" : "dark";
  }
  function current() { var v=read("polyqon.suite.preset"); return P[v] ? v : "orbit"; }
  function radiusFor(id) {
    var v=Number(read("polyqon-radius:" + id));
    return isFinite(v) && v>0 ? Math.max(4,Math.min(40,Math.round(v))) : P[id].radius;
  }
  function ensureCss() {
    if (document.getElementById("suite-presets-css")) return;
    var s=document.createElement("style"); s.id="suite-presets-css"; s.textContent="\n#view[data-screen=\"appearance\"]{padding:18px 20px 32px;max-width:940px}\n#view[data-screen=\"appearance\"] .page-intro{margin:0 0 18px}\n#view[data-screen=\"appearance\"] .page-intro h1{margin:0 0 7px;font:800 26px/1.1 \"Inter\",system-ui,sans-serif;letter-spacing:-.03em;color:var(--text)}\n#view[data-screen=\"appearance\"] .brand-pill{display:inline-block;padding:4px 11px;border-radius:999px;\n  border:1px solid var(--accent);color:var(--accent);font:800 11px/1.3 \"Inter\",system-ui,sans-serif;letter-spacing:.08em}\n#view[data-screen=\"appearance\"] .page-intro .lead{margin:9px 0 3px;color:var(--text);font-size:14px}\n#view[data-screen=\"appearance\"] .page-intro .sub{margin:0;color:var(--dim);font-size:13px}\n#view[data-screen=\"appearance\"] .hint{margin:7px 0 14px;color:var(--dim);font-size:12px}\n#view[data-screen=\"appearance\"] .icon-card{padding:0;overflow:hidden;margin-bottom:18px;\n  border:1px solid color-mix(in srgb,var(--accent) 65%,var(--border));\n  box-shadow:0 0 0 1px color-mix(in srgb,var(--accent) 22%,transparent),\n             0 18px 44px -26px color-mix(in srgb,var(--accent) 70%,transparent)}\n#view[data-screen=\"appearance\"] .icon-card > .pad{position:relative;padding:14px 16px;border-bottom:1px solid var(--border)}\n#view[data-screen=\"appearance\"] .icon-card > .pad:before{content:\"APPEARANCE\";display:block;\n  font:700 9px/1 \"Inter\",system-ui,sans-serif;letter-spacing:.16em;color:var(--accent);margin-bottom:7px}\n#view[data-screen=\"appearance\"] .icon-card > .pad:after{content:\"\\2303\";position:absolute;right:15px;top:15px;color:var(--dim);font-size:16px;line-height:1}\n#view[data-screen=\"appearance\"] .icon-card > .pad b{font:700 15px/1.2 \"Inter\",system-ui,sans-serif;color:var(--text)}\n#view[data-screen=\"appearance\"] .icon-card > .pad p{margin:5px 0 0;color:var(--dim);font-size:12px}\n#view[data-screen=\"appearance\"] .app-icon-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;padding:14px 16px}\n#view[data-screen=\"appearance\"] .app-icon-tile{display:flex;flex-direction:column;align-items:center;gap:8px;\n  padding:13px 8px 11px;border:1px solid var(--border);border-radius:13px;cursor:pointer;\n  background:color-mix(in srgb,var(--panel) 82%,transparent);transition:.16s}\n#view[data-screen=\"appearance\"] .app-icon-tile:hover{border-color:var(--accent);transform:translateY(-1px)}\n#view[data-screen=\"appearance\"] .app-icon-tile.on{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}\n#view[data-screen=\"appearance\"] .app-icon-tile .ico{width:40px;height:40px;border-radius:12px;box-shadow:0 5px 14px rgba(0,0,0,.28)}\n#view[data-screen=\"appearance\"] .app-icon-tile b{font:700 12px/1.2 \"Inter\",system-ui,sans-serif}\n#view[data-screen=\"appearance\"] .app-icon-tile small{font:700 11px/1.2 var(--mono,monospace);letter-spacing:.07em;color:var(--dim);text-transform:uppercase}\n#view[data-screen=\"appearance\"] .app-icon-tile.on small{color:var(--accent)}\n#view[data-screen=\"appearance\"] .listhead{margin:0 2px 9px}\n#view[data-screen=\"appearance\"] .listhead h2{margin:0;font:700 13px/1.2 \"Inter\",system-ui,sans-serif;color:var(--text)}\n#view[data-screen=\"appearance\"] .theme-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}\n#view[data-screen=\"appearance\"] .theme-card{display:flex;flex-direction:column;justify-content:flex-end;\n  min-height:96px;padding:0;overflow:hidden;border-radius:12px;cursor:pointer;\n  border:1px solid color-mix(in srgb,var(--card-accent) 45%,var(--border));\n  background:color-mix(in srgb,var(--card-accent) 12%,var(--panel));transition:.16s}\n#view[data-screen=\"appearance\"] .theme-card:hover{transform:translateY(-1px)}\n#view[data-screen=\"appearance\"] .theme-card.on{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent),0 0 26px -12px var(--accent)}\n#view[data-screen=\"appearance\"] .theme-card .theme-dots{display:flex;align-items:center;gap:5px;height:50px;padding:0 12px;margin-bottom:9px;background:#05060a}\n#view[data-screen=\"appearance\"] .theme-card .theme-dots i{width:9px;height:9px;border-radius:50%;box-shadow:0 0 0 1px rgba(0,0,0,.35)}\n#view[data-screen=\"appearance\"] .theme-card b{padding:0 12px 11px;font:700 12px/1.2 \"Inter\",system-ui,sans-serif;color:var(--text)}\n#view[data-screen=\"appearance\"] .rf-setting{display:flex;align-items:center;gap:12px;min-height:48px;padding:0 14px;\n  border:1px solid var(--border);border-radius:12px;margin-top:12px;background:color-mix(in srgb,var(--panel) 82%,transparent)}\n#view[data-screen=\"appearance\"] .rf-setting .lbl{font:600 12px system-ui,sans-serif;color:var(--dim);flex:1 1 auto}\n#view[data-screen=\"appearance\"] .rf-setting input[type=range]{min-height:44px;flex:1 1 140px;accent-color:var(--accent)}\n#view[data-screen=\"appearance\"] .rf-setting output{font:600 12px \"DejaVu Sans Mono\",monospace;color:var(--gold);min-width:48px;text-align:right}\n#view[data-screen=\"appearance\"] .rf-setting select{min-height:40px;border-radius:9px;background:var(--panel-alt,var(--panel-2));color:var(--text);border:1px solid var(--border);padding:0 10px}\n#view[data-screen=\"appearance\"] .accents{display:flex;gap:8px;flex-wrap:wrap}\n#view[data-screen=\"appearance\"] .accent-dot{position:relative;width:28px;height:28px;border-radius:50%;border:2px solid rgba(255,255,255,.25);cursor:pointer}\n#view[data-screen=\"appearance\"] .accent-dot:after{content:\"\";position:absolute;inset:-8px;border-radius:50%}\n#view[data-screen=\"appearance\"] .accent-dot.on{outline:2px solid var(--text);outline-offset:2px}\n@media (max-width:760px){#view[data-screen=\"appearance\"] .theme-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}\n";
    (document.head||document.documentElement).appendChild(s);
  }
  function apply(id, m, accentOverride) {
    id = P[id] ? id : "orbit"; m = (m==="light"||m==="dark") ? m : mode();
    if (darkOnly()) m = "dark";
    var c = P[id][m], r = radiusFor(id), root = document.documentElement;
    var set = function (n,v) { root.style.setProperty(n,v); };
    root.setAttribute("data-preset", id);
    set("--bg",c.bg); set("--bg-2",c.bgAlt); set("--bg-alt",c.bgAlt);
    set("--panel",rgba(c.surface,.92)); set("--panel-2",rgba(c.surfaceAlt,.94));
    set("--panel-alt",rgba(c.surfaceAlt,.92)); set("--panel-high",rgba(c.surfaceHigh,.9));
    set("--line",c.line); set("--border",c.line); set("--border-var",c.line);
    set("--text",c.text); set("--dim",c.dim); set("--muted",c.muted);
    set("--ember",c.a1); set("--ember-2",c.a2);
    set("--purple",c.a2); set("--cyan",c.a3); set("--green",c.a4);
    set("--gold",c.a5); set("--lava",c.a6);
    var accent = accentOverride || c.primary;
    set("--accent",accent); set("--accent-2",c.secondary);
    set("--rf-radius",r+"px"); set("--card-radius",r+"px");
    set("--radius-xl",r+"px"); set("--radius-lg",Math.round(r*.83)+"px");
    set("--radius-md",Math.round(r*.66)+"px"); set("--radius-sm",Math.round(r*.5)+"px");
    set("--r-xl",r+"px"); set("--r-lg",Math.round(r*.83)+"px"); set("--r-md",Math.round(r*.66)+"px");
    write("polyqon.suite.preset",id); write("polyqon.suite.mode",m);
    write("polyqon.suite.accent2",c.secondary); write("polyqon.suite.radius",String(r));
    var mt=document.querySelector('meta[name="theme-color"]'); if (mt) mt.setAttribute("content",c.bg);
  }
  function restore() {
    apply(current(), mode(), read("polyqon.suite.accent") || undefined);
    var d=read("polyqon.suite.density");
    if (d) document.body.classList.toggle("compact", d==="compact");
  }
  function appName() {
    var t=(document.title||"").split(/\s*[|\-–]\s*/)[0].trim();
    return t || "Unbolt";
  }
  function mount(host, opts) {
    if (!host) return;
    opts = opts || host.__suiteOpts || {};
    host.__suiteOpts = opts;
    ensureCss();
    host.dataset.screen="appearance";
    var cur=current(), m=mode(), c=P[cur][m], r=radiusFor(cur), name=appName();
    var density=read("polyqon.suite.density")||"comfortable";
    var accent=read("polyqon.suite.accent")||c.primary;
    var icon=read("polyqon.suite.icon")||"0";
    var h='<div class="page-intro"><h1>Appearance</h1><span class="brand-pill">'+name.toUpperCase()+'</span>'+
      '<p class="lead">Themes, accent colour, corner radius, density and colour mode</p>'+
      '<p class="sub">Stored on this computer for this app — nothing here touches the phone.</p></div>';
    if (opts.appIcon !== false) {
      h+='<div class="hub-card icon-card"><div class="pad"><b>App icon</b>'+
        '<p>The launcher icon for this app. It applies immediately and the choice survives restarts.</p></div>'+
        '<div class="app-icon-grid">'+ICONS.map(function(ic,i){
          var on=String(i)===String(icon);
          return '<button class="app-icon-tile'+(on?' on':'')+'" data-app-icon="'+i+'">'+
            '<span class="ico" style="background:'+ic[1]+'"></span><b>'+ic[0]+'</b>'+
            '<small>'+(on?'✓ ACTIVE':'TAP TO USE')+'</small></button>';
        }).join('')+'</div></div>';
    }
    h+='<div class="pq-preview"><span class="ico">◈</span><div><b>'+P[cur].label+'</b>'+
       '<span class="s">Accent '+accent+' · radius '+r+'px · '+density+' · '+m+'</span></div></div>';
    h+='<div class="listhead"><h2>Theme</h2></div><div class="hub-grid theme-grid">';
    ORDER.forEach(function(id){
      var p=P[id], pc=p[m];
      var dots=[pc.a1,pc.a2,pc.a3,pc.a4,pc.a5,pc.a6].map(function(x){return '<i style="background:'+x+'"></i>';}).join("");
      h+='<button class="hub-card theme-card'+(id===cur?' on':'')+'" data-preset="'+id+'" style="--card-accent:'+pc.primary+'">'+
         '<span class="theme-dots" style="background:'+pc.bg+'">'+dots+'</span><b>'+p.label+'</b></button>';
    });
    h+='</div><p class="hint">Nine full themes for the app itself. A picked accent stays on top.</p>';
    h+='<div class="rf-setting"><span class="lbl">Corner radius</span><input type="range" id="suiteRadius" aria-label="Corner radius" min="4" max="40" step="1" value="'+r+'"><output id="suiteRadiusOut">'+r+'px</output></div>';
    h+='<p class="hint">Saved per theme — each theme remembers its own shape.</p>';
    h+='<div class="rf-setting"><span class="lbl">'+name+' accent</span><div class="accents">'+
       ACCENTS.map(function(a){return '<button class="accent-dot'+(a.toLowerCase()===String(accent).toLowerCase()?' on':'')+
         '" data-accent="'+a+'" style="background:'+a+'" aria-label="Accent '+a+'"></button>';}).join('')+'</div></div>';
    h+='<p class="hint">Changes the app’s buttons and highlights, not the phone’s colours.</p>';
    h+='<div class="rf-setting"><span class="lbl">Density</span><select id="suiteDensity" aria-label="Density">'+
       '<option value="comfortable"'+(density==="comfortable"?' selected':'')+'>Comfortable</option>'+
       '<option value="compact"'+(density==="compact"?' selected':'')+'>Compact</option></select></div>';
    if (opts.light !== false && !darkOnly()) {
      h+='<div class="rf-setting"><span class="lbl">Colour mode</span><div class="accents">'+
         '<button class="accent-dot'+(m==="dark"?' on':'')+'" data-suite-mode="dark" style="background:#12131b" aria-label="Dark mode"></button>'+
         '<button class="accent-dot'+(m==="light"?' on':'')+'" data-suite-mode="light" style="background:#eef1f8" aria-label="Light mode"></button>'+
         '</div></div>';
    }
    host.innerHTML=h;
    host.querySelectorAll("[data-app-icon]").forEach(function(b){
      b.addEventListener("click",function(){ write("polyqon.suite.icon",b.getAttribute("data-app-icon")); mount(host); });
    });
    host.querySelectorAll("[data-preset]").forEach(function(b){
      b.addEventListener("click",function(){
        write("polyqon.suite.accent",""); apply(b.getAttribute("data-preset")); mount(host);
      });
    });
    var range=host.querySelector("#suiteRadius");
    if (range) range.addEventListener("input",function(){
      var v=parseInt(range.value,10); write("polyqon-radius:"+current(),String(v));
      apply(current()); var o=host.querySelector("#suiteRadiusOut"); if(o)o.textContent=v+"px";
    });
    host.querySelectorAll("[data-accent]").forEach(function(b){
      b.addEventListener("click",function(){
        var a=b.getAttribute("data-accent"); write("polyqon.suite.accent",a);
        apply(current(), mode(), a); mount(host);
      });
    });
    var sel=host.querySelector("#suiteDensity");
    if (sel) sel.addEventListener("change",function(){
      write("polyqon.suite.density",sel.value); document.body.classList.toggle("compact",sel.value==="compact");
    });
    host.querySelectorAll("[data-suite-mode]").forEach(function(b){
      b.addEventListener("click",function(){
        write("polyqon.suite.mode",b.getAttribute("data-suite-mode"));
        apply(current(), mode(), read("polyqon.suite.accent") || undefined); mount(host);
      });
    });
  }
  window.UnboltSuitePresets={presets:P,order:ORDER,apply:apply,restore:restore,mount:mount,
    current:current,mode:mode,radius:radiusFor,labels:ORDER.map(function(id){return P[id].label;})};
})();
