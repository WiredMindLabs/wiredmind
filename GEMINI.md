# Wired Mind: maintenance guide

This file is read automatically by Gemini CLI (and is the handbook for any person or AI working on this repo).
The channel runs itself on GitHub Actions. The owner only taps Approve / Reject / Redo in Telegram.

## Rules that must never be broken

1. **Nothing is published without the owner's approval.** Only queue entries with `status: "approved"` (set by the owner's tap) are ever posted. Never add auto-approve, timeouts that approve, or test posts.
2. **Facts come only from sources.** Electronics facts come from the IoT Visualized data (datasheet-referenced). Engineering facts come from `data/eng_facts/*.json` (Wikipedia, with URLs). Everyday uses come from `data/uses.json` (Wikipedia quotes). The writer (Gemini) may reword, never add. Keep the two checks in `writer.py` (number check + claim/clarity check).
3. **Free tiers only.** GitHub Actions (public repo), Gemini API free tier, Kokoro TTS, CC0 music. Don't add paid services.
4. **Anonymity.** Never commit anything that names the owner, their personal accounts, or local file paths. Secrets live only in GitHub Actions secrets and local `*.env` files (gitignored).
5. **No attribution lines** (no "Co-Authored-By" or AI credits) in commits.

## How it works

| Time (IST) | Workflow | What happens |
|---|---|---|
| 07:00 and 19:00 | `produce.yml` | `run.py plan auto`: tops the buffer up to `BUFFER` (15) shorts made but not yet posted, at most `MAX_PER_RUN` (8) per run. One machine per short: Gemini writes (`writer.py`), `render.py` renders, `review.py` sends to Telegram |
| every ~15-60 min | `tick.yml` | `run.py tick`: reads Telegram taps; at a posting slot (`SLOTS` variable) posts the oldest approved item (`publish.py`) |
| Sat 09:00 | `longform.yml` | `run.py long`: a ~5 min 16:9 deep dive, uploaded to YouTube as private; approval makes it public |

Repository variables (Settings > Secrets and variables > Actions > Variables): `BUFFER` (shorts kept ready), `MAX_PER_RUN`, `SLOTS` (posting times; one approved short per slot) (e.g. `08:00,13:00,18:30`), `PLATFORMS` (default `youtube,instagram`).

### Files
- `topics.py`: topic sources. Formats: `pin trap`, `never do this` (electronics), `how it works` (`data/uses.json`), `engineering` (`data/eng_models.json` + `data/eng_facts/`). `next_topics()` sets the rotation. Used topics are in `state/used.json`.
- `writer.py`: Gemini prompts and checks. `write()` for shorts, `write_long()` for deep dives. Falls back across free models in `MODELS` when one is rate-limited.
- `render.py`: Kokoro voice per beat, then the page (`stage/stage.html` for electronics, `stage/eng.html` for engineering) is rendered frame by frame in headless Chrome, then ffmpeg. `audio.py` mixes voice, CC0 music (ducked) and synthesised SFX to -14 LUFS. `specs.py` checks each file against YouTube / Instagram / X upload rules.
- `review.py`: Telegram bot (only the owner's chat ID is obeyed). `publish.py`: YouTube, Instagram (resumable Reels upload), X (OAuth2; the rotating refresh token is stored encrypted in `state/x_token.enc` with `STATE_KEY`).
- `state/queue.json`: every item and its status: `pending`, `approved`, `rejected`, `redo`, `replaced`, `posted`.

## Common jobs

**Add an engineering subject**
1. Find a public-domain model, e.g. in https://github.com/nasa/NASA-3D-Resources (`.glb`). Smithsonian Open Access (CC0) also works.
2. Add it to `data/eng_models.json`: `url` (raw .glb link), `wiki` (Wikipedia article title), `kind` (`rocket`, `rover`, `spacecraft`, `aircraft`), and `rig`:
   `upright` (stand its longest axis up), `slices` (number of height sections for spread/drop), `groups` (name -> regex over node names, for named parts like rotors), `plume` (exhaust length).
3. Run `python facts_eng.py <id>` to fetch facts into `data/eng_facts/<id>.json`. Read them: drop anything garbled.
4. Preview stills locally (no upload): write a small spec like `shorts_local/test-saturn.json` and run `STILLS=1,5,9 python render.py shorts_local/<file>.json`, then look at `out/<id>/still_*.png`.
5. Commit. Topics appear automatically (`eng:<id>:<angle>`; angles per kind are in `topics.py` `ANGLES`).

**Find more everyday uses automatically**: `python uses_build.py` (Gemini names each part's Wikipedia article, picks everyday sentences, keeps only verbatim quotes that a judge confirms are true for that kind of part; progress is cached in `data/uses_cache.json`). Read the new entries and delete weak ones.

**Add an everyday use ("how it works")**: add an entry to `data/uses.json` with a quote copied exactly from the Wikipedia article and its URL. Only parts that have a page on IoT Visualized.

**Change how many shorts or when they post**: edit the `DAILY_COUNT` / `SLOTS` variables (no code change). YouTube API quota allows about 6 uploads a day.

**A job failed**: the Telegram message has the log link. Typical causes: Gemini rate limit (it retries other free models; if all fail, it skips that topic and tries again next night), an expired token (see below), a model URL that moved.

**Tokens**
- YouTube: `YT_TOKEN` secret = contents of `token_youtube.json` (made by `yt_auth.py`). If Google revokes it, rerun `python yt_auth.py` locally and update the secret.
- Instagram: `IG_TOKEN` is a system-user token that does not expire. `IG_USER_ID` is the Instagram business account id.
- X: not posted to. X dropped its free API plan (pay per post); to turn it back on, buy credits in the X developer console and set `PLATFORMS` to `youtube,instagram,x`. Secrets `X_CLIENT_ID`, `X_CLIENT_SECRET`, `X_REFRESH_TOKEN` are kept.
- Set secrets from a bash shell: `gh secret set NAME -R WiredMindLabs/wiredmind --body "$VALUE"` (PowerShell piping corrupts values).

## The engineering animation engine (`stage/eng.html`)

Each beat in a spec has a `do` list of one-key actions. Values persist until a later beat changes them and animate in over `dur` seconds (default 1.2).

| Action | Meaning |
|---|---|
| `{"env": "studio"\|"space"\|"sky"}` | background (space adds a starfield) |
| `{"cam": {"target": G, "dist": 0.5-3, "az": deg, "el": deg, "follow": bool}}` | camera shot framing group G |
| `{"explode": 0-1.2}` | exploded view |
| `{"spread": 0-1.5}` | pull height sections apart |
| `{"drop": N}` | lowest N sections fall away (staging) |
| `{"ghost": G\|null}` | x-ray: all but G become glass |
| `{"callout": {"group": G, "text": "", "note": ""}}` | label on a part (this beat only) |
| `{"spin": {"group": G, "axis": "y", "rpm": 300}}` | spin a named part |
| `{"clip": i}` | play the model's own animation clip i |
| `{"exhaust": 0-1}`, `{"shake": 0-1}`, `{"lift": 0\|1}` | rocket launch effects |
| `{"ruler": 0\|1}`, `{"ruler_label": ""}`, `{"ruler_note": ""}` | height ruler |

Groups: `all`, `slice0..sliceN-1` (height sections from the bottom, not guaranteed to be real stages), plus named groups from the rig.
Beats may also have `head` (headline, `<em>` for the gold word), `cards` (numbers count up), `chapter` (long videos), `end` (follow card).
Set `"aspect": "16:9"` in a spec for landscape; `"long": true` makes it a long video.

## Ideas not built yet
- More subjects: Space Shuttle parts (external tank, boosters are separate NASA files), Hubble, ISS, Apollo LM, Voyager, X-57, Global Hawk.
- Smithsonian CC0 aircraft/cars (3d.si.edu) for non-space engineering.
- Affiliate links in descriptions (add a `links` map per part/topic and append in `publish.text_for`).
- Thumbnails for long videos: render a still with a big headline and call `thumbnails().set` (needs a phone-verified channel).
