// JS léger : actions rapides sans rechargement (la page reste utilisable sans JS).
document.addEventListener("submit", async (ev) => {
  const form = ev.target.closest("form[data-ajax]");
  if (!form) return;
  ev.preventDefault();
  const card = form.closest(".contest");
  try {
    // getAttribute et non form.action : le champ caché « action » du formulaire masquerait cette propriété.
    const resp = await fetch(form.getAttribute("action"), {
      method: "POST",
      body: new URLSearchParams(new FormData(form)),
      headers: { "X-Requested-With": "fetch" },
      credentials: "same-origin",
    });
    if (!resp.ok) throw new Error("HTTP " + resp.status);
    const tpl = document.createElement("template");
    tpl.innerHTML = (await resp.text()).trim();
    const fresh = tpl.content.firstElementChild;
    // Sur une liste filtrée par statut, on laisse la carte mise à jour visible ; un rechargement affichera le tri.
    if (card && fresh) {
      // Garde le panneau « Catégories » ouvert pour enchaîner plusieurs cases.
      const wasOpen = card.querySelector("details.cats")?.open;
      card.replaceWith(fresh);
      if (wasOpen && form.hasAttribute("data-autosubmit")) {
        const d = fresh.querySelector("details.cats");
        if (d) d.open = true;
      }
    }
  } catch (err) {
    alert("L'action a échoué : " + err.message);
  }
});

// Cases de catégories : enregistrement dès qu'on coche/décoche.
document.addEventListener("change", (ev) => {
  const form = ev.target.closest("form[data-autosubmit]");
  if (form) form.requestSubmit();
});
