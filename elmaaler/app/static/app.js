// Live-opdatering af effekt og filtrering af tabeller. Ingen eksterne biblioteker.
(function () {
  function dk(x, d) {
    return (x == null ? "–" : Number(x).toLocaleString("da-DK", { minimumFractionDigits: d, maximumFractionDigits: d }));
  }
  // Strøm af standerens 16 A og en forklaring i almindelige ord. a = målt strøm (A); mangler den, regnes ca. ved 230 V
  function effektInfo(el, w, a) {
    el.innerHTML = "";
    if (w == null || w === "" || isNaN(w)) return;
    w = Number(w);
    var maalt = !(a == null || a === "" || isNaN(a));
    a = maalt ? Number(a) : w / 230;
    var pct = Math.min(a / 16 * 100, 100);
    var tekst = w < 5 ? "Intet er tændt lige nu" :
      w < 60 ? "Meget lille – fx lader eller lys" :
      w < 300 ? "Lille – fx køleskab eller lille affugter" :
      w < 800 ? "Middel – fx affugter eller frostvagt" :
      w < 2000 ? "Stort – fx varmeblæser" :
      w < 3000 ? "Meget stort – fx varmeblæser på fuldt blus" : "Tæt på sikringens grænse!";
    var amp = document.createElement("div"); amp.className = "amp";
    amp.textContent = (maalt ? "" : "ca. ") + dk(a, 1) + " A af 16 A";
    var bar = document.createElement("div"); bar.className = "bar lille" + (pct >= 75 ? " adv" : "");
    var fyld = document.createElement("div"); fyld.style.width = pct + "%"; bar.appendChild(fyld);
    var t = document.createElement("div"); t.className = "forklaring"; t.textContent = tekst;
    el.appendChild(amp); el.appendChild(bar); el.appendChild(t);
  }
  document.querySelectorAll("[data-effekt-info]").forEach(function (el) { effektInfo(el, el.getAttribute("data-w"), el.getAttribute("data-a")); });

  var live = document.querySelector("[data-live]");
  if (live) {
    var url = live.getAttribute("data-live");
    function opdater() {
      fetch(url, { credentials: "same-origin" }).then(function (r) { return r.ok ? r.json() : null; }).then(function (j) {
        if (!j) return;
        Object.keys(j.maalere).forEach(function (id) {
          var m = j.maalere[id];
          document.querySelectorAll('[data-effekt="' + id + '"]').forEach(function (el) {
            el.textContent = m.online ? dk(m.effekt, 0) : "–";
          });
          document.querySelectorAll('[data-effekt-info="' + id + '"]').forEach(function (el) {
            effektInfo(el, m.online ? m.effekt : null, m.strom);
          });
          [["strom", 1], ["volt", 0], ["hz", 1]].forEach(function (f) {
            document.querySelectorAll("[data-" + f[0] + '="' + id + '"]').forEach(function (el) {
              el.textContent = m.online && m[f[0]] != null ? dk(m[f[0]], f[1]) : "–";
            });
          });
          document.querySelectorAll('[data-status="' + id + '"]').forEach(function (el) {
            el.className = "badge " + (m.online ? "online" : "offline");
            el.textContent = m.online ? "online" : "offline";
          });
          document.querySelectorAll('[data-sidst="' + id + '"]').forEach(function (el) { el.textContent = m.sidst; });
        });
        document.querySelectorAll("[data-total-kw]").forEach(function (el) { el.textContent = dk(j.total_kw, 2); });
      }).catch(function () {});
    }
    setInterval(opdater, 15000);
  }
  // Søgefelt (input[data-filter]) og valgliste (select[data-vis-filter] mod tr[data-tags]) virker sammen.
  function filtrer(id) {
    var tabel = document.getElementById(id);
    var q = Array.prototype.map.call(document.querySelectorAll("input[data-filter='" + id + "']"),
      function (i) { return i.value.toLowerCase().trim(); }).join(" ").trim();
    var v = Array.prototype.map.call(document.querySelectorAll("select[data-vis-filter='" + id + "']"),
      function (s) { return s.value; }).filter(Boolean);
    tabel.querySelectorAll("tbody tr").forEach(function (tr) {
      var tags = " " + (tr.getAttribute("data-tags") || "") + " ";
      var ok = (!q || tr.textContent.toLowerCase().indexOf(q) >= 0) &&
        v.every(function (t) { return tags.indexOf(" " + t + " ") >= 0; });
      tr.style.display = ok ? "" : "none";
    });
  }
  document.querySelectorAll("input[data-filter]").forEach(function (inp) {
    inp.addEventListener("input", function () { filtrer(inp.getAttribute("data-filter")); });
  });
  document.querySelectorAll("select[data-vis-filter]").forEach(function (sel) {
    sel.addEventListener("change", function () { filtrer(sel.getAttribute("data-vis-filter")); });
  });
  // Afkrydsning i tabeller: form[data-valg="feltnavn"] med knapper data-vaelg="synlige|ingen",
  // tæller [data-valgt-antal] og knapper [data-kraever-valg], der kun er aktive, når noget er valgt.
  document.querySelectorAll("form[data-valg]").forEach(function (f) {
    var navn = f.getAttribute("data-valg");
    function bokse() { return f.querySelectorAll("input[type=checkbox][name='" + navn + "']:not(:disabled)"); }
    function synlig(el) { var tr = el.closest("tr"); return !tr || tr.style.display !== "none"; }
    function opdater() {
      var n = 0;
      bokse().forEach(function (c) { if (c.checked) n++; });
      f.querySelectorAll("[data-valgt-antal]").forEach(function (el) { el.textContent = n; });
      f.querySelectorAll("[data-kraever-valg]").forEach(function (el) { el.disabled = !n; });
      f.querySelectorAll("input[type=checkbox][data-vaelg]").forEach(function (alle) {
        var vis = Array.prototype.filter.call(bokse(), synlig);
        alle.checked = vis.length > 0 && vis.every(function (c) { return c.checked; });
      });
    }
    f.addEventListener("change", opdater);
    f.querySelectorAll("[data-vaelg]").forEach(function (k) {
      k.addEventListener(k.type === "checkbox" ? "change" : "click", function () {
        var til = k.type === "checkbox" ? k.checked : k.getAttribute("data-vaelg") === "synlige";
        bokse().forEach(function (c) { if (!til || synlig(c)) c.checked = til; });
        opdater();
      });
    });
    f.querySelectorAll("input[data-filter], select[data-vis-filter]").forEach(function (el) {
      el.addEventListener("input", opdater); el.addEventListener("change", opdater);
    });
    f.querySelectorAll("[data-aabn]").forEach(function (k) {
      k.addEventListener("click", function () {
        var boks = document.getElementById(k.getAttribute("data-aabn"));
        boks.hidden = false;
        var foerste = boks.querySelector("input, textarea");
        if (foerste) foerste.focus();
      });
    });
    f.querySelectorAll("[data-luk]").forEach(function (k) {
      k.addEventListener("click", function () { document.getElementById(k.getAttribute("data-luk")).hidden = true; });
    });
    // Eksport-links (udskriv/CSV): de valgte brugere, eller alle viste hvis ingen er valgt (filter/søgning)
    f.querySelectorAll("a[data-eksport]").forEach(function (a) {
      a.addEventListener("click", function () {
        var alle = f.querySelectorAll("input[type=checkbox][name='" + navn + "']");
        var valgt = Array.prototype.filter.call(alle, function (c) { return c.checked && synlig(c); });
        var liste = valgt.length ? valgt : Array.prototype.filter.call(alle, synlig);
        var base = a.href.split("?")[0];
        a.href = liste.length === alle.length ? base
          : base + "?id=" + (liste.map(function (c) { return c.value; }).join(",") || "0");
      });
    });
    f.addEventListener("submit", function (e) {
      // Felter med data-paakraevet skal udfyldes, når knappen ligger i samme boks (fx beskedfeltet).
      var boks = e.submitter && e.submitter.closest("[data-felter]");
      var tomt = boks && Array.prototype.filter.call(boks.querySelectorAll("[data-paakraevet]"),
        function (el) { return !el.value.trim(); })[0];
      if (tomt) { e.preventDefault(); e.stopImmediatePropagation(); tomt.focus(); alert("Udfyld emne og tekst."); return; }
      // kun synlige valg sendes, så et filter aldrig sender til skjulte
      var n = 0;
      bokse().forEach(function (c) { if (c.checked && !synlig(c)) c.checked = false; if (c.checked) n++; });
      f.setAttribute("data-antal", n);
      opdater();
    }, true);
    opdater();
  });
  document.querySelectorAll("form").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      var t = (e.submitter && e.submitter.getAttribute("data-bekraeft")) || f.getAttribute("data-bekraeft");
      if (t && f.hasAttribute("data-antal")) t += " (" + f.getAttribute("data-antal") + ")";
      if (t && !confirm(t)) e.preventDefault();
    });
  });
})();

// Periode-graf: Døgn / Uge / Måned / Vinter med bladring (‹ › og swipe) og tooltip ved tryk på en søjle.
(function () {
  var NS = "http://www.w3.org/2000/svg";
  function dk(x, d) {
    return Number(x).toLocaleString("da-DK", { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  function paen(x) {
    var e = Math.pow(10, Math.floor(Math.log10(x))), f = x / e;
    return [1, 2, 2.5, 5, 10].filter(function (s) { return s >= f - 1e-9; })[0] * e;
  }
  function kwh(v) { return dk(v, v >= 100 ? 0 : v >= 10 ? 1 : 2) + " kWh"; }
  function lav(navn, attr, tekst) {
    var el = document.createElementNS(NS, navn);
    Object.keys(attr).forEach(function (k) { el.setAttribute(k, attr[k]); });
    if (tekst != null) el.textContent = tekst;
    return el;
  }

  document.querySelectorAll(".periode-graf").forEach(function (boks) {
    var kilde = boks.getAttribute("data-kilde");
    var H = +boks.getAttribute("data-h") || 170, W = 640, TOP = 14, BUND = 22, VENSTRE = 34;
    // tegn i skærmens egen bredde, så tal og etiketter ikke bliver bittesmå på mobilen
    function bredde() { return Math.max(300, Math.round(svgBoks.clientWidth) || 640); }
    var visning = boks.getAttribute("data-visning"), data = null, nr = 0;
    var svgBoks = boks.querySelector(".pg-svg"), tip = boks.querySelector(".tip");
    var $ = function (s) { return boks.querySelector(s); };

    function hent(v, dato) {
      var url = kilde + (kilde.indexOf("?") >= 0 ? "&" : "?") + "visning=" + v + (dato ? "&dato=" + dato : "");
      var mit = ++nr;
      boks.classList.add("henter");
      fetch(url, { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (j) {
          if (mit !== nr) return;             // et nyere klik er på vej
          boks.classList.remove("henter");
          if (!j) { $("[data-titel]").textContent = "Kunne ikke hente data"; return; }
          data = j; visning = j.visning; tegn();
        })
        .catch(function () { boks.classList.remove("henter"); });
    }

    function tegn() {
      skjulTip();
      boks.querySelectorAll(".segment button").forEach(function (b) {
        b.classList.toggle("aktiv", b.getAttribute("data-v") === visning);
      });
      $("[data-titel]").textContent = data.titel;
      $("[data-sum]").textContent = "I alt " + kwh(data.total);
      $("[data-ekstra]").textContent = data.ekstra || "";
      $("[data-enhed]").textContent = data.enhed + " · tryk på en søjle for at se tallet";
      $('[data-gaa="forrige"]').disabled = !data.forrige;
      $('[data-gaa="naeste"]').disabled = !data.naeste;
      $('[data-gaa="nu"]').hidden = data.er_nu;

      W = sidstBredde = bredde();
      var p = data.punkter, n = Math.max(p.length, 1);
      // pæn skala (1-2-2,5-5-10) med et minimum, så en tom eller lille graf ikke ser forkert ud
      var mindst = { dag: 0.5, uge: 2, maaned: 2, vinter: 20 }[visning] || 1;
      var maks = paen(Math.max.apply(null, p.map(function (x) { return x.v; }).concat([mindst])));
      var halv = maks / 2, dec = halv % 1 === 0 ? 0 : (halv * 10) % 1 === 0 ? 1 : 2;
      var bw = (W - VENSTRE) / n, hoejde = H - TOP - BUND;
      var svg = lav("svg", { "class": "graf", viewBox: "0 0 " + W + " " + H, role: "img" });
      [0, 0.5, 1].forEach(function (f) {
        var y = TOP + hoejde * (1 - f);
        svg.appendChild(lav("line", { "class": "akse", x1: VENSTRE, x2: W, y1: y, y2: y }));
        svg.appendChild(lav("text", { x: VENSTRE - 4, y: y + 3, "text-anchor": "end" }, dk(maks * f, dec)));
      });
      if (!data.total)
        svg.appendChild(lav("text", { "class": "tom", x: VENSTRE + (W - VENSTRE) / 2, y: TOP + hoejde / 2, "text-anchor": "middle" },
          "Intet forbrug i perioden"));
      p.forEach(function (pt, i) {
        var bh = Math.max(hoejde * pt.v / maks, pt.v > 0 ? 1 : 0);
        svg.appendChild(lav("rect", { "class": "s" + (pt.nu ? " nu" : ""), "data-i": i, x: VENSTRE + i * bw + bw * 0.15,
          y: H - BUND - bh, width: bw * 0.7, height: bh, rx: 2 }));
        // usynligt felt i hele søjlens højde, så små søjler også er nemme at ramme med en finger
        svg.appendChild(lav("rect", { "class": "hit", "data-i": i, x: VENSTRE + i * bw, y: TOP, width: bw, height: hoejde + BUND }));
        if (i % data.hver === 0)
          svg.appendChild(lav("text", { x: VENSTRE + i * bw + bw / 2, y: H - 7, "text-anchor": "middle" }, pt.l));
      });
      svgBoks.innerHTML = "";
      svgBoks.appendChild(svg);
    }

    function visTip(i) {
      var pt = data.punkter[i], svg = svgBoks.querySelector("svg");
      boks.querySelectorAll("rect.s.valgt").forEach(function (r) { r.classList.remove("valgt"); });
      var bar = svg.querySelector('rect.s[data-i="' + i + '"]');
      bar.classList.add("valgt");
      tip.innerHTML = "";
      var t = document.createElement("strong"); t.textContent = pt.t; tip.appendChild(t);
      var v = document.createElement("div"); v.className = "tal-tip"; v.textContent = kwh(pt.v); tip.appendChild(v);
      if (pt.x) { var x = document.createElement("div"); x.textContent = pt.x; tip.appendChild(x); }
      if (pt.ned) {
        var b = document.createElement("button");
        b.type = "button"; b.className = "lille";
        b.textContent = pt.ned[0] === "dag" ? "Vis døgnet time for time ›" : "Vis måneden dag for dag ›";
        b.addEventListener("click", function (e) { e.stopPropagation(); hent(pt.ned[0], pt.ned[1]); });
        tip.appendChild(b);
      }
      tip.hidden = false;
      var bb = boks.getBoundingClientRect(), rb = bar.getBoundingClientRect(), sb = svg.getBoundingClientRect();
      var midt = rb.left + rb.width / 2 - bb.left;
      var top = Math.min(rb.top, sb.top + sb.height - BUND * sb.height / H) - bb.top;
      var halv = tip.offsetWidth / 2;
      var left = Math.max(halv + 2, Math.min(bb.width - halv - 2, midt));
      tip.style.left = left + "px";
      tip.style.top = top + "px";
      tip.style.setProperty("--pil", (midt - left + halv) + "px");
    }
    function skjulTip() {
      tip.hidden = true;
      boks.querySelectorAll("rect.s.valgt").forEach(function (r) { r.classList.remove("valgt"); });
    }

    svgBoks.addEventListener("click", function (e) {
      var i = e.target.getAttribute && e.target.getAttribute("data-i");
      if (i == null) { skjulTip(); return; }
      if (!tip.hidden && boks.querySelector('rect.s.valgt[data-i="' + i + '"]')) { skjulTip(); return; }
      visTip(+i);
    });
    document.addEventListener("click", function (e) { if (!boks.contains(e.target)) skjulTip(); });

    boks.querySelectorAll(".segment button").forEach(function (b) {
      b.addEventListener("click", function () {
        // behold den viste periode: fx fra en uge til den måned ugen ligger i
        hent(b.getAttribute("data-v"), data && !data.er_nu ? data.dato : "");
      });
    });
    function gaa(hvor) {
      if (hvor === "nu") return hent(visning, "");
      if (data && data[hvor]) hent(visning, data[hvor]);
    }
    boks.querySelectorAll("[data-gaa]").forEach(function (b) {
      b.addEventListener("click", function () { gaa(b.getAttribute("data-gaa")); });
    });

    // swipe til venstre = næste periode, til højre = forrige
    var sx = null, sy = null;
    svgBoks.addEventListener("touchstart", function (e) {
      sx = e.touches[0].clientX; sy = e.touches[0].clientY;
    }, { passive: true });
    svgBoks.addEventListener("touchend", function (e) {
      if (sx == null) return;
      var dx = e.changedTouches[0].clientX - sx, dy = e.changedTouches[0].clientY - sy;
      sx = null;
      if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) gaa(dx < 0 ? "naeste" : "forrige");
    }, { passive: true });

    var sidstBredde = 0;
    window.addEventListener("resize", function () {
      if (data && Math.abs(bredde() - sidstBredde) > 20) { sidstBredde = bredde(); tegn(); }
    });
    hent(visning, "");
  });

  // Til/Fra-mærkerne ved e-mail-valgene følger afkrydsningen
  document.querySelectorAll("label.valg input[type=checkbox]").forEach(function (c) {
    c.addEventListener("change", function () {
      c.parentNode.querySelector(".til-fra").textContent = c.checked ? "Til" : "Fra";
    });
  });
})();

// Faner mellem bådene på Min side (kun når man har flere målere) og automatisk gem af e-mail-valg.
(function () {
  var faner = document.querySelector(".baad-faner");
  if (faner) {
    var knapper = faner.querySelectorAll("[data-fane]");
    function vaelg(id) {
      knapper.forEach(function (b) {
        var valgt = b.getAttribute("data-fane") === id;
        b.classList.toggle("aktiv", valgt);
        b.setAttribute("aria-selected", valgt);
      });
      document.querySelectorAll("[data-fane-indhold]").forEach(function (k) {
        k.hidden = k.getAttribute("data-fane-indhold") !== id;
      });
      try { localStorage.setItem("elmaaler-fane", id); } catch (e) {}
      window.dispatchEvent(new Event("resize"));     // grafen i den viste fane tegnes i rigtig bredde
    }
    knapper.forEach(function (b) {
      b.addEventListener("click", function () { vaelg(b.getAttribute("data-fane")); });
    });
    var gemt = null;
    try { gemt = localStorage.getItem("elmaaler-fane"); } catch (e) {}
    var findes = gemt && faner.querySelector('[data-fane="' + gemt + '"]');
    faner.hidden = false;
    vaelg(findes ? gemt : knapper[0].getAttribute("data-fane"));
  }

  document.querySelectorAll("form[data-autogem]").forEach(function (form) {
    var knap = form.querySelector("[data-gem-knap]"), skilt = document.querySelector("[data-gemt]"), timer = null;
    if (knap) knap.hidden = true;
    form.addEventListener("change", function () {
      fetch(form.action, { method: "POST", body: new FormData(form), credentials: "same-origin",
                           headers: { "X-Autogem": "1" } })
        .then(function (r) {
          if (!r.ok) throw new Error();
          skilt.textContent = "Gemt ✓"; skilt.className = "gemt";
        })
        .catch(function () {
          skilt.textContent = "Kunne ikke gemme – prøv igen"; skilt.className = "gemt fejl";
          if (knap) knap.hidden = false;
        })
        .then(function () {
          skilt.hidden = false;
          clearTimeout(timer);
          timer = setTimeout(function () { skilt.hidden = true; }, 2500);
        });
    });
  });
})();

// Sortering af tabeller på havnekontorets og systemadministratorens sider: tryk på en kolonneoverskrift.
// 1. tryk stigende, 2. tryk faldende, 3. tryk tilbage til den oprindelige rækkefølge. Huskes mens fanen er åben.
// En celle (eller et element i den) kan angive sin sorteringsværdi med data-sort; ellers læses teksten
// (danske tal "1.234,5 kr", datoer "21-11-2026 14:30", målernumre og placeringer sorteres "naturligt").
// Tabeller med data-ikke-sorter (fx redigeringsformularer) springes over.
(function () {
  if (!/^\/(kontor|system)(\/|$)/.test(location.pathname)) return;
  var talRe = /^-?\d[\d.]*(,\d+)?\s*(kr|kwh|w|a|v|hz|%)?$/i;
  var datoRe = /^(\d{2})-(\d{2})-(\d{4})(?:\s+(\d{2}):(\d{2}))?/;

  function noegle(td) {
    if (!td) return null;
    // En celle med kun en grå pladsholder ("ledig", "ikke afregnet") tæller som tom
    if (td.children.length === 1 && td.children[0].classList.contains("muted") &&
        td.textContent.trim() === td.children[0].textContent.trim()) return null;
    var el = td.hasAttribute("data-sort") ? td : td.querySelector("[data-sort]");
    var v;
    if (el) v = el.getAttribute("data-sort");
    else {
      var inp = td.querySelector("input:not([type=hidden]), select, textarea");
      if (inp && inp.type === "checkbox") return inp.checked ? 1 : 0;
      v = inp ? inp.value : td.textContent;
    }
    v = (v || "").replace(/\s+/g, " ").trim();
    if (v === "" || v === "–" || v === "-") return null;
    if (talRe.test(v)) return parseFloat(v.replace(/[^\d,-]/g, "").replace(",", "."));
    var d = datoRe.exec(v);
    if (d) return Number(d[3] + d[2] + d[1] + (d[4] || "00") + (d[5] || "00"));
    if (!isNaN(v)) return Number(v);
    return v.toLowerCase();
  }
  function sammenlign(a, b) {
    if (typeof a === "number" && typeof b === "number") return a - b;
    return String(a).localeCompare(String(b), "da", { numeric: true, sensitivity: "base" });
  }

  document.querySelectorAll("table").forEach(function (tabel, nr) {
    var hoved = tabel.tHead && tabel.tHead.rows[0], krop = tabel.tBodies[0];
    if (!hoved || !krop || tabel.hasAttribute("data-ikke-sorter")) return;
    var raekker = Array.prototype.slice.call(krop.rows);
    // Rækker med en overskriftscelle (fx "I alt") bliver stående nederst
    var data = raekker.filter(function (tr) { return !tr.querySelector("th"); });
    if (data.length < 2) return;
    var faste = raekker.filter(function (tr) { return data.indexOf(tr) < 0; });
    var lager = "elmaaler-sort:" + location.pathname + ":" + (tabel.id || nr);
    var ths = Array.prototype.slice.call(hoved.cells);

    function sorter(kol, retning) {
      ths.forEach(function (th) { th.removeAttribute("aria-sort"); });
      var liste = data.slice();
      if (retning) {
        ths[kol].setAttribute("aria-sort", retning === 1 ? "ascending" : "descending");
        var n = liste.map(function (tr, i) { return { tr: tr, i: i, k: noegle(tr.cells[kol]) }; });
        n.sort(function (a, b) {
          if (a.k === null || b.k === null) return (a.k === null) - (b.k === null) || a.i - b.i;  // tomme altid nederst
          return sammenlign(a.k, b.k) * retning || a.i - b.i;
        });
        liste = n.map(function (x) { return x.tr; });
      }
      liste.concat(faste).forEach(function (tr) { krop.appendChild(tr); });
      try {
        if (retning) sessionStorage.setItem(lager, kol + ":" + retning); else sessionStorage.removeItem(lager);
      } catch (e) {}
    }

    ths.forEach(function (th, kol) {
      if (!th.textContent.trim() || th.colSpan > 1) return;
      th.classList.add("sorterbar");
      th.tabIndex = 0;
      th.title = "Sortér efter " + th.textContent.trim();
      function klik() {
        var nu = th.getAttribute("aria-sort");
        sorter(kol, nu === "ascending" ? -1 : nu === "descending" ? 0 : 1);
      }
      th.addEventListener("click", klik);
      th.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); klik(); }
      });
    });

    var gemt = null;
    try { gemt = sessionStorage.getItem(lager); } catch (e) {}
    if (gemt) {
      var p = gemt.split(":"), k = Number(p[0]);
      if (ths[k] && ths[k].classList.contains("sorterbar")) sorter(k, Number(p[1]));
    }
  });
})();

// Elpris på Min side: tryk på en søjle viser tid og pris (teksten står i søjlens <title>)
(function () {
  document.querySelectorAll("svg.elpris-graf").forEach(function (svg) {
    var ud = svg.parentNode.querySelector(".elpris-valgt");
    svg.addEventListener("click", function (ev) {
      var r = ev.target.closest("rect");
      if (!r || !ud) return;
      svg.querySelectorAll("rect.valgt").forEach(function (x) { x.classList.remove("valgt"); });
      r.classList.add("valgt");
      ud.textContent = r.querySelector("title").textContent;
    });
  });
})();

// App på telefonen (PWA): service worker + »Hent appen«-boksen (_installer.html)
(function () {
  if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost")) {
    navigator.serviceWorker.register("/sw.js").catch(function () {});
  }
  var boks = document.querySelector("[data-app-installer]");
  if (!boks) return;
  var installeret = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  var ikkeNu = false;
  try { ikkeNu = Number(localStorage.getItem("app-ikke-nu") || 0) > Date.now(); } catch (e) {}
  if (installeret || ikkeNu) return;
  var ua = navigator.userAgent;
  var ios = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  var vis = function (sel) { boks.querySelector(sel).hidden = false; boks.hidden = false; };
  if (ios) vis("[data-app-ios]");
  var udskudt = null;
  window.addEventListener("beforeinstallprompt", function (ev) {
    ev.preventDefault();
    udskudt = ev;
    if (!/Android|Mobi/.test(ua)) return;          // kun telefoner – ikke pc'en
    vis("[data-app-android]");
    boks.querySelector("[data-app-installer-knap]").hidden = false;
  });
  boks.querySelector("[data-app-installer-knap]").addEventListener("click", function () {
    if (!udskudt) return;
    udskudt.prompt();
    udskudt.userChoice.then(function () { boks.hidden = true; udskudt = null; });
  });
  boks.querySelector("[data-app-ikke-nu]").addEventListener("click", function () {
    try { localStorage.setItem("app-ikke-nu", String(Date.now() + 30 * 86400000)); } catch (e) {}   // spørg igen om 30 dage
    boks.hidden = true;
  });
  window.addEventListener("appinstalled", function () { boks.hidden = true; });
})();

// Eksempel uden login (/demo): formularer sender intet – vis i stedet en kort besked. Visningsskift (data-demo-ok) er tilladt.
(function () {
  if (!document.body.hasAttribute("data-demo")) return;
  var boks = null, timer = null;
  document.addEventListener("submit", function (e) {
    if (e.target.hasAttribute("data-demo-ok")) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (!boks) {
      boks = document.createElement("div"); boks.className = "demo-besked"; boks.setAttribute("role", "status");
      boks.innerHTML = 'Dette er kun et eksempel – her gemmes ikke noget. <a href="/login">Log ind</a> for at bruge det på din egen båd.';
      document.body.appendChild(boks);
    }
    boks.hidden = false; clearTimeout(timer);
    timer = setTimeout(function () { boks.hidden = true; }, 4000);
  }, true);
})();
