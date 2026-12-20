/* JobNexa AI charts: dependency-free SVG line / column / horizontal-bar charts drawn from real data.
   <div class="chart" data-chart='{"type":"line","labels":[...],"unit":"jobs","series":[{"name":"...","values":[...]}]}'></div>
   - one y-axis, thin marks (2px lines, rounded 4px bar ends, 2px gaps), recessive grid
   - hover: crosshair + one tooltip listing every series (line), per-bar tooltip (bars); keyboard focusable
   - legend for 2+ series plus direct end labels on lines; a "Show as table" view under every chart
   Colours come from CSS variables (--series-1, --series-2 ...) so light / dark mode are chosen in CSS. */
(function () {
  "use strict";
  var NS = "http://www.w3.org/2000/svg";
  function el(name, attrs, parent) {
    var e = document.createElementNS(NS, name);
    for (var k in attrs) { if (attrs[k] !== undefined) { e.setAttribute(k, attrs[k]); } }
    if (parent) { parent.appendChild(e); }
    return e;
  }
  function niceMax(v) {
    if (v <= 0) { return 4; }
    var p = Math.pow(10, Math.floor(Math.log10(v))), n = v / p;
    var step = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
    var max = step * p;
    return max < 4 && Number.isInteger(v) ? 4 : max;
  }
  function fmt(n) { return Number(n).toLocaleString(undefined, { maximumFractionDigits: 1 }); }

  function tooltip(host) {
    var t = document.createElement("div");
    t.className = "chart-tip"; t.hidden = true; t.setAttribute("role", "status");
    host.appendChild(t);
    return {
      show: function (x, y, title, rows) {
        t.textContent = "";
        var h = document.createElement("div"); h.className = "ct-title"; h.textContent = title; t.appendChild(h);
        rows.forEach(function (r) {
          var line = document.createElement("div"); line.className = "ct-row";
          var sw = document.createElement("span"); sw.className = "ct-sw"; sw.style.background = r.color; line.appendChild(sw);
          var v = document.createElement("strong"); v.textContent = fmt(r.value); line.appendChild(v);
          var l = document.createElement("span"); l.textContent = " " + r.name; line.appendChild(l);
          t.appendChild(line);
        });
        t.hidden = false;
        var w = host.clientWidth, tw = t.offsetWidth;
        t.style.left = Math.min(Math.max(0, x - tw / 2), w - tw) + "px";
        t.style.top = Math.max(0, y - t.offsetHeight - 12) + "px";
      },
      hide: function () { t.hidden = true; }
    };
  }

  function legend(host, series, colors) {
    if (series.length < 2) { return; }
    var lg = document.createElement("div"); lg.className = "chart-legend";
    series.forEach(function (s, i) {
      var item = document.createElement("span"); item.className = "cl-item";
      var sw = document.createElement("span"); sw.className = "ct-sw"; sw.style.background = colors[i]; item.appendChild(sw);
      item.appendChild(document.createTextNode(s.name)); lg.appendChild(item);
    });
    host.insertBefore(lg, host.firstChild);
  }

  function table(host, spec) {
    var d = document.createElement("details"); d.className = "chart-table";
    var sm = document.createElement("summary"); sm.textContent = "Show as table"; d.appendChild(sm);
    var tb = document.createElement("table"), thead = document.createElement("tr");
    [spec.type === "hbar" ? "Item" : "Date"].concat(spec.series.map(function (s) { return s.name; })).forEach(function (h) {
      var th = document.createElement("th"); th.textContent = h; thead.appendChild(th);
    });
    tb.appendChild(thead);
    spec.labels.forEach(function (lab, i) {
      var tr = document.createElement("tr"), td = document.createElement("td"); td.textContent = lab; tr.appendChild(td);
      spec.series.forEach(function (s) { var c = document.createElement("td"); c.textContent = fmt(s.values[i]); tr.appendChild(c); });
      tb.appendChild(tr);
    });
    var wrap = document.createElement("div"); wrap.className = "table-wrap"; wrap.appendChild(tb); d.appendChild(wrap);
    host.appendChild(d);
  }

  function draw(host) {
    var spec;
    try { spec = JSON.parse(host.dataset.chart); } catch (e) { return; }
    host.textContent = "";
    var css = getComputedStyle(host);
    var colors = [1, 2, 3].map(function (i) { return css.getPropertyValue("--series-" + i).trim() || "#257de0"; });
    var total = spec.series.reduce(function (a, s) { return a + s.values.reduce(function (x, y) { return x + y; }, 0); }, 0);
    if (!spec.labels.length || total === 0) {
      var empty = document.createElement("p"); empty.className = "chart-empty";
      empty.textContent = "No " + (spec.unit || "data") + " in this period yet. The chart fills in as people use JobNexa AI.";
      host.appendChild(empty); return;
    }
    legend(host, spec.series, colors);
    var box = document.createElement("div"); box.className = "chart-box"; host.appendChild(box);
    var tip = tooltip(box);
    var W = Math.max(280, box.clientWidth || 600);
    if (spec.type === "hbar") { return hbar(box, spec, W, colors, tip, host); }
    var H = 220, m = { l: 36, r: spec.type === "line" && spec.series.length > 1 ? 86 : 14, t: 10, b: 28 };
    var svg = el("svg", { viewBox: "0 0 " + W + " " + H, width: "100%", height: H, role: "img",
                          "aria-label": spec.series.map(function (s) { return s.name; }).join(", ") + " over time" }, box);
    var max = niceMax(Math.max.apply(null, spec.series.map(function (s) { return Math.max.apply(null, s.values); })));
    var iw = W - m.l - m.r, ih = H - m.t - m.b, n = spec.labels.length;
    var x = function (i) { return m.l + (spec.type === "bar" ? (i + 0.5) * iw / n : (n === 1 ? iw / 2 : i * iw / (n - 1))); };
    var y = function (v) { return m.t + ih - (v / max) * ih; };
    for (var g = 0; g <= 4; g++) {                                  // recessive grid
      var gy = m.t + ih - g * ih / 4;
      el("line", { x1: m.l, x2: W - m.r, y1: gy, y2: gy, class: g === 0 ? "c-axis" : "c-grid" }, svg);
      var tl = el("text", { x: m.l - 6, y: gy + 4, "text-anchor": "end", class: "c-tick" }, svg); tl.textContent = fmt(max * g / 4);
    }
    var every = Math.ceil(n / Math.max(2, Math.floor(iw / 70)));
    spec.labels.forEach(function (lab, i) {
      if (i % every !== 0 && i !== n - 1) { return; }
      if (i !== n - 1 && i % every === 0 && (n - 1 - i) < every * 0.75) { return; }
      var t = el("text", { x: x(i), y: H - 8, "text-anchor": "middle", class: "c-tick" }, svg); t.textContent = lab;
    });
    if (spec.type === "bar") {
      var bw = Math.max(2, iw / n - 2);
      spec.series[0].values.forEach(function (v, i) {
        var h = Math.max(v > 0 ? 2 : 0, ih * v / max), bx = x(i) - bw / 2, by = m.t + ih - h;
        if (h > 0) {
          var r = Math.min(4, bw / 2, h);
          el("path", { d: "M" + bx + "," + (by + h) + "V" + (by + r) + "q0,-" + r + " " + r + ",-" + r + "H" + (bx + bw - r) +
                       "q" + r + ",0 " + r + "," + r + "V" + (by + h) + "Z", fill: colors[0], class: "c-bar" }, svg);
        }
        var hit = el("rect", { x: x(i) - iw / n / 2, y: m.t, width: iw / n, height: ih, fill: "transparent", tabindex: 0,
                               "aria-label": spec.labels[i] + ": " + v + " " + (spec.unit || "") }, svg);
        var show = function () { tip.show(x(i) / W * box.clientWidth, (by / H) * H, spec.labels[i], [{ name: spec.series[0].name, value: v, color: colors[0] }]); };
        hit.addEventListener("pointermove", show); hit.addEventListener("focus", show);
        hit.addEventListener("pointerleave", tip.hide); hit.addEventListener("blur", tip.hide);
      });
    } else {
      spec.series.forEach(function (s, si) {
        var d = s.values.map(function (v, i) { return (i ? "L" : "M") + x(i).toFixed(1) + "," + y(v).toFixed(1); }).join("");
        if (si === 0 && spec.series.length === 1) {
          el("path", { d: d + "L" + x(n - 1) + "," + (m.t + ih) + "L" + x(0) + "," + (m.t + ih) + "Z", fill: colors[si], opacity: 0.1 }, svg);
        }
        el("path", { d: d, fill: "none", stroke: colors[si], "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }, svg);
        if (spec.series.length > 1) {                              // direct end label
          var lab = el("text", { x: x(n - 1) + 6, y: y(s.values[n - 1]) + 4 + si * 2, class: "c-label" }, svg); lab.textContent = s.name;
        }
      });
      var cross = el("line", { y1: m.t, y2: m.t + ih, class: "c-cross", visibility: "hidden" }, svg);
      var dots = spec.series.map(function (s, si) { return el("circle", { r: 4, fill: colors[si], stroke: "var(--card, #fff)", "stroke-width": 2, visibility: "hidden" }, svg); });
      var hitArea = el("rect", { x: m.l, y: m.t, width: iw, height: ih, fill: "transparent", tabindex: 0,
                                 "aria-label": "Chart. Use arrow keys to read values." }, svg);
      var cur = n - 1;
      var at = function (i) {
        cur = Math.max(0, Math.min(n - 1, i));
        cross.setAttribute("x1", x(cur)); cross.setAttribute("x2", x(cur)); cross.setAttribute("visibility", "visible");
        spec.series.forEach(function (s, si) { dots[si].setAttribute("cx", x(cur)); dots[si].setAttribute("cy", y(s.values[cur])); dots[si].setAttribute("visibility", "visible"); });
        tip.show(x(cur) / W * box.clientWidth, y(Math.max.apply(null, spec.series.map(function (s) { return s.values[cur]; }))) / H * H,
                 spec.labels[cur], spec.series.map(function (s, si) { return { name: s.name, value: s.values[cur], color: colors[si] }; }));
      };
      var off = function () { cross.setAttribute("visibility", "hidden"); dots.forEach(function (d) { d.setAttribute("visibility", "hidden"); }); tip.hide(); };
      hitArea.addEventListener("pointermove", function (e) {
        var r = svg.getBoundingClientRect(), px = (e.clientX - r.left) / r.width * W;
        at(Math.round(n === 1 ? 0 : (px - m.l) / iw * (n - 1)));
      });
      hitArea.addEventListener("pointerleave", off); hitArea.addEventListener("blur", off);
      hitArea.addEventListener("focus", function () { at(cur); });
      hitArea.addEventListener("keydown", function (e) {
        if (e.key === "ArrowLeft") { at(cur - 1); e.preventDefault(); } else if (e.key === "ArrowRight") { at(cur + 1); e.preventDefault(); }
      });
    }
    table(host, spec);
  }

  function hbar(box, spec, W, colors, tip, host) {
    var vals = spec.series[0].values, n = vals.length, row = 26, labW = Math.min(190, W * 0.38);
    var H = n * row + 8, max = niceMax(Math.max.apply(null, vals)), iw = W - labW - 44;
    var svg = el("svg", { viewBox: "0 0 " + W + " " + H, width: "100%", height: H, role: "img", "aria-label": spec.series[0].name + " by item" }, box);
    vals.forEach(function (v, i) {
      var y0 = 4 + i * row, h = row - 8, w = Math.max(v > 0 ? 3 : 0, iw * v / max);
      var t = el("text", { x: labW - 8, y: y0 + h / 2 + 4, "text-anchor": "end", class: "c-tick c-cat" }, svg);
      t.textContent = spec.labels[i].length > 26 ? spec.labels[i].slice(0, 25) + "…" : spec.labels[i];
      if (w > 0) {
        var r = Math.min(4, h / 2, w);
        el("path", { d: "M" + labW + "," + y0 + "H" + (labW + w - r) + "q" + r + ",0 " + r + "," + r + "V" + (y0 + h - r) +
                     "q0," + r + " -" + r + "," + r + "H" + labW + "Z", fill: colors[0], class: "c-bar" }, svg);
      }
      var val = el("text", { x: labW + w + 6, y: y0 + h / 2 + 4, class: "c-label" }, svg); val.textContent = fmt(v);
      var hit = el("rect", { x: 0, y: y0 - 4, width: W, height: row, fill: "transparent", tabindex: 0,
                             "aria-label": spec.labels[i] + ": " + v + " " + (spec.unit || "") }, svg);
      var show = function () { tip.show((labW + w) / W * box.clientWidth, y0, spec.labels[i], [{ name: spec.series[0].name, value: v, color: colors[0] }]); };
      hit.addEventListener("pointermove", show); hit.addEventListener("focus", show);
      hit.addEventListener("pointerleave", tip.hide); hit.addEventListener("blur", tip.hide);
    });
    table(host, spec);
  }

  function all() { document.querySelectorAll("[data-chart]").forEach(draw); }
  all();
  var timer;
  window.addEventListener("resize", function () { clearTimeout(timer); timer = setTimeout(all, 200); });
  // redraw when the theme changes (colours are read from CSS)
  new MutationObserver(all).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
})();
