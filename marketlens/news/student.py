"""News phase P4: the student. A small local model that learns the teacher's labels (label.py: Claude Haiku on every story,
Claude Opus on an audit sample) and then labels all new news by itself, free, with no API: the one-time $13 teaches it,
and from then on it runs every day in a GitHub Action on CPU.

What it learns: every field the teacher writes, in the same shape, so nothing downstream can tell a student label from a
teacher label except by its `by` field:
  * relevant, market_report, scheduled                       (yes/no)
  * event_type (42), surprise (5), novelty (3), importance (4) (one of a list)
  * channels: [{channel, direction}]                          (any number of the 27 channels, each up or down)
  * targets:  [{symbol, role, view}]                          (any of the universe's instruments, each with its view)

How: TF-IDF of the words and word pairs of the headline and the filing summary, plus tokens for the story's source, kind
and the instrument its search was for; then one linear classifier per field (logistic loss, SGD), one-vs-rest for the
lists. Small, fast and inspectable: it trains on 200k stories in minutes and labels a day's news in a second.

How it is judged (grade()): against the Opus audit labels, side by side with Haiku's own agreement with Opus on the same
stories. The student only replaces the teacher if it comes close; otherwise the gap is reported, never hidden. And on a
time split of the teacher's labels (the newest 15% held out), so it is graded on news it never saw.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

SINGLE = ["relevant", "market_report", "scheduled", "event_type", "surprise", "novelty", "importance"]
MIN_POS = 20                  # a channel or symbol seen fewer times than this in the teacher's labels is never predicted
HOLDOUT = 0.15


def text_of(stories: pd.DataFrame) -> list[str]:
    s = stories.fillna("")
    return (s["title"].astype(str) + " . " + s["summary"].astype(str).str.slice(0, 600) + " __kind_" + s["kind"].astype(str)
            + " __src_" + s["source"].astype(str) + " __sym_" + s["symbol"].astype(str).str.replace(r"[^A-Za-z0-9]", "_", regex=True)).tolist()


def teacher(path: Path) -> pd.DataFrame:
    """A teacher's labels.jsonl as a frame, one row per story (the last label wins if a story was labelled twice)."""
    rows = []
    p = Path(path)
    if p.exists():
        for line in p.read_text().splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    df = pd.DataFrame(rows)
    return df.drop_duplicates("id", keep="last").set_index("id") if len(df) else df


def _chan(lab) -> list[str]:
    return sorted({f"{c['channel']}:{c['direction']}" for c in (lab or []) if isinstance(c, dict) and c.get("channel") and c.get("direction")})


def _tgts(lab) -> list[str]:
    return sorted({t["symbol"] for t in (lab or []) if isinstance(t, dict) and t.get("symbol")})


ALPHA = 2e-6


def _clf(alpha=None):
    from sklearn.linear_model import SGDClassifier
    return SGDClassifier(loss="log_loss", alpha=alpha or ALPHA, max_iter=25, tol=1e-4, random_state=0)


EMBED_MODEL = "minishlab/potion-base-8M"        # a small static embedding model (model2vec): meaning, not just words; runs on CPU


class Features:
    """The text as numbers: word and word-pair TF-IDF; optionally character n-grams within words (they read a name, a
    misspelling or a new compound the word vocabulary has never seen); optionally a sentence embedding (it reads meaning:
    "RBI holds the repo rate" and "central bank keeps its policy rate unchanged" land close together)."""
    def __init__(self, chars: bool = False, embed: bool = False, max_words: int = 60000, max_chars: int = 80000):
        self.chars, self.embed, self.max_words, self.max_chars = chars, embed, max_words, max_chars
        self._em = None

    def _embed(self, texts):
        from scipy.sparse import csr_matrix
        if self._em is None:
            from model2vec import StaticModel
            self._em = StaticModel.from_pretrained(EMBED_MODEL)
        E = self._em.encode([t.split(" __kind_")[0] for t in texts]).astype(np.float32)
        E /= np.linalg.norm(E, axis=1, keepdims=True) + 1e-9
        return csr_matrix(E)

    def __getstate__(self):                          # the embedding model is loaded again when needed, not pickled
        d = dict(self.__dict__)
        d["_em"] = None
        return d

    def fit_transform(self, texts):
        from sklearn.feature_extraction.text import TfidfVectorizer
        self.w = TfidfVectorizer(ngram_range=(1, 2), min_df=3, max_features=self.max_words, sublinear_tf=True, dtype=np.float32,
                                 token_pattern=r"(?u)\b\w[\w&'-]*\b")
        from scipy.sparse import hstack
        parts = [self.w.fit_transform(texts)]
        if self.chars:
            self.c = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=5, max_features=self.max_chars, sublinear_tf=True, dtype=np.float32)
            parts.append(self.c.fit_transform(texts))
        if self.embed:
            parts.append(self._embed(texts))
        return parts[0] if len(parts) == 1 else hstack(parts).tocsr()

    def transform(self, texts):
        from scipy.sparse import hstack
        parts = [self.w.transform(texts)]
        if self.chars:
            parts.append(self.c.transform(texts))
        if getattr(self, "embed", False):
            parts.append(self._embed(texts))
        return parts[0] if len(parts) == 1 else hstack(parts).tocsr()


class Constant:
    """A field the teacher only ever gave one value: predict it (a linear model cannot be fitted to one class)."""
    def __init__(self, v):
        self.v = v

    def predict(self, X):
        return np.array([self.v] * X.shape[0], dtype=object)


class Student:
    def __init__(self, chars: bool = False, alpha: float | None = None, embed: bool = False):
        self.vec, self.heads, self.multi, self.view = None, {}, {}, None
        self.chars, self.alpha, self.embed = chars, alpha, embed

    # ---- training ----
    def fit(self, stories: pd.DataFrame, labels: pd.DataFrame) -> "Student":
        from sklearn.multiclass import OneVsRestClassifier
        from sklearn.preprocessing import MultiLabelBinarizer
        ids = [i for i in stories["id"] if i in labels.index]
        st = stories.set_index("id").loc[ids].reset_index()
        lab = labels.loc[ids]
        self.vec = Features(chars=getattr(self, "chars", False), embed=getattr(self, "embed", False))
        X = self.vec.fit_transform(text_of(st))
        for f in SINGLE:
            y = lab[f].astype(str).to_numpy()
            self.heads[f] = Constant(y[0]) if len(set(y)) < 2 else _clf(self.alpha).fit(X, y)
        for f, get in (("channels", _chan), ("targets", _tgts)):
            ys = [get(v) for v in lab[f]]
            counts = pd.Series([x for y in ys for x in y]).value_counts()
            keep = sorted(counts[counts >= MIN_POS].index)
            if not keep:
                self.multi[f] = (None, [])
                continue
            mlb = MultiLabelBinarizer(classes=keep)
            Y = mlb.fit_transform([[x for x in y if x in set(keep)] for y in ys])
            ok = Y.sum(axis=0) > 0
            self.multi[f] = (OneVsRestClassifier(_clf(self.alpha)).fit(X, Y[:, ok]), [k for k, o in zip(keep, ok) if o])
        # the view of each target: the text, plus which instrument it is about
        rows, yv = [], []
        for (_, s), tg in zip(st.iterrows(), lab["targets"]):
            for t in tg or []:
                if isinstance(t, dict) and t.get("symbol") and t.get("view"):
                    rows.append(s.to_dict() | {"symbol": t["symbol"]}); yv.append(t["view"])
        if rows and len(set(yv)) > 1:
            Xv = self.vec.transform(text_of(pd.DataFrame(rows)))
            self.view = _clf(self.alpha).fit(Xv, yv)
        self._shrink()
        return self

    def _shrink(self):
        """Coefficients to float32: half the file, the same predictions to the last useful digit."""
        def f32(m):
            for est in getattr(m, "estimators_", [m]):
                if hasattr(est, "coef_"):
                    est.coef_ = est.coef_.astype(np.float32)
                    est.intercept_ = est.intercept_.astype(np.float32)
        for h in self.heads.values():
            f32(h)
        for m, _ in self.multi.values():
            if m is not None:
                f32(m)
        if self.view is not None:
            f32(self.view)

    # ---- labelling ----
    def predict(self, stories: pd.DataFrame, threshold: float = 0.5) -> list[dict]:
        if not len(stories):
            return []
        X = self.vec.transform(text_of(stories))
        out = [{"id": i, "by": "student"} for i in stories["id"]]
        for f, h in self.heads.items():
            ys = h.predict(X)
            for o, y in zip(out, ys):
                o[f] = (y == "True") if f in ("relevant", "market_report", "scheduled") else str(y)
            if f == "event_type" and hasattr(h, "predict_proba"):           # how sure it is of the kind of story: the
                for o, p in zip(out, h.predict_proba(X).max(axis=1)):       # event library can keep only the sure ones
                    o["conf"] = round(float(p), 3)
        for f, (m, names) in self.multi.items():
            if m is None:
                for o in out:
                    o[f] = []
                continue
            P = m.predict_proba(X)
            if P.shape[1] == len(names) + 1 and len(names) == 1:        # a single label is fitted as binary: keep its "yes" column
                P = P[:, 1:]
            for o, p in zip(out, P):
                hits = [names[j] for j in np.flatnonzero(p >= threshold)]
                if f == "channels":
                    best = {}
                    for h in hits:                                   # one direction per channel: the likelier one
                        c, d = h.split(":")
                        pj = p[names.index(h)]
                        if c not in best or pj > best[c][1]:
                            best[c] = (d, pj)
                    o[f] = [{"channel": c, "direction": d} for c, (d, _) in sorted(best.items())]
                else:
                    order = sorted(hits, key=lambda h: -p[names.index(h)])
                    o[f] = [{"symbol": s, "role": "primary" if k == 0 else "secondary", "view": "unclear"} for k, s in enumerate(order)]
        if self.view is not None:
            pairs = [(k, t) for k, o in enumerate(out) for t in o.get("targets", [])]
            if pairs:
                rows = [stories.iloc[k].to_dict() | {"symbol": t["symbol"]} for k, t in pairs]
                for (k, t), v in zip(pairs, self.view.predict(self.vec.transform(text_of(pd.DataFrame(rows))))):
                    t["view"] = str(v)
        return out

    def save(self, path: Path):
        import joblib
        joblib.dump(self, path, compress=3)

    @staticmethod
    def load(path: Path) -> "Student":
        import joblib
        return joblib.load(path)


# ---- grading ----
def agreement(pred: pd.DataFrame, ref: pd.DataFrame) -> dict:
    """How often two labellers agree on the stories both labelled: exact agreement on the single fields, F1 on the lists
    (channels with their direction, targets by symbol), and the view on the targets both named."""
    ids = sorted(set(pred.index) & set(ref.index))
    out = {"n": len(ids)}
    if not ids:
        return out
    p, r = pred.loc[ids], ref.loc[ids]
    for f in SINGLE:
        if f in p and f in r:
            out[f] = float((p[f].astype(str).to_numpy() == r[f].astype(str).to_numpy()).mean())
    for f, get in (("channels", _chan), ("targets", _tgts)):
        if f in p and f in r:
            tp = fp = fn = 0
            for a, b in zip(p[f], r[f]):
                A, B = set(get(a)), set(get(b))
                tp += len(A & B); fp += len(A - B); fn += len(B - A)
            out[f + "_f1"] = float(2 * tp / (2 * tp + fp + fn)) if tp + fp + fn else 1.0
    same = tot = 0
    for a, b in zip(p.get("targets", []), r.get("targets", [])):
        va = {t["symbol"]: t.get("view") for t in (a or []) if isinstance(t, dict)}
        for t in b or []:
            if isinstance(t, dict) and t.get("symbol") in va:
                tot += 1; same += va[t["symbol"]] == t.get("view")
    if tot:
        out["view"] = same / tot
    return out


KEY = ["relevant", "event_type", "importance", "channels_f1", "targets_f1"]
CONF_LEVELS = (0.5, 0.7, 0.85)
SURE = 0.6                                       # the confidence the event library asks of a student label: at 0.6 it matched
                                                 # Haiku against Opus on event type (84.8% vs 85.1%, 68% of stories, 2019-24)


def grade(student_vs_opus: dict, haiku_vs_opus: dict, slack: float = 0.05) -> dict:
    """The gate: on each key field the student must agree with Opus within `slack` of how well Haiku agrees with Opus."""
    rows, ok = [], True
    for f in KEY:
        s, h = student_vs_opus.get(f), haiku_vs_opus.get(f)
        if s is None or h is None:
            continue
        passed = s >= h - slack
        ok &= passed
        rows.append({"field": f, "student": round(s, 4), "haiku": round(h, 4), "pass": bool(passed)})
    return {"ship": bool(ok and rows), "slack": slack, "fields": rows, "n_audit": student_vs_opus.get("n", 0)}


def train_and_grade(stories: pd.DataFrame, haiku: pd.DataFrame, opus: pd.DataFrame | None) -> tuple[Student, dict]:
    """Fit on the older 85% of the teacher's labels and grade on the newest 15% and on the Opus audit; then refit on
    everything for the model that ships. Stories Opus audited are kept out of the first fit, so the audit grade is clean."""
    st = stories[stories["id"].isin(haiku.index)].copy()
    st["ts"] = pd.to_datetime(st["ts"], utc=True, errors="coerce")
    st = st.sort_values("ts")
    audit_ids = set(opus.index) if opus is not None and len(opus) else set()
    cut = int(len(st) * (1 - HOLDOUT))
    train, hold = st.iloc[:cut], st.iloc[cut:]
    fit_on = train[~train["id"].isin(audit_ids)]
    tried, best = {}, None
    for name, kw in candidates():
        try:
            cand = Student(**kw).fit(fit_on, haiku)
        except Exception as e:                                    # noqa: BLE001 - a candidate that cannot be built (no embedding model here) is skipped
            tried[name] = {"skipped": f"{type(e).__name__}: {str(e)[:120]}"}
            continue
        h = agreement(pd.DataFrame(cand.predict(hold)).set_index("id"), haiku) if len(hold) else {}
        score = float(np.mean([h.get(k, 0.0) for k in KEY]))
        tried[name] = {"holdout_score": round(score, 4)}
        if best is None or score > best[0]:
            best = (score, name, kw, cand, h)
    _, chosen, kw, m, hold_agr = best
    pred = lambda df: pd.DataFrame(m.predict(df)).set_index("id") if len(df) else pd.DataFrame()
    rep = {"stories": len(st), "train": int(len(fit_on)), "holdout": len(hold), "candidates": tried, "chosen": chosen,
           "holdout_vs_haiku": hold_agr}
    if audit_ids:
        aud = stories[stories["id"].isin(audit_ids)]
        pa = pred(aud)
        rep["student_vs_opus"] = agreement(pa, opus)
        if "conf" in pa:                                              # the student's accuracy where it is sure, and how often it is
            rep["confident"] = {str(c): {"share": round(float((pa["conf"] >= c).mean()), 3), **agreement(pa[pa["conf"] >= c], opus)}
                                for c in CONF_LEVELS}
        rep["haiku_vs_opus"] = agreement(haiku, opus)
        rep["gate"] = grade(rep["student_vs_opus"], rep["haiku_vs_opus"])
    final = Student(**kw).fit(st, haiku)
    return final, rep


def candidates():
    """The students tried at each training: chosen on the newest held-out stories (by the teachers' labels), then the
    chosen one must still pass the Opus gate."""
    return [("words", {}), ("words+chars", {"chars": True}), ("words+chars+meaning", {"chars": True, "embed": True})]
