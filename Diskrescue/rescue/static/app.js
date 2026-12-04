// SPDX-License-Identifier: Apache-2.0
// Live progress: poll /status while a rescue runs; reload when it ends.
(function () {
  "use strict";
  const job = document.getElementById("job");
  if (!job || job.dataset.active !== "1") return;
  const gb = (n) =>
    n >= 1e10 ? Math.round(n / 1e9).toLocaleString("de-DE") + " GB"
      : n >= 1e9 ? (n / 1e9).toFixed(1) + " GB" : Math.round(n / 1e6) + " MB";
  async function tick() {
    try {
      const s = await (await fetch("status", { cache: "no-store" })).json();
      if (!s.active) return location.reload();
      document.getElementById("phase").textContent = s.text;
      const p = s.progress;
      if (p && document.getElementById("bar")) {
        document.getElementById("bar").style.width = p.percent + "%";
        document.getElementById("rescued").textContent =
          gb(p.rescued) + " von " + gb(p.size) + " (" + p.percent + " %)";
        document.getElementById("bad").textContent = gb(p.bad);
      }
    } catch (e) {
      /* box busy or restarting: try again next tick */
    }
    setTimeout(tick, 3000);
  }
  setTimeout(tick, 3000);
})();
