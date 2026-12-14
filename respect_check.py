import json, os, re, time
import feedparser, requests

TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = os.environ["CHANNEL_ID"]
NITTER = [s.strip() for s in os.environ.get(
    "NITTER_INSTANCES", "nitter.mie.foundation").split(",")]

# ====== اختر وش ينشر ======
POST_VIDEOS = True   # تغريدات فيها فيديو
POST_PHOTOS = True   # تغريدات فيها صور
POST_TEXT = False    # تغريدات نص بس
# ==========================

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0 Safari/537.36"),
    "Accept": "application/rss+xml, application/xml, text/xml, */*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def kind(html):
    h = html.lower()
    if "<video" in h or "amplify_video" in h or "ext_tw_video" in h:
        return "video"
    if "media%2f" in h or "/pic/media" in h or "tweet_video_thumb" in h:
        return "photo"
    return "text"


def wanted(k):
    return {"video": POST_VIDEOS, "photo": POST_PHOTOS, "text": POST_TEXT}[k]


def parse(content):
    feed = feedparser.parse(content)
    items = []
    for e in feed.entries:
        m = re.search(r"/status/(\d+)", e.get("link", ""))
        if m:
            body = e.get("summary", "") + e.get("description", "")
            items.append((m.group(1), wanted(kind(body))))
    if items or feed.feed:
        return items
    return None


def fetch(user):
    urls = [f"https://fxtwitter.com/{user}/feed.xml",
            f"https://fxtwitter.com/{user}/media.xml",
            f"https://fxtwitter.com/{user}/feed.atom.xml",
            f"https://fxtwitter.com/{user}/feed.xml?count=40"]
    urls += [f"https://{h}/{user}/rss" for h in NITTER]
    for url in urls:
        host = url.split("/")[2]
        try:
            r = requests.get(url, timeout=20, headers=HEADERS)
            print(user, url.split("/", 3)[3], r.status_code)
            if r.status_code != 200:
                print("  body:", r.text[:150].replace("\n", " "))
                continue
            items = parse(r.content)
            if items is not None:
                print(f"  {user}: {len(items)} items from {host}")
                return items
        except Exception as ex:
            print(f"{user} failed on {host}: {ex}")
    return None


def send(text):
    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      data={"chat_id": CHANNEL, "text": text}, timeout=20)
    print("send:", r.status_code, r.text[:120])
    return r.ok


accounts = [l.strip().lstrip("@")
            for l in open("respect_accounts.txt", encoding="utf-8")
            if l.strip() and not l.startswith("#")]
seen = json.load(open("seen.json")) if os.path.exists("seen.json") else {}

for user in accounts:
    items = fetch(user)
    if items is None:
        print(f"{user}: no source worked")
        continue
    key = user.lower()
    if key not in seen:  # أول مرة: نسجل القديم بدون نشر
        seen[key] = [i for i, _ in items][:100]
        continue
    new = [(i, v) for i, v in items if i not in seen[key]]
    for tid, video in sorted(new, key=lambda x: int(x[0])):
        if video and not send(f"https://x.com/{user}/status/{tid}"):
            break  # فشل الارسال: نوقف ونعيد المحاولة بعدين
        seen[key].append(tid)  # نسجل الكل (حتى غير الفيديو) عشان ما يتكرر
        if video:
            time.sleep(1)
    seen[key] = seen[key][-100:]

json.dump(seen, open("seen.json", "w"), indent=1)
