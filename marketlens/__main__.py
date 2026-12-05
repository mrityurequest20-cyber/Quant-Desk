"""python -m marketlens fetch --dest DIR | build --warehouse DIR --out DIR [--symbols A,B] | site --data DIR --out DIR"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="marketlens")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download the public warehouse tables")
    f.add_argument("--dest", type=Path, required=True)
    b = sub.add_parser("build", help="build the app's JSON data from a warehouse folder")
    b.add_argument("--warehouse", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--symbols", default="")
    b.add_argument("--news", type=Path, default=None, help="the news corpus folder (and any briefs): builds the News page")
    fn = sub.add_parser("fetch-news", help="download the news corpus and the situation briefs from their releases (read-only)")
    fn.add_argument("--dest", type=Path, required=True)
    r = sub.add_parser("fetch-rules", help="download NSE's ban list and MWPL files for recent sessions")
    r.add_argument("--dest", type=Path, required=True)
    r.add_argument("--days", type=int, default=60, help="calendar weekdays back from today")
    r.add_argument("--strict", action="store_true", help="fail on any file that arrived but did not parse")
    r.add_argument("--show", action="store_true", help="print what was read (the live probe)")
    sub.add_parser("probe-sources", help="check which Tier 3 data sources answer from this machine (read-only)")
    nc = sub.add_parser("news-corpus", help="news P1: collect the historical news corpus (NSE filings, Google News) into a folder")
    nc.add_argument("--dest", type=Path, required=True)
    nc.add_argument("--from", dest="start", default="2019-01-01")
    nc.add_argument("--to", dest="end", default="")
    nc.add_argument("--sources", default="nse,gnews")
    nc.add_argument("--budget-min", type=float, default=320)
    nc.add_argument("--release", default="", help="pull from / push to this GitHub release (news-corpus)")
    nl = sub.add_parser("news-label", help="news P3: the one-time Claude labelling run (estimate, smoke, run, audit)")
    nl.add_argument("--corpus", type=Path, required=True)
    nl.add_argument("--out", type=Path, required=True)
    nl.add_argument("--mode", choices=["estimate", "smoke", "run", "audit", "situations", "briefs"], default="estimate")
    nl.add_argument("--warehouse", type=Path, default=None, help="situations/briefs: the warehouse folder (fetched if empty)")
    nl.add_argument("--cap", type=float, default=0.0, help="dollars this run may spend (run, audit)")
    nl.add_argument("--audit-n", type=int, default=1500)
    nl.add_argument("--release", default="", help="pull the corpus from / push labels to these releases: corpus,labels")
    nt = sub.add_parser("news-teachers", help="news P4b: the free teachers (Groq, NVIDIA, Gemini, Ollama) label stories for the student")
    nt.add_argument("--corpus", type=Path, required=True)
    nt.add_argument("--out", type=Path, required=True)
    nt.add_argument("--mode", choices=["probe", "label", "grade", "trial", "bakeoff"], required=True)
    nt.add_argument("--minutes", type=float, default=300, help="label: the time budget, shared by the teachers that answer")
    nt.add_argument("--release", default="", help="pull the corpus from / push the labels to these releases: corpus,labels")
    ns = sub.add_parser("news-student", help="news P4: the free local model that learns Claude's labels and labels new news")
    ns.add_argument("--corpus", type=Path, required=True)
    ns.add_argument("--out", type=Path, required=True)
    ns.add_argument("--mode", choices=["train", "label"], required=True)
    ns.add_argument("--release", default="", help="pull the corpus from / push the model and labels to these releases: corpus,labels")
    nd = sub.add_parser("news-deep", help="news P4c: the deep student (a fine-tuned transformer); train one candidate, or select the best")
    nd.add_argument("--corpus", type=Path, required=True)
    nd.add_argument("--out", type=Path, required=True)
    nd.add_argument("--mode", choices=["train", "select"], required=True)
    nd.add_argument("--candidate", default="bge-small", help="train: one of " + ", ".join(["bge-small", "e5-small", "minilm-l6"]))
    nd.add_argument("--minutes", type=float, default=270, help="train: the training time budget")
    nd.add_argument("--release", default="", help="pull the corpus from / push the model and report to these releases: corpus,labels")
    nv = sub.add_parser("news-live", help="news P6: label the digest run's headlines and send each event's card to the relay")
    nv.add_argument("--digest", type=Path, default=None, help="the digest run's archive.json (id, ts, title, link, source)")
    nv.add_argument("--intel", type=Path, default=None, help="news_intel.json from the site build")
    nv.add_argument("--out", type=Path, required=True, help="a folder for the student and live_news.json")
    nv.add_argument("--release", default="", help="the release holding the student (news-labels)")
    nv.add_argument("--nse", action="store_true", help="also read today's NSE corporate filings for the universe's stocks")
    nv.add_argument("--send", action="store_true", help="only POST the cards already built in --out (live_news.json) to the relay "
                    "(LIVE_URL, LIVE_INGEST_TOKEN); nothing is labelled and no headline text is parsed in this step")
    sub.add_parser("news-probe", help="news P0: which news sources answer from here, how far back, and whether the Anthropic key works")
    pm = sub.add_parser("premarket", help="the morning snapshot: GIFT NIFTY and the overnight cues, through the nightly model")
    pm.add_argument("--site", type=Path, required=True, help="the published site folder (its data/premarket_model.json is read, data/premarket.json written)")
    kp = sub.add_parser("keep-premarket", help="carry today's pre-market brief (from the published site) into a freshly built site")
    kp.add_argument("--old", type=Path, required=True, help="data/premarket.json as currently published (may be missing)")
    kp.add_argument("--site", type=Path, required=True, help="the newly assembled site folder")
    lg = sub.add_parser("ledger", help="write today's pre-market call or closing readings into the forecast ledger (the lens-ledger release)")
    lg.add_argument("--site", type=Path, required=True, help="the site folder (data/premarket.json for pre, data/live_base.json for close)")
    lg.add_argument("--kind", choices=("pre", "close"), required=True)
    lg.add_argument("--release", default="lens-ledger", help="the release holding the ledger; empty to write only locally")
    lg.add_argument("--work", type=Path, default=None, help="a folder for the month file (default: _ledger next to the site)")
    ls = sub.add_parser("ledger-score", help="score the ledger: priced range, buyer's straddle proxy and up days (read-only)")
    ls.add_argument("--dir", type=Path, required=True, help="a folder of ledger_*.jsonl (download it from the lens-ledger release)")
    ls.add_argument("--sym", default="NIFTY")
    s = sub.add_parser("site", help="assemble the static site: the web app plus a data folder")
    s.add_argument("--data", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.cmd == "news-corpus":
        import datetime as _dt
        from .news import corpus as NC
        store = None
        if a.release:
            from quantdesk.data.warehouse import ReleaseStore
            store = ReleaseStore(a.release, title="MarketLens news corpus",
                                 notes="Historical news for MarketLens (marketlens/news/corpus.py): NSE filings and Google News headlines. Not a software release.")
            store.ensure()
            have = store.assets()
            if have:
                store.pull(a.dest, have)
        c = NC.Corpus(a.dest)
        end = _dt.date.fromisoformat(a.end) if a.end else _dt.date.today() + _dt.timedelta(days=1)
        print(NC.collect(c, _dt.date.fromisoformat(a.start), end, sources=tuple(a.sources.split(",")), budget_s=a.budget_min * 60))
        print(json.dumps(NC.stats(c), indent=1))
        if store:
            store.push(a.dest, c.files())
        return 0
    if a.cmd == "ledger":
        from .ledger import run as ledger_run
        ledger_run(a.site, a.kind, release=a.release or None, work=a.work)
        return 0
    if a.cmd == "ledger-score":
        from . import ledger as LG
        rows = [r for f in sorted(a.dir.glob("ledger_*.jsonl")) for r in LG.read(f)]
        res = LG.score(rows, a.sym)
        print(json.dumps({k: v for k, v in res.items() if k != "rows"}, indent=1))
        for d in res["rows"]:
            print(" ", json.dumps(d))
        return 0
    if a.cmd == "keep-premarket":
        from .premarket import keep
        keep(a.old, a.site)
        return 0
    if a.cmd == "premarket":
        from .premarket import run as premarket_run
        premarket_run(a.site)
        return 0
    if a.cmd == "fetch-news":
        from quantdesk.data.warehouse import ReleaseStore
        a.dest.mkdir(parents=True, exist_ok=True)
        got = []
        for tag, keep in (("news-corpus", lambda n: n.endswith(".parquet")), ("news-labels", lambda n: n.startswith("brief_") or (n.startswith("labels_") and n.endswith(".jsonl")))):
            st = ReleaseStore(tag)
            try:
                names = [n for n in st.assets() if keep(n)]
            except Exception as e:                              # noqa: BLE001 - a release not made yet is no error
                print(f"{tag}: not available ({e!s:.120})")
                continue
            got += st.pull(a.dest, names) if names else []
            print(f"{tag}: {len(names)} files")
        print(f"fetched {len(got)} news files into {a.dest}")
        return 0
    if a.cmd == "news-label":
        return _news_label(a)
    if a.cmd == "news-teachers":
        return _news_teachers(a)
    if a.cmd == "news-student":
        return _news_student(a)
    if a.cmd == "news-deep":
        return _news_deep(a)
    if a.cmd == "news-live":
        return _news_live(a)
    if a.cmd == "news-probe":
        from .news.probe import main as news_probe_main
        return news_probe_main()
    if a.cmd == "probe-sources":
        from .probe import main as probe_main
        return probe_main()
    if a.cmd == "fetch":
        from .engine.data import fetch
        print(f"fetched {fetch(a.dest)} files into {a.dest}")
    elif a.cmd == "build":
        from .engine.build import build
        syms = [x.strip() for x in a.symbols.split(",") if x.strip()] or None
        ov = build(a.warehouse, a.out, syms, news=a.news)
        print(f"built {len(ov['screener'])} instruments, as of {ov['asof']}")
    elif a.cmd == "fetch-rules":
        import datetime as dt
        import pandas as pd
        from .engine import rules as R
        today = dt.date.today()
        # the next session's ban list is published the evening before, under that session's date
        nxt = (pd.Timestamp(today) + pd.offsets.BDay(1)).date()
        days = [d.date() for d in pd.bdate_range(end=nxt, periods=a.days + 1)][::-1]
        rep = R.fetch(a.dest, days, strict=a.strict)
        if a.show:
            ban, mw = R.load(a.dest)
            print("sources:", rep["urls"])
            print("errors:", rep["errors"] or "none")
            if len(ban):
                last = ban.loc[ban["symbol"] == "", "date"].max()
                print(f"ban list for {pd.Timestamp(last).date()}:", sorted(ban.loc[(ban["date"] == last) & (ban["symbol"] != ""), "symbol"]))
            if len(mw):
                last = mw["date"].max()
                m = mw[mw["date"] == last].sort_values("util", ascending=False)
                print(f"MWPL {pd.Timestamp(last).date()}: {len(m)} stocks; fullest:")
                print(m.head(12)[["symbol", "mwpl", "oi", "util", "limit_text"]].to_string(index=False))
        if a.strict and (rep["ban_days"] == 0 or rep["mwpl_days"] == 0):
            print("strict: no ban list or no MWPL file was read")
            return 1
    elif a.cmd == "site":
        web = Path(__file__).parent / "web"
        if a.out.exists():
            shutil.rmtree(a.out)
        shutil.copytree(web, a.out)
        shutil.copytree(a.data, a.out / "data")
        print(f"site in {a.out}")
    return 0




def _news_teachers(a) -> int:
    """probe: which free keys answer, and with which model. label: each teacher that answers labels stories within the
    time budget (the Opus audit stories first), resumable. grade: every teacher against the Opus audit, and the vote."""
    import pandas as pd
    from .news import corpus as NC, label as NL, student as SM, teachers as NT
    if a.mode == "probe":
        print(json.dumps(NT.probe(), indent=1))
        return 0
    a.out.mkdir(parents=True, exist_ok=True)
    store = None
    if a.release:
        from quantdesk.data.warehouse import ReleaseStore
        c_tag, l_tag = (a.release.split(",") + ["news-labels"])[:2]
        cs, store = ReleaseStore(c_tag), ReleaseStore(l_tag)
        cs.pull(a.corpus, [n for n in cs.assets() if n.endswith(".parquet")])
        want = {"labels_haiku.jsonl", "labels_opus.jsonl", "student.joblib", *(f"labels_{p}.jsonl" for p in NT.PROVIDERS)}
        store.pull(a.out, [n for n in store.assets() if n in want])
    if a.mode == "grade":
        _, rep = NT.consensus(a.out)
        (a.out / "teachers_report.json").write_text(json.dumps(rep, indent=1, default=str))
        print(json.dumps(rep, indent=1, default=str))
        if store:
            store.push(a.out, ["teachers_report.json"])
        return 0
    if a.mode == "bakeoff":                                           # which model each key should teach with, measured on the Opus stories
        opus = SM.teacher(a.out / "labels_opus.jsonl")
        haiku = SM.teacher(a.out / "labels_haiku.jsonl") if (a.out / "labels_haiku.jsonl").exists() else pd.DataFrame()
        rep = NT.bakeoff(NL.select(NC.Corpus(a.corpus).read()), opus, a.out / "bakeoff")
        if len(haiku):                                                # the bar: Haiku on the same stories
            ids = [i for i in opus.index if i in set(haiku.index)]
            ha = SM.agreement(haiku.loc[ids], opus)
            rep["haiku_ref"] = {k: round(ha[k], 3) for k in NT.BAKE_KEY if k in ha} | {"score": NT.bake_score(ha)}
        print(json.dumps(rep, indent=1))
        (a.out / "teachers_bakeoff.json").write_text(json.dumps(rep, indent=1))
        if store:
            store.push(a.out, ["teachers_bakeoff.json"])
        return 0
    live = {p: v for p, v in NT.probe().items() if v.get("ok")}
    print("teachers answering:", {p: v["model"] for p, v in live.items()} or "none")
    if not live:
        return 1
    if a.mode == "trial":                                             # one real request each: what a labelling run meets
        st = NT.order(NL.select(NC.Corpus(a.corpus).read()), SM.teacher(a.out / "labels_opus.jsonl"))
        print(json.dumps(NT.trial(st, live), indent=1, default=str))
        return 0
    student = None
    if (a.out / "student.joblib").exists():                         # the student's weak spots first
        try:
            student = SM.Student.load(a.out / "student.joblib")
        except Exception as e:                                        # noqa: BLE001
            print(f"student not loaded ({type(e).__name__}): shuffled order")
    stories = NT.order(NL.select(NC.Corpus(a.corpus).read()), SM.teacher(a.out / "labels_opus.jsonl"), student=student)
    per = a.minutes * 60 / len(live)
    import concurrent.futures as cf
    with cf.ThreadPoolExecutor(max_workers=len(live)) as ex:          # the providers' rate limits are separate: they label side by side
        import threading
        lock = threading.Lock()
        def push(path):
            if store and path.exists():
                with lock:                                            # one upload at a time
                    try:
                        store.push(a.out, [path.name])
                    except Exception as e:                            # noqa: BLE001 - the next save tries again
                        print(f"push of {path.name} failed ({type(e).__name__})")
        futs = {ex.submit(NT.label_with, p, v["model"], stories, a.out, a.minutes * 60, on_save=push,
                          alternates=v.get("alternates")): p for p, v in live.items()}
        for f in cf.as_completed(futs):
            try:
                print(json.dumps(f.result()))
            except Exception as e:                                    # noqa: BLE001
                print(f"{futs[f]}: failed {type(e).__name__}")
    del per
    if store:
        store.push(a.out, [f"labels_{p}.jsonl" for p in live if (a.out / f"labels_{p}.jsonl").exists()])
    return 0


def _news_student(a) -> int:
    """train: fit the student on Haiku's labels, grade it against the Opus audit, save the model and its report.
    label: label every story neither Claude nor the student has labelled yet (free, no API), appended to labels_student.jsonl."""
    from .news import corpus as NC, label as NL, student as SM
    a.out.mkdir(parents=True, exist_ok=True)
    store = None
    if a.release:
        from quantdesk.data.warehouse import ReleaseStore
        c_tag, l_tag = (a.release.split(",") + ["news-labels"])[:2]
        cs, store = ReleaseStore(c_tag), ReleaseStore(l_tag)
        cs.pull(a.corpus, [n for n in cs.assets() if n.endswith(".parquet")])
        want = ["labels_haiku.jsonl", "labels_opus.jsonl", "labels_student.jsonl", "student.joblib", "student_report.json",
                "student_deep.tar.gz", "deep_report.json",
                "labels_groq.jsonl", "labels_nvidia.jsonl", "labels_gemini.jsonl", "labels_ollama.jsonl"]
        store.pull(a.out, [n for n in store.assets() if n in want])
    stories = NL.select(NC.Corpus(a.corpus).read())
    haiku, opus = SM.teacher(a.out / "labels_haiku.jsonl"), SM.teacher(a.out / "labels_opus.jsonl")
    if a.mode == "train" and any((a.out / f"labels_{p}.jsonl").exists() for p in ("groq", "nvidia", "gemini", "ollama")):
        from .news import teachers as NT
        voted, trep = NT.consensus(a.out)                             # every teacher, weighted by its grade against Opus
        if len(voted):
            print(f"training on the teachers' vote: {len(voted)} stories, {int((voted['teachers'] > 1).sum())} with two or more teachers")
            haiku = voted
    if a.mode == "train":
        if len(haiku) < 1000:
            print(f"only {len(haiku)} teacher labels: nothing to learn from yet")
            return 1
        m, rep = SM.train_and_grade(stories, haiku, opus if len(opus) else None)
        m.save(a.out / "student.joblib")
        (a.out / "student_report.json").write_text(json.dumps(rep, indent=1))
        print(json.dumps(rep, indent=1))
        files = ["student.joblib", "student_report.json"]
    else:
        if not (a.out / "student.joblib").exists():
            print("no trained student yet")
            return 1
        rep = json.loads((a.out / "student_report.json").read_text()) if (a.out / "student_report.json").exists() else {}
        if not rep.get("gate", {}).get("ship", False):
            print("the student has not passed its grade against the Opus audit: not labelling (see student_report.json)")
            return 1
        done = set(haiku.index) | set(SM.teacher(a.out / "labels_student.jsonl").index)
        new = stories[~stories["id"].isin(done)]
        model = _deep_if_shipped(a.out) or SM.Student.load(a.out / "student.joblib")
        print(f"labelling with the {'deep' if not isinstance(model, SM.Student) else 'linear'} student")
        labs = model.predict(new)
        with (a.out / "labels_student.jsonl").open("a") as f:
            for lab in labs:
                f.write(json.dumps(lab, ensure_ascii=False) + "\n")
        print(f"{len(new)} new stories labelled by the student")
        files = ["labels_student.jsonl"]
    if store:
        store.push(a.out, files)
    return 0


def _news_live(a) -> int:
    """The live labeller (news/live.py): the student (deep if it has passed its gate, else linear if it has) labels
    the digest run's headlines; each event gets its card from the nightly intelligence; the cards go to the relay."""
    import os
    from .news import live as NV, student as SM
    a.out.mkdir(parents=True, exist_ok=True)
    if a.send:
        url, token = (os.environ.get("LIVE_URL") or "").strip(), (os.environ.get("LIVE_INGEST_TOKEN") or "").strip()
        f = a.out / "live_news.json"
        if not (url and token) or not f.exists():
            print("news-live --send needs LIVE_URL, LIVE_INGEST_TOKEN and the cards (live_news.json) built by an earlier step")
            return 1
        try:
            out = json.loads(f.read_text())
            if not (isinstance(out, dict) and out.get("v") == 1 and isinstance(out.get("cards"), list) and len(out["cards"]) <= NV.MAX_CARDS):
                raise ValueError("not the cards file")
            ans = NV.push(out, url, token)
        except (RuntimeError, ValueError) as e:
            print(f"news-live: {e}")
            return 1
        print(f"news-live: sent to the relay ({ans.get('n', '?')} cards held)")
        return 0
    if a.digest is None:
        print("news-live needs --digest (or --send)")
        return 1
    if a.release:
        from quantdesk.data.warehouse import ReleaseStore
        store = ReleaseStore(a.release)
        have = set(store.assets())
        store.pull(a.out, [n for n in ("student_deep.tar.gz", "deep_report.json", "student.joblib", "student_report.json") if n in have])
        try:                                                          # the chosen deep model's own report: its audit coverage
            chosen = json.loads((a.out / "deep_report.json").read_text()).get("chosen")
            if chosen and f"deep_{chosen}_report.json" in have:
                store.pull(a.out, [f"deep_{chosen}_report.json"])
        except (OSError, ValueError):
            pass
    stories = NV.stories_from_digest(a.digest)
    if a.nse:                                                         # the exchange's own filings, with exact times
        import datetime as _dt
        import pandas as pd
        from quantdesk.data import nse as N
        kinds = NV.kinds_of_universe()
        f = NV.stories_from_nse(N.NSE(), _dt.datetime.now(_dt.timezone.utc), {s for s, k in kinds.items() if k == "stock"})
        print(f"news-live: {len(f)} NSE filings for the universe's stocks")
        if len(f):
            stories = pd.concat([stories, f[stories.columns]], ignore_index=True).drop_duplicates("id")
    intel = json.loads(a.intel.read_text()) if a.intel and a.intel.exists() else {}
    if not len(stories):
        print("news-live: the digest has no headlines")
        return 0
    model = _deep_if_shipped(a.out)
    who = "deep"
    if model is None:
        rep = json.loads((a.out / "student_report.json").read_text()) if (a.out / "student_report.json").exists() else {}
        if not (a.out / "student.joblib").exists() or not rep.get("gate", {}).get("ship"):
            print("news-live: no student has passed its gate: nothing to label with")
            return 1
        model, who = SM.Student.load(a.out / "student.joblib"), "linear"
    labels = model.predict(stories)
    out = NV.cards(labels, stories, intel, NV.kinds_of_universe())
    out["student"] = who
    if who == "deep":
        out["audit"] = _deep_audit(a.out)
    (a.out / "live_news.json").write_text(json.dumps(out, ensure_ascii=False, default=str))
    print(f"news-live: {len(stories)} headlines labelled by the {who} student; {len(out['cards'])} event cards")
    return 0


def _deep_audit(folder: Path) -> dict | None:
    """How far to trust the deep student's labels, from its own report: of the audit stories, the share it marks very sure
    and how often its event type then agrees with Claude Opus (the audit labeller: agreement with a model, not with
    people), and its calibration by stated confidence. None when the report does not carry them."""
    try:
        chosen = json.loads((folder / "deep_report.json").read_text()).get("chosen")
        rep = json.loads((folder / f"deep_{chosen}_report.json").read_text()) if chosen else {}
    except (OSError, ValueError):
        return None
    cov, cal = rep.get("coverage_95") or {}, rep.get("calibration_check") or []
    if not cov and not cal:
        return None
    top = next((b for b in cal if str(b.get("band", "")).startswith("0.9")), None)     # its most confident labels (90%+)
    tot = sum(int(b.get("n") or 0) for b in cal)
    return {"very_sure_share": cov.get("share"), "very_sure_agree": cov.get("event_type"), "n": cov.get("n"),
            "top_share": round(top["n"] / tot, 3) if top and tot else None, "top_agree": top.get("actual") if top else None,
            "bands": [{k: b.get(k) for k in ("band", "n", "stated", "actual")} for b in cal][:6], "against": "Claude Opus"}


def _deep_if_shipped(folder: Path):
    """The deep student, if it passed its gate (deep_report.json) and torch is installed here; else None."""
    rep_p, tar = folder / "deep_report.json", folder / "student_deep.tar.gz"
    if not (rep_p.exists() and tar.exists()) or not json.loads(rep_p.read_text()).get("ship"):
        return None
    try:
        import tarfile
        from .news import deep as ND
        d = folder / "student_deep"
        if not d.exists():
            with tarfile.open(tar) as t:
                t.extractall(d, filter="data")
        return ND.DeepStudent.load(d)
    except Exception as e:                                            # noqa: BLE001 - the linear student labels instead
        print(f"deep student not loaded ({type(e).__name__}: {str(e)[:120]}): the linear student labels")
        return None


def _news_deep(a) -> int:
    """train: fine-tune one candidate encoder on the teachers' labels (the vote when the free teachers have labelled,
    else Haiku), grade it on held-out stories and the Opus audit beside Haiku and the linear student, and push the model
    and its report as deep_<candidate>.*. select: of the candidates trained, the best on the held-out stories becomes
    student_deep.tar.gz if it passes the gate; deep_report.json says what was chosen and why."""
    import tarfile
    from .news import corpus as NC, deep as ND, label as NL, student as SM, teachers as NT
    a.out.mkdir(parents=True, exist_ok=True)
    store = None
    if a.release:
        from quantdesk.data.warehouse import ReleaseStore
        c_tag, l_tag = (a.release.split(",") + ["news-labels"])[:2]
        cs, store = ReleaseStore(c_tag), ReleaseStore(l_tag)
        if a.mode == "train":
            cs.pull(a.corpus, [n for n in cs.assets() if n.endswith(".parquet")])
        names = store.assets()
        want = {"labels_haiku.jsonl", "labels_opus.jsonl", "student.joblib", *(f"labels_{p}.jsonl" for p in NT.PROVIDERS)}
        if a.mode == "select":
            want = {n for n in names if n.startswith("deep_") and n.endswith(".json")} | {"student_report.json"}
        store.pull(a.out, [n for n in names if n in want])
    if a.mode == "select":
        prev_p = a.out / "deep_report.json"                           # the champion now labelling, if there is one
        prev = json.loads(prev_p.read_text()) if prev_p.exists() else None
        reps = {}
        clean = json.loads((a.out / "student_report.json").read_text()).get("student_vs_opus") if (a.out / "student_report.json").exists() else None
        for f in sorted(a.out.glob("deep_*_report.json")):
            r = json.loads(f.read_text())
            if not r.get("linear_fair") and "deep_vs_opus" in r:        # an older report compared with the deployed linear
                if clean:                                                # student, which had seen the audit stories: use its
                    r["linear_vs_opus"] = clean                          # clean grade instead (fitted without them)
                else:
                    r.pop("linear_vs_opus", None)
                r["linear_note"] = "linear baseline: the linear student's clean audit grade (student_report.json)"
                r["gate"] = ND.gate(r)
            reps[f.name[len("deep_"):-len("_report.json")]] = r
        if not reps:
            print("no deep candidate has reported yet")
            return 1
        score = {k: ND.mean_key(r.get("test_vs_teacher", {})) for k, r in reps.items()}
        best = max(score, key=score.get)                              # chosen on held-out stories, judged on the Opus audit
        passed = [k for k in score if reps[k].get("gate", {}).get("ship")]
        why = "best on the held-out stories"
        if not reps[best].get("gate", {}).get("ship") and passed:     # the best did not pass: the best of those that did
            best, why = max(passed, key=score.get), "best on the held-out stories of those that passed the gate"
        g = reps[best].get("gate", {})
        out = {"chosen": best, "why": why, "base": reps[best].get("base"), "trained": reps[best].get("trained"), "ship": bool(g.get("ship")), "gate": g,
               "coverage_95": reps[best].get("coverage_95"),
               "candidates": {k: {"test_key_mean": round(v, 4), "opus_key_mean": reps[k].get("gate", {}).get("deep_key_mean"),
                                  "coverage_95": reps[k].get("coverage_95"),
                                  "ship": reps[k].get("gate", {}).get("ship"), "trained": reps[k].get("trained")} for k, v in score.items()}}
        champ = prev if prev and prev.get("ship") else None
        same = bool(champ) and champ.get("base") == out["base"] and champ.get("trained") == out["trained"]
        if champ and not same:                                        # a challenger must beat the champion on the same audit
            c_s, n_s = champ.get("gate", {}).get("deep_key_mean", 0.0), g.get("deep_key_mean", 0.0)
            challenge = {"challenger": best, "challenger_key_mean": n_s, "champion": champ.get("chosen"), "champion_key_mean": c_s,
                         "margin": ND.CHAMPION_MARGIN}
            if not (out["ship"] and n_s >= c_s + ND.CHAMPION_MARGIN):
                challenge["result"] = "the champion stays"
                out = {**champ, "last_challenge": challenge}
                print(json.dumps(out, indent=1))
                prev_p.write_text(json.dumps(out, indent=1))
                if store:
                    store.push(a.out, ["deep_report.json"])
                return 0
            out["last_challenge"] = {**challenge, "result": "the challenger replaces the champion"}
        cv = out.get("coverage_95") or {}
        if cv.get("share") is not None:                                  # the one line to read each week
            print(f"95% line: very sure on {cv['share']:.0%} of the audit stories, right {cv['event_type']:.1%} of the time there")
        print(json.dumps(out, indent=1))
        (a.out / "deep_report.json").write_text(json.dumps(out, indent=1))
        files = ["deep_report.json"]
        if out["ship"] and not same and store:
            store.pull(a.out, [f"deep_{best}.tar.gz"])
            import shutil
            shutil.copy(a.out / f"deep_{best}.tar.gz", a.out / "student_deep.tar.gz")
            files.append("student_deep.tar.gz")
        if store:
            store.push(a.out, files)
        return 0
    stories = NL.select(NC.Corpus(a.corpus).read())
    haiku, opus = SM.teacher(a.out / "labels_haiku.jsonl"), SM.teacher(a.out / "labels_opus.jsonl")
    labels = haiku
    if any((a.out / f"labels_{p}.jsonl").exists() for p in ("groq", "nvidia", "gemini", "ollama")):
        from .news import teachers as NT
        voted, _ = NT.consensus(a.out)
        if len(voted) >= len(haiku) * 0.9:
            print(f"training on the teachers' vote: {len(voted)} stories")
            labels = voted
    # the linear student to beat, refitted on exactly the deep student's training stories: the deployed one was fitted on
    # every label, the held-out and audit stories included, so it has seen the exam
    linear = {"chars": True}
    base = ND.CANDIDATES.get(a.candidate, a.candidate)
    print(f"candidate {a.candidate} ({base}): {len(labels)} labelled stories, {a.minutes:.0f} minutes of training")
    m, rep = ND.train_and_grade(stories, labels, opus if len(opus) else None, base=base, budget_s=a.minutes * 60,
                                linear=linear, haiku=haiku)
    name = f"deep_{a.candidate}"
    m.save(a.out / name)
    with tarfile.open(a.out / f"{name}.tar.gz", "w:gz") as t:
        t.add(a.out / name, arcname=".")
    (a.out / f"{name}_report.json").write_text(json.dumps(rep, indent=1, default=str))
    print(json.dumps(rep, indent=1, default=str))
    if store:
        store.push(a.out, [f"{name}.tar.gz", f"{name}_report.json"])
    return 0


def _news_label(a) -> int:
    import anthropic
    import pandas as pd
    from .news import corpus as NC, label as NL
    stores = {}
    if a.release:
        from quantdesk.data.warehouse import ReleaseStore
        c_tag, l_tag = (a.release.split(",") + ["news-labels"])[:2]
        stores["c"] = ReleaseStore(c_tag)
        stores["l"] = ReleaseStore(l_tag, title="MarketLens news labels",
                                   notes="The one-time Claude labels of the news corpus (marketlens/news/label.py). Not a software release.")
        stores["l"].ensure()
        stores["c"].pull(a.corpus, [n for n in stores["c"].assets() if n.endswith(".parquet")])
        have = stores["l"].assets()
        if have:
            stores["l"].pull(a.out, have)
    df = NC.Corpus(a.corpus).read()
    stories = NL.select(df)
    print(f"{len(df)} rows in the corpus, {len(stories)} stories to label")
    if a.mode in ("situations", "briefs"):
        from .engine.data import Warehouse, fetch
        from .news import brief as NB, situations as NS
        wh_dir = a.warehouse or (a.out / "_warehouse")
        if not any(Path(wh_dir).glob("*.parquet")):
            fetch(Path(wh_dir), tables=("global_daily", "cm_bhav", "nse_index_close"))
        an = NS.analyse(df, *NS.inputs(Warehouse(Path(wh_dir))))
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "situations.json").write_text(json.dumps(an, default=str))
        for sid, sit in an.items():
            print(f"{sid}: {sit['stories']} stories, {len(sit['episodes'])} episodes")
        files = ["situations.json"]
        if a.mode == "briefs":
            reqs = NB.requests_for(an, NS.recent(df))
            st = NB.write(anthropic.Anthropic(), reqs, a.out, NL.total_spent(a.out, but="state_briefs.json"), a.cap or NL.TOTAL_BUDGET)
            print(json.dumps(st))
            files += [p.name for p in a.out.glob("brief_*.json")] + ["state_briefs.json"]
        if "l" in stores:
            stores["l"].push(a.out, [f for f in files if (a.out / f).exists()])
        return 0
    client = anthropic.Anthropic()
    if a.mode == "smoke":
        print(json.dumps(NL.smoke(client, stories.sample(min(6, len(stories)), random_state=1)), indent=1, default=str))
        return 0
    model = NL.OPUS if a.mode == "audit" else NL.HAIKU
    if a.mode == "audit":
        stories = NL.audit_sample(stories, a.audit_n)
    reqs = NL.requests_for(stories, model)
    est = NL.estimate(client, reqs, model)
    print("estimate:", json.dumps(est))
    if a.mode == "estimate":
        return 0
    if a.cap <= 0:
        print("no --cap given: nothing sent")
        return 1
    run = NL.Run(a.out, model)
    other = NL.total_spent(a.out, but=run.state_path.name)
    cap = min(a.cap, NL.TOTAL_BUDGET - other)                 # the owner's $13 covers labels, audit and briefs together
    print(f"cap for this run ${cap:.2f} (the rest of the job has spent ${other:.4f} of ${NL.TOTAL_BUDGET:.2f})")
    push = (lambda: stores["l"].push(a.out, run.files())) if "l" in stores else (lambda: None)
    try:                                  # labels and spend are pushed after every tranche; the job has 360 minutes, the run stops starting tranches at 320
        print(json.dumps(NL.label(client, reqs, run, cap, budget_s=320 * 60, on_save=push), indent=1))
    finally:
        push()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
