/* Shared suite shell: device/update strip, Ctrl+K palette, notification
   history and a light-theme toggle. Added by the three kit shells without
   changing any app-specific logic. */
(function () {
  "use strict";
  var strip = null, palette = null, historyBox = null, entries = [];

  /* ---- i18n ------------------------------------------------------------
     One convention for the whole board: i18n/en.json is the English base and
     one JSON file per language sits beside it. Keys ARE the English source
     text, so a translator only edits values. The shell picks a locale from
     (a) the saved preference, (b) the system locale, then English, and
     translates exact text/attribute matches; t() also fills {placeholders}.
     Strings that are data (file names, hashes, commands, model names) are
     never keys, so they can never be translated by accident. */
  var LOCALE_KEY = "polyqon.suite.locale";
  var I18N = (function () {
    var data = window.__UNBOLT_LOCALES__ || {};
    var cur = "en", dict = {}, rev = {}, templates = [],
        SRC_T = new WeakMap(), LAST_T = new WeakMap(),
        SRC_A = new WeakMap(), LAST_A = new WeakMap(),
        observer = null, queued = false;
    var ATTRS = ["placeholder", "title", "aria-label", "alt"];

    function read(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
    function write(k, v) { try { localStorage.setItem(k, String(v)); } catch (e) {} }
    function has(code) { return Object.prototype.hasOwnProperty.call(data, code); }
    function system() {
      var langs = navigator.languages || [navigator.language || "en"];
      for (var i = 0; i < langs.length; i++) {
        var l = String(langs[i] || "").toLowerCase();
        if (has(l)) return l;
        var short = l.split("-")[0];
        if (has(short)) return short;
      }
      return "en";
    }
    function resolve() {
      var saved = read(LOCALE_KEY);
      return saved && has(saved) ? saved : system();
    }
    function own(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }
    // A key is either the English source itself or a translation we made
    // earlier (a node can be created already-translated by t()). The reverse
    // map is only kept for unambiguous values.
    function keyOf(s) {
      if (own(dict, s)) return s;
      return own(rev, s) ? rev[s] : null;
    }
    function lookup(s) {
      var k = keyOf(s);
      return k == null ? null : dict[k];
    }
    function buildDict() {
      dict = {};
      var b = (data.en || {}).strings || {}, c = (data[cur] || {}).strings || {};
      for (var k in b) if (Object.prototype.hasOwnProperty.call(b, k)) dict[k] = b[k];
      for (var k2 in c) if (Object.prototype.hasOwnProperty.call(c, k2)) dict[k2] = c[k2];
      rev = {};
      var dup = {};
      for (var k3 in dict) {
        if (!own(dict, k3)) continue;
        var v = dict[k3];
        if (v === k3) continue;
        if (own(rev, v) && rev[v] !== k3) dup[v] = true;
        else rev[v] = k3;
      }
      for (var d in dup) if (own(dup, d)) delete rev[d];
      buildTemplates();
    }
    function escRe(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }
    function buildTemplates() {
      templates = [];
      for (var k in dict) {
        if (!Object.prototype.hasOwnProperty.call(dict, k) || k.indexOf("{") === -1) continue;
        var names = [], re = "", last = 0, m, rx = /\{(\w+)\}/g;
        while ((m = rx.exec(k))) {
          re += escRe(k.slice(last, m.index)) + "(.+?)";
          names.push(m[1]);
          last = m.index + m[0].length;
        }
        templates.push({ key: k, names: names, re: new RegExp("^" + re + escRe(k.slice(last)) + "$") });
      }
      templates.sort(function (a, b) { return b.key.length - a.key.length; });
    }
    function t(s, vars) {
      s = String(s == null ? "" : s);
      var out = lookup(s);
      if (out == null) {
        for (var i = 0; i < templates.length; i++) {
          var m = s.match(templates[i].re);
          if (m) {
            var v = {};
            templates[i].names.forEach(function (n, j) { v[n] = m[j + 1]; });
            return t(templates[i].key, v);
          }
        }
        out = s;
      }
      if (vars) out = out.replace(/\{(\w+)\}/g, function (mm, k) { return vars[k] != null ? vars[k] : mm; });
      return out;
    }
    function trText(node) {
      var raw = node.nodeValue;
      if (!raw) return;
      var text = raw.trim();
      if (!text) return;
      var src = SRC_T.get(node);
      if (src == null || LAST_T.get(node) !== text) src = keyOf(text) || text;
      SRC_T.set(node, src);
      var out = own(dict, src) ? dict[src] : null;
      if (out == null || out === text) { LAST_T.set(node, out == null ? text : out); return; }
      node.nodeValue = raw.replace(text, out);
      LAST_T.set(node, out);
    }
    function trAttrs(el) {
      var srcs = SRC_A.get(el) || {}, lasts = LAST_A.get(el) || {};
      ATTRS.forEach(function (a) {
        if (!el.hasAttribute(a)) return;
        var text = el.getAttribute(a);
        if (!text || !text.trim()) return;
        var src = srcs[a];
        if (src == null || lasts[a] !== text) src = keyOf(text) || text;
        var out = own(dict, src) ? dict[src] : null;
        srcs[a] = src;
        if (out == null || out === text) { lasts[a] = out == null ? text : out; return; }
        el.setAttribute(a, out);
        lasts[a] = out;
      });
      SRC_A.set(el, srcs);
      LAST_A.set(el, lasts);
    }
    function walk(root) {
      if (!root) return;
      if (root.nodeType === 3) { trText(root); return; }
      if (root.nodeType !== 1 && root.nodeType !== 9 && root.nodeType !== 11) return;
      if (root.nodeType === 1) {
        var tag = root.tagName;
        if (tag === "SCRIPT" || tag === "STYLE") return;
        trAttrs(root);
      }
      var kids = root.childNodes || [];
      for (var i = 0; i < kids.length; i++) walk(kids[i]);
    }
    function schedule() {
      if (queued) return;
      queued = true;
      setTimeout(function () {
        queued = false;
        if (!observer) return;
        observer.disconnect();
        walk(document.body);
        observe();
      }, 40);
    }
    function observe() {
      if (!observer || !document.body) return;
      observer.observe(document.body, { childList: true, subtree: true, characterData: true,
                                        attributes: true, attributeFilter: ATTRS });
    }
    function setLocale(code) {
      if (!has(code)) code = "en";
      cur = code;
      write(LOCALE_KEY, code);
      document.documentElement.lang = code;
      document.documentElement.dir = (data[code] || {}).rtl ? "rtl" : "ltr";
      buildDict();
      if (document.body) {
        if (observer) observer.disconnect();
        walk(document.body);
        observe();
      }
      window.dispatchEvent(new CustomEvent("unbolt-locale", { detail: { locale: code } }));
      return code;
    }
    function start() {
      cur = resolve();
      document.documentElement.lang = cur;
      document.documentElement.dir = (data[cur] || {}).rtl ? "rtl" : "ltr";
      buildDict();
      observer = new MutationObserver(schedule);
      if (document.body) { walk(document.body); observe(); }
      return cur;
    }
    return {
      start: start, t: t, setLocale: setLocale,
      locale: function () { return cur; },
      data: data,
      locales: function () {
        return Object.keys(data).sort(function (a, b) {
          return a === "en" ? -1 : b === "en" ? 1 : a.localeCompare(b);
        });
      }
    };
  })();

  function navItems() {
    return Array.prototype.slice.call(
      document.querySelectorAll("#dock button, #cells button")
    ).map(function (b, i) {
      return { i: i, label: (b.textContent || "").trim() || ("Tab " + (i + 1)),
               node: b };
    });
  }

  var stripState = { connected: false, update: "" };
  function paintStrip() {
    if (!strip) return;
    strip.querySelector("#suiteDot").className = "dot" + (stripState.connected ? " on" : "");
    strip.querySelector("#suiteDevice").textContent = stripState.connected ? I18N.t("device connected") : I18N.t("no device");
    strip.querySelector("#suiteUpdate").textContent = stripState.update ? I18N.t("update {version}", { version: stripState.update }) : "";
  }
  function status() {
    // Bridge answers are promises: settle them into stripState and repaint
    // when they land, otherwise the strip would stay on "no device".
    var pending = [];
    try {
      if (window.rf) {
        var d = window.rf.snapshot && window.rf.snapshot();
        if (d && d.then) pending.push(d.then(function (v) { try { stripState.connected = !!JSON.parse(v).connected; } catch (e) {} }));
        else if (d) stripState.connected = !!d.connected;
        var l = window.rf.latest && window.rf.latest();
        if (l && l.then) pending.push(l.then(function (v) { try { stripState.update = JSON.parse(v).version || ""; } catch (e) {} }));
        else if (l) { try { stripState.update = JSON.parse(l).version || ""; } catch (e) {} }
      } else if (window.unbolt) {
        var u = window.unbolt.device && window.unbolt.device();
        if (u && u.then) pending.push(u.then(function (v) { try { stripState.connected = !!JSON.parse(v).connected; } catch (e) {} }));
        else if (u) { try { stripState.connected = !!JSON.parse(u).connected; } catch (e) {} }
      } else if (window.__HUB_DEVICE__) {
        stripState.connected = true;
      }
    } catch (e) {}
    return pending;
  }

  // One shared light/dark source of truth for every kit app.
  var THEME_KEY = "polyqon.suite.theme";
  function darkOnly() {
    return document.documentElement.getAttribute("data-dark-only") === "1";
  }
  function getTheme() {
    if (darkOnly()) return "dark";
    try { return localStorage.getItem(THEME_KEY) === "light" ? "light" : "dark"; }
    catch (e) { return "dark"; }
  }
  function setTheme(mode) {
    mode = (mode === "light" && !darkOnly()) ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", mode);
    try { localStorage.setItem(THEME_KEY, mode); } catch (e) {}
    refreshStrip();
    return mode;
  }

  function ensureStrip() {
    // Paired shells that render the Manager-style top bar own the status row,
    // search chip and help chip themselves; a second fixed strip would stack
    // a duplicate 'Unbolt · device connected / Ctrl+K / Activity' bar above it
    //.
    if (document.querySelector(".suite-topbar")) return null;
    if (strip) return strip;
    strip = document.createElement("div");
    strip.className = "suite-strip";
    strip.setAttribute("role", "region");
    strip.setAttribute("aria-label", "Suite status");
    strip.innerHTML = '<span class="dot" id="suiteDot"></span>' +
      '<span><b>Unbolt</b> · <span id="suiteDevice">' + I18N.t("checking…") + '</span></span>' +
      '<span id="suiteUpdate"></span>' +
      '<span class="right"><select id="suiteLang" aria-label="Language" hidden></select>' +
      '<button id="suitePaletteBtn">Ctrl+K</button>' +
      '<button id="suiteHistoryBtn">' + I18N.t("Activity") + '</button>' +
      '<button id="suiteThemeBtn">' + I18N.t("Theme") + '</button></span>';
    document.body.insertBefore(strip, document.body.firstChild);
    strip.querySelector("#suitePaletteBtn").onclick = openPalette;
    strip.querySelector("#suiteHistoryBtn").onclick = function () {
      historyBox.hidden = !historyBox.hidden;
    };
    strip.querySelector("#suiteThemeBtn").onclick = function () {
      setTheme(getTheme() === "light" ? "dark" : "light");
    };
    if (darkOnly()) strip.querySelector("#suiteThemeBtn").hidden = true;
    fillLanguages();
    document.documentElement.setAttribute("data-theme", getTheme());
    return strip;
  }

  function fillLanguages() {
    var sel = strip && strip.querySelector("#suiteLang");
    if (!sel) return;
    var codes = I18N.locales();
    if (codes.length < 2) { sel.hidden = true; return; }
    sel.hidden = false;
    sel.innerHTML = "";
    codes.forEach(function (c) {
      var o = document.createElement("option");
      o.value = c;
      o.textContent = (I18N.data[c] && I18N.data[c].name) || c;
      if (c === I18N.locale()) o.selected = true;
      sel.appendChild(o);
    });
    sel.onchange = function () {
      I18N.setLocale(sel.value);
      fillLanguages();
      strip.querySelector("#suiteHistoryBtn").textContent = I18N.t("Activity");
      strip.querySelector("#suiteThemeBtn").textContent = I18N.t("Theme");
      refreshStrip();
    };
  }

  function refreshStrip() {
    ensureStrip();
    fitStrip();
    var pending = status();
    paintStrip();
    pending.forEach(function (p) { p.then(paintStrip); });
  }

  // The strip is fixed to the viewport edge, but the scrollbar still takes its
  // 10px out of the usable area, so the strip's right edge would sit under it.
  // Reserve exactly the scrollbar width; 0 when there is none (overlay bars).
  function fitStrip() {
    if (!strip) return;
    var sbw = Math.max(0, window.innerWidth - document.documentElement.clientWidth);
    strip.style.right = sbw ? sbw + "px" : "";
  }
  window.addEventListener("resize", fitStrip);
  // A scrollbar can also appear when the page content grows (no resize event),
  // so watch the body size too.
  if (window.ResizeObserver) new ResizeObserver(fitStrip).observe(document.body);

  function ensurePalette() {
    if (palette) return palette;
    palette = document.createElement("div");
    palette.className = "suite-palette"; palette.hidden = true;
    palette.innerHTML = '<div class="suite-palette-box">' +
      '<input id="suitePaletteInput" placeholder="' + I18N.t("Search screens…") + '" aria-label="' + I18N.t("Search screens…") + '">' +
      '<div class="suite-palette-list" id="suitePaletteList"></div></div>';
    document.body.appendChild(palette);
    palette.addEventListener("click", function (e) { if (e.target === palette) palette.hidden = true; });
    var input = palette.querySelector("#suitePaletteInput");
    input.addEventListener("input", function () { renderPalette(input.value); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { palette.hidden = true; }
      if (e.key === "Enter") {
        var first = palette.querySelector(".suite-palette-list button");
        if (first) first.click();
      }
    });
    return palette;
  }

  function renderPalette(q) {
    var list = palette.querySelector("#suitePaletteList");
    list.innerHTML = "";
    navItems().filter(function (n) {
      return !q || n.label.toLowerCase().indexOf(q.toLowerCase()) !== -1;
    }).forEach(function (n) {
      var b = document.createElement("button");
      b.textContent = n.label;
      b.onclick = function () { palette.hidden = true; n.node.click(); };
      list.appendChild(b);
    });
  }

  function openPalette() {
    ensurePalette(); renderPalette("");
    palette.hidden = false;
    palette.querySelector("#suitePaletteInput").focus();
  }

  function ensureHistory() {
    if (historyBox) return historyBox;
    historyBox = document.createElement("div");
    historyBox.className = "suite-history"; historyBox.hidden = true;
    historyBox.innerHTML = "<h4>" + I18N.t("Recent activity") + "</h4>";
    document.body.appendChild(historyBox);
    return historyBox;
  }

  function addEntry(text) {
    if (!text || !String(text).trim()) return;
    entries.unshift(String(text).trim().slice(0, 120));
    entries = entries.slice(0, 12);
    ensureHistory();
    var h = historyBox.querySelector("h4");
    Array.prototype.slice.call(historyBox.querySelectorAll(".e")).forEach(function (e) { e.remove(); });
    entries.forEach(function (t) {
      var e = document.createElement("div"); e.className = "e"; e.textContent = t;
      historyBox.appendChild(e);
    });
  }

  document.addEventListener("keydown", function (e) {
    // An app that ships its own command palette (e.g. Orbit's #paletteOverlay)
    // keeps Ctrl+K: never stack a second palette on top of it.
    if (document.getElementById("paletteOverlay")) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault(); openPalette();
    }
  });

  // Capture toast text as lightweight activity history (no bridge changes).
  var observer = new MutationObserver(function (muts) {
    muts.forEach(function (m) {
      m.addedNodes.forEach(function (n) {
        if (n.nodeType === 1 && /(^| )toast( |$)/.test(n.className || "")) addEntry(n.textContent);
      });
    });
  });
  observer.observe(document.documentElement, { childList: true, subtree: true });

  // "What's new" after an update: one dismissible toast per new version, fed by
  // the bundled manifest's notes for this tool. Silent on a fresh install (no
  // previous version) and when the version was already seen.
  function maybeWhatsNew(toolKey, url) {
    try {
      // Nothing to fetch when the page is not served over http (file:// has no
      // manifest endpoint), and a failed fetch would only pollute the console.
      if (!url || !/^https?:$/.test(location.protocol)) return;
      var seen = localStorage.getItem("polyqon.suite.seen." + toolKey);
      fetch(url).then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) { if (d && d.tools) show(d); })
        .catch(function () {});
      function show(d) {
          var t = d && d.tools && d.tools[toolKey]; if (!t) return;
          var v = String(t.desktopVersion || t.version || "");
          var notes = String(t.notes || "").trim();
          if (!v || !notes || seen === v) return;
          localStorage.setItem("polyqon.suite.seen." + toolKey, v);
          if (localStorage.getItem("polyqon.suite.whatsnew.off") === v) return;
          var box = document.createElement("div");
          box.className = "toast whats-new";
          box.setAttribute("role", "status");
          box.style.cssText = "position:fixed;right:16px;bottom:16px;max-width:340px;z-index:9999;" +
            "display:flex;gap:10px;align-items:flex-start";
          box.innerHTML = '<div style="flex:1"><b>' + I18N.t("What’s new in {version}", { version: v }) + '</b><div>' +
            notes.replace(/&/g, "&amp;").replace(/</g, "&lt;") + "</div></div>" +
            '<button type="button" aria-label="Dismiss" style="border:0;background:none;color:inherit;cursor:pointer;font-size:16px;line-height:1">&times;</button>';
          var btn = box.querySelector("button");
          btn.onclick = function () {
            try { localStorage.setItem("polyqon.suite.whatsnew.off", v); } catch (e) {}
            box.remove();
          };
          document.body.appendChild(box);
          setTimeout(function () { if (box.parentNode) box.remove(); }, 15000);
      }
    } catch (e) {}
  }

  window.UnboltSuiteShell = { getTheme: getTheme, setTheme: setTheme, refresh: refreshStrip,
                              maybeWhatsNew: maybeWhatsNew, i18n: I18N };

  function boot() {
    I18N.start();
    ensureStrip(); ensurePalette(); ensureHistory(); refreshStrip();
    setInterval(refreshStrip, 8000);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
