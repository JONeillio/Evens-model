/* On next: the betting-shop coupon. Every game in the next two days, soonest first, across
   every sport, with your bookie's best-value bet for each. Put a cross by the ones you fancy,
   or have a block filled to about evens. Uses the helpers and data in app.js.
   Your crosses live on this phone only (localStorage evens.coupon). */
"use strict";
const SPORTS = [[10, "Football"], [14, "American"], [11, "Basketball"], [15, "Ice hockey"], [19, "Darts"], [26, "Rugby"], [27, "Cricket"], [23, "Volleyball"]];
let coupon = Object.assign({ picks: [], sport: null, stake: 10, copied: false }, store.get("coupon", {}));
let openGame = null, couponMsg = "";
const saveCoupon = () => store.set("coupon", coupon);
const nextBook = () => myBooks()[0] || SLIP_BOOKS[0];
const live = (iso) => Date.parse(iso) > Date.now() + 60 * 1000;
const boardGames = () => (DATA?.board || []).filter((g) => live(g.ko));

// Every bet your bookie has for a game that's worth showing, best value first (nudged to useful prices).
function gameBets(fid) {
  const bk = nextBook();
  return (BETS_BY_GAME()[fid] || []).map((l) => {
    const price = l.prices[bk];
    return price && price >= 1.04 && price <= 2.3 ? { id: l.id, fid, label: l.label, price, p: l.p_win, v: l.p_void || 0,
      edge: price * l.p_win + (l.p_void || 0) - 1, own: l.source === "own" } : null;
  }).filter((b) => b && (b.own || b.edge >= -0.03)).sort((a, b) => betScore(b) - betScore(a));
}
const betScore = (b) => b.edge - 0.03 * (1 - bandFit(b.price)) - (b.own ? 0.03 : 0);
let betIndex = null, betIndexFor = null;
function BETS_BY_GAME() {
  if (betIndexFor !== DATA) { betIndex = {}; DATA.legs.forEach((l) => (betIndex[l.fixture_id] ||= []).push(l)); betIndexFor = DATA; }
  return betIndex;
}
const findBet = (id) => { const l = LEGS[id]; return l && gameBets(l.fixture_id).find((b) => b.id === id); };

// Money, not percentages: what the bet should cost or make per £10, on average.
function perTenner(edge) {
  const p = Math.round(Math.abs(edge) * 1000);
  if (p < 1) return "a fair price";
  const m = p >= 100 ? `£${(p / 100).toFixed(2)}` : `${p}p`;
  return edge > 0 ? `worth about ${m} per £10 on paper` : `costs about ${m} per £10`;
}
function betTag(b) {
  if (b.own) return ["un", "not checked"];
  if (b.edge > 0.004) return ["good", "above fair"];
  if (b.edge > -0.01) return ["fair", "fair price"];
  return ["cost", `costs ${Math.round(-b.edge * 100)}%`];
}

function couponNums() {
  const bets = coupon.picks.map(findBet).filter((b) => b && live(FIX[b.fid]?.kickoff || 0));
  let o = 1, h = 1, v = 1;
  bets.forEach((b) => { o *= b.price; h *= b.p + b.v; v *= b.price * b.p + b.v; });
  bets.sort((a, b) => FIX[a.fid].kickoff.localeCompare(FIX[b.fid].kickoff));
  return { bets, odds: o, chance: h, ev: v - 1, unchecked: bets.filter((b) => b.own).length };
}

// ---------- blocks of time ----------
function blocks(games) {
  const out = [], now = Date.now();
  const add = (id, name, list) => { if (list.length) out.push({ id, name, list }); };
  const soon = games.filter((g) => Date.parse(g.ko) - now <= 2 * 3600e3);
  const rest = games.filter((g) => !soon.includes(g));
  add("soon", "Next 2 hours", soon);
  const days = [...new Set(rest.map((g) => dayKey(g.ko)))].sort();
  days.forEach((d) => {
    const list = rest.filter((g) => dayKey(g.ko) === d), off = dayOffset(list[0].ko);
    // Small-hours games belong to the night before: that's how you'd watch them.
    const night = list.filter((g) => +fmtTime(g.ko, false).slice(0, 2) < 6), day = list.filter((g) => !night.includes(g));
    add(`${d}n`, off === 0 ? "Small hours" : off === 1 ? "Tonight, after midnight" : `${dayShort(new Date(Date.parse(list[0].ko) - 86400e3).toISOString())} night, after midnight`, night);
    const name = off === 0 ? "Today" : off === 1 ? "Tomorrow" : dayShort(list[0].ko);
    if (day.length <= 12) { add(d, off === 0 ? "Later today" : off === 1 ? "Tomorrow" : dayLong(list[0].ko), day); return; }
    // A big day (Boxing Day has 80-odd games): split it the way a Saturday runs.
    const hm = (g) => fmtTime(g.ko, false);
    add(`${d}m`, `${name} morning`, day.filter((g) => hm(g) < "11:30"));
    add(`${d}a`, `${name}, lunchtime`, day.filter((g) => hm(g) >= "11:30" && hm(g) < "14:30"));
    add(`${d}b`, dayShort(list[0].ko) === "Sat" || off > 1 ? `${name}, 3 o'clocks` : `${name} afternoon`, day.filter((g) => hm(g) >= "14:30" && hm(g) < "16:45"));
    add(`${d}c`, `${name} evening`, day.filter((g) => hm(g) >= "16:45"));
  });
  return out;
}

/* Fill to evens: the best 2-4 bets from one block (keeping any crosses you already have)
   that multiply to 9/10-13/10. Checked prices only. Tap again for a different one. */
function fillFrom(block) {
  const kept = couponNums().bets, used = new Set(kept.map((b) => b.fid));
  const o0 = kept.reduce((m, b) => m * b.price, 1), s0 = kept.reduce((m, b) => m + betScore(b), 0);
  if (o0 > ZONE[1]) return { why: "Your crosses already pay more than 13/10. Take one off first." };
  const items = block.list.filter((g) => !used.has(g.id)).flatMap((g) => gameBets(g.id).filter((b) => !b.own && b.p >= 0.6 && b.price <= 1.6).slice(0, 3))
    .sort((a, b) => betScore(b) - betScore(a)).slice(0, 30).sort((a, b) => a.price - b.price);
  const found = [], cur = [], fx = new Set();
  let nodes = 0;
  (function dfs(i0, o, s) {
    if (++nodes > 60000) return;
    if (cur.length && o >= ZONE[0] && o <= ZONE[1]) found.push({ ids: cur.map((b) => b.id), s });
    if (cur.length + kept.length >= 4) return;
    for (let i = i0; i < items.length; i++) {
      const b = items[i];
      if (o * b.price > ZONE[1]) break;
      if (fx.has(b.fid)) continue;
      cur.push(b); fx.add(b.fid); dfs(i + 1, o * b.price, s + betScore(b)); cur.pop(); fx.delete(b.fid);
    }
  })(0, o0, s0);
  if (!found.length && block.list.every((g) => used.has(g.id) || !gameBets(g.id).length)) return { why: "You've already picked from every priced game here. Fill from another block." };
  if (!found.length) return { why: items.length ? "Can't reach evens from these with checked prices. Try another block." : "No checked prices here yet." };
  found.sort((a, b) => b.s - a.s);
  const now = coupon.picks.slice().sort().join();
  const keptIds = kept.map((b) => b.id);
  const top = found.slice(0, 6).filter((f) => keptIds.concat(f.ids).sort().join() !== now);
  const f = top[Math.floor(Math.random() ** 2 * top.length)] || found[0];
  return { picks: keptIds.concat(f.ids), kept: keptIds.length };
}
let filled = []; // the crosses the last Fill put on, so filling again swaps those and keeps yours

// ---------- drawing it ----------
const CROSS = `<svg viewBox="0 0 30 30" aria-hidden="true"><path d="M5 6.5C11 11 18 18.500 25.500 25"/><path d="M25 4.500C19 11 11 18 4 26"/></svg>`;
function boxHTML(b, on, what) {
  return `<button class="cp-box" data-pick="${esc(b.id)}" aria-pressed="${on}" aria-label="${on ? "Take off" : "Pick"} ${esc(b.label)}, ${esc(what)}">${on ? CROSS : ""}</button>`;
}
function rowHTML(g) {
  const bets = gameBets(g.id);
  const picked = coupon.picks.map(findBet).find((b) => b && b.fid === g.id);
  const b = picked || bets[0];
  if (!b) return "";
  const [cls, txt] = betTag(b), open = openGame === g.id, match = `${g.h} v ${g.a}`;
  const rest = open ? bets.filter((x) => x.id !== b.id).slice(0, 7) : [];
  return `<li class="cp-row${picked ? " on" : ""}">
    <div class="cp-main">
      <button class="cp-text" data-open="${esc(g.id)}" aria-expanded="${open}">
        <span class="cp-time num">${esc(fmtTime(g.ko, false))}</span>
        <span class="cp-game"><b>${esc(match)}</b><span class="cp-bet">${esc(b.label)}</span><small>${esc(g.league || "")}${bets.length > 1 ? ` · ${bets.length - 1} more` : ""}</small></span>
      </button>
      <span class="cp-odds"><b class="num">${oddsH(b.price)}</b><small class="cp-tag ${cls}">${txt}</small></span>
      ${boxHTML(b, !!picked, match)}
    </div>
    ${open ? `<div class="cp-more"><p>Real chance ${b.own ? "unknown: only this bookie prices it, so there's nothing to check it against." : `${pct(b.p)}. ${perTenner(b.edge)[0].toUpperCase()}${perTenner(b.edge).slice(1)}.`}</p>
      ${rest.map((x) => { const [c, t] = betTag(x); return `<div class="cp-alt"><span>${esc(x.label)}</span><span class="cp-odds"><b class="num">${oddsH(x.price)}</b><small class="cp-tag ${c}">${t}</small></span>${boxHTML(x, false, match)}</div>`; }).join("")}</div>` : ""}
  </li>`;
}
function blockHTML(bl) {
  const priced = bl.list.filter((g) => gameBets(g.id).length), blank = bl.list.filter((g) => !priced.includes(g));
  const mine = new Set(coupon.picks.filter((id) => !filled.includes(id)).map((id) => findBet(id)?.fid));
  const checked = priced.filter((g) => !mine.has(g.id) && gameBets(g.id).some((b) => !b.own)).length;
  const first = Date.parse(bl.list[0].ko) - Date.now();
  const when = first < 3600e3 ? `first in ${Math.max(1, Math.round(first / 60e3))} min` : first < 6 * 3600e3 ? `first in ${Math.floor(first / 3600e3)}h ${Math.round((first % 3600e3) / 60e3)}m` : `from ${fmtTime(bl.list[0].ko, false)}`;
  const byLeague = {};
  blank.forEach((g) => (byLeague[g.league || "Other"] ||= []).push(g));
  return `<section class="cp-block" aria-label="${esc(bl.name)}">
    <header class="cp-head"><div><h3>${esc(bl.name)}</h3><span>${bl.list.length} ${bl.list.length === 1 ? "game" : "games"} · ${esc(when)}</span></div>
      ${checked >= 2 || (checked && mine.size) ? `<button class="cp-fill" data-fill="${esc(bl.id)}">Fill to evens</button>` : ""}</header>
    ${priced.length ? `<ul class="cp-rows">${priced.map(rowHTML).join("")}</ul>` : ""}
    ${blank.length ? `<details class="cp-blank"><summary>${blank.length} ${priced.length ? "more " : ""}${blank.length === 1 ? "game" : "games"} with no ${esc(bookName(nextBook()))} price yet</summary>
      ${Object.entries(byLeague).map(([lg, gs]) => `<p><b>${esc(lg)}</b> ${gs.map((g) => `<span class="num">${esc(fmtTime(g.ko, false))}</span> ${esc(g.h)} v ${esc(g.a)}`).join(" · ")}</p>`).join("")}</details>` : ""}
  </section>`;
}
function footHTML(n) {
  if (!n.bets.length) return `<p class="cp-hint">${esc(couponMsg || "Put a cross by a bet, or tap Fill to evens.")}</p>`;
  const state = n.odds < ZONE[0] ? "short of evens" : n.odds <= ZONE[1] ? "about evens" : "longer than evens";
  return `<div class="cp-sum"><b class="num">${oddsH(n.odds)}</b><span><strong>${n.bets.length} ${n.bets.length === 1 ? "pick" : "picks"}, ${state}</strong>
      <small>${n.unchecked ? `${n.unchecked} price${n.unchecked > 1 ? "s" : ""} not checked` : `Lands ${pct(n.chance)} · ${perTenner(n.ev)}`}</small></span>
      <button class="cp-clear" data-act="clear">Clear</button></div>
    ${couponMsg ? `<p class="cp-hint">${esc(couponMsg)}</p>` : ""}
    <div class="cp-acts"><button class="cp-btn" data-act="copy">${coupon.copied ? "Copied ✓" : `Copy for ${esc(bookName(nextBook()))}`}</button>${coupon.copied ? `<button class="cp-btn alt" data-act="placed">Placed it</button>` : ""}</div>`;
}
function nextRefresh() {
  const slots = DATA?.schedule?.slots_uk || [], now = fmtTime(new Date().toISOString(), false);
  return slots.find((s) => s > now) || slots[0] || null;
}
function renderNext() {
  const all = boardGames(), n = couponNums();
  coupon.picks = n.bets.map((b) => b.id);
  const counts = Object.fromEntries(SPORTS.map(([id]) => [id, all.filter((g) => g.sport === id).length]));
  if (coupon.sport && !counts[coupon.sport]) coupon.sport = null;
  $("#nxSports").innerHTML = [[null, "All", all.length], ...SPORTS.map(([id, nm]) => [id, nm, counts[id]])].filter(([id, , c]) => id === null || c)
    .map(([id, nm, c]) => `<button class="game-chip" data-sport="${id ?? ""}" aria-pressed="${coupon.sport === id}">${esc(nm)}<small class="num">${c}</small></button>`).join("");
  const games = coupon.sport ? all.filter((g) => g.sport === coupon.sport) : all;
  const r = nextRefresh();
  $("#nxSub").textContent = `${bookName(nextBook())} prices from ${fmtTime(DATA.odds_taken_at)}${r ? ` · next check after ${r}` : ""}`;
  $("#nxBody").innerHTML = games.length ? blocks(games).map(blockHTML).join("") : `<div class="empty">Nothing on in the next two days that we follow.</div>`;
  $("#nxFoot").innerHTML = footHTML(n);
  saveCoupon();
}
function pickBet(id) {
  const b = findBet(id);
  if (!b) return;
  const on = coupon.picks.includes(id);
  coupon.picks = coupon.picks.filter((x) => findBet(x)?.fid !== b.fid); // one bet per game
  if (!on) coupon.picks.push(id);
  filled = filled.filter((x) => x !== id);
  coupon.copied = false; couponMsg = "";
  Sound.hold(); buzz(10);
  renderNext();
}
function couponText(n) {
  let last = null;
  const rows = n.bets.map((b) => {
    const f = FIX[b.fid], d = dayKey(f.kickoff), head = d !== last ? `${dayHeader(f.kickoff)}\n` : "";
    last = d;
    return `${head}${fmtTime(f.kickoff, false)} · ${f.home} v ${f.away} · ${f.league}\n${b.label}  ${odds(b.price)}`;
  });
  return `${bookName(nextBook())} · ${n.bets.length === 1 ? "single" : `${n.bets.length}-fold`}\n\n${rows.join("\n\n")}\n\nCombined ${odds(n.odds)} (${n.odds.toFixed(2)}) · £10 pays £${(10 * n.odds).toFixed(2)}`;
}
function couponAsBet(n) {
  const f0 = FIX[n.bets[0].fid];
  return { book: nextBook(), label: `Coupon · ${dayWord(f0.kickoff)} ${fmtTime(f0.kickoff, false)}`, start: f0.kickoff, odds: n.odds, hit_p: n.chance, ev: n.ev, stake: coupon.stake,
    legIds: n.bets.map((b) => b.id), legs: n.bets.map((b) => ({ label: b.label, match: `${FIX[b.fid].home} v ${FIX[b.fid].away}`, kickoff: FIX[b.fid].kickoff, price: b.price, p_win: b.p })) };
}
$("#next").addEventListener("click", async (e) => {
  const t = e.target.closest("[data-pick],[data-open],[data-fill],[data-sport],[data-act]");
  if (!t || !DATA) return;
  const d = t.dataset;
  if (d.pick) return pickBet(d.pick);
  if ("sport" in d) { coupon.sport = d.sport ? +d.sport : null; couponMsg = ""; buzz(10); return renderNext(); }
  if (d.open) { openGame = openGame === d.open ? null : d.open; return renderNext(); }
  if (d.fill) {
    const games = boardGames().filter((g) => !coupon.sport || g.sport === coupon.sport);
    const bl = blocks(games).find((x) => x.id === d.fill);
    if (!bl) return renderNext();
    const before = coupon.picks.slice();
    coupon.picks = coupon.picks.filter((x) => !filled.includes(x)); // swap the last fill, keep your own
    const res = fillFrom(bl);
    if (res.picks) { filled = res.picks.slice(res.kept); coupon.picks = res.picks; couponMsg = ""; Sound.placed(); buzz(15); }
    else { coupon.picks = before; couponMsg = res.why; buzz(30); }
    coupon.copied = false;
    return renderNext();
  }
  const n = couponNums();
  if (d.act === "clear") { coupon.picks = []; filled = []; coupon.copied = false; couponMsg = ""; renderNext(); }
  if (d.act === "copy") { await copyText(couponText(n)); coupon.copied = true; buzz(10); renderNext(); }
  if (d.act === "placed") openPlaceSheet(couponAsBet(n), { onSaved: () => { coupon.picks = []; filled = []; coupon.copied = false; saveCoupon(); Sound.placed(); location.hash = "#winnings"; } });
});
setInterval(() => { if (!document.hidden && DATA && location.hash === "#next" && $("#sheet").hidden) renderNext(); }, 60 * 1000);
