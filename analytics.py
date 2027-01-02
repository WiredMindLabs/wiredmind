"""What is working on the channel: per-short views, retention and subscribers, grouped by format.
python analytics.py            prints a table; report() returns a short text for Telegram.
Needs the yt-analytics.readonly scope (rerun yt_auth.py once and update the YT_TOKEN secret)."""
import json
from datetime import date, timedelta
import publish, review


def rows(days=28):
    yt = publish._yt()
    from googleapiclient.discovery import build
    ya = build("youtubeAnalytics", "v2", credentials=yt._http.credentials, cache_discovery=False)
    r = ya.reports().query(ids="channel==MINE", startDate=str(date.today() - timedelta(days=days)), endDate=str(date.today()),
                           metrics="views,averageViewPercentage,averageViewDuration,likes,comments,shares,subscribersGained",
                           dimensions="video", sort="-views", maxResults=200).execute()
    cols = [h["name"] for h in r["columnHeaders"]]
    by_yt = {}
    for s in review.load()["shorts"].values():
        url = (s.get("posted", {}).get("youtube") or {}).get("url", "")
        if url: by_yt[url.rsplit("/", 1)[-1]] = s
    out = []
    for row in r.get("rows", []):
        d = dict(zip(cols, row)); s = by_yt.get(d["video"], {})
        d.update(title=s.get("title", d["video"]), format=s.get("format", "?"), topic=s.get("topic", "?")); out.append(d)
    return out


def report(days=28):
    rs = rows(days)
    fmt = {}
    for d in rs:
        f = fmt.setdefault(d["format"], {"n": 0, "views": 0, "ret": 0.0, "subs": 0})
        f["n"] += 1; f["views"] += d["views"]; f["ret"] += d["averageViewPercentage"]; f["subs"] += d["subscribersGained"]
    lines = [f"{k}: {v['n']} shorts, {v['views'] // max(v['n'], 1)} views avg, {v['ret'] / max(v['n'], 1):.0f}% watched, +{v['subs']} subs"
             for k, v in sorted(fmt.items(), key=lambda kv: -kv[1]["views"] / max(kv[1]["n"], 1))]
    top = [f"{d['views']} views, {d['averageViewPercentage']:.0f}% watched: {d['title']}" for d in rs[:5]]
    return "By format (last %d days):\n" % days + "\n".join(lines) + "\n\nTop shorts:\n" + "\n".join(top)


if __name__ == "__main__":
    print(report())
