#!/usr/bin/env python3
"""Check that the running Kibana holds exactly the saved objects in Git.

    python3 elk/kibana/check_kibana.py

For every object in elk/kibana/*.ndjson: Kibana has it under the same id, with
the same attributes and references (export round trip). And for every
dashboard title there is exactly one dashboard, so re-importing never made a
copy. Exit 1 on any difference. Read-only. Logs in as `elastic` with
ELASTIC_PASSWORD from the environment or the repository's .env.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
KIBANA = os.environ.get("KIBANA_URL", "http://localhost:5601")


def password() -> str:
    if os.environ.get("ELASTIC_PASSWORD"):
        return os.environ["ELASTIC_PASSWORD"]
    for line in (REPO / ".env").read_text().splitlines():
        if line.startswith("ELASTIC_PASSWORD="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("ELASTIC_PASSWORD is not set")


AUTH = "Basic " + base64.b64encode(f"elastic:{password()}".encode()).decode()


def get(path: str) -> dict:
    req = urllib.request.Request(KIBANA + path, headers={"Authorization": AUTH})
    with urllib.request.urlopen(req) as response:
        return json.loads(response.read())


def export(objects: list[dict]) -> dict[tuple[str, str], dict]:
    body = json.dumps({"objects": [{"type": o["type"], "id": o["id"]} for o in objects],
                       "includeReferencesDeep": False, "excludeExportDetails": True}).encode()  # fmt: skip
    req = urllib.request.Request(KIBANA + "/api/saved_objects/_export", data=body, method="POST",
                                 headers={"Authorization": AUTH, "kbn-xsrf": "true",
                                          "Content-Type": "application/json"})  # fmt: skip
    with urllib.request.urlopen(req) as response:
        lines = [json.loads(line) for line in response.read().decode().splitlines() if line.strip()]
    return {(o["type"], o["id"]): o for o in lines}


def main() -> int:
    problems = []
    committed = []
    for path in sorted(HERE.glob("*.ndjson")):
        committed += [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    live = export(committed)
    for obj in committed:
        key = (obj["type"], obj["id"])
        got = live.get(key)
        if got is None:
            problems.append(f"missing in Kibana: {key}")
            continue
        for field in ("attributes", "references"):
            want = obj[field] if field == "attributes" else sorted(obj[field], key=json.dumps)
            have = got[field] if field == "attributes" else sorted(got[field], key=json.dumps)
            if want != have:
                problems.append(f"{key} {field} differ from Git")
    titles = [o["attributes"]["title"] for o in committed if o["type"] == "dashboard"]
    for title in titles:
        query = urllib.parse.urlencode({"type": "dashboard", "search_fields": "title", "search": f'"{title}"'})
        found = [o for o in get(f"/api/saved_objects/_find?{query}")["saved_objects"]
                 if o["attributes"]["title"] == title]  # fmt: skip
        if len(found) != 1:
            problems.append(f"{len(found)} dashboards titled {title!r}")
    print(f"{len(committed)} saved objects in Git, {len(live)} exported from Kibana, {len(titles)} dashboards")
    for p in problems:
        print("  DIFF", p)
    print("OK: Kibana matches Git" if not problems else f"FAILED: {len(problems)} difference(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
