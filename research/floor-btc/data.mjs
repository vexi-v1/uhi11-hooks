// Ethereum mainnet data for research/floor-btc (read-only archive reads, cached; never sends a transaction).
//
//   node --env-file=<file that sets CHAINSTACK_RPC_1> research/floor-btc/data.mjs
//   (an offline rerun with the cache in place makes 0 requests and writes byte-identical results)
//
// Follows PREREG.json (written before any of this data was fetched):
//   1. pin the head: the last block before 2026-12-03T00:00:00Z;
//   2. rank every Uniswap v3 / v4 WBTC or cbBTC pool against USDC (eligible) and USDT (side table) by the |stable|
//      volume of its Swap events over the 30 complete UTC days before the pin;
//   3. on the top USDC pool, measure the open-to-high rise of each of the last 60 complete UTC days, apply the
//      stock-replay eligibility (entered before bid / too close) and select the first eligible day by rise;
//   4. read the selected day's real marks (end-of-block slot0 and liquidity) for run.py.
// The endpoint URL comes only from the environment variable named by UHI_1_RPC_VAR (default CHAINSTACK_RPC_1). It is
// never printed or written; caches record the hostname only.
import { mkdirSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

// logkit.mjs from the onchain-event-logs skill (stdlib-only Node module); UHI_LOGKIT can point elsewhere.
const LOGKIT = process.env.UHI_LOGKIT ?? join(homedir(), ".claude", "skills", "onchain-event-logs", "scripts", "logkit.mjs");
const lk = await import(pathToFileURL(LOGKIT).href);

const HERE = dirname(fileURLToPath(import.meta.url));
const DIR = join(HERE, "cache", "onchain", "1");
const OUT = join(HERE, "results");
mkdirSync(DIR, { recursive: true });
mkdirSync(OUT, { recursive: true });
const TS = join(DIR, "timestamps.json");
const CALLS = join(DIR, "archive-calls.json");
const PINS = join(DIR, "pins-floor-btc.json");

const ep = lk.endpoint(process.env.UHI_1_RPC_VAR || "CHAINSTACK_RPC_1", { label: "eth-archive", expectChainId: 1 });

const T = {
  WBTC: "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599",
  cbBTC: "0xcbb7c0000ab88b473b1f5afd9ef808440eed33bf",
  USDC: "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48",
  USDT: "0xdac17f958d2ee523a2206206994597c13d831ec7",
};
const NAME = Object.fromEntries(Object.entries(T).map(([k, v]) => [v, k]));
const V3_FACTORY = "0x1f98431c8ad98523631ae4a59f267346ea31f984";
const PM = "0x000000000004444c5dc75cb358380d2e3de08a90";
const STATE_VIEW = "0x7ffe42c4a5deea5b0fec41c94c136cf115597227";
const V4_DEPLOY_BLOCK = 21688329; // PoolManager creation block on Ethereum (checked below: no code at block - 1)
const DAY = 86400;
const PIN_TS = Date.UTC(2026, 11, 3) / 1000; // 2026-12-03T00:00:00Z
const RANK_START_TS = PIN_TS - 30 * DAY; // 2026-11-03T00:00:00Z
const DAYS = Array.from({ length: 60 }, (_, i) => PIN_TS - (60 - i) * DAY); // midnights 2026-10-04 .. 2026-12-02
const iso = (t) => new Date(t * 1000).toISOString().replace(".000Z", "Z");
const day = (t) => iso(t).slice(0, 10);

const call = async (to, sig, args, block) => (await lk.archiveCalls({ ep, calls: [{ to, data: lk.encodeCall(sig, args), block }], cacheFile: CALLS }))[0];
const words = (h) => lk.words(h).map((w) => BigInt(w));

// ---- 1. pins --------------------------------------------------------------------------------------------------------
const HEAD = await lk.pinHead({ eps: [ep], file: PINS });
const blocks = await lk.pinned(PINS, "boundaries", async () => {
  const targets = [PIN_TS, RANK_START_TS];
  for (const mid of DAYS) targets.push(mid, mid + 7140, mid + 86340, mid + DAY);
  const m = await lk.blocksAtOrAfter({ ep, targets, lo: 20_000_000, hi: HEAD, cacheFile: TS });
  return Object.fromEntries([...m].map(([t, b]) => [t, b]));
});
const atOrAfter = (t) => blocks[t];
const PIN = atOrAfter(PIN_TS) - 1;
const RANK_FROM = atOrAfter(RANK_START_TS);
const tsMap = await lk.blockTimestamps({ ep, blocks: [PIN, PIN + 1, RANK_FROM - 1, RANK_FROM], cacheFile: TS });
const check = (cond, msg) => { if (!cond) throw new Error(`check failed: ${msg}`); };
check(tsMap.get(PIN) < PIN_TS && tsMap.get(PIN + 1) >= PIN_TS, "pin is the last block before 2026-12-03");
check(tsMap.get(RANK_FROM - 1) < RANK_START_TS && tsMap.get(RANK_FROM) >= RANK_START_TS, "ranking window start");

// ---- 2. candidate pools ---------------------------------------------------------------------------------------------
const sort2 = (a, b) => (BigInt(a) < BigInt(b) ? [a, b] : [b, a]);
const pairs = [];
for (const btc of ["WBTC", "cbBTC"]) for (const st of ["USDC", "USDT"]) pairs.push({ btc, stable: st });
const candidates = [];
for (const p of pairs) {
  for (const fee of [100, 500, 3000, 10000]) {
    const r = await call(V3_FACTORY, "getPool(address,address,uint24)", [T[p.btc], T[p.stable], fee], PIN);
    const pool = lk.addressFromTopic(r);
    if (pool !== lk.ZERO_ADDRESS) candidates.push({ venue: "v3", ...p, fee, pool });
  }
}
const pmDeploy = await lk.pinned(PINS, "poolManagerDeployCheck", async () => ({
  codeBytesBefore: ((await lk.rpc(ep, "eth_getCode", [PM, lk.hex(V4_DEPLOY_BLOCK - 1)])).length - 2) / 2,
  codeBytesAt: ((await lk.rpc(ep, "eth_getCode", [PM, lk.hex(V4_DEPLOY_BLOCK)])).length - 2) / 2,
}));
check(pmDeploy.codeBytesBefore === 0 && pmDeploy.codeBytesAt > 0, "PoolManager deploy block");
const c0s = [], c1s = [];
for (const p of pairs) { const [a, b] = sort2(T[p.btc], T[p.stable]); c0s.push(a); c1s.push(b); }
const inits = await lk.getLogsCached({
  ep, address: PM, topics: [lk.TOPIC.v4Initialize, null, [...new Set(c0s)].map(lk.topicForAddress), [...new Set(c1s)].map(lk.topicForAddress)],
  fromBlock: V4_DEPLOY_BLOCK, toBlock: PIN, dir: DIR, name: "v4-init-btc-stable", window: 500_000,
});
for (const l of inits) {
  const e = lk.decodeV4Initialize(l);
  const p = pairs.find((q) => sort2(T[q.btc], T[q.stable]).join() === [e.currency0, e.currency1].join());
  if (p) candidates.push({ venue: "v4", ...p, fee: e.fee, tickSpacing: e.tickSpacing, hooks: e.hooks, pool: e.id, initBlock: l.blockNumber });
}

// ---- 3. 30-day volume -----------------------------------------------------------------------------------------------
const v3Pools = candidates.filter((c) => c.venue === "v3");
const v4Ids = candidates.filter((c) => c.venue === "v4").map((c) => c.pool);
const v3Logs = v3Pools.length ? await lk.getLogsCached({ ep, address: v3Pools.map((c) => c.pool), topics: [lk.TOPIC.v3Swap], fromBlock: RANK_FROM, toBlock: PIN, dir: DIR, name: "v3-swaps-30d", window: 5_000 }) : [];
const v4Logs = v4Ids.length ? await lk.getLogsCached({ ep, address: PM, topics: [lk.TOPIC.v4Swap, v4Ids], fromBlock: RANK_FROM, toBlock: PIN, dir: DIR, name: "v4-swaps-30d", window: 20_000 }) : [];
const stableIs0 = (c) => BigInt(T[c.stable]) < BigInt(T[c.btc]);
for (const c of candidates) {
  const logs = c.venue === "v3" ? v3Logs.filter((l) => l.address === c.pool) : v4Logs.filter((l) => l.topics[1] === c.pool);
  let vol = 0n;
  for (const l of logs) {
    const s = c.venue === "v3" ? lk.decodeV3Swap(l) : lk.decodeV4Swap(l);
    const a = stableIs0(c) ? s.amount0 : s.amount1;
    vol += a < 0n ? -a : a;
  }
  Object.assign(c, { swaps: logs.length, volumeRaw: vol.toString(), volumeStable: lk.formatUnits(vol, 6) });
}
candidates.sort((a, b) => (BigInt(b.volumeRaw) > BigInt(a.volumeRaw) ? 1 : BigInt(b.volumeRaw) < BigInt(a.volumeRaw) ? -1 : 0));
candidates.forEach((c, i) => (c.rank = i + 1));
const eligible = candidates.filter((c) => c.stable === "USDC");
const win = eligible[0];
check(win && BigInt(win.volumeRaw) > 0n, "a USDC pool with volume");

// ---- 4. 60 days on the winning pool --------------------------------------------------------------------------------
const btc = T[win.btc];
const base0 = BigInt(btc) < BigInt(T.USDC);
const meta = {};
for (const [k, a] of [["btc", btc], ["usdc", T.USDC]]) {
  meta[k] = { address: a, decimals: Number(BigInt(await call(a, "decimals()", [], PIN))) };
}
check(meta.btc.decimals === 8 && meta.usdc.decimals === 6, "decimals 8 / 6");
if (win.venue === "v3") {
  const t0 = lk.addressFromTopic(await call(win.pool, "token0()", [], PIN));
  const t1 = lk.addressFromTopic(await call(win.pool, "token1()", [], PIN));
  check(t0 === (base0 ? btc : T.USDC) && t1 === (base0 ? T.USDC : btc), "token order");
}
const firstOpening = atOrAfter(DAYS[0]) - 1;
const early = win.venue === "v3"
  ? await lk.getLogsCached({ ep, address: win.pool, topics: [lk.TOPIC.v3Swap], fromBlock: firstOpening + 1, toBlock: RANK_FROM - 1, dir: DIR, name: `v3-swaps-early-${win.pool.slice(2, 10)}`, window: 5_000 })
  : await lk.getLogsCached({ ep, address: PM, topics: [lk.TOPIC.v4Swap, win.pool], fromBlock: firstOpening + 1, toBlock: RANK_FROM - 1, dir: DIR, name: `v4-swaps-early-${win.pool.slice(2, 10)}`, window: 20_000 });
const late = win.venue === "v3" ? v3Logs.filter((l) => l.address === win.pool) : v4Logs.filter((l) => l.topics[1] === win.pool);
const swaps = [...early, ...late].sort(lk.cmpLog).map((l) => {
  const s = win.venue === "v3" ? lk.decodeV3Swap(l) : lk.decodeV4Swap(l);
  return { block: l.blockNumber, logIndex: l.logIndex, tx: l.transactionHash, sqrt: s.sqrtPriceX96, tick: s.tick };
});
const slot0At = async (block) => {
  if (win.venue === "v3") {
    const w = words(await call(win.pool, "slot0()", [], block));
    const liq = BigInt(await call(win.pool, "liquidity()", [], block));
    return { sqrtPriceX96: w[0], tick: Number(lk.int(lk.words(await call(win.pool, "slot0()", [], block))[1], 24)), liquidity: liq };
  }
  const w = lk.words(await call(STATE_VIEW, "getSlot0(bytes32)", [win.pool], block));
  const liq = BigInt(await call(STATE_VIEW, "getLiquidity(bytes32)", [win.pool], block));
  return { sqrtPriceX96: BigInt(w[0]), tick: Number(lk.int(w[1], 24)), liquidity: liq };
};
const u = (tick) => (base0 ? tick : -tick);
const priceOf = (sqrt) => { // USDC per BTC, float for display only
  const p = lk.sqrtPriceX96ToPrice(sqrt, base0 ? 8 : 6, base0 ? 6 : 8);
  return base0 ? p : 1 / p;
};
const rows = [];
for (const mid of DAYS) {
  const opening = atOrAfter(mid) - 1, bid = atOrAfter(mid + 7140), decision = atOrAfter(mid + 86340) - 1, end = atOrAfter(mid + DAY) - 1;
  const open = await slot0At(opening);
  const inDay = swaps.filter((s) => s.block > opening && s.block <= end);
  const better = (a, b) => (base0 ? a > b : a < b); // a higher BTC price than b
  let hi = { sqrt: open.sqrtPriceX96, tick: open.tick, block: opening, tx: null };
  for (const s of inDay) if (better(s.sqrt, hi.sqrt)) hi = s;
  const ratio = base0 ? (Number(hi.sqrt) / Number(open.sqrtPriceX96)) ** 2 : (Number(open.sqrtPriceX96) / Number(hi.sqrt)) ** 2;
  const uOpen = u(open.tick), center = Math.ceil(uOpen / 10) * 10, near = center + 200, far = center + 690;
  const entered = (x) => (base0 ? x >= near : x > near);
  const capped = (x) => (base0 ? x >= far : x > far);
  const preBid = inDay.filter((s) => s.block <= bid);
  const enteredBeforeBid = preBid.find((s) => entered(u(s.tick)));
  const uBid = preBid.length ? u(preBid[preBid.length - 1].tick) : uOpen;
  const firstCap = inDay.find((s) => s.block > bid && capped(u(s.tick)));
  const reason = enteredBeforeBid ? "entered before bid" : near - uBid < 50 ? "too close" : null;
  rows.push({
    date: day(mid), midnightTs: mid, opening, bid, decision, end, swaps: inDay.length,
    openSqrtPriceX96: open.sqrtPriceX96.toString(), openTick: open.tick, openUSDC: priceOf(open.sqrtPriceX96).toFixed(2),
    highSqrtPriceX96: hi.sqrt.toString(), highTick: hi.tick, highUSDC: priceOf(hi.sqrt).toFixed(2), highBlock: hi.block, highTx: hi.tx,
    rise: ratio - 1, risePct: ((ratio - 1) * 100).toFixed(4), uOpen, center, nearU: near, farU: far,
    swapsBeforeBid: preBid.length, uBid, enteredBeforeBidAt: enteredBeforeBid ? { block: enteredBeforeBid.block, tick: enteredBeforeBid.tick } : null,
    firstCapSwap: firstCap ? { block: firstCap.block, logIndex: firstCap.logIndex, tick: firstCap.tick, tx: firstCap.tx } : null,
    eligible: reason === null, skip: reason,
  });
}
const ranked = [...rows].sort((a, b) => b.rise - a.rise || a.midnightTs - b.midnightTs);
ranked.forEach((r, i) => (r.riseRank = i + 1));
const chosen = ranked.find((r) => r.eligible);
check(chosen, "an eligible day");
const skippedAbove = ranked.slice(0, chosen.riseRank - 1).map((r) => ({ date: r.date, risePct: r.risePct, skip: r.skip, enteredBeforeBidAt: r.enteredBeforeBidAt, uBid: r.uBid, nearU: r.nearU }));

// ---- 5. marks of the chosen day ---------------------------------------------------------------------------------------
const mid = chosen.midnightTs;
const hourBlocks = await lk.blocksAtOrAfter({ ep, targets: Array.from({ length: 23 }, (_, h) => mid + (h + 1) * 3600), lo: chosen.opening, hi: chosen.end + 1, cacheFile: TS });
const wanted = [["opening", chosen.opening], ...Array.from({ length: 23 }, (_, h) => [`hour${String(h + 1).padStart(2, "0")}`, hourBlocks.get(mid + (h + 1) * 3600)]),
  ["bid", chosen.bid], ["decision", chosen.decision]];
if (chosen.firstCapSwap) wanted.push(["capBlockMinus1", chosen.firstCapSwap.block - 1], ["capBlock", chosen.firstCapSwap.block]);
const headerList = await lk.pinned(PINS, `markHeaders-${day(mid)}`, async () => {
  const hs = {};
  for (const [, b] of wanted) if (!hs[b]) { const h = await lk.rpc(ep, "eth_getBlockByNumber", [lk.hex(b), false]); hs[b] = { hash: h.hash, timestamp: h.timestamp }; }
  return hs;
});
const headers = new Map(Object.entries(headerList).map(([b, h]) => [Number(b), h]));
const marks = [];
for (const [kind, b] of wanted) {
  const s = await slot0At(b);
  const h = headers.get(b);
  marks.push({ kind, block: b, blockHash: h.hash, timestamp: Number(BigInt(h.timestamp)), sqrtPriceX96: s.sqrtPriceX96.toString(), tick: s.tick, liquidity: s.liquidity.toString() });
}
marks.sort((a, b) => a.block - b.block || a.kind.localeCompare(b.kind));
// End-of-block state must equal the last swap at or before the block (event fold vs archive slot0).
const foldCheck = marks.map((m) => {
  const last = swaps.filter((s) => s.block <= m.block).at(-1);
  return { kind: m.kind, block: m.block, equal: last ? last.sqrt.toString() === m.sqrtPriceX96 && last.tick === m.tick : null };
});
check(foldCheck.every((x) => x.equal !== false), "Swap-event fold equals archive slot0 at every mark");
const ohdr = headers.get(chosen.opening), opTs = Number(BigInt(ohdr.timestamp));
const nextOpen = await lk.blockTimestamps({ ep, blocks: [chosen.opening + 1, chosen.bid - 1, chosen.decision + 1], cacheFile: TS });
check(opTs < mid && nextOpen.get(chosen.opening + 1) >= mid, "opening block");
check(nextOpen.get(chosen.bid - 1) < mid + 7140, "bid block");
check(nextOpen.get(chosen.decision + 1) >= mid + 86340, "decision block");

const ser = (x) => JSON.stringify(x, (k, v) => (typeof v === "bigint" ? v.toString() : v), 2) + "\n";
writeFileSync(join(OUT, "ranking.json"), ser({
  chainId: 1, pinnedHead: { block: PIN, timestamp: tsMap.get(PIN), utc: iso(tsMap.get(PIN)), rule: "last block before 2026-12-03T00:00:00Z" },
  window: { fromBlock: RANK_FROM, toBlock: PIN, fromUtc: iso(RANK_START_TS), toUtcExclusive: iso(PIN_TS) },
  volumeRule: "sum of |stable amount| over Swap events in the window (v3 pool delta, v4 swapper delta)",
  v4InitializeScan: { fromBlock: V4_DEPLOY_BLOCK, toBlock: PIN, logs: inits.length },
  swapLogs: { v3: v3Logs.length, v4: v4Logs.length },
  candidates, eligible: "stable = USDC", winner: win,
}));
writeFileSync(join(OUT, "days.json"), ser({
  pool: win, btcIsCurrency0: base0, tokens: meta,
  rule: "rise = highest post-swap price in (opening, end] / price at the end of the opening block - 1; eligibility = stock-replay (entered before bid, too close); selection = first eligible day by rise",
  chosen: chosen.date, chosenRiseRank: chosen.riseRank, skippedAbove, days: rows,
}));
writeFileSync(join(OUT, "term.json"), ser({
  chainId: 1, pool: win, btcIsCurrency0: base0, tokens: meta, day: chosen, foldCheck,
  rule: "end-of-block slot0 and liquidity of the pool at: opening, first block at or after every whole UTC hour 01..23, bid (first block >= 01:59), decision (last block < 23:59), capBlock (first swap after the bid ending beyond the cap) and the block before it",
  marks,
}));
console.error(`winner ${win.venue} ${win.btc}/USDC fee ${win.fee} ${win.pool} vol ${win.volumeStable}; day ${chosen.date} rise ${chosen.risePct}% (rank ${chosen.riseRank}); cap swap ${chosen.firstCapSwap ? chosen.firstCapSwap.block : "none"}`);
console.error(lk.redact(JSON.stringify(lk.counters())));
