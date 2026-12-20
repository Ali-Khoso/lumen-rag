/* Injected only by demo/record.py: intro/outro cards, captions and a visible cursor for the screen recording. */
(() => {
  const css = `
  .dm{position:fixed;inset:0;z-index:9999;pointer-events:none;font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Inter",system-ui,sans-serif}
  .dm-card{position:absolute;inset:0;display:grid;place-items:center;text-align:center;color:#f5f5f7;background:radial-gradient(1200px 700px at 50% 38%,#10264f 0%,#050816 62%,#000 100%);opacity:1;transition:opacity .9s cubic-bezier(.22,1,.36,1),transform .9s cubic-bezier(.22,1,.36,1),filter .9s;pointer-events:auto}
  .dm-card.off{opacity:0;transform:scale(1.04);filter:blur(14px);pointer-events:none}
  .dm-orb{width:132px;height:132px;border-radius:34px;margin:0 auto 34px;background:linear-gradient(160deg,#5ac8fa,#0a84ff 55%,#5e5ce6);box-shadow:0 0 0 1px rgba(255,255,255,.25) inset,0 30px 90px rgba(10,132,255,.55);display:grid;place-items:center;animation:orb 1.1s cubic-bezier(.22,1,.36,1) both,float 3.6s ease-in-out 1.1s infinite}
  .dm-orb svg{width:84px;height:84px}
  .dm-orb svg g{transform-origin:16px 16px;animation:spin 14s linear infinite}
  .dm h1{margin:0;font-size:92px;line-height:1;font-weight:700;letter-spacing:-.045em;background:linear-gradient(180deg,#fff,#9ec5ff);-webkit-background-clip:text;color:transparent;animation:rise 1s .25s cubic-bezier(.22,1,.36,1) both}
  .dm p{margin:20px 0 0;font-size:30px;font-weight:500;letter-spacing:-.02em;color:#a9b4c8;animation:rise 1s .5s cubic-bezier(.22,1,.36,1) both}
  .dm-pills{display:flex;gap:12px;justify-content:center;flex-wrap:wrap;margin-top:34px;max-width:900px}
  .dm-pills span{padding:10px 20px;border-radius:99px;background:rgba(255,255,255,.09);box-shadow:0 0 0 1px rgba(255,255,255,.14) inset;font-size:21px;font-weight:500;color:#e6ecf7;animation:rise .8s cubic-bezier(.22,1,.36,1) both}
  .dm-url{margin-top:38px;font-size:26px;font-weight:600;letter-spacing:-.01em;color:#6cb2ff;animation:rise .9s 1.1s cubic-bezier(.22,1,.36,1) both}
  .dm-cap{position:absolute;left:788px;top:4px;transform:translate(-50%,-14px) scale(.96);opacity:0;padding:12px 24px;border-radius:99px;background:rgba(28,28,30,.82);color:#fff;font-size:21px;font-weight:600;letter-spacing:-.015em;backdrop-filter:blur(20px) saturate(180%);box-shadow:0 12px 40px rgba(0,0,0,.28);transition:opacity .45s cubic-bezier(.22,1,.36,1),transform .45s cubic-bezier(.22,1,.36,1);white-space:nowrap}
  .dm-cap.on{opacity:1;transform:translate(-50%,0) scale(1)}
  .dm-cap b{display:inline-grid;place-items:center;width:26px;height:26px;margin-right:12px;border-radius:50%;background:#0a84ff;font-size:15px}
  .dm-cur{position:absolute;left:0;top:0;width:30px;height:30px;transform:translate(640px,420px);transition:transform .8s cubic-bezier(.45,.05,.2,1);filter:drop-shadow(0 3px 6px rgba(0,0,0,.4));opacity:0}
  .dm-cur.on{opacity:1}
  .dm-rip{position:absolute;width:20px;height:20px;margin:-10px 0 0 -10px;border-radius:50%;border:3px solid rgba(10,132,255,.9);animation:rip .6s ease-out forwards}
  @keyframes orb{from{opacity:0;transform:scale(.5) translateY(30px)}}
  @keyframes float{50%{transform:translateY(-8px)}}
  @keyframes spin{to{transform:rotate(360deg)}}
  @keyframes rise{from{opacity:0;transform:translateY(22px)}}
  @keyframes rip{from{opacity:1;transform:scale(.3)}to{opacity:0;transform:scale(3)}}`;
  const sun = `<svg viewBox="0 0 32 32"><circle cx="16" cy="16" r="5.2" fill="#fff"/><g stroke="#fff" stroke-width="1.8" stroke-linecap="round" opacity=".9"><path d="M16 4.6v3M16 24.4v3M4.6 16h3M24.4 16h3M8 8l2.1 2.1M21.9 21.9 24 24M24 8l-2.1 2.1M10.1 21.9 8 24"/></g></svg>`;
  const boot = () => {
    const st = document.createElement('style'); st.textContent = css; document.head.append(st);
    const root = document.createElement('div'); root.className = 'dm'; root.id = 'dm';
    root.innerHTML = `<div class="dm-card" id="dm-title"><div><div class="dm-orb">${sun}</div><h1>Lumen</h1><p>Production-grade RAG. Answers with receipts.</p></div></div>
      <div class="dm-cap" id="dm-cap"></div>
      <svg class="dm-cur" id="dm-cur" viewBox="0 0 24 24"><path d="M4 2l15 9.4-6.6 1.5 3.7 6.8-2.9 1.6-3.7-6.8L4.7 19z" fill="#fff" stroke="#111" stroke-width="1.4" stroke-linejoin="round"/></svg>`;
    document.body.append(root);
    const $ = (id) => document.getElementById(id);
    window.__demo = {
      hideTitle: () => $('dm-title').classList.add('off'),
      caption: (n, t) => { const c = $('dm-cap'); if (!t) { c.classList.remove('on'); return; } c.innerHTML = `<b>${n}</b>${t}`; c.classList.add('on'); },
      cursor: (x, y) => { const c = $('dm-cur'); c.classList.add('on'); c.style.transform = `translate(${x}px,${y}px)`; },
      click: (x, y) => { const r = document.createElement('div'); r.className = 'dm-rip'; r.style.left = x + 'px'; r.style.top = y + 'px'; root.append(r); setTimeout(() => r.remove(), 700); },
      outro: () => {
        const d = document.createElement('div'); d.className = 'dm-card off'; d.id = 'dm-out';
        d.innerHTML = `<div><div class="dm-orb" style="width:96px;height:96px;border-radius:26px;margin-bottom:26px;animation:none">${sun.replace('<svg','<svg style="width:62px;height:62px"')}</div><h1 style="font-size:70px;animation:none">Lumen</h1>
          <div class="dm-pills">${['FastAPI','Hybrid search','pgvector','Token budgeting','Eval-gated CI','Apple-style UI'].map((t, i) => `<span style="animation-delay:${.35 + i * .12}s">${t}</span>`).join('')}</div>
          <div class="dm-url">github.com/Ali-Khoso/lumen-rag</div></div>`;
        root.append(d); void d.offsetWidth; d.classList.remove('off');
      },
    };
  };
  document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', boot) : boot();
})();
