import json, os, re, subprocess, time, tempfile
import feedparser, requests

TOKEN = os.environ["BOT_TOKEN"]
CHANNEL = os.environ["CHANNEL_ID"]
NITTER = [s.strip() for s in os.environ.get(
    "NITTER_INSTANCES", "nitter.mie.foundation").split(",")]

# ====== اختر وش ينشر ======
POST_VIDEOS = True   # تغريدات فيها فيديو
POST_PHOTOS = True   # تغريدات فيها صور
POST_TEXT = False    # تغريدات نص بس
MAX_SENDS_PER_RUN = 5  # أقصى عدد رسائل في التشغيل الواحد
# ==========================

MAX_VIDEO_BYTES = 49 * 1024 * 1024       # حد تيليجرام للبوتات
MAX_DOWNLOAD_BYTES = 300 * 1024 * 1024   # أكبر مقطع نحمّله

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0 Safari/537.36"),
    "Accept": "application/rss+xml, application/xml, text/xml, */*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def parse(content):
    feed = feedparser.parse(content)
    ids = []
    for e in feed.entries:
        m = re.search(r"/status/(\d+)", e.get("link", ""))
        if m:
            ids.append(m.group(1))
    if ids or feed.feed:
        return ids
    return None


def fetch(user):
    urls = [f"https://fxtwitter.com/{user}/feed.xml",
            f"https://fxtwitter.com/{user}/media.xml",
            f"https://fxtwitter.com/{user}/feed.atom.xml"]
    urls += [f"https://{h}/{user}/rss" for h in NITTER]
    for url in urls:
        host = url.split("/")[2]
        try:
            r = requests.get(url, timeout=20, headers=HEADERS)
            print(user, url.split("/", 3)[3], r.status_code)
            if r.status_code != 200:
                continue
            ids = parse(r.content)
            if ids is not None:
                print(f"  {user}: {len(ids)} items from {host}")
                return ids
        except Exception as ex:
            print(f"{user} failed on {host}: {ex}")
    return None


def api_tweet(user, tid):
    try:
        r = requests.get(f"https://api.fxtwitter.com/{user}/status/{tid}",
                         timeout=20, headers=HEADERS)
        print("api", tid, r.status_code)
        if r.status_code != 200:
            return None
        return r.json().get("tweet")
    except Exception as ex:
        print("api failed", tid, ex)
        return None


def clean(text):
    text = re.sub(r"https?://t\.co/\S+", "", text or "").strip()
    return text[:1000]  # حد تيليجرام للعنوان 1024


def tg(method, **kw):
    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/{method}",
                      timeout=300, **kw)
    print(method, r.status_code, r.text[:80])
    return r.ok


def download(url):
    path = tempfile.mktemp(suffix=".mp4")
    size = 0
    ok = True
    try:
        with requests.get(url, stream=True, timeout=60, headers=HEADERS) as r:
            if r.status_code != 200:
                return None
            with open(path, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    size += len(chunk)
                    if size > MAX_DOWNLOAD_BYTES:
                        ok = False
                        break
                    f.write(chunk)
    except Exception as ex:
        print("download failed", ex)
        ok = False
    if not ok:
        if os.path.exists(path):
            os.remove(path)
        return None
    return path


def duration(path):
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, timeout=60).stdout
        return float(out.strip())
    except Exception:
        return 0


def prepare(path):
    """يرجع مقطع حجمه ضمن حد تيليجرام (يضغطه لو لزم) أو None"""
    if os.path.getsize(path) <= MAX_VIDEO_BYTES:
        return path
    dur = duration(path)
    if dur <= 0:
        return None
    vbr = int(45 * 1024 * 1024 * 8 / dur) - 96000
    if vbr < 150000:  # المقطع طويل جدا والجودة بتنهار
        print("video too long to compress:", int(dur), "s")
        return None
    out = path + ".small.mp4"
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", path, "-c:v", "libx264",
             "-b:v", str(vbr), "-maxrate", str(vbr),
             "-bufsize", str(vbr * 2), "-preset", "veryfast",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
             "-movflags", "+faststart", out],
            check=True, capture_output=True, timeout=900)
    except Exception as ex:
        print("ffmpeg failed", ex)
        return None
    if os.path.exists(out) and os.path.getsize(out) <= MAX_VIDEO_BYTES:
        return out
    return None


def post_tweet(user, tid, tweet):
    """True = انرسل، False = فشل الارسال، None = تم تخطيه"""
    media = tweet.get("media") or {}
    videos = media.get("videos") or []
    photos = media.get("photos") or []
    caption = clean(tweet.get("text"))
    link = f"https://x.com/{user}/status/{tid}"

    if videos and POST_VIDEOS:
        path = download(videos[0].get("url", ""))
        if path:
            ready = prepare(path)
            try:
                if ready:
                    with open(ready, "rb") as f:
                        return tg("sendVideo",
                                  data={"chat_id": CHANNEL,
                                        "caption": caption,
                                        "supports_streaming": "true"},
                                  files={"video": f})
            finally:
                for p in {path, ready}:
                    if p and os.path.exists(p):
                        os.remove(p)
        # طويل جدا او فشل التحميل: نرسل الرابط بدل ما نفوّته
        return tg("sendMessage",
                  data={"chat_id": CHANNEL, "text": f"{caption}\n{link}"})

    if photos and POST_PHOTOS:
        if len(photos) == 1:
            return tg("sendPhoto",
                      data={"chat_id": CHANNEL, "caption": caption,
                            "photo": photos[0]["url"]})
        group = [{"type": "photo", "media": p["url"],
                  "caption": caption if i == 0 else ""}
                 for i, p in enumerate(photos[:10])]
        return tg("sendMediaGroup",
                  data={"chat_id": CHANNEL, "media": json.dumps(group)})

    if POST_TEXT and not videos and not photos:
        return tg("sendMessage",
                  data={"chat_id": CHANNEL, "text": f"{caption}\n{link}"})
    return None


accounts = [l.strip().lstrip("@")
            for l in open("respect_accounts.txt", encoding="utf-8")
            if l.strip() and not l.startswith("#")]
seen = json.load(open("seen.json")) if os.path.exists("seen.json") else {}
sent_count = 0

for user in accounts:
    ids = fetch(user)
    if ids is None:
        print(f"{user}: no source worked")
        continue
    key = user.lower()
    if key not in seen:  # أول مرة: نسجل القديم بدون نشر
        seen[key] = ids[:100]
        continue
    last = max((int(x) for x in seen[key]), default=0)
    new = sorted((i for i in ids if int(i) > last), key=int)
    for tid in new:
        if sent_count >= MAX_SENDS_PER_RUN:
            break
        tweet = api_tweet(user, tid)
        if tweet is None:
            break  # نعيد المحاولة بالتشغيل الجاي
        res = post_tweet(user, tid, tweet)
        if res is False:
            break  # فشل الارسال: نعيد المحاولة بعدين
        if res:
            sent_count += 1
            time.sleep(3)
        seen[key].append(tid)
    seen[key] = seen[key][-100:]

json.dump(seen, open("seen.json", "w"), indent=1)
