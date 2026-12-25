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
