(function () {
  const j = (id) => { const el = document.getElementById(id); return el ? JSON.parse(el.textContent) : null; };
  const s = j("d-series"), days = j("d-days"), hours = j("d-hours"), fmts = j("d-formats"), mon = j("d-monthly"), dist = j("d-dist");
  const fmtLabel = { IMAGEM: "Imagem", CARROSSEL: "Carrossel", REELS: "Reels", STORY: "Story" };
  const short = (d) => d.split("-").reverse().slice(0, 2).join("/");
  if (s && s.labels.length) {
    axionChart("chFollowers", "line", s.labels.map(short), [{ label: "Seguidores", data: s.followers }]);
    axionChart("chEngagement", "bar", s.labels.map(short), [
      { label: "Interações", data: s.interactions }, { label: "Alcance", data: s.reach, color: "#2563EB", type: "line", yAxisID: "y1" }],
      { scales: { y1: { position: "right", grid: { display: false }, beginAtZero: true }, x: { grid: { display: false } } } });
  }
  if (days) axionChart("chDays", "bar", days.labels, [{ label: "Engajamento médio", data: days.values }]);
  if (hours) axionChart("chHours", "bar", hours.labels, [{ label: "Engajamento médio", data: hours.values, color: "#2563EB" }]);
  if (fmts && fmts.labels.length) axionChart("chFormats", "bar", fmts.labels, [{ label: "Engajamento médio", data: fmts.values, color: "#10B981" }]);
  if (mon) axionChart("chMonthly", "bar", mon.labels, [{ label: "Alcance", data: mon.reach }, { label: "Interações", data: mon.interactions, color: "#10B981" }]);
  if (dist && dist.length) axionChart("chDist", "doughnut", dist.map((d) => fmtLabel[d.post_type] || d.post_type),
    [{ label: "Publicações", data: dist.map((d) => d.n), backgroundColor: ["#7C3AED", "#2563EB", "#10B981", "#F59E0B"] }]);
})();
