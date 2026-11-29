#!/usr/bin/env python3
"""Start the session recorder (record.yml), and the Kite tick recorder (kite-record.yml, once a day, never retried), when
they should be running and aren't (run by scheduler.yml every few minutes).

Until 6 Nov 2026 this started the live paper desk (live.yml); the owner stopped paper trading and the recorder took
its place, with the same rules.

Why: GitHub's scheduled events are best-effort. On 29 Sep – 1 Oct 2026 live.yml's 08:52 IST cron was
delivered at 15:27, 15:19 and 15:46 IST: the desk traded 11 minutes in three sessions. This check is
itself scheduled (so each firing can be late too), but it fires every few minutes all day, so some
firings land in the morning, and any one of them starting the desk is enough. It starts the desk by
workflow_dispatch, which GitHub runs at once.

Rules, on an NSE trading day between 08:25 and 14:45 IST:
  * a live.yml run is queued or running            → nothing to do
  * a run today was cancelled                      → the operator stopped the desk (the kill switch): stay stopped
  * a run today succeeded                          → the session is covered
  * a run today failed                             → start it again, at most 3 starts a day
  * no run today                                   → start it
Outside that window it arms a waiter instead, because the check itself arrives only a few times a day (scheduler.yml
fired 4 times in 17 hours on 2-3 Oct 2026, never between 08:25 and 14:45). When the next session's wake-up (08:30 IST)
is less than WAITER_MAX away and no waiter is armed yet, it dispatches wake.yml. That job sleeps on its runner until
08:30 IST, then runs this check, which starts the desk. Any one firing in the six hours before the open is then enough.
A public repository's hosted minutes are free, so a sleeping job costs nothing.

Standard library only; reads the holiday list straight from config/quantdesk.yaml."""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
import time
from pathlib import Path

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
WINDOW = (dt.time(8, 25), dt.time(14, 45))
MAX_STARTS = 3
WAKE = dt.time(8, 30)                       # when an armed waiter starts the desk (inside WINDOW)
WAITER_MAX = dt.timedelta(hours=5, minutes=40)   # a hosted job may run 6 h: sleep at most this long
WORKFLOW = "record.yml"                    # the recorder; live.yml (the paper desk) was retired on 6 Nov 2026
# The Kite tick recorder logs in to Zerodha by itself (deploy/kite_autologin.py). It is started once a day and never
# again after a failure: a wrong or changed password retried every few minutes would lock the owner's Zerodha account.
KITE_WORKFLOW, KITE_MAX_STARTS = "kite-record.yml", 1
# The every-minute F&O stock chain recorder (record-stocks.yml, Kotak only): started like the session recorder, retried once if a day's run failed, and a problem listing or starting it never
# holds up the main recorder (it is a separate workflow with its own concurrency group).
STOCK_WORKFLOW, STOCK_MAX_STARTS = "record-stocks.yml", 2
# The manual paper runner (paper-desk.yml): carries out the owner's queued paper orders through the paper risk gate. Like the stock recorder, a problem listing or starting it never holds up the main recorder.
# It is safe to start again after a failure (it restores its account from the relay and the ledger branch, and an order is never filled twice), so it gets three starts a day.
PAPER_WORKFLOW, PAPER_MAX_STARTS = "paper-desk.yml", 3
PAPER_WINDOW = (dt.time(5, 55), dt.time(23, 25))     # the owner's desk hours, 06:00 to midnight IST (13 Nov 2026): first started at 05:55; a runner that stopped early is started again until 23:25, so the 15:20 sale, the 15:31 settlement and the MCX evening are still covered
# The Fyers feed (fyers-feed.yml, docs/FEEDS.md): MCX and currency to the live relay, 09:00 to 23:58. It logs in to Fyers by itself, so like the Kite recorder it is started once a day and
# never again after a failure (a wrong PIN retried every few minutes could lock the owner's Fyers account). Its window runs into the evening: a late start still covers the MCX evening.
FYERS_WORKFLOW, FYERS_MAX_STARTS = "fyers-feed.yml", 1
FYERS_WINDOW = (dt.time(8, 25), dt.time(20, 0))
# The Angel One feed (angel-feed.yml, docs/FEEDS.md): currency to the live relay, 09:00 to 17:05. It logs in to Angel One, so it too is started once a day and never retried.
ANGEL_WORKFLOW, ANGEL_MAX_STARTS = "angel-feed.yml", 1
ANGEL_WINDOW = (dt.time(8, 25), dt.time(16, 0))
# The pre-market brief (premarket.yml, docs/PREMARKET.md): its own cron was delivered 5 to 6 hours late on every trading day from 10 to 13 Nov 2026 (first runs at 10:54 to 11:57 IST), so the
# brief, its tail models and news analogues were never ready for the 06:00 to 09:15 day plan. Dispatched from here instead (this scheduler is fired by the Worker's cron every ten minutes). The job sleeps
# on its runner until 06:00 IST and then publishes every quarter hour to 09:15, so a start from 05:20 is what it expects. It logs in to no broker: one more start after a failure is safe.
PREMARKET_WORKFLOW, PREMARKET_MAX_STARTS = "premarket.yml", 2
PREMARKET_WINDOW = (dt.time(5, 20), dt.time(9, 10))
# The news digest (news.yml): the desk's public RSS feeds read by its news engine and sent to the relay for the app's News panel. Unlike the recorders it is not once a day: it is started on every tick of
# the session (the Worker's cron fires this scheduler every ten minutes) if none is queued or running and the last one is at least eight minutes old. A failure here never matters to anything else.
# News does not keep market hours: it runs around the clock, every day (8 Nov 2026, owner: "nothing is getting missed out"), so a story at night or on a weekend is already in the digest when the market opens.
NEWS_WORKFLOW = "news.yml"
NEWS_EVERY = dt.timedelta(minutes=8)
# The FX minute bars (fx-minutes.yml, public Yahoo data, no login): FX closes Friday 22:00 UTC and reopens Sunday 22:00 UTC, so the last day's bars are complete by 04:00 IST Tue to Sat. GitHub's cron for it
# ("30 22 * * 1-5") is best-effort; this dispatches it too, and unlike a job that logs in it may be started again (up to three times a day) when a run failed, since nothing logs in.
FX_WORKFLOW, FX_MAX_STARTS = "fx-minutes.yml", 3
FX_WINDOW = (dt.time(4, 5), dt.time(11, 0))
ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}
# MarketLens's own jobs (marketlens/, docs in each workflow): GitHub's cron for them was best-effort too (29 Nov 2026: the 22:17 student run never fired), so they are started
# from here. None logs in to a broker or spends money, so a failed start may be tried again (up to `max` a window). Each: (workflow, windows in IST, which days, max starts
# a window, `-f` inputs, and from when a success counts: the window's start, or "day" for since midnight (the site build, which the warehouse run normally starts)).
ML_JOBS = (
    ("marketlens-news-student.yml", ((dt.time(22, 15), dt.time(23, 59)),), "daily", 2, {"mode": "daily"}, "window"),        # collect the day's news, label it
    ("marketlens-news-teachers.yml", ((dt.time(1, 55), dt.time(5, 30)),), "daily", 2, {"mode": "label"}, "window"),        # the free teachers, overnight
    ("marketlens-news-deep.yml", ((dt.time(11, 10), dt.time(16, 0)),), "saturday", 1, {}, "window"),                        # the weekly retrain
    ("marketlens-premarket.yml", ((dt.time(8, 17), dt.time(8, 40)), (dt.time(8, 47), dt.time(9, 5)), (dt.time(9, 7), dt.time(9, 20))),
     "trading", 1, {}, "window"),                                                                                             # the morning snapshots
    ("marketlens.yml", ((dt.time(20, 10), dt.time(23, 0)),), "weekdays", 2, {}, "day"),                                       # the site, if the warehouse run did not
)


def _dates_at(text: str, path: tuple[str, ...]) -> set[dt.date]:
    """The `- YYYY-MM-DD` list under the key `path` (for example ("calendar", "holidays")) of a YAML text, read by indentation with the standard library only
    (this script runs on the runner's bare python3). Each key is looked for among its parent's DIRECT children only, so a same-named list elsewhere, or deeper, is
    never taken (audit K-37, FH-07: the first `holidays:` line in the file was the currency segment's, 20 dates where NSE has 16)."""
    lines = []
    for raw in text.splitlines():
        body = raw.split("#", 1)[0].rstrip()
        if body.strip():
            lines.append((len(body) - len(body.lstrip()), body.strip()))
    lo, hi, base = 0, len(lines), -1
    for key in path:
        child, found = None, None
        for k in range(lo, hi):                                          # [lo, hi) is already the parent's block (set below), so every line here is inside it
            ind, t = lines[k]
            child = ind if child is None else child
            if ind == child and t == f"{key}:":
                found = k
                break
        if found is None:
            return set()
        base, lo = lines[found][0], found + 1
        for k in range(lo, hi):                                          # the key's block ends at the next line not deeper than it
            if lines[k][0] <= base and not lines[k][1].startswith("- "):
                hi = k
                break
    out = set()
    for k in range(lo, hi):
        ind, t = lines[k]
        m = re.match(r"^-\s*(\d{4}-\d{2}-\d{2})$", t)
        if not (m and ind >= base):                                     # YAML allows the items at the key's own indent; a less indented one is not its
            break
        out.add(dt.date.fromisoformat(m.group(1)))
    return out


def holidays(config: Path) -> set[dt.date]:
    """NSE's weekday holidays: calendar.holidays (the same list as quantdesk.config's Config.holidays())."""
    return _dates_at(config.read_text(encoding="utf-8"), ("calendar", "holidays"))


def mcx_closures(config: Path) -> set[dt.date]:
    """MCX's weekday full-day closures (markets.mcx.holidays). On any other weekday NSE holiday MCX trades its evening, from 17:00 (markets/sessions.py)."""
    return _dates_at(config.read_text(encoding="utf-8"), ("markets", "mcx", "holidays"))


MCX_EVENING_FROM = dt.time(16, 50)                     # on an NSE holiday MCX opens at 17:00: the evening's workflows start a little before
MCX_EVENING_WORKFLOWS = frozenset({"paper-desk.yml", "fyers-feed.yml"})     # the MCX evening's own (the paper desk trades it; Fyers is its first feed)


def decide(now: dt.datetime, runs: list[dict], hols: set[dt.date], max_starts: int = MAX_STARTS, window: tuple[dt.time, dt.time] = WINDOW,
           mcx_evening: set[dt.date] | None = None, day_from: dt.time | None = None) -> tuple[str, str]:
    """('start' | 'wait', why). `runs`: the recorder's runs as `gh run list --json status,conclusion,createdAt,event` gives them. `mcx_evening`: for the MCX
    evening's workflows, MCX's weekday full closures; an NSE holiday that is not one is an MCX evening, and the workflow may start from MCX_EVENING_FROM (K-37)."""
    now = now.astimezone(IST)
    day = now.date()
    if day.weekday() < 5 and day in hols and mcx_evening is not None and day not in mcx_evening:
        window = (max(window[0], MCX_EVENING_FROM), max(window[1], MCX_EVENING_FROM))
        if not (window[0] <= now.time() < window[1]):
            return "wait", f"{day} is an NSE holiday: only the MCX evening trades, from {MCX_EVENING_FROM:%H:%M}"
    elif day.weekday() >= 5 or day in hols:
        return "wait", f"{day} is not an NSE trading day"
    if not (window[0] <= now.time() < window[1]):
        return "wait", f"{now:%H:%M} IST is outside the start window {window[0]:%H:%M}–{window[1]:%H:%M}"
    if any(r.get("status") in ACTIVE for r in runs):
        return "wait", "the desk is already queued or running"
    today = [r for r in runs if _ist(r["createdAt"]).date() == day]
    if day_from is not None:                                            # the paper runner (audit K-36, risk review of #279): a run made before the desk's day does
        today = [r for r in today if _ist(r["createdAt"]).time() >= day_from]   # nothing (session.DESK_DAY_FROM), so it is not today's session, green or not
    if any(r.get("conclusion") == "cancelled" for r in today):
        return "wait", "a run today was cancelled: the desk was stopped on purpose, so it stays stopped"
    if any(r.get("conclusion") == "success" for r in today):
        return "wait", "today's session is already covered"
    if len(today) >= max_starts:
        return "wait", f"{len(today)} runs today and none succeeded: not starting again (look at the logs)"
    return "start", "no run today yet" if not today else f"today's run failed ({len(today)} so far): starting again"


def fx_due(now: dt.datetime, runs: list[dict]) -> tuple[bool, str]:
    """(start?, why) for the FX minute bars: Tue to Sat, 04:05 to 11:00 IST, until one run of today has succeeded (at most three starts)."""
    now = now.astimezone(IST)
    if now.date().weekday() not in (1, 2, 3, 4, 5):
        return False, f"{now.date()}: no FX day has just closed"
    if not (FX_WINDOW[0] <= now.time() < FX_WINDOW[1]):
        return False, f"{now:%H:%M} IST is outside the FX window {FX_WINDOW[0]:%H:%M}-{FX_WINDOW[1]:%H:%M}"
    if any(r.get("status") in ACTIVE for r in runs):
        return False, "an FX run is already queued or running"
    today = [r for r in runs if _ist(r["createdAt"]).date() == now.date()]
    if any(r.get("conclusion") == "success" for r in today):
        return False, "today's FX bars are already collected"
    if len(today) >= FX_MAX_STARTS:
        return False, f"{len(today)} FX runs today and none succeeded: not starting again (look at the logs)"
    return True, "due" if not today else f"today's FX run failed ({len(today)} so far): starting again"


def news_due(now: dt.datetime, runs: list[dict], hols: set[dt.date] | None = None) -> tuple[bool, str]:
    """(start?, why) for the news digest job: around the clock, every day (`hols` is kept for the callers and ignored). `runs`: news.yml's runs as `gh run list --json status,conclusion,createdAt,event` gives them."""
    now = now.astimezone(IST)
    if any(r.get("status") in ACTIVE for r in runs):
        return False, "a digest is already queued or running"
    if runs and now - max(_ist(r["createdAt"]) for r in runs) < NEWS_EVERY:
        return False, "the last digest was started less than eight minutes ago"
    return True, "due"


def ml_due(now: dt.datetime, runs: list[dict], windows, days: str, max_starts: int, since: str, hols: set[dt.date]) -> tuple[bool, str]:
    """(start?, why) for one MarketLens job: inside one of its windows on one of its days, none queued or running, none succeeded since the window opened (or since
    midnight), and fewer than `max_starts` started since then."""
    now = now.astimezone(IST)
    d, t = now.date(), now.time()
    ok_day = {"daily": True, "weekdays": d.weekday() < 5, "trading": d.weekday() < 5 and d not in hols, "saturday": d.weekday() == 5}.get(days, False)
    if not ok_day:
        return False, f"not a {days} day"
    win = next((w for w in windows if w[0] <= t < w[1]), None)
    if win is None:
        return False, "outside its windows " + ", ".join(f"{a:%H:%M}-{b:%H:%M}" for a, b in windows)
    if any(r.get("status") in ACTIVE for r in runs):
        return False, "one is already queued or running"
    start = dt.datetime.combine(d, dt.time(0, 0) if since == "day" else win[0], tzinfo=IST)
    recent = [r for r in runs if _ist(r["createdAt"]) >= start]
    if any(r.get("conclusion") == "success" for r in recent):
        return False, "already done in this window"
    if len(recent) >= max_starts:
        return False, f"{len(recent)} started in this window and none succeeded: not starting again (look at the logs)"
    return True, "due" if not recent else f"the last one failed ({len(recent)} so far): starting again"


def next_wake(now: dt.datetime, hols: set[dt.date]) -> dt.datetime:
    """The next trading day's WAKE at or after `now` (IST)."""
    now = now.astimezone(IST)
    day = now.date() if now.time() < WAKE else now.date() + dt.timedelta(days=1)
    while day.weekday() >= 5 or day in hols:
        day += dt.timedelta(days=1)
    return dt.datetime.combine(day, WAKE, tzinfo=IST)


def arm(now: dt.datetime, runs: list[dict], waiters: list[dict], hols: set[dt.date]) -> tuple[str, str, dt.datetime | None]:
    """('arm' | 'wait', why, wake time). `runs`: the recorder's runs; `waiters`: wake.yml runs (same shape)."""
    target = next_wake(now, hols)
    left = target - now.astimezone(IST)
    if left > WAITER_MAX:
        return "wait", f"the next wake-up ({target:%a %d-%b %H:%M} IST) is {left} away: too far to arm a waiter", target
    if any(r.get("status") in ACTIVE for r in waiters):
        return "wait", f"a waiter is already armed for {target:%a %H:%M} IST", target
    if any(r.get("status") in ACTIVE for r in runs):
        return "wait", "the desk is already queued or running", target
    return "arm", f"arming a waiter for {target:%a %d-%b %H:%M} IST ({left} from now)", target


def _ist(ts: str) -> dt.datetime:
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(IST)


def _runs(workflow: str) -> list[dict]:
    return json.loads(subprocess.run(["gh", "run", "list", "--workflow", workflow, "--limit", "30", "--json",
                                      "status,conclusion,createdAt,event"], check=True, capture_output=True,
                                     text=True, timeout=120).stdout or "[]")


def sleep_until(target: dt.datetime, say=print) -> bool:
    """Sleep on this runner until `target`; False if it is further away than a hosted job can wait."""
    left = target - dt.datetime.now(IST)
    if left > WAITER_MAX + dt.timedelta(minutes=10):
        say(f"refusing to sleep {left}: a hosted job would time out first")
        return False
    say(f"sleeping until {target:%a %d-%b %H:%M} IST ({max(left, dt.timedelta(0))})")
    while (left := (target - dt.datetime.now(IST)).total_seconds()) > 0:
        time.sleep(min(left, 300))
    return True


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    repo_root = Path(__file__).resolve().parent.parent
    hols = holidays(repo_root / "config" / "quantdesk.yaml")
    mcx_closed = mcx_closures(repo_root / "config" / "quantdesk.yaml")
    if argv[:1] == ["--wake"]:                       # wake.yml: the armed waiter
        if not sleep_until(dt.datetime.fromisoformat(argv[1]).astimezone(IST)):
            return 1
    now = dt.datetime.now(IST)
    started = False
    for wf, limit in ((PREMARKET_WORKFLOW, PREMARKET_MAX_STARTS), (KITE_WORKFLOW, KITE_MAX_STARTS), (FYERS_WORKFLOW, FYERS_MAX_STARTS), (ANGEL_WORKFLOW, ANGEL_MAX_STARTS),
                      (STOCK_WORKFLOW, STOCK_MAX_STARTS), (PAPER_WORKFLOW, PAPER_MAX_STARTS), (WORKFLOW, MAX_STARTS)):
        try:
            wf_runs = _runs(wf)
        except (subprocess.SubprocessError, OSError, ValueError):                 # a hung or missing gh, a bad answer: for the extra recorders never fatal
            if wf == WORKFLOW and WINDOW[0] <= now.time() < WINDOW[1]:            # (the scheduler now runs around the clock: only a failure inside the start window is worth failing the run)
                raise
            if wf == WORKFLOW:
                runs = []
            print(f"{wf}: could not list its runs; not starting it")          # the Kite recorder never holds up the main one
            continue
        action, why = decide(now, wf_runs, hols, limit, {PAPER_WORKFLOW: PAPER_WINDOW, FYERS_WORKFLOW: FYERS_WINDOW, ANGEL_WORKFLOW: ANGEL_WINDOW,
                                                          PREMARKET_WORKFLOW: PREMARKET_WINDOW}.get(wf, WINDOW),
                             mcx_closed if wf in MCX_EVENING_WORKFLOWS else None, PAPER_WINDOW[0] if wf == PAPER_WORKFLOW else None)
        print(f"{wf}: {action}: {why}")
        if action == "start":
            try:
                subprocess.run(["gh", "workflow", "run", wf, "--ref", "main"], check=(wf == WORKFLOW), timeout=120)
                print(f"dispatched {wf}")
            except (subprocess.SubprocessError, OSError):
                if wf == WORKFLOW:
                    raise
                print(f"{wf}: could not be dispatched; the main recorder goes on")
            started = started or wf == WORKFLOW
        if wf == WORKFLOW:
            runs = wf_runs
    for extra, due in ((NEWS_WORKFLOW, lambda r: news_due(now, r, hols)), (FX_WORKFLOW, lambda r: fx_due(now, r))):
        try:                                                                 # news (every tick, around the clock) and the FX bars (each morning): nothing here can hold up or fail the desk
            if extra == FX_WORKFLOW and not (FX_WINDOW[0] <= now.time() < FX_WINDOW[1] and now.weekday() in (1, 2, 3, 4, 5)):
                continue
            go, why = due(_runs(extra))
            print(f"{extra}: {'start' if go else 'wait'}: {why}")
            if go:
                subprocess.run(["gh", "workflow", "run", extra, "--ref", "main"], check=True, timeout=120)
                print(f"dispatched {extra}")
        except Exception as e:                                               # noqa: BLE001 - an extra job must never fail the scheduler, whatever goes wrong
            print(f"{extra}: could not be checked or started ({type(e).__name__}); the desk goes on")
    for wf, windows, days, mx, inputs, since in ML_JOBS:
        try:                                                                 # MarketLens: nothing here can hold up or fail the desk
            go, why = ml_due(now, _runs(wf), windows, days, mx, since, hols)
            print(f"{wf}: {'start' if go else 'wait'}: {why}")
            if go:
                subprocess.run(["gh", "workflow", "run", wf, "--ref", "main", *[x for k, v in inputs.items() for x in ("-f", f"{k}={v}")]],
                               check=True, timeout=120)
                print(f"dispatched {wf}")
        except Exception as e:                                               # noqa: BLE001
            print(f"{wf}: could not be checked or started ({type(e).__name__}); the desk goes on")
    if started:
        return 0
    if argv[:1] == ["--wake"] or WINDOW[0] <= now.time() < WINDOW[1]:
        return 0
    action, why, target = arm(now, runs, _runs("wake.yml"), hols)
    print(f"{action}: {why}")
    if action == "arm":
        subprocess.run(["gh", "workflow", "run", "wake.yml", "--ref", "main", "-f", f"at={target.isoformat()}"], check=True)
        print("dispatched wake.yml")
    return 0


if __name__ == "__main__":
    sys.exit(main())
