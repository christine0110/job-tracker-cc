"""Runs once a day on the home computer. Reads only the companies that refuse GitHub's servers, writes pc.json
and pushes that one file; the push starts the workflow, which merges it into the page.
python3 pc.py [--force] [--dry]"""
import datetime as dt, json, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ONLY = ("blackstone", "blk", "bofa", "barclays", "db")
DRY = "--dry" in sys.argv
git = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], check=True, capture_output=True, text=True, timeout=120).stdout

def sync():
    for wait in (0, 15, 30, 60, 120):   # the network can need a moment after the computer wakes up
        time.sleep(wait)
        try: git("fetch", "-q", "origin", "main"); git("reset", "-q", "--hard", "origin/main"); return
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e: err = e
    raise SystemExit("cannot reach GitHub: " + str(getattr(err, "stderr", err))[:200])

def main():
    print(dt.datetime.now().isoformat(timespec="minutes"))
    if not DRY: sync()
    day = dt.date.today().isoformat(); f = ROOT / "pc.json"
    last = json.loads(f.read_text()) if f.exists() else {"companies": {}}
    if "--force" not in sys.argv and all(last["companies"].get(c, {}).get("day") == day for c in ONLY): print("already done today"); return
    import banks, fetch, thirdparty
    state = json.loads((ROOT / "state.json").read_text()); old = state["jobs"]
    cos = {c["id"]: c for c in json.loads((ROOT / "companies.json").read_text())}
    store, bank = banks.sources(fetch.get, fetch.relevant, lambda p: thirdparty.ld_jobs(p) or {})
    with ThreadPoolExecutor(5) as ex: fut = {c: ex.submit(bank.get(c) or fetch.SOURCES[c]) for c in ONLY}
    for cid, x in fut.items():
        try:
            raw, count = x.result() if cid in bank else (x.result(), None)
            if not raw: raise RuntimeError("source returned 0 jobs")
            kept = fetch.update(cid, cos[cid], raw, count, old, day, day)
        except Exception as e: print("FAIL", cid, fetch.why(e)); continue   # the last upload stays in place
        last["companies"][cid] = dict(day=day, scanned=cos[cid]["scanned"], jobs=[p for p in old.values() if p["co"] == cid]); print(cid, "kept", kept)
    store.save(); f.write_text(json.dumps(last, ensure_ascii=False, indent=1))
    if DRY: return
    git("add", "pc.json")
    if not git("status", "--porcelain", "pc.json"): print("nothing changed"); return
    git("commit", "-q", "-m", f"电脑上传 {day}")
    for _ in range(4):
        try: git("push", "-q", "origin", "HEAD:main"); print("uploaded"); return
        except subprocess.CalledProcessError as e: print(e.stderr[:200]); time.sleep(10); git("pull", "-q", "--rebase", "origin", "main")
    raise SystemExit("upload failed")
if __name__ == "__main__": main()
