/* Page 18: required-skill rows (search predefined skills, add custom ones, importance / proficiency / years). */
(function () {
  "use strict";
  var body = document.getElementById("skill-rows"), tpl = document.getElementById("skill-row-tpl");
  var search = document.getElementById("skill-search"), addBtn = document.getElementById("skill-add");
  var empty = document.getElementById("skills-empty");
  if (!body || !tpl) { return; }
  var form = body.closest("form");

  function names() {
    return Array.prototype.map.call(body.querySelectorAll('input[name="skill_name"]'), function (i) { return i.value.trim().toLowerCase(); });
  }
  function changed() {
    var have = names();
    if (empty) { empty.hidden = have.filter(Boolean).length > 0; }
    document.querySelectorAll(".skill-add-chip").forEach(function (c) {
      var on = have.indexOf(c.dataset.skill.toLowerCase()) !== -1;
      c.classList.toggle("on", on); c.setAttribute("aria-pressed", on ? "true" : "false");
    });
    form.dispatchEvent(new Event("input", { bubbles: true }));     // refresh the live preview
  }
  function addRow(name) {
    name = (name || "").trim().toLowerCase();
    if (!name) { return; }
    var existing = names().indexOf(name);
    if (existing !== -1) {
      var row = body.rows[existing];
      row.classList.add("flash-row"); setTimeout(function () { row.classList.remove("flash-row"); }, 900);
      if (window.careerToast) { window.careerToast("“" + name + "” is already in the list.", "info"); }
      return;
    }
    var tr = tpl.content.firstElementChild.cloneNode(true);
    tr.querySelector('input[name="skill_name"]').value = name;
    tr.classList.add("row-in");
    body.appendChild(tr);
    changed();
  }
  function removeRow(name) {
    var i = names().indexOf(name.toLowerCase());
    if (i !== -1) { body.deleteRow(i); changed(); }
  }

  if (addBtn) { addBtn.addEventListener("click", function () { addRow(search.value); search.value = ""; search.focus(); }); }
  if (search) {
    search.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); addRow(search.value); search.value = ""; }
    });
    // filter the chip cloud while typing
    search.addEventListener("input", function () {
      var term = search.value.trim().toLowerCase();
      document.querySelectorAll(".skill-add-chip").forEach(function (c) { c.hidden = term && c.dataset.skill.indexOf(term) === -1; });
    });
  }
  document.addEventListener("click", function (e) {
    var chip = e.target.closest(".skill-add-chip");
    if (chip) { chip.classList.contains("on") ? removeRow(chip.dataset.skill) : addRow(chip.dataset.skill); return; }
    var rm = e.target.closest(".skill-remove");
    if (rm) { var tr = rm.closest("tr"); tr.classList.add("row-out"); setTimeout(function () { tr.remove(); changed(); }, 180); }
  });
  body.addEventListener("input", changed);
  body.addEventListener("change", changed);

  // validation before publishing happens on the server too; this just gives instant feedback
  form.addEventListener("submit", function (e) {
    var action = e.submitter ? e.submitter.value : "submit";
    if (action !== "submit") { return; }
    if (!names().filter(Boolean).length) {
      e.preventDefault();
      if (window.careerToast) { window.careerToast("Add at least one required skill before submitting.", "error"); }
      search.focus();
    }
  });
  changed();
})();
