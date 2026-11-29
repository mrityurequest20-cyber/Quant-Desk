

def test_mcx_closes_at_2355_while_the_us_is_off_daylight_saving_and_2330_otherwise():
    import json, subprocess
    from pathlib import Path
    js = Path(__file__).resolve().parents[1] / "web" / "livecore.js"
    out = subprocess.run(["node", "-e", f"const L=require({json.dumps(str(js))}); console.log(JSON.stringify(['2026-11-30T18:00:00Z','2026-07-01T18:00:00Z','2026-03-07T18:00:00Z','2026-03-09T18:00:00Z','2026-11-02T05:00:00Z'].map((d) => L.mcxCloseHHMM(Date.parse(d)))))"],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == ["23:55", "23:30", "23:55", "23:30", "23:55"]
