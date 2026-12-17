// Fenêtres de la fiche d'un ordre de mission (missions/_quick_edit_dialogs.html) :
// « Changer de chauffeur » et « Changer de véhicule ». Un bouton
// `data-dialog-open="<id>"` ouvre la <dialog> de cet id ; « Annuler », la
// touche Échap ou un clic sur le fond grisé la referment en rendant ses
// valeurs d'origine — rouverte, elle montre de nouveau l'état enregistré.
(function () {
  document.addEventListener("click", (e) => {
    const opener = e.target.closest("[data-dialog-open]");
    if (!opener) return;
    const dialog = document.getElementById(opener.dataset.dialogOpen);
    if (!dialog || typeof dialog.showModal !== "function") return;
    dialog.showModal();
    const first = dialog.querySelector("select, input:not([type=hidden])");
    if (first) first.focus();
  });

  document.querySelectorAll("dialog.quick-dialog").forEach((dialog) => {
    const form = dialog.querySelector("form");
    dialog.querySelectorAll("[data-dialog-close]").forEach((btn) =>
      btn.addEventListener("click", () => dialog.close()));
    // Le formulaire remplit la fenêtre : un clic qui atteint la <dialog>
    // elle-même tombe sur le fond grisé.
    dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
    dialog.addEventListener("close", () => { if (form) form.reset(); });

    // Fenêtre des véhicules : une ligne modifiée se distingue des autres.
    dialog.querySelectorAll(".vehicle-swap").forEach((row) => {
      const from = row.querySelector('[name="vehicle_from[]"]');
      const to = row.querySelector('[name="vehicle_to[]"]');
      if (!from || !to) return;
      const mark = () => row.classList.toggle("is-changed", to.value !== from.value);
      to.addEventListener("change", mark);
      form.addEventListener("reset", () => setTimeout(mark));
    });
  });
})();
