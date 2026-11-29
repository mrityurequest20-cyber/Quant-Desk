/* MarketLens: live headlines on the News page. With the owner's live key on this device, it reads the desk's news
   digest from the relay (GET /news: public headlines with tone, impact, event type and the instruments they name,
   refreshed by the desk's news job about every ten minutes) every 30 seconds, and matches each headline to the
   running situations with the same rules the daily build uses (each situation's pattern ships in data/news.json).

   It also reads MarketLens's live cards (GET /news/intel, marketlens/news/live.py): each event headline labelled by the
   student, with what that kind of news has done on its instruments and the closest past headlines.

   summarize(digest, situations, nowMs) -> {rows, bySit, events}   pure: tested in marketlens/tests/test_newslive.py */
(function (root) {
  "use strict";
  const KEY = "qd.livekey";
  const POLL_MS = 30000;
  const N = { digest: null, storedAt: null, at: null, err: "", mode: "init", timer: null, intel: null, intelAt: null };

  function compile(sits) {
    return (sits || []).map((s) => { try { return { id: s.id, name: s.name, re: new RegExp(s.re, "i") }; } catch (e) { return null; } }).filter(Boolean);
  }
  function summarize(digest, sits, nowMs) {
    const pats = compile(sits);
    const items = (digest && Array.isArray(digest.items) ? digest.items : []).filter((x) => x && x.title);
    const dayStart = (() => { const d = new Date(nowMs + 5.5 * 3600e3); d.setUTCHours(0, 0, 0, 0); return d.getTime() - 5.5 * 3600e3; })();   // IST midnight
    const rows = items.map((x) => {
      const hit = pats.filter((p) => p.re.test(x.title)).map((p) => p.id);
      const ms = Date.parse(x.ts);
      return { ts: x.ts, ms, title: x.title, link: x.link || "", source: x.source || "", tone: typeof x.tone === "number" ? x.tone : 0,
        impact: x.impact || "low", event: x.event || "general", recap: !!x.recap, symbols: x.symbols || [], sits: hit, today: ms >= dayStart };
    }).sort((a, b) => b.ms - a.ms);
    const bySit = {};
    for (const r of rows) for (const id of r.sits) {
      const b = bySit[id] || (bySit[id] = { n: 0, today: 0, latest: null });
      b.n += 1; if (r.today) b.today += 1; if (!b.latest) b.latest = r;
    }
    return { rows, bySit, events: (digest && digest.events) || [] };
  }
  const toneWord = (t) => (t <= -0.25 ? "negative" : t >= 0.25 ? "positive" : "neutral");

  async function poll() {
    if (typeof document !== "undefined" && (document.hidden || !(document.getElementById("newsLive") || (location.hash || "").startsWith("#/picture")))) return;   // only while a News page or the market picture is open
    let k = "";
    try { k = localStorage.getItem(KEY) || ""; } catch (e) { k = ""; }
    if (!k) { N.mode = "nokey"; emit(); return; }
    try {
      const r = await fetch("/news", { headers: { Authorization: "Bearer " + k }, cache: "no-store" });
      if (r.status === 401) { N.mode = "nokey"; N.err = "That key was not accepted."; emit(); return; }
      if (!r.ok) throw new Error("the relay answered " + r.status);
      const j = await r.json();
      N.digest = j.digest || null; N.storedAt = j.stored_at || null; N.at = Date.now(); N.err = ""; N.mode = N.digest ? "live" : "empty";
      try {                                   // MarketLens's live cards for the digest's event headlines (marketlens/news/live.py)
        const ri = await fetch("/news/intel", { headers: { Authorization: "Bearer " + k }, cache: "no-store" });
        if (ri.ok) { const ji = await ri.json(); N.intel = ji.intel || null; N.intelAt = ji.stored_at || null; }
      } catch (e) { /* the cards are extra: the headlines stand without them */ }
    } catch (e) { N.err = String(e && e.message || e).slice(0, 120); N.mode = N.digest ? "stale" : "error"; }
    emit();
  }
  function emit() { try { root.dispatchEvent(new Event("ml-news")); } catch (e) { /* not in a browser */ } }
  function start() { if (N.timer) return; poll(); N.timer = setInterval(poll, POLL_MS); }

  const api = { summarize, toneWord, start, poll, state: N };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.MLNews = api;
})(typeof window !== "undefined" ? window : globalThis);
