/* Axion Social — comportamento global da interface */
(function () {
  "use strict";

  function csrfToken() {
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }
  window.axionCsrf = csrfToken;

  window.axionPost = async function (url, data) {
    const r = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken(), "X-Requested-With": "fetch" },
      body: JSON.stringify(data || {}),
      credentials: "same-origin",
    });
    let body = {};
    try { body = await r.json(); } catch (e) { /* sem corpo */ }
    if (!r.ok) throw new Error(body.error || body.detail || "Erro " + r.status);
    return body;
  };

  window.layout = function (userId) {
    const key = "axion-menu-v1:" + userId;
    const desktop = matchMedia("(min-width: 1024px)");
    let timer;
    function read() {
      try { return JSON.parse(localStorage.getItem(key)) || {}; }
      catch (_) { return {}; }
    }
    const prefs = read();
    const valid = n => Number.isInteger(n) && n >= 1 && n <= 86400;
    return {
      mobileOpen: false,
      collapsed: desktop.matches && (prefs.collapsed ?? localStorage.getItem("axion-sidebar") === "1"),
      menuSeconds: valid(prefs.seconds) ? prefs.seconds : 30,
      autoMenu: prefs.auto === true,
      init() {
        this.$watch("mobileOpen", () => this.armMenu());
        desktop.addEventListener("change", () => {
          this.mobileOpen = false;
          this.collapsed = desktop.matches && !!read().collapsed;
          this.armMenu();
        });
        window.addEventListener("storage", event => {
          if (event.key !== key) return;
          const updated = read();
          this.autoMenu = updated.auto === true;
          this.menuSeconds = valid(updated.seconds) ? updated.seconds : 30;
          this.armMenu();
        });
        this.armMenu();
      },
      armMenu() {
        clearTimeout(timer);
        if (!this.autoMenu || (desktop.matches ? this.collapsed : !this.mobileOpen)) return;
        timer = setTimeout(() => {
          if (desktop.matches) this.collapsed = true;
          else this.mobileOpen = false;
        }, this.menuSeconds * 1000);
      },
      toggleCollapse() {
        this.collapsed = !this.collapsed;
        localStorage.setItem(key, JSON.stringify({...read(), collapsed:this.collapsed}));
        this.armMenu();
        this.$nextTick(() => {
          const id = this.collapsed ? "menu-expand" : "menu-collapse";
          document.getElementById(id)?.focus({preventScroll:true});
        });
      },
      saveMenu(form) {
        const auto = form.elements.auto.checked;
        const seconds = auto ? Number(form.elements.seconds.value) : this.menuSeconds;
        if (!valid(seconds)) return;
        try {
          localStorage.setItem(key, JSON.stringify({...read(), auto, seconds}));
        } catch (_) {
          window.axionToast("Não foi possível salvar neste navegador.", "error");
          return;
        }
        this.autoMenu = auto;
        this.menuSeconds = seconds;
        this.armMenu();
        window.axionToast(auto ? "Menu automático ativado." : "Menu em modo manual.");
      },
      themeLabel() {
        return { light: "claro", dark: "escuro", system: "sistema" }[localStorage.getItem("axion-theme") || "system"];
      },
      cycleTheme() {
        const order = ["system", "light", "dark"];
        const cur = localStorage.getItem("axion-theme") || "system";
        const next = order[(order.indexOf(cur) + 1) % order.length];
        localStorage.setItem("axion-theme", next);
        const dark = next === "dark" || (next === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
        document.documentElement.classList.toggle("dark", dark);
        window.axionToast("Tema: " + this.themeLabel());
        document.dispatchEvent(new CustomEvent("axion:theme"));
      },
    };
  };

  window.axionToast = function (text, kind) {
    const wrap = document.createElement("div");
    wrap.className = "fixed right-4 top-4 z-[80] max-w-sm rounded-2xl border bg-white px-4 py-3 text-sm shadow-xl animate-slide-up dark:bg-slate-900 " +
      (kind === "error" ? "border-red-200 text-red-700" : "border-slate-200 dark:border-slate-700");
    wrap.textContent = text;
    document.body.appendChild(wrap);
    setTimeout(() => wrap.remove(), 3500);
  };

  document.addEventListener("alpine:init", () => {
    window.Alpine.store("confirm", {
      open: false, message: "", _resolve: null,
      ask(message) {
        this.message = message; this.open = true;
        return new Promise((res) => { this._resolve = res; });
      },
      accept() { this.open = false; this._resolve && this._resolve(true); },
      cancel() { this.open = false; this._resolve && this._resolve(false); },
    });
  });

  // Formulários com data-confirm pedem confirmação em modal próprio
  document.addEventListener("submit", async (ev) => {
    const form = ev.target;
    const msg = form.getAttribute("data-confirm") || (ev.submitter && ev.submitter.getAttribute("data-confirm"));
    if (!msg || form.dataset.confirmed === "1") {
      if (form.dataset.loading !== "off") {
        const btn = ev.submitter;
        if (btn && !btn.dataset.noLoading) {
          setTimeout(() => { btn.disabled = true; btn.classList.add("opacity-70"); }, 0);
        }
      }
      return;
    }
    ev.preventDefault();
    const ok = window.Alpine ? await window.Alpine.store("confirm").ask(msg) : window.confirm(msg);
    if (ok) {
      form.dataset.confirmed = "1";
      if (ev.submitter && ev.submitter.name) {
        const h = document.createElement("input");
        h.type = "hidden"; h.name = ev.submitter.name; h.value = ev.submitter.value;
        form.appendChild(h);
      }
      form.submit();
    }
  }, true);

  // Contadores de caracteres: <textarea data-counter="2200">
  function bindCounters(root) {
    root.querySelectorAll("[data-counter]").forEach((el) => {
      if (el.dataset.counterBound) return;
      el.dataset.counterBound = "1";
      const max = parseInt(el.dataset.counter, 10);
      const out = document.createElement("div");
      out.className = "mt-1 text-right text-xs text-slate-500";
      el.after(out);
      const upd = () => {
        const n = el.value.length;
        out.textContent = n.toLocaleString("pt-BR") + " / " + max.toLocaleString("pt-BR");
        out.classList.toggle("text-red-600", n > max);
      };
      el.addEventListener("input", upd); upd();
    });
  }

  function refreshIcons() { if (window.lucide) window.lucide.createIcons(); }

  document.addEventListener("DOMContentLoaded", () => { refreshIcons(); bindCounters(document); });
  document.addEventListener("htmx:afterSwap", (e) => { refreshIcons(); bindCounters(e.target); });
  window.axionIcons = refreshIcons;

  // Gráficos: trata métricas nulas (indisponíveis) sem inventar valores
  window.axionChart = function (id, type, labels, datasets, opts) {
    const el = document.getElementById(id);
    if (!el || !window.Chart) return null;
    const dark = document.documentElement.classList.contains("dark");
    const grid = dark ? "rgba(148,163,184,.12)" : "rgba(148,163,184,.25)";
    const text = dark ? "#94A3B8" : "#64748B";
    const palette = ["#7C3AED", "#2563EB", "#10B981", "#F59E0B", "#EC4899", "#0EA5E9"];
    datasets.forEach((d, i) => {
      const c = d.color || palette[i % palette.length];
      d.borderColor = d.borderColor || c;
      d.backgroundColor = d.backgroundColor || (type === "line" ? c + "22" : c + "CC");
      d.spanGaps = false; d.tension = 0.35; d.borderWidth = type === "line" ? 2.5 : 0;
      d.pointRadius = type === "line" ? 2 : undefined; d.borderRadius = type === "bar" ? 6 : undefined;
      d.fill = type === "line" && d.fill !== false;
    });
    const chart = new window.Chart(el, {
      type, data: { labels, datasets },
      options: Object.assign({
        responsive: true, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: datasets.length > 1 || type === "doughnut", labels: { color: text, boxWidth: 10, usePointStyle: true } },
          tooltip: { callbacks: { label: (ctx) => ctx.dataset.label + ": " + (ctx.raw === null ? "indisponível" : Number(ctx.raw).toLocaleString("pt-BR")) } },
        },
        scales: type === "doughnut" ? {} : {
          x: { grid: { display: false }, ticks: { color: text, maxRotation: 0, autoSkip: true } },
          y: { grid: { color: grid }, ticks: { color: text, precision: 0 }, beginAtZero: true },
        },
      }, opts || {}),
    });
    return chart;
  };
})();
