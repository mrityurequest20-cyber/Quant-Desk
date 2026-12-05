/* MarketLens: plain words in Simple mode. The owner asked (5 Dec 2026) for the whole app "very simplified and
   understandable, without any big jargon". Every sentence on screen comes from many writers (this app, the Python
   build's readings, the chart explainer, the reading guides, the news cards), so the vocabulary is set in ONE place:
   in Simple mode each word on screen passes through RULES below; Analyst mode keeps the exact terms.

   Rules are ordered: longer phrases first, so "realised vol (21d)" is read before "vol". Each replacement is itself
   free of the jargon it removes, so running the rules twice changes nothing (tested). Not touched: form fields,
   the strategy picker's names, and headlines from the news (links out of the app): a quote is never reworded.

   plain(text) -> text                       pure (tested in marketlens/tests/test_plainwords.py)
   watch(root) / unwatch()                   keeps every new piece of text on the page plain while Simple mode is on */
(function (root) {
  "use strict";
  const N = String.raw`(\d+(?:\.\d+)?)`;
  const RULES = [
    // ---- how unusual: ranks against the instrument's own past year
    [new RegExp(String.raw`\b(\d+)(?:st|nd|rd|th) percentile of (?:1y|the past year)`, "g"), "higher than $1% of the past year"],
    [/\b(\d+)(?:st|nd|rd|th) percentile\b/g, "higher than $1% of the past year"],
    [/\bpercentiles?\b/gi, "rank in the past year"],
    [/\bpct 1y\b/gi, "rank (past year)"],
    [new RegExp(N + "-sigma day", "g"), "$1× normal-size day"],
    [new RegExp(N + "σ for it", "g"), "$1× its typical change"],
    [new RegExp(N + "σ", "g"), "$1× typical"],
    [/\bone-standard-deviation\b/gi, "typical-swing"],
    [/\b(?:one )?standard deviations?\b/gi, "typical swing"],
    // ---- futures: what the day's price and open positions together say
    [/\bLong build-?up\b/g, "New buying"], [/\blong build-?up\b/g, "new buying"],
    [/\bShort build-?up\b/g, "New selling"], [/\bshort build-?up\b/g, "new selling"],
    [/\bShort covering\b/g, "Sellers exiting"], [/\bshort covering\b/g, "sellers exiting"],
    [/\bLong unwinding\b/g, "Buyers exiting"], [/\blong unwinding\b/g, "buyers exiting"],
    [/\bfutures build-?up\b/gi, "futures positions"],
    [/\bbuild-?up\b/g, "positions"],
    [/\bOI units\b/g, "units"],
    [/\bopen interest\b/g, "open positions"], [/\bOpen interest\b/g, "Open positions"],
    [/\bOI\b/g, "open positions"],
    [/\bPCR\b/g, "put/call ratio"],
    [/\bMax pain\b/g, "Sellers' best price"], [/\bmax pain\b/gi, "sellers' best price"],
    [/\bput wall\b/gi, "biggest put level"], [/\bcall wall\b/gi, "biggest call level"],
    [/^Basis$/, "Futures premium"], [/^BASIS$/, "FUTURES PREMIUM"],
    // ---- options: how much movement they price, against how much came
    [/\bIV\s*[−-]\s*(?:RV|realised)\b/g, "extra priced in"],
    [/\bRV5\b/g, "last week's swing"], [/\bRV21\b/g, "last month's swing"], [/\bRV63\b/g, "the last 3 months' swing"],
    [/\bRV\b/g, "actual swing"],
    [/\b[Rr]ealised vol(?:atility)? \(21d\)/g, "actual swing (last month)"],
    [/\bRealised 21d \(actual\)/g, "What actually happened (1 month)"],
    [/\bImplied 30d \(options' price\)/g, "What options expect (1 month)"],
    [/\bRealised 21d\b/g, "Actual swing (1 month)"],
    [/\bmonth realised\b/g, "month actually moved"],
    [/\b[Rr]ealised vol(?:atility)?\b/g, "actual swing"],
    [/\bOptions price \(IV 30d\)/g, "Options' price (next month)"],
    [new RegExp(String.raw`\bIV ` + N + String.raw` \((\d+)% of the past year\)`, "g"), "options' price higher than $2% of the past year"],
    [/\b30-day IV\b/g, "1-month expected swing"], [/\bIV 30d\b/g, "Expected swing (1 month)"],
    [/\bIV smile\b/g, "option prices across strikes"],
    [/\bIV\b/g, "expected swing"],
    [/\bimplied vol(?:atility)?\b/gi, "expected swing"],
    [/\bskew \(25d risk reversal\)/gi, "put-vs-call tilt"],
    [/\b(?:25d )?risk reversal\b/gi, "put-vs-call tilt"],
    [/\bSkew \(RR\)/g, "Put-call tilt"], [/\bSKEW \(RR\)/g, "PUT-CALL TILT"],
    [/\bskew\b/g, "put-vs-call tilt"], [/\bSkew\b/g, "Put-vs-call tilt"],
    [/\bTerm structure\b/g, "Near vs far months"], [/\bterm structure\b/gi, "near vs far months"],
    [/\bstraddle-priced\b/g, "options-priced"],
    [/\bA fairly priced straddle gives\b/g, "Fairly priced options give"],
    [/\b(?<!Long |Short )straddle\b/g, "call + put pair"],
    [/\bvol pts\b/g, "pts"], [/\bvol points?\b/g, "points"],
    [/\bAverage true range\b/g, "Typical day's full range"],
    [/\bYang-Zhang\b/g, "range-based"], [/\bGarman-Klass\b/g, "high-low based"],
    [/\bOvernight share of variance\b/g, "Share of the movement that comes overnight"],
    [/\(annualised carry\)/g, "(as a yearly rate)"], [/^Carry$/, "Yearly rate"], [/^CARRY$/, "YEARLY RATE"],
    [/\bannualised\b/g, "in yearly terms"],
    [/\(14d\)/g, "(last 14 days)"], [/\(21d\)/g, "(last month)"], [/\(63d\)/g, "(last 3 months)"],
    [/\bVolatility\b/g, "Swings"], [/\bvolatility\b/g, "swings"],
    [/\bRange vol vs close vol\b/g, "Day's range vs close-to-close swing"],
    [/\bvol\b/g, "swing"],
    // ---- who trades, and how sure a record is
    [/\bFII cash\b/g, "Foreign investors' cash"], [/\bFIIs\b/g, "Foreign investors"], [/\bFII\b/g, "Foreign investors"],
    [/\bDIIs\b/g, "Indian institutions"], [/\bDII\b/g, "Indian institutions"],
    [/\bout-of-sample\b/gi, "on days it never saw"],
    [/\bbase rates?\b/gi, "usual rate"],
    [/\bthe regime\b/g, "the market's mood"], [/\bregime\b/g, "market mood"], [/\bRegime\b/g, "Market mood"],
  ];

  function plain(text) {
    let s = String(text);
    for (const [re, to] of RULES) s = s.replace(re, to);
    return s;
  }

  const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "INPUT", "SELECT", "OPTION", "CODE", "PRE"]);
  function keep(el) {
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      if (SKIP.has(e.tagName) || (e.dataset && "exact" in e.dataset)) return true;
      if (e.tagName === "A" && /^https?:/i.test(e.getAttribute("href") || "")) return true;   // a headline: never reworded
    }
    return false;
  }
  function apply(node) {
    if (!node) return;
    if (node.nodeType === 3) {
      if (node.parentElement && !keep(node.parentElement)) { const v = plain(node.nodeValue); if (v !== node.nodeValue) node.nodeValue = v; }
      return;
    }
    if (node.nodeType !== 1 || keep(node)) return;
    const w = document.createTreeWalker(node, 4 /* NodeFilter.SHOW_TEXT */);
    const all = [];
    for (let t = w.nextNode(); t; t = w.nextNode()) all.push(t);
    all.forEach(apply);
  }
  let obs = null;
  function watch(rootEl) {
    apply(rootEl);
    if (obs || typeof MutationObserver === "undefined") return;
    obs = new MutationObserver((ms) => { for (const m of ms) m.addedNodes.forEach(apply); });   // runs before the page paints
    obs.observe(rootEl, { childList: true, subtree: true });
  }
  function unwatch() { if (obs) { obs.disconnect(); obs = null; } }

  const api = { RULES, plain, apply, watch, unwatch };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Plain = api;
})(typeof window !== "undefined" ? window : globalThis);
