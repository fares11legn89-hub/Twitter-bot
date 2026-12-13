import json, os, re, time
import feedparser, requests

TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = os.environ["CHANNEL_ID"]
NITTER = [s.strip() for s in os.environ.get(
    "NITTER_INSTANCES", "nitter.net,nitter.privacydev.net,nitter.poast.org").split(",")]


# ====== اختر وش ينشر ======
POST_VIDEOS = True   # تغريدات فيها فيديو
POST_PHOTOS = True   # تغريدات فيها صور
POST_TEXT = False    # تغريدات نص بس (بدون صور او فيديو)
# ===========================


def kind(html):
    h = html.lower()
    if "<video" in h or "amplify_video" in h or "ext_tw_video" in h:
        return "video"
    if "media%2f" in h or "/pic/media" in h or "tweet_video_thumb" in h:
        return "photo"
    return "text"


def wanted(k):
    return {"video": POST_VIDEOS, "photo": POST_PHOTOS, "text": POST_TEXT}[k]


def fetch(user):
    """يرجع قائمة (رقم التغريدة، فيها فيديو؟) أو None لو فشل."""
    for host in NITTER:
        try:
            r = requests.get(f"https://{host}/{user}/rss", timeout=15)
            if r.status_code != 200:
                continue
            feed = feedparser.parse(r.content)
            items = []
            for e in feed.entries:
                m = re.search(r"/status/(\d+)", e.get("link", ""))
                if m:
                    body = e.get("summary", "") + e.get("description", "")
                    items.append((m.group(1), wanted(kind(body))))
            if items or feed.feed:
                return items
        except Exception as ex:
            print(f"{user} failed on {host}: {ex}")
    return None


def send(text):
    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      data={"chat_id": CHANNEL, "text": text}, timeout=20)
    print("send:", r.status_code, r.text[:120])
    return r.ok


accounts = [l.strip().lstrip("@") for l in open("respect_accounts.txt", encoding="utf-8")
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
