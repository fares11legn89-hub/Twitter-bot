import json, os, re, time
import feedparser, requests

TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = os.environ["CHANNEL_ID"]
NITTER = [s.strip() for s in os.environ.get(
    "NITTER_INSTANCES", "nitter.net,nitter.privacydev.net,nitter.poast.org").split(",")]


def fetch_ids(user):
    for host in NITTER:
        try:
            r = requests.get(f"https://{host}/{user}/rss", timeout=15)
            if r.status_code != 200:
                continue
            feed = feedparser.parse(r.content)
            ids = [m.group(1) for e in feed.entries
                   if (m := re.search(r"/status/(\d+)", e.get("link", "")))]
            if ids or feed.feed:
                return ids
        except Exception as ex:
            print(f"{user} failed on {host}: {ex}")
    return None


def send(text):
    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      data={"chat_id": CHANNEL, "text": text}, timeout=20)
    print("send:", r.status_code, r.text[:120])
    return r.ok


accounts = [l.strip().lstrip("@") for l in open("accounts.txt", encoding="utf-8")
            if l.strip() and not l.startswith("#")]
seen = json.load(open("seen.json")) if os.path.exists("seen.json") else {}

for user in accounts:
    ids = fetch_ids(user)
    if ids is None:
        print(f"{user}: no source worked")
        continue
    key = user.lower()
    if key not in seen:  # first time: remember old tweets, post nothing
        seen[key] = ids[:100]
        continue
    for tid in sorted((i for i in ids if i not in seen[key]), key=int):
        if not send(f"https://x.com/{user}/status/{tid}"):
            break
        seen[key].append(tid)
        time.sleep(1)
    seen[key] = seen[key][-100:]

json.dump(seen, open("seen.json", "w"), indent=1)
