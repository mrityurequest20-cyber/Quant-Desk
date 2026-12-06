

def test_the_warehouse_listing_is_authenticated_when_a_token_is_there_and_retries_a_rate_refusal(monkeypatch):
    """1 Dec 2026: an anonymous listing got 'HTTP 403: rate limit exceeded' (hosted runners share GitHub's 60-an-hour anonymous limit)
    and the night's build failed. With GH_TOKEN the call is authenticated (to api.github.com only, never on a redirect); a 403/429/5xx
    is retried with a growing wait; any other error is not."""
    import io
    import json as _json
    import urllib.error
    from marketlens.engine import data as D
    seen, waits = [], []

    def opener(req, timeout=None):
        seen.append(req)
        if len(seen) < 3:
            raise urllib.error.HTTPError(req.full_url, 403, "rate limit exceeded", {}, io.BytesIO(b""))
        return io.BytesIO(_json.dumps({"assets": []}).encode())

    monkeypatch.setenv("GH_TOKEN", "tok-123")
    monkeypatch.setattr(D.urllib.request, "urlopen", opener)
    assert D._release(sleep=waits.append) == {"assets": []}
    assert len(seen) == 3 and waits == [30, 60]
    r = seen[-1]
    assert r.unredirected_hdrs.get("Authorization") == "Bearer tok-123" and "Authorization" not in r.headers     # never carried on a redirect
    seen.clear()

    def notfound(req, timeout=None):
        seen.append(req)
        raise urllib.error.HTTPError(req.full_url, 404, "nope", {}, io.BytesIO(b""))

    monkeypatch.setattr(D.urllib.request, "urlopen", notfound)
    import pytest
    with pytest.raises(urllib.error.HTTPError):
        D._release(sleep=waits.append)
    assert len(seen) == 1                                                                         # a 404 is not retried


def test_an_absent_optional_table_reads_as_empty_and_never_stops_the_build(tmp_path):
    """Stress test, 6 Dec 2026: a warehouse without participant_oi stopped every instrument on a KeyError."""
    from marketlens.engine.data import Warehouse
    wh = Warehouse(tmp_path)
    for f in (wh.participants, wh.participant_volume, wh.fii_dii, wh.holidays, wh.corp_events, wh.macro_events, wh.gift_nifty):
        assert len(f()) == 0
    assert "date" in wh.participants().columns and "date" in wh.holidays().columns


def test_no_participant_file_gives_no_participant_page_not_a_failed_build(tmp_path):
    from marketlens.engine import build as B
    from marketlens.engine.data import Warehouse
    assert B.participants_block(Warehouse(tmp_path)) == {}
