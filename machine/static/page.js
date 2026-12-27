// Garde la page à l'heure : elle est relue de temps en temps, et seul ce qui vit
// (data-vif) est remplacé. Sans ce script, tout marche, mais rien ne bouge.
setInterval(async () => {
  if (document.hidden) return;
  const reply = await fetch(location.href).catch(() => null);
  if (!reply) return;
  if (reply.redirected) return location.replace(reply.url);
  const fresh = new DOMParser().parseFromString(await reply.text(), "text/html");
  if (!document.querySelector("#suivi") !== !fresh.querySelector("#suivi")) return location.reload();
  document.documentElement.className = fresh.documentElement.className;
  document.documentElement.style.cssText = fresh.documentElement.style.cssText;
  for (const old of document.querySelectorAll("[data-vif]")) {
    const next = fresh.getElementById(old.id);
    if (next && next.innerHTML !== old.innerHTML) old.innerHTML = next.innerHTML;
  }
}, document.body.dataset.pause * 1000);

// Ses voix : on change leur ordre en tirant un nom. Les boutons font de même, sans souris ni
// aller-retour. L'ordre envoyé est celui de la liste.
const voices = document.querySelector("#voix");
if (voices) {
  let held = null, target = null, after = false;
  const line = (node) => node.closest("#voix > li");
  const moved = () => { document.querySelector("#attente").textContent = "Rien n\u2019est encore retenu."; };
  const unmark = () => { target?.classList.remove("avant", "apres"); target = null; };
  for (const name of voices.querySelectorAll(".nom")) {
    name.draggable = true;
    name.title = "Tire ce nom pour changer son rang";
  }
  voices.addEventListener("dragstart", (event) => {
    held = line(event.target);
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", held.id);
    held.classList.add("tenu");
  });
  // le nom ne bouge qu'une fois lâché : sa taille change avec son rang, et tout sauterait
  voices.addEventListener("dragover", (event) => {
    const under = line(event.target);
    if (!held || !under) return;
    event.preventDefault();
    unmark();
    if (under === held) return;
    const box = under.getBoundingClientRect();
    target = under;
    after = event.clientY > box.top + box.height / 2;
    target.classList.add(after ? "apres" : "avant");
  });
  voices.addEventListener("drop", (event) => {
    event.preventDefault();
    if (held && target) { target[after ? "after" : "before"](held); moved(); }
  });
  voices.addEventListener("dragend", () => { held?.classList.remove("tenu"); unmark(); held = null; });
  voices.closest("form").addEventListener("submit", ({ submitter }) => {
    if (submitter?.name === "essayer") submitter.textContent = "elle cherche ses mots\u2026";
  });
  voices.addEventListener("click", (event) => {
    const button = event.target.closest("[name=monter], [name=descendre]");
    if (!button) return;
    event.preventDefault();
    const one = line(button), up = button.name === "monter";
    const other = up ? one.previousElementSibling : one.nextElementSibling;
    if (!other) return;
    other[up ? "before" : "after"](one);
    button.focus();
    moved();
  });
}
