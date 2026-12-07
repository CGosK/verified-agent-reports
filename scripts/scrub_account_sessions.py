#!/usr/bin/env python3
"""Drop the operator's own Claude-account sessions from the batch sample bundle's coverage section.

The team's `vawr check` in `batch-runs-with-hidden.zip` listed every Claude Code session file on the
machine with no matching log entries. Besides the Sprint's API-key runs, that included the operator's own
sessions on a Claude account (the working session that built the tool, among others), with their request and
token counts. This removes those rows from `check.json` and `report.html` and takes their requests out of the
local request count. The log, `report.json` and `bundle.json` are untouched, and `vawr receive` never reads
the team's coverage section, so receive and `vawr demo` give the same results.

    python3 scripts/scrub_account_sessions.py    # from the repo root; rewrites all three copies

Run once on Dec 7, 2026. A second run finds nothing to drop and changes nothing.
"""
import json
import os
import re
import shutil
import sys
import zipfile

COPIES = ("vawr/demo_data/batch-runs-with-hidden.zip", "plugin/vawr/demo_data/batch-runs-with-hidden.zip",
          "work/samples/batch-runs-with-hidden.zip")


def num(n):
    return "{:,}".format(n)


def count(n, word):
    return "%s %s%s" % (num(n), word, "" if n == 1 else "s")


def scrub(members):
    check = json.loads(members["check.json"])
    cov = check["coverage"]
    old = cov["unlogged_sessions"]
    keep = [s for s in old if s.get("auth") != "account"]
    dropped = [s for s in old if s.get("auth") == "account"]
    if not dropped:
        return None
    old_reqs, old_toks = sum(s["requests"] for s in old), sum(s["tokens"] for s in old)
    reqs, toks = sum(s["requests"] for s in keep), sum(s["tokens"] for s in keep)
    old_local = cov["local_requests"]
    cov["unlogged_sessions"] = keep
    cov["local_requests"] = old_local - (old_reqs - reqs)
    html = members["report.html"].decode("utf-8")

    def swap(text, a, b, n):
        if text.count(a) != n:
            sys.exit("report.html: expected %d of %r, found %d" % (n, a, text.count(a)))
        return text.replace(a, b)

    verb = lambda k: "is" if k == 1 else "are"
    html = swap(html, "%s on the team's machine (%s, %s tokens) %s missing from the log" % (
        count(len(old), "session"), count(old_reqs, "request"), num(old_toks), verb(len(old))),
        "%s on the team's machine (%s, %s tokens) %s missing from the log" % (
        count(len(keep), "session"), count(reqs, "request"), num(toks), verb(len(keep))), 2)
    html = swap(html, "<p>%s in the session files," % count(old_local, "request"),
                "<p>%s in the session files," % count(cov["local_requests"], "request"), 1)
    rows = re.findall(r"<tr><td>[^<]*</td><td><code>[^<]*</code></td><td><code>[^<]*</code></td>"
                      r"<td>Claude account</td><td class=\"num\">[\d,]+</td><td class=\"num\">[\d,]+</td></tr>", html)
    if len(rows) != len(dropped):
        sys.exit("report.html: %d account rows, check.json had %d" % (len(rows), len(dropped)))
    for r in rows:
        html = html.replace(r, "", 1)
    if "Claude account" in html:
        sys.exit("report.html: an account row is left")
    members["check.json"] = json.dumps(check, indent=1, default=str).encode("utf-8")
    members["report.html"] = html.encode("utf-8")
    return len(dropped), old_reqs - reqs, old_toks - toks


def main():
    with zipfile.ZipFile(COPIES[0]) as z:
        infos = z.infolist()
        members = {i.filename: z.read(i) for i in infos}
    for path in COPIES[1:]:
        with open(path, "rb") as a, open(COPIES[0], "rb") as b:
            if a.read() != b.read():
                sys.exit("%s differs from %s" % (path, COPIES[0]))
    done = scrub(members)
    if done is None:
        print("nothing to drop")
        return
    tmp = COPIES[0] + ".tmp"
    with zipfile.ZipFile(tmp, "w") as z:
        for i in infos:
            z.writestr(i, members[i.filename], compress_type=i.compress_type)
    for path in COPIES:
        shutil.copyfile(tmp, path)
    print("dropped %d account sessions (%s requests, %s tokens) from %d copies" % (done[0], num(done[1]),
                                                                                  num(done[2]), len(COPIES)))
    os.remove(tmp)


if __name__ == "__main__":
    main()
