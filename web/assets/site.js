// Landing-page behaviour: demos, counters, tabs, copy buttons. No tracking, no network
// calls except the page's own scan.json.
(() => {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));

  // Count a number up once, when it first shows.
  function countUp(el) {
    const end = parseFloat(el.dataset.count);
    const dec = parseInt(el.dataset.decimals || "0", 10);
    if (still) { el.textContent = end.toFixed(dec); return; }
    const t0 = performance.now(), dur = 1300;
    const step = (t) => {
      const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      el.textContent = (end * e).toFixed(dec);
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
  const seen = new IntersectionObserver((entries) => {
    for (const en of entries) {
      if (!en.isIntersecting) continue;
      const el = en.target;
      if (el.dataset.count) countUp(el);
      if (el.matches("[data-bars]")) el.querySelectorAll(".bar").forEach((b, i) => setTimeout(() => b.classList.add("on"), i * 140));
      seen.unobserve(el);
    }
  }, { threshold: 0.35 });
  document.querySelectorAll("[data-count], [data-bars]").forEach((el) => seen.observe(el));

  // Copy the install command.
  document.querySelectorAll("[data-copy]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(btn.dataset.copy); } catch { return; }
      const note = btn.querySelector(".copy-note");
      if (note) { note.classList.remove("sr-only"); note.classList.add("text-teal"); setTimeout(() => { note.classList.add("sr-only"); }, 1600); }
    });
  });

  // Tabs: change on click or arrow keys only, never on a timer.
  document.querySelectorAll('[role="tablist"]').forEach((list) => {
    const tabs = [...list.querySelectorAll('[role="tab"]')];
    const show = (tab) => {
      for (const t of tabs) {
        const on = t === tab;
        t.setAttribute("aria-selected", String(on));
        t.tabIndex = on ? 0 : -1;
        t.classList.toggle("bg-panel2", on); t.classList.toggle("text-teal", on);
        document.getElementById(t.getAttribute("aria-controls")).classList.toggle("hidden", !on);
      }
    };
    tabs.forEach((t, i) => {
      t.addEventListener("click", () => show(t));
      t.addEventListener("keydown", (e) => {
        const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
        if (d) { const n = tabs[(i + d + tabs.length) % tabs.length]; show(n); n.focus(); }
      });
    });
    show(tabs[0]);
  });

  // gleanly hero: the page is swept and its Markdown appears block by block.
  const md = document.getElementById("md");
  if (md) {
    const lines = [...md.querySelectorAll(".md-line")];
    const verdict = document.getElementById("verdict");
    const path = document.getElementById("path");
    const sweep = document.getElementById("sweep");
    let run = 0;
    const play = async () => {
      const id = ++run;
      lines.forEach((l) => l.classList.remove("on"));
      verdict.classList.remove("on"); path.textContent = "";
      if (still) { lines.forEach((l) => l.classList.add("on")); verdict.classList.add("on"); return; }
      if (sweep) {
        sweep.animate([{ top: "-4rem" }, { top: "100%" }], { duration: 2600, easing: "ease-in-out", fill: "forwards" });
      }
      await wait(500);
      for (const l of lines) {
        if (id !== run) return;
        l.classList.add("on");
        path.textContent = "from " + l.dataset.path;
        await wait(380);
      }
      await wait(250);
      if (id !== run) return;
      verdict.classList.add("on");
      path.textContent = "9 blocks, each with its DOM path and character span";
    };
    document.getElementById("replay")?.addEventListener("click", play);
    play();
  }

  // glyphly hero: a scan line passes down the page; boxes and text appear as it reads.
  const scan = document.getElementById("scan");
  if (scan) {
    const out = document.getElementById("ocr-out");
    const conf = document.getElementById("ocr-conf");
    const line = scan.querySelector(".scanline");
    fetch(scan.dataset.src).then((r) => r.json()).then((data) => {
      const boxes = data.lines.map((ln) => ln.words.map((w) => {
        const b = document.createElement("span");
        b.className = "box";
        const [x0, y0, x1, y1] = w.b;
        Object.assign(b.style, { left: (x0 / data.w) * 100 + "%", top: (y0 / data.h) * 100 + "%", width: ((x1 - x0) / data.w) * 100 + "%", height: ((y1 - y0) / data.h) * 100 + "%" });
        scan.appendChild(b);
        return b;
      }));
      const rows = data.lines.map((ln) => {
        const p = document.createElement("p");
        p.className = "md-line";
        p.textContent = ln.text;
        out.appendChild(p);
        return p;
      });
      let run = 0;
      const play = async () => {
        const id = ++run;
        boxes.flat().forEach((b) => b.classList.remove("on"));
        rows.forEach((r) => r.classList.remove("on"));
        conf.textContent = "";
        if (still) { boxes.flat().forEach((b) => b.classList.add("on")); rows.forEach((r) => r.classList.add("on")); conf.textContent = data.confidence.toFixed(5); return; }
        const dur = 4200;
        line.animate([{ top: "0%", opacity: 1 }, { top: "100%", opacity: 1 }, { top: "100%", opacity: 0 }], { duration: dur + 300, easing: "linear", fill: "forwards" });
        const t0 = performance.now();
        const order = data.lines.map((ln, i) => ({ i, at: (ln.box[3] / data.h) * dur }));
        for (const { i, at } of order) {
          await wait(Math.max(0, at - (performance.now() - t0)));
          if (id !== run) return;
          boxes[i].forEach((b, k) => setTimeout(() => b.classList.add("on"), k * 18));
          rows[i].classList.add("on");
        }
        await wait(350);
        if (id === run) conf.textContent = data.confidence.toFixed(5);
      };
      document.getElementById("replay")?.addEventListener("click", play);
      play();
    });
  }
})();
