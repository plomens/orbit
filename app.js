/* Orbit desktop — the firmware workbench shell.
   Five destinations, one engine. Read-only toward the phone; every download is
   verified before it lands in the archive. */
(function () {
  "use strict";

  var B = window.unbolt || null;
  var view, dock, tabs, link, linkText, toastEl;
  var S = { device: {}, parts: [], archive: [], status: "Ready.", log: [], model: "", target: null, csc: "", build: "", mirror: "", egress: "", rotateOnThrottle: true, egressActive: "", panel: "", watching: false, latest: "", watchTimer: null, transferActive: false, brand: "samsung", gl: { q: "", kind: "factory", status: "", data: null }, xm: { q: "", method: "", status: "", data: null } };
  // Reopen where you left off (saved by go()).
  var _lastPage = null;
  try { _lastPage = JSON.parse(localStorage.getItem("orbit.last") || "null"); } catch (e) {}
  var DEST = (_lastPage && _lastPage.d) || "home", SUB = (_lastPage && _lastPage.s) || "";
  var hist = [];
  var paletteItems = [], paletteIndex = 0;

 /* ---------------------------------------------------------------- utils */
  function el(t, c, h) { var n = document.createElement(t); if (c) n.className = c; if (h != null) n.innerHTML = h; return n; }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function call(fn) {
    if (!B || typeof B[fn] !== "function") return null;
    try { return B[fn].apply(B, Array.prototype.slice.call(arguments, 1)); } catch (e) { return null; }
  }
  // Qt WebChannel may answer with a Promise (or a value); normalise both.
  function bridgeCall() {
    var raw = call.apply(null, arguments);
    if (raw && typeof raw.then === "function") return raw;
    return Promise.resolve(raw);
  }
  function jcall(fn) {
    var raw = call.apply(null, arguments);
    if (!raw) return null;
    try { return JSON.parse(raw); } catch (e) { return null; }
  }
 /* ---- bridge reads ------------------------------------------------------
     Qt WebChannel answers with a Promise. Parsing that as JSON returned null,
     so the app showed an empty device, no partitions and no archive. Reads are
     cached now; the first call asks the bridge and the page re-renders when the
     answer lands. */
  var CACHE = {}, FETCHING = {}, reloadTimer = null;
  function hydrateJson(key, fn, fallback) {
    if (key in CACHE) return CACHE[key];
    if (!FETCHING[key] && B && typeof B[fn] === "function") {
      FETCHING[key] = true;
      Promise.resolve(B[fn]()).then(function (raw) {
        var v; try { v = JSON.parse(raw); } catch (e) { v = fallback; }
        CACHE[key] = (v == null ? fallback : v);
      }).catch(function () { CACHE[key] = fallback; }).then(function () {
        FETCHING[key] = false; scheduleReload();
      });
    }
    return undefined;
  }
  function hydrateText(key, fn, fallback) {
    if (key in CACHE) return CACHE[key];
    if (!FETCHING[key] && B && typeof B[fn] === "function") {
      FETCHING[key] = true;
      Promise.resolve(B[fn]()).then(function (raw) {
        CACHE[key] = (raw == null ? fallback : String(raw));
      }).catch(function () { CACHE[key] = fallback; }).then(function () {
        FETCHING[key] = false; scheduleReload();
      });
    }
    return undefined;
  }
  function scheduleReload() {
    if (reloadTimer) return;
    reloadTimer = setTimeout(function () {
      reloadTimer = null; refreshAll(); checkUpdate();
    }, 30);
  }
  function loadDevice() { S.device = hydrateJson("device", "device", {}) || {}; }
  function loadParts() { S.parts = hydrateJson("partitions", "partitions", []) || []; }
  function loadArchive() { S.archive = hydrateJson("archive", "archive", []) || []; }
  function versionOf() { return hydrateText("version", "version", "") || ""; }
  function latestOf() { return hydrateJson("latest", "latest", {}) || {}; }
  function isOn(v) { return /root|active|enabled|green|enforc|yes|on|connected/i.test(String(v || "")); }

 /* ---------------------------------------------------------------- icons */
  var I = {
    home: '<path d="M3.5 10.5 12 3l8.5 7.5V21h-6v-6h-5v6h-6z"/>',
    device: '<rect x="6" y="2.5" width="12" height="19" rx="3"/><path d="M10 18.5h4"/>',
    appearance: '<path d="M12 3a9 9 0 1 0 0 18h1.4a2.6 2.6 0 0 0 1.8-4.5 2.6 2.6 0 0 1 1.8-4.5H19a2 2 0 0 0 2-2A9 9 0 0 0 12 3Z"/><circle cx="7.6" cy="11" r="1"/><circle cx="10" cy="7.6" r="1"/><circle cx="14.6" cy="7.6" r="1"/><circle cx="17" cy="11" r="1"/>',
    firmware: '<rect x="5" y="3" width="14" height="18" rx="2.5"/><path d="M9 7h6M9 11h6M9 15h3"/>',
    archive: '<path d="M3 7h18v13H3z"/><path d="M2 3h20v4H2z"/><path d="M10 12h4"/>',
    more: '<circle cx="6" cy="12" r="1.7"/><circle cx="12" cy="12" r="1.7"/><circle cx="18" cy="12" r="1.7"/>',
    download: '<path d="M12 3v12"/><path d="m7 11 5 5 5-5"/><path d="M4 20h16"/>',
    shield: '<path d="M12 3 5 6v6c0 4 3 7 7 9 4-2 7-5 7-9V6l-7-3Z"/><path d="m9 12 2 2 4-4"/>',
    refresh: '<path d="M20 11a8 8 0 1 0-2.3 6.3"/><path d="M20 4v7h-7"/>',
    copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h8"/>',
    check: '<path d="m4 12 5 5L20 6"/>',
    alert: '<path d="M12 3 2 21h20L12 3Z"/><path d="M12 9v5"/><circle cx="12" cy="18" r="1" fill="currentColor" stroke="none"/>',
    play: '<path d="M7 4v16l13-8z"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    list: '<path d="M4 6h16M4 12h16M4 18h10"/>',
    cpu: '<rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/>',
    key: '<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M17 6l3 3"/>'
  };
  function ico(name, cls) {
    var p = I[name] || I.more;
    return '<svg class="' + (cls || "") + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + p + "</svg>";
  }

 /* ------------------------------------------------------------- destinations */
  var DESTS = {
    home: { label: "Home", icon: "home", subs: [] },
    firmware: { label: "Firmware", icon: "firmware", subs: [] },
    archive: { label: "Archive", icon: "archive", subs: [] },
    appearance: { label: "Appearance", icon: "appearance", subs: [] },
    more: { label: "More", icon: "more", subs: [
      ["about", "About"], ["safety", "Safety"], ["sources", "Sources"],
      ["toolchain", "Toolchain"], ["device", "Device"], ["service", "Device lab"], ["tutorial", "Tutorial"]
    ] }
  };
  // Manager APK dock parity (UnboltManagerApp.kt ManagerDock): the ramp is
  // assigned by POSITION, not by tab id; the pill and rim take the selected
  // item's hue.
  var DOCK_RAMP = ["#4F7DFF", "#B183FF", "#22D3EE", "#4ADE80", "#FFC46B", "#FF6A3D"];
  var DEST_DOCK_HUES = {
    home: "#4F7DFF", firmware: "#B183FF", archive: "#22D3EE",
    appearance: "#4ADE80", more: "#FFC46B"
  };

 /* ------------------------------------------------------------- components */
  function head(title, sub, level) {
    var w = el("div");
    w.appendChild(el(level || "h1", null, esc(title)));
    if (sub) w.appendChild(el("p", "sub", esc(sub)));
    return w;
  }
  function section(label) { return el("div", "hub-sub-head", esc(label)); }
  function stats() {
    var d = S.device;
    var g = el("div", "hub-grid stats");
    [["device", "Model", d.model || "not connected", "var(--cyan)"],
     ["firmware", "Region / CSC", d.csc || "—", "var(--blue)"],
     ["archive", "Build", d.build || "—", "var(--gold)"],
     ["key", "One UI", d.oneui || "—", "var(--violet)"]].forEach(function (f) {
      var c = el("div", "hub-card stat");
      c.style.setProperty("--card-accent", f[3]);
      c.innerHTML = '<span class="ico">' + ico(f[0]) + '</span><span class="hc-count">' + esc(f[1]) + "</span><b>" + esc(f[2]) + "</b>";
      g.appendChild(c);
    });
    return g;
  }
  function panel(title, accent, inner, actionHtml) {
    var c = el("div", "hub-card flat panel");
    c.style.setProperty("--card-accent", accent || "var(--gold)");
    if (title) {
      var h = el("div", "head");
      h.innerHTML = "<b>" + esc(title) + "</b>" + (actionHtml || "");
      c.appendChild(h);
    }
    if (Array.isArray(inner)) {
      var box = el("div", "rows");
      inner.forEach(function (n) { box.appendChild(n); });
      inner = box;
    }
    c.appendChild(inner);
    return c;
  }
  function kv(rows) {
    var box = el("div", "rows");
    rows.forEach(function (r) {
      var row = el("div", "row");
      row.appendChild(el("span", "k", esc(r[0])));
      row.appendChild(el("span", "v mono", esc(r[1] == null || r[1] === "" ? "—" : r[1])));
      box.appendChild(row);
    });
    return box;
  }
  function cardList(items, mapper) {
    var box = el("div", "rows");
    items.forEach(function (it, n) {
      var pair = mapper(it, n);
      if (!pair) return;
      var row = el("div", "row");
      row.appendChild(el("span", "k", esc(pair[0])));
      row.appendChild(el("span", "v mono", esc(pair[1] == null ? "—" : pair[1])));
      box.appendChild(row);
    });
    return box;
  }
  function empty(title, sub, action) {
    var box = el("div", "empty", "<b>" + esc(title) + "</b><span class=\"s\">" + esc(sub || "") + "</span>");
    if (action) {
      var b = el("button", "btn ghost", esc(action.label));
      b.addEventListener("click", action.run);
      box.appendChild(b);
    }
    return box;
  }
  function actions(buttons) {
    var bar = el("div", "actions");
    buttons.forEach(function (b) {
      var n = el("button", "btn " + (b.kind || "ghost"), (b.icon ? ico(b.icon) : "") + "<span>" + esc(b.label) + "</span>");
      n.addEventListener("click", b.run);
      bar.appendChild(n);
    });
    return bar;
  }
  function tile(icon, title, text, meta, accent, run) {
    var c = el(run ? "button" : "div", "hub-card");
    c.style.setProperty("--card-accent", accent || "var(--gold)");
    c.innerHTML = (icon ? '<span class="ico">' + ico(icon) + "</span>" : "") +
      "<b>" + esc(title) + "</b>" + (text ? '<span class="s">' + esc(text) + "</span>" : "") +
      (meta ? '<span class="meta">' + esc(meta) + "</span>" : "");
    if (run) c.addEventListener("click", run);
    return c;
  }
  function grid(tiles) { var g = el("div", "hub-grid"); tiles.forEach(function (t) { g.appendChild(t); }); return g; }
  function toast(msg, ok) {
    if (!toastEl) return;
    toastEl.textContent = msg;
    toastEl.className = "toast show" + (ok ? " ok" : "");
    clearTimeout(toast._t);
    toast._t = setTimeout(function () { toastEl.className = "toast"; }, 2600);
  }
  function confirmAction(title, body, onYes) {
    var ov = document.getElementById("dialogOverlay");
    document.getElementById("dialogTitle").textContent = title;
    document.getElementById("dialogBody").textContent = body;
    ov.hidden = false;
    function close() { ov.hidden = true; }
    document.getElementById("dialogYes").onclick = function () { close(); onYes(); };
    document.getElementById("dialogNo").onclick = close;
  }

 /* ---------------------------------------------------------------- screens */
  function checkBuild() {
    var d = S.device;
    var model = ((document.getElementById("orbitModel") || {}).value || S.model || d.model || "SM-F956B").trim();
    var csc = ((document.getElementById("orbitCsc") || {}).value || S.csc || d.csc || "BTU").trim();
    if (!model || !csc) { toast("Set a model and CSC first"); return; }
    S.model = model; S.csc = csc;
    S.channel = ((document.getElementById("orbitChannel") || {}).value || S.channel || "");
    S.ident = ((document.getElementById("orbitIdent") || {}).value || S.ident || "").trim();
    try { localStorage.setItem("orbit.target", JSON.stringify({ m: model, c: csc, ch: S.channel, id: S.ident })); } catch (e) {}
    call("latestBuild", model, csc);
    setStatus("Checking the published build for " + model + " / " + csc + "\u2026");
  }
  function setWatch(on) {
    S.watching = !!on;
    try { localStorage.setItem("orbit.watch", on ? "1" : "0"); } catch (e) {}
    if (S.watchTimer) { clearInterval(S.watchTimer); S.watchTimer = null; }
    if (S.watching) { checkBuild(); S.watchTimer = setInterval(checkBuild, 30 * 60 * 1000); }
    if (DEST === "firmware") render();
  }

  function verCmp(a, b) {
    var x = String(a || "").split(/[^0-9]+/).filter(Boolean).map(Number);
    var y = String(b || "").split(/[^0-9]+/).filter(Boolean).map(Number);
    for (var i = 0; i < Math.max(x.length, y.length); i++) {
      var dx = x[i] || 0, dy = y[i] || 0;
      if (dx !== dy) return dx < dy ? -1 : 1;
    }
    return 0;
  }
  function checkUpdate() {
    var chip = document.getElementById("updateChip");
    if (!chip) return;
    var me = String(versionOf() || "").trim();
    var j = latestOf();
    if (!me) { setTimeout(checkUpdate, 600); return; }
    var withdrawn = (j.withdrawn || []).map(String).indexOf(me) >= 0;
    if (j.version && me && verCmp(j.version, me) > 0) {
      chip.hidden = false;
      chip.textContent = withdrawn ? "This build was withdrawn - update now" : "Update v" + j.version;
      chip.onclick = function () {
        confirmAction("Install update v" + j.version + "?", "Orbit downloads the published build, verifies its SHA-256, and installs it. It may ask for your password.", function () {
          toast("Installing v" + j.version + "\u2026", true);
          asPromise(call("requestConfirm")).then(function (raw) {
            var t = {}; try { t = JSON.parse(raw || "{}"); } catch (e) {}
            return call("installUpdate", t.token || "");
          });
        });
      };
    } else if (withdrawn) {
      chip.hidden = false;
      chip.textContent = "Withdrawn build \u2014 check again";
      chip.onclick = function () {
        toast("This build was withdrawn; re-checking the manifest.", false);
        checkUpdate();
      };
    } else chip.hidden = true;
  }

  function noPhoneCard() {
    var c = el("div", "hub-card flat panel");
    c.style.setProperty("--card-accent", "var(--blue)");
    var out = el("pre", "or-log", "");
    out.hidden = true;
    var checklist = el("div", "rows");
    checklist.style.display = "none";
    checklist.innerHTML =
      '<div class="row"><span class="k">1. USB debugging</span><span class="v">Settings \u2192 Developer options \u2192 USB debugging ON</span></div>' +
      '<div class="row"><span class="k">2. The prompt</span><span class="v">Accept \u201cAllow USB debugging\u201d on the phone</span></div>' +
      '<div class="row"><span class="k">3. The cable</span><span class="v">A charge-only cable shows MTP but no adb; use a data cable</span></div>' +
      '<div class="row"><span class="k">4. Then</span><span class="v">Press Check adb, then Retry</span></div>';
    var bar = el("div", "actions");
    var bMore = el("button", "btn ghost", ico("list") + '<span aria-expanded="false">Connection checklist</span>');
    bMore.addEventListener("click", function () {
      var show = checklist.style.display === "none";
      checklist.style.display = show ? "" : "none";
      bMore.firstChild.nextSibling.setAttribute("aria-expanded", show ? "true" : "false");
    });
    var bCheck = el("button", "btn ghost", ico("search") + "<span>Check adb</span>");
    bCheck.addEventListener("click", function () {
      out.hidden = false; out.textContent = "Checking adb\u2026";
      bridgeCall("usb").then(function (text) { out.textContent = String(text || "No output."); });
    });
    var bRetry = el("button", "btn primary", ico("refresh") + "<span>Retry</span>");
    bRetry.addEventListener("click", function () {
      loadDevice(); loadParts(); out.hidden = false;
      bridgeCall("usb").then(function (text) { out.textContent = String(text || ""); });
      if (DEST === "home") render();
    });
    bar.appendChild(bMore); bar.appendChild(bCheck); bar.appendChild(bRetry);
    var headHtml = el("div");
    headHtml.innerHTML = '<div class="hero"><div class="ring" style="--p:0;--ring:var(--blue)"><b>\u2014</b><span>phone</span></div><div>' +
      '<div class="title">No phone connected</div>' +
      '<div class="desc">Connect a phone with USB debugging on to read its model and CSC, or type a target on Firmware and fetch by hand.</div></div></div>';
    c.appendChild(headHtml); c.appendChild(checklist); c.appendChild(bar); c.appendChild(out);
    return c;
  }

  function sHome() {
    var d = S.device;
    view.appendChild(head("Home", "Samsung, Google Pixel and Xiaomi firmware, verified downloads and this phone \u2014 one page."));
    if (d.connected) {
      var hero = el("div", "hub-card flat panel");
      hero.style.setProperty("--card-accent", "var(--blue)");
      hero.innerHTML = '<div class="hero"><div class="ring" style="--p:100;--ring:var(--blue)">' +
        '<b>✓</b><span>phone</span></div><div>' +
        '<div class="title">' + esc(d.model || "Phone connected") + "</div>" +
        '<div class="desc">' + esc("CSC " + (d.csc || "—") + " · build " + (d.build || "—") + (d.oneui ? " · One UI " + d.oneui : "") + (d.slot ? " · slot " + d.slot : "")) + "</div></div></div>";
      view.appendChild(hero);
    } else {
      view.appendChild(noPhoneCard());
    }
    view.appendChild(actions([
      { label: "Firmware", icon: "firmware", kind: "primary", run: function () { go("firmware", ""); } },
      { label: "Device lab", icon: "cpu", run: function () { go("more", "service"); } },
      { label: "Refresh", icon: "refresh", run: refreshAll },
      { label: "Open downloads", icon: "archive", run: function () {
          bridgeCall("openDownloads").then(function (r) { toast(r === "opened" ? "Opened the downloads folder." : String(r || "Could not open the downloads folder."), r === "opened"); });
        } }
    ]));
    if (d.connected) {
      view.appendChild(section("At a glance"));
      view.appendChild(stats());
    }
    view.appendChild(section("Toolbox"));
    view.appendChild(grid([
      tile("firmware", "Firmware", "Find, fetch, list every build and verify an official package", "fetch", "var(--blue)", function () { go("firmware", ""); }),
      tile("archive", "Archive", (S.archive.length || "0") + " build(s) kept with their SHA-256", "local", "var(--violet)", function () { go("archive", ""); }),
      tile("cpu", "Device lab", "Detect Download mode, PIT, verify .tar.md5, flash with odin4", "service", "var(--gold)", function () { go("more", "service"); }),
      tile("device", "Phone & slots", "Model, CSC, build, partitions and adb connection", "device", "var(--cyan)", function () { go("more", "device"); }),
      tile("shield", "Safety", "Rails and boundaries. Every file proven.", "rules", "var(--green)", function () { go("more", "safety"); }),
      tile("appearance", "Appearance", "Shared presets for colour, shape and density", "appearance", "var(--cyan)", function () { go("appearance", ""); })
    ]));
    view.appendChild(section("Guided tour"));
    var tut = el("button", "hub-card");
    tut.style.setProperty("--card-accent", "var(--gold)");
    tut.innerHTML = '<span class="ico">' + ico("play") + '</span><b>New here? Run the tutorial</b>' +
      '<span class="s">Eight short steps: what Orbit is, connecting a phone, picking a target, safe downloads, verifying, the watcher, the phone report and making it yours.</span><span class="meta">about a minute</span>';
    tut.addEventListener("click", function () { openTutorial(0); });
    view.appendChild(tut);
  }

  function sDeviceIdentity() {
    var d = S.device;
    view.appendChild(head("Device", "What the phone reports, read over adb. Nothing is written."));
    view.appendChild(actions([{ label: "Refresh", icon: "refresh", run: function () { loadDevice(); loadParts(); render(); } }]));
    if (!d.connected) {
      view.appendChild(panel("Phone", "var(--cyan)", empty("No phone connected", "Connect a handset with USB debugging on to read its identity, boot slot and partition table.",
                   { label: "Refresh", run: function () { loadDevice(); loadParts(); render(); } })));
      return;
    }
    view.appendChild(section("Identity"));
    view.appendChild(panel("Identity", "var(--cyan)", kv([
      ["Model", d.model], ["Region / CSC", d.csc], ["Build", d.build],
      ["One UI", d.oneui], ["Bootloader", d.bootloader], ["Serial", d.serial],
      ["Partitions", String(S.parts.length || "—")]
    ])));
    view.appendChild(section("Slots"));
    view.appendChild(panel("Boot slots", "var(--gold)", kv([
      ["Current slot", d.slot || "—"], ["A/B", d.ab ? "yes" : "—"]
    ])));
  }
  function sDevicePartitions() {
    if (!S.device.connected) return;
    view.appendChild(head("Partitions", "The phone's own partition table, read from /dev/block/by-name.", "h2"));
    view.appendChild(actions([{ label: "Refresh", icon: "refresh", run: function () { loadParts(); render(); } }]));
    view.appendChild(panel("Partition table · " + S.parts.length, "var(--green)", S.parts.length
      ? cardList(S.parts, function (n) { return [n, ""]; })
      : empty("No partition list", "Connect a phone first.",
                 { label: "Refresh", run: function () { loadParts(); render(); } })));
  }

  function validModel() { return /^[A-Za-z0-9-]{4,}$/.test((S.model || "").trim()); }
  function validCsc() { return /^[A-Za-z]{3,4}$/.test((S.csc || "").trim()); }
  function validBuild() { var b = (S.build || "").trim(); return !b || b.length >= 6; }  // empty = latest build
  function checks() {
    // Only the typed target gates a fetch: Orbit still fetches by hand when
    // no handset is attached (the phone line below is informational).
    return [
      ["Model looks valid", validModel()],
      ["CSC looks valid", validCsc()],
      ["Build looks valid", validBuild()]
    ];
  }
  function paintChecks() {
    var box = document.getElementById("orbitChecks");
    if (!box) return;
    box.innerHTML = "";
    checks().forEach(function (c) {
      box.appendChild(el("div", "or-check", '<i class="' + (c[1] ? "ok" : "wait") + '"></i><span>' + esc(c[0]) + "</span>"));
    });
    var d = S.device;
    box.appendChild(el("div", "or-check", '<i class="' + (d.connected ? "ok" : "wait") + '"></i><span>' +
      (d.connected ? "Phone connected — " + esc(d.model || "device") + " / " + esc(d.csc || "—") + " / " + esc(d.build || "—")
                   : "No phone connected — hand fetch still works") + "</span>"));
  }
  function fmtSize(n) {
    n = Number(n) || 0;
    if (n >= 1073741824) return (n / 1073741824).toFixed(2) + " GB";
    if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB";
    if (n >= 1024) return Math.round(n / 1024) + " KB";
    return n + " B";
  }
  function renderTarget() {
    var box = document.getElementById("orbitTarget");
    if (!box) return;
    var t = S.target;
    if (!t) { box.innerHTML = ""; return; }
    if (t.error) {
      box.innerHTML = '<div class="row"><span class="k">Samsung</span><span class="v">' + esc(t.error) + "</span></div>";
      return;
    }
    var s = t.safety || {};
    var html = '<div class="row"><span class="k">Samsung version</span><span class="v mono">' + esc(t.version || "—") + "</span></div>" +
      '<div class="row"><span class="k">File</span><span class="v mono">' + esc(t.filename || "—") + "</span></div>" +
      '<div class="row"><span class="k">Size / CRC32</span><span class="v mono">' + esc(fmtSize(t.size)) + " \u00b7 " + esc(t.crc32 || "—") + "</span></div>";
    if (s.headline) {
      html += '<div class="row"><span class="k">Update bit</span><span class="v">' + esc(s.headline) + "</span></div>";
      if (s.detail) html += '<div class="row"><span class="k">Verdict</span><span class="v">' + esc(s.detail) + "</span></div>";
    }
    box.innerHTML = html;
  }
  function egressLine() {
    if (S.egressActive) return "Active egress: " + S.egressActive;
    return S.egress ? "No egress active yet \u2014 one is picked when a fetch starts."
                    : "No egress configured \u2014 Samsung is reached directly.";
  }
  function paintEgress() {
    var line = document.getElementById("orbitEgressStatus");
    if (line) line.textContent = egressLine();
  }
  var egressBusy = false;
  function refreshEgress() {
    if (egressBusy || !B || typeof B.egressStatus !== "function") return;
    egressBusy = true;
    bridgeCall("egressStatus").then(function (raw) {
      var j = {}; try { j = JSON.parse(raw || "{}"); } catch (e) {}
      if (j.urls != null) S.egress = String(j.urls);
      if (j.rotate != null) S.rotateOnThrottle = !!j.rotate;
      if (j.active != null) S.egressActive = String(j.active);
      var ta = document.getElementById("orbitEgress");
      if (ta && document.activeElement !== ta) ta.value = S.egress;
      var tg = document.getElementById("orbitRotate");
      if (tg) tg.checked = !!S.rotateOnThrottle;
      paintEgress();
    }).catch(function () {}).then(function () { egressBusy = false; });
  }
  function sFirmware() {
    var d = S.device;
    view.appendChild(head("Firmware", "Samsung FUS, Google Pixel and Xiaomi / Redmi / POCO \u2014 live lookups, verified where published."));
    var brandTabs = el("div", "actions");
    brandTabs.style.flexWrap = "wrap";
    [["samsung", "Samsung"], ["google", "Google Pixel"], ["xiaomi", "Xiaomi / Redmi / POCO"]].forEach(function (t) {
      var bt = el("button", "btn " + ((S.brand || "samsung") === t[0] ? "primary" : "ghost"), "<span>" + esc(t[1]) + "</span>");
      bt.type = "button";
      bt.addEventListener("click", function () { S.brand = t[0]; render(); });
      brandTabs.appendChild(bt);
    });
    view.appendChild(brandTabs);
    if (S.brand === "google") { sFirmwareGoogle(); return; }
    if (S.brand === "xiaomi") { sFirmwareXiaomi(); return; }
    var body = el("div");
    body.innerHTML = '<div class="or-form">' +
      '<label class="or-field">Model<input id="orbitModel" type="text" placeholder="' + esc(d.model || "SM-F956B") + '" value="' + esc(S.model || d.model || "") + '"></label>' +
      '<label class="or-field">CSC<input id="orbitCsc" type="text" maxlength="4" list="orbitCscList" placeholder="' + esc(d.csc || "BTU") + '" value="' + esc(S.csc || d.csc || "") + '"><datalist id="orbitCscList"></datalist></label>' +
      '<button id="orbitRegions" class="btn ghost" type="button" style="align-self:end;min-height:42px">List regions</button>' +
      '<label class="or-field">Build<input id="orbitBuild" type="text" maxlength="20" placeholder="' + esc(d.build || "F956BXXS4DZI1") + '" value="' + esc(S.build || d.build || "") + '"></label>' +
      '<label class="or-field">Channel<input id="orbitChannel" type="text" list="orbitChannelList" placeholder="auto (retail)" value="' + esc(S.channel || "") + '"><datalist id="orbitChannelList">' +
        '<option value="0">Home / retail</option>' +
        '<option value="1">Factory</option>' +
        '<option value="2">Factory test</option>' +
        '<option value="3">Engineering (unverified)</option>' +
      '</datalist></label>' +
      '<label class="or-field">IMEI or serial (factory channel)<input id="orbitIdent" type="text" placeholder="15-digit IMEI or device serial" value="' + esc(S.ident || "") + '"></label>' +
      '</div><div class="or-checks" id="orbitChecks"></div>' +
      '<div class="or-progress"><div id="orbitBar"></div></div>' +
      '<p class="sub or-status" id="orbitStatus">' + esc(S.status || "Ready.") + "</p>" +
      '<div class="rows" id="orbitTarget"></div>';
    var chSel = document.getElementById("orbitChannel");
    if (chSel) chSel.value = S.channel || "";
    var fw = panel("Fetch, decrypt and verify", "var(--blue)", body);
    view.appendChild(fw);
    // What the target means: the phone as it is now, next to what you typed.
    if (d.connected) {
      var tModel = (document.getElementById("orbitModel").value || d.model || "").trim();
      var tCsc = (S.csc || d.csc || "").trim();
      var tBuild = (S.build || d.build || "").trim();
      view.appendChild(section("Against this phone"));
      view.appendChild(panel("Diff", "var(--cyan)", [
        ["Model", d.model || "?", tModel, !tModel || tModel === d.model],
        ["CSC", d.csc || "?", tCsc, !tCsc || tCsc === d.csc],
        ["Build", d.build || "?", tBuild, !tBuild || tBuild === d.build]
      ].map(function (r) {
        return el("div", "or-diff" + (r[3] ? " same" : " diff"),
          '<span class="k">' + esc(r[0]) + '</span><span class="v">' + esc(r[1]) +
          '</span><span class="arrow">→</span><span class="v new">' + esc(r[2]) +
          '</span><span class="tag">' + (r[3] ? "same" : "changes") + "</span>");
      })));
    }
    var bar = el("div", "actions");
    function btn(label, icon, kind, run) {
      var b = el("button", "btn " + (kind || "ghost"), ico(icon) + "<span>" + esc(label) + "</span>");
      b.addEventListener("click", run); bar.appendChild(b); return b;
    }
    function readForm() {
      var m = document.getElementById("orbitModel"), c = document.getElementById("orbitCsc"), b = document.getElementById("orbitBuild");
      var ch = document.getElementById("orbitChannel"), idf = document.getElementById("orbitIdent");
      S.model = ((m && m.value) || "").trim() || d.model || "";
      S.csc = ((c && c.value) || "").trim();
      S.build = ((b && b.value) || "").trim();
      S.channel = ch ? ch.value : (S.channel || "");
      S.ident = idf ? idf.value.trim() : (S.ident || "");
    }
    var regions = document.getElementById("orbitRegions");
    if (regions) regions.addEventListener("click", function () {
      var m = ((document.getElementById("orbitModel") || {}).value || S.model || d.model || "").trim();
      if (!m) { toast("Enter a model first", false); return; }
      regions.disabled = true;
      setStatus("Listing every region for " + m + "\u2026");
      bridgeCall("cscList", m).then(function (raw) {
        var j = {}; try { j = JSON.parse(raw || "{}"); } catch (e) {}
        var dl = document.getElementById("orbitCscList");
        if (dl) {
          dl.innerHTML = "";
          (j.list || []).forEach(function (c) {
            var o = document.createElement("option"); o.value = c; dl.appendChild(o);
          });
        }
        setStatus(j.ok ? ((j.list || []).length + " regions for " + m + " \u2014 type a CSC or pick one from the list.")
                       : ("Region list failed: " + (j.error || "unknown")));
      }).catch(function () { setStatus("Region list failed."); }).then(function () { regions.disabled = false; });
    });
    btn("Check target", "check", "ghost", function () {
      readForm();
      paintChecks();
      if (!checks().every(function (c) { return c[1]; })) { setStatus("Fix the highlighted checks first."); return; }
      S.target = null; renderTarget();
      setStatus("Checking " + S.model + " / " + S.csc + " with Samsung\u2026");
      // The desktop engine has checkTarget; the Android bridge only speaks
      // latestBuild, which answers the same question over targetDone.
      if (B && typeof B.checkTarget === "function") call("checkTarget", S.model, S.csc, S.build);
      else call("latestBuild", S.model, S.csc);
    });
    btn("Fetch and verify", "download", "primary", function () {
      readForm();
      if (!checks().every(function (c) { return c[1]; })) { setStatus("Cannot fetch yet — resolve the checks above."); return; }
      var t = S.target || {};
      if (t.safety && t.safety.blocks) { setStatus("Refused — " + t.safety.headline); toast("Refused — " + t.safety.headline, false); return; }
      var warn = (t.safety && t.safety.headline) ? ("\n\n" + t.safety.headline + " — " + (t.safety.detail || "")) : "";
      confirmAction("Fetch this build?", S.model + " / " + S.csc + " / " + (S.build || "latest") + (S.channel ? (" / nature " + S.channel) : "") + (S.ident ? (" / " + S.ident) : "") + ". Orbit downloads from Samsung and verifies every file locally." + warn, function () {
        S.status = "Starting fetch for " + S.model + " / " + S.csc + " …";
        setStatus(S.status);
        var idf = S.ident || "";
        var isImei = /^\d{15}$/.test(idf);
        bridgeCall("fetch", S.model, S.csc, S.build, "", isImei ? "" : idf, isImei ? idf : "", S.channel || "").then(function (r) {
          if (r === "started") {
            S.transferActive = true;
            S.status = "Fetching " + S.model + " / " + S.csc + " …";
          } else {
            S.status = String(r || "Could not start the fetch.");
          }
          if (DEST === "firmware") render(); else setStatus(S.status);
        });
      });
    });
    btn("Verify folder", "shield", "ghost", function () {
      bridgeCall("verify", "").then(function (r) { if (r === "started") setStatus("Verifying the downloads folder …"); else if (r !== "done" && r !== "error") setStatus(String(r || "Verify started.")); });
    });
    if (B && typeof B.openApp === "function") {
      function openSibling(key, label) {
        bridgeCall("openApp", key).then(function (raw) {
          var j = {}; try { j = JSON.parse(raw || "{}"); } catch (e) {}
          toast(j.ok ? (label + " opened.") : (j.error || ("Could not open " + label + ".")), !!j.ok);
        });
      }
      btn("Root with Forge", "key", "ghost", function () { openSibling("forge", "Unbolt Forge"); });
      btn("Analyze in Crucible", "cpu", "ghost", function () { openSibling("crucible", "Crucible"); });
    }
    function xfer(fn) {
      bridgeCall(fn).then(function (raw) {
        var j = {}; try { j = JSON.parse(raw || "{}"); } catch (e) {}
        var msg = j.message || String(raw || "No transfer is running.");
        setStatus(msg); toast(msg, !!j.ok);
      });
    }
    if (S.transferActive) {
      btn("Pause", "shield", "ghost", function () { xfer("pauseFetch"); });
      btn("Resume", "play", "ghost", function () { xfer("resumeFetch"); });
      btn("Cancel", "alert", "ghost", function () { xfer("cancelFetch"); });
    } else {
      bar.appendChild(el("span", "sub or-hint", "Pause / Resume / Cancel appear while a fetch is running."));
    }
    fw.appendChild(bar);
    view.appendChild(section("Build history"));
    var histBox = el("div");
    histBox.innerHTML = '<p class="sub">Every released build Samsung lists for this model and CSC — pick one to fill Build, then Check target or Fetch.</p><div class="rows" id="orbitBuildList"></div>';
    var hb = el("button", "btn ghost", ico("list") + "<span>List builds</span>");
    hb.addEventListener("click", function () {
      readForm();
      var m = S.model, c = S.csc;
      if (!m || !c) { setStatus("Enter a model and CSC first."); return; }
      hb.disabled = true;
      var list = document.getElementById("orbitBuildList");
      if (list) list.innerHTML = '<p class="sub">Asking Samsung for the build history…</p>';
      bridgeCall("buildHistory", m, c).then(function (raw) {
        var j = {}; try { j = JSON.parse(raw || "{}"); } catch (e) {}
        var builds = j.builds || [];
        if (!j.ok) { if (list) list.innerHTML = '<p class="sub">' + esc(j.error || "No builds found.") + "</p>"; return; }
        if (list) {
          list.innerHTML = "";
          builds.forEach(function (b, i) {
            var row = el("div", "row", '<span class="k">' + (i === 0 ? "latest" : ("#" + (i + 1))) +
              '</span><span class="v">' + esc(b.version) + (b.os ? " · " + esc(b.os) : "") + "</span>");
            var use = el("button", "btn ghost or-copy", "<span>Use</span>");
            use.addEventListener("click", function () {
              var inp = document.getElementById("orbitBuild"); if (inp) inp.value = b.version;
              S.build = b.version; setStatus("Build set to " + b.version + ". Press Check target.");
            });
            row.appendChild(use);
            list.appendChild(row);
          });
        }
        setStatus(builds.length + " build(s) listed for " + m + " / " + c + ".");
      }).catch(function () { setStatus("Build history failed."); })
        .then(function () { hb.disabled = false; });
    });
    histBox.appendChild(el("div", "actions")).appendChild(hb);
    view.appendChild(panel("Every released build", "var(--green)", histBox));
    view.appendChild(section("Mirror"));
    var mirror = el("div");
    mirror.innerHTML = '<p class="sub">The mirror only supplies bytes \u2014 Orbit checks them against Samsung\u2019s CRC32 before the file is kept.</p>' +
      '<div class="or-form"><label class="or-field">Mirror URL<input id="orbitMirror" type="text" placeholder="https://…/xxxx.zip.enc4" value="' + esc(S.mirror || "") + '"></label></div>';
    var mb = el("button", "btn ghost", ico("download") + "<span>Fetch from mirror</span>");
    mb.addEventListener("click", function () {
      S.mirror = (document.getElementById("orbitMirror").value || "").trim();
      if (!S.mirror) { setStatus("Paste a mirror URL first."); return; }
      readForm();
      if (!S.model) S.model = d.model || "SM-F956B";
      setStatus("Fetching from mirror …");
      bridgeCall("fetchMirror", S.mirror, S.model, S.csc, S.build);
    });
    mirror.appendChild(el("div", "actions", ""));
    mirror.lastChild.appendChild(mb);
    view.appendChild(panel("Mirror", "var(--violet)", mirror));
    view.appendChild(section("Egress"));
    var egress = el("div");
    egress.innerHTML = '<p class="sub">One proxy per line (<span class="mono">http(s)://</span> or <span class="mono">socks5://</span>). When Samsung cools this address down, Orbit moves to the next one and the download resumes from the same offset \u2014 nothing already fetched is lost.</p>' +
      '<div class="or-form"><label class="or-field">Proxy URLs<textarea id="orbitEgress" rows="3" spellcheck="false" placeholder="socks5://127.0.0.1:10800&#10;socks5://127.0.0.1:10801">' + esc(S.egress || "") + '</textarea></label></div>' +
      '<div class="or-checks"><label class="or-check"><input id="orbitRotate" type="checkbox"' + (S.rotateOnThrottle ? " checked" : "") + '><span>Rotate egress when throttled</span></label></div>' +
      '<p class="sub or-status" id="orbitEgressStatus">' + esc(egressLine()) + "</p>";
    var eb = el("button", "btn ghost", ico("refresh") + "<span>Apply egress</span>");
    eb.addEventListener("click", function () {
      var ta = document.getElementById("orbitEgress"), tg = document.getElementById("orbitRotate");
      var text = ta ? ta.value : "", rotate = tg ? !!tg.checked : true;
      setStatus("Saving egress settings\u2026");
      bridgeCall("setEgress", text, rotate).then(function (raw) {
        var j = {}; try { j = JSON.parse(raw || "{}"); } catch (e) {}
        if (j.ok === false) {
          setStatus("Egress not saved \u2014 " + (j.error || "engine unavailable"));
          toast("Egress not saved", false);
          return;
        }
        S.egress = j.urls != null ? String(j.urls) : text;
        S.rotateOnThrottle = j.rotate != null ? !!j.rotate : rotate;
        if (j.active != null) S.egressActive = String(j.active);
        paintEgress();
        var n = (S.egress.match(/[^\s,;]+/g) || []).length;
        setStatus(n ? ("Egress saved \u2014 " + n + " endpoint(s).")
                    : "Egress cleared \u2014 connecting directly.");
      });
    });
    egress.appendChild(el("div", "actions", ""));
    egress.lastChild.appendChild(eb);
    view.appendChild(panel("Egress", "var(--green)", egress));
    refreshEgress();
    view.appendChild(section("New build watcher"));
    var watcher = el("div");
    watcher.innerHTML = '<p class="sub" id="watchStatus">' + (S.latest ? ("Latest published: " + esc(S.latest)) : "Not checked yet.") + "</p>";
    var wbar = el("div", "actions");
    var wt = el("button", "btn " + (S.watching ? "primary" : "ghost"), ico("refresh") + "<span>" + (S.watching ? "Watching" : "Watch for new builds") + "</span>");
    wt.addEventListener("click", function () { setWatch(!S.watching); });
    var wn = el("button", "btn ghost", ico("search") + "<span>Check now</span>");
    wn.addEventListener("click", checkBuild);
    wbar.appendChild(wt); wbar.appendChild(wn);
    watcher.appendChild(wbar);
    view.appendChild(panel("Watcher", "var(--cyan)", watcher));
    view.appendChild(section("Engine log"));
    view.appendChild(panel("Log", "var(--gold)", el("pre", "or-log", esc((S.log || []).join("\n") || "Nothing yet."))));
    paintChecks();
    renderTarget();
  }
  function brandOpen(url) {
    if (!url) return;
    if (B && typeof B.openExternal === "function") { bridgeCall("openExternal", url); return; }
    if (B && typeof B.openUrl === "function") { try { B.openUrl(url); } catch (e) {} return; }
    window.open(url, "_blank", "noopener");
  }
  function brandStatus(id, text, ok) {
    var p = document.getElementById(id);
    if (!p) return;
    p.textContent = text;
    p.classList.toggle("err", ok === false);
  }
  function sFirmwareGoogle() {
    var g = S.gl || (S.gl = { q: "", kind: "factory", status: "", data: null });
    view.appendChild(section("Live lookup"));
    var body = el("div");
    body.innerHTML = '<div class="or-form">' +
      '<label class="or-field">Device or build<input id="glQuery" type="text" placeholder="cubs, Pixel 11, CP4A\u2026" value="' + esc(g.q) + '"></label>' +
      '<label class="or-field">Image type<select id="glKind"><option value="factory">Factory image</option><option value="ota">Full OTA</option></select></label>' +
      '<button id="glGo" class="btn primary" type="button" style="align-self:end;min-height:42px">Look up</button>' +
      '</div><p class="sub or-status" id="glStatus">' + esc(g.status || "Search Google\'s official factory and OTA tables.") + '</p>' +
      '<div class="rows" id="glResults"></div>';
    view.appendChild(panel("Google Pixel", "var(--blue)", body));
    var kindSel = document.getElementById("glKind");
    if (kindSel) kindSel.value = g.kind || "factory";
    var go = document.getElementById("glGo");
    if (go) go.addEventListener("click", runGoogleLookup);
    var qi = document.getElementById("glQuery");
    if (qi) qi.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); runGoogleLookup(); } });
    if (kindSel) kindSel.addEventListener("change", runGoogleLookup);
    paintGoogle();
  }
  function runGoogleLookup() {
    var g = S.gl;
    var qi = document.getElementById("glQuery"), ks = document.getElementById("glKind");
    g.q = ((qi && qi.value) || "").trim();
    g.kind = (ks && ks.value) || "factory";
    g.status = "Asking Google for " + (g.kind === "ota" ? "full OTA images" : "factory images") + "\u2026";
    brandStatus("glStatus", g.status);
    bridgeCall("brandList", "google", g.q, g.kind).then(function (raw) {
      var j = {}; try { j = JSON.parse(raw || "{}"); } catch (e) {}
      if (!j.ok) {
        g.status = "Google lookup failed: " + (j.error || "unavailable");
        g.data = null; brandStatus("glStatus", g.status, false); paintGoogle(); return;
      }
      g.data = j;
      g.status = j.query
        ? ((j.devices || []).length + " device(s) matched for \"" + j.query + "\".")
        : (j.totalDevices + " Google device codenames \u00b7 " + j.totalBuilds + " official builds. Pick a codename or search.");
      brandStatus("glStatus", g.status, true);
      paintGoogle();
    }).catch(function () { g.status = "Google lookup failed."; brandStatus("glStatus", g.status, false); });
  }
  function paintGoogle() {
    var g = S.gl, box = document.getElementById("glResults");
    if (!box) return;
    box.innerHTML = "";
    var data = g && g.data;
    if (!data) return;
    var devices = data.devices || [];
    if (!g.q && devices.length) {
      var wrap = el("div", "actions"); wrap.style.flexWrap = "wrap";
      devices.slice(0, 80).forEach(function (dev) {
        var cb = el("button", "btn ghost or-copy", "<span>" + esc(dev.name) + " \u00b7 " + esc(dev.codename) + "</span>");
        cb.type = "button";
        cb.addEventListener("click", function () {
          var qi = document.getElementById("glQuery"); if (qi) qi.value = dev.codename;
          runGoogleLookup();
        });
        wrap.appendChild(cb);
      });
      box.appendChild(wrap);
      return;
    }
    devices.forEach(function (dev) {
      box.appendChild(el("div", "hub-sub-head", esc(dev.name) + " \u00b7 " + esc(dev.codename)));
      (dev.builds || []).forEach(function (b) {
        var row = el("div", "row", '<span class="k">' + esc(b.version) + (b.build ? " \u00b7 " + esc(b.build) : "") + '</span><span class="v">' + esc(b.date || "") + "</span>");
        if (b.sha256) {
          var cp = el("button", "btn ghost or-copy", "<span>Copy SHA</span>");
          cp.type = "button"; cp.title = b.sha256;
          cp.addEventListener("click", function () { bridgeCall("copyText", b.sha256).then(function () { toast("SHA-256 copied.", true); }); });
          row.appendChild(cp);
        }
        var dl = el("button", "btn primary or-copy", "<span>Download</span>");
        dl.type = "button";
        var fn = String(b.url || "").split("?")[0].split("/").pop() || "firmware.zip";
        dl.addEventListener("click", function () {
          bridgeCall("googleDownload", b.url, fn, b.sha256 || "").then(function (r) {
            var msg = String(r || "Could not start the download.");
            var good = msg.indexOf("refused") !== 0 && msg.indexOf("failed") === -1;
            brandStatus("glStatus", msg, good);
            toast(msg, good);
          });
        });
        row.appendChild(dl);
        if (b.flash) {
          var fl = el("button", "btn ghost or-copy", "<span>Flash</span>");
          fl.type = "button";
          fl.addEventListener("click", function () { brandOpen(b.flash); });
          row.appendChild(fl);
        }
        box.appendChild(row);
      });
    });
  }
  function sFirmwareXiaomi() {
    var x = S.xm || (S.xm = { q: "", method: "", status: "", data: null });
    view.appendChild(section("Live lookup"));
    var body = el("div");
    body.innerHTML = '<div class="or-form">' +
      '<label class="or-field">Device or build<input id="xmQuery" type="text" placeholder="agate, Xiaomi 11T, POCO F7\u2026" value="' + esc(x.q) + '"></label>' +
      '<label class="or-field">Package type<select id="xmMethod"><option value="">Recovery + fastboot</option><option value="recovery">Recovery ROM (.zip)</option><option value="fastboot">Fastboot ROM (.tgz)</option></select></label>' +
      '<button id="xmGo" class="btn primary" type="button" style="align-self:end;min-height:42px">Look up</button>' +
      '</div><p class="sub or-status" id="xmStatus">' + esc(x.status || "Search official Xiaomi recovery and fastboot packages.") + '</p>' +
      '<div class="rows" id="xmResults"></div>';
    view.appendChild(panel("Xiaomi / Redmi / POCO", "var(--blue)", body));
    var ms = document.getElementById("xmMethod");
    if (ms) ms.value = x.method || "";
    var go = document.getElementById("xmGo");
    if (go) go.addEventListener("click", runXiaomiLookup);
    var qi = document.getElementById("xmQuery");
    if (qi) qi.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); runXiaomiLookup(); } });
    if (ms) ms.addEventListener("change", runXiaomiLookup);
    paintXiaomi();
  }
  function runXiaomiLookup() {
    var x = S.xm;
    var qi = document.getElementById("xmQuery"), ms = document.getElementById("xmMethod");
    x.q = ((qi && qi.value) || "").trim();
    x.method = (ms && ms.value) || "";
    x.status = "Asking Xiaomi firmware index\u2026";
    brandStatus("xmStatus", x.status);
    bridgeCall("brandList", "xiaomi", x.q, x.method).then(function (raw) {
      var j = {}; try { j = JSON.parse(raw || "{}"); } catch (e) {}
      if (!j.ok) {
        x.status = "Xiaomi lookup failed: " + (j.error || "unavailable");
        x.data = null; brandStatus("xmStatus", x.status, false); paintXiaomi(); return;
      }
      x.data = j;
      var cnt = 0;
      (j.devices || []).forEach(function (de) { cnt += (de.builds || []).length; });
      x.status = j.query
        ? ((j.devices || []).length + " device region(s) \u00b7 " + cnt + " package(s).")
        : ("Latest across " + (j.devices || []).length + " device region(s) \u00b7 " + cnt + " package(s); indexed " + j.totalDevices + " codenames / " + j.totalBuilds + " builds.");
      brandStatus("xmStatus", x.status, true);
      paintXiaomi();
    }).catch(function () { x.status = "Xiaomi lookup failed."; brandStatus("xmStatus", x.status, false); });
  }
  function paintXiaomi() {
    var x = S.xm, box = document.getElementById("xmResults");
    if (!box) return;
    box.innerHTML = "";
    var data = x && x.data;
    if (!data) return;
    (data.devices || []).forEach(function (dev) {
      box.appendChild(el("div", "hub-sub-head", esc(dev.name) + " \u00b7 " + esc(dev.codename)));
      (dev.builds || []).forEach(function (b) {
        var meta = [b.android ? ("Android " + b.android) : "", b.branch || "", b.size || "", b.date || ""].filter(Boolean).join(" \u00b7 ");
        var row = el("div", "row", '<span class="k">' + esc(b.version) + ' \u00b7 ' + esc(b.method) + '</span><span class="v">' + esc(meta) + "</span>");
        if (b.md5) {
          var cp = el("button", "btn ghost or-copy", "<span>Copy MD5</span>");
          cp.type = "button"; cp.title = b.md5;
          cp.addEventListener("click", function () { bridgeCall("copyText", b.md5).then(function () { toast("MD5 copied.", true); }); });
          row.appendChild(cp);
        }
        var dl = el("button", "btn primary or-copy", "<span>Download</span>");
        dl.type = "button";
        dl.addEventListener("click", function () {
          bridgeCall("xiaomiDownload", dev.codename, b.version, b.method, b.filename || "firmware.zip", b.md5 || "").then(function (r) {
            var msg = String(r || "Could not start the download.");
            var good = msg.indexOf("refused") !== 0 && msg.indexOf("failed") === -1;
            brandStatus("xmStatus", msg, good);
            toast(msg, good);
          });
        });
        row.appendChild(dl);
        box.appendChild(row);
      });
    });
  }
  function setStatus(text) {
    S.status = text;
    var s = document.getElementById("orbitStatus");
    if (s) s.textContent = text;
  }

  function sArchive() {
    view.appendChild(head("Archive", "Everything downloaded, kept with its SHA-256. The hash is the proof."));
    view.appendChild(actions([
      { label: "Refresh", icon: "refresh", run: function () { delete CACHE.archive; loadArchive(); render(); } },
      { label: "Verify folder", icon: "shield", run: function () { bridgeCall("verify", "").then(function (r) { if (r === "started") toast("Verifying the downloads folder…", true); else if (r !== "done" && r !== "error") toast(String(r || "Verify started."), false); }); } },
      { label: "Open folder", icon: "archive", run: function () { bridgeCall("openDownloads").then(function (r) { toast(r === "opened" ? "Opened the downloads folder." : String(r || "Could not open the folder."), r === "opened"); }); } }
    ]));
    if (S.archive.length) {
      var list = el("div", "or-builds");
      S.archive.forEach(function (f) {
        var row = el("div", "or-build",
          '<div class="or-build-top"><b>' + esc(f.name) + '</b>' +
          (f.size ? '<span class="sz">' + esc(f.size) + '</span>' : "") + "</div>" +
          '<span class="sha">SHA-256 · ' + esc(f.sha || "—") + "</span>");
        if (f.sha) {
          var cb = el("button", "btn ghost or-copy", ico("copy") + "<span>Copy SHA</span>");
          cb.addEventListener("click", function () {
            bridgeCall("copyText", f.sha).then(function () { toast("SHA-256 copied for " + f.name + ".", true); });
          });
          row.appendChild(cb);
        }
        list.appendChild(row);
      });
      view.appendChild(panel("Files · " + S.archive.length, "var(--violet)", list));
    } else {
      view.appendChild(panel("Files · 0", "var(--violet)", empty("Nothing downloaded yet", "Fetch a build and it lands here with its hash, ready to verify.",
                   { label: "Open Firmware", run: function () { go("firmware", ""); } })));
    }
    var androidHost = /Android/i.test(versionOf() || "");
    view.appendChild(panel("Where it lives", "var(--cyan)", kv([
      ["Folder", androidHost ? "Android/data/com.unbolt.orbit/files/Download" : "Downloads / orbit"],
      ["Verification", androidHost ? "SHA-256 cached in Archive (large files hash in the background)" : "SHA-256 before use"]
    ])));
  }

  function sMoreMenu() {
    view.appendChild(head("More", "Everything about Orbit, your phone and the desktop service tools — one tap away."));
    view.appendChild(grid([
      tile("device", "Phone & slots", "Model, CSC, build, adb connection and the partition table", "device", "var(--cyan)", function () { go("more", "device"); }),
      tile("cpu", "Device lab", "Detect Download mode, dump or print PIT, verify .tar.md5 and flash with odin4", "service", "var(--gold)", function () { go("more", "service"); }),
      tile("shield", "Safety", "What Orbit does and does not write to a phone — and the opt-in crash reports", "rules", "var(--green)", function () { go("more", "safety"); }),
      tile("list", "Sources", "Where builds, keys and mirror bytes come from", "sources", "var(--blue)", function () { go("more", "sources"); }),
      tile("search", "Toolchain", "What Orbit needs on this machine, with a live adb check", "tools", "var(--gold)", function () { go("more", "toolchain"); }),
      tile("play", "Tutorial", "The guided tour, eight short steps, around a minute", "tour", "var(--violet)", function () { go("more", "tutorial"); }),
      tile("more", "About Orbit", "Version, licence, credits and the signed update check", "about", "var(--cyan)", function () { go("more", "about"); })
    ]));
  }
  function sMoreAbout() {
    view.appendChild(head("About Orbit", "A Samsung, Google Pixel and Xiaomi firmware workbench for desktop and Android."));
    view.appendChild(panel("Program", "var(--blue)", kv([
      ["Program", "Orbit"], ["Version", versionOf() || "—"],
      ["Licence", "GPL-3.0-or-later"], ["Publisher", "Unbolt Inc"]
    ])));
    view.appendChild(panel("What it does", "var(--violet)", el("div", "rows",
      '<div class="row"><span class="k">Firmware</span><span class="v">Finds official builds for the exact model and CSC.</span></div>' +
      '<div class="row"><span class="k">Verification</span><span class="v">Decrypts and proves every file with SHA-256 before use.</span></div>' +
      '<div class="row"><span class="k">Phone</span><span class="v">Read-only except Device lab (Odin flash, reboot) after explicit confirmation.</span></div>')));
    var up = el("div");
    up.innerHTML = '<p class="sub" id="aboutUpdate">Checked against the signed published manifest.</p><div id="aboutWhatsNew"></div>';
    var ub = el("button", "btn ghost", ico("refresh") + "<span>Check for updates</span>");
    ub.addEventListener("click", function () {
      var note = document.getElementById("aboutUpdate");
      if (note) note.textContent = "Checking the published manifest…";
      var wn = document.getElementById("aboutWhatsNew");
      if (wn) wn.innerHTML = "";
      bridgeCall("latest").then(function (raw) {
        var j = {}; try { j = JSON.parse(raw || "{}"); } catch (e) {}
        var me = String(versionOf() || "").trim();
        var line = document.getElementById("aboutUpdate");
        if (!line) return;
        if (j.error) { line.textContent = "Update check failed \u2014 " + j.error; return; }
        line.textContent = (j.version && me && verCmp(j.version, me) > 0)
          ? "Update available: v" + j.version + " \u2014 use the update chip in the header."
          : "Up to date \u2014 v" + (me || "\u2014") + " (published: v" + (j.version || "\u2014") + ").";
        var wn = document.getElementById("aboutWhatsNew");
        if (wn && j.whatsNew && j.whatsNew.length) {
          wn.innerHTML = '<div class="listhead"><h3>What\u2019s new in v' + esc(String(j.version || "")) + "</h3></div>";
          j.whatsNew.forEach(function (x) {
            wn.appendChild(el("div", "row", '<span class="k">\u2022</span><span class="v">' + esc(String(x)) + "</span>"));
          });
        }
      });
    });
    up.appendChild(el("div", "actions")).appendChild(ub);
    view.appendChild(panel("Updates", "var(--cyan)", up));
    view.appendChild(panel("Links and credits", "var(--gold)", kv([
      ["Website", "www.getyahrootback.com/tools/orbit/"],
      ["Issues", "codeberg.org/getbacktoyahroots/orbit/issues"],
      ["Licence", "GPL-3.0-or-later \u2014 full text in /usr/share/doc/orbit-qt/LICENSE"],
      ["Notices", "Third-party attribution in /usr/share/doc/orbit-qt/THIRD-PARTY-NOTICES.txt"]
    ])));
  }
  function sMoreSafety() {
    view.appendChild(head("Safety", "What Orbit will and will not do to your phone."));
    view.appendChild(panel("Rails", "var(--green)", kv([
      ["Writes to the device", "Only from More → Device lab (Odin flash, reboot) after explicit confirmation; every other page is read-only"],
      ["Downloads", "Samsung FUS, Google dl.google.com, Xiaomi CDN via Orbit, or a mirror you paste"],
      ["Verification", "Samsung CRC32 and SHA-256 manifests before use"],
      ["Phone access", "adb reads for model, CSC, build and partitions; Device lab adds Download-mode tools"]
    ])));
    var tcard = el("div");
    tcard.innerHTML = '<p class="sub">When enabled, an unhandled error writes a support bundle to ~/.local/share/unbolt-run/ and the next launch offers to attach it. Nothing is sent without your explicit action. Off by default.</p>' +
      '<label style="display:flex;align-items:center;gap:8px;cursor:pointer">' +
      '<input type="checkbox" id="orbitTelemetry" style="width:18px;height:18px"><span>Send crash reports (opt-in)</span></label>';
    view.appendChild(panel("Crash reports (opt-in)", "var(--cyan)", tcard));
    var tt = document.getElementById("orbitTelemetry");
    if (tt) { try { tt.checked = localStorage.getItem("polyqon.suite.telemetry") === "1"; } catch (e) {}
      tt.addEventListener("change", function () { try { localStorage.setItem("polyqon.suite.telemetry", tt.checked ? "1" : "0"); } catch (e) {} }); }
  }
  function sMoreSources() {
    view.appendChild(head("Sources", "Where the builds come from."));
    view.appendChild(panel("Sources", "var(--cyan)", kv([
      ["Firmware", "Samsung FUS, Google factory/OTA tables, Xiaomi CDN index"], ["Mirror", "Optional, user-supplied"],
      ["Engine", "Orbit's own FUS client"], ["FUS tables", "auth_param.dat from Bifrost (MIT)"],
      ["Licence", "GPL-3.0-or-later \u2014 notices in /usr/share/doc/orbit-qt/"]
    ])));
  }
  function sMoreToolchain() {
    view.appendChild(head("Toolchain", "What Orbit needs on this machine."));
    view.appendChild(panel("Tools", "var(--gold)", kv([
      ["adb", "required for device reads"], ["fastboot", "not used by Orbit"], ["Engine", "bundled with the app"]
    ])));
    var box = el("div");
    var out = el("pre", "or-log", "Press \u201cCheck this machine\u201d to read adb on this computer.");
    var b = el("button", "btn ghost", ico("search") + "<span>Check this machine</span>");
    b.addEventListener("click", function () {
      out.textContent = "Checking adb\u2026";
      bridgeCall("usb").then(function (raw) { out.textContent = String(raw || "adb returned nothing"); });
    });
    box.appendChild(el("div", "actions")).appendChild(b);
    box.appendChild(out);
    view.appendChild(panel("This machine", "var(--cyan)", box));
  }
  function sMoreService() {
    view.appendChild(head("Device lab", "Download mode service: detect, PIT, MD5 and Odin flash — explicit actions only."));
    var st = el("p", "sub", "Checking tools…");
    var tbox = el("div");
    tbox.appendChild(st);
    var out = el("pre", "or-log", "Output appears here.");
    function refreshStatus() {
      bridgeCall("serviceStatus").then(function (raw) {
        var j = {}; try { j = JSON.parse(raw || "{}"); } catch (e) {}
        if (j.error) { st.textContent = j.error; return; }
        if (j.android) { st.textContent = j.note || "Device lab flashing and PIT are desktop-only (needs odin4/heimdall over USB)."; return; }
        var t = j.tools || {};
        st.textContent = "odin4: " + (t.odin4 ? "ready" : "missing") +
          " · heimdall: " + (t.heimdall ? "ready" : "missing") +
          " · adb: " + (t.adb ? "ready" : "missing") +
          " · phone: " + ((j.adb || []).join(", ") || "none");
      });
    }
    refreshStatus();
    var rb = el("button", "btn ghost", ico("refresh") + "<span>Refresh tools</span>");
    rb.addEventListener("click", refreshStatus);
    tbox.appendChild(el("div", "actions")).appendChild(rb);
    view.appendChild(panel("Tools", "var(--cyan)", tbox));
    var bar = el("div", "actions");
    function action(label, icon, fn, confirmText) {
      var b = el("button", "btn ghost", ico(icon) + "<span>" + esc(label) + "</span>");
      b.addEventListener("click", function () {
        if (confirmText) confirmAction(label + "?", confirmText, fn);
        else fn();
      });
      bar.appendChild(b);
      return b;
    }
    action("Detect download mode", "search", function () {
      out.textContent = "Detecting Download mode device…";
      bridgeCall("detectDownload").then(function (r) {
        var j = {}; try { j = JSON.parse(r || "{}"); } catch (e) {}
        out.textContent = [j.error, j.odin4, j.heimdall].filter(Boolean).join("\n\n") || "No download-mode device detected.";
      });
    });
    action("Dump PIT", "download", function () {
      out.textContent = "Reading PIT from the phone…";
      bridgeCall("dumpPit", "").then(function (r) {
        var j = {}; try { j = JSON.parse(r || "{}"); } catch (e) {}
        out.textContent = (j.ok ? ("PIT saved: " + j.path + "\n") : (j.error || "PIT dump failed. ")) + (j.out || "");
      });
    });
    action("Print PIT", "list", function () {
      out.textContent = "Reading PIT…";
      bridgeCall("printPit", "").then(function (r) {
        var j = {}; try { j = JSON.parse(r || "{}"); } catch (e) {}
        out.textContent = j.out || j.error || "No PIT output.";
      });
    });
    action("Verify .tar.md5", "shield", function () {
      out.textContent = "Checking .tar.md5 trailers in the downloads folder…";
      bridgeCall("verifyMd5", "").then(function (r) {
        var j = {}; try { j = JSON.parse(r || "{}"); } catch (e) {}
        var rows = (j.files || []).map(function (f) {
          return (f.ok ? "OK   " : "FAIL ") + f.file + (f.md5 ? ("  md5 " + f.md5) : "") + (f.why ? ("  (" + f.why + ")") : "");
        });
        out.textContent = rows.length ? rows.join("\n")
          : ("No .tar.md5 files in " + (j.folder || "the downloads folder") + (j.error ? " — " + j.error : ""));
      });
    });
    action("Reboot to download mode", "cpu", function () {
      bridgeCall("rebootDevice", "download").then(function (r) {
        var j = {}; try { j = JSON.parse(r || "{}"); } catch (e) {}
        out.textContent = j.ok ? ("Rebooting " + j.serial + " to Download mode.") : (j.error || j.out || "Reboot failed.");
      });
    }, "The phone will reboot into Download mode. Unsaved work on the phone can be lost.");
    action("Reboot normal", "refresh", function () {
      bridgeCall("rebootDevice", "normal").then(function (r) {
        var j = {}; try { j = JSON.parse(r || "{}"); } catch (e) {}
        out.textContent = j.ok ? ("Rebooting " + j.serial + " normally.") : (j.error || j.out || "Reboot failed.");
      });
    }, "The phone will reboot normally.");
    view.appendChild(panel("Actions", "var(--blue)", bar));
    var fbox = el("div");
    fbox.innerHTML = '<p class="sub">Point at a folder holding Odin archives (BL, AP, CP, CSC or HOME_CSC). Dry-run validates with odin4 <code>--check-only</code> without writing. Flash writes after confirmation. HOME_CSC keeps user data; CSC wipes it.</p>' +
      '<div class="or-form"><label class="or-field">Firmware folder<input id="orbitFlashFolder" type="text" placeholder="/home/you/Downloads/orbit" value="' + esc(S.flashFolder || "") + '"></label></div>' +
      '<div class="or-checks"><label class="or-check"><input id="orbitUseCsc" type="checkbox"' + (S.useCsc ? " checked" : "") + '><span>Use CSC (wipe user data) instead of HOME_CSC</span></label></div>';
    var fbar = el("div", "actions");
    function folderVal() { return ((document.getElementById("orbitFlashFolder") || {}).value || "").trim(); }
    function flags() { var u = document.getElementById("orbitUseCsc"); S.useCsc = u ? !!u.checked : false; return S.useCsc; }
    var scan = el("button", "btn ghost", ico("search") + "<span>Scan slots</span>");
    scan.addEventListener("click", function () {
      var f = folderVal(); S.flashFolder = f; out.textContent = "Scanning " + (f || "the downloads folder") + "…";
      bridgeCall("scanSlots", f).then(function (r) {
        var j = {}; try { j = JSON.parse(r || "{}"); } catch (e) {}
        var s = j.slots || {};
        out.textContent = j.ok ? Object.keys(s).map(function (k) { return k + ": " + s[k]; }).join("\n")
          : (j.error || "No firmware slots found.");
      });
    });
    var dry = el("button", "btn ghost", ico("shield") + "<span>Dry-run flash</span>");
    dry.addEventListener("click", function () {
      var f = folderVal(); S.flashFolder = f; out.textContent = "Validating firmware with odin4 --check-only…";
      bridgeCall("flashFirmware", f, true, false, flags()).then(function (r) {
        var j = {}; try { j = JSON.parse(r || "{}"); } catch (e) {}
        out.textContent = (j.error ? j.error + "\n" : "") +
          (j.out || (j.ok ? "Dry-run passed for " + (j.used || []).join("/") : "Dry-run failed."));
      });
    });
    var fl = el("button", "btn primary", ico("alert") + "<span>Flash firmware</span>");
    fl.addEventListener("click", function () {
      var f = folderVal(); S.flashFolder = f;
      if (!f) { out.textContent = "Enter the firmware folder first."; return; }
      confirmAction("Flash firmware with odin4?",
        "This writes the archives in " + f + " to the connected phone in Download mode. A wrong model, PIT or lower update bit can brick it. Confirm the exact model and bit first.",
        function () {
          out.textContent = "Flashing — do not unplug the phone…";
          bridgeCall("flashFirmware", f, false, true, flags()).then(function (r) {
            var j = {}; try { j = JSON.parse(r || "{}"); } catch (e) {}
            out.textContent = (j.error ? j.error + "\n" : "") +
              (j.out || (j.ok ? "Flash finished; phone rebooting." : "Flash failed."));
          });
        });
    });
    fbar.appendChild(scan); fbar.appendChild(dry); fbar.appendChild(fl);
    fbox.appendChild(fbar);
    view.appendChild(panel("Flash with odin4", "var(--gold)", fbox));
    view.appendChild(panel("Output", "var(--violet)", out));
  }
  function sMoreTutorial() {
    view.appendChild(head("Tutorial", "Eight steps, start to finish."));
    // The action comes first: it is what the page is for, and on a phone the
    // step list is long enough to push a bottom button off-screen.
    var b = el("button", "btn primary", ico("play") + "<span>Start the tutorial</span>");
    b.addEventListener("click", function () { openTutorial(0); });
    view.appendChild(el("div", "actions", "")).appendChild(b);
    var list = el("div");
    TUT.forEach(function (s, i) {
      list.appendChild(el("div", "or-tut-row", "<b>" + (i + 1) + ". " + esc(s[0]) + '</b><span class="s">' + esc(s[1]) + "</span>"));
    });
    view.appendChild(panel("Steps", "var(--blue)", list));
  }

 /* ---------------------------------------------------------------- appearance */
  var THEMES = [["#6f8cff", "#b083ff"], ["#5ee7ff", "#6f8cff"], ["#6fe08a", "#5ee7ff"], ["#ffc24d", "#b083ff"]];
  function applyAccent(c) { document.documentElement.style.setProperty("--accent", c); try { localStorage.setItem("polyqon.suite.accent", c); } catch (e) {} }
  function applyRadius(n) { document.documentElement.style.setProperty("--rf-radius", n + "px"); try { localStorage.setItem("polyqon.suite.radius", String(n)); } catch (e) {} }
  function applyDensity(v) { document.body.classList.toggle("compact", v === "compact"); try { localStorage.setItem("polyqon.suite.density", v); } catch (e) {} }
  function applyTheme(mode) {
    // Orbit's custom palette is dark-only: never enter the half-styled light mode.
    if (document.documentElement.getAttribute("data-dark-only") === "1") mode = "dark";
    document.documentElement.setAttribute("data-theme", mode === "light" ? "light" : "dark");
    try { localStorage.setItem("polyqon.suite.theme", mode === "light" ? "light" : "dark"); } catch (e) {}
  }
  function restoreAppearance() {
    try {
      var t = localStorage.getItem("polyqon.suite.theme"); if (t) applyTheme(t);
      var a = localStorage.getItem("polyqon.suite.accent") || localStorage.getItem("orbit.accent"); if (a) applyAccent(a);
      var r = localStorage.getItem("polyqon.suite.radius") || localStorage.getItem("orbit.radius"); if (r) applyRadius(parseInt(r, 10));
      var d = localStorage.getItem("polyqon.suite.density") || localStorage.getItem("orbit.density"); if (d) applyDensity(d);
    } catch (e) {}
  }
  /* ------------------------------------------------------------------ tutorial */
  var TUT = [
    ["What Orbit is", "Orbit is a multi-brand firmware workbench. It finds official Samsung builds by model and CSC, Google Pixel factory/OTA images and Xiaomi recovery/fastboot packages, fetches them from the vendor (or streams Xiaomi via Orbit), verifies published hashes locally, then keeps a hash-checked archive. It never writes to your phone."],
    ["Connect and identify", "Plug in with USB debugging on and the Overview card reads the model, region, build and One UI version from the handset. No phone attached? You can still fetch by hand by typing the model, CSC and build on Firmware."],
    ["Pick the exact target", "On Firmware, enter the model and CSC, press List builds to see every released build, pick one, then Check target. Orbit asks Samsung for the build and shows its version, file name, size and CRC32, plus the anti-rollback (update bit) verdict against the connected phone."],
    ["Download safely", "Fetch pulls the encrypted bundle in resumable segments. If Samsung refuses the transfer, Orbit reports the reason instead of silently retrying. Pause, Resume and Cancel sit in the same action row and a paused or cancelled transfer keeps its partial file."],
    ["Verify before trusting", "Every file in Downloads / orbit is listed in Archive with its SHA-256 hash. Verify folder re-hashes the set against Samsung's manifest — the hash is the proof, not the filename or the date in the name."],
    ["Watch for new builds", "The watcher remembers your model and CSC and checks the published version every 30 minutes while Orbit is open. The setting survives restarts; turn it off from the same panel."],
    ["Device and safety", "More → Device reads model, slots and the partition table over adb. More → Device lab adds Download-mode detect, PIT, .tar.md5 verify, reboot and confirmed Odin flash on desktop."],
    ["Make it yours", "Appearance sets accent, radius and density; those choices are shared with the other desktop apps. Updates checks the signed published manifest and installs only after verifying the SHA-256 of the download."]
  ];
  var tutStep = 0;
  function tutRoot() { return document.getElementById("orbitTutorial"); }
  function openTutorial(n) {
    tutStep = n || 0;
    var r = tutRoot(); if (!r) return;
    r.hidden = false; renderTutorial();
    var n = r.querySelector("#otNext"); if (n) setTimeout(function () { n.focus(); }, 30);
  }
  function renderTutorial() {
    var r = tutRoot(); if (!r) return;
    r.querySelector("#otStepTitle").textContent = TUT[tutStep][0];
    r.querySelector("#otStepText").textContent = TUT[tutStep][1];
    r.querySelector("#otCount").textContent = (tutStep + 1) + " / " + TUT.length;
    r.querySelector("#otBack").disabled = tutStep === 0;
    r.querySelector("#otNext").textContent = tutStep === TUT.length - 1 ? "Done" : "Next";
    var body = r.querySelector(".ot-body");
    if (body) { body.classList.remove("step-in"); void body.offsetWidth; body.classList.add("step-in"); }
  }
  function closeTutorial() {
    var r = tutRoot(); if (r) r.hidden = true;
    try { localStorage.setItem("orbit.tutorial", "1"); } catch (e) {}
    call("tutorialSeen");
  }

 /* ------------------------------------------------------------ screen table */
  var SCREENS = {
    "home/": sHome,
    "appearance/": function () { if (window.UnboltSuitePresets) window.UnboltSuitePresets.mount(view, { appIcon: false, light: false }); },
    "firmware/": sFirmware, "archive/": sArchive,
    "more/": sMoreMenu,
    "more/about": sMoreAbout, "more/safety": sMoreSafety, "more/sources": sMoreSources,
    "more/toolchain": sMoreToolchain, "more/device": function () { sDeviceIdentity(); sDevicePartitions(); },
    "more/service": sMoreService,
    "more/tutorial": sMoreTutorial
  };

 /* ------------------------------------------------------------------ router */
  function destSubs(d) { return (DESTS[d] && DESTS[d].subs) || []; }
  function defaultSub(d) { if (d === "more") return ""; var s = destSubs(d); return s.length ? s[0][0] : ""; }
  function renderTabs() {
    var subs = destSubs(DEST);
    // Keep the pill element across renders so switching tabs slides it from
    // its old position instead of snapping a fresh one into place.
    var pill = tabs.querySelector(".tab-pill");
    tabs.innerHTML = "";
    if (!subs.length) { tabs.hidden = true; return; }
    tabs.hidden = false;
    if (!pill) pill = el("div", "tab-pill");
    tabs.appendChild(pill);
    subs.forEach(function (s) {
      var b = el("button", "tab" + (s[0] === SUB ? " on" : ""), esc(s[1]));
      b.addEventListener("click", function () { go(DEST, s[0]); });
      tabs.appendChild(b);
    });
    // One frame with the old transform still applied, then move: animates.
    requestAnimationFrame(function () { placeTabPill(pill); });
  }
  function placeTabPill(pill) {
    if (!tabs) return;
    pill = pill || tabs.querySelector(".tab-pill");
    var on = tabs.querySelector(".tab.on");
    if (!pill || !on) { if (pill) pill.style.opacity = "0"; return; }
    pill.style.opacity = "1";
    pill.style.width = on.offsetWidth + "px";
    pill.style.height = on.offsetHeight + "px";
    pill.style.transform = "translate3d(" + on.offsetLeft + "px," + on.offsetTop + "px,0)";
  }
  window.addEventListener("resize", function () { placeTabPill(); });
  var _lastPill = -1;
  function positionPill() {
    if (!dock) return;
    var pill = dock.querySelector(".pill-track"); if (!pill) return;
    var on = dock.querySelector("button.on"); if (!on) { pill.style.opacity = "0"; return; }
    var dr = dock.getBoundingClientRect(), br = on.getBoundingClientRect();
    pill.style.opacity = "1"; pill.style.width = br.width + "px";
    pill.style.transform = "translate3d(" + (br.left - dr.left - 1) + "px,0,0)";
    var idx = Array.prototype.indexOf.call(on.parentElement.children, on);
    if (idx !== _lastPill) {           // remember where the pill sits
      _lastPill = idx;
    }
  }
  var _dockBuilt = false;
  function renderDock() {
    // The dock changes colour with the selected destination, like the other
    // Unbolt APKs: drive --dock from the current DEST.
    var hue = DEST_DOCK_HUES[DEST] || DEST_DOCK_HUES.home;
    if (dock) dock.style.setProperty("--dock", hue);
    var wrap = document.querySelector(".bottom-dock");
    if (wrap) wrap.style.setProperty("--dock", hue);
    // Built once, like the Hub dock: re-rendering only moves the selection,
    // so the pill slides instead of being recreated and the dock never flickers.
    if (!_dockBuilt) {
      Object.keys(DESTS).forEach(function (k, i) {
        var d = DESTS[k];
        var b = el("button", "", '<span class="di">' + ico(d.icon) + '</span><span class="dl">' + esc(d.label) + "</span>");
        b.dataset.page = k;
        b.style.setProperty("--cell", DOCK_RAMP[i % DOCK_RAMP.length]);
        b.addEventListener("click", function () { go(k, defaultSub(k)); });
        dock.appendChild(b);
        if (i === 0) dock.style.setProperty("--dock", DOCK_RAMP[0]);
      });
      dock.appendChild(el("div", "pill-track"));
      _dockBuilt = true;
    }
    dock.querySelectorAll("button").forEach(function (b) {
      var on = b.dataset.page === DEST;
      b.classList.toggle("on", on);
      if (on) b.setAttribute("aria-current", "page");
      else b.removeAttribute("aria-current");
    });
    requestAnimationFrame(positionPill);
  }
  function render(dir) {
    // One class-based pop for every page and direction. Native View
    // Transitions are not used: their snapshots paint in the top layer,
    // over the dock, which made the dock glitch during navigation.
    paintPage(dir);
  }
  function paintPage(dir) {
    var d = S.device;
    if (link) { link.classList.toggle("on", !!d.connected); linkText.textContent = d.connected ? "Phone" : "No phone"; if (link) link.title = d.connected ? (d.model || "Phone connected") : "No phone connected"; }
    view.innerHTML = "";
    view.dataset.screen = DEST; view.dataset.sub = SUB;
    var fn = SCREENS[DEST + "/" + SUB] || SCREENS[DEST + "/"] || SCREENS["home/"];
    try { fn(); } catch (e) { view.appendChild(head("Something went wrong", String(e))); }
    var cards = view.querySelectorAll(".hub-card");
    for (var i = 0; i < cards.length; i++) cards[i].style.setProperty("--i", Math.min(i, 10));
    view.classList.remove("page-in", "page-anim", "page-back"); void view.offsetWidth;
    view.classList.add("page-in");
    if (dir === "back") view.classList.add("page-back");
    else if (dir === "forward") view.classList.add("page-anim");
    renderTabs(); renderDock();
    // Keyboard and screen-reader users land on the page, not nowhere.
    var h = view.querySelector("h1") || view;
    if (h) { h.setAttribute("tabindex", "-1"); h.focus({ preventScroll: true }); }
  }
  function go(dest, sub) {
    if (!DESTS[dest]) dest = "home";
    var subs = destSubs(dest);
    if (!sub) sub = subs.some(function (s) { return s[0] === SUB; }) ? SUB : defaultSub(dest);
    if (subs.length && !subs.some(function (s) { return s[0] === sub; })) sub = defaultSub(dest);
    hist.push({ d: DEST, s: SUB, y: window.scrollY });
    DEST = dest; SUB = sub;
    try { localStorage.setItem("orbit.last", JSON.stringify({ d: DEST, s: SUB })); } catch (e) {}
    render("forward");
    window.scrollTo({ top: 0, left: 0, behavior: "instant" });
  }
  function back() {
    var p = hist.pop();
    if (p) {
      DEST = p.d; SUB = p.s; render("back");
      window.scrollTo({ top: p.y || 0, left: 0, behavior: "instant" });   // where you were
    } else go("home", "");
  }
  function refreshAll() { loadDevice(); loadParts(); loadArchive(); render(); }

 /* ------------------------------------------------------------------- search */
  function buildIndex() {
    var out = [];
    Object.keys(DESTS).forEach(function (d) {
      var D = DESTS[d];
      if (!D.subs.length) out.push({ label: D.label, path: d, run: function () { go(d, ""); } });
      D.subs.forEach(function (s) { out.push({ label: s[1], path: D.label + " · " + s[1], run: function () { go(d, s[0]); } }); });
    });
    out.push({ label: "Open downloads folder", path: "Action", run: function () {
      bridgeCall("openDownloads").then(function (r) { toast(r === "opened" ? "Opened the downloads folder." : String(r || "Could not open the folder."), r === "opened"); });
    } });
    out.push({ label: "Verify downloads folder", path: "Action", run: function () {
      bridgeCall("verify", "").then(function (r) { if (r === "started") toast("Verifying the downloads folder…", true); else if (r !== "done" && r !== "error") toast(String(r || "Verify started."), false); });
    } });
    out.push({ label: "Start the tutorial", path: "Action", run: function () { openTutorial(0); } });
    out.push({ label: "Open the Device page", path: "Action", run: function () { go("more", "device"); } });
    out.push({ label: "Check for updates", path: "Action", run: function () { go("more", "about"); } });
    return out;
  }
  var INDEX = buildIndex();
  function flashPage() {
    // Point at what the jump landed on: the first card of the new page.
    setTimeout(function () {
      var card = view.querySelector(".hub-card, .row, .btn");
      if (!card) return;
      card.classList.add("hub-flash");
      setTimeout(function () { card.classList.remove("hub-flash"); }, 1400);
    }, 80);
  }
  function openPalette() {
    var ov = document.getElementById("paletteOverlay"); ov.hidden = false;
    var input = document.getElementById("paletteInput"); input.value = "";
    renderPalette(""); setTimeout(function () { input.focus(); }, 20);
  }
  function closePalette() { document.getElementById("paletteOverlay").hidden = true; }
  // Close whatever is on top; returns true when something was closed. Shared
  // by Escape (desktop) and the Android back key.
  function closeTop() {
    var tut = tutRoot();
    if (tut && !tut.hidden) { closeTutorial(); return true; }
    var ov = document.getElementById("paletteOverlay");
    if (ov && !ov.hidden) { closePalette(); return true; }
    var help = document.getElementById("helpOverlay");
    if (help && !help.hidden) { help.hidden = true; return true; }
    var dlg = document.getElementById("dialogOverlay");
    if (dlg && !dlg.hidden) { dlg.hidden = true; return true; }
    return false;
  }
  function renderPalette(q) {
    var box = document.getElementById("paletteResults");
    var needle = q.trim().toLowerCase();
    paletteItems = INDEX.filter(function (it) { return !needle || (it.label + " " + it.path).toLowerCase().indexOf(needle) >= 0; });
    paletteIndex = 0; box.innerHTML = "";
    if (!paletteItems.length) { box.appendChild(el("div", "empty", "No matches")); return; }
    paletteItems.forEach(function (it, i) {
      var b = el("button", "item" + (i === 0 ? " on" : ""), ico("search") + "<span>" + esc(it.label) + '</span><span class="path">' + esc(it.path) + "</span>");
      b.addEventListener("click", function () { closePalette(); it.run(); flashPage(); });
      box.appendChild(b);
    });
  }
  function movePalette(delta) {
    if (!paletteItems.length) return;
    paletteIndex = (paletteIndex + delta + paletteItems.length) % paletteItems.length;
    document.querySelectorAll("#paletteResults .item").forEach(function (n, i) { n.classList.toggle("on", i === paletteIndex); });
  }
  function runPalette() { var it = paletteItems[paletteIndex]; if (it) { closePalette(); it.run(); } }

 /* --------------------------------------------------------------------- wire */
  function wireEngineSignals() {
    if (!B) return;
    if (B.fetchProgress && B.fetchProgress.connect) {
      B.fetchProgress.connect(function (pct) {
        setStatus("Downloading \u2026 " + pct + "%");
        var bar = document.getElementById("orbitBar");
        if (bar) bar.style.transform = "scaleX(" + (Math.max(0, Math.min(100, Number(pct) || 0)) / 100) + ")";
      });
    }
    if (B.fetchLog && B.fetchLog.connect) {
      B.fetchLog.connect(function (line) {
        S.log.push(String(line)); if (S.log.length > 60) S.log.shift();
        setStatus(String(line));
        var pre = document.querySelector(".or-log"); if (pre) pre.textContent = S.log.join("\n");
      });
    }
    if (B.fetchDone && B.fetchDone.connect) {
      B.fetchDone.connect(function (ok, msg) {
        S.transferActive = false;
        setStatus((ok ? "Done — " : "Failed — ") + msg);
        toast((ok ? "Done — " : "Failed — ") + msg, ok);
        if (ok) loadArchive();
        if (DEST === "firmware" || DEST === "archive") render();
      });
    }
    if (B.archiveChanged && B.archiveChanged.connect) {
      B.archiveChanged.connect(function () {
        delete CACHE.archive;
        loadArchive();
      });
    }
    if (B.verifyDone && B.verifyDone.connect) {
      B.verifyDone.connect(function (ok, msg) {
        setStatus((ok ? "Verified — " : "Verify failed — ") + msg);
        toast((ok ? "Verified — " : "Verify failed — ") + msg, ok);
      });
    }
    if (B.targetDone && B.targetDone.connect) {
      B.targetDone.connect(function (payload) {
        var j = {}; try { j = JSON.parse(payload || "{}"); } catch (e) {}
        S.target = j;
        if (j.error) {
          setStatus("Samsung lookup failed — " + j.error);
          toast("Samsung lookup failed — " + j.error, false);
        } else {
          var s = j.safety || {};
          setStatus("Samsung: " + (j.version || "resolved") + (s.headline ? " · " + s.headline : ""));
        }
        if (DEST === "firmware") renderTarget();
      });
    }
    if (B.watchDone && B.watchDone.connect) {
      B.watchDone.connect(function (payload) {
        var j = {}; try { j = JSON.parse(payload || "{}"); } catch (e) {}
        var line = document.getElementById("watchStatus");
        if (j.version) {
          S.latest = j.version;
          var cur = (S.device.build || S.build || "").trim();
          if (cur && j.version !== cur) toast("New build available: " + j.version, true);
          if (line) line.textContent = "Latest published: " + j.version + (j.filename ? "  \u00b7  " + j.filename : "");
        } else if (j.error) {
          if (line) line.textContent = "Watcher unavailable: " + j.error;
        }
      });
    }
    if (B.egressChanged && B.egressChanged.connect) {
      B.egressChanged.connect(function (url) {
        S.egressActive = String(url || "");
        paintEgress();
      });
    }
    if (B.updateDone && B.updateDone.connect) {
      B.updateDone.connect(function (ok, msg) {
        toast((ok ? "Update \u2014 " : "Update failed \u2014 ") + msg, ok);
        setTimeout(checkUpdate, 800);
      });
    }
    // The desktop shell fetches these off the GUI thread and answers the first
    // call with a cached/pending value; the fresh answer arrives on the signal
    // (no launch freeze while adb or the update manifest is slow).
    if (B.latestDone && B.latestDone.connect) {
      B.latestDone.connect(function (payload) {
        try { CACHE.latest = JSON.parse(payload); } catch (e) {}
        scheduleReload();
      });
    }
    if (B.deviceDone && B.deviceDone.connect) {
      B.deviceDone.connect(function (payload) {
        try { CACHE.device = JSON.parse(payload); } catch (e) {}
        scheduleReload();
      });
    }
    if (B.partitionsDone && B.partitionsDone.connect) {
      B.partitionsDone.connect(function (payload) {
        try { CACHE.partitions = JSON.parse(payload); } catch (e) {}
        scheduleReload();
      });
    }
  }
  function wire() {
    view = document.getElementById("view");
    dock = document.getElementById("dock");
    tabs = document.getElementById("tabs");
    link = document.getElementById("link");
    linkText = document.getElementById("linkText");
    toastEl = document.getElementById("toast");
    if (link) {
      link.setAttribute("role", "button");
      link.setAttribute("tabindex", "0");
      link.title = "Open the Device page";
      link.style.cursor = "pointer";
      var openDevice = function () { go("more", "device"); };
      link.addEventListener("click", openDevice);
      link.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openDevice(); }
      });
    }

    document.getElementById("searchBtn").addEventListener("click", openPalette);
    document.getElementById("helpBtn").addEventListener("click", function () { document.getElementById("helpOverlay").hidden = false; });
    document.getElementById("helpClose").addEventListener("click", function () { document.getElementById("helpOverlay").hidden = true; });
    document.getElementById("paletteOverlay").addEventListener("click", function (e) { if (e.target === this) closePalette(); });
    document.getElementById("helpOverlay").addEventListener("click", function (e) { if (e.target === this) this.hidden = true; });
    var pinput = document.getElementById("paletteInput");
    pinput.addEventListener("input", function () { renderPalette(pinput.value); });
    pinput.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); movePalette(1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); movePalette(-1); }
      else if (e.key === "Enter") { e.preventDefault(); runPalette(); }
      else if (e.key === "Escape") closePalette();
    });
    document.addEventListener("keydown", function (e) {
      var tag = (document.activeElement && document.activeElement.tagName) || "";
      var typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openPalette(); return; }
      if (e.key === "Escape") { closeTop(); return; }
      if (typing) return;
      if (e.key === "?") { e.preventDefault(); document.getElementById("helpOverlay").hidden = false; return; }
      if (e.altKey && e.key === "ArrowLeft") { e.preventDefault(); back(); return; }
      if (/^[1-5]$/.test(e.key)) {
        var keys = Object.keys(DESTS), k = keys[parseInt(e.key, 10) - 1];
        if (k) { e.preventDefault(); go(k, defaultSub(k)); }
      }
    });
    // The Android back key arrives as this event (MainActivity forwards it):
    // close whatever is on top, otherwise walk the page history back.
    window.addEventListener("orbit-back", function () {
      if (!closeTop()) back();
    });
    var tClose = document.getElementById("otClose");
    if (tClose) {
      document.getElementById("otClose").addEventListener("click", closeTutorial);
      document.querySelector("[data-tut-close]").addEventListener("click", closeTutorial);
      document.getElementById("otSkip").addEventListener("click", closeTutorial);
      document.getElementById("otBack").addEventListener("click", function () { if (tutStep > 0) { tutStep--; renderTutorial(); } });
      document.getElementById("otNext").addEventListener("click", function () {
        if (tutStep < TUT.length - 1) { tutStep++; renderTutorial(); } else closeTutorial();
      });
    }
    window.addEventListener("resize", function () { requestAnimationFrame(positionPill); });
    window.addEventListener("unbolt-ready", function () {
      B = window.unbolt; wireEngineSignals(); refreshAll(); setTimeout(checkUpdate, 500);
      if (window.__unboltSplashDone) window.__unboltSplashDone();
    });
  }

 /* --------------------------------------------------------------------- boot */
  function start() {
    restoreAppearance();
    if (window.UnboltSuitePresets) window.UnboltSuitePresets.restore();
    try {
      var tg = JSON.parse(localStorage.getItem("orbit.target") || "null");
      if (tg) { S.model = tg.m || ""; S.csc = tg.c || ""; S.channel = tg.ch || ""; S.ident = tg.id || ""; }
    } catch (e) {}
    wire();
    wireEngineSignals();
    render();
    setTimeout(checkUpdate, 1200);
    // One toast per new version, from the bundled manifest notes.
    if (window.UnboltSuiteShell && window.UnboltSuiteShell.maybeWhatsNew)
      setTimeout(function () { window.UnboltSuiteShell.maybeWhatsNew("orbit", "/versions.json"); }, 2500);
    // First-run only: the tour opens once, then stays closed unless replayed
    //. The Android bridge pref is the durable copy: WebView
    // localStorage can be evicted, the SharedPreferences flag cannot.
    setTimeout(function () {
      try {
        var bridgeSeen = false;
        try { bridgeSeen = !!(B && typeof B.tutorialDone === "function" && B.tutorialDone()); } catch (e) {}
        if (!localStorage.getItem("orbit.tutorial") && !window.__orbitTutorialSeen && !bridgeSeen) openTutorial(0);
      } catch (e) {}
    }, 1400);
    try { if (localStorage.getItem("orbit.watch") === "1") setWatch(true); } catch (e) {}
    setTimeout(function () { if (window.__unboltSplashDone) window.__unboltSplashDone(); }, 1800);
 // Read the phone and archive after the first paint, never blocking the open.
    setTimeout(function () { loadDevice(); loadParts(); if (DEST === "home") render(); }, 300);
    setTimeout(function () { loadArchive(); if (DEST === "home" || DEST === "archive") render(); }, 800);
        window.__orbitReady = true;
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();

/* APK parity view (Ctrl+Shift+P): squeeze the page to a phone's 412 px so the
 * desktop layout can be eyeballed against the APK at the same width. */
(function () {
  var on = false;
  document.addEventListener("keydown", function (e) {
    if (!(e.ctrlKey || e.metaKey) || !e.shiftKey) return;
    if (e.key.toLowerCase() !== "p") return;
    e.preventDefault();
    on = !on;
    var main = document.querySelector("#view, main, .wrap");
    if (!main) return;
    if (on) {
      main.style.maxWidth = "412px"; main.style.margin = "0 auto";
      main.style.border = "1px solid rgba(255,255,255,.12)"; main.style.borderRadius = "24px";
      document.body.style.background = "#0a0a0a";
    } else {
      main.style.maxWidth = ""; main.style.margin = ""; main.style.border = "";
      main.style.borderRadius = ""; document.body.style.background = "";
    }
  });
})();
