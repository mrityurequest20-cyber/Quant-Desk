"""News P4c: the deep student. A small pretrained transformer, fine-tuned on the teachers' labels, that reads a headline the
way a person does (word order, negation, "despite", "beats estimates but cuts guidance") where the linear student
(student.py) only counts which words appear. Same job, same output: every field the teacher writes, in the same shape,
so nothing downstream can tell its labels from the linear student's except by quality.

The model: one encoder (BAAI/bge-small-en-v1.5 by default, 33M parameters, CPU-trainable), mean-pooled, and a head per
field on top of the one shared reading of the story:
  relevant, market_report, scheduled, event_type, surprise, novelty, importance     one of a list (softmax)
  targets                                                                           any of the universe (sigmoid each)
  view                                                                              up / down / unclear, per instrument
  channels                                                                          any channel:direction (sigmoid each)
The fields teach each other through the shared encoder (knowing a story is results helps with scheduled and surprise).
What the encoder reads: the headline, the start of the filing's summary, the story's kind, source and search instrument,
and the instruments the alias table finds in it (aliases.py): a hint it learns to weigh, not a rule.

Honest by construction:
  * trained on the older stories; the newest 15% are held out (half to calibrate, half to grade) and the Opus audit
    stories are never trained on, so every reported number is on stories the model never saw;
  * calibrated: each one-of-a-list head gets a temperature fitted on the calibration half, so "80% sure" means right
    about 80% of the time; the list heads get their thresholds tuned there too (and a separate one for an instrument
    the alias table found);
  * what is graded is what ships: the model is not refitted after grading.

Needs torch and transformers (installed by the deep-student workflow only); nothing else in MarketLens imports this.
Tested offline with a tiny model built on the spot (marketlens/tests/test_news_deep.py).
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import aliases as AL
from . import student as SM

BASE = "BAAI/bge-small-en-v1.5"
CANDIDATES = {"bge-small": "BAAI/bge-small-en-v1.5", "e5-small": "intfloat/e5-small-v2",
              "minilm-l6": "sentence-transformers/all-MiniLM-L6-v2"}
MAX_LEN = 96                      # tokens: the median story is 30, the 99th percentile 98 (a filing with its summary)
VERY_SURE_ACCURACY = 0.95         # "very sure": the event type is right this often (the weekly 95% coverage line)
SURE_ACCURACY = 0.85              # a label is "sure" where the event type is right this often (the linear student at 0.6)
BINARY = ["relevant", "market_report", "scheduled"]
VIEWS = ["up", "down", "unclear"]
CHAMPION_MARGIN = 0.005           # a retrained student replaces the one labelling only if it beats it by this much (key fields vs Opus)
FIELD_WEIGHT = {"event_type": 2.0, "importance": 1.5, "relevant": 1.0, "targets": 1.5, "view": 1.0, "channels": 1.0}


def text_for(stories: pd.DataFrame) -> list[str]:
    """What the encoder reads for each story."""
    s = stories.fillna("")
    out = []
    for r in s.itertuples():
        body = f"{r.title} . {str(r.summary)[:400]}".strip(" .")
        h = AL.hint(body)
        out.append(f"{body} | {r.kind} from {r.source}, searched for {r.symbol}" + (f" | {h}" if h else ""))
    return out


def _single_y(lab: pd.DataFrame, f: str) -> list[str]:
    return [str(v) for v in lab[f]]


class DeepStudent:
    """The fine-tuned encoder and its heads. predict() returns labels in the teacher's shape, with `conf` (calibrated
    probability of the event type) and `by: student`."""

    def __init__(self, base: str = BASE, max_len: int = MAX_LEN):
        self.base, self.max_len = base, max_len
        self.classes: dict[str, list[str]] = {}
        self.symbols: list[str] = []
        self.channels: list[str] = []
        self.temp: dict[str, float] = {}
        self.thr = {"targets": 0.5, "targets_named": 0.5, "channels": 0.5}
        self.sure_at = 0.6
        self.very_sure_at = 0.95
        self.tok = self.net = None
        self.linear, self.from_linear = None, []                   # the hybrid: fields the linear student reads better

    # ---- the network ----
    def _build(self, encoder=None):
        import torch
        from torch import nn
        from transformers import AutoModel, AutoTokenizer
        self.tok = AutoTokenizer.from_pretrained(self.base)
        enc = encoder or AutoModel.from_pretrained(self.base)
        H = enc.config.hidden_size
        classes, n_sym, n_ch = self.classes, len(self.symbols), max(len(self.channels), 1)

        class Net(nn.Module):
            def __init__(self):
                super().__init__()
                self.enc, self.drop = enc, nn.Dropout(0.1)
                self.single = nn.ModuleDict({f: nn.Linear(H, len(c)) for f, c in classes.items()})
                self.tg, self.view, self.ch = nn.Linear(H, max(n_sym, 1)), nn.Linear(H, max(n_sym, 1) * 3), nn.Linear(H, n_ch)

            def forward(self, ids, mask):
                h = self.enc(input_ids=ids, attention_mask=mask).last_hidden_state
                m = mask.unsqueeze(-1).to(h.dtype)
                h = self.drop((h * m).sum(1) / m.sum(1).clamp(min=1.0))
                out = {f: head(h) for f, head in self.single.items()}
                out["targets"], out["channels"] = self.tg(h), self.ch(h)
                out["view"] = self.view(h).view(h.shape[0], -1, 3)
                return out
        self.net = Net()
        torch.set_num_threads(max(1, torch.get_num_threads()))
        return self.net

    def _encode(self, texts: list[str]):
        enc = self.tok(texts, truncation=True, max_length=self.max_len, padding=False)
        return enc["input_ids"]

    @staticmethod
    def _batches(lengths, size, shuffle, rng):
        """Batches of similar length (little padding: a headline batch stays short), in random order when training."""
        idx = np.argsort(lengths, kind="stable")
        if shuffle:                                               # sort within large random chunks, so batches vary by epoch
            perm = rng.permutation(len(lengths))
            chunks = [perm[i:i + size * 50] for i in range(0, len(perm), size * 50)]
            idx = np.concatenate([c[np.argsort(np.asarray(lengths)[c], kind="stable")] for c in chunks]) if chunks else perm
        bs = [idx[i:i + size] for i in range(0, len(idx), size)]
        if shuffle:
            rng.shuffle(bs)
        return bs

    def _pad(self, seqs):
        import torch
        L = max(len(s) for s in seqs)
        pad = self.tok.pad_token_id or 0
        ids = torch.full((len(seqs), L), pad, dtype=torch.long)
        mask = torch.zeros((len(seqs), L), dtype=torch.long)
        for k, s in enumerate(seqs):
            ids[k, :len(s)] = torch.tensor(s, dtype=torch.long)
            mask[k, :len(s)] = 1
        return ids, mask

    # ---- targets for training ----
    def _targets(self, lab: pd.DataFrame):
        sym_ix = {s: k for k, s in enumerate(self.symbols)}
        ch_ix = {c: k for k, c in enumerate(self.channels)}
        Y = {f: np.array([self.classes[f].index(v) if v in self.classes[f] else -100 for v in _single_y(lab, f)]) for f in self.classes}
        T = np.zeros((len(lab), max(len(self.symbols), 1)), np.float32)
        V = np.full((len(lab), max(len(self.symbols), 1)), -100, np.int64)
        C = np.zeros((len(lab), max(len(self.channels), 1)), np.float32)
        for k, (tg, ch) in enumerate(zip(lab["targets"], lab["channels"])):
            for t in tg or []:
                if isinstance(t, dict) and t.get("symbol") in sym_ix:
                    T[k, sym_ix[t["symbol"]]] = 1.0
                    if t.get("view") in VIEWS:
                        V[k, sym_ix[t["symbol"]]] = VIEWS.index(t["view"])
            for c in SM._chan(ch):
                if c in ch_ix:
                    C[k, ch_ix[c]] = 1.0
        return Y, T, V, C

    # ---- training ----
    def fit(self, stories: pd.DataFrame, labels: pd.DataFrame, budget_s: float = 4 * 3600, epochs: int = 3, batch: int = 32,
            lr: float = 5e-5, head_lr: float = 1e-3, seed: int = 0, say=print, encoder=None) -> "DeepStudent":
        import torch
        from torch import nn
        torch.manual_seed(seed)
        rng = np.random.default_rng(seed)
        ids = [i for i in stories["id"] if i in labels.index]
        st = stories.drop_duplicates("id").set_index("id").loc[ids].reset_index()
        lab = labels.loc[ids]
        texts = text_for(st)
        keep = ~pd.Series(texts).duplicated().to_numpy()            # forty copies of one wire story teach it once
        st, lab, texts = st[keep].reset_index(drop=True), lab[keep], [t for t, k in zip(texts, keep) if k]
        for f in SM.SINGLE:
            vals = pd.Series(_single_y(lab, f)).value_counts()
            self.classes[f] = sorted(vals.index)
        sy = pd.Series([s for tg in lab["targets"] for s in SM._tgts(tg)]).value_counts()
        cy = pd.Series([c for ch in lab["channels"] for c in SM._chan(ch)]).value_counts()
        self.symbols = sorted(sy[sy >= SM.MIN_POS].index) if len(sy) else []
        self.channels = sorted(cy[cy >= SM.MIN_POS].index) if len(cy) else []
        net = self._build(encoder)
        X = self._encode(texts)
        Y, T, V, C = self._targets(lab)
        enc_params = [p for n, p in net.named_parameters() if n.startswith("enc.")]
        head_params = [p for n, p in net.named_parameters() if not n.startswith("enc.")]
        opt = torch.optim.AdamW([{"params": enc_params, "lr": lr}, {"params": head_params, "lr": head_lr}], weight_decay=0.01)
        ce = nn.CrossEntropyLoss(ignore_index=-100, label_smoothing=0.05)
        bce = nn.BCEWithLogitsLoss()
        lens = [len(x) for x in X]
        per_epoch = math.ceil(len(X) / batch)
        planned, warm, step, t0 = per_epoch * epochs, max(1, int(0.06 * per_epoch)), 0, time.monotonic()

        def lr_at(s):                                             # warm-up, then linear decay to the planned last step
            return min(1.0, (s + 1) / warm) * max(0.02, 1 - s / max(planned, 1))

        net.train()
        done = False
        for ep in range(epochs):
            for b in self._batches(lens, batch, True, rng):
                if step == 30:                                    # the speed is known: plan the steps the budget allows
                    rate = 30 / max(time.monotonic() - t0, 1e-6)
                    planned = min(planned, int(rate * budget_s))
                    say(f"  {rate * batch:.0f} stories/s: {planned} steps planned ({planned / per_epoch:.2f} epochs of {per_epoch})")
                if step >= planned or time.monotonic() - t0 > budget_s:
                    done = True
                    break
                for g, base_lr in zip(opt.param_groups, (lr, head_lr)):
                    g["lr"] = base_lr * lr_at(step)
                ids_t, mask = self._pad([X[i] for i in b])
                out = net(ids_t, mask)
                loss = 0.0
                for f in self.classes:
                    loss = loss + FIELD_WEIGHT.get(f, 1.0) * ce(out[f], torch.as_tensor(Y[f][b]))
                if self.symbols:
                    loss = loss + FIELD_WEIGHT["targets"] * bce(out["targets"], torch.as_tensor(T[b]))
                    vb = torch.as_tensor(V[b])
                    if (vb != -100).any():
                        loss = loss + FIELD_WEIGHT["view"] * ce(out["view"].reshape(-1, 3), vb.reshape(-1))
                if self.channels:
                    loss = loss + FIELD_WEIGHT["channels"] * bce(out["channels"], torch.as_tensor(C[b]))
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
                opt.step()
                step += 1
                if step % 500 == 0:
                    say(f"  step {step}/{planned} (epoch {ep + 1}) loss {float(loss):.3f}, {(time.monotonic() - t0) / 60:.0f} min")
            if done:
                break
        self.trained = {"steps": step, "epochs": round(step / per_epoch, 2), "stories": len(X), "minutes": round((time.monotonic() - t0) / 60, 1)}
        net.eval()
        return self

    # ---- reading ----
    def _logits(self, stories: pd.DataFrame, batch: int = 64) -> dict[str, np.ndarray]:
        import torch
        X = self._encode(text_for(stories))
        out = {f: np.zeros((len(X), len(c)), np.float32) for f, c in self.classes.items()}
        out["targets"] = np.zeros((len(X), max(len(self.symbols), 1)), np.float32)
        out["channels"] = np.zeros((len(X), max(len(self.channels), 1)), np.float32)
        out["view"] = np.zeros((len(X), max(len(self.symbols), 1), 3), np.float32)
        self.net.eval()
        with torch.inference_mode():
            for b in self._batches([len(x) for x in X], batch, False, None):
                o = self.net(*self._pad([X[i] for i in b]))
                for f in out:
                    out[f][b] = o[f].numpy()
        return out

    @staticmethod
    def _softmax(z, t=1.0):
        z = z / t
        z = z - z.max(axis=1, keepdims=True)
        e = np.exp(z)
        return e / e.sum(axis=1, keepdims=True)

    def calibrate(self, stories: pd.DataFrame, labels: pd.DataFrame) -> dict:
        """Temperatures for the one-of-a-list heads (least log-loss on these stories) and thresholds for the list heads
        (best F1 against the teacher on them). Returns what was fitted."""
        ids = [i for i in stories["id"] if i in labels.index]
        st = stories.drop_duplicates("id").set_index("id").loc[ids].reset_index()
        lab = labels.loc[ids]
        if not len(st):
            return {}
        L = self._logits(st)
        for f, cls in self.classes.items():
            y = np.array([cls.index(v) if v in cls else -1 for v in _single_y(lab, f)])
            ok = y >= 0
            if ok.sum() < 50 or len(cls) < 2:
                self.temp[f] = 1.0
                continue
            best = min(np.arange(0.5, 3.01, 0.05), key=lambda t: -np.log(self._softmax(L[f][ok], t)[np.arange(ok.sum()), y[ok]] + 1e-9).mean())
            self.temp[f] = float(round(best, 2))
        cls = self.classes.get("event_type", [])
        if cls:                                                   # the confidence from which the event type is right SURE_ACCURACY of the time
            P = self._softmax(L["event_type"], self.temp.get("event_type", 1.0))
            y = np.array([v for v in _single_y(lab, "event_type")])
            right, conf = np.array(cls)[P.argmax(1)] == y, P.max(1)
            ok = [c for c in np.arange(0.3, 0.96, 0.05) if (conf >= c).sum() >= 30 and right[conf >= c].mean() >= SURE_ACCURACY]
            self.sure_at = float(round(min(ok), 2)) if ok else 0.95
            ok = [c for c in np.arange(0.5, 0.996, 0.01) if (conf >= c).sum() >= 30 and right[conf >= c].mean() >= VERY_SURE_ACCURACY]
            self.very_sure_at = float(round(min(ok), 2)) if ok else 0.995
        sig = lambda z: 1 / (1 + np.exp(-z))
        named = None
        if self.symbols:
            hit_sets = [set(AL.hits(t)) for t in text_for(st)]
            named = np.array([[s in h for s in self.symbols] for h in hit_sets])
        if self.symbols:
            P, truth = sig(L["targets"]), [set(SM._tgts(v)) for v in lab["targets"]]
            def f1(t_plain, t_named):
                tp = fp = fn = 0
                for p, nm, tr in zip(P, named, truth):
                    pred = {s for j, s in enumerate(self.symbols) if p[j] >= (t_named if nm[j] else t_plain)}
                    tp += len(pred & tr); fp += len(pred - tr); fn += len(tr - pred)
                return 2 * tp / max(2 * tp + fp + fn, 1)
            grid = np.arange(0.15, 0.86, 0.05)
            tp_best = max(grid, key=lambda t: f1(t, t))
            tn_best = max(grid, key=lambda t: f1(tp_best, t))
            self.thr["targets"], self.thr["targets_named"] = float(round(tp_best, 2)), float(round(tn_best, 2))
        if self.channels:
            P, truth = sig(L["channels"]), [set(SM._chan(v)) for v in lab["channels"]]
            def f1c(t):
                tp = fp = fn = 0
                for p, tr in zip(P, truth):
                    pred = {c for j, c in enumerate(self.channels) if p[j] >= t}
                    tp += len(pred & tr); fp += len(pred - tr); fn += len(tr - pred)
                return 2 * tp / max(2 * tp + fp + fn, 1)
            self.thr["channels"] = float(round(max(np.arange(0.15, 0.86, 0.05), key=f1c), 2))
        return {"temperature": dict(self.temp), "thresholds": dict(self.thr), "sure_at": self.sure_at, "very_sure_at": self.very_sure_at}

    HYBRID_KEYS = {**{f: f for f in SM.SINGLE}, "targets_f1": "targets", "channels_f1": "channels"}
    HYBRID_MARGIN = 0.005

    def attach_linear(self, linear, stories: pd.DataFrame, labels: pd.DataFrame) -> dict:
        """The hybrid: for each field, the student that reads it better on these (calibration) stories, by more than a
        hair; the deep student keeps a field unless the linear one is clearly better there. Returns both scores."""
        ids = [i for i in stories["id"] if i in labels.index]
        st = stories.drop_duplicates("id").set_index("id").loc[ids].reset_index()
        frame = lambda labs: pd.DataFrame(labs).set_index("id") if labs else pd.DataFrame()
        self.linear, self.from_linear = None, []
        d = SM.agreement(frame(self.predict(st)), labels)
        li = SM.agreement(frame(linear.predict(st)), labels)
        self.from_linear = [out for k, out in self.HYBRID_KEYS.items() if k in d and k in li and li[k] > d[k] + self.HYBRID_MARGIN]
        self.linear = linear if self.from_linear else None
        return {"deep": {k: round(d.get(k, 0), 4) for k in self.HYBRID_KEYS}, "linear": {k: round(li.get(k, 0), 4) for k in self.HYBRID_KEYS},
                "from_linear": list(self.from_linear)}

    def predict(self, stories: pd.DataFrame) -> list[dict]:
        out = self._predict_deep(stories)
        if self.linear is None or not self.from_linear or not out:
            return out
        lin = {o["id"]: o for o in self.linear.predict(stories.reset_index(drop=True))}
        for o in out:
            l = lin.get(o["id"])
            if not l:
                continue
            for f in self.from_linear:
                o[f] = l.get(f, o.get(f))
            if "event_type" in self.from_linear and "conf" in l:   # the confidence goes with the reader of the event type
                o["conf"], o["sure"], o["very_sure"] = l["conf"], bool(l["conf"] >= SM.SURE), False
        return out

    def _predict_deep(self, stories: pd.DataFrame) -> list[dict]:
        if not len(stories):
            return []
        stories = stories.reset_index(drop=True)
        L = self._logits(stories)
        texts = text_for(stories)
        sig = lambda z: 1 / (1 + np.exp(-z))
        out = [{"id": i, "by": "student"} for i in stories["id"]]
        for f, cls in self.classes.items():
            P = self._softmax(L[f], self.temp.get(f, 1.0))
            for o, p in zip(out, P):
                v = cls[int(p.argmax())]
                o[f] = (v == "True") if f in BINARY else v
                if f == "event_type":
                    o["conf"] = round(float(p.max()), 3)
                    o["sure"] = bool(p.max() >= self.sure_at)
                    o["very_sure"] = bool(p.max() >= self.very_sure_at)
        Pt, Pc = sig(L["targets"]), sig(L["channels"])
        for k, o in enumerate(out):
            hits = set(AL.hits(texts[k]))
            chosen = [(Pt[k, j], s) for j, s in enumerate(self.symbols)
                      if Pt[k, j] >= (self.thr["targets_named"] if s in hits else self.thr["targets"])]
            chosen.sort(reverse=True)
            o["targets"] = [{"symbol": s, "role": "primary" if n == 0 else "secondary",
                             "view": VIEWS[int(L["view"][k, self.symbols.index(s)].argmax())]} for n, (_, s) in enumerate(chosen)]
            best = {}
            for j, c in enumerate(self.channels):
                if Pc[k, j] >= self.thr["channels"]:
                    ch, d = c.split(":")
                    if ch not in best or Pc[k, j] > best[ch][1]:
                        best[ch] = (d, Pc[k, j])
            o["channels"] = [{"channel": c, "direction": d} for c, (d, _) in sorted(best.items())]
        return out

    # ---- saving ----
    def save(self, folder: Path):
        import torch
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        self.net.enc.save_pretrained(folder / "encoder")
        self.tok.save_pretrained(folder / "encoder")
        torch.save({k: v for k, v in self.net.state_dict().items() if not k.startswith("enc.")}, folder / "heads.pt")
        meta = {"base": self.base, "max_len": self.max_len, "classes": self.classes, "symbols": self.symbols, "channels": self.channels,
                "temp": self.temp, "thr": self.thr, "sure_at": self.sure_at, "very_sure_at": self.very_sure_at, "trained": getattr(self, "trained", {}),
                "from_linear": list(self.from_linear) if self.linear is not None else []}
        (folder / "meta.json").write_text(json.dumps(meta, indent=1))
        if self.linear is not None and self.from_linear:
            self.linear.save(folder / "linear.joblib")

    @staticmethod
    def load(folder: Path) -> "DeepStudent":
        import torch
        from transformers import AutoModel
        folder = Path(folder)
        meta = json.loads((folder / "meta.json").read_text())
        m = DeepStudent(base=str(folder / "encoder"), max_len=meta["max_len"])
        m.classes, m.symbols, m.channels, m.temp, m.thr = meta["classes"], meta["symbols"], meta["channels"], meta["temp"], meta["thr"]
        m.trained, m.sure_at, m.very_sure_at = meta.get("trained", {}), meta.get("sure_at", 0.6), meta.get("very_sure_at", 0.995)
        m._build(AutoModel.from_pretrained(folder / "encoder"))
        m.net.load_state_dict(torch.load(folder / "heads.pt"), strict=False)
        m.net.eval()
        m.base_name = meta["base"]
        if meta.get("from_linear") and (folder / "linear.joblib").exists():
            m.linear, m.from_linear = SM.Student.load(folder / "linear.joblib"), meta["from_linear"]
        return m


def mean_key(agr: dict) -> float:
    return float(np.mean([agr.get(k, 0.0) for k in SM.KEY]))


def train_and_grade(stories: pd.DataFrame, labels: pd.DataFrame, opus: pd.DataFrame | None, base: str = BASE,
                    budget_s: float = 4 * 3600, linear=None, say=print, encoder=None, epochs: int = 3,
                    haiku: pd.DataFrame | None = None) -> tuple[DeepStudent, dict]:
    """Fit on the older 85% (never on an Opus audit story); calibrate on the older half of the newest 15%; grade on the
    newer half and on the Opus audit, beside Haiku and the linear student on exactly the same stories."""
    st = stories[stories["id"].isin(labels.index)].drop_duplicates("id").copy()
    st["ts"] = pd.to_datetime(st["ts"], utc=True, errors="coerce")
    st = st.sort_values("ts")
    audit = set(opus.index) if opus is not None and len(opus) else set()
    cut = int(len(st) * (1 - SM.HOLDOUT))
    train, hold = st.iloc[:cut], st.iloc[cut:]
    hold = hold[~hold["id"].isin(audit)]
    cal, test = hold.iloc[:len(hold) // 2], hold.iloc[len(hold) // 2:]
    fit_on = train[~train["id"].isin(audit)]
    m = DeepStudent(base=base).fit(fit_on, labels, budget_s=budget_s, say=say, encoder=encoder, epochs=epochs)
    if linear is not None and not isinstance(linear, SM.Student):     # a recipe: fit the linear student on exactly the same
        linear = SM.Student(**linear).fit(fit_on, labels)             # stories, so the comparison is fair
    rep = {"base": base, "linear_fair": linear is not None, "trained": m.trained, "train": int(len(fit_on)), "calibration": int(len(cal)), "test": int(len(test))}
    rep["fitted"] = m.calibrate(cal, labels)
    frame = lambda labs: pd.DataFrame(labs).set_index("id") if labs else pd.DataFrame()
    if linear is not None:                                         # the hybrid's fields are chosen on the calibration half too
        rep["hybrid"] = m.attach_linear(linear, cal, labels)
    rep["test_vs_teacher"] = SM.agreement(frame(m.predict(test)), labels)
    if linear is not None:
        rep["linear_test_vs_teacher"] = SM.agreement(frame(linear.predict(test)), labels)
    if audit:
        aud = stories[stories["id"].isin(audit)].drop_duplicates("id")
        pa = frame(m.predict(aud))
        rep["deep_vs_opus"] = SM.agreement(pa, opus)                  # the student as it ships (the hybrid, if any field went linear)
        if m.linear is not None:
            rep["pure_deep_vs_opus"] = SM.agreement(frame(m._predict_deep(aud)), opus)
        ref = haiku if haiku is not None else labels                  # the bar: Claude Haiku's own agreement with Opus
        if ref.index.isin(audit).any():
            rep["haiku_vs_opus"] = SM.agreement(ref[ref.index.isin(audit)], opus)
        if "conf" in pa:
            rep["confident"] = {str(c): {"share": round(float((pa["conf"] >= c).mean()), 3), **SM.agreement(pa[pa["conf"] >= c], opus)}
                                for c in SM.CONF_LEVELS}
            rep["calibration_check"] = _reliability(pa, opus)
            rep["coverage_95"] = coverage(pa, opus)
        if linear is not None:
            rep["linear_vs_opus"] = SM.agreement(frame(linear.predict(aud)), opus)
        rep["gate"] = gate(rep)
    return m, rep


def coverage(pred: pd.DataFrame, opus: pd.DataFrame) -> dict:
    """The weekly line: of the audit stories, the share the student marks very sure, and how often its event type is right
    there against Opus (the level is set on the calibration stories, never on the audit)."""
    ids = sorted(set(pred.index) & set(opus.index))
    if not ids or "very_sure" not in pred:
        return {}
    p, r = pred.loc[ids], opus.loc[ids]
    vs = p["very_sure"].fillna(False).astype(bool).to_numpy()
    hit = p["event_type"].astype(str).to_numpy() == r["event_type"].astype(str).to_numpy()
    return {"share": round(float(vs.mean()), 3), "event_type": round(float(hit[vs].mean()), 3) if vs.any() else None, "n": int(vs.sum())}


def _reliability(pred: pd.DataFrame, opus: pd.DataFrame) -> list[dict]:
    """Calibration on the audit: in each band of stated confidence, how often the event type matched Opus."""
    ids = sorted(set(pred.index) & set(opus.index))
    p, r = pred.loc[ids], opus.loc[ids]
    hit = (p["event_type"].astype(str).to_numpy() == r["event_type"].astype(str).to_numpy())
    out = []
    for lo, hi in ((0, .4), (.4, .6), (.6, .8), (.8, .9), (.9, 1.01)):
        sel = (p["conf"] >= lo) & (p["conf"] < hi)
        if sel.sum() >= 10:
            out.append({"band": f"{lo:.1f}-{min(hi, 1):.1f}", "n": int(sel.sum()), "stated": round(float(p["conf"][sel].mean()), 3),
                        "actual": round(float(hit[sel.to_numpy()].mean()), 3)})
    return out


def gate(rep: dict, slack: float = 0.05) -> dict:
    """The deep student ships only if (1) on every key field it agrees with Opus within `slack` of Haiku (the same gate
    the linear student passed) and (2) on the key fields together it beats the linear student on the same audit stories."""
    g = SM.grade(rep.get("deep_vs_opus", {}), rep.get("haiku_vs_opus", rep.get("deep_vs_opus", {})), slack)
    lin = rep.get("linear_vs_opus")
    deep_s = mean_key(rep.get("deep_vs_opus", {}))
    g["deep_key_mean"] = round(deep_s, 4)
    if lin:
        g["linear_key_mean"] = round(mean_key(lin), 4)
        g["beats_linear"] = bool(deep_s > mean_key(lin))
        g["ship"] = bool(g["ship"] and g["beats_linear"])
    return g
