"""One-time YouTube authorisation: opens the browser, you pick the Wired Mind channel and click Allow.
Saves token_youtube.json (contains the refresh token; never commit it) and prints the connected channel."""
import json
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

HERE = Path(__file__).parent
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",      # upload shorts
    "https://www.googleapis.com/auth/youtube.readonly",    # confirm the channel, read view counts
    "https://www.googleapis.com/auth/yt-analytics.readonly",   # retention, swipe-away and traffic sources per short
    "https://www.googleapis.com/auth/youtube.force-ssl",   # post and pin the question comment under each short
]

flow = InstalledAppFlow.from_client_secrets_file(HERE / "client_secret.json", SCOPES)
creds = flow.run_local_server(port=0, prompt="consent", access_type="offline",
                              authorization_prompt_message="Opening your browser to authorise Wired Mind Uploader...",
                              success_message="Done. You can close this tab and go back to the chat.")
(HERE / "token_youtube.json").write_text(creds.to_json(), encoding="utf-8")

yt = build("youtube", "v3", credentials=creds)
ch = yt.channels().list(part="snippet,statistics", mine=True).execute()["items"][0]
print("CONNECTED:", ch["snippet"]["title"], "| handle:", ch["snippet"].get("customUrl"), "| subscribers:", ch["statistics"].get("subscriberCount"))
print("refresh token saved:", bool(json.loads(creds.to_json()).get("refresh_token")))
