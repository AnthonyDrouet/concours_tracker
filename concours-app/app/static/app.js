// JS léger : actions rapides sans rechargement (la page reste utilisable sans JS).
// Compteurs du tableau de bord (tuiles) : mis à jour avec les chiffres renvoyés par le serveur.
function updateStats(header) {
  if (!header) return;
  try {
    const stats = JSON.parse(header);
    document.querySelectorAll("[data-stat]").forEach((el) => {
      const v = stats[el.dataset.stat];
      if (v !== undefined) el.textContent = v;
    });
  } catch (e) { /* en-tête illisible : on laisse les chiffres tels quels */ }
}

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
    updateStats(resp.headers.get("X-Stats"));
    const tpl = document.createElement("template");
    tpl.innerHTML = (await resp.text()).trim();
    const fresh = tpl.content.firstElementChild;
    const list = card && card.closest(".list");
    const newStatus = resp.headers.get("X-Contest-Status");
    // La carte quitte la liste si son nouveau statut n'y a plus sa place (tableau de bord : ignoré, gagné, perdu,
    // en attente ; liste filtrée par statut : tout autre statut que celui du filtre).
    const leave = ((list && list.dataset.leaveStatuses) || "").split(",").filter(Boolean);
    const only = ((list && list.dataset.onlyStatuses) || "").split(",").filter(Boolean);
    const gone = newStatus && ((leave.length && leave.includes(newStatus)) || (only.length && !only.includes(newStatus)));
    // Un concours peut figurer dans deux listes du tableau de bord (à jouer / fin proche) : on traite toutes ses cartes.
    const copies = card ? [...document.querySelectorAll('[id="' + card.id + '"]')] : [];
    if (gone) {
      copies.forEach((el) => {
        const l = el.closest(".list");
        el.classList.add("leaving");
        setTimeout(() => {
          el.remove();
          if (l && !l.querySelector(".contest") && !l.querySelector(".empty")) {
            const p = document.createElement("p");
            p.className = "empty";
            p.textContent = "Plus rien ici.";
            l.append(p);
          }
        }, 200);
      });
    } else if (card && fresh) {
      // Garde le panneau « Catégories » ouvert pour enchaîner plusieurs cases.
      const wasOpen = card.querySelector("details.cats")?.open;
      copies.forEach((el) => {
        const open = el === card && wasOpen && form.hasAttribute("data-autosubmit");
        const next = el === card ? fresh : fresh.cloneNode(true);
        el.replaceWith(next);
        if (open) {
          const d = next.querySelector("details.cats");
          if (d) d.open = true;
        }
      });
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
