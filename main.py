"""Her gün bir bilimsel kavram: metin -> ses -> dikey video -> YouTube (19:00 TSİ)."""
import asyncio, datetime as dt, json, os, subprocess, sys, tempfile, textwrap, time
import urllib.error, urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont

HISTORY = Path("history.json")
TR = ZoneInfo("Europe/Istanbul")
MODEL = os.getenv("MODEL", "gemini-3.8-flash")
VOICE = os.getenv("VOICE", "tr-TR-AhmetNeural")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

def write_script(used):
    prompt = f"""Türkçe, yaklaşık 60 saniyelik bir YouTube Shorts metni yaz: tek bir bilimsel kavram.
Yalnızca kesin bilinen, ders kitabı düzeyinde doğru bilgiler kullan. Somut bir örnek ver.
Daha önce işlenenleri tekrar etme: {", ".join(used) or "yok"}
Sadece JSON döndür: {{"concept": "...", "title": "en fazla 90 karakter", "description": "2 cümle",
"tags": ["..."], "scenes": ["6 ila 8 kısa sahne, toplam 120-150 kelime"]}}"""
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
        data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": os.environ["GEMINI_API_KEY"]})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                parts = json.load(r)["candidates"][0]["content"]["parts"]
            break
        except (urllib.error.URLError, TimeoutError) as e:
            code = getattr(e, "code", None)
            if attempt == 4 or code not in (None, 429, 500, 502, 503, 504):
                raise
            time.sleep(30 * 2 ** attempt)
    text = "".join(x.get("text", "") for x in parts if not x.get("thought"))
    return json.loads(text[text.find("{"): text.rfind("}") + 1])

def slide(concept, body, path):
    img = Image.new("RGB", (1080, 1920), (14, 20, 38))
    d = ImageDraw.Draw(img)
    def block(text, size, y, width, color):
        d.multiline_text((540, y), textwrap.fill(text, width), font=ImageFont.truetype(FONT, size),
                         fill=color, anchor="ma", align="center", spacing=24)
    block(concept, 68, 260, 22, (255, 200, 70))
    block(body, 58, 700, 26, (240, 244, 255))
    img.save(path)

def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *map(str, args)], check=True)

async def speak(text, path):
    import edge_tts
    await edge_tts.Communicate(text, VOICE).save(str(path))

def make_video(data, out, tmp):
    parts = []
    for i, scene in enumerate(data["scenes"]):
        png, mp3, mp4 = tmp / f"{i}.png", tmp / f"{i}.mp3", tmp / f"{i}.mp4"
        slide(data["concept"], scene, png)
        asyncio.run(speak(scene, mp3))
        ffmpeg("-loop", 1, "-framerate", 30, "-i", png, "-i", mp3, "-c:v", "libx264",
               "-tune", "stillimage", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", 48000,
               "-ac", 2, "-shortest", mp4)
        parts.append(mp4)
    listing = tmp / "list.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in parts))
    ffmpeg("-f", "concat", "-safe", 0, "-i", listing, "-c", "copy", out)

def upload(data, video, test):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    creds = Credentials(None, refresh_token=os.environ["YT_REFRESH_TOKEN"],
                        client_id=os.environ["YT_CLIENT_ID"],
                        client_secret=os.environ["YT_CLIENT_SECRET"],
                        token_uri="https://oauth2.googleapis.com/token")
    status = {"privacyStatus": "private", "selfDeclaredMadeForKids": False,
              "containsSyntheticMedia": False}
    now = dt.datetime.now(TR)
    at = now.replace(hour=19, minute=0, second=0, microsecond=0)
    if not test:
        if at > now + dt.timedelta(minutes=5):
            status["publishAt"] = at.isoformat()
        else:
            status["privacyStatus"] = "public"
    body = {"snippet": {"title": data["title"][:100], "description": data["description"] + "\n\n#Shorts #bilim",
                        "tags": data["tags"][:10], "categoryId": "27", "defaultLanguage": "tr"},
            "status": status,
            "paidProductPlacementDetails": {"hasPaidProductPlacement": False}}
    yt = build("youtube", "v3", credentials=creds)
    req = yt.videos().insert(part="snippet,status,paidProductPlacementDetails", body=body,
                             media_body=MediaFileUpload(str(video), resumable=True))
    res = None
    while res is None:
        _, res = req.next_chunk(num_retries=5)
    print("Yüklendi: https://youtu.be/" + res["id"])

def main():
    test = os.getenv("TEST_MODE") == "true"
    history = json.loads(HISTORY.read_text()) if HISTORY.exists() else []
    today = dt.datetime.now(TR).date().isoformat()
    if not test and any(h["date"] == today for h in history):
        sys.exit(print("Bugünün videosu zaten yüklendi."))
    data = write_script([h["concept"] for h in history])
    with tempfile.TemporaryDirectory() as d:
        video = Path(d) / "video.mp4"
        make_video(data, video, Path(d))
        upload(data, video, test)
    if not test:
        history.append({"date": today, "concept": data["concept"]})
        HISTORY.write_text(json.dumps(history, ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
