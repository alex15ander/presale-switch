"""Run the existing refresh in a scratch directory, validate both JSON files,
and stage an auditable candidate. Never alter the checked-out dataset."""
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

FILES = ("prices.json", "recent.json")
SOURCE = "https://plvr.land.moi.gov.tw/"
ROOT = Path(__file__).resolve().parent


def metadata(path):
    content = path.read_bytes()
    return {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}


def snapshot(root):
    prices, recent = (json.loads((root / name).read_text(encoding="utf-8"))
                      for name in FILES)
    date = prices["date"]
    parsed_date = datetime.date.fromisoformat(date)
    if parsed_date.isoformat() != date or recent["stamp"] != date:
        raise ValueError("inconsistent source date")
    seasons = recent["seasons"]
    if (not isinstance(seasons, list) or not seasons
            or prices["last"] != seasons[-1]
            or any(not isinstance(s, str) or not re.fullmatch(r"\d{3}S[1-4]", s) for s in seasons)
            or seasons != sorted(set(seasons))):
        raise ValueError("invalid seasonal coverage")
    rows = recent["rows"]
    if not isinstance(rows, dict):
        raise ValueError("invalid current cache")
    for key, row in rows.items():
        if not key or not isinstance(key, str):
            raise ValueError("invalid transaction key")
        if row is not None and (not isinstance(row, list) or len(row) != 5
                or any(not isinstance(v, str) for v in row[:4])
                or not isinstance(row[4], (int, float)) or isinstance(row[4], bool)
                or not math.isfinite(row[4]) or row[4] <= 0):
            raise ValueError("invalid transaction row")
    count = prices["count"]
    if type(count) is not int or count <= 0:
        raise ValueError("invalid observation count")
    total = 0
    data = prices["data"]
    if not isinstance(data, dict) or not data:
        raise ValueError("missing data")
    for districts in data.values():
        for projects in districts.values():
            for quarters in projects.values():
                for q, bucket in quarters.items():
                    if not re.fullmatch(r"\d{3}Q[1-4]", q):
                        raise ValueError("invalid transaction quarter")
                    if (not isinstance(bucket, list) or len(bucket) != 2
                            or type(bucket[1]) is not int or bucket[1] <= 0
                            or isinstance(bucket[0], bool)
                            or not isinstance(bucket[0], (float, int))
                            or not math.isfinite(bucket[0]) or bucket[0] <= 0):
                        raise ValueError("invalid observation bucket")
                    total += bucket[1]
    if total != count:
        raise ValueError(f"observation count mismatch: {total} != {count}")
    return {"date": date, "last": prices["last"], "count": count,
            "files": {name: metadata(root / name) for name in FILES}}


def prepare(root, output):
    if output.exists():
        raise FileExistsError(f"Refusing to reuse pending directory: {output}")
    before = snapshot(root)
    with tempfile.TemporaryDirectory(prefix="presale-review-") as folder:
        staged = Path(folder)
        for name in FILES:
            shutil.copyfile(root / name, staged / name)
        subprocess.run([sys.executable, str(root / "refresh.py")],
                       cwd=staged, check=True, timeout=2400)
        after = snapshot(staged)
        if after["files"] == before["files"]:
            return {"changed": False, "before": before, "after": after}
        if after["date"] <= before["date"]:
            raise ValueError("changed files have non-advancing source date")
        if any(after["files"][n] == before["files"][n] for n in FILES):
            raise ValueError("only one file changed; refusing incomplete pair")
        manifest = {
            "schema": 1,
            "state": "pending_review",
            "source": SOURCE,
            "prepared_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "base_commit": os.environ.get("GITHUB_SHA", "local-test"),
            "run_id": os.environ.get("GITHUB_RUN_ID", "local-test"),
            "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", "local-test"),
            "before": before, "after": after,
            "count_delta": after["count"] - before["count"]
        }
        output.mkdir()
        for name in FILES:
            shutil.copyfile(staged / name, output / name)
        (output / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"changed": True, **manifest}


def main():
    result = prepare(ROOT, ROOT / "pending-presale")
    changed = result["changed"]
    msg = ("候選資料已產生；等待人工審閱與本次推送核准" if changed
           else "來源無變更；沒有候選檔、不更新網站")
    before, after = result["before"], result["after"]
    summary = f"{msg}\n\n來源日期 {before['date']} → {after['date']}；筆數 {before['count']:,} → {after['count']:,}；最後季檔 {after['last']}\n"
    print(summary, flush=True)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            stream.write(f"changed={'true' if changed else 'false'}\n")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            stream.write(summary)


if __name__ == "__main__":
    main()
