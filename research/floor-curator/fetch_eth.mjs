// fetch_eth.mjs - the Ethereum WETH/USDC swap path for the curator table (read-only, cached, no transaction).
//
// Rule (PREREG.json assets.ETH): among the WETH/USDC pools (v3 fee tiers 100/500/3000/10000 and the repo's hookless
// v4 pool 0x4f88...), take the largest summed |USDC| Swap volume over 2026-09-04..2026-12-02 UTC and write its full
// swap path plus the day boundaries (opening, bid, decision, bidTs) in the stock-replay row format.
//
// Run from the repo root with the endpoint in the environment (the URL is never printed or written):
//   node --env-file=<file defining CHAINSTACK_RPC_1> research/floor-curator/fetch_eth.mjs
// Uses the onchain-event-logs skill's logkit (path in LOGKIT, default the skill install path).
import { gzipSync } from "node:zlib";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const LOGKIT = process.env.LOGKIT || `${process.env.HOME}/.claude/skills/onchain-event-logs/scripts/logkit.mjs`;
const lk = await import(LOGKIT);

const DIR = join(HERE, "cache", "onchain", "1");
const OUT = join(HERE, "cache", "eth");
const RES = join(HERE, "results");
mkdirSync(DIR, { recursive: true });
mkdirSync(OUT, { recursive: true });
mkdirSync(RES, { recursive: true });
const TS = join(DIR, "timestamps.json");
const CALLS = join(DIR, "archive-calls.json");
const VERIFY = join(DIR, "verify-calls.json");
const PINS = join(DIR, "pins-curator.json");

const WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2";
const USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48";
const V3_FACTORY = "0x1f98431c8ad98523631ae4a59f267346ea31f984";
const PM = "0x000000000004444c5dc75cb358380d2e3de08a90";
const V4_POOL = "0x4f88f7c99022eace4740c6898f59ce6a2e798a1e64ce54589720b7153eb224a7";
const FIRST_DAY = Date.UTC(2026, 8, 4) / 1000; // 2026-09-04
const NDAYS = 90;
const SEED_BLOCKS = 1800; // about 6 h before the first opening: the price before the window comes from a real swap

const ep = lk.endpoint("CHAINSTACK_RPC_1", { label: "chainstack-eth", expectChainId: 1 });
const HEAD = await lk.pinHead({ eps: [ep], file: PINS });
const iso = (t) => new Date(t * 1000).toISOString().slice(0, 10);

// ---- day boundaries
const mids = Array.from({ length: NDAYS + 1 }, (_, i) => FIRST_DAY + 86400 * i);
const targets = mids.flatMap((m, i) => (i < NDAYS ? [m, m + 7140, m + 86340] : [m]));
const LO = 25_600_000; // well before 2026-09-04 (2026-09-10 opening is 25,943,260 per research/v4-september)
const at = await lk.pinned(PINS, "boundaries", async () => Object.fromEntries(
  [...(await lk.blocksAtOrAfter({ ep, targets, lo: LO, hi: HEAD, cacheFile: TS }))].map(([t, b]) => [t, b])));
const days = {};
for (let i = 0; i < NDAYS; i++) {
  const m = mids[i];
  days[iso(m)] = { midnightTs: m, opening: at[m] - 1, bid: at[m + 7140], decision: at[m + 86340] - 1, nextOpening: at[mids[i + 1]] - 1 };
}
const START = days[iso(mids[0])].opening;
const END = at[mids[NDAYS]] - 1; // last block before 2026-12-03 00:00 UTC
const bound = [...new Set(Object.values(days).flatMap((d) => [d.opening, d.opening + 1, d.bid, d.bid - 1, d.decision, d.decision + 1]))];
const ts = await lk.blockTimestamps({ ep, blocks: bound, cacheFile: TS });
for (const [k, d] of Object.entries(days)) {
  const m = d.midnightTs;
  const ok = ts.get(d.opening) < m && ts.get(d.opening + 1) >= m && ts.get(d.bid - 1) < m + 7140 && ts.get(d.bid) >= m + 7140
    && ts.get(d.decision) < m + 86340 && ts.get(d.decision + 1) >= m + 86340;
  if (!ok) throw new Error(`boundary check failed on ${k}`);
  d.bidTs = ts.get(d.bid);
  d.exerciseTs = m + 86340;
}

// ---- candidate pools
const fees = [100, 500, 3000, 10000];
const getPool = (fee) => ({ to: V3_FACTORY, data: lk.encodeCall("getPool(address,address,uint24)", [USDC, WETH, fee]), block: END });
const poolHex = await lk.archiveCalls({ ep, calls: fees.map(getPool), cacheFile: CALLS });
const candidates = fees.map((fee, i) => ({ venue: "v3", fee, address: lk.addressFromTopic(poolHex[i]) })).filter((c) => c.address !== lk.ZERO_ADDRESS);
for (const c of candidates) {
  const [t0, t1] = await lk.archiveCalls({ ep, cacheFile: CALLS, calls: [
    { to: c.address, data: lk.selector("token0()"), block: END }, { to: c.address, data: lk.selector("token1()"), block: END }] });
  if (lk.addressFromTopic(t0) !== USDC || lk.addressFromTopic(t1) !== WETH) throw new Error(`token order of ${c.address}`);
}
candidates.push({ venue: "v4", fee: 500, address: PM, poolId: V4_POOL });

// Logs are cached in segments of SEG blocks (one getLogsCached name each): a single 90-day file of the 0.01% pool
// passed Node's 512 MB string limit on read.
const SEG = 36000;
const segments = [];
for (let a = START - SEED_BLOCKS; a <= END; a += SEG) segments.push([a, Math.min(END, a + SEG - 1)]);
const decodeOf = (c) => (c.venue === "v3" ? lk.decodeV3Swap : lk.decodeV4Swap);
async function eachSegment(c, fn) {
  const base = c.venue === "v3" ? `swaps-v3-${c.address.slice(2, 10)}` : `swaps-v4-${V4_POOL.slice(2, 10)}`;
  const topics = c.venue === "v3" ? [lk.TOPIC.v3Swap] : [lk.TOPIC.v4Swap, V4_POOL];
  for (const [a, b] of segments) {
    const logs = await lk.getLogsCached({ ep, address: c.address, topics, fromBlock: a, toBlock: b, dir: DIR, name: `${base}-${a}`, window: c.venue === "v3" && c.fee <= 500 ? 2000 : 10000 });
    fn(logs);
  }
  return base;
}
const results = [];
for (const c of candidates) {
  let vol = 0n, inWin = 0, before = 0;
  const dec = decodeOf(c);
  const name = await eachSegment(c, (logs) => {
    for (const l of logs) {
      if (l.blockNumber <= START) { before++; continue; }
      const s = dec(l);
      inWin++;
      vol += s.amount0 < 0n ? -s.amount0 : s.amount0;
    }
  });
  results.push({ ...c, name, swapsInWindow: inWin, swapsBeforeWindow: before, usdcVolume: lk.formatUnits(vol, 6), vol });
  console.error(`${name}: ${inWin} swaps, ${results.at(-1).usdcVolume} USDC`);
}
results.sort((a, b) => (b.vol > a.vol ? 1 : b.vol < a.vol ? -1 : 0));
const win = results[0];
if (!win.swapsBeforeWindow) throw new Error("no seed swap before the first opening");

// rows in the stock-replay format: [block, logIndex, tick, sqrtPriceX96 (string), transactionHash]; from the cache only
const rows = [];
await eachSegment(win, (logs) => { const dec = decodeOf(win); for (const l of logs) { const s = dec(l); rows.push([l.blockNumber, l.logIndex, s.tick, s.sqrtPriceX96.toString(), l.transactionHash]); } });
writeFileSync(join(OUT, "swaps-ETH.json.gz"), gzipSync(JSON.stringify(rows)));
writeFileSync(join(OUT, "days-ETH.json"), JSON.stringify(days, null, 1));

// ---- verification: slot0 at every opening and decision block equals the last swap at or before it
const lastAt = (b) => { let lo = 0, hi = rows.length - 1; while (lo < hi) { const m = (lo + hi + 1) >> 1; if (rows[m][0] <= b) lo = m; else hi = m - 1; } return rows[lo]; };
const vb = Object.values(days).flatMap((d) => [d.opening, d.bid, d.decision]);
let slot0;
if (win.venue === "v3") slot0 = await lk.archiveCalls({ ep, cacheFile: VERIFY, calls: vb.map((b) => ({ to: win.address, data: lk.selector("slot0()"), block: b })) });
let equal = 0;
const mism = [];
vb.forEach((b, i) => {
  const got = BigInt("0x" + slot0[i].slice(2, 66));
  if (got.toString() === lastAt(b)[3]) equal++; else mism.push({ block: b, slot0: got.toString(), path: lastAt(b)[3] });
});
const prov = {
  chainId: 1, windowUtc: [iso(mids[0]), iso(mids[NDAYS - 1])], pinnedHead: HEAD, startBlock: START, endBlock: END,
  seedFromBlock: START - SEED_BLOCKS, endpoint: { label: "chainstack-eth", host: "chainstack (archive)", roles: ["logs", "headers", "eth_call"], envVar: "CHAINSTACK_RPC_1" },
  candidates: results.map(({ dec, vol, ...r }) => r), selected: { venue: win.venue, fee: win.fee, address: win.address, poolId: win.poolId ?? null, token0: USDC, token1: WETH, stockIsCurrency0: false },
  boundaryRule: "opening = last block before 00:00 UTC, bid = first block at or after 01:59:00, decision = last block before 23:59:00; each checked against headers (ts(b) and ts(b +/- 1))",
  verification: { rule: "slot0().sqrtPriceX96 at every opening, bid and decision block equals the post-swap sqrtPriceX96 of the last cached swap at or before that block", checked: vb.length, equal, mismatches: mism },
  counters: lk.counters(),
};
writeFileSync(join(RES, "eth-provenance.json"), JSON.stringify(prov, null, 1));
console.error(`selected ${win.venue} ${win.fee} ${win.address}; slot0 checks ${equal}/${vb.length}`, JSON.stringify(lk.counters()));
if (mism.length) process.exit(1);
