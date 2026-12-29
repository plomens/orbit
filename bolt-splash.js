/* SPDX-License-Identifier: GPL-3.0-or-later
 * Copyright 2026, Unbolt Inc.
 * PolyQon — original code, no third-party sources.
 *
 * The splash timeline itself lives in bolt-splash.css (pure CSS, so a script
 * error can never leave it stuck or skip it). This file only cleans up: it
 * removes the overlay once the CSS animation finishes, and lets a tap skip.
 */
(function () {
  "use strict";
  function wire() {
    var el = document.getElementById("unbolt-bolt-splash");
    if (!el) return;
    var gone = false;
    function remove() {
      if (gone) return;
      gone = true;
      try { if (el.parentNode) el.parentNode.removeChild(el); } catch (e) {}
    }
    try {
      el.addEventListener("animationend", function (e) {
        if (e && e.animationName === "pqp-out") remove();
      });
      el.addEventListener("click", remove);
      el.addEventListener("touchstart", remove, { passive: true });
      setTimeout(remove, 3200);
    } catch (e) {
      remove();
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire);
  else wire();
})();
