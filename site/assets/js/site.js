/* shrk.online: OS-aware download button, tabs, copy buttons, pixel waves.
   Vanilla JS, no dependencies; everything degrades to plain links without it. */
(function () {
  "use strict";

  var REL = "https://github.com/w7llywonka/shrk/releases/latest/download/";
  var OS = {
    linux: {
      label: "Download for Linux",
      href: REL + "shrk-linux-x86_64.tar.gz",
      note: "Standalone x86_64 build (.tar.gz). Or install with the one-liner below.",
      prompt: "$",
      cmd: "curl -fsSL https://shrk.online/install.sh | bash",
      cmdLabel: "Linux one-liner.",
      tab: "tab-linux"
    },
    windows: {
      label: "Download for Windows",
      href: REL + "shrk-windows-x86_64.zip",
      note: "Standalone x86_64 build (.zip). Or install with the PowerShell one-liner below.",
      prompt: "PS>",
      cmd: "irm https://shrk.online/install.ps1 | iex",
      cmdLabel: "PowerShell one-liner.",
      tab: "tab-windows"
    },
    mac: {
      label: "Install on macOS",
      href: "#install",
      note: "On macOS, shrk installs with pipx (Python 3.10+).",
      prompt: "$",
      cmd: "pipx install git+https://github.com/w7llywonka/shrk",
      cmdLabel: "Install with pipx.",
      tab: "tab-pipx"
    }
  };

  function detectOS() {
    var ua = navigator.userAgent || "";
    var plat = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || "";
    var s = (plat + " " + ua).toLowerCase();
    if (/android|iphone|ipad|ipod|cros/.test(s)) return null; // phones/tablets: show all options
    if (/win/.test(s)) return "windows";
    if (/mac/.test(s)) return "mac";
    if (/linux|x11|bsd/.test(s)) return "linux";
    return null;
  }

  /* ---------------------------------------------------------------- tabs */
  function selectTab(tab, focus) {
    var list = tab.closest('[role="tablist"]');
    var tabs = list.querySelectorAll('[role="tab"]');
    for (var i = 0; i < tabs.length; i++) {
      var t = tabs[i];
      var on = t === tab;
      t.setAttribute("aria-selected", on ? "true" : "false");
      t.tabIndex = on ? 0 : -1;
      var panel = document.getElementById(t.getAttribute("aria-controls"));
      if (panel) panel.hidden = !on;
    }
    if (focus) tab.focus();
  }

  function initTabs(root) {
    var list = root.querySelector('[role="tablist"]');
    if (!list) return;
    var tabs = Array.prototype.slice.call(list.querySelectorAll('[role="tab"]'));
    tabs.forEach(function (tab, i) {
      tab.addEventListener("click", function () { selectTab(tab, false); });
      tab.addEventListener("keydown", function (e) {
        var next = null;
        if (e.key === "ArrowRight") next = tabs[(i + 1) % tabs.length];
        else if (e.key === "ArrowLeft") next = tabs[(i - 1 + tabs.length) % tabs.length];
        else if (e.key === "Home") next = tabs[0];
        else if (e.key === "End") next = tabs[tabs.length - 1];
        if (next) { e.preventDefault(); selectTab(next, true); }
      });
    });
  }

  Array.prototype.forEach.call(document.querySelectorAll("[data-tabs]"), initTabs);

  /* ---------------------------------------------------------------- OS detection */
  var os = detectOS();
  var info = os && OS[os];
  if (info) {
    var btn = document.getElementById("download-btn");
    document.getElementById("download-label").textContent = info.label;
    btn.setAttribute("href", info.href);
    document.getElementById("download-note").textContent = info.note;
    document.getElementById("hero-prompt").textContent = info.prompt;
    document.getElementById("hero-cmd-text").textContent = info.cmd;
    var lbl = document.getElementById("hero-cmd-label");
    lbl.firstChild.nodeValue = info.cmdLabel + " ";
    var tab = document.getElementById(info.tab);
    if (tab) selectTab(tab, false);
    if (info.href === "#install") {
      btn.addEventListener("click", function () { if (tab) selectTab(tab, false); });
    }
  }

  /* ---------------------------------------------------------------- copy buttons */
  var live = document.getElementById("live");

  function announce(msg) {
    if (!live) return;
    live.textContent = "";
    window.setTimeout(function () { live.textContent = msg; }, 30);
  }

  function fallbackCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-1000px";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    return ok;
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(function () { return true; }, function () { return fallbackCopy(text); });
    }
    return Promise.resolve(fallbackCopy(text));
  }

  Array.prototype.forEach.call(document.querySelectorAll(".copy-btn"), function (b) {
    var target = document.getElementById(b.getAttribute("data-copy-target"));
    if (!target) return;
    b.setAttribute("aria-label", "Copy command: " + target.textContent.replace(/\s+/g, " ").trim());
    var timer = null;
    b.addEventListener("click", function () {
      var text = target.textContent;
      copyText(text).then(function (ok) {
        if (ok) {
          b.textContent = "Copied";
          b.classList.add("copied");
          announce("Copied to clipboard: " + text.replace(/\s+/g, " ").trim());
        } else {
          // select the text so the user can copy it manually
          var range = document.createRange();
          range.selectNodeContents(target);
          var sel = window.getSelection();
          sel.removeAllRanges();
          sel.addRange(range);
          b.textContent = "Press Ctrl+C";
          announce("Couldn't copy automatically. The command is selected; press Control C to copy it.");
        }
        window.clearTimeout(timer);
        timer = window.setTimeout(function () {
          b.textContent = "Copy";
          b.classList.remove("copied");
        }, 2000);
      });
    });
  });

  // keep the hero copy-button label in sync with the detected command
  var heroBtn = document.querySelector('[data-copy-target="hero-cmd-text"]');
  if (heroBtn) heroBtn.setAttribute("aria-label", "Copy command: " + document.getElementById("hero-cmd-text").textContent);

  /* ---------------------------------------------------------------- pixel waves
     Same shape as the Waves widget in src/shrk/ui/widgets.py: two sines,
     quantised into eighth-block steps, coloured from deep water to the crest. */
  var DEEP = [0x1E, 0x47, 0x66];
  var CREST = [0xAE, 0xDA, 0xF0];
  var reduce = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };

  function mix(t) {
    return "rgb(" + [0, 1, 2].map(function (k) { return Math.round(DEEP[k] + (CREST[k] - DEEP[k]) * t); }).join(",") + ")";
  }

  function Waves(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.phase = 0;
    this.visible = true;
    this.last = 0;
    this.resize();
  }
  Waves.prototype.resize = function () {
    var dpr = Math.min(window.devicePixelRatio || 1, 2);
    var r = this.canvas.getBoundingClientRect();
    this.w = Math.max(1, Math.round(r.width));
    this.h = Math.max(1, Math.round(r.height));
    this.canvas.width = Math.round(this.w * dpr);
    this.canvas.height = Math.round(this.h * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.draw();
  };
  Waves.prototype.draw = function () {
    var ctx = this.ctx, w = this.w, h = this.h;
    var col = w < 600 ? 8 : 11;      // one "terminal cell" per column
    var rows = 3, levels = rows * 8;  // three rows of eighth-blocks
    var step = h / levels;
    ctx.clearRect(0, 0, w, h);
    for (var i = 0, x = 0; x < w; i++, x += col) {
      var v = (Math.sin(i / 7 + this.phase) + 0.5 * Math.sin(i / 3.1 - this.phase * 1.6) + 1.5) / 3;
      var level = Math.max(1, Math.round(v * levels));
      ctx.fillStyle = mix(Math.max(0, Math.min(1, v)));
      var bh = level * step;
      ctx.fillRect(x, h - bh, col - 1, bh);
    }
  };
  Waves.prototype.tick = function (now) {
    if (!this.last) this.last = now;
    var dt = Math.min(now - this.last, 100);
    this.last = now;
    this.phase += dt / 1000;  // same pace as the idle app: 0.1 per 100 ms
    this.draw();
  };

  var canvases = Array.prototype.map.call(document.querySelectorAll("canvas[data-waves]"), function (c) {
    if (!c.getContext) return null;
    var wv = new Waves(c);
    wv.phase = Math.random() * 6;
    wv.draw();
    return wv;
  }).filter(Boolean);

  if (canvases.length) {
    if ("IntersectionObserver" in window) {
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          canvases.forEach(function (wv) { if (wv.canvas === en.target) wv.visible = en.isIntersecting; });
        });
      });
      canvases.forEach(function (wv) { io.observe(wv.canvas); });
    }

    var raf = null;
    var loop = function (now) {
      canvases.forEach(function (wv) { if (wv.visible) wv.tick(now); else wv.last = 0; });
      raf = window.requestAnimationFrame(loop);
    };
    var start = function () { if (!raf && !reduce.matches && !document.hidden) raf = window.requestAnimationFrame(loop); };
    var stop = function () {
      if (raf) window.cancelAnimationFrame(raf);
      raf = null;
      canvases.forEach(function (wv) { wv.last = 0; });
    };

    document.addEventListener("visibilitychange", function () { if (document.hidden) stop(); else start(); });
    if (reduce.addEventListener) reduce.addEventListener("change", function () { if (reduce.matches) stop(); else start(); });

    var rt = null;
    window.addEventListener("resize", function () {
      window.clearTimeout(rt);
      rt = window.setTimeout(function () { canvases.forEach(function (wv) { wv.resize(); }); }, 120);
    });

    start();
  }
})();
