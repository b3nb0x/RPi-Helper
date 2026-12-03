// Progressive enhancement only: every page works without this file.
document.querySelectorAll("[data-toggle]").forEach(function (btn) {
  var input = document.getElementById(btn.getAttribute("data-toggle"));
  btn.hidden = false;
  btn.addEventListener("click", function () {
    var show = input.type === "password";
    input.type = show ? "text" : "password";
    btn.textContent = show ? "Passwort verbergen" : "Passwort anzeigen";
  });
});
