/* My Profile page helpers. Everything works without this file (forms post normally and the server
   re-validates every field); this adds live filtering, form toggling, previews and upload progress. */
(function () {
  "use strict";

  // ---- Add buttons / chips reveal the form without a page reload; Cancel hides it again
  function openForm(id) {
    var box = document.getElementById(id);
    if (!box) { return false; }
    box.hidden = false;
    var form = box.querySelector("form");
    var first = box.querySelector("input:not([type=hidden]):not([type=checkbox]), select");
    box.scrollIntoView({ behavior: "smooth", block: "nearest" });
    if (first) { first.focus({ preventScroll: true }); }
    return form;
  }
  function resetForm(form) {
    if (!form) { return; }
    form.reset();
    var id = form.querySelector('input[name="item_id"]');
    if (id) { id.value = ""; }
    var title = form.querySelector("h3");
    if (title) { title.textContent = title.textContent.replace(/^Edit/, "Add"); }
    var save = form.querySelector('button[type="submit"]');
    if (save && save.textContent.trim() === "Save changes") {
      save.textContent = form.dataset.addLabel || "Add";
    }
  }
  document.querySelectorAll("[data-open-form]").forEach(function (a) {
    a.addEventListener("click", function (e) {
      var box = document.getElementById(a.dataset.openForm);
      if (!box) { return; }
      e.preventDefault();
      var form = box.querySelector("form");
      var editing = form && form.querySelector('input[name="item_id"]').value;
      if (box.hidden || editing) { resetForm(form); }
      openForm(a.dataset.openForm);
    });
  });
  document.querySelectorAll(".formbox [data-cancel]").forEach(function (a) {
    a.addEventListener("click", function (e) {
      e.preventDefault();
      var box = a.closest(".formbox");
      resetForm(box.querySelector("form"));
      box.hidden = true;
    });
  });

  // ---- Suggested skill chips fill the skill form in place
  document.querySelectorAll(".skill-chip").forEach(function (chip) {
    chip.addEventListener("click", function (e) {
      var box = document.getElementById("form-skills");
      if (!box) { return; }
      e.preventDefault();
      var form = box.querySelector("form");
      if (box.hidden || form.querySelector('input[name="item_id"]').value) { resetForm(form); }
      openForm("form-skills");
      form.querySelector("#s-name").value = chip.dataset.skill;
      var cat = form.querySelector("#s-cat");
      if (chip.dataset.category) { cat.value = chip.dataset.category; }
    });
  });

  // ---- Live skill search
  var q = document.getElementById("skill-q");
  var table = document.getElementById("skills-table");
  if (q && table) {
    q.form.addEventListener("submit", function (e) { e.preventDefault(); });
    var none = document.getElementById("skills-none");
    q.addEventListener("input", function () {
      var term = q.value.trim().toLowerCase(), shown = 0;
      table.querySelectorAll("tbody tr[data-search]").forEach(function (row) {
        var hit = row.dataset.search.toLowerCase().indexOf(term) !== -1;
        row.hidden = !hit;
        if (hit) { shown++; }
      });
      if (none) { none.hidden = shown !== 0; }
    });
    if (q.value) { q.dispatchEvent(new Event("input")); }
  }

  // ---- "Currently working / current student" greys out the end date
  var current = document.getElementById("x-current");
  var endDate = document.getElementById("x-end");
  if (current && endDate) {
    var sync = function () { endDate.disabled = current.checked; if (current.checked) { endDate.value = ""; } };
    current.addEventListener("change", sync);
    sync();
  }

  // ---- Changing the e-mail asks for the current password
  var personal = document.querySelector("form[data-email]");
  if (personal) {
    var email = personal.querySelector('input[name="email"]');
    var box = document.getElementById("pw-confirm");
    var check = function () {
      var changed = email.value.trim().toLowerCase() !== personal.dataset.email.toLowerCase();
      box.hidden = !changed;
      box.querySelector("input").required = changed;
    };
    email.addEventListener("input", check);
    check();
  }

  // ---- File pickers: show the chosen name, preview pictures, reject oversize / wrong type early
  function pickFile(inputId, nameId, maxBytes, okExt, onPick) {
    var input = document.getElementById(inputId), label = document.getElementById(nameId);
    if (!input) { return; }
    input.addEventListener("change", function () {
      var f = input.files[0];
      if (!f) { return; }
      var ext = f.name.split(".").pop().toLowerCase();
      if (okExt.indexOf(ext) === -1) {
        label.textContent = "Not allowed: ." + ext + " (use " + okExt.join(", ") + ")";
        input.value = ""; return;
      }
      if (f.size > maxBytes) {
        label.textContent = "Too large (" + (f.size / 1048576).toFixed(1) + " MB). Limit is " + (maxBytes / 1048576) + " MB.";
        input.value = ""; return;
      }
      label.textContent = f.name;
      if (onPick) { onPick(f); }
    });
  }
  pickFile("picture-input", "picture-name", 2 * 1048576, ["png", "jpg", "jpeg", "gif", "webp"], function (f) {
    var img = document.getElementById("avatar-preview"), init = document.getElementById("avatar-initials");
    if (!img) { return; }
    img.src = URL.createObjectURL(f); img.hidden = false;
    if (init) { init.hidden = true; }
  });
  pickFile("resume-input", "resume-name", 5 * 1048576, ["pdf", "doc", "docx", "rtf", "txt"]);

  // ---- Upload with a progress bar (resume and picture). Falls back to a normal submit on error.
  document.querySelectorAll("form[data-upload]").forEach(function (form) {
    if (!window.XMLHttpRequest || !window.FormData) { return; }
    form.addEventListener("submit", function (e) {
      var input = form.querySelector('input[type="file"]');
      if (!input.files.length) { return; }
      e.preventDefault();
      var bar = form.querySelector(".progress"), fill = bar && bar.querySelector(".fill");
      var msg = form.querySelector('[role="status"]');
      var btn = form.querySelector('button[type="submit"]');
      var xhr = new XMLHttpRequest();
      xhr.open("POST", form.action);
      xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
      btn.classList.add("loading");
      if (bar) { bar.hidden = false; fill.style.width = "0%"; }
      xhr.upload.addEventListener("progress", function (ev) {
        if (ev.lengthComputable && bar) {
          var pct = Math.round(ev.loaded / ev.total * 100);
          fill.style.width = pct + "%";
          if (msg) { msg.textContent = "Uploading... " + pct + "%"; }
        }
      });
      xhr.onload = function () {
        var data = null;
        try { data = JSON.parse(xhr.responseText); } catch (err) { /* not JSON */ }
        if (data && data.redirect) { window.location.assign(data.redirect); window.location.reload(); return; }
        btn.classList.remove("loading");
        if (msg) { msg.textContent = xhr.status === 413 ? "That file is too large." : "Upload failed. Please try again."; }
      };
      xhr.onerror = function () {
        btn.classList.remove("loading");
        if (msg) { msg.textContent = "Network error. Please try again."; }
      };
      xhr.send(new FormData(form));
    });
  });
})();
