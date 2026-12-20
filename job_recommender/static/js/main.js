/* JobNexa AI site-wide interactivity.
   Everything is progressive: with JavaScript off every link and form still works the normal way,
   and the server re-validates and saves everything. This file adds:
   - toasts for flash messages, a custom confirm dialog, dark mode, back-to-top, page progress bar
   - forms marked data-ajax are sent in the background and the page section refreshes in place
   - live job search with autocomplete, auto-applying filters, client-side table search and sorting
   - animated numbers / bars / reveal-on-scroll, copy-link, character counters, unsaved-change warning
   - live preview and toggleable skill chips on the recruiter job form */
(function () {
  "use strict";
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ------------------------------------------------------------------ toasts */
  var ICONS = { success: "✓", error: "!", info: "i", warning: "!" };
  function toast(text, category) {
    var box = $("#toasts");
    if (!box || !text) { return; }
    category = category || "info";
    var t = document.createElement("div");
    t.className = "toast toast-" + category;
    t.setAttribute("role", category === "error" ? "alert" : "status");
    t.innerHTML = '<span class="toast-icon"></span><span class="toast-text"></span><button class="toast-x" aria-label="Dismiss">×</button><span class="toast-timer"></span>';
    t.querySelector(".toast-icon").textContent = ICONS[category] || "i";
    t.querySelector(".toast-text").textContent = text;
    box.appendChild(t);
    requestAnimationFrame(function () { t.classList.add("in"); });
    var life = category === "error" ? 7000 : 4500;
    t.querySelector(".toast-timer").style.animationDuration = life + "ms";
    var close = function () { t.classList.remove("in"); t.classList.add("out"); setTimeout(function () { t.remove(); }, 300); };
    var timer = setTimeout(close, life);
    t.addEventListener("mouseenter", function () { clearTimeout(timer); t.classList.add("paused"); });
    t.addEventListener("mouseleave", function () { t.classList.remove("paused"); timer = setTimeout(close, 2000); });
    t.querySelector(".toast-x").addEventListener("click", close);
  }
  window.careerToast = toast;
  // Server flash messages become toasts (the static list stays for no-JS visitors)
  $$(".flashes .flash").forEach(function (f) {
    var cat = (f.className.match(/flash-(\w+)/) || [])[1] || "info";
    var btn = f.querySelector(".flash-close");
    if (btn) { btn.remove(); }
    toast(f.textContent.trim(), cat);
  });
  var flashes = $(".flashes");
  if (flashes && $("#toasts")) { flashes.remove(); }

  /* ------------------------------------------------------------------ top progress bar */
  var bar = $("#top-progress");
  function progress(on) {
    if (!bar) { return; }
    if (on) { bar.className = "top-progress run"; }
    else { bar.className = "top-progress done"; setTimeout(function () { bar.className = "top-progress"; }, 400); }
  }
  window.addEventListener("beforeunload", function () { progress(true); });
  window.addEventListener("pageshow", function () { progress(false); });

  /* ------------------------------------------------------------------ theme */
  var themeBtn = $("#theme-toggle");
  function currentTheme() {
    return document.documentElement.dataset.theme ||
      (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  }
  function paintThemeBtn() { if (themeBtn) { themeBtn.textContent = currentTheme() === "dark" ? "☀️" : "🌙"; } }
  if (themeBtn) {
    paintThemeBtn();
    themeBtn.addEventListener("click", function () {
      var next = currentTheme() === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem("jobnexa-theme", next); } catch (e) { /* private mode */ }
      paintThemeBtn();
    });
  }

  /* ------------------------------------------------------------------ nav */
  var toggle = $("#nav-toggle"), menu = $("#nav-menu");
  if (toggle && menu) {
    toggle.addEventListener("click", function () {
      var open = menu.classList.toggle("open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
      toggle.textContent = open ? "✕" : "☰";
    });
    menu.addEventListener("click", function (e) {
      if (e.target.tagName === "A") { menu.classList.remove("open"); toggle.setAttribute("aria-expanded", "false"); toggle.textContent = "☰"; }
    });
  }
  var header = $(".nav"), toTop = $("#to-top");
  window.addEventListener("scroll", function () {
    var y = window.scrollY;
    if (header) { header.classList.toggle("scrolled", y > 10); }
    if (toTop) { toTop.hidden = y < 500; }
  }, { passive: true });
  if (toTop) { toTop.addEventListener("click", function () { window.scrollTo({ top: 0, behavior: reduceMotion ? "auto" : "smooth" }); }); }

  // Home page: highlight "How It Works" in the nav while that section is on screen
  var how = $("#how-it-works"), howLink = $('[data-nav="how-it-works"]'), homeLink = $('[data-nav="home"]');
  if (how && howLink && "IntersectionObserver" in window) {
    new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        howLink.classList.toggle("active", en.isIntersecting);
        if (homeLink) { homeLink.classList.toggle("active", !en.isIntersecting); }
      });
    }, { rootMargin: "-40% 0px -50% 0px" }).observe(how);
  }

  /* ------------------------------------------------------------------ confirm dialog */
  var dialog = $("#confirm-dialog");
  function confirmBox(text) {
    return new Promise(function (resolve) {
      if (!dialog || typeof dialog.showModal !== "function") { resolve(window.confirm(text)); return; }
      $("#confirm-text").textContent = text;
      dialog.returnValue = "";
      dialog.showModal();
      $("#confirm-ok").focus();
      dialog.addEventListener("close", function done() {
        dialog.removeEventListener("close", done);
        resolve(dialog.returnValue === "ok");
      });
    });
  }

  /* ------------------------------------------------------------------ in-place page refresh */
  function swapMain(html, keepScroll) {
    var doc = new DOMParser().parseFromString(html, "text/html");
    var fresh = doc.querySelector("main"), main = $("main");
    if (!fresh || !main) { return false; }
    var y = window.scrollY;
    Array.prototype.forEach.call(doc.querySelectorAll(".flashes .flash"), function (f) {
      var cat = (f.className.match(/flash-(\w+)/) || [])[1] || "info";
      var x = f.querySelector(".flash-close"); if (x) { x.remove(); }
      toast(f.textContent.trim(), cat);
    });
    main.innerHTML = fresh.innerHTML;
    if (doc.title) { document.title = doc.title; }
    enhance(main);
    if (keepScroll) { window.scrollTo(0, y); }
    return true;
  }
  function samePage(url) {
    var u = new URL(url, location.href);
    return u.pathname === location.pathname;
  }
  function softGet(url, push) {
    progress(true);
    return fetch(url, { headers: { Accept: "text/html" }, credentials: "same-origin" })
      .then(function (r) { return r.text().then(function (t) { return { ok: r.ok, html: t }; }); })
      .then(function (res) {
        progress(false);
        if (!swapMain(res.html, true)) { location.assign(url); return; }
        if (push) { history.pushState({ soft: true }, "", url); }
      })
      .catch(function () { progress(false); location.assign(url); });
  }
  window.addEventListener("popstate", function () { softGet(location.href, false); });

  /* ------------------------------------------------------------------ background (AJAX) forms */
  function optimistic(form) {
    var kind = form.dataset.optimistic, btn = form.querySelector('[type="submit"], button:not([type])');
    if (kind === "save" && btn) {
      var on = !btn.classList.contains("is-saved");
      btn.classList.toggle("is-saved", on);
      btn.classList.add("pop");
      setTimeout(function () { btn.classList.remove("pop"); }, 400);
      if (btn.classList.contains("heart")) { btn.textContent = on ? "♥" : "♡"; btn.setAttribute("aria-pressed", on); }
    }
  }
  function sendForm(form, submitter) {
    if (form.dataset.busy) { return; }
    form.dataset.busy = "1";
    var btn = submitter || form.querySelector('[type="submit"], button:not([type])');
    if (btn) { btn.classList.add("loading"); btn.disabled = true; }
    optimistic(form);
    progress(true);
    var data = new FormData(form);
    if (submitter && submitter.name) { data.append(submitter.name, submitter.value); }
    fetch(form.action, { method: "POST", body: data, credentials: "same-origin",
                         headers: { "X-Ajax": "1", Accept: "application/json" } })
      .then(function (r) {
        var type = r.headers.get("Content-Type") || "";
        if (type.indexOf("application/json") === -1) {
          // validation error page or similar: show it like a normal submit would
          return r.text().then(function (html) {
            progress(false);
            if (!swapMain(html, false)) { location.reload(); return; }
            var firstErr = document.querySelector("main .invalid, main form");
            if (firstErr) { firstErr.scrollIntoView({ block: "center" }); }
          });
        }
        return r.json().then(function (d) {
          (d.messages || []).forEach(function (m) { toast(m.text, m.category); });
          var target = d.redirect || location.href;
          if (form.dataset.remove) {
            var gone = form.closest(form.dataset.remove);
            if (gone) { gone.classList.add("fade-out"); }
          }
          if (samePage(target)) {
            var u = new URL(target, location.href);
            return new Promise(function (res) { setTimeout(res, form.dataset.remove ? 250 : 0); })
              .then(function () { return softGet(u.pathname + location.search, false); });
          }
          location.assign(target);
        });
      })
      .catch(function () {
        progress(false);
        toast("Could not reach the server. Your change was not saved, please try again.", "error");
        if (btn) { btn.classList.remove("loading"); btn.disabled = false; }
        delete form.dataset.busy;
      });
  }

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!(form instanceof HTMLFormElement)) { return; }
    if (form.hasAttribute("data-auth-form") || form.hasAttribute("data-upload")) { return; }   // own scripts
    var submitter = e.submitter;
    if (form.dataset.confirm && !form.dataset.confirmed) {
      e.preventDefault();
      confirmBox(form.dataset.confirm).then(function (ok) {
        if (!ok) { return; }
        form.dataset.confirmed = "1";
        if (form.hasAttribute("data-ajax") && window.fetch) { sendForm(form, submitter); delete form.dataset.confirmed; }
        else if (form.requestSubmit) { form.requestSubmit(submitter); } else { form.submit(); }
      });
      return;
    }
    delete form.dataset.confirmed;
    if (form.hasAttribute("data-ajax") && window.fetch && (form.method || "").toLowerCase() === "post") {
      e.preventDefault();
      sendForm(form, submitter);
      return;
    }
    if ((form.method || "get").toLowerCase() === "get" && form.classList.contains("filters-panel") && window.fetch) {
      e.preventDefault();
      softGet(form.action.split("?")[0] + "?" + new URLSearchParams(new FormData(form)).toString(), true);
      return;
    }
    // normal submit: loading state, no double submits
    if ((form.method || "").toLowerCase() === "post") {
      form.dataset.clean = "1";
      var b = submitter || form.querySelector('button[type="submit"]');
      if (b) {
        if (b.classList.contains("loading")) { e.preventDefault(); return; }
        b.dataset.label = b.textContent;
        if (b.dataset.loading) { b.textContent = b.dataset.loading; }
        b.classList.add("loading");
      }
    }
  });
  window.addEventListener("pageshow", function () {
    $$("button.loading").forEach(function (b) { b.classList.remove("loading"); b.disabled = false; if (b.dataset.label) { b.textContent = b.dataset.label; } });
  });

  // Changing a select (or checkbox) inside a background form saves it immediately
  document.addEventListener("change", function (e) {
    var el = e.target, form = el.form;
    if (!form) { return; }
    if (form.hasAttribute("data-ajax") && (el.tagName === "SELECT" || form.hasAttribute("data-autosave"))) {
      sendForm(form);
      return;
    }
    if (form.classList.contains("filters-panel") && (el.tagName === "SELECT" || /checkbox|radio/.test(el.type))) {
      form.requestSubmit ? form.requestSubmit() : form.submit();
    }
  });
  // typing in a filter panel's text boxes applies the filter after a short pause
  var filterTimer;
  document.addEventListener("input", function (e) {
    var el = e.target, form = el.form;
    if (!form || !form.classList.contains("filters-panel") || !/text|search/.test(el.type)) { return; }
    clearTimeout(filterTimer);
    filterTimer = setTimeout(function () {
      var pos = el.selectionStart, name = el.name;
      (form.requestSubmit ? form.requestSubmit() : form.submit());
      setTimeout(function () {    // keep typing where you were after the section refreshes
        var again = document.querySelector('form.filters-panel [name="' + name + '"]');
        if (again) { again.focus(); try { again.setSelectionRange(pos, pos); } catch (err) { /* number inputs */ } }
      }, 350);
    }, 500);
  });

  /* ------------------------------------------------------------------ live job search */
  function liveSearch(form) {
    var target = $(form.dataset.liveSearch);
    if (!target || !window.fetch) { return; }
    var latest = 0, timer;
    function run(push, page) {
      var params = new URLSearchParams(new FormData(form));
      if (page) { params.set("page", page); }
      var qs = params.toString();
      var ticket = ++latest;
      target.classList.add("is-loading");
      fetch(form.action + "?" + qs + "&partial=1", { credentials: "same-origin" })
        .then(function (r) { return r.text(); })
        .then(function (html) {
          if (ticket !== latest) { return; }
          target.innerHTML = html;
          target.classList.remove("is-loading");
          enhance(target);
          if (push) { history.replaceState(null, "", form.action + (qs ? "?" + qs : "")); }
        })
        .catch(function () { target.classList.remove("is-loading"); });
    }
    form.addEventListener("submit", function (e) { e.preventDefault(); run(true); });
    form.addEventListener("input", function (e) {
      if (e.target.type === "search" || e.target.type === "text") { clearTimeout(timer); timer = setTimeout(function () { run(true); }, 300); }
    });
    form.addEventListener("change", function (e) { if (e.target.type !== "search" && e.target.type !== "text") { run(true); } });
    target.addEventListener("click", function (e) {
      var a = e.target.closest("[data-page-link]");
      if (a) {
        e.preventDefault();
        run(true, new URL(a.href).searchParams.get("page"));
        form.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth" });
      }
    });
    document.addEventListener("click", function (e) {
      var c = e.target.closest("[data-clear-filters]");
      if (!c) { return; }
      e.preventDefault();
      form.reset();
      $$("input[type=search], input[type=text]", form).forEach(function (i) { i.value = ""; });
      $$("select", form).forEach(function (s) { s.selectedIndex = 0; });
      $$('input[type=radio][value=""]', form).forEach(function (r) { r.checked = true; });
      run(true);
    });
  }
  $$("form[data-live-search]").forEach(liveSearch);

  /* ------------------------------------------------------------------ autocomplete */
  function autocomplete(input) {
    var list = document.createElement("ul");
    list.className = "ac-list"; list.hidden = true; list.setAttribute("role", "listbox");
    input.parentNode.appendChild(list);
    input.setAttribute("aria-autocomplete", "list");
    var active = -1, timer, items = [];
    function close() { list.hidden = true; active = -1; }
    function pick(i) {
      if (!items[i]) { return; }
      input.value = items[i].label;
      close();
      input.dispatchEvent(new Event("input", { bubbles: true }));
    }
    function paint() {
      list.innerHTML = "";
      items.forEach(function (it, i) {
        var li = document.createElement("li");
        li.setAttribute("role", "option");
        li.className = i === active ? "active" : "";
        li.innerHTML = "<span></span><small></small>";
        li.firstChild.textContent = it.label; li.lastChild.textContent = it.kind;
        li.addEventListener("mousedown", function (e) { e.preventDefault(); pick(i); });
        list.appendChild(li);
      });
      list.hidden = !items.length;
    }
    input.addEventListener("input", function (e) {
      if (!e.isTrusted) { return; }
      clearTimeout(timer);
      var v = input.value.trim();
      if (v.length < 2) { items = []; paint(); return; }
      timer = setTimeout(function () {
        fetch(input.dataset.suggest + "?q=" + encodeURIComponent(v)).then(function (r) { return r.json(); })
          .then(function (d) { items = d; active = -1; paint(); }).catch(function () {});
      }, 150);
    });
    input.addEventListener("keydown", function (e) {
      if (list.hidden) { return; }
      if (e.key === "ArrowDown") { active = (active + 1) % items.length; paint(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { active = (active - 1 + items.length) % items.length; paint(); e.preventDefault(); }
      else if (e.key === "Enter" && active > -1) { pick(active); e.preventDefault(); }
      else if (e.key === "Escape") { close(); }
    });
    input.addEventListener("blur", function () { setTimeout(close, 100); });
    if (input.form) { input.form.addEventListener("submit", close); }
    document.addEventListener("click", function (e) { if (!input.parentNode.contains(e.target)) { close(); } });
  }
  $$("input[data-suggest]").forEach(autocomplete);

  // "/" focuses the search box
  document.addEventListener("keydown", function (e) {
    if (e.key !== "/" || /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { return; }
    var box = $("[data-hotkey='/']") || $(".hero input[type=search], .hero input[name=q]");
    if (box) { e.preventDefault(); box.focus(); box.select(); }
  });

  /* ------------------------------------------------------------------ per-section enhancements
     (run on load and again on every piece of HTML swapped in) */
  function countUp(el) {
    var raw = el.textContent.trim(), m = raw.match(/^(\d+(?:\.\d+)?)(%?)$/);
    if (!m || el.dataset.counted) { return; }
    el.dataset.counted = "1";
    var end = parseFloat(m[1]), suffix = m[2], dec = (m[1].split(".")[1] || "").length;
    if (reduceMotion || end === 0) { return; }
    var start = null, dur = Math.min(1200, 400 + end * 15);
    function step(ts) {
      if (!start) { start = ts; }
      var p = Math.min(1, (ts - start) / dur), eased = 1 - Math.pow(1 - p, 3);
      el.textContent = (end * eased).toFixed(dec) + suffix;
      if (p < 1) { requestAnimationFrame(step); } else { el.textContent = raw; }
    }
    el.textContent = "0" + suffix;
    requestAnimationFrame(step);
  }
  function enhance(root) {
    root = root || document;
    var io = "IntersectionObserver" in window && !reduceMotion ? new IntersectionObserver(function (entries, obs) {
      entries.forEach(function (en) {
        if (!en.isIntersecting) { return; }
        var el = en.target;
        el.classList.add("visible");
        if (el.matches(".stat-n, .match, .ring-n, .count-up")) { countUp(el); }
        if (el.matches(".bar .fill")) { el.style.width = el.dataset.w; }
        obs.unobserve(el);
      });
    }, { threshold: 0, rootMargin: "0px 0px -30px 0px" }) : null;

    $$(".stat-n, .match, .ring-n, .count-up", root).forEach(function (el) {
      if (el.matches(".match")) {      // only the number part animates
        var first = el.firstChild;
        if (first && first.nodeType === 3) {
          var span = document.createElement("span"); span.className = "count-up"; span.textContent = first.textContent.trim();
          el.replaceChild(span, first); el = span;
        } else { return; }
      }
      if (io) { io.observe(el); } else { countUp(el); }
    });
    $$(".bar .fill", root).forEach(function (f) {
      if (!io || f.dataset.w) { return; }
      f.dataset.w = f.style.width; f.style.width = "0";
      io.observe(f);
    });
    $$(".card, .reveal", root).forEach(function (el, i) {
      if (!io || el.closest(".flashes") || el.classList.contains("visible")) { return; }
      el.classList.add("reveal"); el.style.transitionDelay = Math.min(i % 6, 5) * 40 + "ms";
      io.observe(el);
    });
    // match % colour coding
    $$(".match", root).forEach(function (m) {
      var n = parseFloat(m.textContent);
      if (!isNaN(n)) { m.classList.add(n >= 70 ? "m-high" : n >= 45 ? "m-mid" : "m-low"); }
    });
    // whole job card is clickable (links and buttons inside still win)
    $$(".job-card[data-href]", root).forEach(function (c) {
      c.addEventListener("click", function (e) { if (!e.target.closest("a, button, form, input")) { location.href = c.dataset.href; } });
    });
    // select inside background forms auto-saves, so its Save button is not needed
    $$("form[data-ajax]", root).forEach(function (f) {
      if (f.querySelector("select") && f.querySelectorAll("select, input:not([type=hidden])").length === 1) {
        var b = f.querySelector('button[type="submit"], button:not([type])');
        if (b) { b.classList.add("js-hidden"); }
        f.classList.add("autosave");
      }
      if (f.closest(".notif, .msg-card") && /delete/.test(f.action)) { f.dataset.remove = ".notif, .msg-card"; }
      if (/toggle_save|\/save$/.test(f.action) && !f.dataset.optimistic) { f.dataset.optimistic = "save"; }
    });
    // grid / list toggle remembers the choice
    var grid = $("[data-view-target]", root);
    if (grid) {
      var view = "grid";
      try { view = localStorage.getItem("jobnexa-view") || "grid"; } catch (e) { /* ignore */ }
      grid.classList.toggle("as-list", view === "list");
      $$("[data-view]", root).forEach(function (b) {
        b.classList.toggle("active", b.dataset.view === view);
        b.addEventListener("click", function () {
          grid.classList.toggle("as-list", b.dataset.view === "list");
          $$("[data-view]", root).forEach(function (o) { o.classList.toggle("active", o === b); });
          try { localStorage.setItem("jobnexa-view", b.dataset.view); } catch (e) { /* ignore */ }
        });
      });
    }
    // character counters
    $$("textarea[data-counter], input[data-counter]", root).forEach(function (t) {
      if (t.dataset.counterOn) { return; }
      t.dataset.counterOn = "1";
      var c = document.createElement("small"); c.className = "char-count";
      t.insertAdjacentElement("afterend", c);
      var max = parseInt(t.getAttribute("maxlength"), 10) || 0;
      var paint = function () { c.textContent = t.value.length + (max ? " / " + max : "") + " characters"; c.classList.toggle("near", max && t.value.length > max * 0.9); };
      t.addEventListener("input", paint); paint();
    });
    // client-side table / card filters
    $$("[data-filter]", root).forEach(function (input) {
      if (input.dataset.on) { return; }
      input.dataset.on = "1";
      input.addEventListener("input", function () {
        var term = input.value.trim().toLowerCase(), shown = 0;
        $$(input.dataset.filter).forEach(function (row) {
          var hit = row.textContent.toLowerCase().indexOf(term) !== -1;
          row.hidden = !hit; if (hit) { shown++; }
        });
        input.classList.toggle("no-hits", shown === 0 && !!term);
      });
    });
    // sortable tables: click a header
    $$("table.sortable", root).forEach(function (table) {
      $$("thead th", table).forEach(function (th, idx) {
        if (/actions/i.test(th.textContent) || th.dataset.sortOn) { return; }
        th.dataset.sortOn = "1"; th.classList.add("sortable-th"); th.tabIndex = 0; th.title = "Sort";
        var sort = function () {
          var asc = th.dataset.dir !== "asc";
          $$("thead th", table).forEach(function (o) { delete o.dataset.dir; });
          th.dataset.dir = asc ? "asc" : "desc";
          var body = table.tBodies[0];
          $$("tr", body).sort(function (a, b) {
            var x = (a.cells[idx] || {}).textContent || "", y = (b.cells[idx] || {}).textContent || "";
            var nx = parseFloat(x), ny = parseFloat(y);
            var r = (!isNaN(nx) && !isNaN(ny)) ? nx - ny : x.trim().localeCompare(y.trim());
            return asc ? r : -r;
          }).forEach(function (tr) { body.appendChild(tr); });
        };
        th.addEventListener("click", sort);
        th.addEventListener("keydown", function (e) { if (e.key === "Enter") { sort(); } });
      });
    });
    // filter the suggested-skill chips
    $$("[data-chip-filter]", root).forEach(function (input) {
      if (input.dataset.on) { return; }
      input.dataset.on = "1";
      input.addEventListener("input", function () {
        var term = input.value.trim().toLowerCase();
        $$(input.dataset.chipFilter + " .chip").forEach(function (c) { c.hidden = c.textContent.toLowerCase().indexOf(term) === -1; });
      });
    });
  }
  enhance(document);

  /* ------------------------------------------------------------------ skill chips (toggle on / off) */
  function chipList(input) { return input.value.split(",").map(function (s) { return s.trim(); }).filter(Boolean); }
  function paintChips() {
    $$(".chip:not(.skill-chip)").forEach(function (chip) {
      var input = document.getElementById(chip.dataset.target || "skills");
      if (!input) { return; }
      var on = chipList(input).map(function (s) { return s.toLowerCase(); }).indexOf(chip.dataset.skill.toLowerCase()) !== -1;
      chip.classList.toggle("on", on); chip.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }
  document.addEventListener("click", function (e) {
    var chip = e.target.closest(".chip:not(.skill-chip)");
    if (!chip) { return; }
    var input = document.getElementById(chip.dataset.target || "skills");
    if (!input) { return; }
    var list = chipList(input), low = list.map(function (s) { return s.toLowerCase(); });
    var i = low.indexOf(chip.dataset.skill.toLowerCase());
    if (i === -1) { list.push(chip.dataset.skill); } else { list.splice(i, 1); }
    input.value = list.join(", ");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    paintChips();
  });
  document.addEventListener("input", function (e) { if (e.target.id === "skills") { paintChips(); } });
  paintChips();

  /* ------------------------------------------------------------------ copy link */
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-copy]");
    if (!b) { return; }
    var text = b.dataset.copy;
    var done = function () { toast("Link copied to clipboard.", "success"); };
    if (navigator.clipboard && window.isSecureContext) { navigator.clipboard.writeText(text).then(done, function () { window.prompt("Copy this link:", text); }); }
    else { window.prompt("Copy this link:", text); }
  });

  /* ------------------------------------------------------------------ unsaved changes warning */
  $$("form[data-dirty-guard]").forEach(function (form) {
    var dirty = false;
    form.addEventListener("input", function () { dirty = true; });
    form.addEventListener("submit", function () { dirty = false; });
    window.addEventListener("beforeunload", function (e) {
      if (dirty && !form.dataset.clean) { e.preventDefault(); e.returnValue = ""; }
    });
  });

  /* ------------------------------------------------------------------ recruiter job form: live preview */
  $$("form[data-job-preview]").forEach(function (form) {
    var card = $(form.dataset.jobPreview);
    if (!card) { return; }
    var icons = {};
    try { icons = JSON.parse(form.dataset.icons || "{}"); } catch (e) { /* ignore */ }
    var val = function (n) { var f = form.elements[n]; return f ? f.value.trim() : ""; };
    var set = function (k, v) { var el = card.querySelector('[data-p="' + k + '"]'); if (el) { el.textContent = v; } };
    var fmt = function (n) { return Number(n).toLocaleString("en-US"); };
    function paint() {
      set("title", val("title") || "Job title");
      set("company", val("company") || "Company");
      set("location", val("location") || "Location");
      set("description", val("description") || "Description appears here.");
      set("category", val("category")); set("work_mode", val("work_mode")); set("job_type", val("job_type"));
      set("icon", icons[val("category")] || "💼");
      var lo = val("salary_min"), hi = val("salary_max");
      set("salary", hi ? "PKR " + fmt(lo || 0) + " – " + fmt(hi) + " / month" : "");
      set("vacancies", (val("vacancies") || "1") + (val("vacancies") === "1" || !val("vacancies") ? " vacancy" : " vacancies"));
      var box = card.querySelector('[data-p="skills"]');
      box.innerHTML = "";
      var rows = form.querySelectorAll('#skill-rows tr');
      Array.prototype.forEach.call(rows, function (tr) {
        var n = tr.querySelector('[name="skill_name"]'), imp = tr.querySelector('[name="skill_importance"]');
        if (!n || !n.value.trim()) { return; }
        var p = document.createElement("span");
        p.className = "pill imp-" + (imp ? imp.value.toLowerCase() : "required");
        p.textContent = n.value.trim() + (imp && imp.value !== "Required" ? " · " + imp.value : "");
        box.appendChild(p);
      });
      if (!rows.length && form.elements.required_skills) {
        chipList(form.elements.required_skills).forEach(function (s) {
          var p = document.createElement("span"); p.className = "pill"; p.textContent = s; box.appendChild(p);
        });
      }
      var lo2 = parseInt(lo, 10), hi2 = parseInt(hi, 10), sm = form.elements.salary_max;
      if (sm) { sm.setCustomValidity(hi2 && lo2 && hi2 < lo2 ? "The maximum cannot be below the minimum." : ""); }
    }
    form.addEventListener("input", paint); form.addEventListener("change", paint);
    paint();
  });

  /* ------------------------------------------------------------------ recruiter sidebar (mobile) */
  document.addEventListener("click", function (e) {
    var t = e.target.closest("[data-toggle-side]"), side = $("#rec-side");
    if (t && side) { side.classList.toggle("open"); t.setAttribute("aria-expanded", side.classList.contains("open")); }
  });

  /* ------------------------------------------------------------------ company logo + live company preview */
  var logoInput = $("#logo-input");
  if (logoInput) {
    logoInput.addEventListener("change", function () {
      var f = logoInput.files[0], name = $("#logo-name"), img = $("#logo-preview"), init = $("#logo-initial");
      if (!f) { return; }
      if (f.size > 2 * 1048576) { name.textContent = "Too large (" + (f.size / 1048576).toFixed(1) + " MB). Limit is 2 MB."; logoInput.value = ""; return; }
      if (!/^image\/(png|jpeg|gif|webp)$/.test(f.type)) { name.textContent = "Use a PNG, JPG, GIF or WebP image."; logoInput.value = ""; return; }
      name.textContent = f.name;
      if (img) { img.src = URL.createObjectURL(f); img.hidden = false; }
      if (init) { init.hidden = true; }
    });
  }
  $$("form[data-company-preview]").forEach(function (form) {
    var card = $(form.dataset.companyPreview);
    if (!card) { return; }
    var paint = function () {
      ["company_name", "industry", "company_size", "about", "location", "company_email", "company_phone", "website"].forEach(function (k) {
        var el = card.querySelector('[data-p="' + k + '"]'), f = form.elements[k];
        if (el && f) { el.textContent = f.value.trim() || (k === "company_name" ? "Company name" : k === "about" ? "Your company description appears here." : "-"); }
      });
      var ini = card.querySelector('[data-p="initial"]');
      if (ini && form.elements.company_name) { ini.textContent = (form.elements.company_name.value.trim() || "C").charAt(0).toUpperCase(); }
    };
    form.addEventListener("input", paint); form.addEventListener("change", paint);
  });

  /* ------------------------------------------------------------------ animated "AI network" particles in headers */
  function particles(host) {
    if (reduceMotion || host.dataset.pOn || !window.HTMLCanvasElement) { return; }
    host.dataset.pOn = "1";
    var c = document.createElement("canvas"); c.className = "particles-canvas"; c.setAttribute("aria-hidden", "true");
    host.insertBefore(c, host.firstChild);
    var ctx = c.getContext("2d"), dpr = Math.min(window.devicePixelRatio || 1, 2), W = 0, H = 0, pts = [], running = false, raf;
    function size() {
      W = host.clientWidth; H = host.clientHeight;
      c.width = W * dpr; c.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      var n = Math.round(Math.min(70, Math.max(18, W * H / 16000)));
      pts = [];
      for (var i = 0; i < n; i++) {
        pts.push({ x: Math.random() * W, y: Math.random() * H, vx: (Math.random() - .5) * .35, vy: (Math.random() - .5) * .35,
                   r: Math.random() * 1.8 + .8, hue: Math.random() < .5 ? "125,211,252" : "196,181,253" });
      }
    }
    function frame() {
      ctx.clearRect(0, 0, W, H);
      for (var i = 0; i < pts.length; i++) {
        var p = pts[i];
        p.x += p.vx; p.y += p.vy;
        if (p.x < 0 || p.x > W) { p.vx *= -1; } if (p.y < 0 || p.y > H) { p.vy *= -1; }
        for (var j = i + 1; j < pts.length; j++) {
          var q = pts[j], dx = p.x - q.x, dy = p.y - q.y, d = dx * dx + dy * dy;
          if (d < 13000) { ctx.strokeStyle = "rgba(165,180,252," + (0.18 * (1 - d / 13000)) + ")"; ctx.lineWidth = 1;
            ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke(); }
        }
        ctx.fillStyle = "rgba(" + p.hue + ",.8)"; ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, 6.283); ctx.fill();
      }
      if (running) { raf = requestAnimationFrame(frame); }
    }
    size();
    window.addEventListener("resize", function () { size(); if (!running) { frame(); } });
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(function (en) {
        var vis = en[0].isIntersecting;
        if (vis && !running) { running = true; frame(); } else if (!vis) { running = false; cancelAnimationFrame(raf); }
      }).observe(host);
    } else { running = true; frame(); }
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) { running = false; cancelAnimationFrame(raf); } else if (!running) { running = true; frame(); }
    });
  }
  $$("[data-particles]").forEach(particles);
  document.querySelectorAll(".rec-hero").forEach(particles);

  /* ------------------------------------------------------------------ interview form (Page 22) */
  var typeRadios = $$("input[data-type-hint]");
  if (typeRadios.length) {
    var loc = $("#location"), lab = $("#location-label"), hint = $("#location-hint");
    var TYPES = {
      "Online": ["Meeting link", "https://meet.google.com/...", "Online: paste the Google Meet, Zoom or Teams link.", "url"],
      "On-site": ["Office address / room", "e.g. 2nd floor, Blue Area, Islamabad", "On-site: where the candidate should come.", "text"],
      "Phone Interview": ["Phone number", "+92 300 1234567", "Phone: the number you will call from, or the candidate should call.", "tel"]
    };
    var paintIv = function () {
      var t = (typeRadios.filter(function (r) { return r.checked; })[0] || typeRadios[0]).value, c = TYPES[t];
      lab.textContent = c[0]; loc.placeholder = c[1]; hint.textContent = c[2]; loc.type = c[3];
      var ttl = $("#ivp-title"); if (ttl) { ttl.textContent = t + " interview"; }
      var d = $("#date").value, tm = $("#time").value, when = $("#ivp-when");
      if (when) {
        var dt = d && tm ? new Date(d + "T" + tm) : null;
        when.textContent = dt && !isNaN(dt) ? dt.toLocaleString(undefined, { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }) : "Pick a date and time";
      }
      var w = $("#ivp-where"); if (w) { w.textContent = loc.value; }
      var m = $("#ivp-msg"); if (m) { m.textContent = $("#message").value; }
    };
    loc.form.addEventListener("input", paintIv); loc.form.addEventListener("change", paintIv);
    var dateIn = $("#date");
    if (dateIn && !loc.form.action.match(/edit/)) { dateIn.min = new Date().toISOString().slice(0, 10); }
    paintIv();
  }

  /* ------------------------------------------------------------------ Gemini AI panels */
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.hasAttribute || !form.hasAttribute("data-ai") || !window.fetch) { return; }
    e.preventDefault();
    e.stopImmediatePropagation();
    var panel = form.closest(".ai-panel"), out = panel.querySelector(".ai-answer"), btn = form.querySelector("button");
    btn.classList.add("loading"); btn.disabled = true;
    out.hidden = false; out.className = "ai-answer is-thinking"; out.textContent = "Thinking…";
    fetch(form.action, { method: "POST", body: new FormData(form), credentials: "same-origin",
                         headers: { "X-Ajax": "1", Accept: "application/json" } })
      .then(function (r) { if (!r.ok) { throw new Error("HTTP " + r.status); } return r.json(); })
      .then(function (d) {
        out.className = "ai-answer";
        out.textContent = "";
        var badge = document.createElement("span");
        badge.className = "ai-badge" + (d.source === "gemini" ? "" : " builtin");
        badge.textContent = d.source === "gemini" ? "✨ Gemini" : "JobNexa built-in advice";
        out.appendChild(badge);
        (d.text || "").split(/\n+/).forEach(function (line) {
          line = line.replace(/^\s*[*\-•]\s+/, "• ").replace(/\*\*/g, "");
          if (!line.trim()) { return; }
          var p = document.createElement("p"); p.textContent = line; out.appendChild(p);
        });
        if (d.source !== "gemini" && d.notice) {
          var n = document.createElement("p"); n.className = "small muted"; n.textContent = "Gemini is not available right now (" + d.notice + ")"; out.appendChild(n);
        }
        btn.textContent = "✨ Ask again";
      })
      .catch(function () { out.className = "ai-answer"; out.textContent = "Could not get an answer. Check your internet connection and try again."; })
      .then(function () { btn.classList.remove("loading"); btn.disabled = false; });
  }, true);

  /* ------------------------------------------------------------------ AI weights form: sliders + live total */
  $$("form[data-weights]").forEach(function (form) {
    var total = $("#w-total"), nums = $$(".w-num", form);
    var paint = function () {
      var t = nums.reduce(function (a, n) { return a + (parseInt(n.value, 10) || 0); }, 0);
      total.textContent = t; total.parentNode.classList.toggle("bad", t !== 100);
    };
    $$("[data-w-range]", form).forEach(function (r) {
      var num = document.getElementById(r.dataset.wRange);
      r.addEventListener("input", function () { num.value = r.value; paint(); });
      num.addEventListener("input", function () { r.value = num.value; paint(); });
    });
    paint();
  });

  /* ------------------------------------------------------------------ report date-range shortcuts */
  document.addEventListener("click", function (e) {
    var a = e.target.closest("[data-range]");
    if (!a) { return; }
    e.preventDefault();
    var days = parseInt(a.dataset.range, 10), to = new Date(), from = new Date(Date.now() - (days - 1) * 864e5);
    var iso = function (d) { return d.toISOString().slice(0, 10); };
    var u = new URL(location.href);
    u.searchParams.set("from", iso(from)); u.searchParams.set("to", iso(to)); u.searchParams.delete("ai");
    location.assign(u.toString());
  });

  /* ------------------------------------------------------------------ Page 31: offline + loading states */
  var offlineBar = document.createElement("div");
  offlineBar.className = "offline-bar"; offlineBar.setAttribute("role", "alert");
  offlineBar.textContent = "📡 No internet connection. You can keep reading; changes will not be saved until you are back online.";
  offlineBar.hidden = navigator.onLine !== false;
  document.body.appendChild(offlineBar);
  window.addEventListener("offline", function () { offlineBar.hidden = false; });
  window.addEventListener("online", function () { offlineBar.hidden = true; toast("You are back online.", "success"); });
  document.addEventListener("submit", function (e) {
    if (navigator.onLine === false) { e.preventDefault(); e.stopImmediatePropagation(); toast("You are offline. Connect to the internet and try again.", "error"); }
  }, true);
  if ("serviceWorker" in navigator && window.isSecureContext !== false) {
    navigator.serviceWorker.register("/sw.js").catch(function () { /* optional */ });
  }
  // a slow page shows a friendly loading screen instead of a frozen one
  var loader = document.createElement("div");
  loader.className = "page-loader"; loader.hidden = true;
  loader.innerHTML = '<div class="pl-box"><img src="/static/img/jobnexa-mark-160.png" alt=""><p>Loading…</p></div>';
  document.body.appendChild(loader);
  var loadTimer;
  var noLoader = false;
  document.addEventListener("click", function (e) {
    if (e.target.closest('a[download], a[href*=".csv"], a[href^="mailto:"], a[href^="tel:"], a[target="_blank"]')) {
      noLoader = true; setTimeout(function () { noLoader = false; }, 1500);
    }
  }, true);
  window.addEventListener("beforeunload", function () {
    if (noLoader) { return; }
    loadTimer = setTimeout(function () { loader.hidden = false; setTimeout(function () { loader.hidden = true; }, 8000); }, 700);
  });
  window.addEventListener("pageshow", function () { clearTimeout(loadTimer); loader.hidden = true; });

  /* ------------------------------------------------------------------ contact page type buttons */
  $$(".ctype").forEach(function (b) {
    b.addEventListener("click", function () {
      var sel = $("#category"); if (sel) { sel.value = b.dataset.category; }
      $$(".ctype").forEach(function (o) { o.classList.toggle("on", o === b); o.setAttribute("aria-pressed", o === b); });
      var subj = $("#subject"); if (subj) { subj.focus(); }
    });
  });
  var catSel = $("#category");
  if (catSel && $(".ctype")) {
    catSel.addEventListener("change", function () { $$(".ctype").forEach(function (o) { o.classList.toggle("on", o.dataset.category === catSel.value); }); });
  }

  /* ------------------------------------------------------------------ friendly greeting */
  var greet = $("[data-greet]");
  if (greet) {
    var h = new Date().getHours();
    greet.textContent = (h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening") + ", " + greet.dataset.greet + " 👋";
  }
})();
