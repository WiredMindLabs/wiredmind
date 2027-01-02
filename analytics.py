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


def live():
    """Real-time counters (Analytics lags 1-3 days): channel totals and every short's views/likes/comments."""
    yt = publish._yt()
    ch = yt.channels().list(part="statistics,contentDetails", mine=True).execute()["items"][0]
    up = ch["contentDetails"]["relatedPlaylists"]["uploads"]
    ids = [i["contentDetails"]["videoId"] for i in yt.playlistItems().list(part="contentDetails", playlistId=up, maxResults=50).execute()["items"]]
    vs = yt.videos().list(part="snippet,statistics", id=",".join(ids)).execute()["items"] if ids else []
    vs.sort(key=lambda v: -int(v["statistics"].get("viewCount", 0)))
    st = ch["statistics"]
    return (f"Channel: {st.get('subscriberCount')} subscribers, {st.get('viewCount')} views, {st.get('videoCount')} videos\n" +
            "\n".join(f"{v['statistics'].get('viewCount', 0)} views, {v['statistics'].get('likeCount', 0)} likes: {v['snippet']['title'].replace(' #shorts', '')}"
                      for v in vs[:8]))


def daily():
    """The morning report sent to Telegram by the tick loop."""
    text = "📊 <b>Daily report</b>\n" + live()
    try:
        r = report(7)
        if "views avg" in r: text += "\n\n" + r
    except Exception as e:
        text += f"\n(analytics not available yet: {str(e)[:80]})"
    return text


if __name__ == "__main__":
    print(report())
