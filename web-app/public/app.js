const API = '';  // same host — FastAPI serves both frontend and API

let allClients = [];
let letters = [];      // results of the last run that have text
let shown = null;      // client_id of the letter on screen
const runs = { ok: 0, bad: 0 };
const $ = (id) => document.getElementById(id);

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const hhmm = (d = new Date()) => d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });

// ------------------------------------------------------------------ //
// Header: clock and API state
// ------------------------------------------------------------------ //
function tick() { $('clock').textContent = `${hhmm()} BRT`; }
setInterval(tick, 15000); tick();

function setApi(up, text) {
  const el = $('api-state');
  el.className = `online ${up ? 'up' : 'down'}`;
  el.innerHTML = `<i></i>${esc(text)}`;
}

function notice(msg) {
  const n = $('notice');
  n.hidden = !msg;
  n.textContent = msg || '';
}

// ------------------------------------------------------------------ //
// Clients
// ------------------------------------------------------------------ //
async function loadClients() {
  try {
    const res = await fetch(`${API}/api/clients`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    allClients = await res.json();
    setApi(true, 'API online');
    $('all-count').textContent = allClients.length;
    renderClientList();
  } catch (err) {
    setApi(false, 'API fora do ar');
    notice(`Não consegui carregar os clientes (${err.message}). Confira se o backend está rodando.`);
    $('client-list').innerHTML = '<p class="empty-state">Erro ao carregar clientes.</p>';
  }
}

function renderClientList() {
  const q = $('search').value.trim().toLowerCase();
  const picked = new Set(getSelectedIds());
  const list = allClients.filter((c) => !q || `${c.name} ${c.email}`.toLowerCase().includes(q));

  if (!list.length) {
    $('client-list').innerHTML = `<p class="empty-state">${allClients.length ? 'Nenhum cliente com esse nome.' : 'Nenhum cliente cadastrado.'}</p>`;
    return;
  }

  $('client-list').innerHTML = list.map((c) => `
    <label class="client-item${picked.has(c.id) ? ' selected' : ''}" data-id="${esc(c.id)}">
      <input type="checkbox" value="${esc(c.id)}"${picked.has(c.id) ? ' checked' : ''} />
      <div>
        <div class="client-name">${esc(c.name)}</div>
        <div class="client-sub">${esc(c.email)}</div>
        <div class="client-sub">Assessor: ${esc(c.advisor_name)}</div>
        <div class="client-state" id="state-${esc(c.id)}">Sem carta este mês</div>
      </div>
    </label>`).join('');

  document.querySelectorAll('.client-item input').forEach((cb) =>
    cb.addEventListener('change', () => {
      cb.closest('.client-item').classList.toggle('selected', cb.checked);
      syncSelection();
    }));
  syncSelection();
}

const selected = new Set();
function getSelectedIds() { return [...selected]; }
function syncSelection() {
  document.querySelectorAll('.client-item input').forEach((cb) => {
    if (cb.checked) selected.add(cb.value); else selected.delete(cb.value);
  });
  $('sel-count').textContent = selected.size;
  $('btn-generate').disabled = selected.size === 0;
  const ready = selected.size > 0 && [...selected].every((id) => plans[id]);
  $('btn-generate').textContent = ready
    ? (selected.size > 1 ? `Aprovar e escrever ${selected.size} cartas` : 'Aprovar e escrever carta')
    : (selected.size > 1 ? `Propor plano para ${selected.size}` : 'Propor plano');
  loadInputs([...selected][0]);
  $('btn-all').textContent = selected.size === allClients.length && allClients.length ? 'Limpar seleção' : 'Selecionar todos';
}

$('search').addEventListener('input', renderClientList);
$('btn-all').addEventListener('click', () => {
  const all = selected.size !== allClients.length;
  selected.clear();
  if (all) allClients.forEach((c) => selected.add(c.id));
  document.querySelectorAll('.client-item input').forEach((cb) => {
    cb.checked = all;
    cb.closest('.client-item').classList.toggle('selected', all);
  });
  syncSelection();
});

function setClientState(id, cls, text) {
  const el = document.getElementById(`state-${id}`);
  if (el) { el.className = `client-state ${cls}`; el.textContent = text; }
}


// ------------------------------------------------------------------ //
// Flow map (shown only when "Esconder processo" is off).
// Dot matrix behind, the 4 inputs on the left with the data actually loaded
// for the selected client, then Python facts -> LLM recommendation ->
// verifier (loops back once if it rejects) -> LLM letter -> PDF.
// ------------------------------------------------------------------ //
const brl = (v) => 'R$ ' + Number(v).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const pct = (v) => Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + '%';
const pct1 = (v) => Number(v).toLocaleString('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + '%';
const factsCache = {};
let flowStage = -1;
let flowInputs = null;   // [[label, value], ...] for the 4 inputs

async function loadInputs(id) {
  if (!id) { flowInputs = null; flowMap(flowStage); return; }
  try {
    if (!factsCache[id]) {
      const r = await fetch(`${API}/api/facts/${encodeURIComponent(id)}`);
      if (!r.ok) throw new Error();
      factsCache[id] = await r.json();
    }
    const f = factsCache[id];
    const pos = f.stocks.length + f.funds.length + f.bonds.length;
    flowInputs = [
      `${brl(f.totals.patrimony_brl)} · ${pos} posições`,
      `${f.client.risk_profile} · ${f.alerts.length} alertas`,
      `XP ${f.dates.macro_report_date.split('-').reverse().join('/')} · Selic ${pct(f.market.selic_pct)}`,
      `ações ${f.equities_month.return_pct >= 0 ? '+' : ''}${pct(f.equities_month.return_pct)} no mês · CDI ${pct(f.market.cdi_period_pct)}`,
    ];
  } catch { flowInputs = null; }
  flowMap(flowStage);
}

const FLOW_IN = [['Carteira', 64], ['Perfil de risco', 144], ['Análise macro', 224], ['Dividendos e preços', 304]];
const N = { facts: [380, 184], rec: [490, 184], ver: [600, 184], letter: [710, 184], pdf: [795, 184] };
function flowMap(stage = -1) {   // -1 idle, 0..4 running step, 5 done
  flowStage = stage;
  const lane = (a, b) => `M${a[0]},${a[1]} C${a[0] + 100},${a[1]} ${b[0] - 110},${b[1]} ${b[0]},${b[1]}`;
  const on = (i) => stage >= i;
  const cls = (i) => (stage === i ? 'ln now' : stage - 1 === i ? 'ln on fresh' : on(i) ? 'ln on' : 'ln');
  const node = (xy, label, i, sq, sub) => `
    <g class="nd${on(i) ? ' on' : ''}${stage === i ? ' now' : ''}">
      ${sq ? `<rect x="${xy[0] - 5}" y="${xy[1] - 5}" width="10" height="10"/>` : `<circle cx="${xy[0]}" cy="${xy[1]}" r="4"/>`}
      <text x="${xy[0]}" y="${xy[1] - 16}" text-anchor="middle" class="lbl strong">${label}</text>
      ${sub ? `<text x="${xy[0]}" y="${xy[1] + 24}" text-anchor="middle" class="lbl">${sub}</text>` : ''}
    </g>`;
  $('flowmap').innerHTML = `
  <svg viewBox="0 0 830 370" role="img" aria-label="Fluxo: dados do cliente, fatos em Python, recomendação da LLM, verificador, carta e PDF">
    <defs>
      <pattern id="fm-dots" width="9" height="9" patternUnits="userSpaceOnUse"><rect x="3.8" y="3.8" width="1.4" height="1.4" fill="var(--dot)"/></pattern>
      <radialGradient id="fm-fade"><stop offset=".55" stop-color="#fff"/><stop offset="1" stop-color="#000"/></radialGradient>
      <mask id="fm-mask"><rect width="830" height="370" fill="url(#fm-fade)"/></mask>
    </defs>
    <rect width="830" height="370" fill="url(#fm-dots)" mask="url(#fm-mask)"/>
    ${FLOW_IN.map(([, y]) => `<path class="${cls(0)}" pathLength="1" d="${lane([250, y], N.facts)}"/>`).join('')}
    <path class="${cls(1)}" pathLength="1" d="M${N.facts[0]},${N.facts[1]} L${N.rec[0]},${N.rec[1]}"/>
    <path class="${cls(2)}" pathLength="1" d="M${N.rec[0]},${N.rec[1]} L${N.ver[0]},${N.ver[1]}"/>
    <path class="ln" d="M${N.ver[0]},${N.ver[1] + 8} C${N.ver[0] - 20},${N.ver[1] + 70} ${N.rec[0] + 20},${N.rec[1] + 70} ${N.rec[0]},${N.rec[1] + 8}" stroke-dasharray="3 3"/>
    <text x="${(N.rec[0] + N.ver[0]) / 2}" y="${N.rec[1] + 72}" text-anchor="middle" class="lbl">reprovou: refaz</text>
    <path class="${cls(3)}" pathLength="1" d="M${N.ver[0]},${N.ver[1]} L${N.letter[0]},${N.letter[1]}"/>
    <path class="${cls(4)}" pathLength="1" d="M${N.letter[0]},${N.letter[1]} L${N.pdf[0]},${N.pdf[1]}"/>
    ${FLOW_IN.map(([name, y], i) => `
      <g class="nd in${on(0) ? ' on' : ''}">
        <circle cx="250" cy="${y}" r="3"/>
        <text x="238" y="${y + 1}" text-anchor="end" class="lbl strong">${name}</text>
        <text x="238" y="${y + 15}" text-anchor="end" class="val">${flowInputs ? esc(flowInputs[i]) : 'escolha um cliente'}</text>
      </g>`).join('')}
    ${node(N.facts, 'Fatos e cercas', 0, true, 'Python')}
    ${node(N.rec, 'Recomendação', 1, false, 'LLM · JSON')}
    ${node(N.ver, 'Verificador', 2, true, 'Python')}
    ${node(N.letter, 'Carta', 3, false, 'LLM')}
    ${node(N.pdf, 'PDF', 4, true, '')}
  </svg>`;
}

// ------------------------------------------------------------------ //
// Steps (the API answers once, so the middle steps advance on a timer)
// ------------------------------------------------------------------ //
let stepTimer = null;
function setSteps(state, from = 0, last = 3) {
  const divs = [...document.querySelectorAll('#steps div')];
  clearInterval(stepTimer);
  divs.forEach((d) => (d.className = ''));
  if (state === 'idle') { flowMap(-1); return; }
  if (state === 'done') { divs.forEach((d) => d.classList.add('done')); flowMap(5); return; }
  if (state === 'fail') { divs.forEach((d) => d.classList.add('fail')); return; }
  if (state === 'review') { divs.forEach((d, j) => (d.className = j < 3 ? 'done' : j === 3 ? 'now' : '')); flowMap(3); return; }
  let i = from;
  const paint = () => { divs.forEach((d, j) => (d.className = j < i ? 'done' : j === i ? 'now' : '')); flowMap(i); };
  paint();
  stepTimer = setInterval(() => { if (i < last) { i++; paint(); } }, 6000);
}

// Hide process: on by default; the advisor sees only clients, letter and runs.
const hide = $('hide-process');
const applyHide = () => {
  document.body.classList.toggle('hide-process', hide.checked);
  try { localStorage.setItem('hide-process', hide.checked ? '1' : '0'); } catch {}
};
try { if (localStorage.getItem('hide-process') === '0') hide.checked = false; } catch {}
hide.addEventListener('change', applyHide);
applyHide();

// ------------------------------------------------------------------ //
// Two steps: 1) propose plan (facts + fences + LLM orders + verifier) and
// let the advisor review; 2) approve -> letter + PDF.
// ------------------------------------------------------------------ //
let plans = {};          // client_id -> proposed plan waiting for approval
const pending = () => getSelectedIds().filter((id) => plans[id]);

async function post(path, body) {
  const res = await fetch(`${API}${path}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

function resetLetterCell(msg) {
  document.querySelector('.cell.letter').classList.remove('has-letter');
  $('letter-body').innerHTML = `<p class="waiting">${msg}</p>`;
  $('plan').hidden = true;
  document.querySelector('.cell.letter .letter-tabs')?.remove();
  document.querySelector('.cell.letter .letter-actions')?.remove();
}

// ---------- progress bar while the plan or the letter is being made
// The server answers once per client, so the % moves for real when each client finishes;
// between answers it advances by the usual time of each step and stops at 95% until the answer comes.
function startProgress(ids, expectedSecs, stages) {
  const t0 = performance.now();
  const done = new Set();
  $('letter-body').innerHTML = `<div class="progress"><div class="progress-top"><span class="progress-step"></span><span class="progress-pct">0%</span></div><div class="progress-bar"><i></i></div><div class="progress-sub"></div></div>`;
  const paint = () => {
    const el = (performance.now() - t0) / 1000;
    const partial = Math.min(0.95, 1 - Math.exp(-el / (expectedSecs * 0.6)));
    const pct = Math.round(((done.size + partial * (ids.length - done.size)) / ids.length) * 100);
    const stage = stages.find((st) => partial < st[0]) || stages[stages.length - 1];
    const box = document.querySelector('.progress');
    if (!box) return;
    box.querySelector('.progress-pct').textContent = `${pct}%`;
    box.querySelector('i').style.width = `${pct}%`;
    box.querySelector('.progress-step').textContent = stage[1];
    box.querySelector('.progress-sub').textContent = ids.length > 1 ? `${done.size} de ${ids.length} clientes prontos` : '';
  };
  paint();
  const timer = setInterval(paint, 250);
  return { done: (id) => { done.add(id); paint(); }, stop: () => clearInterval(timer) };
}

$('btn-generate').addEventListener('click', async () => {
  const ids = getSelectedIds();
  if (!ids.length) return;
  const btn = $('btn-generate');
  const writing = ids.every((id) => plans[id]);
  btn.disabled = true;
  btn.classList.add('busy');
  notice('');
  const started = performance.now();

  if (!writing) {
    // ---------- step 1: propose
    btn.textContent = 'Montando o plano…';
    ids.forEach((id) => setClientState(id, 'run', 'Montando plano…'));
    $('letter-meta').textContent = 'Calculando a ficha, pedindo as ordens à LLM e verificando. Uns 15 segundos por cliente.';
    resetLetterCell('');
    setSteps('run', 0, 2);
    const prog = startProgress(ids, 15, [[0.2, 'Lendo a carteira e calculando a ficha'], [0.8, 'IA montando as ordens'], [1, 'Python verificando as ordens']]);
    try {
      const res = (await Promise.all(ids.map((id) =>
        post('/api/plan', { client_ids: [id] }).then((r) => { prog.done(id); return r; })))).flat();
      prog.stop();
      res.forEach((r) => {
        if (r.status === 'success') { plans[r.client_id] = r; setClientState(r.client_id, 'run', 'Plano para revisar'); }
        else { setClientState(r.client_id, 'bad', 'Falhou'); logRun(r); }
      });
      const ok = res.filter((r) => r.status === 'success');
      if (!ok.length) throw new Error(res[0]?.error || 'nenhum plano voltou');
      setSteps('review');
      showReview(ok);
    } catch (err) {
      prog.stop();
      setSteps('fail');
      notice(`Erro ao montar o plano: ${err.message}`);
      $('letter-meta').textContent = 'O plano falhou.';
    } finally { btn.classList.remove('busy'); syncSelection(); }
    return;
  }

  // ---------- step 2: approved -> letter
  const approved = {};
  ids.forEach((id) => {
    approved[id] = [...document.querySelectorAll(`.review[data-id="${CSS.escape(id)}"] input.ap:checked`)].map((c) => +c.value);
  });
  $('approve-box')?.remove();
  btn.textContent = `Escrevendo ${ids.length > 1 ? `${ids.length} cartas` : 'a carta'}…`;
  ids.forEach((id) => setClientState(id, 'run', 'Escrevendo…'));
  $('letter-meta').textContent = 'A LLM está escrevendo a carta com as ordens aprovadas.';
  setSteps('run', 3, 4);
  resetLetterCell('');
  const prog = startProgress(ids, 12, [[0.7, 'IA escrevendo a carta'], [0.9, 'Python conferindo os números'], [1, 'Montando o PDF']]);
  try {
    const results = (await Promise.all(ids.map((id) =>
      post('/api/generate', { client_ids: [id], approved: { [id]: approved[id] } }).then((r) => { prog.done(id); return r; })))).flat();
    prog.stop();
    ids.forEach((id) => delete plans[id]);
    resetLetterCell('');
    onResults(results, Math.round((performance.now() - started) / 1000));
  } catch (err) {
    prog.stop();
    setSteps('fail');
    ids.forEach((id) => setClientState(id, 'bad', 'Falhou'));
    notice(`Erro ao gerar: ${err.message}`);
    logRun({ client_name: ids.join(', '), status: 'error', error: err.message });
  } finally { btn.classList.remove('busy'); syncSelection(); }
});

function onResults(results, secs) {
  const anyOk = results.some((r) => r.status === 'success');
  setSteps(anyOk ? 'done' : 'fail');
  $('k-time').textContent = `${secs}s`;
  results.forEach((r) => {
    setClientState(r.client_id, r.status === 'success' ? 'ok' : 'bad',
      r.status === 'success' ? `Carta pronta · ${hhmm()}` : 'Falhou');
    logRun(r);
  });
  letters = results.filter((r) => r.status === 'success' && r.letter_text);
  if (letters.length) showLetter(letters[0].client_id);
  else $('letter-meta').textContent = 'Nenhuma carta voltou com texto.';
}

// ------------------------------------------------------------------ //
// Review screen (before the letter): orders with the alert that triggered
// them, allocation before/after against the band, alerts and the fences
// the LLM had to respect.
// ------------------------------------------------------------------ //
const ACT = { buy: 'Comprar', sell: 'Vender', review: 'Revisar' };
const STEP = { macro: 'Resumo do macro', recommend: 'Recomendação', fit: 'Ajuste de valores pelo Python', letter: 'Carta' };

function allocChart(rows) {
  const sc = 60, W = 640, rowH = 30, x0 = 170, vw = 110;
  const X = (v) => x0 + Math.min(v, sc) / sc * (W - x0 - vw);
  const ticks = [0, 10, 20, 30, 40, 50, 60];
  return `<svg class="achart" viewBox="0 0 ${W} ${rows.length * rowH + 26}" role="img" aria-label="Alocação antes e depois, com a faixa alvo">
    ${ticks.map((t) => `<line x1="${X(t)}" x2="${X(t)}" y1="0" y2="${rows.length * rowH}" class="grid"/>
      <text x="${X(t)}" y="${rows.length * rowH + 16}" text-anchor="middle" class="tk">${t}%</text>`).join('')}
    ${rows.map((a, i) => {
      const y = i * rowH, [lo, hi] = a.target_pct;
      const inBand = a.pct_after >= lo - 0.05 && a.pct_after <= hi + 0.05;
      return `<text x="0" y="${y + 20}" class="lb">${esc(a.label)}</text>
        <rect x="${X(lo)}" y="${y + 6}" width="${Math.max(X(hi) - X(lo), 2)}" height="20" class="band"/>
        <rect x="${x0}" y="${y + 9}" width="${X(a.pct_before) - x0}" height="5" class="before"/>
        <rect x="${x0}" y="${y + 17}" width="${X(a.pct_after) - x0}" height="5" class="after${inBand ? '' : ' out'}"/>
        <text x="${W}" y="${y + 20}" text-anchor="end" class="v">${pct1(a.pct_before)} → ${pct1(a.pct_after)}</text>`;
    }).join('')}
  </svg>
  <div class="legend"><span><i class="before"></i>hoje</span><span><i class="after"></i>depois das ordens</span><span><i class="band"></i>faixa alvo (Moderado)</span></div>`;
}

function stepLog(steps, stats) {
  return `<div class="step-log">${(steps || []).map((st) => {
    const errs = st.errors || st.unknown_numbers || st.removed_numbers || [];
    const name = `${STEP[st.step] || st.step}${st.attempt === 'reused' ? ' · reaproveitado do mês' : st.attempt === 'python' ? (st.note ? ` (${st.note})` : '') : st.attempt ? ` · tentativa ${st.attempt}` : ''}`;
    return errs.length
      ? `<div class="rej">✕ ${esc(name)}: verificador reprovou (${esc(errs.join('; '))})</div>`
      : `<div>✓ ${esc(name)}: aprovado</div>`;
  }).join('')}${stats ? `<div>${stats.input_tokens + stats.output_tokens} tokens · US$ ${stats.cost_usd.toFixed(4)} · ${stats.seconds}s</div>` : ''}</div>`;
}

function reviewBlock(r) {
  const f = r.facts;
  const alerts = Object.fromEntries(f.alerts.map((a) => [a.id, a.text]));
  const FACT = { suggested_class_change_brl: 'Meta de alocação do perfil (cálculo do Python)', class_room: 'Meta de alocação do perfil (cálculo do Python)',
    buy_universe: 'Lista de compras permitidas (pagadoras de dividendos)', allocation: 'Alocação fora da faixa do perfil',
    renda_fixa: 'Renda fixa abaixo da faixa do perfil', acoes: 'Ações fora da faixa do perfil', caixa: 'Caixa acima de 5%', macro: 'Cenário macro do mês' };
  const why = (o) => (o.evidence || []).map((e) => alerts[e] || FACT[e.split('.').pop()]).filter(Boolean)[0] || (o.evidence || []).join(', ');
  const fx = f.fences;
  const room = Object.entries(fx.class_room).map(([k, v]) => {
    const lab = f.allocation.find((a) => a.class === k)?.label || k;
    const [mn, mx] = v.change_to_enter_band_brl;
    return `<tr><td>${esc(lab)}</td><td class="n">${brl(v.now_brl)}</td><td class="n">${brl(v.band_brl[0])} – ${brl(v.band_brl[1])}</td>
      <td class="n">${mn > 0 ? '+' : ''}${brl(mn)} a ${mx > 0 ? '+' : ''}${brl(mx)}</td></tr>`;
  }).join('');
  return `<section class="review" data-id="${esc(r.client_id)}">
    <h3>${esc(r.client_name)} · plano proposto para revisão</h3>
    <div class="client-facts">
      <span><b>Perfil</b>${esc(f.client.risk_profile)}</span>
      <span><b>Patrimônio</b>${brl(f.totals.patrimony_brl)}</span>
      <span><b>Investido</b>${brl(f.totals.invested_brl)}</span>
      <span><b>Caixa</b>${brl(f.totals.cash_brl)}</span>
    </div>
    <p class="sum">${esc(r.plan_summary || '')}</p>
    <table><thead><tr><th></th><th>Ação</th><th>Ativo</th><th class="n">Valor</th><th>Motivo</th><th>Alerta que disparou</th></tr></thead><tbody>
    ${r.orders.map((o, i) => `<tr><td><input type="checkbox" class="ap" value="${i}" checked aria-label="Aprovar ordem ${i + 1}"/></td>
      <td class="act ${o.action}">${ACT[o.action] || o.action}</td><td>${esc(o.asset)}</td>
      <td class="n">${o.amount_brl ? brl(o.amount_brl) : '—'}${o.adjusted_by_python ? '<span class="adj" title="Valor ajustado pelo Python para a classe caber na faixa">ajustado</span>' : ''}</td><td>${esc(o.reason)}</td><td class="ev">${esc(why(o))}</td></tr>`).join('')}
    </tbody></table>
    <h4>Alocação: hoje e depois das ordens</h4>
    ${allocChart(r.allocation_after)}
    ${(r.warnings || []).map((w) => `<div class="warn">${esc(w)}</div>`).join('')}
    <details><summary>O que a IA recebeu: alertas e limites</summary>
      <h4>Alertas calculados pelo Python</h4>
      <ul class="alerts">${f.alerts.map((a) => `<li><span class="mono">${esc(a.id)}</span> ${esc(a.text)}</li>`).join('')}</ul>
      <h4>Quanto cada classe pode mexer (R$)</h4>
      <table><thead><tr><th>Classe</th><th class="n">Hoje</th><th class="n">Faixa</th><th class="n">Mudança para entrar na faixa</th></tr></thead><tbody>${room}</tbody></table>
      <h4>O que pode comprar e até quanto</h4>
      <table><thead><tr><th>Ativo</th><th>Classe</th><th class="n">Máximo</th></tr></thead><tbody>
      ${fx.buy_universe.map((b) => `<tr><td>${esc(b.asset)}</td><td>${esc(b.asset_class)}</td><td class="n">${b.max_buy_brl == null ? 'até o caixa' : brl(b.max_buy_brl)}</td></tr>`).join('')}
      </tbody></table>
      <p class="sum">Caixa disponível: ${brl(fx.cash_available_brl)}. Regras: ${fx.rules.map(esc).join(' ')}</p>
    </details>
    ${stepLog(r.steps, r.stats)}
  </section>`;
}

// Approve button at the top of the right column, always in view while the plans are reviewed
function showApproveBox(list) {
  $('approve-box')?.remove();
  const box = document.createElement('div');
  box.id = 'approve-box';
  box.className = 'approve-box';
  const n = list.length;
  box.innerHTML = `<p class="label">${n > 1 ? `${n} planos para revisar` : 'Plano para revisar'}</p>
    <p class="approve-hint">Desmarque as ordens que não quiser. ${n > 1 ? 'As abas mostram o plano de cada cliente.' : ''}</p>
    <button type="button" class="btn primary" id="btn-approve-top">${n > 1 ? `Aprovar todos e escrever ${n} cartas` : 'Aprovar e escrever carta'}</button>`;
  document.querySelector('.cell.runs .kpis').after(box);
  $('btn-approve-top').addEventListener('click', () => { if (!$('btn-generate').disabled) $('btn-generate').click(); });
}

function showReview(list) {
  const el = $('plan');
  el.innerHTML = list.map(reviewBlock).join('');
  el.hidden = false;
  // one tab per client: every plan stays in the page (approval reads all of them), only one is shown
  document.querySelector('.cell.letter .letter-tabs')?.remove();
  if (list.length > 1) {
    const pick = (id) => {
      el.querySelectorAll('.review').forEach((b) => { b.hidden = b.dataset.id !== id; });
      tabs.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', b.dataset.id === id));
      el.scrollTop = 0;
    };
    const tabs = document.createElement('div');
    tabs.className = 'letter-tabs';
    tabs.innerHTML = list.map((r) =>
      `<button type="button" data-id="${esc(r.client_id)}">${esc(r.client_name)} <span class="tab-n">${(r.orders || []).length} ordens</span></button>`).join('');
    tabs.addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) pick(b.dataset.id); });
    $('steps').after(tabs);
    pick(list[0].client_id);
  }
  el.querySelectorAll('input.ap').forEach((c) => c.addEventListener('change', () => {
    c.closest('tr').classList.toggle('off', !c.checked);
  }));
  showApproveBox(list);
  $('letter-meta').textContent = 'Revise o plano. Desmarque o que não quiser e aprove para escrever a carta.';
  $('letter-body').innerHTML = '<p class="waiting">A carta é escrita depois que você aprovar o plano.</p>';
  syncSelection();
}

// ------------------------------------------------------------------ //
// Letter preview
// ------------------------------------------------------------------ //
function formatLetter(text) {
  const out = [];
  let list = [];
  const flush = () => { if (list.length) { out.push(`<ul>${list.join('')}</ul>`); list = []; } };
  text.split(/\r?\n/).forEach((raw) => {
    const line = raw.trim();
    if (!line) { flush(); return; }
    const heading = line.replace(/[:#*]/g, '').trim();
    if (heading.length > 3 && heading.length < 60 && heading === heading.toUpperCase() && /[A-ZÁÉÍÓÚÂÊÔÃÕÇ]/.test(heading)) {
      flush(); out.push(`<h3>${esc(heading)}</h3>`); return;
    }
    const bullet = line.match(/^[-•*]\s+(.*)$/);
    if (bullet) { list.push(`<li>${esc(bullet[1])}</li>`); return; }
    flush(); out.push(`<p>${esc(line)}</p>`);
  });
  flush();
  return out.join('');
}

function showLetter(id) {
  const r = letters.find((l) => l.client_id === id);
  if (!r) return;
  shown = id;
  const cell = document.querySelector('.cell.letter');
  cell.querySelector('.letter-tabs')?.remove();
  cell.querySelector('.letter-actions')?.remove();

  if (letters.length > 1) {
    const tabs = document.createElement('div');
    tabs.className = 'letter-tabs';
    tabs.innerHTML = letters.map((l) =>
      `<button type="button" data-id="${esc(l.client_id)}" aria-pressed="${l.client_id === id}">${esc(l.client_name)}</button>`).join('');
    tabs.addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) showLetter(b.dataset.id); });
    $('steps').after(tabs);
  }

  $('letter-meta').innerHTML = `${esc(r.client_name)} · <span class="mono">${esc(r.filename)}</span>`;
  document.querySelector('.cell.letter').classList.add('has-letter');
  $('letter-body').innerHTML = formatLetter(r.letter_text);
  $('letter-body').scrollTop = 0;
  renderPlan(r);

  const actions = document.createElement('div');
  actions.className = 'letter-actions';
  actions.innerHTML = `<a href="#" id="copy-letter">Copiar texto</a>
    <a href="/api/download/${encodeURIComponent(r.filename)}" download="${esc(r.filename)}">Baixar PDF</a>`;
  cell.append(actions);
  $('copy-letter').addEventListener('click', async (e) => {
    e.preventDefault();
    try { await navigator.clipboard.writeText(r.letter_text); e.target.textContent = 'Copiado'; }
    catch { e.target.textContent = 'Não deu para copiar'; }
    setTimeout(() => (e.target.textContent = 'Copiar texto'), 1500);
  });
}


// ------------------------------------------------------------------ //
// Plan shown above the letter (read-only, the orders that went in)
// ------------------------------------------------------------------ //
function renderPlan(r) {
  const el = $('plan');
  if (!r.orders) { el.hidden = true; return; }
  el.innerHTML = `<section class="review done">
    <h3>Plano aprovado · ${r.orders.length} ordens</h3>
    <table><thead><tr><th>Ação</th><th>Ativo</th><th class="n">Valor</th><th>Motivo</th></tr></thead><tbody>
    ${r.orders.map((o) => `<tr><td class="act ${o.action}">${ACT[o.action] || o.action}</td><td>${esc(o.asset)}</td>
      <td class="n">${o.amount_brl ? brl(o.amount_brl) : '—'}</td><td>${esc(o.reason)}</td></tr>`).join('')}
    </tbody></table>
    ${allocChart(r.allocation_after || [])}
    ${(r.warnings || []).map((w) => `<div class="warn">${esc(w)}</div>`).join('')}
    ${stepLog(r.steps, r.stats)}
  </section>`;
  el.hidden = false;
}

// ------------------------------------------------------------------ //
// Run log
// ------------------------------------------------------------------ //
function logRun(r) {
  const ok = r.status === 'success';
  runs[ok ? 'ok' : 'bad']++;
  $('k-ok').textContent = runs.ok;
  $('k-bad').textContent = runs.bad;
  const list = $('run-list');
  list.querySelector('.empty-state')?.remove();
  const li = document.createElement('li');
  li.className = `run${ok ? '' : ' bad'}`;
  li.innerHTML = `<span class="t">${hhmm()}</span>
    <div><div class="who">${esc(r.client_name)}</div>
    <div class="what">${ok
      ? `Carta gerada · ${(r.orders || []).length} ordens${(r.warnings || []).length ? ' · com alertas' : ''} · <a href="/api/download/${encodeURIComponent(r.filename)}" download>PDF</a>`
      : esc(r.error || 'Erro')}</div></div>`;
  list.prepend(li);
}

// ------------------------------------------------------------------ //
// New client: name + advisor + drag the 5 files -> same folder structure
// ------------------------------------------------------------------ //
const NEEDED = [
  ['portfolio.txt', /portfolio|carteira|extrato|posic/i, 'txt'],
  ['risk_profile.txt', /risk|perfil|suitability/i, 'txt'],
  ['macro_analysis.txt', /macro/i, 'txt'],
  ['dividend_data.csv', /dividend/i, 'csv'],
  ['profitability_calc.csv', /profitab|rentab|preco|price/i, 'csv'],
];
let newFiles = [];
const dlg = $('new-client');
const matchFile = ([target, re, ext]) =>
  newFiles.find((f) => f.name.toLowerCase() === target) ||
  newFiles.find((f) => f.name.toLowerCase().endsWith('.' + ext) && re.test(f.name));
function renderDrop() {
  $('drop-list').innerHTML = NEEDED.map((n) => {
    const f = matchFile(n);
    return `<li class="${f ? 'ok' : 'miss'}">${n[0]}${f && f.name !== n[0] ? ` ← ${esc(f.name)}` : ''}</li>`;
  }).join('');
}
function addFiles(list) {
  [...list].forEach((f) => { newFiles = newFiles.filter((x) => x.name !== f.name).concat(f); });
  renderDrop();
}
$('btn-new').addEventListener('click', () => {
  $('new-form').reset(); newFiles = []; renderDrop(); $('new-err').hidden = true; dlg.showModal();
});
$('new-cancel').addEventListener('click', () => dlg.close());
const drop = $('drop');
drop.addEventListener('click', () => $('drop-input').click());
drop.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('drop-input').click(); } });
$('drop-input').addEventListener('change', (e) => addFiles(e.target.files));
['dragenter', 'dragover'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', (e) => addFiles(e.dataTransfer.files));
$('new-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const err = $('new-err');
  const missing = NEEDED.filter((n) => !matchFile(n)).map((n) => n[0]);
  if (missing.length) { err.textContent = `Faltam: ${missing.join(', ')}`; err.hidden = false; return; }
  const fd = new FormData($('new-form'));
  NEEDED.forEach((n) => fd.append('files', matchFile(n), n[0]));
  $('new-save').disabled = true;
  try {
    const r = await fetch(`${API}/api/clients`, { method: 'POST', body: fd });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}`);
    dlg.close();
    await loadClients();
    selected.add(body.id); renderClientList(); syncSelection();
    notice(`Cliente ${body.name} criado em clients/${body.id}/.`);
  } catch (ex) { err.textContent = ex.message; err.hidden = false; }
  finally { $('new-save').disabled = false; }
});

flowMap(-1);
loadClients();
