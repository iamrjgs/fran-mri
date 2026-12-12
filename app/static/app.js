"use strict";

const PALETTE = ["#5aa9ff", "#f28e2b", "#59a14f", "#e15759", "#b07aa1", "#edc948", "#76b7b2", "#ff9da7", "#9c755f", "#bab0ac"];
const QC_LOW = 0.65; // SynthSeg QC scores below this suggest a problem with that structure group
const MODS = ["MR", "CT"];

const state = {
  structures: [],
  selected: loadSelected(),
  norm: "none",
  studies: [],
  doneKey: "",
  charts: {},
  viewer: null,
};

function loadSelected() {
  try {
    const s = JSON.parse(localStorage.getItem("fran.selected") || "null");
    if (Array.isArray(s) && s.length) return new Set(s);
  } catch (e) { /* storage unavailable */ }
  return new Set(["g:Hippocampus (both)", "g:Lateral ventricles (both)", "g:Total brain (excl. ventricles & CSF)"]);
}
function saveSelected() {
  try { localStorage.setItem("fran.selected", JSON.stringify([...state.selected])); } catch (e) { /* ignore */ }
}
const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const colorFor = (id) => PALETTE[[...state.selected].indexOf(id) % PALETTE.length];
const selectedIds = () => [...state.selected];

async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

// ------------------------------------------------------------ structures
function renderStructures() {
  const f = $("#struct-filter").value.trim().toLowerCase();
  const items = state.structures.filter((s) => !f || s.name.toLowerCase().includes(f));
  let html = "", lastKind = null;
  for (const s of items) {
    if (lastKind && s.kind !== lastKind) html += '<div class="sep"></div>';
    lastKind = s.kind;
    const on = state.selected.has(s.id);
    const sw = on ? `<span class="swatch" style="background:${colorFor(s.id)}"></span>` : "";
    html += `<label><input type="checkbox" data-id="${esc(s.id)}" ${on ? "checked" : ""}> ${sw}${esc(s.name)}</label>`;
  }
  $("#struct-list").innerHTML = html || '<p class="muted">No match.</p>';
}

$("#struct-list").addEventListener("change", (e) => {
  const id = e.target.dataset.id;
  if (!id) return;
  e.target.checked ? state.selected.add(id) : state.selected.delete(id);
  saveSelected();
  renderStructures();
  refreshAnalysis();
  if (state.viewer) loadSlice();
});
$("#struct-filter").addEventListener("input", renderStructures);
document.querySelectorAll('input[name="norm"]').forEach((r) => r.addEventListener("change", (e) => {
  state.norm = e.target.value;
  refreshCharts();
}));

// ------------------------------------------------------------ charts
async function refreshCharts() {
  const ids = selectedIds();
  let data = { unit: "mL", series: { MR: [], CT: [] } };
  if (ids.length) {
    data = await api(`/api/volumes?ids=${encodeURIComponent(ids.join(","))}&normalize=${state.norm}`);
  }
  const names = Object.fromEntries(state.structures.map((s) => [s.id, s.name]));
  for (const mod of MODS) {
    const rows = data.series[mod] || [];
    $(`#empty-${mod}`).classList.toggle("hidden", rows.length > 0);
    $(`#chart-${mod}`).classList.toggle("hidden", rows.length === 0);
    const labels = rows.map((r, i) => (rows.filter((x) => x.date === r.date).length > 1 ? `${r.date} (${i + 1})` : r.date));
    const datasets = ids.map((id) => {
      const c = colorFor(id);
      return {
        label: names[id] || id,
        data: rows.map((r) => r.values[id]),
        borderColor: c,
        backgroundColor: c,
        pointBackgroundColor: rows.map((r) => (r.qc_min != null && r.qc_min < QC_LOW ? "transparent" : c)),
        pointBorderColor: c, pointRadius: 4, pointHoverRadius: 6, tension: 0.15, spanGaps: true,
      };
    });
    if (state.charts[mod]) state.charts[mod].destroy();
    state.charts[mod] = new Chart($(`#chart-${mod}`), {
      type: "line",
      data: { labels, datasets },
      options: {
        responsive: true, animation: false,
        interaction: { mode: "index", intersect: false },
        scales: {
          y: { title: { display: true, text: data.unit, color: "#8b95a3" }, ticks: { color: "#8b95a3" }, grid: { color: "#2a3038" } },
          x: { ticks: { color: "#8b95a3" }, grid: { color: "#2a3038" } },
        },
        plugins: {
          legend: { labels: { color: "#e6e9ee", boxWidth: 12 } },
          tooltip: {
            callbacks: {
              afterBody: (items) => {
                const r = rows[items[0].dataIndex];
                return [`From: ${r.source || "?"}`, `ICV: ${r.icv_ml ?? "?"} mL`, `QC (min): ${r.qc_min?.toFixed(2) ?? "?"}`];
              },
            },
          },
        },
        onClick: (_e, els) => { if (els.length) openViewer(mod, rows[els[0].index].key); },
      },
    });
  }
}

// ------------------------------------------------------------ image strips
function refreshStrips() {
  const plane = $("#strip-plane").value;
  const hl = encodeURIComponent(selectedIds().join(","));
  for (const mod of MODS) {
    const done = state.studies.filter((s) => s.modality === mod && s.state === "done");
    $(`#strip-${mod}`).innerHTML = done.length
      ? done.map((s) => `<figure data-mod="${mod}" data-key="${s.key}">
          <img loading="lazy" src="/api/slice/${mod}/${s.key}.png?plane=${plane}&index=-1&size=320&highlight=${hl}&t=${s.key}">
          <figcaption>${esc(s.date)}</figcaption></figure>`).join("")
      : '<p class="muted small">Nothing segmented yet.</p>';
  }
}
$("#strip-plane").addEventListener("change", refreshStrips);
document.querySelectorAll(".strip").forEach((el) => el.addEventListener("click", (e) => {
  const fig = e.target.closest("figure");
  if (fig) openViewer(fig.dataset.mod, fig.dataset.key);
}));

function refreshAnalysis() {
  refreshCharts().catch(console.error);
  refreshStrips();
}

// ------------------------------------------------------------ studies table + polling
function renderStudies() {
  const tbody = $("#studies tbody");
  if (!state.studies.length) {
    tbody.innerHTML = '<tr><td colspan="7" class="muted">No scans yet. Upload a DICOM folder or copy one into data/dicom/inbox.</td></tr>';
    return;
  }
  tbody.innerHTML = [...state.studies].reverse().map((s) => {
    const qc = s.qc_min == null ? "" : `<span class="${s.qc_min < QC_LOW ? "qc-low" : ""}">${s.qc_min.toFixed(2)}</span>`;
    const err = s.error ? `<div class="small qc-low">${esc(s.error)}</div>` : "";
    return `<tr>
      <td>${esc(s.date)}</td><td>${s.modality}</td>
      <td>${esc(s.description)}<div class="muted small">${s.n_series} series</div></td>
      <td>${esc(s.source_description || "")}${s.override ? ' <span class="badge">manual</span>' : ""}
        <div class="muted small">${esc(s.source_reason || "")}</div></td>
      <td>${qc}</td>
      <td><span class="badge ${s.state}">${s.state.replaceAll("_", " ")}</span>${err}</td>
      <td><button class="btn secondary" data-mod="${s.modality}" data-key="${s.key}">View</button></td></tr>`;
  }).join("");
}
$("#studies").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-key]");
  if (b) openViewer(b.dataset.mod, b.dataset.key);
});

async function poll() {
  try {
    const [studies, status] = await Promise.all([api("/api/studies"), api("/api/status")]);
    state.studies = studies;
    renderStudies();
    const q = status.queue;
    const busy = studies.filter((s) => ["converting", "queued", "segmenting"].includes(s.state)).length;
    $("#queue").textContent = busy || status.inbox.length
      ? `Working: ${status.inbox.length} in inbox, ${q.pending} queued, ${q.running} segmenting`
      : `${studies.length} scans`;
    const doneKey = studies.filter((s) => s.state === "done").map((s) => s.key + s.source_uid).join("|");
    if (doneKey !== state.doneKey) {
      state.doneKey = doneKey;
      refreshAnalysis();
    }
  } catch (e) {
    $("#queue").textContent = "Cannot reach server";
  }
}

// ------------------------------------------------------------ upload
async function upload(fileList) {
  const files = [...fileList];
  if (!files.length) return;
  const msg = $("#upload-msg");
  msg.classList.remove("hidden");
  msg.textContent = `Uploading ${files.length} files…`;
  const fd = new FormData();
  for (const f of files) fd.append("files", f, f.webkitRelativePath || f.name);
  try {
    const r = await api("/api/upload", { method: "POST", body: fd });
    msg.textContent = `Received ${r.received} files. They will be sorted, converted and segmented automatically.`;
  } catch (e) {
    msg.textContent = `Upload failed: ${e.message}`;
  }
  setTimeout(() => msg.classList.add("hidden"), 8000);
  poll();
}
$("#up-folder").addEventListener("change", (e) => { upload(e.target.files); e.target.value = ""; });
$("#up-files").addEventListener("change", (e) => { upload(e.target.files); e.target.value = ""; });

// ------------------------------------------------------------ viewer
let sliceTimer = null, lastUrl = null;

async function openViewer(mod, key) {
  const d = await api(`/api/studies/${mod}/${key}`);
  state.viewer = { mod, key, plane: state.viewer?.plane || "coronal", index: -1, detail: d };
  $("#v-title").textContent = `${d.row.date} · ${mod === "MR" ? "MRI" : "CT"} · ${d.row.description || ""}`;
  document.querySelectorAll("#v-planes button").forEach((b) => b.classList.toggle("on", b.dataset.plane === state.viewer.plane));
  renderSeries();
  const qc = d.volumes?.qc || {};
  $("#v-qc").innerHTML = Object.keys(qc).length
    ? Object.entries(qc).map(([k, v]) => `<div class="${v < QC_LOW ? "qc-low" : ""}">${esc(k)}: ${v.toFixed(2)}</div>`).join("")
      + `<div class="muted">ICV: ${(d.volumes.icv_mm3 / 1000).toFixed(0)} mL</div>`
    : '<span class="muted">Not segmented yet.</span>';
  $("#viewer").showModal();
  loadSlice();
}

function renderSeries() {
  const { detail } = state.viewer;
  const used = detail.row.source_uid;
  $("#v-series").innerHTML = detail.manifest.series.map((s) => {
    const usable = s.file && s.converted;
    const cls = ["series-item", s.uid === used ? "selected" : "", usable ? "" : "disabled"].join(" ");
    const score = s.score == null ? "excluded" : `score ${s.score}`;
    return `<div class="${cls}" data-uid="${usable ? esc(s.uid) : ""}">
      <b>#${s.number} ${esc(s.description || s.protocol)}</b>
      <div class="muted">${s.n_slices} slices · ${s.slice_thickness ?? "?"} mm · ${esc(s.orientation || "")} · ${score}</div>
      <div class="muted">${esc(s.reason || "")}</div></div>`;
  }).join("");
}

$("#v-series").addEventListener("click", async (e) => {
  const item = e.target.closest(".series-item");
  if (!item || !item.dataset.uid || item.classList.contains("selected")) return;
  if (!confirm("Re-run segmentation of this scan using the chosen series?")) return;
  const { mod, key } = state.viewer;
  await api(`/api/studies/${mod}/${key}/series`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ uid: item.dataset.uid }) });
  $("#viewer").close();
  poll();
});
$("#v-auto").addEventListener("click", async () => {
  const { mod, key } = state.viewer;
  await api(`/api/studies/${mod}/${key}/series`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ uid: null }) });
  $("#viewer").close();
  poll();
});

async function loadSlice() {
  const v = state.viewer;
  if (!v) return;
  const hl = $("#v-only").checked ? encodeURIComponent(selectedIds().join(",")) : "";
  const url = `/api/slice/${v.mod}/${v.key}.png?plane=${v.plane}&index=${v.index}&overlay=${$("#v-overlay").checked}`
    + `&opacity=${$("#v-opacity").value}&highlight=${hl}`;
  const r = await fetch(url);
  if (!r.ok) { $("#v-pos").textContent = "No image available yet."; return; }
  const n = +r.headers.get("X-Slices"), idx = +r.headers.get("X-Index");
  v.index = idx;
  const slider = $("#v-slider");
  slider.max = n - 1;
  slider.value = idx;
  $("#v-pos").textContent = `${v.plane} slice ${idx + 1} / ${n}`;
  if (lastUrl) URL.revokeObjectURL(lastUrl);
  lastUrl = URL.createObjectURL(await r.blob());
  $("#v-img").src = lastUrl;
}
$("#v-slider").addEventListener("input", (e) => {
  state.viewer.index = +e.target.value;
  clearTimeout(sliceTimer);
  sliceTimer = setTimeout(loadSlice, 40);
});
$("#v-img").addEventListener("wheel", (e) => {
  e.preventDefault();
  state.viewer.index = Math.max(0, state.viewer.index + (e.deltaY > 0 ? 1 : -1));
  clearTimeout(sliceTimer);
  sliceTimer = setTimeout(loadSlice, 30);
}, { passive: false });
document.querySelectorAll("#v-planes button").forEach((b) => b.addEventListener("click", () => {
  state.viewer.plane = b.dataset.plane;
  state.viewer.index = -1;
  document.querySelectorAll("#v-planes button").forEach((x) => x.classList.toggle("on", x === b));
  loadSlice();
}));
["#v-overlay", "#v-only", "#v-opacity"].forEach((s) => $(s).addEventListener("change", loadSlice));
$("#viewer").addEventListener("close", () => { state.viewer = null; });

// ------------------------------------------------------------ start
(async function init() {
  state.structures = await api("/api/structures");
  renderStructures();
  await poll();
  setInterval(poll, 5000);
})();
