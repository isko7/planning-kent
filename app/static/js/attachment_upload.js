// Pièce jointe : glisser-déposer + choix des pages d'un PDF à joindre.
//
// Le rendu des miniatures se fait entièrement dans le navigateur via
// PDF.js (waitForPdfJs, dans pdf_viewer.js) :
// aucun envoi au serveur tant que l'utilisateur n'a pas choisi les pages
// et cliqué "Joindre" (fiche) ou enregistré la mission (formulaire OM).
// Si PDF.js ne se charge pas (CDN bloqué), le picker ne s'affiche
// simplement pas et le PDF entier est joint tel quel. waitForPdfJs et la
// visionneuse (« Agrandir ») viennent de pdf_viewer.js.
//
// Un fichier peut aussi arriver tout seul : KentAttachment.load(file, pages)
// le pose dans le champ comme un dépôt, et `data-preload-url` sur la zone
// de dépôt en fait charger un à l'ouverture de la page — le plan de
// ramassage d'un devis, sur la page Devis et dans l'OM qui en est tiré.

function initAttachmentUpload() {
  const dropzone = document.getElementById("attach-dropzone");
  const fileInput = document.getElementById("attach-file");
  if (!dropzone || !fileInput) return;
  waitForPdfJs(0);  // chargé d'avance : prêt quand un PDF sera choisi

  const filenameEl = document.getElementById("attach-filename");
  const pagesInput = document.getElementById("attach-pages");
  const pickerBox = document.getElementById("attach-page-picker");
  const thumbsEl = document.getElementById("attach-thumbs");
  const pageCountEl = document.getElementById("attach-page-count");
  // Formulaire d'ajout de la fiche, ou formulaire OM tout entier.
  const form = fileInput.form;
  const zoomBtn = document.getElementById("attach-zoom");
  if (zoomBtn) zoomBtn.addEventListener("click", () => {
    const file = fileInput.files[0];
    if (file) KentPdfViewer.show({ title: file.name, file });
  });

  let selectedPages = new Set();

  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dropzone--over");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dropzone--over"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dropzone--over");
    if (e.dataTransfer.files && e.dataTransfer.files.length) {
      fileInput.files = e.dataTransfer.files;
      handleFile(fileInput.files[0]);
    }
  });
  fileInput.addEventListener("change", () => {
    if (fileInput.files.length) handleFile(fileInput.files[0]);
  });

  // Un fichier venu d'ailleurs que de l'utilisateur (`preloaded` : celui
  // déjà enregistré), avec les pages à sélectionner (« 1,3 ») — la première
  // à défaut. La promesse se résout une fois les miniatures en place.
  function load(file, pages, preloaded) {
    const list = new DataTransfer();
    list.items.add(file);
    fileInput.files = list.files;
    return handleFile(file, pages, preloaded);
  }
  // Plus de fichier : le champ, son nom et ses miniatures vidés.
  function clear() {
    fileInput.value = "";
    filenameEl.textContent = "";
    if (zoomBtn) zoomBtn.hidden = true;
    resetPicker();
  }
  window.KentAttachment = { load: (file, pages) => load(file, pages, false), clear };

  if (dropzone.dataset.preloadUrl) {
    const name = dropzone.dataset.preloadName || "plan.pdf";
    filenameEl.textContent = `Chargement de ${name}…`;
    fetch(dropzone.dataset.preloadUrl)
      .then((resp) => {
        if (!resp.ok) throw new Error(resp.status);
        return resp.blob();
      })
      .then((blob) => load(new File([blob], name, { type: blob.type }), dropzone.dataset.preloadPages, true))
      .catch(() => { filenameEl.textContent = `${name} : fichier indisponible, choisissez-le à nouveau.`; });
  }

  function resetPicker() {
    selectedPages = new Set();
    pagesInput.value = "";
    pickerBox.hidden = true;
    thumbsEl.innerHTML = "";
  }

  function handleFile(file, pages, preloaded) {
    filenameEl.textContent = file.name;
    if (zoomBtn) zoomBtn.hidden = false;
    resetPicker();
    const isPdf = file.type === "application/pdf" || /\.pdf$/i.test(file.name);
    const picker = isPdf ? renderPdfPicker(file, pages) : Promise.resolve();
    // Pour la lecture des arrêts (stops_ocr.js) : un glisser-déposer
    // remplit le champ sans déclencher son événement `change`.
    const detail = { preloaded: !!preloaded };
    fileInput.dispatchEvent(new CustomEvent("attachment-file", { detail }));
    // Miniatures en place, pages choisies : la page Devis compare alors
    // les pages à celles enregistrées.
    return picker.then(() => fileInput.dispatchEvent(new CustomEvent("attachment-ready", { detail })));
  }

  async function renderPdfPicker(file, pages) {
    const pdfjsLib = await waitForPdfJs(3000);
    if (!pdfjsLib) return; // pas de picker -> le PDF entier sera joint

    let pdf;
    try {
      const buf = await file.arrayBuffer();
      pdf = await pdfjsLib.getDocument({ data: buf }).promise;
    } catch (e) {
      return; // PDF illisible côté navigateur : on laisse le serveur décider
    }

    pageCountEl.textContent = pdf.numPages;
    pickerBox.hidden = false;

    for (let i = 1; i <= pdf.numPages; i++) {
      const page = await pdf.getPage(i);
      const viewport = page.getViewport({ scale: 0.28 });
      const canvas = document.createElement("canvas");
      canvas.width = viewport.width;
      canvas.height = viewport.height;
      await page.render({ canvasContext: canvas.getContext("2d"), viewport }).promise;

      const thumb = document.createElement("div");
      thumb.className = "attach-thumb";
      const label = document.createElement("div");
      label.className = "attach-thumb__label";
      label.textContent = "Page " + i;
      thumb.appendChild(canvas);
      thumb.appendChild(label);
      thumb.addEventListener("click", () => togglePage(i, thumb));
      thumbsEl.appendChild(thumb);
    }
    // Les pages demandées, sinon la première (cas le plus courant : joindre
    // une seule page d'un PDF plus long).
    const wanted = [...new Set(String(pages || "").split(",").map((n) => parseInt(n, 10)))]
      .filter((n) => n >= 1 && n <= pdf.numPages);
    const thumbs = Array.from(thumbsEl.children);
    if (wanted.length) wanted.forEach((n) => thumbs[n - 1].click());
    else if (thumbs.length) thumbs[0].click();
  }

  function togglePage(n, thumb) {
    if (selectedPages.has(n)) {
      selectedPages.delete(n);
      thumb.classList.remove("selected");
    } else {
      selectedPages.add(n);
      thumb.classList.add("selected");
    }
    pagesInput.value = Array.from(selectedPages).sort((a, b) => a - b).join(",");
    fileInput.dispatchEvent(new CustomEvent("attachment-pages"));
  }

  if (form) {
    form.addEventListener("submit", (e) => {
      if (!pickerBox.hidden && selectedPages.size === 0) {
        e.preventDefault();
        alert("Choisissez au moins une page du PDF à joindre.");
      }
    });
  }
}

document.addEventListener("DOMContentLoaded", initAttachmentUpload);
