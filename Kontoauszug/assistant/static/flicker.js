// chipTAN optical (HHD 1.4) flicker code: 5 bars, bar 1 = clock, bars 2-5 = data bits.
// Frames come from fints.hhd.flicker.code_to_bitstream via data-frames.
// Never starts by itself: blinking light can harm people, so the user starts and stops it.
(function () {
  var canvas = document.getElementById("flicker");
  if (!canvas || !canvas.getContext) return;
  var frames = (canvas.getAttribute("data-frames") || "").split(",").filter(Boolean);
  if (!frames.length) return;
  var ctx = canvas.getContext("2d");
  var interval = 50;            // ms per half clock period (~10 Hz clock), common default
  var width = 320, i = 0, timer = null;
  var toggle = document.querySelector("[data-flicker=toggle]");

  function draw() {
    var h = Math.round(width * 0.44), mark = 14, barW = width / 5;
    canvas.width = width; canvas.height = h;
    ctx.fillStyle = "#000"; ctx.fillRect(0, 0, width, h);
    ctx.fillStyle = "#fff";  // alignment arrows above the outer bars
    [barW / 2, width - barW / 2].forEach(function (x) {
      ctx.beginPath(); ctx.moveTo(x - 9, 0); ctx.lineTo(x + 9, 0); ctx.lineTo(x, mark); ctx.fill();
    });
    var f = frames[i];
    for (var b = 0; b < 5; b++) {
      ctx.fillStyle = f.charAt(b) === "1" ? "#fff" : "#000";
      ctx.fillRect(b * barW + barW * 0.1, mark + 6, barW * 0.8, h - mark - 6);
    }
  }
  function tick() { i = (i + 1) % frames.length; draw(); }
  function run() { clearInterval(timer); timer = setInterval(tick, interval); }
  function stop() { clearInterval(timer); timer = null; i = 0; draw(); }
  var actions = {
    toggle: function () {
      if (timer) { stop(); toggle.textContent = "Blinken starten"; }
      else { run(); toggle.textContent = "Blinken anhalten"; }
    },
    slower: function () { interval = Math.min(200, interval + 10); if (timer) run(); },
    faster: function () { interval = Math.max(20, interval - 10); if (timer) run(); },
    smaller: function () { width = Math.max(200, width - 40); draw(); },
    bigger: function () { width = Math.min(640, width + 40); draw(); }
  };
  document.querySelectorAll("[data-flicker]").forEach(function (btn) {
    btn.addEventListener("click", actions[btn.getAttribute("data-flicker")]);
  });
  document.querySelector("section.flicker").hidden = false;
  draw();
})();
