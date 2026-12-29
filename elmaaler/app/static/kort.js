// System → Kort: tegner målerne på havneskitsen, og gemmer et punkt, når det trækkes på plads.
(function () {
  var svg = document.getElementById("havnekort");
  var NS = "http://www.w3.org/2000/svg", ANT = svg.dataset.antenne;
  var lagP = document.getElementById("kort-punkter"), lagL = document.getElementById("kort-linjer");
  var info = document.getElementById("kort-info"), mangler = document.getElementById("kort-mangler");
  var status = document.getElementById("kort-status");
  var d = JSON.parse(document.getElementById("kort-data").textContent);
  var valgt = null, traek = null, kald = 0, zoom = 1;

  function el(navn, attr, tekst, ns) {
    var e = ns ? document.createElementNS(NS, navn) : document.createElement(navn);
    Object.keys(attr || {}).forEach(function (k) { e.setAttribute(k, attr[k]); });
    if (tekst != null) e.textContent = tekst;
    return e;
  }
  function find(n) { return d.punkter.find(function (p) { return p.noegle === n; }); }
  function navn(p) {
    if (p.noegle === ANT) return "Antenne";
    return p.noegle[0] === "S" ? "Stander " + p.noegle : "Måler " + p.noegle.slice(1);
  }
  function offline(p) { return p.maalere.length && p.maalere.every(function (m) { return !m.online; }); }

  function tegn() {
    lagP.textContent = ""; lagL.textContent = "";
    var v = valgt && find(valgt);
    if (v && v.x != null) v.naboer.forEach(function (nb) {
      var p = find(nb[0]);
      if (p && p.x != null) lagL.appendChild(el("line", { x1: v.x, y1: v.y, x2: p.x, y2: p.y,
        "stroke-width": 0.3 + nb[1] / 200, opacity: 0.25 + nb[1] / 400 }, null, true));
    });
    d.punkter.forEach(function (p) {
      if (p.x == null) return;
      var x = traek && traek.n === p.noegle ? traek.x : p.x, y = traek && traek.n === p.noegle ? traek.y : p.y;
      var g = el("g", { "class": "punkt " + p.type + (p.usikker ? " usikker" : "") + (offline(p) ? " off" : "") +
        (p.noegle === ANT ? " antenne" : "") + (p.noegle === valgt ? " valgt" : ""),
        transform: "translate(" + x + " " + y + ")", tabindex: 0, role: "button",
        "aria-label": navn(p) + (p.type === "forslag" ? " (forslag)" : ""), "data-n": p.noegle }, null, true);
      g.appendChild(el("circle", { r: 6, "class": "greb" }, null, true));
      g.appendChild(p.noegle === ANT ? el("path", { d: "M0 -4.5L4 3H-4Z" }, null, true) : el("circle", { r: 3.4 }, null, true));
      if (p.noegle !== ANT) g.appendChild(el("text", { y: 1 }, p.noegle.replace(/^[SM]0*/, ""), true));
      lagP.appendChild(g);
    });
  }

  function vis() {
    tegn();
    var ialt = d.punkter.length - 1;
    status.textContent = d.sat + " af " + ialt + " punkter er sat. " +
      (d.naboer_ts ? "Nabodata er fra " + new Date(d.naboer_ts * 1000).toLocaleString("da-DK", { dateStyle: "short", timeStyle: "short" }) + "."
        : "Der er ikke hentet nabodata endnu, så kortet kan ikke foreslå noget.") +
      (d.naboer_ts && d.sat < d.min_sat ? " Sæt " + (d.min_sat - d.sat) + " mere for at få forslag." : "");

    info.textContent = "";
    var p = valgt && find(valgt);
    if (p) {
      info.appendChild(el("h3", {}, navn(p) + (p.type === "forslag" ? (p.usikker ? " · usikkert forslag" : " · forslag") : "")));
      p.maalere.forEach(function (m) {
        var r = el("div"), a = el("a", { href: svg.dataset.maaler.replace(/0$/, m.nr) }, "Måler " + String(m.nr).padStart(3, "0"));
        r.appendChild(a);
        r.appendChild(document.createTextNode((m.placering ? " · " + m.placering : "") + (m.online ? "" : " · offline")));
        info.appendChild(r);
      });
      if (p.x == null) info.appendChild(el("p", {}, "Tryk på kortet, hvor den står."));
      if (p.naboer.length) info.appendChild(el("p", { "class": "muted" }, "Hører bedst: " + p.naboer.slice(0, 5).map(function (n) {
        return (n[0] === ANT ? "antennen" : n[0]) + " (" + n[1] + ")"; }).join(", ")));
      else info.appendChild(el("p", { "class": "muted" }, "Ingen naboer i de hentede data."));
      if (p.type === "forslag") knap("Godkend forslag", function () { gem(p, p.x, p.y); });
      if (p.type === "sat" && p.noegle !== ANT) knap("Fjern fra kortet", function () { send({ handling: "fjern", noegle: p.noegle }); });
    } else info.appendChild(el("p", { "class": "muted" }, "Tryk på et punkt for at se dets målere og hvem det hører."));

    mangler.textContent = "";
    var rest = d.punkter.filter(function (q) { return q.x == null; });
    if (rest.length) {
      mangler.appendChild(el("h3", {}, "Ikke på kortet endnu (" + rest.length + ")"));
      mangler.appendChild(el("p", { "class": "muted" }, "Vælg en, og tryk så på kortet, hvor den står."));
      var boks = el("div", { "class": "kort-rest" });
      rest.forEach(function (q) {
        var b = el("button", { type: "button", "class": "lille" + (q.noegle === valgt ? "" : " sek"), "aria-label": navn(q) }, q.noegle);
        b.onclick = function () { valgt = q.noegle; vis(); };
        boks.appendChild(b);
      });
      mangler.appendChild(boks);
    }
  }
  function knap(tekst, f) {
    var b = el("button", { type: "button", "class": "sek lille" }, tekst); b.onclick = f; info.appendChild(b);
  }

  function gem(p, x, y) {
    p.x = x; p.y = y; p.type = "sat"; p.usikker = false;
    vis();
    send({ handling: "gem", noegle: p.noegle, x: x, y: y });
  }
  function send(felter) {
    var f = new FormData(), nr = ++kald;
    f.append("csrf", svg.dataset.csrf);
    Object.keys(felter).forEach(function (k) { f.append(k, felter[k]); });
    fetch(location.pathname, { method: "POST", body: f, credentials: "same-origin" }).then(function (r) {
      if (!r.ok) throw 0;
      return r.json();
    }).then(function (j) {
      if (nr !== kald) return;               // der er flyttet noget nyere imens – dets svar kommer
      d = j;
      if (!traek) vis();
    }).catch(function () { status.textContent = "Kunne ikke gemme. Genindlæs siden, og prøv igen."; });
  }

  function sted(e) {
    var p = new DOMPoint(e.clientX, e.clientY).matrixTransform(svg.getScreenCTM().inverse()), b = svg.viewBox.baseVal;
    return { x: Math.min(Math.max(p.x, 0), b.width), y: Math.min(Math.max(p.y, 0), b.height) };
  }
  svg.addEventListener("pointerdown", function (e) {
    var g = e.target.closest(".punkt");
    if (!g || e.button) return;
    e.preventDefault();
    var p = find(g.dataset.n), s = sted(e);
    traek = { n: p.noegle, x: p.x, y: p.y, dx: p.x - s.x, dy: p.y - s.y, cx: e.clientX, cy: e.clientY, flyttet: false };
    valgt = p.noegle; vis();
    svg.setPointerCapture(e.pointerId);
  });
  svg.addEventListener("pointermove", function (e) {
    if (!traek) return;
    if (!traek.flyttet && Math.hypot(e.clientX - traek.cx, e.clientY - traek.cy) < 5) return;
    traek.flyttet = true;
    var s = sted(e), b = svg.viewBox.baseVal;
    traek.x = Math.min(Math.max(s.x + traek.dx, 0), b.width);
    traek.y = Math.min(Math.max(s.y + traek.dy, 0), b.height);
    tegn();
  });
  svg.addEventListener("pointerup", function () {
    var t = traek; traek = null;
    if (t && t.flyttet) gem(find(t.n), t.x, t.y);
    else if (t) vis();
  });
  svg.addEventListener("pointercancel", function () {
    if (traek) { traek = null; vis(); }
  });
  svg.addEventListener("click", function (e) {
    var p = valgt && find(valgt);
    if (p && p.x == null) { var s = sted(e); gem(p, s.x, s.y); }
  });
  svg.addEventListener("keydown", function (e) {
    var g = e.target.closest(".punkt");
    if (g && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); valgt = g.dataset.n; vis(); }
  });
  document.querySelectorAll("[data-zoom]").forEach(function (b) {
    b.onclick = function () {
      var r = svg.parentNode, mx = (r.scrollLeft + r.clientWidth / 2) / r.scrollWidth, my = (r.scrollTop + r.clientHeight / 2) / r.scrollHeight;
      zoom = Math.min(Math.max(zoom + Number(b.dataset.zoom), 1), 5);
      svg.style.width = zoom * 100 + "%";
      r.scrollLeft = mx * r.scrollWidth - r.clientWidth / 2; r.scrollTop = my * r.scrollHeight - r.clientHeight / 2;
    };
  });
  vis();
})();
