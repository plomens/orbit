/* SPDX-License-Identifier: GPL-3.0-or-later
 * Unbolt shared motion layer for the four desktop apps.
 * Measures the actual panel refresh rate with rAF, then keeps every effect
 * transform/opacity only and in milliseconds, so 60/90/120 Hz all feel right.
 * Reduced motion is a real static mode. Nothing here touches the phone. */
(function () {
  "use strict";
  var root = document.documentElement;
  var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  var css = [
    ':root{--frame-ms:16.67ms}',
    'html[data-motion="reduced"] *,html[data-motion="reduced"] *:before,html[data-motion="reduced"] *:after{',
    'animation:none !important;transition:none !important;scroll-behavior:auto !important}',
    'html[data-scroll="smooth"]{scroll-behavior:smooth}',
    '#view,#screen,.screen{overscroll-behavior:contain}',
    'html[data-motion="full"] #view button:active,html[data-motion="balanced"] #view button:active{',
    'transform:scale(.985);transition:transform 90ms cubic-bezier(.2,1.5,.4,1)}',
    'html[data-motion="full"] #view .card:active{transform:scale(.985);transition:transform 90ms cubic-bezier(.2,1.5,.4,1)}',
    'html[data-motion="full"] #view .card:hover{transform:translate3d(0,-2px,0);transition:transform 160ms cubic-bezier(.2,1.2,.4,1)}',
    'html[data-motion="full"] .motion-breathe{animation:motion-breathe 2400ms ease-in-out infinite}',
    '@keyframes motion-breathe{0%,100%{opacity:.55}50%{opacity:1}}'
  ].join('\n');

  function inject() {
    if (document.getElementById("unbolt-motion-css")) return;
    var s = document.createElement("style");
    s.id = "unbolt-motion-css"; s.textContent = css;
    (document.head || document.documentElement).appendChild(s);
  }

  function profile(hz) {
    if (reduced) return "reduced";
    try {
      if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return "reduced";
      var m = localStorage.getItem("polyqon.suite.motion");
      if (m === "reduced" || m === "balanced" || m === "full") {
        return m === "auto" ? (hz >= 90 ? "full" : "balanced") : m;
      }
    } catch (e) {}
    return hz >= 90 ? "full" : "balanced";
  }

  function measure() {
    var times = [], last = 0, n = 0;
    function step(t) {
      if (last) times.push(t - last);
      last = t; n++;
      if (n < 42) { requestAnimationFrame(step); return; }
      times.sort(function (a, b) { return a - b; });
      var med = times.length ? times[Math.floor(times.length / 2)] : 16.67;
      if (!isFinite(med) || med <= 0) med = 16.67;
      var hz = Math.max(30, Math.min(240, Math.round(1000 / med)));
      var frameMs = +(1000 / hz).toFixed(2);
      root.style.setProperty("--frame-ms", frameMs + "ms");
      root.setAttribute("data-refresh", String(hz));
      root.setAttribute("data-motion", profile(hz));
      root.setAttribute("data-scroll", reduced ? "off" : "smooth");
      window.UnboltMotion = { hz: hz, frameMs: frameMs, profile: profile(hz), reduced: reduced };
    }
    requestAnimationFrame(step);
  }

  function init() {
    inject(); measure();
    if (window.matchMedia) {
      var mq = window.matchMedia("(prefers-reduced-motion: reduce)");
      var change = function () {
        reduced = mq.matches;
        root.setAttribute("data-motion", profile(window.UnboltMotion ? window.UnboltMotion.hz : 60));
        root.setAttribute("data-scroll", reduced ? "off" : "smooth");
      };
      if (mq.addEventListener) mq.addEventListener("change", change);
      else if (mq.addListener) mq.addListener(change);
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
