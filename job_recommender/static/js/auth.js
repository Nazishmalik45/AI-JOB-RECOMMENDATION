/* Client-side helpers for the Sign Up, Login, Forgot and Reset password pages.
   Everything here is a convenience: the server re-validates every field. */
(function () {
  var EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
  var PHONE_RE = /^\+?[0-9][0-9\s\-()]{6,19}$/;

  function msgBox(input) { return document.getElementById(input.id + "-error"); }

  function showMessage(input, text, ok) {
    var box = msgBox(input);
    if (box) {
      box.textContent = text || "";
      box.className = "field-msg" + (text ? (ok ? " ok" : " bad") : "");
    }
    input.classList.toggle("invalid", !!text && !ok);
    input.setAttribute("aria-invalid", text && !ok ? "true" : "false");
  }

  /* ---- password strength ------------------------------------------------ */
  function strengthOf(pw) {
    var hasLetter = /[A-Za-z]/.test(pw), hasDigit = /\d/.test(pw);
    if (pw.length < 8 || !hasLetter || !hasDigit) { return { level: 1, label: "Too weak" }; }
    var points = 0;
    if (pw.length >= 12) { points++; }
    if (/[a-z]/.test(pw) && /[A-Z]/.test(pw)) { points++; }
    if (/[^A-Za-z0-9]/.test(pw)) { points++; }
    var labels = ["Weak", "Fair", "Good", "Strong"];
    return { level: points + 1, label: labels[points] };
  }

  function updateMeter(input) {
    var meter = document.getElementById(input.dataset.strength);
    if (!meter) { return; }
    var bar = meter.querySelector(".strength-bar span"), text = meter.querySelector(".strength-text");
    if (!input.value) {
      bar.style.width = "0"; meter.dataset.level = "0";
      text.textContent = "Use 8+ characters with letters and numbers."; return;
    }
    var s = strengthOf(input.value);
    meter.dataset.level = s.level;
    bar.style.width = (s.level * 25) + "%";
    text.textContent = "Password strength: " + s.label;
  }

  /* ---- validation -------------------------------------------------------- */
  function problem(input) {
    if (input.disabled) { return ""; }
    var v = input.value.trim(), kind = input.dataset.validate;
    if (input.type === "checkbox") {
      return input.required && !input.checked ? "You must accept the Terms and Privacy Policy to continue." : "";
    }
    if (!v && input.type !== "password") {
      if (input.required || kind === "required" || kind === "name" || kind === "email") {
        return "This field is required.";
      }
      return "";
    }
    if (input.type === "password" && !input.value) { return "This field is required."; }
    if (kind === "name" && v.length < 2) { return "Please enter your full name."; }
    if (kind === "email" && !EMAIL_RE.test(v)) { return "Please enter a valid email address."; }
    if (kind === "phone" && v && !PHONE_RE.test(v)) { return "Enter a valid phone number, e.g. +92 300 1234567."; }
    if (input.dataset.strength) {
      if (input.value.length < 8) { return "Password must be at least 8 characters."; }
      if (!/[A-Za-z]/.test(input.value) || !/\d/.test(input.value)) { return "Use at least one letter and one number."; }
    }
    if (input.dataset.match) {
      var other = document.getElementById(input.dataset.match);
      if (other && other.value !== input.value) { return "Passwords do not match."; }
    }
    return "";
  }

  function check(input) {
    var p = problem(input);
    showMessage(input, p, false);
    return !p;
  }

  function init(form) {
    var inputs = Array.prototype.slice.call(form.querySelectorAll("input, select"))
      .filter(function (i) { return i.type !== "hidden" && i.type !== "radio" && i.name !== "remember"; });

    /* show / hide password */
    form.querySelectorAll("[data-toggle-password]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var field = document.getElementById(btn.dataset.togglePassword);
        var show = field.type === "password";
        field.type = show ? "text" : "password";
        btn.textContent = show ? "Hide" : "Show";
        btn.setAttribute("aria-pressed", show ? "true" : "false");
        btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
      });
    });

    /* strength meter + live confirm check */
    form.querySelectorAll("[data-strength]").forEach(function (input) {
      input.addEventListener("input", function () {
        updateMeter(input);
        var confirm = form.querySelector('[data-match="' + input.id + '"]');
        if (confirm && confirm.value) { check(confirm); }
      });
    });
    form.querySelectorAll("[data-match]").forEach(function (input) {
      input.addEventListener("input", function () { if (input.value) { check(input); } });
    });

    /* validate on blur, clear the error as soon as the user fixes it */
    inputs.forEach(function (input) {
      input.addEventListener("blur", function () {
        if (input.value || input.type === "checkbox") { check(input); }
      });
      input.addEventListener("input", function () {
        if (input.classList.contains("invalid")) { check(input); }
      });
      if (input.type === "checkbox") {
        input.addEventListener("change", function () { check(input); });
      }
    });

    /* is this e-mail already registered? (sign-up only) */
    var email = form.querySelector("[data-check-url]");
    if (email && window.fetch) {
      var latest = 0;
      email.addEventListener("blur", function () {
        var value = email.value.trim();
        if (!EMAIL_RE.test(value)) { return; }
        var ticket = ++latest;
        fetch(email.dataset.checkUrl + "?email=" + encodeURIComponent(value), { headers: { Accept: "application/json" } })
          .then(function (r) { return r.json(); })
          .then(function (d) {
            if (ticket !== latest || !d.valid) { return; }
            if (d.available) { showMessage(email, "Email is available.", true); }
            else { showMessage(email, "An account with this email already exists. Try logging in instead.", false); }
          })
          .catch(function () { /* server will still check on submit */ });
      });
    }

    /* recruiter-only fields */
    var group = form.querySelector("[data-recruiter-fields]");
    if (group) {
      var sync = function () {
        var picked = form.querySelector('input[name="role"]:checked');
        var show = !!picked && picked.value === "recruiter";
        group.hidden = !show;
        group.querySelectorAll("input, select").forEach(function (f) {
          f.disabled = !show;
          f.required = show;
          if (!show) { showMessage(f, "", false); }
        });
      };
      form.querySelectorAll('input[name="role"]').forEach(function (r) { r.addEventListener("change", sync); });
      sync();
    }

    /* submit: validate, then show the loading state and block double submits */
    var submit = form.querySelector('button[type="submit"]');
    form.addEventListener("submit", function (e) {
      var firstBad = null;
      inputs.forEach(function (input) {
        if (!check(input) && !firstBad) { firstBad = input; }
      });
      if (firstBad) { e.preventDefault(); firstBad.focus(); return; }
      if (submit) {
        if (submit.classList.contains("loading")) { e.preventDefault(); return; }
        submit.dataset.label = submit.textContent;
        submit.textContent = submit.dataset.loading || "Please wait...";
        submit.classList.add("loading");
        submit.setAttribute("aria-busy", "true");
      }
    });
    /* returning with the Back button must not leave the button stuck */
    window.addEventListener("pageshow", function () {
      if (submit && submit.classList.contains("loading")) {
        submit.classList.remove("loading");
        submit.removeAttribute("aria-busy");
        submit.textContent = submit.dataset.label || submit.textContent;
      }
    });
  }

  document.querySelectorAll("form[data-auth-form]").forEach(init);
})();
