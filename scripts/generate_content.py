#!/usr/bin/env python3
"""
Automated free pediatrics content generator pipeline:
1. Fetches trending pediatrics topics from free RSS feeds (Google News Arabic, HealthyChildren/AAP, WHO).
2. Saves latest trends to data/trends.json.
3. Picks an enabled scheduled task from data/tasks.json.
4. Drafts an Arabic educational post (Gemini API / Groq API if secret configured, else curated fallback).
5. Renders a crisp Arabic visual card (1080x1350 PNG) and optional short vertical reel (1080x1920 MP4 via Edge TTS + FFmpeg).
6. Saves the post and attachment metadata into data/posts.json with status="ready" for manual review & publishing.
"""

import asyncio
import datetime as dt
import html
import json
import os
import random
import re
import subprocess
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_card import render_post_card  # noqa: E402

DATA_DIR = ROOT / "data"
MEDIA_IMG_DIR = ROOT / "media" / "images"
MEDIA_VID_DIR = ROOT / "media" / "videos"

CURATED_FALLBACKS = [
    {
        "title": "متى تكون حرارة الطفل طبيعية ومتى تتطلب زيارة الطبيب؟",
        "category": "الحمى والأطفال",
        "bullets": [
            "ارتفاع الحرارة دليل على استجابة المناعة وليس مرضاً بحد ذاته.",
            "للرضع أقل من 3 أشهر: أي حرارة ≥ 38°م تستدعي تقييماً طبياً فورياً.",
            "راقبي نشاط الطفل وشربه للسوائل أكثر من الرقم وحده.",
            "تجنبي الكمادات بالماء المثلج أو الكحول؛ اكتفي بملابس خفيفة وماء فاتر."
        ],
        "caption": (
            "ارتفاع حرارة الطفل من أكثر ما يُقلق الأمهات، لكن الرقم وحده لا يحكي القصة كاملة.\n\n"
            "• عند الرضّع أقل من 3 أشهر: أي حرارة 38°م فأكثر تستلزم فحصاً طبياً سريعاً.\n"
            "• عند الأكبر سناً: راقبي النشاط، البكاء، تقبّل السوائل، ووتيرة التنفس.\n"
            "• أعطي الطفل خافض الحرارة بالجرعة المناسبة لوزنه (وليس عمره فقط) وبعد استشارة الطبيب أو الصيدلي.\n\n"
            "تذكّري دائماً: لا يُستخدم الكحول أو الماء المثلج لخفض الحرارة."
        ),
        "source_name": "الأكاديمية الأمريكية لطب الأطفال (AAP)",
        "source_url": "https://www.healthychildren.org"
    },
    {
        "title": "4 قواعد ذهبية لإدخال الطعام للرضيع في الشهر السادس",
        "category": "تغذية الرضع",
        "bullets": [
            "ابدئي بوجبة واحدة يومياً بعد جلسة رضاعة خفيفة ليكون الطفل مرتاحاً.",
            "قدّمي صنفاً واحداً جديداً كل 3 أيام لملاحظة أي حساسية مبكراً.",
            "ممنوع العسل والملح والسكر المضاف قبل إتمام العام الأول.",
            "قوام الطعام يُتدرج من المهروس الناعم إلى القطع اللينة المناسبة لسنّه."
        ],
        "caption": (
            "بداية الطعام التكميلي مرحلة جميلة لكنها تحتاج تدرجاً وهدوءاً.\n\n"
            "أهم علامات جاهزية الرضيع (غالباً حول الشهر السادس):\n"
            "1. الجلوس بدعم خفيف وثبات الرأس والرقبة.\n"
            "2. إبداء اهتمام واضح بالطعام عند مائدة الأسرة.\n"
            "3. اختفاء منعكس دفع الطعام باللسان للخارج.\n\n"
            "ملاحظة طبية مهمة: تجنبي العسل تماماً قبل عمر السنة، واجعلي الحليب هو الغذاء الأساسي طوال السنة الأولى."
        ),
        "source_name": "منظمة الصحة العالمية (WHO)",
        "source_url": "https://www.who.int"
    },
    {
        "title": "النوم الآمن للرضيع: خطوات بسيطة تحمي طفلك يومياً",
        "category": "حديثو الولادة",
        "bullets": [
            "نوم الرضيع يكون دائماً على ظهره في كل قيلولة وفي الليل.",
            "استخدمي فراشاً ثابتاً ومسطحاً خالياً من الوسائد والبطانيات الثقيلة.",
            "الأفضل أن ينام الرضيع في غرفتك لكن في سرير مستقل خاص به.",
            "تجنبي تدفئة الغرفة المفرطة أو التدخين بالقرب من الطفل."
        ],
        "caption": (
            "سؤال يتكرر يومياً في العيادة: ما هي الوضعية الأكثر أماناً لنوم الرضيع؟\n\n"
            "القاعدة الذهبية واضحة ومعتمدة عالمياً:\n"
            "• على الظهر دائماً.\n"
            "• على سطح ثابت ومسطح.\n"
            "• سرير خالٍ من الوسائد، الألعاب، أو الواقيات القماشية.\n"
            "• مشاركة الغرفة لا مشاركة نفس السرير خلال الأشهر الأولى.\n\n"
            "بخطوات بسيطة تمنحين طفلك نوماً آمناً وهادئاً."
        ),
        "source_name": "الأكاديمية الأمريكية لطب الأطفال (AAP)",
        "source_url": "https://www.healthychildren.org"
    },
    {
        "title": "فيتامين د للأطفال: لماذا لا يكفي التعرض للشمس وحده؟",
        "category": "الوقاية والفيتامينات",
        "bullets": [
            "ضروري لبناء العظام والأسنان ودعم مناعة الطفل في سنوات النمو.",
            "حليب الأم غذاء ممتاز لكنه لا يحتوي عادةً على كمية كافية من فيتامين د.",
            "الجرعة اليومية الوقائية يحددها طبيب الأطفال حسب عمر الطفل.",
            "الانتظام اليومي أهم بكثير من الجرعات المتقطعة غير المدروسة."
        ],
        "caption": (
            "كثير من الأهل يظنون أن بضع دقائق في الشمس تكفي لإمداد الرضيع بفيتامين د، لكن الواقع الطبي مختلف.\n\n"
            "• في السنة الأولى يحتاج أغلب الرضع إلى مكمل فيتامين د اليومي بالجرعة التي يقررها الطبيب.\n"
            "• لا يُنصح بإعطاء جرعات عشوائية أو عالية دون وصفة طبية.\n"
            "• اسألي طبيب طفلك في الزيارة الدورية القادمة للتأكد من ملاءمة الجرعة لعمره."
        ),
        "source_name": "منظمة الصحة العالمية (WHO)",
        "source_url": "https://www.who.int"
    }
]


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def clean_html(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def fetch_trends(query: str = "طب الأطفال صحة الطفل") -> List[Dict]:
    """Fetch recent pediatrics topics from free public RSS feeds."""
    items: List[Dict] = []
    encoded_q = urllib.parse.quote(query)
    feeds = [
        ("أخبار طب الأطفال", f"https://news.google.com/rss/search?q={encoded_q}&hl=ar&gl=DZ&ceid=DZ:ar"),
        ("HealthyChildren (AAP)", "https://www.healthychildren.org/English/Pages/default.aspx"),
        ("WHO News", "https://www.who.int/rss-feeds/news-english.xml"),
    ]
    headers = {"User-Agent": "Mozilla/5.0 (compatible; PediatrieContentStudio/1.0)"}

    for source_name, url in feeds:
        if "default.aspx" in url:
            continue
        try:
            res = requests.get(url, headers=headers, timeout=10)
            if not res.ok:
                continue
            root = ET.fromstring(res.content)
            for elem in root.findall(".//item")[:5]:
                title = clean_html(elem.findtext("title", ""))
                link = (elem.findtext("link", "") or "").strip()
                pub = (elem.findtext("pubDate", "") or "").strip()
                if title:
                    items.append({
                        "title": title,
                        "source": source_name,
                        "url": link,
                        "date": pub or dt.datetime.utcnow().isoformat()
                    })
        except Exception:
            continue

    if not items:
        today = dt.date.today().isoformat()
        items = [
            {
                "title": "التعامل الصحيح مع ارتفاع الحرارة عند الرضّع والأطفال",
                "source": "مرجع AAP",
                "url": "https://www.healthychildren.org",
                "date": today
            },
            {
                "title": "أخطاء شائعة في تغذية الرضيع بعد الشهر السادس",
                "source": "مرجع WHO",
                "url": "https://www.who.int",
                "date": today
            },
            {
                "title": "نصائح النوم الآمن للوقاية من مخاطر الرضّع",
                "source": "مرجع AAP",
                "url": "https://www.healthychildren.org",
                "date": today
            }
        ]
    return items[:10]


def draft_with_gemini(topic: str, task: Dict, settings: Dict) -> Optional[Dict]:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    prompt = f"""أنت مساعد تحريري لطبيب أطفال. اكتب منشوراً طبياً توعوياً موثوقاً ومختصراً باللغة العربية بناءً على الموضوع التالي:
الموضوع: {topic}
الفئة العمرية: {task.get('age_group', 'جميع الأعمار')}
النبرة المطلوبة: {settings.get('tone', 'عربية فصحى مبسطة وودودة')}

أرجع النتيجة بصيغة JSON فقط بدون أي نص خارجي أو علامات Markdown:
{{
  "title": "عنوان جذاب ومهني أقل من 12 كلمة",
  "category": "تصنيف قصير من كلمتين",
  "bullets": ["نقطة 1 مختصرة", "نقطة 2 مختصرة", "نقطة 3 مختصرة", "نقطة 4 مختصرة"],
  "caption": "نص المنشور الكامل جاهز للنسخ مع تنسيق واضح وتنبيه لطيف بعدم الاستغناء عن فحص الطبيب"
}}"""
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
    try:
        res = requests.post(
            url,
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=25,
        )
        if not res.ok:
            return None
        text = res.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
        data = json.loads(text)
        if data.get("title") and data.get("caption") and isinstance(data.get("bullets"), list):
            return data
    except Exception:
        return None
    return None


def draft_with_groq(topic: str, task: Dict, settings: Dict) -> Optional[Dict]:
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        return None
    prompt = f"""أنت مساعد تحريري لطبيب أطفال. اكتب منشوراً توعوياً موجزاً وموثوقاً بالعربية حول: {topic}
الفئة العمرية: {task.get('age_group', 'جميع الأعمار')}
النبرة: {settings.get('tone', 'عربية فصحى مبسطة وودودة')}
أعد JSON فقط بهذه المفاتيح: title, category, bullets (قائمة من 4 نقاط قصيرة), caption."""
    try:
        res = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": "llama-3.3-70b-versatile",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.5,
            },
            timeout=25,
        )
        if not res.ok:
            return None
        text = res.json()["choices"][0]["message"]["content"].strip()
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
        data = json.loads(text)
        if data.get("title") and data.get("caption") and isinstance(data.get("bullets"), list):
            return data
    except Exception:
        return None
    return None


async def _tts_edge(text: str, out_mp3: str, voices=None) -> bool:
    import edge_tts
    for voice in (voices or ["ar-DZ-IsmaelNeural", "ar-SA-HamedNeural", "ar-EG-SalmaNeural"]):
        try:
            communicate = edge_tts.Communicate(text, voice=voice)
            await communicate.save(out_mp3)
            if os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 1000:
                print(f"Edge TTS succeeded with voice: {voice}")
                return True
        except Exception as exc:
            print(f"Edge TTS failed with {voice}: {exc}")
    return False


def build_short_reel(cover_png: str, speech_text: str, out_mp4: str) -> bool:
    """Create a clean 9:16 MP4 video combining the vertical Arabic card and free Edge TTS voiceover."""
    tmp_mp3 = out_mp4.replace(".mp4", ".mp3")
    ok = asyncio.run(_tts_edge(speech_text, tmp_mp3))
    if not ok:
        print("TTS failed; falling back to image cover.")
        return False
    try:
        cmd = [
            "ffmpeg", "-y",
            "-loop", "1", "-i", cover_png,
            "-i", tmp_mp3,
            "-c:v", "libx264", "-tune", "stillimage",
            "-c:a", "aac", "-b:a", "128k",
            "-pix_fmt", "yuv420p",
            "-shortest",
            "-movflags", "+faststart",
            out_mp4
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        return os.path.exists(out_mp4)
    except Exception as exc:
        print(f"FFmpeg reel encoding failed: {exc}")
        return False
    finally:
        if os.path.exists(tmp_mp3):
            os.remove(tmp_mp3)


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-id", default="", help="Optional specific task ID to run")
    parser.add_argument("--media-type", default="", choices=["", "auto", "image", "video", "text"], help="Override media type")
    parser.add_argument("--voice-file", default="", help="Optional external voiceover file (e.g., from KasbahTTS/Colab)")
    args = parser.parse_args()

    settings = load_json(DATA_DIR / "settings.json", {})
    tasks = load_json(DATA_DIR / "tasks.json", [])
    posts = load_json(DATA_DIR / "posts.json", [])

    enabled_tasks = [t for t in tasks if t.get("enabled", True)]
    if not enabled_tasks:
        print("No enabled tasks found. Skipping generation.")
        return

    task = None
    if args.task_id:
        task = next((t for t in tasks if t.get("id") == args.task_id), None)
    if not task and args.media_type in ("video", "image", "text"):
        task = next((t for t in enabled_tasks if t.get("media_type") == args.media_type), None)
    if not task:
        # Rotate through enabled tasks deterministically by day-of-year.
        day_idx = dt.date.today().toordinal()
        task = enabled_tasks[day_idx % len(enabled_tasks)]

    print(f"Running task: {task.get('title')}")

    trends = fetch_trends(task.get("query", "طب الأطفال"))
    save_json(DATA_DIR / "trends.json", {
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "items": trends
    })

    chosen_trend = trends[0] if trends else {"title": task.get("query", "صحة الطفل"), "source": "بحث عام", "url": ""}

    # Try free LLM APIs if configured; otherwise fall back to curated high-quality medical templates.
    draft = draft_with_gemini(chosen_trend["title"], task, settings)
    if not draft:
        draft = draft_with_groq(chosen_trend["title"], task, settings)
    if not draft:
        existing_titles = {p.get("title") for p in posts}
        available = [c for c in CURATED_FALLBACKS if c["title"] not in existing_titles]
        draft = random.choice(available or CURATED_FALLBACKS)
        source_name = draft.get("source_name", chosen_trend.get("source", "مرجع طبي"))
        source_url = draft.get("source_url", chosen_trend.get("url", ""))
    else:
        source_name = chosen_trend.get("source", "أخبار طبية")
        source_url = chosen_trend.get("url", "")

    post_id = f"post-{dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    MEDIA_IMG_DIR.mkdir(parents=True, exist_ok=True)
    MEDIA_VID_DIR.mkdir(parents=True, exist_ok=True)

    override_media = args.media_type if args.media_type in ("image", "video", "text") else ""
    media_type = override_media or task.get("media_type", "image")
    media_rel_path = ""

    if media_type == "video":
        from render_reel_v45 import render_v45_reel
        cover_path = str(MEDIA_IMG_DIR / f"{post_id}-cover.png")
        render_post_card(
            output_path=cover_path,
            title=draft["title"],
            bullets=draft["bullets"],
            category=draft.get("category", "طب الأطفال"),
            clinic_name=settings.get("clinic_name", "استوديو طب الأطفال"),
            handle=settings.get("handle", ""),
            brand_color=settings.get("brand_color", "#0D6E6E"),
            cta=settings.get("cta", "احفظ الفيديو وشاركه"),
            size=(1080, 1920),
        )
        video_path = str(MEDIA_VID_DIR / f"{post_id}.mp4")
        qa_dir = os.environ.get("V45_QA_DIR", "") or None
        if render_v45_reel(
            title=draft["title"],
            bullets=draft["bullets"],
            category=draft.get("category", "طب الأطفال"),
            settings=settings,
            out_mp4=video_path,
            qa_dir=qa_dir,
            voice_file=args.voice_file or None,
        ):
            media_rel_path = f"media/videos/{post_id}.mp4"
        else:
            media_type = "image"
            media_rel_path = f"media/images/{post_id}-cover.png"
    elif media_type == "image":
        img_path = str(MEDIA_IMG_DIR / f"{post_id}.png")
        render_post_card(
            output_path=img_path,
            title=draft["title"],
            bullets=draft["bullets"],
            category=draft.get("category", "طب الأطفال"),
            clinic_name=settings.get("clinic_name", "استوديو طب الأطفال"),
            handle=settings.get("handle", ""),
            brand_color=settings.get("brand_color", "#0D6E6E"),
            cta=settings.get("cta", "احفظ المنشور وشاركه"),
            size=(1080, 1350),
        )
        media_rel_path = f"media/images/{post_id}.png"

    new_post = {
        "id": post_id,
        "task_id": task.get("id", ""),
        "title": draft["title"],
        "category": draft.get("category", "طب الأطفال"),
        "caption": draft["caption"],
        "hashtags": settings.get("hashtags", "#طب_الأطفال #صحة_طفلك"),
        "media_type": media_type,
        "media_path": media_rel_path,
        "status": "ready",
        "date": dt.date.today().isoformat(),
        "source_name": source_name,
        "source_url": source_url,
    }

    posts.insert(0, new_post)
    save_json(DATA_DIR / "posts.json", posts[:60])
    print(f"Created post {post_id} ({media_type}) -> {media_rel_path}")


if __name__ == "__main__":
    main()
