/* Lumen UI — vanilla JS, no build step. */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (k === "class") n.className = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else if (v !== false && v != null) n.setAttribute(k, v === true ? "" : v);
    }
    for (const k of kids.flat()) n.append(k instanceof Node ? k : document.createTextNode(k ?? ""));
    return n;
  };
  const svg = (d, cls = "") => {
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true"); if (cls) s.setAttribute("class", cls);
    const p = document.createElementNS("http://www.w3.org/2000/svg", "path"); p.setAttribute("d", d); s.append(p); return s;
  };
  const ICON = {
    doc: "M7 3h7l4 4v14H7zM14 3v4h4M10 12h5M10 16h5",
    trash: "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13",
    info: "M12 8h.01M11 12h1v5h1M12 21a9 9 0 1 1 0-18 9 9 0 0 1 0 18z",
    up: "M7 10v11M7 10l4-7a2 2 0 0 1 2 2v4h6a2 2 0 0 1 2 2.3l-1.4 7A2 2 0 0 1 17.6 21H7",
    down: "M17 14V3M17 14l-4 7a2 2 0 0 1-2-2v-4H5a2 2 0 0 1-2-2.3l1.4-7A2 2 0 0 1 6.4 3H17",
  };
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  const state = { history: [], docs: [], busy: false, abort: null, apiKey: sessionStorage.getItem("lumen-key") || "", auth: "none", token: sessionStorage.getItem("lumen-token") || "", email: sessionStorage.getItem("lumen-email") || "" };
  const ui = {
    list: $("#doc-list"), empty: $("#side-empty"), thread: $("#thread"), hero: $("#hero"), conv: $("#conversation"),
    input: $("#composer-input"), send: $("#send"), stop: $("#stop"), form: $("#composer"), sugg: $("#suggestions"),
    status: $("#status-line"), chip: $("#model-chip"), newChat: $("#new-chat"), toasts: $("#toasts"), announce: $("#announce"),
  };

  // ---------- API ----------
  async function api(path, opts = {}) {
    const headers = { ...(opts.headers || {}) };
    const credential = state.auth === "accounts" ? state.token : state.apiKey;
    if (credential) headers.authorization = `Bearer ${credential}`;
    const res = await fetch(path, { ...opts, headers });
    if (res.status === 401 && !path.startsWith("/api/auth/")) {
      if (state.auth === "accounts") { await showAuth(); await loadDocs(); } else await askKey();
      return api(path, opts);
    }
    return res;
  }
  // ---------- accounts ----------
  function setSession(token, email) {
    state.token = token; state.email = email;
    sessionStorage.setItem("lumen-token", token); sessionStorage.setItem("lumen-email", email);
    $("#account-email").textContent = email; $("#account").hidden = !email;
  }
  function showAuth() {
    return new Promise((resolve) => {
      const dlg = $("#auth-dialog"), form = $("#auth-form"), err = $("#auth-error"), submit = $("#auth-submit");
      if (dlg.open) return resolve();
      let mode = "in";
      const setMode = (m) => {
        mode = m;
        $("#tab-in").setAttribute("aria-selected", m === "in"); $("#tab-up").setAttribute("aria-selected", m === "up");
        $("#auth-title").textContent = m === "in" ? "Sign in to Lumen" : "Create your account";
        $("#auth-pass").autocomplete = m === "in" ? "current-password" : "new-password";
        submit.textContent = m === "in" ? "Sign in" : "Create account"; err.hidden = true;
      };
      $("#tab-in").onclick = () => setMode("in"); $("#tab-up").onclick = () => setMode("up");
      dlg.addEventListener("cancel", (e) => e.preventDefault()); // sign-in is required, Esc must not dismiss it
      form.onsubmit = async (e) => {
        e.preventDefault();
        const email = $("#auth-email").value.trim(), password = $("#auth-pass").value;
        if (!email || password.length < 8) { err.textContent = "Enter your email and a password of at least 8 characters."; err.hidden = false; return; }
        submit.disabled = true;
        try {
          const res = await fetch(`/api/auth/${mode === "in" ? "login" : "signup"}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ email, password }) });
          const j = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(typeof j.detail === "string" ? j.detail : "Check your email and password (8+ characters).");
          setSession(j.token, j.email); $("#auth-pass").value = ""; dlg.close(); resolve();
        } catch (ex) { err.textContent = ex.message; err.hidden = false; $("#auth-pass").focus(); }
        finally { submit.disabled = false; }
      };
      setMode("in"); dlg.showModal(); $("#auth-email").focus();
    });
  }
  $("#signout").addEventListener("click", () => { setSession("", ""); state.history = []; location.reload(); });

  function askKey() {
    return new Promise((resolve) => {
      const d = $("#key-dialog");
      d.addEventListener("close", () => { state.apiKey = $("#key-input").value.trim(); sessionStorage.setItem("lumen-key", state.apiKey); resolve(); }, { once: true });
      d.showModal();
    });
  }
  const errText = async (res) => { try { return (await res.json()).detail || res.statusText; } catch { return res.statusText; } };

  // ---------- toasts ----------
  function toast(text, { error = false, action, ms = 5000 } = {}) {
    const t = el("div", { class: "toast" + (error ? " error" : "") }, el("span", {}, text));
    if (action) t.append(el("button", { class: "btn ghost small", onclick: () => { action.run(); close(); } }, action.label));
    ui.toasts.append(t);
    const close = () => { t.classList.add("out"); setTimeout(() => t.remove(), 300); };
    setTimeout(close, ms);
    return close;
  }
  const announce = (m) => { ui.announce.textContent = ""; setTimeout(() => (ui.announce.textContent = m), 50); };

  // ---------- library ----------
  async function loadDocs() {
    const [d, s] = await Promise.all([api("/api/documents").then((r) => r.json()), api("/api/status").then((r) => r.json())]);
    state.docs = d.documents;
    renderDocs();
    ui.chip.textContent = s.generator === "extractive" ? "Offline mode" : s.generator.replace(":", " · ");
    ui.chip.title = `Embeddings: ${s.embedder} · Store: ${s.store}`;
    ui.status.replaceChildren(el("span", { class: "dot" }), `${s.documents} document${s.documents === 1 ? "" : "s"} · ${s.chunks} passages indexed`);
  }
  function renderDocs() {
    ui.list.replaceChildren(...state.docs.map((d, i) => {
      const li = el("li", { class: "doc", style: `animation-delay:${Math.min(i, 8) * 40}ms` },
        el("span", { class: "doc-ico" }, svg(ICON.doc)),
        el("div", { class: "doc-text" }, el("div", { class: "doc-name", title: d.name }, d.name), el("div", { class: "doc-meta" }, `${d.chunks} passages · ${d.tokens} tokens`)),
        el("button", { class: "icon-btn del", "aria-label": `Delete ${d.name}`, title: "Delete", onclick: () => removeDoc(d) }, svg(ICON.trash)));
      return li;
    }));
    ui.empty.hidden = state.docs.length > 0;
    renderSuggestions();
  }
  async function removeDoc(d) {
    const saved = await api(`/api/documents/${d.id}`).then((r) => r.json());
    const res = await api(`/api/documents/${d.id}`, { method: "DELETE" });
    if (!res.ok) return toast(await errText(res), { error: true });
    await loadDocs();
    // forgiving UI: deleting is always undoable
    toast(`Removed “${d.name}”`, { ms: 8000, action: { label: "Undo", run: async () => {
      const r = await api("/api/documents/text", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ name: saved.name, text: saved.text }) });
      r.ok ? (toast(`Restored “${d.name}”`), loadDocs()) : toast(await errText(r), { error: true });
    } } });
  }
  async function upload(files) {
    for (const f of files) {
      const fd = new FormData(); fd.append("file", f);
      const done = toast(`Adding ${f.name}…`, { ms: 60000 });
      const res = await api("/api/documents", { method: "POST", body: fd });
      done();
      if (res.ok) { const j = await res.json(); toast(j.created_new ? `Added “${f.name}” · ${j.chunks} passages` : `“${f.name}” is already in your library`); }
      else toast(`${f.name}: ${await errText(res)}`, { error: true, ms: 7000 });
    }
    await loadDocs();
  }
  async function loadSamples() {
    const res = await api("/api/samples", { method: "POST" });
    if (!res.ok) return toast(await errText(res), { error: true });
    const j = await res.json();
    await loadDocs();
    toast(`Added ${j.added.length} sample documents`);
    ui.input.focus();
  }

  // ---------- suggestions ----------
  const SAMPLE_QS = ["How many days can I work remotely?", "What is the home office stipend?", "How much does the Business plan cost?", "What should I do if I get a phishing email?"];
  function renderSuggestions() {
    const hasSamples = state.docs.some((d) => /^0\d-/.test(d.name));
    ui.sugg.replaceChildren(...(state.docs.length === 0
      ? [el("button", { class: "suggestion", onclick: loadSamples }, "Try with a sample library")]
      : (hasSamples ? SAMPLE_QS : ["Summarize my documents", "What are the key dates?"]).map((q, i) =>
          el("button", { class: "suggestion", style: `animation-delay:${i * 70}ms`, onclick: () => ask(q) }, q))));
  }

  // ---------- chat ----------
  function renderAnswerText(node, text, cited, streaming) {
    node.replaceChildren();
    for (const part of text.split(/(\[\d+\])/)) {
      const m = part.match(/^\[(\d+)\]$/);
      if (m) node.append(el("button", { class: "cite", "aria-label": `Source ${m[1]}`, onclick: () => focusSource(node.closest(".msg"), +m[1]) }, m[1]));
      else node.append(part);
    }
    if (streaming) node.append(el("span", { class: "caret", "aria-hidden": "true" }));
  }
  function focusSource(msg, n) {
    const card = msg.querySelector(`.src[data-n="${n}"]`);
    if (!card) return;
    card.scrollIntoView({ block: "nearest", behavior: reduceMotion ? "auto" : "smooth" });
    card.classList.add("pulse"); setTimeout(() => card.classList.remove("pulse"), 1400);
  }

  // wraps the supporting sentence in <mark> so readers can verify a claim at a glance
  function highlight(text, ev) {
    const i = ev ? text.indexOf(ev) : -1;
    if (i < 0) return [text];
    return [text.slice(0, i), el("mark", {}, ev), text.slice(i + ev.length)];
  }
  function renderSource(s, cited, evidence) {
    const pct = Math.round(Math.min(1, s.scores.coverage || 0) * 100);
    const isCited = cited.includes(s.n);
    const late = evidence && s.text.indexOf(evidence) > 150;  // evidence beyond the 3-line preview starts expanded
    const card = el("div", { class: "src" + (cited.length && !isCited ? " dim" : "") + (late ? " open" : ""), "data-n": s.n, style: `animation-delay:${(s.n - 1) * 90}ms` },
      el("div", { class: "src-head" }, el("span", { class: "src-n" }, s.n), el("span", { class: "src-title" }, s.doc), isCited ? el("span", { class: "src-badge" }, "Cited") : null),
      s.section ? el("div", { class: "src-section" }, s.section) : null,
      el("p", { class: "src-text" }, ...highlight(s.text, evidence)),
      el("div", { class: "src-foot" }, el("div", { class: "meter", role: "img", "aria-label": `Question coverage ${pct} percent` }, el("b", { style: `width:${pct}%` })), el("span", { class: "src-pct" }, `${pct}% match`),
        el("button", { class: "src-toggle", "aria-expanded": String(!!late), onclick: (e) => { const open = card.classList.toggle("open"); e.target.textContent = open ? "Show less" : "Show more"; e.target.setAttribute("aria-expanded", open); } }, late ? "Show less" : "Show more")));
    return card;
  }

  async function ask(question) {
    question = question.trim();
    if (!question || state.busy) return;
    if (state.docs.length === 0) { toast("Add a document first, or load the sample library.", { error: true }); return; }
    state.busy = true; setBusy(true);
    ui.hero.hidden = true; ui.newChat.hidden = false;
    ui.input.value = ""; autosize(); ui.send.disabled = true;

    ui.thread.append(el("div", { class: "msg user" }, el("div", { class: "bubble-user" }, question)));
    const stages = ["Searching documents", "Reading sources", "Writing answer"].map((t) => el("span", { class: "stage" }, el("i"), t));
    const answerEl = el("div", { class: "answer", "aria-live": "off" });
    const stagesEl = el("div", { class: "stages", "aria-hidden": "true" }, stages);
    const metaEl = el("div", { class: "meta" });
    const srcWrap = el("div", { class: "sources", hidden: true });
    const msg = el("div", { class: "msg assistant", "aria-busy": "true" }, stagesEl, answerEl, metaEl, srcWrap);
    ui.thread.append(msg); scrollDown();
    setStage(stages, 0);

    state.abort = new AbortController();
    let text = "", shown = 0, finished = null, sources = [], grounded = true, queue = "", raf = 0;

    // paced reveal makes streaming feel natural for fast (offline) and bursty (LLM) providers alike
    const pump = () => {
      if (queue) {
        const n = reduceMotion ? queue.length : (window.__lumenCharsPerFrame || Math.max(2, Math.ceil(queue.length / 28)));
        shown += n; text += queue.slice(0, n); queue = queue.slice(n);
        renderAnswerText(answerEl, text, [], true); scrollDown();
      }
      if (queue || !finished) raf = requestAnimationFrame(pump); else finish();
    };
    const finish = () => {
      const clean = finished.answer; const cited = finished.cited;
      msg.removeAttribute("aria-busy"); stagesEl.remove();
      if (!finished.grounded) {
        answerEl.replaceWith(el("div", { class: "abstain", role: "note" }, svg(ICON.info), el("div", {}, el("p", {}, clean), el("button", { class: "btn ghost small", style: "margin:6px 0 0 -14px", onclick: () => ui.input.focus() }, "Rephrase question"))));
      } else renderAnswerText(answerEl, clean, cited, false);
      const bits = [finished.grounded ? el("span", { class: "ok" }, `Grounded · ${Math.round(finished.confidence * 100)}% confidence`) : el("span", {}, "No supporting passage found"),
        `${finished.latency_ms.total} ms`, finished.degraded ? "Fallback engine" : finished.model];
      metaEl.replaceChildren(...bits.map((b) => (typeof b === "string" ? el("span", {}, b) : b)));
      if (finished.grounded) metaEl.append(el("button", { onclick: () => navigator.clipboard?.writeText(clean).then(() => toast("Copied")) }, "Copy"));
      const rate = (rating) => el("button", { class: "rate", "aria-label": rating === "up" ? "Good answer" : "Bad answer", title: rating === "up" ? "Good answer" : "Bad answer",
        onclick: async () => {
          group.replaceChildren(el("span", { class: "thanks" }, "Thanks for the feedback"));
          await api("/api/feedback", { method: "POST", headers: { "content-type": "application/json" },
            body: JSON.stringify({ rating, question, answer: clean, grounded: finished.grounded, confidence: finished.confidence, model: finished.model }) });
        } }, svg(ICON[rating]));
      const group = el("span", { class: "fb", role: "group", "aria-label": "Rate this answer" }, rate("up"), rate("down"));
      metaEl.append(group);
      if (sources.length && finished.grounded) {
        srcWrap.replaceChildren(el("div", { class: "sources-title" }, `Sources (${cited.length} cited of ${sources.length})`), ...sources.map((s) => renderSource(s, cited, (finished.evidence || {})[s.n])));
        srcWrap.hidden = false;
      }
      setStage(stages, 3);
      state.history.push({ role: "user", content: question }, { role: "assistant", content: clean });
      announce(finished.grounded ? `Answer ready. ${cited.length} source${cited.length === 1 ? "" : "s"} cited.` : "No answer found in your documents.");
      state.busy = false; setBusy(false); scrollDown(); ui.input.focus();
    };

    try {
      const res = await api("/api/chat/stream", { method: "POST", headers: { "content-type": "application/json" }, signal: state.abort.signal,
        body: JSON.stringify({ question, history: state.history.slice(-8) }) });
      if (!res.ok) throw new Error(await errText(res));
      raf = requestAnimationFrame(pump);
      const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { value, done } = await reader.read(); if (done) break;
        buf += dec.decode(value, { stream: true });
        let i; while ((i = buf.indexOf("\n\n")) >= 0) {
          const block = buf.slice(0, i); buf = buf.slice(i + 2);
          const ev = block.match(/^event: (.*)$/m)?.[1]; const data = JSON.parse(block.match(/^data: (.*)$/m)?.[1] || "{}");
          if (ev === "status") setStage(stages, data.stage === "answering" ? 2 : 0);
          else if (ev === "sources") { sources = data.sources; grounded = data.grounded; setStage(stages, 1); }
          else if (ev === "token") { if (grounded) setStage(stages, 2); queue += data.t; }
          else if (ev === "reset") { queue = ""; text = ""; }
          else if (ev === "done") finished = data;
        }
      }
    } catch (err) {
      cancelAnimationFrame(raf);
      msg.removeAttribute("aria-busy"); stagesEl.remove();
      if (err.name === "AbortError") { metaEl.replaceChildren(el("span", {}, "Stopped")); if (text) renderAnswerText(answerEl, text, [], false); else answerEl.remove(); }
      else { answerEl.replaceWith(el("div", { class: "abstain", role: "alert" }, svg(ICON.info), el("p", {}, `Something went wrong: ${err.message}. Your question is still in the box, so you can try again.`))); ui.input.value = question; autosize(); }
      state.busy = false; setBusy(false);
    }
  }

  function setStage(stages, active) {
    stages.forEach((s, i) => { s.className = "stage" + (i < active ? " done" : i === active ? " active" : ""); });
  }
  function setBusy(b) { ui.send.hidden = b; ui.stop.hidden = !b; ui.send.disabled = b || !ui.input.value.trim(); }
  function scrollDown() { ui.conv.scrollTo({ top: ui.conv.scrollHeight, behavior: reduceMotion ? "auto" : "smooth" }); }
  function autosize() { ui.input.style.height = "auto"; ui.input.style.height = Math.min(ui.input.scrollHeight, 140) + "px"; }

  // ---------- events ----------
  ui.form.addEventListener("submit", (e) => { e.preventDefault(); ask(ui.input.value); });
  ui.input.addEventListener("input", () => { autosize(); ui.send.disabled = state.busy || !ui.input.value.trim(); });
  ui.input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(ui.input.value); } });
  ui.stop.addEventListener("click", () => state.abort?.abort());
  ui.newChat.addEventListener("click", () => { state.history = []; ui.thread.querySelectorAll(".msg").forEach((m) => m.remove()); ui.hero.hidden = false; ui.newChat.hidden = true; ui.input.focus(); });
  $("#add-btn").addEventListener("click", () => $("#file-input").click());
  $("#file-input").addEventListener("change", (e) => { upload([...e.target.files]); e.target.value = ""; });
  $("#load-samples").addEventListener("click", loadSamples);
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && document.activeElement !== ui.input && !e.metaKey && !e.ctrlKey) { e.preventDefault(); ui.input.focus(); }
    if (e.key === "Escape" && state.busy) state.abort?.abort();
    if (e.key === "Escape") closeSide();
  });

  // drag & drop
  let depth = 0; const drop = $("#drop");
  addEventListener("dragenter", (e) => { if (e.dataTransfer?.types?.includes("Files")) { depth++; drop.hidden = false; } });
  addEventListener("dragleave", () => { depth = Math.max(0, depth - 1); if (!depth) drop.hidden = true; });
  addEventListener("dragover", (e) => e.preventDefault());
  addEventListener("drop", (e) => { e.preventDefault(); depth = 0; drop.hidden = true; if (e.dataTransfer.files.length) upload([...e.dataTransfer.files]); });

  // narrow-screen sidebar
  const side = $("#sidebar"), scrim = $("#scrim"), menu = $("#menu-btn");
  function closeSide() { side.classList.remove("open"); scrim.hidden = true; menu.setAttribute("aria-expanded", "false"); }
  menu.addEventListener("click", () => { side.classList.add("open"); scrim.hidden = false; menu.setAttribute("aria-expanded", "true"); });
  scrim.addEventListener("click", closeSide);

  // demo hook used by the video recorder and tests
  window.__lumen = { ask, loadDocs, state };

  (async () => {
    try {
      state.auth = (await fetch("/api/config").then((r) => r.json())).auth;
      if (state.auth === "accounts") { if (state.email) { $("#account-email").textContent = state.email; $("#account").hidden = false; } else await showAuth(); }
      await loadDocs();
    } catch (e) { toast("Couldn’t reach the server. Check that it is running.", { error: true, ms: 9000 }); }
  })();
  ui.input.focus();
})();
