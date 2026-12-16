/* Editor de artes do Axion Social (Fabric.js v6) */
(function () {
  "use strict";
  const F = window.fabric;
  const CUSTOM_PROPS = ["axLocked", "axRole"];

  // Templates originais: funções que recebem (W, H, brand) e devolvem objetos Fabric.
  const T = {
    promocao: { name: "Promoção", build(W, H, b) {
      return [
        bg(W, H, b.dark),
        new F.Circle({ left: W * 0.55, top: -W * 0.2, radius: W * 0.45, fill: b.primary, opacity: 0.9 }),
        new F.Circle({ left: -W * 0.25, top: H * 0.65, radius: W * 0.4, fill: b.secondary, opacity: 0.8 }),
        text("OFERTA ESPECIAL", W * 0.08, H * 0.18, W * 0.84, W * 0.045, b.accent, b.body, "bold"),
        text("Até 30% OFF", W * 0.08, H * 0.26, W * 0.84, W * 0.13, "#FFFFFF", b.heading, "900"),
        text("Descreva aqui o produto ou serviço em promoção e a validade da oferta.", W * 0.08, H * 0.5, W * 0.7, W * 0.04, "#E2E8F0", b.body),
        pill("APROVEITE AGORA", W * 0.08, H * 0.7, W, b.accent, b.dark, b.body),
      ];
    } },
    servico: { name: "Divulgação de serviço", build(W, H, b) {
      return [
        bg(W, H, b.light),
        new F.Rect({ left: 0, top: 0, width: W, height: H * 0.55, fill: b.primary }),
        text("NOSSO SERVIÇO", W * 0.08, H * 0.1, W * 0.84, W * 0.04, "#FFFFFF", b.body, "bold"),
        text("Nome do serviço", W * 0.08, H * 0.17, W * 0.84, W * 0.1, "#FFFFFF", b.heading, "800"),
        text("• Benefício principal\n• Diferencial competitivo\n• Resultado para o cliente", W * 0.08, H * 0.62, W * 0.84, W * 0.045, b.dark, b.body),
        pill("Fale com a gente", W * 0.08, H * 0.85, W, b.secondary, "#FFFFFF", b.body),
      ];
    } },
    frase: { name: "Frase / citação", build(W, H, b) {
      return [
        bgGradient(W, H, b.primary, b.secondary),
        text("“", W * 0.08, H * 0.12, W * 0.3, W * 0.3, "rgba(255,255,255,.35)", b.heading, "900"),
        text("Escreva aqui uma frase inspiradora que represente a sua marca.", W * 0.1, H * 0.35, W * 0.8, W * 0.075, "#FFFFFF", b.heading, "700", "center"),
        text("— Autor ou marca", W * 0.1, H * 0.72, W * 0.8, W * 0.04, "#E0E7FF", b.body, "normal", "center"),
      ];
    } },
    data: { name: "Data comemorativa", build(W, H, b) {
      return [
        bg(W, H, "#FFFFFF"),
        new F.Rect({ left: W * 0.06, top: W * 0.06, width: W * 0.88, height: H - W * 0.12, fill: "transparent", stroke: b.primary, strokeWidth: 10, rx: 40, ry: 40 }),
        text("12 de junho", W * 0.1, H * 0.2, W * 0.8, W * 0.05, b.secondary, b.body, "bold", "center"),
        text("Feliz Dia!", W * 0.1, H * 0.3, W * 0.8, W * 0.14, b.primary, b.heading, "900", "center"),
        text("Mensagem da sua marca para celebrar esta data especial.", W * 0.15, H * 0.55, W * 0.7, W * 0.045, b.dark, b.body, "normal", "center"),
      ];
    } },
    funcionalidade: { name: "Apresentação de funcionalidade", build(W, H, b) {
      return [
        bg(W, H, b.dark),
        text("NOVIDADE NO APP", W * 0.08, H * 0.1, W * 0.84, W * 0.04, b.accent, b.body, "bold"),
        text("Nome da funcionalidade", W * 0.08, H * 0.16, W * 0.84, W * 0.085, "#FFFFFF", b.heading, "800"),
        new F.Rect({ left: W * 0.18, top: H * 0.38, width: W * 0.64, height: H * 0.5, fill: "#1E293B", rx: 36, ry: 36, stroke: b.primary, strokeWidth: 6 }),
        text("Insira aqui um print da tela", W * 0.22, H * 0.6, W * 0.56, W * 0.035, "#94A3B8", b.body, "normal", "center"),
      ];
    } },
    campanha: { name: "Campanha comercial", build(W, H, b) {
      return [
        bgGradient(W, H, b.dark, b.primary),
        text("CAMPANHA", W * 0.08, H * 0.12, W * 0.84, W * 0.045, b.accent, b.body, "bold"),
        text("Título forte da campanha", W * 0.08, H * 0.2, W * 0.84, W * 0.11, "#FFFFFF", b.heading, "900"),
        text("Chamada clara com o benefício principal para o seu público.", W * 0.08, H * 0.52, W * 0.75, W * 0.045, "#E2E8F0", b.body),
        pill("Saiba mais", W * 0.08, H * 0.75, W, "#FFFFFF", b.primary, b.body),
      ];
    } },
    carrossel: { name: "Carrossel educativo (capa)", build(W, H, b) {
      return [
        bg(W, H, b.light),
        new F.Rect({ left: 0, top: 0, width: W * 0.04, height: H, fill: b.primary }),
        text("GUIA RÁPIDO", W * 0.1, H * 0.15, W * 0.8, W * 0.04, b.secondary, b.body, "bold"),
        text("5 dicas para ...", W * 0.1, H * 0.22, W * 0.8, W * 0.12, b.dark, b.heading, "900"),
        text("Arraste para o lado →", W * 0.1, H * 0.82, W * 0.8, W * 0.04, b.primary, b.body, "bold"),
      ];
    } },
    planos: { name: "Divulgação de planos", build(W, H, b) {
      return [
        bg(W, H, "#FFFFFF"),
        text("Escolha seu plano", W * 0.08, H * 0.08, W * 0.84, W * 0.08, b.dark, b.heading, "800", "center"),
        new F.Rect({ left: W * 0.08, top: H * 0.25, width: W * 0.4, height: H * 0.55, fill: b.light, rx: 30, ry: 30, stroke: "#E2E8F0", strokeWidth: 3 }),
        new F.Rect({ left: W * 0.52, top: H * 0.22, width: W * 0.4, height: H * 0.61, fill: b.primary, rx: 30, ry: 30 }),
        text("Básico\nR$ 00", W * 0.1, H * 0.32, W * 0.36, W * 0.06, b.dark, b.heading, "800", "center"),
        text("Pro\nR$ 00", W * 0.54, H * 0.3, W * 0.36, W * 0.06, "#FFFFFF", b.heading, "800", "center"),
      ];
    } },
    novidades: { name: "Novidades", build(W, H, b) {
      return [
        bgGradient(W, H, b.secondary, b.primary),
        new F.Circle({ left: W * 0.7, top: H * 0.06, radius: W * 0.12, fill: b.accent }),
        text("NOVO!", W * 0.72, H * 0.06 + W * 0.08, W * 0.2, W * 0.05, b.dark, b.heading, "900", "center"),
        text("Tem novidade chegando", W * 0.08, H * 0.4, W * 0.84, W * 0.1, "#FFFFFF", b.heading, "900"),
        text("Conte em poucas palavras o que mudou e por que isso importa.", W * 0.08, H * 0.62, W * 0.8, W * 0.045, "#E0E7FF", b.body),
      ];
    } },
  };

  function bg(W, H, color) { return new F.Rect({ left: 0, top: 0, width: W, height: H, fill: color, selectable: false, evented: false, axRole: "bg" }); }
  function bgGradient(W, H, c1, c2) {
    const r = bg(W, H, c1);
    r.set("fill", new F.Gradient({ type: "linear", coords: { x1: 0, y1: 0, x2: W, y2: H }, colorStops: [{ offset: 0, color: c1 }, { offset: 1, color: c2 }] }));
    return r;
  }
  function text(t, left, top, width, size, fill, family, weight, align) {
    return new F.Textbox(t, { left, top, width, fontSize: Math.round(size), fill, fontFamily: family || "Inter", fontWeight: weight || "normal", textAlign: align || "left", lineHeight: 1.15 });
  }
  function pill(label, left, top, W, bgc, fg, family) {
    const t = new F.Textbox(label, { fontSize: Math.round(W * 0.04), fill: fg, fontFamily: family, fontWeight: "bold", width: W * 0.45, textAlign: "center", top: W * 0.028, left: 0 });
    const r = new F.Rect({ width: W * 0.45, height: W * 0.11, rx: W * 0.055, ry: W * 0.055, fill: bgc, left: 0, top: 0 });
    return new F.Group([r, t], { left, top });
  }

  window.designer = function (W, H, saveUrl, exportUrl) {
    let canvas = null, zoom = 1, history = [], future = [], restoring = false;
    const brand = JSON.parse(document.getElementById("brand-data").textContent);
    const initial = JSON.parse(document.getElementById("canvas-data").textContent);

    return {
      brand, sel: null, canUndo: false, canRedo: false, saving: false, isTemplate: false, libOpen: false, library: [],
      name: document.title.split(" · ")[0],
      templateList: Object.entries(T).map(([id, t]) => ({ id, name: t.name })),

      async init() {
        canvas = new F.Canvas(this.$refs.canvas, { width: W, height: H, backgroundColor: "#FFFFFF", preserveObjectStacking: true });
        this.fit();
        window.addEventListener("resize", () => this.fit());
        if (initial && initial.objects) {
          restoring = true;
          await canvas.loadFromJSON(initial);
          canvas.getObjects().forEach((o) => { if (o.axRole === "bg") o.set({ selectable: false, evented: false }); if (o.axLocked) this._applyLock(o, true); });
          canvas.requestRenderAll();
          restoring = false;
        }
        this.snapshot();
        ["object:added", "object:removed", "object:modified"].forEach((ev) => canvas.on(ev, () => this.snapshot()));
        ["selection:created", "selection:updated"].forEach((ev) => canvas.on(ev, () => this.refreshSel()));
        canvas.on("selection:cleared", () => { this.sel = null; });
        document.addEventListener("keydown", (e) => {
          if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" || (canvas.getActiveObject() && canvas.getActiveObject().isEditing)) return;
          if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); e.shiftKey ? this.redo() : this.undo(); }
          if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") { e.preventDefault(); this.redo(); }
          if (e.key === "Delete" || e.key === "Backspace") { this.remove(); }
        });
        setInterval(() => this.save(true), 60000);
        this.$nextTick(axionIcons);
      },
      fit() {
        const max = Math.min(this.$refs.stage.clientWidth - 24, 720);
        zoom = Math.min(max / W, (window.innerHeight - 220) / H, 1);
        zoom = Math.max(zoom, 0.15);
        canvas.setDimensions({ width: W * zoom, height: H * zoom });
        canvas.setZoom(zoom);
      },
      palette() { return [brand.primary, brand.secondary, brand.accent, brand.dark, brand.light, "#FFFFFF", "#000000"]; },
      fonts() { return [...new Set([brand.heading, brand.body, "Inter", "Montserrat", "Arial", "Georgia", "Courier New", "Impact"])]; },

      snapshot() {
        if (restoring) return;
        history.push(JSON.stringify(canvas.toObject(CUSTOM_PROPS)));
        if (history.length > 60) history.shift();
        future = [];
        this.canUndo = history.length > 1; this.canRedo = false;
      },
      async restore(json) {
        restoring = true;
        await canvas.loadFromJSON(JSON.parse(json));
        canvas.getObjects().forEach((o) => { if (o.axRole === "bg") o.set({ selectable: false, evented: false }); if (o.axLocked) this._applyLock(o, true); });
        canvas.requestRenderAll();
        restoring = false; this.sel = null;
      },
      async undo() { if (history.length < 2) return; future.push(history.pop()); await this.restore(history[history.length - 1]); this.canUndo = history.length > 1; this.canRedo = true; },
      async redo() { if (!future.length) return; const s = future.pop(); history.push(s); await this.restore(s); this.canUndo = true; this.canRedo = future.length > 0; },

      add(obj) { canvas.add(obj); canvas.setActiveObject(obj); canvas.requestRenderAll(); },
      addText(t, size, bold) { this.add(text(t, W * 0.1, H * 0.4, W * 0.8, size, brand.dark, bold ? brand.heading : brand.body, bold ? "800" : "normal")); },
      addShape(kind) {
        const common = { left: W * 0.35, top: H * 0.35, fill: brand.primary };
        const map = {
          rect: () => new F.Rect({ ...common, width: W * 0.3, height: W * 0.3, rx: 24, ry: 24 }),
          circle: () => new F.Circle({ ...common, radius: W * 0.15 }),
          triangle: () => new F.Triangle({ ...common, width: W * 0.3, height: W * 0.26 }),
          line: () => new F.Line([W * 0.2, H * 0.5, W * 0.8, H * 0.5], { stroke: brand.primary, strokeWidth: 8 }),
        };
        this.add(map[kind]());
      },
      async addImage(url) {
        try {
          const img = await F.FabricImage.fromURL(url, { crossOrigin: "anonymous" });
          const s = Math.min((W * 0.6) / img.width, (H * 0.6) / img.height, 1);
          img.set({ left: W * 0.2, top: H * 0.2, scaleX: s, scaleY: s });
          this.add(img);
        } catch (e) { axionToast("Não foi possível carregar a imagem.", "error"); }
      },
      addLocalImage(ev) {
        const f = ev.target.files[0]; if (!f) return;
        const r = new FileReader(); r.onload = () => this.addImage(r.result); r.readAsDataURL(f); ev.target.value = "";
      },
      async addLogo() {
        if (!brand.logo) return;
        const img = await F.FabricImage.fromURL(brand.logo);
        const s = (W * 0.22) / img.width;
        img.set({ left: W - W * 0.28, top: W * 0.05, scaleX: s, scaleY: s });
        this.add(img);
      },
      async openLibrary() {
        this.libOpen = true;
        const r = await fetch(window.AXION_LIBRARY_URL, { credentials: "same-origin" });
        this.library = (await r.json()).results;
      },
      currentBg() { return canvas.getObjects().find((o) => o.axRole === "bg"); },
      setBackground(color) {
        const b = this.currentBg();
        if (b) { b.set("fill", color); canvas.requestRenderAll(); this.snapshot(); }
        else { const r = bg(W, H, color); canvas.add(r); canvas.sendObjectToBack(r); }
      },
      setGradient() {
        const old = this.currentBg(); if (old) canvas.remove(old);
        const g = bgGradient(W, H, brand.primary, brand.secondary); canvas.add(g); canvas.sendObjectToBack(g); canvas.requestRenderAll();
      },
      async applyTemplate(id) {
        if (canvas.getObjects().length > 0 && !(await Alpine.store("confirm").ask("Aplicar o template substituirá a arte atual. Continuar?"))) return;
        restoring = true;
        canvas.clear(); canvas.backgroundColor = "#FFFFFF";
        T[id].build(W, H, brand).forEach((o) => canvas.add(o));
        restoring = false;
        if (brand.logo) await this.addLogo();
        canvas.discardActiveObject(); canvas.requestRenderAll(); this.snapshot();
      },

      active() { return canvas.getActiveObject(); },
      refreshSel() {
        const o = this.active(); if (!o) { this.sel = null; return; }
        const fill = typeof o.fill === "string" ? o.fill : (o.stroke || "#000000");
        this.sel = { isText: o.type === "textbox" || o.type === "i-text" || o.type === "text", fontFamily: o.fontFamily, fontSize: o.fontSize,
          textAlign: o.textAlign, fill: /^#/.test(fill) ? fill : "#000000", opacity: o.opacity ?? 1, locked: !!o.axLocked };
        this.$nextTick(axionIcons);
      },
      setProp(k, v) {
        const o = this.active(); if (!o) return;
        if (k === "fill" && o.type === "line") o.set("stroke", v); else o.set(k, v);
        canvas.requestRenderAll(); canvas.fire("object:modified", { target: o }); this.refreshSel();
      },
      toggleBold() { const o = this.active(); if (o) this.setProp("fontWeight", (o.fontWeight === "bold" || +o.fontWeight >= 600) ? "normal" : "bold"); },
      toggleItalic() { const o = this.active(); if (o) this.setProp("fontStyle", o.fontStyle === "italic" ? "normal" : "italic"); },
      layer(dir) {
        const o = this.active(); if (!o) return;
        ({ front: () => canvas.bringObjectToFront(o), back: () => { canvas.sendObjectToBack(o); const b = this.currentBg(); if (b && b !== o) canvas.sendObjectToBack(b); },
           up: () => canvas.bringObjectForward(o), down: () => canvas.sendObjectBackwards(o) })[dir]();
        canvas.requestRenderAll(); this.snapshot();
      },
      align(pos) {
        const o = this.active(); if (!o) return;
        const r = o.getBoundingRect(); // coordenadas de cena em v6
        const dx = { left: -r.left, hcenter: (W - r.width) / 2 - r.left, right: W - r.width - r.left }[pos] || 0;
        const dy = { top: -r.top, vcenter: (H - r.height) / 2 - r.top, bottom: H - r.height - r.top }[pos] || 0;
        o.set({ left: o.left + dx, top: o.top + dy }); o.setCoords(); canvas.requestRenderAll(); this.snapshot();
      },
      group() {
        const o = this.active(); if (!o || o.type !== "activeselection") return;
        const objs = o.getObjects(); canvas.discardActiveObject();
        objs.forEach((x) => canvas.remove(x));
        const g = new F.Group(objs); canvas.add(g); canvas.setActiveObject(g); canvas.requestRenderAll();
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
      toggleLock() { const o = this.active(); if (!o) return; this._applyLock(o, !o.axLocked); canvas.requestRenderAll(); this.refreshSel(); this.snapshot(); },
      async duplicate() {
        const o = this.active(); if (!o) return;
        const c = await o.clone(CUSTOM_PROPS); c.set({ left: o.left + 30, top: o.top + 30 }); this.add(c);
      },
      remove() {
        const o = this.active(); if (!o || o.isEditing || o.axLocked) return;
        (o.type === "activeselection" ? o.getObjects() : [o]).forEach((x) => canvas.remove(x));
        canvas.discardActiveObject(); canvas.requestRenderAll(); this.sel = null;
      },

      dataUrl(fmt) {
        canvas.discardActiveObject(); canvas.requestRenderAll();
        return canvas.toDataURL({ format: fmt, quality: 0.92, multiplier: 1 / zoom });
      },
      download(fmt) {
        const a = document.createElement("a");
        a.href = this.dataUrl(fmt); a.download = (this.name || "arte") + (fmt === "png" ? ".png" : ".jpg"); a.click();
      },
      async save(silent) {
        this.saving = true;
        try {
          await axionPost(saveUrl, { canvas: canvas.toObject(CUSTOM_PROPS), name: this.name, is_template: this.isTemplate });
          if (!silent) axionToast("Projeto salvo.");
        } catch (e) { if (!silent) axionToast(e.message, "error"); }
        this.saving = false;
      },
      async exportToLibrary() {
        await this.save(true);
        try {
          const r = await axionPost(exportUrl, { image: this.dataUrl("jpeg") });
          axionToast("Arte salva na biblioteca.");
          window.location = r.publish_url;
        } catch (e) { axionToast(e.message, "error"); }
      },
    };
  };
})();
