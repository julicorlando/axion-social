/* Editor de artes do Axion Social — estilo Canva (Fabric.js v6)
 *
 * Recursos: várias páginas (carrossel), modelos profissionais, elementos e ícones, molduras de foto,
 * efeitos de texto, filtros de imagem, guias inteligentes com encaixe, camadas, redimensionar arte,
 * atalhos de teclado, zoom, exportação de todas as páginas para a biblioteca e para uma publicação.
 */
(function () {
  "use strict";
  const F = window.fabric;
  const PROPS = ["axLocked", "axRole", "axName", "axFrame", "axFilters"];
  const SNAP = 10;

  // ------------------------------------------------------------------ helpers de construção
  const H = {
    bg(W, Hh, color) { return new F.Rect({ left: 0, top: 0, width: W, height: Hh, fill: color, selectable: false, evented: false, axRole: "bg", axName: "Fundo" }); },
    grad(c1, c2, W, Hh, angle) {
      const a = ((angle ?? 135) * Math.PI) / 180;
      const cx = W / 2, cy = Hh / 2, r = Math.max(W, Hh) / 2;
      return new F.Gradient({ type: "linear", gradientUnits: "pixels",
        coords: { x1: cx - Math.cos(a) * r, y1: cy - Math.sin(a) * r, x2: cx + Math.cos(a) * r, y2: cy + Math.sin(a) * r },
        colorStops: [{ offset: 0, color: c1 }, { offset: 1, color: c2 }] });
    },
    bgGrad(W, Hh, c1, c2) { const r = H.bg(W, Hh, c1); r.set("fill", H.grad(c1, c2, W, Hh)); return r; },
    text(t, left, top, width, size, fill, family, weight, align, extra) {
      return new F.Textbox(t, Object.assign({ left, top, width, fontSize: Math.round(size), fill, fontFamily: family || "Inter",
        fontWeight: weight || "normal", textAlign: align || "left", lineHeight: 1.12, splitByGrapheme: false }, extra || {}));
    },
    pill(label, left, top, W, bgc, fg, family, opts) {
      opts = opts || {};
      const fs = Math.round(opts.size || W * 0.036);
      const t = new F.Textbox(label, { fontSize: fs, fill: fg, fontFamily: family || "Poppins", fontWeight: "700", textAlign: "center", width: opts.width || W * 0.46 });
      const h = fs * 2.3;
      t.set({ top: (h - t.height) / 2, left: 0 });
      const r = new F.Rect({ width: t.width, height: h, rx: h / 2, ry: h / 2, fill: bgc, left: 0, top: 0 });
      return new F.Group([r, t], { left, top, axName: "Botão" });
    },
    frame(left, top, w, h, radius, color) {
      const r = new F.Rect({ left, top, width: w, height: h, rx: radius || 0, ry: radius || 0, fill: color || "rgba(148,163,184,.25)",
        stroke: "rgba(100,116,139,.6)", strokeWidth: 3, strokeDashArray: [14, 10], axFrame: true, axName: "Moldura de foto" });
      return r;
    },
    star(cx, cy, outer, inner, n) {
      const pts = [];
      for (let i = 0; i < n * 2; i++) {
        const r = i % 2 ? inner : outer, a = (Math.PI / n) * i - Math.PI / 2;
        pts.push({ x: cx + r * Math.cos(a), y: cy + r * Math.sin(a) });
      }
      return pts;
    },
    poly(n, r) { const p = []; for (let i = 0; i < n; i++) { const a = (2 * Math.PI * i) / n - Math.PI / 2; p.push({ x: r + r * Math.cos(a), y: r + r * Math.sin(a) }); } return p; },
  };

  // ------------------------------------------------------------------ modelos
  const T = {
    dica_foto: { name: "Dica com foto", cat: "Profissional", build(W, Hh, b) {
      const m = W * 0.056, ph = Hh * (Hh > W * 1.5 ? 0.33 : 0.42);
      return [
        H.bgGrad(W, Hh, b.dark, shade(b.dark, 0.25)),
        H.frame(m, Hh > W * 1.5 ? Hh * 0.12 : m, W - 2 * m, ph, W * 0.04),
        H.pill("SEGMENTO", m, (Hh > W * 1.5 ? Hh * 0.12 : m) + ph + W * 0.05, W, b.accent, b.dark, b.body, { size: W * 0.026, width: W * 0.26 }),
        H.text("Um título forte que prende a atenção", m, (Hh > W * 1.5 ? Hh * 0.12 : m) + ph + W * 0.14, W - 2 * m, W * 0.075, "#FFFFFF", b.heading, "800"),
        H.text("Texto de apoio curto, com o benefício principal para quem está lendo.", m, (Hh > W * 1.5 ? Hh * 0.12 : m) + ph + W * 0.34, W - 2 * m, W * 0.036, "rgba(255,255,255,.78)", b.body),
        H.pill("Saiba mais  →", m, Hh - (Hh > W * 1.5 ? Hh * 0.2 : W * 0.16), W, b.primary, "#FFFFFF", b.body),
      ];
    } },
    story_cta: { name: "Story com chamada", cat: "Profissional", build(W, Hh, b) {
      return [
        H.bgGrad(W, Hh, b.primary, b.secondary),
        new F.Circle({ left: W * 0.45, top: -W * 0.35, radius: W * 0.6, fill: "rgba(255,255,255,.08)", axName: "Decoração" }),
        H.text("NOVIDADE", W * 0.08, Hh * 0.16, W * 0.84, W * 0.04, b.accent, b.body, "800", "left", { charSpacing: 300 }),
        H.text("Uma frase que faz o cliente parar de rolar", W * 0.08, Hh * 0.21, W * 0.84, W * 0.1, "#FFFFFF", b.heading, "800"),
        H.frame(W * 0.08, Hh * 0.47, W * 0.84, Hh * 0.26, W * 0.05, "rgba(255,255,255,.15)"),
        H.pill("Toque no link da bio", W * 0.08, Hh * 0.78, W, "#FFFFFF", b.primary, b.body, { width: W * 0.84, size: W * 0.042 }),
      ];
    } },
    lista: { name: "Lista numerada", cat: "Profissional", build(W, Hh, b) {
      const items = ["Primeiro passo importante", "Segundo ponto de atenção", "Terceira dica prática"];
      const out = [H.bg(W, Hh, b.light),
        H.text("3 dicas para…", W * 0.08, Hh * 0.08, W * 0.84, W * 0.085, b.dark, b.heading, "800")];
      items.forEach((t, i) => {
        const y = Hh * 0.3 + i * Hh * 0.18;
        out.push(new F.Circle({ left: W * 0.08, top: y, radius: W * 0.05, fill: b.primary, axName: "Marcador" }));
        out.push(H.text(String(i + 1), W * 0.08, y + W * 0.018, W * 0.1, W * 0.05, "#FFFFFF", b.heading, "800", "center"));
        out.push(H.text(t, W * 0.22, y + W * 0.012, W * 0.7, W * 0.045, b.dark, b.body, "600"));
      });
      out.push(H.text("Salve para consultar depois", W * 0.08, Hh * 0.88, W * 0.84, W * 0.032, b.primary, b.body, "700"));
      return out;
    } },
    depoimento: { name: "Depoimento de cliente", cat: "Profissional", build(W, Hh, b) {
      return [
        H.bg(W, Hh, "#FFFFFF"),
        new F.Rect({ left: W * 0.06, top: W * 0.06, width: W * 0.88, height: Hh - W * 0.12, rx: W * 0.05, ry: W * 0.05, fill: b.light, axName: "Cartão" }),
        H.text("“", W * 0.12, Hh * 0.1, W * 0.3, W * 0.28, b.primary, "Playfair Display", "900"),
        H.text("O atendimento mudou a rotina da nossa equipe. Hoje tudo está organizado.", W * 0.12, Hh * 0.32, W * 0.76, W * 0.06, b.dark, "Playfair Display", "600"),
        new F.Circle({ left: W * 0.12, top: Hh * 0.72, radius: W * 0.06, fill: b.secondary, axName: "Avatar" }),
        H.text("Nome do cliente", W * 0.27, Hh * 0.725, W * 0.6, W * 0.038, b.dark, b.body, "700"),
        H.text("Cargo · Empresa", W * 0.27, Hh * 0.725 + W * 0.05, W * 0.6, W * 0.03, "#64748B", b.body),
      ];
    } },
    antes_depois: { name: "Antes e depois", cat: "Profissional", build(W, Hh, b) {
      const fw = W * 0.42, fh = Hh * 0.55;
      return [
        H.bg(W, Hh, b.dark),
        H.text("Antes e depois", W * 0.08, Hh * 0.07, W * 0.84, W * 0.08, "#FFFFFF", b.heading, "800", "center"),
        H.frame(W * 0.06, Hh * 0.22, fw, fh, W * 0.03), H.frame(W * 0.52, Hh * 0.22, fw, fh, W * 0.03),
        H.pill("ANTES", W * 0.1, Hh * 0.22 + fh + W * 0.04, W, "rgba(255,255,255,.15)", "#FFFFFF", b.body, { width: W * 0.34, size: W * 0.03 }),
        H.pill("DEPOIS", W * 0.56, Hh * 0.22 + fh + W * 0.04, W, b.accent, b.dark, b.body, { width: W * 0.34, size: W * 0.03 }),
      ];
    } },
    promo: { name: "Promoção", cat: "Vendas", build(W, Hh, b) {
      return [
        H.bg(W, Hh, b.dark),
        new F.Circle({ left: W * 0.55, top: -W * 0.2, radius: W * 0.45, fill: b.primary, opacity: 0.9, axName: "Decoração" }),
        new F.Circle({ left: -W * 0.25, top: Hh * 0.65, radius: W * 0.4, fill: b.secondary, opacity: 0.8, axName: "Decoração" }),
        H.text("OFERTA ESPECIAL", W * 0.08, Hh * 0.18, W * 0.84, W * 0.045, b.accent, b.body, "800", "left", { charSpacing: 200 }),
        H.text("Até 30% OFF", W * 0.08, Hh * 0.26, W * 0.84, W * 0.15, "#FFFFFF", "Anton", "400"),
        H.text("Descreva o produto ou serviço em promoção e a validade da oferta.", W * 0.08, Hh * 0.52, W * 0.7, W * 0.04, "#E2E8F0", b.body),
        H.pill("APROVEITE AGORA", W * 0.08, Hh * 0.72, W, b.accent, b.dark, b.body),
      ];
    } },
    servico: { name: "Divulgação de serviço", cat: "Vendas", build(W, Hh, b) {
      return [
        H.bg(W, Hh, b.light),
        H.frame(0, 0, W, Hh * 0.5, 0),
        H.text("NOSSO SERVIÇO", W * 0.08, Hh * 0.56, W * 0.84, W * 0.035, b.primary, b.body, "800", "left", { charSpacing: 200 }),
        H.text("Nome do serviço", W * 0.08, Hh * 0.61, W * 0.84, W * 0.09, b.dark, b.heading, "800"),
        H.text("• Benefício principal\n• Diferencial\n• Resultado para o cliente", W * 0.08, Hh * 0.72, W * 0.84, W * 0.04, "#334155", b.body),
        H.pill("Agende pelo link", W * 0.08, Hh * 0.88, W, b.primary, "#FFFFFF", b.body),
      ];
    } },
    frase: { name: "Frase / citação", cat: "Engajamento", build(W, Hh, b) {
      return [
        H.bgGrad(W, Hh, b.primary, b.secondary),
        H.text("“", W * 0.08, Hh * 0.12, W * 0.3, W * 0.3, "rgba(255,255,255,.35)", "Playfair Display", "900"),
        H.text("Escreva aqui uma frase inspiradora que represente a sua marca.", W * 0.1, Hh * 0.35, W * 0.8, W * 0.075, "#FFFFFF", "Playfair Display", "700", "center"),
        H.text("— Autor ou marca", W * 0.1, Hh * 0.72, W * 0.8, W * 0.04, "#E0E7FF", b.body, "normal", "center"),
      ];
    } },
    pergunta: { name: "Caixa de pergunta", cat: "Engajamento", build(W, Hh, b) {
      return [
        H.bgGrad(W, Hh, b.secondary, b.primary),
        new F.Rect({ left: W * 0.1, top: Hh * 0.3, width: W * 0.8, height: Hh * 0.3, rx: W * 0.05, ry: W * 0.05, fill: "#FFFFFF",
          shadow: new F.Shadow({ color: "rgba(0,0,0,.25)", blur: 40, offsetY: 16 }), axName: "Caixa" }),
        H.text("Qual é a sua maior dúvida sobre…?", W * 0.14, Hh * 0.34, W * 0.72, W * 0.06, b.dark, b.heading, "800", "center"),
        new F.Rect({ left: W * 0.16, top: Hh * 0.47, width: W * 0.68, height: Hh * 0.08, rx: W * 0.03, ry: W * 0.03, fill: "#F1F5F9", axName: "Campo" }),
        H.text("Responda aqui", W * 0.16, Hh * 0.495, W * 0.68, W * 0.035, "#94A3B8", b.body, "600", "center"),
      ];
    } },
    data: { name: "Data comemorativa", cat: "Engajamento", build(W, Hh, b) {
      return [
        H.bg(W, Hh, "#FFFFFF"),
        new F.Rect({ left: W * 0.06, top: W * 0.06, width: W * 0.88, height: Hh - W * 0.12, fill: "transparent", stroke: b.primary, strokeWidth: 10, rx: 40, ry: 40, axName: "Borda" }),
        H.text("12 de junho", W * 0.1, Hh * 0.2, W * 0.8, W * 0.05, b.secondary, b.body, "700", "center"),
        H.text("Feliz Dia!", W * 0.1, Hh * 0.3, W * 0.8, W * 0.16, b.primary, "Great Vibes", "400", "center"),
        H.text("Mensagem da sua marca para celebrar esta data especial.", W * 0.15, Hh * 0.56, W * 0.7, W * 0.045, b.dark, b.body, "normal", "center"),
      ];
    } },
    funcionalidade: { name: "Funcionalidade do app", cat: "Produto", build(W, Hh, b) {
      return [
        H.bg(W, Hh, b.dark),
        H.text("NOVIDADE NO APP", W * 0.08, Hh * 0.08, W * 0.84, W * 0.04, b.accent, b.body, "800", "left", { charSpacing: 200 }),
        H.text("Nome da funcionalidade", W * 0.08, Hh * 0.13, W * 0.84, W * 0.085, "#FFFFFF", b.heading, "800"),
        H.frame(W * 0.22, Hh * 0.34, W * 0.56, Hh * 0.58, W * 0.06, "#1E293B"),
      ];
    } },
    carrossel: { name: "Capa de carrossel", cat: "Produto", build(W, Hh, b) {
      return [
        H.bg(W, Hh, b.light),
        new F.Rect({ left: 0, top: 0, width: W * 0.04, height: Hh, fill: b.primary, axName: "Faixa" }),
        H.text("GUIA RÁPIDO", W * 0.1, Hh * 0.15, W * 0.8, W * 0.04, b.secondary, b.body, "800", "left", { charSpacing: 200 }),
        H.text("5 dicas para…", W * 0.1, Hh * 0.22, W * 0.8, W * 0.12, b.dark, b.heading, "900"),
        H.text("Arraste para o lado →", W * 0.1, Hh * 0.82, W * 0.8, W * 0.04, b.primary, b.body, "700"),
      ];
    } },
  };

  // ------------------------------------------------------------------ elementos
  const SHAPES = [
    { id: "rect", label: "Quadrado", icon: "square" }, { id: "rounded", label: "Arredondado", icon: "rectangle-horizontal" },
    { id: "circle", label: "Círculo", icon: "circle" }, { id: "triangle", label: "Triângulo", icon: "triangle" },
    { id: "star", label: "Estrela", icon: "star" }, { id: "hexagon", label: "Hexágono", icon: "hexagon" },
    { id: "line", label: "Linha", icon: "minus" }, { id: "arrow", label: "Seta", icon: "arrow-right" },
    { id: "heart", label: "Coração", icon: "heart" }, { id: "bubble", label: "Balão", icon: "message-square" },
    { id: "frame", label: "Moldura de foto", icon: "image" }, { id: "frame_circle", label: "Moldura redonda", icon: "circle-user" },
  ];
  const STICKERS = [
    { id: "cta", label: "Botão" }, { id: "badge_new", label: "Selo NOVO" }, { id: "badge_off", label: "Selo -30%" },
    { id: "tag", label: "Etiqueta" }, { id: "swipe", label: "Arraste →" }, { id: "link", label: "Link na bio" },
  ];
  const ICONS = ["Calendar", "CalendarCheck", "Clock", "AlarmClock", "Check", "CheckCircle", "Star", "Heart", "ThumbsUp",
    "Sparkles", "Zap", "Gift", "Tag", "Percent", "ShoppingBag", "ShoppingCart", "CreditCard", "Wallet", "TrendingUp",
    "ChartColumn", "Users", "User", "Smile", "MessageCircle", "Phone", "Mail", "MapPin", "Instagram", "Link", "Send",
    "Bell", "Megaphone", "Rocket", "Target", "Award", "Trophy", "Crown", "Lightbulb", "Bookmark", "Scissors", "Car",
    "Stethoscope", "Wrench", "Camera", "Image", "Play", "ArrowRight", "ArrowDown", "ChevronRight", "Plus", "Info",
    "ShieldCheck", "Leaf", "Coffee", "Home", "Briefcase", "Store", "Truck", "Timer", "Repeat"];
  const GRADIENTS = [["#7C3AED", "#2563EB"], ["#F97316", "#EC4899"], ["#06B6D4", "#3B82F6"], ["#10B981", "#065F46"],
    ["#F59E0B", "#EF4444"], ["#0F172A", "#334155"], ["#FDE68A", "#F472B6"], ["#A7F3D0", "#60A5FA"]];
  const TEXT_PRESETS = [
    { label: "Adicionar título", size: 0.09, weight: "800", heading: true },
    { label: "Adicionar subtítulo", size: 0.055, weight: "700", heading: true },
    { label: "Adicionar corpo de texto", size: 0.036, weight: "normal" },
    { label: "LEGENDA PEQUENA", size: 0.028, weight: "800", spacing: 250 },
  ];
  const COMBOS = [
    { label: "Moderno", h: ["Montserrat", "800"], b: ["Inter", "normal"] },
    { label: "Elegante", h: ["Playfair Display", "700"], b: ["Lora", "normal"] },
    { label: "Impacto", h: ["Anton", "400"], b: ["Poppins", "500"] },
    { label: "Minimalista", h: ["Outfit", "700"], b: ["DM Sans", "normal"] },
    { label: "Divertido", h: ["Pacifico", "400"], b: ["Nunito", "600"] },
    { label: "Manchete", h: ["Bebas Neue", "400"], b: ["Space Grotesk", "500"] },
  ];

  function shade(hex, amt) {
    try {
      const n = parseInt(hex.replace("#", ""), 16);
      let r = n >> 16, g = (n >> 8) & 255, b = n & 255;
      r = Math.round(r + (255 - r) * amt); g = Math.round(g + (255 - g) * amt); b = Math.round(b + (255 - b) * amt);
      return "#" + ((1 << 24) + (r << 16) + (g << 8) + b).toString(16).slice(1);
    } catch (e) { return hex; }
  }
  function iconSvg(name, color) {
    const node = window.lucide && window.lucide.icons && window.lucide.icons[name];
    if (!node) return null;
    const inner = node.map(([tag, attrs]) => "<" + tag + " " + Object.entries(attrs).map(([k, v]) => k + '="' + v + '"').join(" ") + "/>").join("");
    const attrs = 'fill="none" stroke="' + color + '" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"';
    return '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" ' + attrs + '><g ' + attrs + ">" + inner + "</g></svg>";
  }
  function csrf() {
    try { return JSON.parse(document.body.getAttribute("hx-headers"))["X-CSRFToken"]; } catch (e) { return ""; }
  }
  async function loadFont(family, weight) {
    if (!family || !document.fonts) return;
    try { await document.fonts.load((weight || "normal") + " 48px \"" + family + "\""); } catch (e) { /* fonte do sistema */ }
  }
  function isText(o) { return o && (o.type === "textbox" || o.type === "i-text" || o.type === "text"); }
  function isImage(o) { return o && o.type === "image"; }

  // ------------------------------------------------------------------ componente Alpine
  window.designer = function (W0, H0, saveUrl, exportUrl, formats) {
    let canvas = null, zoom = 1, history = [], future = [], restoring = false, clipboard = null, guides = [];
    let W = W0, Hh = H0;
    const brand = JSON.parse(document.getElementById("brand-data").textContent);
    const initial = JSON.parse(document.getElementById("canvas-data").textContent) || {};
    const fontGroups = JSON.parse(document.getElementById("fonts-data").textContent);
    formats = formats || JSON.parse(document.getElementById("formats-data").textContent);

    return {
      brand, fontGroups, formats: formats || {}, shapes: SHAPES, stickers: STICKERS, gradients: GRADIENTS, combos: COMBOS,
      textPresets: TEXT_PRESETS, iconNames: ICONS, iconQuery: "",
      panel: "modelos", sel: null, layers: [], canUndo: false, canRedo: false, saving: false, savedAt: null, dirty: false,
      isTemplate: false, library: [], libLoading: false, uploading: false, zoomPct: 100, showGrid: false,
      pages: [], thumbs: [], current: 0, exporting: false, name: document.getElementById("project-name").value,
      formatKey: document.getElementById("project-format").value, W: W0, H: H0,
      templateList: Object.entries(T).map(([id, t]) => ({ id, name: t.name, cat: t.cat })),
      previews: {},

      // ---------------------------------------------------------- ciclo de vida
      async init() {
        canvas = new F.Canvas(this.$refs.canvas, { width: W, height: Hh, backgroundColor: "#FFFFFF", preserveObjectStacking: true,
          selectionColor: "rgba(124,58,237,.08)", selectionBorderColor: "#7C3AED", selectionLineWidth: 1.5 });
        F.InteractiveFabricObject.ownDefaults.cornerColor = "#FFFFFF";
        F.InteractiveFabricObject.ownDefaults.cornerStrokeColor = "#7C3AED";
        F.InteractiveFabricObject.ownDefaults.borderColor = "#7C3AED";
        F.InteractiveFabricObject.ownDefaults.cornerStyle = "circle";
        F.InteractiveFabricObject.ownDefaults.transparentCorners = false;
        F.InteractiveFabricObject.ownDefaults.cornerSize = 12;
        F.InteractiveFabricObject.ownDefaults.padding = 4;
        this.pages = initial.pages ? initial.pages.slice() : [initial.objects ? initial : null];
        if (!this.pages.length) this.pages = [null];
        this.thumbs = this.pages.map(() => "");
        await this.loadPage(0);
        this.fit();
        window.addEventListener("resize", () => this.fit());
        ["object:added", "object:removed", "object:modified"].forEach((ev) => canvas.on(ev, () => this.snapshot()));
        ["selection:created", "selection:updated"].forEach((ev) => canvas.on(ev, () => this.refreshSel()));
        canvas.on("selection:cleared", () => { this.sel = null; });
        canvas.on("object:moving", (e) => this.snapMove(e.target));
        canvas.on("object:scaling", () => this.refreshSel(true));
        canvas.on("mouse:up", () => { guides = []; canvas.requestRenderAll(); });
        canvas.on("after:render", () => this.drawOverlay());
        canvas.on("mouse:dblclick", (e) => { if (e.target && e.target.axFrame) this.openPanel("fotos"); });
        document.addEventListener("keydown", (e) => this.onKey(e));
        window.addEventListener("beforeunload", (e) => { if (this.dirty) { e.preventDefault(); e.returnValue = ""; } });
        const stage = this.$refs.stage;
        stage.addEventListener("dragover", (e) => e.preventDefault());
        stage.addEventListener("drop", (e) => this.onDrop(e));
        stage.addEventListener("wheel", (e) => { if (e.ctrlKey || e.metaKey) { e.preventDefault(); this.setZoom(this.zoomPct + (e.deltaY < 0 ? 10 : -10)); } }, { passive: false });
        setInterval(() => { if (this.dirty) this.save(true); }, 45000);
        this.loadLibrary();
        this.$nextTick(axionIcons);
        setTimeout(() => this.buildPreviews(), 400);
      },
      async buildPreviews() {
        await Promise.all([loadFont(brand.heading, "800"), loadFont(brand.body, "normal"), loadFont("Playfair Display", "700"),
          loadFont("Anton", "400"), loadFont("Great Vibes", "400")]);
        const el = document.createElement("canvas");
        const sc = new F.StaticCanvas(el, { width: W, height: Hh, backgroundColor: "#FFFFFF", renderOnAddRemove: false });
        for (const [id, t] of Object.entries(T)) {
          sc.clear(); sc.backgroundColor = "#FFFFFF";
          t.build(W, Hh, brand).forEach((o) => sc.add(o));
          sc.renderAll();
          this.previews[id] = sc.toDataURL({ format: "jpeg", quality: 0.7, multiplier: 160 / W });
          await new Promise((r) => setTimeout(r, 0));
        }
        sc.dispose();
      },

      // ---------------------------------------------------------- páginas
      async loadPage(i) {
        restoring = true;
        canvas.clear();
        canvas.backgroundColor = "#FFFFFF";
        const data = this.pages[i];
        if (data && data.objects) {
          const fams = new Set();
          (data.objects || []).forEach((o) => { if (o.fontFamily) fams.add(o.fontFamily + "|" + (o.fontWeight || "normal")); });
          await Promise.all([...fams].map((f) => loadFont(...f.split("|"))));
          await canvas.loadFromJSON(data);
          canvas.getObjects().forEach((o) => this._prepare(o));
        } else {
          canvas.add(H.bg(W, Hh, "#FFFFFF"));
        }
        canvas.requestRenderAll();
        restoring = false;
        this.current = i;
        history = [JSON.stringify(this.serialize())]; future = []; this.canUndo = false; this.canRedo = false;
        this.sel = null; this.refreshLayers();
      },
      _prepare(o) {
        if (o.axRole === "bg") o.set({ selectable: false, evented: false });
        if (o.axLocked) this._applyLock(o, true);
        if (isText(o) && o.initDimensions) { o.initDimensions(); o.setCoords(); }
      },
      serialize() { return canvas.toObject(PROPS); },
      storeCurrent() { this.pages[this.current] = this.serialize(); this.thumbs[this.current] = this.thumb(); },
      thumb() {
        try { return canvas.toDataURL({ format: "jpeg", quality: 0.6, multiplier: (120 / W) / zoom }); } catch (e) { return ""; }
      },
      async goPage(i) { if (i === this.current) return; canvas.discardActiveObject(); this.storeCurrent(); await this.loadPage(i); this.fit(); },
      async addPage(duplicate) {
        this.storeCurrent();
        const copy = duplicate ? JSON.parse(JSON.stringify(this.pages[this.current])) : null;
        this.pages.splice(this.current + 1, 0, copy); this.thumbs.splice(this.current + 1, 0, this.thumbs[this.current] && duplicate ? this.thumbs[this.current] : "");
        await this.loadPage(this.current + 1); this.dirty = true;
      },
      async deletePage(i) {
        if (this.pages.length < 2) return axionToast("A arte precisa ter ao menos uma página.", "error");
        if (!(await Alpine.store("confirm").ask("Excluir a página " + (i + 1) + "?"))) return;
        this.storeCurrent();
        this.pages.splice(i, 1); this.thumbs.splice(i, 1);
        await this.loadPage(Math.min(i, this.pages.length - 1)); this.dirty = true;
      },
      async movePage(i, dir) {
        const j = i + dir; if (j < 0 || j >= this.pages.length) return;
        this.storeCurrent();
        [this.pages[i], this.pages[j]] = [this.pages[j], this.pages[i]];
        [this.thumbs[i], this.thumbs[j]] = [this.thumbs[j], this.thumbs[i]];
        this.current = j; this.dirty = true;
      },

      // ---------------------------------------------------------- zoom / guias
      fit() {
        const stage = this.$refs.stage;
        const maxW = stage.clientWidth - 48, maxH = Math.max(window.innerHeight - 300, 320);
        this.applyZoom(Math.max(Math.min(maxW / W, maxH / Hh, 1.2), 0.08));
      },
      setZoom(pct) { this.applyZoom(Math.min(Math.max(pct, 10), 300) / 100); },
      applyZoom(z) {
        zoom = z; this.zoomPct = Math.round(z * 100);
        canvas.setDimensions({ width: Math.round(W * zoom), height: Math.round(Hh * zoom) });
        canvas.setZoom(zoom); canvas.requestRenderAll();
      },
      snapMove(o) {
        guides = [];
        const r = o.getBoundingRect();
        const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
        const thr = SNAP / zoom;
        const xs = [[cx, W / 2, "c"], [r.left, 0, "l"], [r.left + r.width, W, "r"]];
        const ys = [[cy, Hh / 2, "c"], [r.top, 0, "t"], [r.top + r.height, Hh, "b"]];
        canvas.getObjects().forEach((t) => {
          if (t === o || t.axRole === "bg" || !t.visible || (o.type === "activeselection" && o.contains && o.contains(t))) return;
          const b = t.getBoundingRect();
          xs.push([cx, b.left + b.width / 2, "c"], [r.left, b.left, "l"], [r.left + r.width, b.left + b.width, "r"]);
          ys.push([cy, b.top + b.height / 2, "c"], [r.top, b.top, "t"], [r.top + r.height, b.top + b.height, "b"]);
        });
        const bx = xs.filter(([a, t]) => Math.abs(a - t) < thr).sort((p, q) => Math.abs(p[0] - p[1]) - Math.abs(q[0] - q[1]))[0];
        const by = ys.filter(([a, t]) => Math.abs(a - t) < thr).sort((p, q) => Math.abs(p[0] - p[1]) - Math.abs(q[0] - q[1]))[0];
        if (bx) { o.set("left", o.left + (bx[1] - bx[0])); guides.push({ x: bx[1] }); }
        if (by) { o.set("top", o.top + (by[1] - by[0])); guides.push({ y: by[1] }); }
        o.setCoords();
      },
      drawOverlay() {
        const ctx = canvas.getContext();
        ctx.save();
        if (this.showGrid) {
          ctx.strokeStyle = "rgba(124,58,237,.18)"; ctx.lineWidth = 1;
          for (let i = 1; i < 3; i++) {
            ctx.beginPath(); ctx.moveTo((W * i / 3) * zoom, 0); ctx.lineTo((W * i / 3) * zoom, Hh * zoom); ctx.stroke();
            ctx.beginPath(); ctx.moveTo(0, (Hh * i / 3) * zoom); ctx.lineTo(W * zoom, (Hh * i / 3) * zoom); ctx.stroke();
          }
          if (this.formatKey === "stories" || this.formatKey === "capa_reels") {
            ctx.fillStyle = "rgba(239,68,68,.08)";
            ctx.fillRect(0, 0, W * zoom, 250 * zoom * (Hh / 1920)); ctx.fillRect(0, (Hh - 340 * (Hh / 1920)) * zoom, W * zoom, 340 * zoom * (Hh / 1920));
          }
        }
        ctx.strokeStyle = "#EC4899"; ctx.lineWidth = 1; ctx.setLineDash([5, 4]);
        guides.forEach((g) => {
          ctx.beginPath();
          if (g.x !== undefined) { ctx.moveTo(g.x * zoom, 0); ctx.lineTo(g.x * zoom, Hh * zoom); }
          else { ctx.moveTo(0, g.y * zoom); ctx.lineTo(W * zoom, g.y * zoom); }
          ctx.stroke();
        });
        ctx.restore();
      },

      // ---------------------------------------------------------- histórico
      snapshot() {
        if (restoring) return;
        history.push(JSON.stringify(this.serialize()));
        if (history.length > 80) history.shift();
        future = []; this.canUndo = history.length > 1; this.canRedo = false; this.dirty = true;
        this.refreshLayers();
      },
      async restore(json) {
        restoring = true;
        await canvas.loadFromJSON(JSON.parse(json));
        canvas.getObjects().forEach((o) => this._prepare(o));
        canvas.requestRenderAll(); restoring = false; this.sel = null; this.refreshLayers();
      },
      async undo() { if (history.length < 2) return; future.push(history.pop()); await this.restore(history[history.length - 1]); this.canUndo = history.length > 1; this.canRedo = true; },
      async redo() { if (!future.length) return; const s = future.pop(); history.push(s); await this.restore(s); this.canUndo = true; this.canRedo = future.length > 0; },

      // ---------------------------------------------------------- painéis
      openPanel(p) { this.panel = this.panel === p ? p : p; if (p === "fotos") this.loadLibrary(); this.$nextTick(axionIcons); },
      palette() { return [...new Set([brand.primary, brand.secondary, brand.accent, brand.dark, brand.light, "#FFFFFF", "#000000", "#F43F5E", "#F59E0B", "#10B981", "#0EA5E9", "#64748B"])]; },
      allFonts() { return Object.values(fontGroups).flat(); },
      filteredIcons() { const q = this.iconQuery.trim().toLowerCase(); return q ? Object.keys(window.lucide.icons).filter((n) => n.toLowerCase().includes(q)).slice(0, 60) : ICONS; },
      iconPreview(name) { return iconSvg(name, "currentColor") || ""; },

      // ---------------------------------------------------------- adicionar
      add(obj, center) {
        if (center !== false && obj.left === undefined) obj.set({ left: W / 2, top: Hh / 2 });
        canvas.add(obj);
        if (center === "center") { obj.setPositionByOrigin(new F.Point(W / 2, Hh / 2), "center", "center"); obj.setCoords(); }
        canvas.setActiveObject(obj); canvas.requestRenderAll();
      },
      async addTextPreset(p) {
        const fam = p.heading ? brand.heading : brand.body;
        await loadFont(fam, p.weight);
        const t = H.text(p.label, W * 0.1, Hh * 0.4, W * 0.8, W * p.size, brand.dark, fam, p.weight, "left", p.spacing ? { charSpacing: p.spacing } : {});
        this.add(t, "center");
      },
      async addCombo(c) {
        await Promise.all([loadFont(c.h[0], c.h[1]), loadFont(c.b[0], c.b[1])]);
        const t1 = H.text("Título com personalidade", 0, 0, W * 0.8, W * 0.085, brand.dark, c.h[0], c.h[1], "center");
        const t2 = H.text("Um texto de apoio que combina com o título.", 0, t1.height + W * 0.03, W * 0.8, W * 0.036, "#475569", c.b[0], c.b[1], "center");
        const g = new F.Group([t1, t2], { axName: "Combinação " + c.label });
        this.add(g, "center");
      },
      addShape(kind) {
        const s = W * 0.3, c = { fill: brand.primary, axName: SHAPES.find((x) => x.id === kind).label };
        const map = {
          rect: () => new F.Rect({ ...c, width: s, height: s }),
          rounded: () => new F.Rect({ ...c, width: s * 1.4, height: s * 0.8, rx: s * 0.12, ry: s * 0.12 }),
          circle: () => new F.Circle({ ...c, radius: s / 2 }),
          triangle: () => new F.Triangle({ ...c, width: s, height: s * 0.87 }),
          star: () => new F.Polygon(H.star(s / 2, s / 2, s / 2, s / 4.6, 5), c),
          hexagon: () => new F.Polygon(H.poly(6, s / 2), c),
          line: () => new F.Line([0, 0, s * 1.6, 0], { stroke: brand.dark, strokeWidth: Math.max(4, W * 0.006), axName: "Linha" }),
          arrow: () => new F.Path("M 0 40 L 220 40 L 220 0 L 300 60 L 220 120 L 220 80 L 0 80 Z", { ...c, scaleX: s / 300, scaleY: s / 300 }),
          heart: () => new F.Path("M 150 270 C 150 270 0 180 0 90 C 0 35 45 0 90 0 C 120 0 140 18 150 40 C 160 18 180 0 210 0 C 255 0 300 35 300 90 C 300 180 150 270 150 270 Z", { ...c, scaleX: s / 300, scaleY: s / 300 }),
          bubble: () => new F.Path("M 30 0 H 270 A 30 30 0 0 1 300 30 V 170 A 30 30 0 0 1 270 200 H 110 L 50 250 L 60 200 H 30 A 30 30 0 0 1 0 170 V 30 A 30 30 0 0 1 30 0 Z", { ...c, scaleX: s / 300, scaleY: s / 300 }),
          frame: () => H.frame(0, 0, s * 1.5, s * 1.1, W * 0.03),
          frame_circle: () => { const f = new F.Circle({ radius: s / 1.6, fill: "rgba(148,163,184,.25)", stroke: "rgba(100,116,139,.6)", strokeWidth: 3, strokeDashArray: [14, 10], axFrame: true, axName: "Moldura redonda" }); return f; },
        };
        this.add(map[kind](), "center");
      },
      async addSticker(id) {
        await loadFont(brand.body, "700");
        const map = {
          cta: () => H.pill("Saiba mais  →", 0, 0, W, brand.primary, "#FFFFFF", brand.body),
          link: () => H.pill("🔗  Link na bio", 0, 0, W, "#FFFFFF", brand.dark, brand.body),
          swipe: () => H.pill("Arraste para o lado  →", 0, 0, W, brand.dark, "#FFFFFF", brand.body, { width: W * 0.56 }),
          tag: () => H.pill("NOVIDADE", 0, 0, W, brand.accent, brand.dark, brand.body, { size: W * 0.028, width: W * 0.28 }),
          badge_new: () => { const c = new F.Circle({ radius: W * 0.09, fill: brand.accent, left: 0, top: 0 });
            const t = H.text("NOVO", 0, W * 0.065, W * 0.18, W * 0.045, brand.dark, brand.heading, "900", "center");
            return new F.Group([c, t], { axName: "Selo" }); },
          badge_off: () => { const p = new F.Polygon(H.star(W * 0.1, W * 0.1, W * 0.1, W * 0.085, 16), { fill: "#EF4444" });
            const t = H.text("-30%", 0, W * 0.07, W * 0.2, W * 0.05, "#FFFFFF", brand.heading, "900", "center");
            return new F.Group([p, t], { axName: "Selo de desconto" }); },
        };
        this.add(map[id](), "center");
      },
      async addIcon(name, color) {
        const svg = iconSvg(name, color || brand.primary); if (!svg) return;
        const { objects, options } = await F.loadSVGFromString(svg);
        const g = F.util.groupSVGElements(objects.filter(Boolean), options);
        const s = (W * 0.16) / 24;
        g.set({ scaleX: s, scaleY: s, axName: "Ícone " + name });
        this.add(g, "center");
      },
      async addLogo() {
        if (!brand.logo) return;
        const img = await F.FabricImage.fromURL(brand.logo);
        const s = (W * 0.22) / img.width;
        img.set({ left: W - W * 0.28, top: W * 0.05, scaleX: s, scaleY: s, axName: "Logotipo" });
        this.add(img, false);
      },
      async loadLibrary(force) {
        if (this.library.length && !force) return;
        this.libLoading = true;
        try {
          const r = await fetch(window.AXION_LIBRARY_URL, { credentials: "same-origin" });
          this.library = (await r.json()).results || [];
        } catch (e) { this.library = []; }
        this.libLoading = false;
      },
      async useImage(url) {
        const o = canvas.getActiveObject();
        if (o && o.axFrame) return this.fillFrame(o, url);
        if (o && isImage(o) && this.sel && this.sel.replacing) return this.replaceImage(o, url);
        try {
          const img = await F.FabricImage.fromURL(url, { crossOrigin: "anonymous" });
          const s = Math.min((W * 0.7) / img.width, (Hh * 0.7) / img.height, 1);
          img.set({ scaleX: s, scaleY: s, axName: "Imagem" });
          this.add(img, "center");
        } catch (e) { axionToast("Não foi possível carregar a imagem.", "error"); }
      },
      async fillFrame(frame, url) {
        const img = await F.FabricImage.fromURL(url, { crossOrigin: "anonymous" });
        const r = frame.getBoundingRect();
        const s = Math.max(r.width / img.width, r.height / img.height);
        img.set({ scaleX: s, scaleY: s, left: r.left + r.width / 2, top: r.top + r.height / 2, originX: "center", originY: "center", axName: "Foto" });
        let clip;
        if (frame.type === "circle") clip = new F.Circle({ radius: (frame.radius * frame.scaleX), left: r.left + r.width / 2, top: r.top + r.height / 2, originX: "center", originY: "center", absolutePositioned: true });
        else clip = new F.Rect({ left: r.left, top: r.top, width: r.width, height: r.height, rx: (frame.rx || 0) * frame.scaleX, ry: (frame.ry || 0) * frame.scaleY, absolutePositioned: true });
        img.clipPath = clip;
        const idx = canvas.getObjects().indexOf(frame);
        canvas.remove(frame); canvas.insertAt(idx, img);
        canvas.setActiveObject(img); canvas.requestRenderAll(); this.snapshot();
        axionToast("Foto encaixada na moldura.");
      },
      async replaceImage(old, url) {
        const img = await F.FabricImage.fromURL(url, { crossOrigin: "anonymous" });
        const r = old.getBoundingRect();
        const s = Math.max(r.width / img.width, r.height / img.height);
        img.set({ scaleX: s, scaleY: s, left: r.left + r.width / 2, top: r.top + r.height / 2, originX: "center", originY: "center", clipPath: old.clipPath, angle: old.angle, axName: old.axName });
        const idx = canvas.getObjects().indexOf(old);
        canvas.remove(old); canvas.insertAt(idx, img); canvas.setActiveObject(img); canvas.requestRenderAll(); this.snapshot();
      },
      async upload(ev) {
        const files = [...(ev.target ? ev.target.files : ev)]; if (!files.length) return;
        this.uploading = true;
        const fd = new FormData(); files.forEach((f) => fd.append("files", f)); fd.append("category", "arte");
        try {
          const r = await fetch(window.AXION_UPLOAD_URL, { method: "POST", body: fd, credentials: "same-origin",
            headers: { "X-CSRFToken": csrf(), "X-Requested-With": "XMLHttpRequest", Accept: "application/json" } });
          const data = await r.json();
          (data.errors || []).forEach((e) => axionToast(e, "error"));
          if (data.created && data.created.length) {
            this.library = data.created.concat(this.library);
            await this.useImage(data.created[0].url);
          }
        } catch (e) { axionToast("Falha no envio da imagem.", "error"); }
        this.uploading = false;
        if (ev.target) ev.target.value = "";
      },
      onDrop(e) {
        e.preventDefault();
        const files = [...(e.dataTransfer.files || [])].filter((f) => f.type.startsWith("image/"));
        if (files.length) return this.upload(files);
        const url = e.dataTransfer.getData("text/axion-image");
        if (url) {
          const p = canvas.getScenePoint(e);
          const target = canvas.getObjects().slice().reverse().find((o) => o.axFrame && o.containsPoint(p));
          if (target) return this.fillFrame(target, url);
          this.useImage(url);
        }
      },
      dragImage(e, url) { e.dataTransfer.setData("text/axion-image", url); },

      // ---------------------------------------------------------- fundo
      currentBg() { return canvas.getObjects().find((o) => o.axRole === "bg"); },
      setBackground(fill) {
        let b = this.currentBg();
        if (!b) { b = H.bg(W, Hh, "#FFFFFF"); canvas.add(b); canvas.sendObjectToBack(b); }
        b.set("fill", Array.isArray(fill) ? H.grad(fill[0], fill[1], W, Hh) : fill);
        canvas.requestRenderAll(); this.snapshot();
      },
      async backgroundFromSelection() {
        const o = canvas.getActiveObject(); if (!isImage(o)) return;
        const s = Math.max(W / o.width, Hh / o.height);
        o.set({ scaleX: s, scaleY: s, left: W / 2, top: Hh / 2, originX: "center", originY: "center", angle: 0, clipPath: null });
        canvas.sendObjectToBack(o); const b = this.currentBg(); if (b) canvas.sendObjectToBack(b);
        canvas.bringObjectForward(o); o.setCoords(); canvas.requestRenderAll(); this.snapshot();
      },

      // ---------------------------------------------------------- modelos e marca
      async applyTemplate(id) {
        if (canvas.getObjects().filter((o) => o.axRole !== "bg").length > 0 &&
            !(await Alpine.store("confirm").ask("Aplicar o modelo substituirá esta página. Continuar?"))) return;
        await Promise.all([loadFont(brand.heading, "800"), loadFont(brand.body, "normal"), loadFont("Playfair Display", "700"),
          loadFont("Anton", "400"), loadFont("Great Vibes", "400")]);
        restoring = true;
        canvas.clear(); canvas.backgroundColor = "#FFFFFF";
        T[id].build(W, Hh, brand).forEach((o) => canvas.add(o));
        restoring = false;
        if (brand.logo) await this.addLogo();
        canvas.discardActiveObject(); canvas.requestRenderAll(); this.snapshot();
        axionToast("Modelo aplicado. Dê dois cliques nas molduras para inserir fotos.");
      },
      async applyBrandFonts() {
        await Promise.all([loadFont(brand.heading, "800"), loadFont(brand.body, "normal")]);
        canvas.getObjects().forEach((o) => {
          if (!isText(o)) return;
          const heading = o.fontSize >= W * 0.05 || +o.fontWeight >= 700 || o.fontWeight === "bold";
          o.set("fontFamily", heading ? brand.heading : brand.body); o.initDimensions(); o.setCoords();
        });
        canvas.requestRenderAll(); this.snapshot();
      },

      // ---------------------------------------------------------- seleção e propriedades
      active() { return canvas.getActiveObject(); },
      refreshSel(light) {
        const o = this.active(); if (!o) { this.sel = null; return; }
        const r = o.getBoundingRect();
        const fill = typeof o.fill === "string" ? o.fill : (o.fill && o.fill.colorStops ? o.fill.colorStops[0].color : (o.stroke || "#000000"));
        const base = { type: o.type, isText: isText(o), isImage: isImage(o), isFrame: !!o.axFrame, isGroup: o.type === "group",
          isMulti: o.type === "activeselection", isShape: !isText(o) && !isImage(o) && o.type !== "group" && o.type !== "activeselection",
          x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height), angle: Math.round(o.angle || 0),
          fill: /^#/.test(fill) ? fill.slice(0, 7) : "#000000", opacity: o.opacity ?? 1, locked: !!o.axLocked,
          stroke: o.stroke && /^#/.test(o.stroke) ? o.stroke : "#000000", strokeWidth: o.strokeWidth || 0, radius: o.rx || 0,
          shadow: !!o.shadow, replacing: this.sel && this.sel.replacing };
        if (light && this.sel) { Object.assign(this.sel, { x: base.x, y: base.y, w: base.w, h: base.h }); return; }
        if (base.isText) Object.assign(base, { fontFamily: o.fontFamily, fontSize: Math.round(o.fontSize), textAlign: o.textAlign,
          bold: o.fontWeight === "bold" || +o.fontWeight >= 600, italic: o.fontStyle === "italic", underline: !!o.underline,
          lineHeight: o.lineHeight || 1.12, charSpacing: o.charSpacing || 0, outline: !!(o.stroke && o.strokeWidth),
          highlight: o.textBackgroundColor || "", fontWeight: o.fontWeight });
        if (base.isImage) {
          const f = o.axFilters || {};
          Object.assign(base, { brightness: f.brightness || 0, contrast: f.contrast || 0, saturation: f.saturation || 0,
            blur: f.blur || 0, grayscale: !!f.grayscale, sepia: !!f.sepia, flipX: !!o.flipX });
        }
        this.sel = base;
        this.$nextTick(axionIcons);
      },
      modified(o) { canvas.requestRenderAll(); canvas.fire("object:modified", { target: o }); this.refreshSel(); },
      async setProp(k, v) {
        const o = this.active(); if (!o) return;
        const targets = o.type === "activeselection" ? o.getObjects() : [o];
        for (const t of targets) {
          if (k === "fontFamily") await loadFont(v, t.fontWeight);
          if (k === "fill" && t.type === "line") t.set("stroke", v);
          else if (k === "fill" && t.type === "group") t.getObjects().forEach((c) => { if (!isText(c)) c.set("fill", v); });
          else t.set(k, v);
          if (isText(t) && t.initDimensions) t.initDimensions();
          t.setCoords();
        }
        this.modified(o);
      },
      setFillGradient(g) { const o = this.active(); if (!o) return; const r = o.getBoundingRect();
        o.set("fill", H.grad(g[0], g[1], o.width || r.width, o.height || r.height)); this.modified(o); },
      async toggleBold() { const o = this.active(); if (!o) return; const w = this.sel.bold ? "normal" : "bold"; await loadFont(o.fontFamily, w); this.setProp("fontWeight", w); },
      toggleItalic() { this.setProp("fontStyle", this.sel.italic ? "normal" : "italic"); },
      toggleUnderline() { this.setProp("underline", !this.sel.underline); },
      changeCase(mode) { const o = this.active(); if (!isText(o)) return;
        const t = o.text; o.set("text", mode === "upper" ? t.toUpperCase() : mode === "lower" ? t.toLowerCase() : t.replace(/(^|[.!?]\s+)(\p{L})/gu, (m, a, b) => a + b.toUpperCase()));
        o.initDimensions(); this.modified(o); },
      bumpFont(d) { const o = this.active(); if (!isText(o)) return; this.setProp("fontSize", Math.max(6, Math.round(o.fontSize + d))); },
      toggleShadow() { const o = this.active(); if (!o) return;
        o.set("shadow", o.shadow ? null : new F.Shadow({ color: "rgba(0,0,0,.4)", blur: Math.max(12, W * 0.02), offsetX: 0, offsetY: Math.max(6, W * 0.008) }));
        this.modified(o); },
      toggleOutline() { const o = this.active(); if (!isText(o)) return;
        if (o.strokeWidth && o.stroke) o.set({ stroke: null, strokeWidth: 0 }); else o.set({ stroke: brand.dark, strokeWidth: Math.max(2, o.fontSize * 0.06), paintFirst: "stroke", strokeLineJoin: "round" });
        this.modified(o); },
      setHighlight(c) { this.setProp("textBackgroundColor", c || ""); },
      setStroke(k, v) { const o = this.active(); if (!o) return; o.set(k, v); if (k === "strokeWidth" && v && !o.stroke) o.set("stroke", brand.dark); this.modified(o); },
      setRadius(v) { const o = this.active(); if (!o) return;
        if (o.type === "rect") o.set({ rx: v, ry: v });
        else if (isImage(o)) {
          if (!v) o.clipPath = null;
          else o.clipPath = new F.Rect({ width: o.width, height: o.height, rx: v / o.scaleX, ry: v / o.scaleY, originX: "center", originY: "center" });
        }
        this.modified(o); },
      maskImage(kind) { const o = this.active(); if (!isImage(o)) return;
        if (kind === "circle") o.clipPath = new F.Circle({ radius: Math.min(o.width, o.height) / 2, originX: "center", originY: "center" });
        else if (kind === "rounded") o.clipPath = new F.Rect({ width: o.width, height: o.height, rx: Math.min(o.width, o.height) * 0.12, ry: Math.min(o.width, o.height) * 0.12, originX: "center", originY: "center" });
        else o.clipPath = null;
        this.modified(o); },
      setFilter(k, v) {
        const o = this.active(); if (!isImage(o)) return;
        const f = Object.assign({}, o.axFilters || {}, { [k]: v });
        o.axFilters = f;
        const list = [];
        if (f.brightness) list.push(new F.filters.Brightness({ brightness: f.brightness }));
        if (f.contrast) list.push(new F.filters.Contrast({ contrast: f.contrast }));
        if (f.saturation) list.push(new F.filters.Saturation({ saturation: f.saturation }));
        if (f.blur) list.push(new F.filters.Blur({ blur: f.blur }));
        if (f.grayscale) list.push(new F.filters.Grayscale());
        if (f.sepia) list.push(new F.filters.Sepia());
        o.filters = list; o.applyFilters(); this.modified(o);
      },
      resetFilters() { const o = this.active(); if (!isImage(o)) return; o.axFilters = {}; o.filters = []; o.applyFilters(); this.modified(o); },
      flip(axis) { const o = this.active(); if (!o) return; o.set(axis, !o[axis]); this.modified(o); },
      setGeom(k, v) {
        const o = this.active(); if (!o || isNaN(v)) return;
        const r = o.getBoundingRect();
        if (k === "x") o.set("left", o.left + (v - r.left));
        if (k === "y") o.set("top", o.top + (v - r.top));
        if (k === "w" && v > 0) o.scaleX = o.scaleX * (v / r.width);
        if (k === "h" && v > 0) o.scaleY = o.scaleY * (v / r.height);
        if (k === "angle") o.rotate(v);
        o.setCoords(); this.modified(o);
      },
      layer(dir) {
        const o = this.active(); if (!o) return;
        ({ front: () => canvas.bringObjectToFront(o), back: () => { canvas.sendObjectToBack(o); const b = this.currentBg(); if (b && b !== o) canvas.sendObjectToBack(b); },
          up: () => canvas.bringObjectForward(o), down: () => { canvas.sendObjectBackwards(o); const b = this.currentBg(); if (b && b !== o) canvas.sendObjectToBack(b); } })[dir]();
        canvas.requestRenderAll(); this.snapshot();
      },
      align(pos) {
        const o = this.active(); if (!o) return;
        const r = o.getBoundingRect();
        const dx = { left: -r.left, hcenter: (W - r.width) / 2 - r.left, right: W - r.width - r.left }[pos] || 0;
        const dy = { top: -r.top, vcenter: (Hh - r.height) / 2 - r.top, bottom: Hh - r.height - r.top }[pos] || 0;
        o.set({ left: o.left + dx, top: o.top + dy }); o.setCoords(); canvas.requestRenderAll(); this.snapshot(); this.refreshSel();
      },
      group() {
        const o = this.active(); if (!o || o.type !== "activeselection") return;
        const objs = o.getObjects(); canvas.discardActiveObject();
        objs.forEach((x) => canvas.remove(x));
        const g = new F.Group(objs, { axName: "Grupo" }); canvas.add(g); canvas.setActiveObject(g); canvas.requestRenderAll();
      },
      ungroup() {
        const o = this.active(); if (!o || o.type !== "group") return;
        const objs = o.removeAll(); canvas.remove(o);
        objs.forEach((x) => canvas.add(x));
        canvas.setActiveObject(new F.ActiveSelection(objs, { canvas })); canvas.requestRenderAll();
      },
      _applyLock(o, lock) {
        o.set({ axLocked: lock, lockMovementX: lock, lockMovementY: lock, lockScalingX: lock, lockScalingY: lock, lockRotation: lock, hasControls: !lock });
      },
      toggleLock(o) { o = o || this.active(); if (!o) return; this._applyLock(o, !o.axLocked); canvas.requestRenderAll(); this.refreshSel(); this.snapshot(); },
      async duplicate() {
        const o = this.active(); if (!o) return;
        const c = await o.clone(PROPS); c.set({ left: o.left + W * 0.03, top: o.top + W * 0.03 });
        if (c.type === "activeselection") { c.canvas = canvas; c.forEachObject((x) => canvas.add(x)); c.setCoords(); canvas.setActiveObject(c); canvas.requestRenderAll(); }
        else this.add(c, false);
      },
      async copy() { const o = this.active(); if (o) clipboard = await o.clone(PROPS); },
      async paste() {
        if (!clipboard) return;
        const c = await clipboard.clone(PROPS);
        c.set({ left: c.left + W * 0.03, top: c.top + W * 0.03 }); clipboard.set({ left: c.left, top: c.top });
        if (c.type === "activeselection") { c.canvas = canvas; c.forEachObject((x) => canvas.add(x)); c.setCoords(); canvas.setActiveObject(c); canvas.requestRenderAll(); }
        else this.add(c, false);
      },
      remove() {
        const o = this.active(); if (!o || o.isEditing || o.axLocked) return;
        (o.type === "activeselection" ? o.getObjects() : [o]).forEach((x) => canvas.remove(x));
        canvas.discardActiveObject(); canvas.requestRenderAll(); this.sel = null;
      },
      nudge(dx, dy) { const o = this.active(); if (!o || o.axLocked) return; o.set({ left: o.left + dx, top: o.top + dy }); o.setCoords(); canvas.requestRenderAll(); this.refreshSel(true); },

      // ---------------------------------------------------------- camadas
      refreshLayers() {
        if (!canvas) return;
        this.layers = canvas.getObjects().map((o, i) => ({ i, name: o.axName || (isText(o) ? (o.text || "").slice(0, 28) : ({ image: "Imagem", rect: "Retângulo", circle: "Círculo", group: "Grupo", path: "Forma", polygon: "Forma", line: "Linha", triangle: "Triângulo" }[o.type] || o.type)),
          icon: isText(o) ? "type" : isImage(o) ? "image" : o.type === "group" ? "group" : o.axRole === "bg" ? "paint-bucket" : "shapes",
          visible: o.visible !== false, locked: !!o.axLocked, bg: o.axRole === "bg" })).reverse();
        this.$nextTick(axionIcons);
      },
      selectLayer(i) { const o = canvas.getObjects()[i]; if (!o || o.axRole === "bg") return; canvas.setActiveObject(o); canvas.requestRenderAll(); this.refreshSel(); },
      toggleVisible(i) { const o = canvas.getObjects()[i]; if (!o) return; o.visible = !o.visible; if (!o.visible) canvas.discardActiveObject(); canvas.requestRenderAll(); this.snapshot(); },
      lockLayer(i) { const o = canvas.getObjects()[i]; if (o) this.toggleLock(o); },
      moveLayer(i, dir) { const o = canvas.getObjects()[i]; if (!o || o.axRole === "bg") return; canvas.setActiveObject(o); this.layer(dir); },

      // ---------------------------------------------------------- teclado
      onKey(e) {
        const tag = (e.target.tagName || "").toUpperCase();
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
        const o = canvas.getActiveObject(); if (o && o.isEditing) return;
        const mod = e.ctrlKey || e.metaKey, k = e.key.toLowerCase();
        if (mod && k === "z") { e.preventDefault(); e.shiftKey ? this.redo() : this.undo(); }
        else if (mod && k === "y") { e.preventDefault(); this.redo(); }
        else if (mod && k === "s") { e.preventDefault(); this.save(); }
        else if (mod && k === "c") { this.copy(); }
        else if (mod && k === "v") { e.preventDefault(); this.paste(); }
        else if (mod && k === "d") { e.preventDefault(); this.duplicate(); }
        else if (mod && k === "g") { e.preventDefault(); e.shiftKey ? this.ungroup() : this.group(); }
        else if (mod && k === "a") { e.preventDefault(); const objs = canvas.getObjects().filter((x) => x.axRole !== "bg" && x.visible !== false);
          if (objs.length) { canvas.setActiveObject(new F.ActiveSelection(objs, { canvas })); canvas.requestRenderAll(); } }
        else if (k === "delete" || k === "backspace") { e.preventDefault(); this.remove(); }
        else if (k.startsWith("arrow") && o) { e.preventDefault(); const s = e.shiftKey ? 10 : 1;
          this.nudge(k === "arrowleft" ? -s : k === "arrowright" ? s : 0, k === "arrowup" ? -s : k === "arrowdown" ? s : 0); this.snapshot(); }
        else if (k === "escape") { canvas.discardActiveObject(); canvas.requestRenderAll(); }
      },

      // ---------------------------------------------------------- redimensionar
      async resize(key) {
        const f = this.formats[key]; if (!f || key === this.formatKey) return;
        if (!(await Alpine.store("confirm").ask("Redimensionar todas as páginas para " + f[0] + " (" + f[1] + "×" + f[2] + ")?"))) return;
        this.storeCurrent();
        const sx = f[1] / W, sy = f[2] / Hh, s = Math.min(sx, sy);
        this.pages = this.pages.map((p) => {
          if (!p || !p.objects) return p;
          const cp = JSON.parse(JSON.stringify(p));
          cp.objects.forEach((o) => {
            if (o.axRole === "bg") { o.width = f[1]; o.height = f[2]; o.left = 0; o.top = 0; o.scaleX = 1; o.scaleY = 1; return; }
            const ow = (o.width || 0) * (o.scaleX || 1), oh = (o.height || 0) * (o.scaleY || 1);
            const centered = o.originX === "center";
            const cx = ((o.left || 0) + (centered ? 0 : ow / 2)) * sx, cy = ((o.top || 0) + (o.originY === "center" ? 0 : oh / 2)) * sy;
            o.scaleX = (o.scaleX || 1) * s; o.scaleY = (o.scaleY || 1) * s;
            o.left = centered ? cx : cx - (ow * s) / 2;
            o.top = o.originY === "center" ? cy : cy - (oh * s) / 2;
            if (o.clipPath && o.clipPath.absolutePositioned) { o.clipPath = null; }
          });
          return cp;
        });
        W = f[1]; Hh = f[2]; this.W = W; this.H = Hh; this.formatKey = key;
        await this.loadPage(this.current); this.fit(); this.dirty = true;
        await this.save(true);
        axionToast("Arte redimensionada. Confira o posicionamento dos elementos.");
      },

      // ---------------------------------------------------------- salvar / exportar
      payload() {
        this.storeCurrent();
        return { canvas: { version: 2, pages: this.pages }, name: this.name, is_template: this.isTemplate, format: this.formatKey };
      },
      async coverThumb() {
        try {
          if (this.current === 0) { canvas.discardActiveObject(); canvas.requestRenderAll(); return canvas.toDataURL({ format: "jpeg", quality: 0.75, multiplier: (360 / W) / zoom }); }
          const sc = new F.StaticCanvas(document.createElement("canvas"), { width: W, height: Hh, backgroundColor: "#FFFFFF" });
          if (this.pages[0]) await sc.loadFromJSON(this.pages[0]);
          sc.renderAll();
          const url = sc.toDataURL({ format: "jpeg", quality: 0.75, multiplier: 360 / W });
          sc.dispose();
          return url;
        } catch (e) { return ""; }
      },
      async save(silent) {
        this.saving = true;
        try {
          const body = this.payload();
          const thumb = await this.coverThumb();
          if (thumb) body.thumbnail = thumb;
          await axionPost(saveUrl, body);
          this.dirty = false; this.savedAt = new Date();
          if (!silent) axionToast("Projeto salvo.");
        } catch (e) { if (!silent) axionToast(e.message, "error"); }
        this.saving = false;
      },
      async renderPage(i, fmt) {
        canvas.discardActiveObject();
        if (i === this.current) { canvas.requestRenderAll(); return canvas.toDataURL({ format: fmt, quality: 0.92, multiplier: 1 / zoom }); }
        const el = document.createElement("canvas");
        const sc = new F.StaticCanvas(el, { width: W, height: Hh, backgroundColor: "#FFFFFF" });
        if (this.pages[i]) await sc.loadFromJSON(this.pages[i]);
        sc.renderAll();
        const url = sc.toDataURL({ format: fmt, quality: 0.92 });
        sc.dispose();
        return url;
      },
      async download(fmt, all) {
        this.storeCurrent();
        const idx = all ? this.pages.map((_, i) => i) : [this.current];
        for (const i of idx) {
          const a = document.createElement("a");
          a.href = await this.renderPage(i, fmt);
          a.download = (this.name || "arte") + (idx.length > 1 ? "-" + (i + 1) : "") + (fmt === "png" ? ".png" : ".jpg");
          a.click();
          await new Promise((r) => setTimeout(r, 250));
        }
      },
      async exportToLibrary() {
        this.exporting = true;
        try {
          await this.save(true);
          const images = [];
          for (let i = 0; i < this.pages.length; i++) images.push(await this.renderPage(i, "jpeg"));
          const r = await axionPost(exportUrl, { images });
          axionToast(images.length > 1 ? images.length + " páginas salvas na biblioteca." : "Arte salva na biblioteca.");
          window.location = r.publish_url;
        } catch (e) { axionToast(e.message, "error"); }
        this.exporting = false;
      },
    };
  };
})();
