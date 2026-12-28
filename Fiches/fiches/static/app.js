const $ = id => document.getElementById(id);
let current = null, files = [], extractIds = [], recorder = null;
let pin = localStorage.getItem("pin") || "";

function askPin() {
  return new Promise(done => {
    const d = $("lock");
    d.oncancel = e => e.preventDefault();
    d.onclose = () => { pin = $("pin").value; localStorage.setItem("pin", pin); $("pin").value = ""; done(); };
    d.showModal();
  });
}
async function api(url, opts = {}) {
  const r = await fetch(url, { ...opts, headers: { ...opts.headers, "X-APP-PIN": encodeURIComponent(pin) } });
  if (r.status === 401) {
    await askPin();
    return api(url, opts);
  }
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Erreur " + r.status);
  return r;
}
async function run(label, fn) {
  const buttons = document.querySelectorAll("button:not(dialog button)");
  buttons.forEach(b => b.disabled = true);
  $("status").textContent = label;
  try { await fn(); $("status").textContent = ""; }
  catch (e) { $("status").textContent = e.message; }
  finally { document.querySelectorAll("button:not(dialog button)").forEach(b => b.disabled = false); }
}
const json = body => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const base = () => "/api/courses/" + current.id;

function show(html) {
  $("content").innerHTML = html;
  renderMathInElement($("content"), { throwOnError: false, delimiters: [
    { left: "$$", right: "$$", display: true }, { left: "\\[", right: "\\]", display: true },
    { left: "\\(", right: "\\)", display: false }, { left: "$", right: "$", display: false }] });
}
async function download(url, opts) {
  const r = await api(url, opts);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob());
  a.download = (r.headers.get("content-disposition")?.match(/filename="(.+)"/) || [])[1] || "fiche.pdf";
  document.body.append(a); a.click(); a.remove();
}
function select(c) {
  current = c; extractIds = [];
  $("course").hidden = !c; $("exPdf").hidden = true;
  $("content").innerHTML = ""; $("answer").textContent = ""; $("player").hidden = true;
  if (c) $("name").textContent = c.title;
  document.querySelectorAll("#list button").forEach(b => b.classList.toggle("active", b.dataset.id === c?.id));
}
async function refresh(id) {
  const list = await (await api("/api/courses")).json();
  $("list").replaceChildren(...list.map(c => {
    const li = document.createElement("li"), b = document.createElement("button");
    b.textContent = `${c.matiere ? c.matiere + " : " : ""}${c.title} (${c.pages} p., ${c.date})`;
    b.dataset.id = c.id; b.onclick = () => select(c);
    li.append(b); return li;
  }));
  if (!list.length) $("list").textContent = "Aucun cours : ajoute tes photos ci-dessus.";
  select(list.find(c => c.id === (id || current?.id)) || null);
}

$("photos").onchange = e => {
  files.push(...e.target.files); e.target.value = "";
  $("picked").replaceChildren(...files.map(f => Object.assign(document.createElement("li"), { textContent: f.name })));
};
$("send").onclick = () => run(`Lecture de ${files.length} page(s)…`, async () => {
  if (!files.length) throw new Error("Ajoute au moins une photo.");
  const fd = new FormData();
  fd.append("title", $("title").value || "Cours");
  fd.append("matiere", $("subject").value);
  files.forEach(f => fd.append("files", f));
  const { id } = await (await api("/api/courses", { method: "POST", body: fd })).json();
  files = []; $("picked").replaceChildren(); $("title").value = ""; $("subject").value = "";
  await refresh(id);
});
document.querySelectorAll("[data-pdf]").forEach(b => b.onclick = () =>
  run("Préparation du PDF…", () => download(`${base()}/pdf/${b.dataset.pdf}`)));
$("read").onclick = () => run("Ouverture…", async () => show((await (await api(base())).json()).html));
$("del").onclick = () => confirm("Supprimer ce cours ?") && run("Suppression…", async () => {
  await api(base(), { method: "DELETE" }); current = null; await refresh();
});
$("find").onclick = () => run("Recherche…", async () => {
  const d = await (await api(base() + "/extract", json({ q: $("q").value }))).json();
  extractIds = d.ids; $("exPdf").hidden = !d.ids.length;
  show(d.html || "<p>Aucun passage trouvé. Essaie un autre mot.</p>");
  $("content").scrollIntoView();
});
$("exPdf").onclick = () => run("Préparation du PDF…", () =>
  download(base() + "/extract/pdf", json({ q: $("q").value, ids: extractIds })));

// Autorise la lecture automatique sur mobile : à appeler pendant un clic
function unlock() {
  const p = $("player");
  p.src = "data:audio/wav;base64,UklGRiYAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQIAAAAAAA==";
  p.play().catch(() => {});
}
const ask = (field, value, name) => run("Je réfléchis…", async () => {
  const fd = new FormData();
  name ? fd.append(field, value, name) : fd.append(field, value);
  const d = await (await api(base() + "/ask", { method: "POST", body: fd })).json();
  $("answer").textContent = `« ${d.question} » ${d.answer}`;
  $("player").hidden = !d.audio;
  if (d.audio) { $("player").src = "data:audio/mpeg;base64," + d.audio; $("player").play().catch(() => $("answer").append(" (Appuie sur lecture pour écouter.)")); }
  else $("answer").append(" (Audio indisponible, réessaie.)");
});
$("askBtn").onclick = () => { unlock(); ask("question", $("ask").value); };
$("mic").onclick = async () => {
  if (recorder) { unlock(); recorder.stop(); return; }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const chunks = [];
    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = e => chunks.push(e.data);
    recorder.onstop = () => {
      const type = recorder.mimeType;
      stream.getTracks().forEach(t => t.stop());
      recorder = null; $("mic").textContent = "🎤 Parler";
      ask("audio", new Blob(chunks, { type }), type.includes("mp4") ? "q.mp4" : "q.webm");
    };
    recorder.start(); $("mic").textContent = "⏹ Arrêter et envoyer";
  } catch { $("status").textContent = "Micro refusé : autorise-le dans le navigateur."; }
};
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
run("Chargement…", async () => { await api("/api/check"); await refresh(); });
