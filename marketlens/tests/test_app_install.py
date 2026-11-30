"""MarketLens as an installed app (web/manifest.webmanifest, web/sw.js): installable on Android, iPhone and desktop
from the same code, and the service worker never stores the live relay or anything sent with the key."""
import json
import re
import struct
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"


def _png_size(p: Path) -> tuple[int, int]:
    b = p.read_bytes()
    assert b[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", b[16:24])


def test_the_manifest_has_what_browsers_need_to_install_it():
    m = json.loads((WEB / "manifest.webmanifest").read_text())
    assert m["name"] == "MarketLens" and m["display"] == "standalone" and m["start_url"].startswith("./") and m["scope"] == "./"
    sizes = {(i["sizes"], i.get("purpose", "any")) for i in m["icons"]}
    assert ("192x192", "any") in sizes and ("512x512", "any") in sizes and ("512x512", "maskable") in sizes
    for i in m["icons"]:
        f = WEB / i["src"]
        assert f.exists(), i["src"]
        if i["type"] == "image/png":
            w, h = _png_size(f)
            assert f"{w}x{h}" == i["sizes"]
    assert _png_size(WEB / "icons" / "apple-touch-icon.png") == (180, 180)


def test_the_page_links_the_manifest_and_registers_the_worker():
    html = (WEB / "index.html").read_text()
    assert '<link rel="manifest" href="manifest.webmanifest">' in html and 'rel="apple-touch-icon"' in html
    assert 'navigator.serviceWorker.register("sw.js")' in html and 'id="installBtn"' in html


def test_the_worker_never_stores_the_relay_or_a_keyed_request():
    sw = (WEB / "sw.js").read_text()
    assert 'u.pathname.startsWith(SCOPE)' in sw and 'req.headers.has("authorization")' in sw and 'req.method !== "GET"' in sw
    assert "if (!cacheable(req)) return;" in sw                              # uncacheable requests are not intercepted at all
    for f in re.findall(r'"([^"]+\.(?:js|css|html|webmanifest|png|svg))"', sw.split("const SHELL")[1].split(";")[0]):
        assert (WEB / f).exists(), f                                          # every file it pre-stores is shipped


def test_the_relay_serves_every_file_type_the_app_now_has():
    js = (Path(__file__).resolve().parents[2] / "deploy" / "cloudflare" / "lens.js").read_text()
    for ext in ("webmanifest", "png", "svg", "js"):
        assert re.search(rf"\b{ext}:", js), ext
