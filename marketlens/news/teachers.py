"""News P4b: more teachers for the student, from the owner's free API keys (Groq, NVIDIA, Gemini, Ollama).

Each teacher labels stories exactly as Claude did: the same instructions (label.SYSTEM) and the same fields, checked
against the same lists (a label with a value outside them is dropped, never guessed into shape). Each is GRADED against
the Opus audit before it counts, and the student then learns from a vote of every teacher (Haiku included), each
teacher weighted, field by field, by how well it agreed with Opus. A teacher that agrees poorly gets little or no
weight; several decent teachers voting give cleaner labels than any one of them.

Free tiers have rate limits, so labelling is slow, resumable and accumulates: each run labels what it can in its time
budget (the Opus audit stories first, so every teacher can be graded; then the stories most worth a second opinion),
saves after every request, and the next run continues. Keys are read from the environment, sent only to their own
provider, and never printed.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pandas as pd

from . import label as NL
from . import student as SM

# OpenAI-compatible chat endpoints; the model is the first of `models` the provider lists for this key (probe()).
# Order from the bake-off of 5 Dec 2026 (the same 60 Opus-audited stories; key score, Haiku = 0.837): gemini-3.8-flash
# 0.869, gemini-flash-latest 0.852, qwen3.8-27b on Groq 0.818, minimax-m3.1-flash 0.775, gpt-oss-120b 0.718;
# nemotron-3-ultra labelled only half in the time (relevant 0.97, targets 0.95 on those); Kimi K3.1, GLM 5.3,
# Step 5, Mistral Large 4 and the Gemini Pro models answered none. 60 stories: about +-6 points per field.
PROVIDERS = {
    "groq": {"base": "https://api.groq.com/openai/v1", "env": "GROQ_KEY", "rpm": 25, "tpm": 7500,
             "models": ["qwen/qwen3.8-27b", "openai/gpt-oss-120b", "llama-3.3-70b-versatile"]},
    "nvidia": {"base": "https://integrate.api.nvidia.com/v1", "env": "NVIDIA_KEY", "rpm": 25, "timeout": 240,
               "models": ["minimaxai/minimax-m3.1-flash", "meta/llama-3.3-70b-instruct", "nvidia/llama-3.3-nemotron-super-49b-v1.5"]},
    # the same free NVIDIA key, asked for its strongest open models (4 Dec 2026: Llama-70B graded 74% on event type
    # against Opus, no better than Haiku). Its own label file and its own grade, so the vote trusts it only as far as
    # it earns; the two share the key's rate limit (about 40 a minute), so each takes part of it.
    "nvidia_big": {"base": "https://integrate.api.nvidia.com/v1", "env": "NVIDIA_KEY", "rpm": 12, "timeout": 300,
                   "models": ["nvidia/nemotron-3-ultra-550b-a55b", "minimaxai/minimax-m3.1-flash"]},
    "gemini": {"base": "https://generativelanguage.googleapis.com/v1beta/openai", "env": "GEMINI_KEY", "rpm": 8, "timeout": 180,
               "models": ["gemini-3.8-flash", "gemini-flash-latest", "gemini-2.5-flash-lite"]},
    "ollama": {"base": "https://ollama.com/v1", "env": "OLLAMA_KEY", "rpm": 20,
               "models": ["gpt-oss:120b", "gpt-oss:20b", "deepseek-v3.1:671b", "qwen3-coder:480b"]},
}
PER_REQUEST = 10
SINGLE = SM.SINGLE
FIELD_ENUMS = {"event_type": set(NL.EVENT_TYPES), "surprise": {"positive", "negative", "mixed", "none", "unknown"},
               "novelty": {"new", "update", "rehash"}, "importance": {"low", "medium", "high", "critical"}}

INSTRUCT = NL.SYSTEM + """

Answer with ONE JSON object and nothing else: {"labels": [ ... one object per story, in any order ... ]}. Each object has
exactly these keys: "i" (the story's number), "relevant" (true/false), "event_type" (one of: """ + ", ".join(NL.EVENT_TYPES) + """),
"market_report" (true/false), "scheduled" (true/false), "surprise" (positive/negative/mixed/none/unknown), "novelty"
(new/update/rehash), "importance" (low/medium/high/critical), "targets" (a list of {"symbol", "role": primary/secondary,
"view": up/down/unclear}; symbols only from the universe), "channels" (a list of {"channel", "direction": up/down}; channels
only from: """ + ", ".join(NL.CHANNELS) + """)."""


def key(provider: str) -> str:
    return (os.environ.get(PROVIDERS[provider]["env"]) or "").strip()


def _post(session, url, k, body, timeout=90):
    return session.post(url, headers={"Authorization": f"Bearer {k}", "Content-Type": "application/json"}, json=body, timeout=timeout)


SKIP = ("embed", "rerank", "guard", "reward", "vision", "-vl", "whisper", "tts", "audio", "image", "safety", "retriev", "parse",
        "ocr", "clip", "coder", "code", "math", "kosmos", "deplot", "neva", "fuyu", "paligemma", "detector", "translate",
        "pii", "gliner", "orpheus", "speech", "asr", "parakeet", "canary", "riva", "content-safety", "nemoguard")
MIN_B = 20                         # a fallback model that names its size must be at least this many billion parameters (5 Dec 2026:
                                   # NVIDIA's fallback ran on a PII tagger and Gemma-4B after the preferred models were retired)


def _small(m: str) -> bool:
    """True for a model whose name gives a size under MIN_B billion parameters (gemma-3-4b-it, allam-2-7b); a name with no
    size (minimax-m3.1-flash) or a mixture-of-experts total over it (mistral-large-4-1t-a52b) is not small."""
    import re
    sizes = [float(x) * (1000 if u.lower() == "t" else 1) for x, u in re.findall(r"(?<![a-z])(\d+(?:\.\d+)?)([bt])(?![a-z])", m.lower())]
    return bool(sizes) and max(sizes) < MIN_B
RANK = ("llama-3.3-70b", "llama-4", "nemotron-super", "nemotron-70b", "deepseek-v3", "deepseek-r1", "qwen3-235b", "qwen3", "gpt-oss-120b",
        "gpt-oss:120b", "mistral-large", "mixtral-8x22b", "gemma-3-27b", "llama-3.1-70b", "gpt-oss", "qwen2.5-72b", "gemini-2.5-flash",
        "gemini-2.0-flash", "gemini", "70b", "72b", "49b", "32b", "27b")


def candidates_from(listed: list[str], preferred: list[str]) -> list[str]:
    """The models to try, best first: the preferred ones the key offers, then any other chat model it lists, ranked by
    family and size (embedding, guard, vision and coding models are left out)."""
    ids = [m.removeprefix("models/") for m in listed]
    first = [m for m in preferred if m in ids]
    chat = [m for m in ids if m not in first and not any(x in m.lower() for x in SKIP) and not _small(m)]
    def rank(m):
        ml = m.lower()
        return next((k for k, pat in enumerate(RANK) if pat in ml), len(RANK))
    return first + sorted(chat, key=rank)


def usage_headers(h) -> dict:
    """The rate-limit headers a provider returns (requests and tokens left today and this minute): how much of the free
    quota is used. Only names that start with x-ratelimit or retry-after are kept, so no other header is ever printed."""
    try:
        return {k.lower(): v for k, v in dict(h or {}).items() if k.lower().startswith(("x-ratelimit", "ratelimit", "retry-after"))}
    except Exception:                                             # noqa: BLE001
        return {}


def probe(session=None, tries: int = 5) -> dict:
    """Which keys are set and answer, and the model each will use: the best model the key offers that answers a tiny
    request (a model that needs paid credits is passed over for the next). Prints no key."""
    import requests
    session = session or requests.Session()
    out = {}
    for p, spec in PROVIDERS.items():
        k = key(p)
        if not k:
            out[p] = {"ok": False, "why": "no key in the environment"}
            continue
        try:
            r = session.get(spec["base"] + "/models", headers={"Authorization": f"Bearer {k}"}, timeout=30)
            have = [m.get("id", "") for m in (r.json().get("data") or [])] if r.ok else []
            cands = candidates_from(have, spec["models"]) if have else list(spec["models"])
            tried = []
            for model in cands[:tries]:
                t = _post(session, spec["base"] + "/chat/completions", k, {"model": model, "max_tokens": 5, "messages": [{"role": "user", "content": "Reply OK"}]}, 60)
                tried.append({"model": model, "status": t.status_code})
                if t.ok:
                    out[p] = {"ok": True, "model": model, "status": t.status_code, "models_listed": len(have), "tried": tried,
                              "limits": usage_headers(getattr(t, "headers", None)),
                              "alternates": [m for m in cands if m != model and all(x["model"] != m or x["status"] in (429, 503) for x in tried)][:4],
                              "listed": sorted(have)}               # model names only: what the key offers, to pick from
                    break
            else:
                out[p] = {"ok": False, "why": "no listed model answered" if cands else f"none offered ({len(have)} listed)",
                          "tried": tried, "models_listed": len(have), "listed_sample": sorted(cands)[:40]}
        except Exception as e:                                    # noqa: BLE001 - a provider that cannot be reached is reported, not raised
            out[p] = {"ok": False, "why": f"{type(e).__name__}"}
    return out


def trial(stories: pd.DataFrame, live: dict, session=None) -> dict:
    """One real labelling request per answering provider, exactly as label_with sends it (the first PER_REQUEST stories):
    the status, the time, the tokens the provider counted, the rate-limit headers, how many labels passed the schema,
    and for an error the start of the provider's message. Prints no key."""
    import requests
    session = session or requests.Session()
    part = stories.iloc[:PER_REQUEST]
    items = [{"i": j, **NL.story_text(r)} for j, r in enumerate(part.itertuples())]
    out = {}
    for p, v in live.items():
        spec, k = PROVIDERS[p], key(p)
        body = {"model": v["model"], "temperature": 0, "max_tokens": 4000, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": INSTRUCT}, {"role": "user", "content": "Label these stories:\n" + json.dumps(items, ensure_ascii=False)}]}
        t0 = time.monotonic()
        try:
            r = _post(session, spec["base"] + "/chat/completions", k, body, spec.get("timeout", 90))
            res = {"model": v["model"], "status": r.status_code, "seconds": round(time.monotonic() - t0, 1), "limits": usage_headers(getattr(r, "headers", None))}
            if r.ok:
                j = r.json()
                labs = [c for c in (clean(x) for x in NL.parse(_json_of(j["choices"][0]["message"]["content"]), list(part["id"]))) if c]
                res.update({"usage": j.get("usage"), "labels_ok": len(labs), "of": len(part)})
            else:
                res["error"] = (r.text or "")[:400].replace(k, "<key>")
        except Exception as e:                                    # noqa: BLE001
            res = {"model": v["model"], "error": type(e).__name__, "seconds": round(time.monotonic() - t0, 1)}
        out[p] = res
    return out


def clean(lab: dict) -> dict | None:
    """A teacher's label kept only if every value is one the schema allows (lists keep their valid items)."""
    try:
        out = {"id": lab["id"]}
        for f in ("relevant", "market_report", "scheduled"):
            if not isinstance(lab.get(f), bool):
                return None
            out[f] = lab[f]
        for f, allowed in FIELD_ENUMS.items():
            if lab.get(f) not in allowed:
                return None
            out[f] = lab[f]
        out["targets"] = [{"symbol": t["symbol"], "role": t.get("role") if t.get("role") in ("primary", "secondary") else "secondary",
                           "view": t.get("view") if t.get("view") in ("up", "down", "unclear") else "unclear"}
                          for t in (lab.get("targets") or []) if isinstance(t, dict) and t.get("symbol") in NL.SYMBOLS]
        out["channels"] = [{"channel": c["channel"], "direction": c["direction"]} for c in (lab.get("channels") or [])
                           if isinstance(c, dict) and c.get("channel") in NL.CHANNELS and c.get("direction") in ("up", "down")]
        return out
    except (KeyError, TypeError):
        return None


def _json_of(text: str) -> str:
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("{"):]
    a, b = t.find("{"), t.rfind("}")
    return t[a:b + 1] if a >= 0 and b > a else t


def label_with(provider: str, model: str, stories: pd.DataFrame, out: Path, budget_s: float, session=None,
               say=print, sleep=time.sleep, clock=time.monotonic, on_save=lambda path: None, save_every_s: float = 600,
               alternates: list[str] | None = None) -> dict:
    """Label `stories` (in order) with one provider until the time budget runs out; resumable (labels_<provider>.jsonl).

    Paced to the provider's limits: requests per minute, and tokens per minute where the free tier caps them (each
    request's own token count sets the wait before the next). A rate limit waits as long as the provider says
    (retry-after) and retries the same stories; a timeout or a server error (overloaded) retries them a few times
    before moving on; a model that keeps failing is swapped for the next one the key offers. Nothing in one answer
    (malformed JSON, a wrong shape) can stop the run."""
    import requests
    session = session or requests.Session()
    spec, k = PROVIDERS[provider], key(provider)
    path = Path(out) / f"labels_{provider}.jsonl"
    done = set(SM.teacher(path).index) if path.exists() else set()
    todo = stories[~stories["id"].isin(done)]
    gap, tpm, timeout = 60.0 / spec["rpm"], spec.get("tpm"), spec.get("timeout", 90)
    models = [model] + [m for m in (alternates or []) if m != model]
    t0, n_ok, n_req, n_bad, wait = clock(), 0, 0, 0, gap
    i, limited, retries, fails_in_row, saved_at = 0, 0, 0, 0, clock()
    while i < len(todo):
        if clock() - saved_at > save_every_s:                     # pushed as it goes: a cancel or a timeout loses minutes, not hours
            on_save(path)
            saved_at = clock()
        if clock() - t0 > budget_s:
            break
        part = todo.iloc[i:i + PER_REQUEST]
        items = [{"i": j, **NL.story_text(r)} for j, r in enumerate(part.itertuples())]
        body = {"model": models[0], "temperature": 0, "max_tokens": 4000, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": INSTRUCT}, {"role": "user", "content": "Label these stories:\n" + json.dumps(items, ensure_ascii=False)}]}
        pause = gap
        try:
            r = _post(session, spec["base"] + "/chat/completions", k, body, timeout)
            n_req += 1
            if r.status_code == 429:                              # rate limited: wait as told, the same stories are retried
                limited += 1
                if limited > 12:                                  # a daily quota spent: stop for today, the next run continues
                    say(f"  {provider}: still rate limited after {limited} waits; stopping for today")
                    break
                told = _retry_after(getattr(r, "headers", None))
                wait = min(max(wait * 2, told or 0), 300)
                sleep(wait)
                continue
            if r.status_code >= 500:                              # overloaded or a server fault: the same stories again, soon
                raise _Transient(f"HTTP {r.status_code}")
            r.raise_for_status()
            j = r.json()
            text = j["choices"][0]["message"]["content"]
            used = ((j.get("usage") or {}).get("total_tokens")) or 0
            if tpm and used:                                      # a tokens-per-minute cap: this request's share of the minute
                pause = max(gap, 60.0 * used / tpm)
            labs = [c for c in (clean(x) for x in NL.parse(_json_of(text), list(part["id"]))) if c]
        except Exception as e:                                    # noqa: BLE001 - nothing in one answer stops the run
            n_bad += 1
            fails_in_row += 1
            transient = isinstance(e, (_Transient, requests.exceptions.Timeout, requests.exceptions.ConnectionError))
            say(f"  {provider} ({models[0]}): request failed ({e if isinstance(e, _Transient) else type(e).__name__})")
            if transient and retries < 3:                         # the same stories, after a growing pause
                retries += 1
                sleep(gap * 2 ** retries)
                continue
            if fails_in_row >= 4 and len(models) > 1:             # this model keeps failing: the next one the key offers, same stories
                say(f"  {provider}: switching from {models[0]} to {models[1]}")
                models.pop(0)
                fails_in_row, retries = 0, 0
                continue
            retries = 0
            i += PER_REQUEST                                      # these ten are tried again by the next run
            sleep(gap)
            if n_bad > 30 and n_ok == 0:
                break
            continue
        wait, limited, retries, fails_in_row = gap, 0, 0, 0
        with path.open("a") as f:
            for lab in labs:
                f.write(json.dumps(lab, ensure_ascii=False) + "\n")
        n_ok += len(labs)
        i += PER_REQUEST
        sleep(pause)
    on_save(path)
    say(f"  {provider} ({models[0]}): {n_ok} labels in {n_req} requests, {n_bad} failed; {len(done) + n_ok} in all")
    return {"provider": provider, "model": models[0], "new": n_ok, "total": len(done) + n_ok, "requests": n_req, "failed": n_bad}


class _Transient(Exception):
    """A server-side failure worth retrying (5xx: overloaded, unavailable)."""


def _retry_after(h) -> float | None:
    """Seconds to wait from a rate-limit answer: retry-after, or Groq's x-ratelimit-reset-tokens/-requests (e.g. 17.8s, 2m52.8s)."""
    import re
    try:
        h = {k.lower(): v for k, v in dict(h or {}).items()}
    except Exception:                                             # noqa: BLE001
        return None
    for name in ("retry-after", "x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
        v = h.get(name)
        if not v:
            continue
        try:
            return float(v)
        except ValueError:
            m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m(?!s))?(?:([\d.]+)s)?(?:([\d.]+)ms)?", str(v).strip())
            if m and any(m.groups()):
                hh, mm, ss, ms = (float(x) if x else 0.0 for x in m.groups())
                return hh * 3600 + mm * 60 + ss + ms / 1000
    return None


def order(stories: pd.DataFrame, opus: pd.DataFrame, seed: int = 11, student=None) -> pd.DataFrame:
    """What the free teachers label first: every Opus audit story (so each teacher can be graded); then, if a trained
    student is given, the stories it is least sure of (a second opinion teaches it most where it is weakest); else a
    shuffled sample of the rest, so each run adds second opinions across all years and sources."""
    a = stories[stories["id"].isin(set(opus.index))]
    rest = stories[~stories["id"].isin(set(opus.index))].sample(frac=1.0, random_state=seed)
    if student is not None and len(rest):
        try:
            conf = pd.Series({p["id"]: p.get("conf", 1.0) for p in student.predict(rest)})
            rest = rest.assign(_c=rest["id"].map(conf).fillna(1.0)).sort_values("_c", kind="stable").drop(columns="_c")
        except Exception:                                         # noqa: BLE001 - no usable student: the shuffled order stands
            pass
    return pd.concat([a, rest], ignore_index=True)


# ---- the vote ----------------------------------------------------------------------------------------------------
def weights(teachers: dict[str, pd.DataFrame], opus: pd.DataFrame, min_n: int = 200, floor: float = 0.0) -> dict[str, dict]:
    """Each teacher's weight per field: its agreement with Opus, above chance-level noise; a teacher graded on fewer
    than min_n audit stories gets no vote yet."""
    w = {}
    for name, lab in teachers.items():
        a = SM.agreement(lab, opus)
        if a.get("n", 0) < min_n:
            w[name] = {"n": a.get("n", 0)}
            continue
        w[name] = {"n": a["n"], **{f: max(floor, a.get(f, 0.0)) for f in SINGLE}, "channels": a.get("channels_f1", 0.0),
                   "targets": a.get("targets_f1", 0.0), "view": a.get("view", 0.0)}
    return w


def vote(teachers: dict[str, pd.DataFrame], w: dict[str, dict]) -> pd.DataFrame:
    """One label per story: each field the weighted vote of the teachers that labelled it (weights from weights());
    a list item kept when the teachers naming it carry at least half the weight. A story only one teacher labelled
    keeps that teacher's label."""
    if not teachers:
        return pd.DataFrame()
    count = pd.Series(0, index=pd.Index(sorted(set().union(*[set(t.index) for t in teachers.values()]))))
    for t in teachers.values():
        count.loc[count.index.isin(t.index)] += 1
    single = count[count == 1].index
    solo = [t.loc[t.index.isin(single), [c for c in t.columns if c in SINGLE + ["channels", "targets"]]].assign(teachers=1)
            for t in teachers.values()]                           # a story one teacher labelled keeps that label, as is
    rows = []
    for sid in count[count > 1].index:
        have = [(n, t.loc[sid]) for n, t in teachers.items() if sid in t.index and len(w.get(n, {})) > 1]
        if not have:
            have = [(n, t.loc[sid]) for n, t in teachers.items() if sid in t.index][:1]
            wt = lambda n, f: 1.0
        else:
            wt = lambda n, f: w[n].get(f, 0.0)
        out = {"id": sid, "teachers": len(have)}
        for f in SINGLE:
            score = {}
            for n, r in have:
                v = r.get(f)
                score[str(v)] = score.get(str(v), 0.0) + wt(n, f)
            best = max(score, key=score.get)
            out[f] = (best == "True") if f in ("relevant", "market_report", "scheduled") else best
        tot = {f: sum(wt(n, f) for n, _ in have) or 1.0 for f in ("channels", "targets", "view")}
        ch, tg = {}, {}
        for n, r in have:
            for c in r.get("channels") or []:
                ch[(c["channel"], c["direction"])] = ch.get((c["channel"], c["direction"]), 0.0) + wt(n, "channels")
            for t in r.get("targets") or []:
                e = tg.setdefault(t["symbol"], {"w": 0.0, "view": {}})
                e["w"] += wt(n, "targets")
                e["view"][t.get("view", "unclear")] = e["view"].get(t.get("view", "unclear"), 0.0) + wt(n, "view")
        best_dir = {}
        for (c, d), s in ch.items():
            if s >= 0.5 * tot["channels"] and s > best_dir.get(c, (None, 0.0))[1]:
                best_dir[c] = (d, s)
        out["channels"] = [{"channel": c, "direction": d} for c, (d, _) in sorted(best_dir.items())]
        keep = sorted(((s, e) for s, e in tg.items() if e["w"] >= 0.5 * tot["targets"]), key=lambda x: -x[1]["w"])
        out["targets"] = [{"symbol": s, "role": "primary" if k == 0 else "secondary", "view": max(e["view"], key=e["view"].get)}
                          for k, (s, e) in enumerate(keep)]
        rows.append(out)
    voted = pd.DataFrame(rows).set_index("id") if rows else pd.DataFrame()
    return pd.concat([*(x for x in solo if len(x)), voted]) if (len(voted) or any(len(x) for x in solo)) else pd.DataFrame()


def consensus(folder: Path) -> tuple[pd.DataFrame, dict]:
    """Every teacher's labels in the folder (Haiku and the free ones; never Opus, which grades them), graded and voted."""
    folder = Path(folder)
    opus = SM.teacher(folder / "labels_opus.jsonl")
    teachers = {"haiku": SM.teacher(folder / "labels_haiku.jsonl")}
    for p in PROVIDERS:
        t = SM.teacher(folder / f"labels_{p}.jsonl")
        if len(t):
            teachers[p] = t
    teachers = {n: t for n, t in teachers.items() if len(t)}
    w = weights(teachers, opus) if len(opus) else {n: {"n": 0} for n in teachers}
    report = {"teachers": {n: {"labels": int(len(t)), **SM.agreement(t, opus)} for n, t in teachers.items()} if len(opus) else {},
              "weights": w}
    return vote(teachers, w), report


# ---- the bake-off -------------------------------------------------------------------------------------------------
# Each key's catalog changes (5 Dec 2026: NVIDIA had retired Llama-3.3-70B, DeepSeek-V3.1 and Qwen3-235B; Gemini 404'd on
# 2.5-flash), so which model teaches is chosen by measurement: every candidate labels the same Opus audit stories and
# is graded on them. The candidates are the strong chat models the 5 Dec probe listed.
BAKEOFF = {
    "nvidia": ["moonshotai/kimi-k3.1-pro", "nvidia/nemotron-3-ultra-550b-a55b", "z-ai/glm-5.3-flash", "stepfun-ai/step-5-preview",
               "minimaxai/minimax-m3.1-flash", "mistralai/mistral-large-4-1t-a52b"],
    "gemini": ["gemini-3.1-pro-preview", "gemini-pro-latest", "gemini-2.5-pro", "gemini-3.8-flash", "gemini-flash-latest"],
    "groq": ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"],
}
BAKE_KEY = ["relevant", "event_type", "importance", "targets_f1"]


def bake_score(a: dict) -> float | None:
    """One number to rank teachers by: the mean agreement with Opus on the fields the student is graded on (channels
    left out: the free teachers tag three times as many as Opus, which says more about the question than the model)."""
    v = [a[k] for k in BAKE_KEY if isinstance(a.get(k), (int, float))]
    return round(sum(v) / len(v), 4) if len(v) == len(BAKE_KEY) else None


def bakeoff(stories: pd.DataFrame, opus: pd.DataFrame, folder: Path, cands: dict | None = None, n: int = 60,
            budget_s: float = 900, say=print, label=None) -> dict:
    """Every candidate model labels the same `n` Opus audit stories (no fallback to another model), each provider's
    candidates one after another, the providers side by side; graded against Opus. Returns, per provider, each model's
    agreement, seconds and score, and the best."""
    import concurrent.futures as cf
    label = label or label_with
    cands = {p: m for p, m in (cands or BAKEOFF).items() if p in PROVIDERS and key(p)}
    sample = stories[stories["id"].isin(set(opus.index))].sample(frac=1.0, random_state=5).head(n)

    def one(p):
        rows = []
        for m in cands[p]:
            d = Path(folder) / f"bake_{p}_{''.join(c if c.isalnum() else '_' for c in m)}"
            d.mkdir(parents=True, exist_ok=True)
            t0 = time.monotonic()
            try:
                label(p, m, sample, d, budget_s, say=say)
            except Exception as e:                                 # noqa: BLE001 - one model failing never stops the others
                say(f"  bake-off {p} {m}: failed {type(e).__name__}")
            f = d / f"labels_{p}.jsonl"
            lab = SM.teacher(f) if f.exists() else pd.DataFrame()
            a = SM.agreement(lab, opus) if len(lab) else {"n": 0}
            rows.append({"model": m, "labelled": int(a.get("n", 0)), "of": int(len(sample)), "seconds": round(time.monotonic() - t0),
                         "score": bake_score(a) if a.get("n", 0) >= 0.8 * len(sample) else None,
                         **{k: round(a[k], 3) for k in BAKE_KEY if isinstance(a.get(k), (int, float))}})
            say(f"  bake-off {p}: {json.dumps(rows[-1])}")
        ok = [r for r in rows if r["score"] is not None]
        return p, {"models": rows, "best": max(ok, key=lambda r: r["score"])["model"] if ok else None}

    out = {}
    with cf.ThreadPoolExecutor(max_workers=max(1, len(cands))) as ex:
        for p, res in ex.map(one, list(cands)):
            out[p] = res
    return {"n": int(len(sample)), "providers": out, "haiku_ref": None}
