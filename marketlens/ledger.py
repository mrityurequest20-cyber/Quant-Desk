"""The forecast ledger: what MarketLens said each day, written down before the outcome, so it can be scored later.

Two rows a session go into a monthly JSONL (ledger_YYYY-MM.jsonl, kept as assets of the `lens-ledger` GitHub release):
  * "pre"   - the morning brief (data/premarket.json): the gap model's call, the priced range, the regime, the base rate of an
              up day. Each pre-open run replaces the day's earlier one, so the last snapshot before the open is what stays.
  * "close" - the nightly build's closing readings for each index and stock (data/live_base.json): close, front IV, IV30,
              RV21, the one-session move the front IV prices, and the dealer-gamma reading.
Everything comes from the public site, never from licensed broker data. Rows are never edited after the day (a day missing because the ledger did not exist yet may be filled once from
ledger_backfill.jsonl, each such row marked `backfilled` with why): a re-run of the
same (date, kind) overwrites it with the same inputs, and `score` only reads.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

RELEASE = "lens-ledger"
TITLE = "MarketLens forecast ledger"
NOTES = ("Each session's pre-market call and closing readings from MarketLens (marketlens/ledger.py), written before the outcome "
         "so they can be scored. Public data only. Not a software release.")
WEEKEND_W = 0.2
BYEAR = 261 + WEEKEND_W * 104             # as marketlens/engine/vol.py: one session is 1/BYEAR of a year


def _last(x):
    if isinstance(x, list):
        x = next((v for v in reversed(x) if isinstance(v, (int, float)) and math.isfinite(v)), None)
    return round(float(x), 6) if isinstance(x, (int, float)) and math.isfinite(x) else None


def pre_row(snap: dict) -> dict | None:
    """The morning brief as one ledger row; None for a brief with no date."""
    asof = str(snap.get("asof", ""))
    if len(asof) < 10:
        return None
    gap, rng, reg, dr = snap.get("cue_gap") or {}, snap.get("range") or {}, snap.get("regime") or {}, snap.get("direction") or {}
    return {"date": asof[:10], "kind": "pre", "asof": asof, "prev_date": snap.get("prev_date"), "prev_close": snap.get("prev_close"),
            "stale_close": bool(snap.get("stale_close")),
            "gap": _last(gap.get("gap")), "open": _last(gap.get("open")), "gap_sign_hit": _last(gap.get("sign_out")),
            "exp_move": _last(rng.get("exp_move")), "typical_pts": _last(rng.get("typical_pts")),
            "small_pts": _last(rng.get("small_pts")), "big_pts": _last(rng.get("big_pts")), "over_1_5": _last(rng.get("over_1_5")),
            "regime": reg.get("kind"), "base_up": _last(dr.get("base_up")), "direction_works": bool(dr.get("any_works")),
            "events_high": sum(1 for e in snap.get("events") or [] if isinstance(e, dict) and e.get("impact") == "High")}


def close_row(base: dict) -> dict | None:
    """The closing readings of every instrument in live_base.json as one row; the date is the most common `asof`."""
    syms, dates = {}, []
    for s, d in sorted(base.items()):
        if not isinstance(d, dict) or not isinstance(d.get("close"), (int, float)):
            continue
        dates.append(str(d.get("asof", ""))[:10])
        ivf, g = _last(d.get("iv_front")), d.get("gamma") or {}
        syms[s] = {"asof": str(d.get("asof", ""))[:10], "close": _last(d.get("close")), "iv_front": ivf, "iv30": _last(d.get("iv30")),
                   "rv21": _last(d.get("rv21")), "vrp": _last(d.get("vrp")),
                   "move_1d": round(ivf / math.sqrt(BYEAR), 6) if ivf else None,
                   "gamma_net": _last(g.get("net_total")), "gamma_flip": _last(g.get("flip")), "gamma_margin": _last(g.get("margin"))}
    if not syms:
        return None
    date = max(set(dates), key=dates.count)
    return {"date": date, "kind": "close", "syms": syms}


def merge(rows: list[dict], row: dict) -> list[dict]:
    """Put `row` in, replacing any row of the same (date, kind); sorted by date then kind."""
    out = [r for r in rows if (r.get("date"), r.get("kind")) != (row["date"], row["kind"])] + [row]
    return sorted(out, key=lambda r: (r.get("date", ""), r.get("kind", "")))


def month_file(date: str) -> str:
    return f"ledger_{date[:7]}.jsonl"


def read(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]


def write(path: Path, rows: list[dict]) -> None:
    Path(path).write_text("".join(json.dumps(r, separators=(",", ":"), sort_keys=True) + "\n" for r in rows))


BACKFILL = Path(__file__).with_name("ledger_backfill.jsonl")


def record(folder: Path, row: dict, backfill: Path | None = None) -> str:
    """Merge a row into its month's file in `folder`; returns the file name. Rows in `backfill` (reviewed in the repo, each
    marked `backfilled` with why) fill only a (date, kind) the month does not hold yet: a written row is never replaced."""
    name = month_file(row["date"])
    rows = merge(read(Path(folder) / name), row)
    have = {(r.get("date"), r.get("kind")) for r in rows}
    for b in read(backfill or BACKFILL):
        if month_file(b["date"]) == name and (b["date"], b["kind"]) not in have and b.get("backfilled"):
            rows = merge(rows, b)
    write(Path(folder) / name, rows)
    return name


def score(rows: list[dict], sym: str = "NIFTY") -> dict:
    """How the calls did, for one instrument, over every day that has its outcome.

    Range: the day's close-to-close move against the morning's priced points (inside `typical_pts`, beyond `big_pts`), and how often
    it went beyond 1.5x the expected move against the model's own `over_1_5` chance. Buyer: (|move| / priced move)^2 - 1, a
    delta-hedged straddle's P&L in units of one day's theta, the priced move taken from the previous close's front IV (no costs,
    no vega). Up days against the base rate. The gap call itself needs the open, which the close rows do not hold: not scored here.
    """
    pre = {r["date"]: r for r in rows if r.get("kind") == "pre"}
    close = sorted((r for r in rows if r.get("kind") == "close" and sym in r.get("syms", {})), key=lambda r: r["date"])
    days = []
    for prev, cur in zip(close, close[1:]):
        a, b = prev["syms"][sym], cur["syms"][sym]
        if not (a.get("close") and b.get("close")):
            continue
        mv = b["close"] / a["close"] - 1
        d = {"date": cur["date"], "move": round(mv, 6)}
        if a.get("move_1d"):
            d["buyer"] = round((abs(mv) / a["move_1d"]) ** 2 - 1, 3)
        p = pre.get(cur["date"])
        if p and sym == "NIFTY" and p.get("typical_pts") and p.get("prev_close"):
            pts = abs(b["close"] - p["prev_close"])
            d.update(inside_typical=pts <= p["typical_pts"], beyond_big=bool(p.get("big_pts")) and pts > p["big_pts"],
                     over_1_5=bool(p.get("exp_move")) and abs(mv) > 1.5 * p["exp_move"], p_over_1_5=p.get("over_1_5"),
                     base_up=p.get("base_up"), regime=p.get("regime"))
        days.append(d)
    out = {"sym": sym, "days": len(days), "rows": days}
    if days:
        out["up_share"] = round(sum(d["move"] > 0 for d in days) / len(days), 3)
        b = [d["buyer"] for d in days if "buyer" in d]
        if b:
            out["buyer_total"], out["buyer_win_share"] = round(sum(b), 2), round(sum(x > 0 for x in b) / len(b), 3)
        r = [d for d in days if "inside_typical" in d]
        if r:
            out["scored_mornings"] = len(r)
            out["inside_typical_share"] = round(sum(d["inside_typical"] for d in r) / len(r), 3)
            out["over_1_5_share"] = round(sum(d["over_1_5"] for d in r) / len(r), 3)
            ps = [d["p_over_1_5"] for d in r if isinstance(d.get("p_over_1_5"), (int, float))]
            out["over_1_5_expected"] = round(sum(ps) / len(ps), 3) if ps else None
    return out


def run(site: Path, kind: str, release: str | None = RELEASE, work: Path | None = None) -> str | None:
    """Add today's row of `kind` from the site folder to the ledger; with a release, pull its month file first and push it back."""
    site = Path(site)
    src = site / "data" / ("premarket.json" if kind == "pre" else "live_base.json")
    if not src.exists():
        print(f"ledger: no {src.name} in the site, nothing recorded")
        return None
    row = (pre_row if kind == "pre" else close_row)(json.loads(src.read_text()))
    if not row:
        print(f"ledger: {src.name} held nothing to record")
        return None
    work = Path(work or site.parent / "_ledger")
    work.mkdir(parents=True, exist_ok=True)
    store = None
    if release:
        from quantdesk.data.warehouse import ReleaseStore
        store = ReleaseStore(release, title=TITLE, notes=NOTES)
        store.pull(work, [month_file(row["date"])])
    name = record(work, row)
    if store:
        store.push(work, [name])
    print(f"ledger: recorded {kind} for {row['date']} in {name}" + (f" ({release})" if store else ""))
    return name
