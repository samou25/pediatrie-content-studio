#!/usr/bin/env python3
"""
pédiatrie v4.5 — Automated Branded Talking-Doctor Arabic Pediatrics Reel Engine.
Produces 1080x1920 @ 30fps (plus optional 720x1280 mobile copy) fully automatically:
- Fixed top-left circular clinic logo (assets/brand/logo_circle.png)
- Top-center lip-synced female doctor avatar (custom PNG visemes if added, else expressive SVG avatar)
- Pure-voice 15 Hz phonetic+energy lip-sync & 24-bar EQ computed BEFORE SFX mixing
- Female Arabic neural voiceover (default: ar-EG-SalmaNeural, configurable in settings.json)
- Editing-only studio SFX (zero background music)
- Word-by-word kinetic Cairo captions + diagonal stingers + dynamic assets/sprites/ loader
- Personal closing Doctor Outro scene (Scene 9) with interactive cursor clicking Follow!
"""
import asyncio
import base64
import json
import math
import os
import subprocess
import tempfile
import time
import wave
from pathlib import Path
from typing import Dict, List, Optional

import edge_tts
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SPRITES_DIR = ROOT / "assets" / "sprites"
BRAND_DIR = ROOT / "assets" / "brand"

FPS = 30
W, H = 1080, 1920
SR = 44100


def _data_uri(path: Path, mime: str = "image/png") -> str:
    if not path.exists():
        return ""
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _write_wav(path: Path, samples: np.ndarray) -> None:
    s = np.clip(samples, -0.99, 0.99)
    pcm = (s * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


def _synth_sfx() -> Dict[str, np.ndarray]:
    sfx = {}
    rng = np.random.default_rng(42)

    # Stinger (airy whoosh + warm sub-boom + ping)
    t = np.linspace(0, 0.56, int(SR * 0.56), endpoint=False)
    noise = rng.normal(0, 1, len(t))
    env_w = np.sin(np.pi * np.clip(t / 0.36, 0, 1)) ** 1.6
    freq = 165 * np.exp(-5.0 * t) + 52
    sub = np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-7.0 * t)
    ping = np.sin(2 * np.pi * 1046.5 * t) * np.exp(-10.0 * t) * 0.24
    sfx["stinger"] = np.tanh((noise * env_w * 0.20) + sub * 0.72 + ping) * 0.68

    # Zoom sweep in
    t = np.linspace(0, 0.30, int(SR * 0.30), endpoint=False)
    f = np.linspace(240, 660, len(t))
    env = np.sin(np.pi * t / 0.30) ** 1.8
    sfx["zoom_in"] = (np.sin(2 * np.pi * np.cumsum(f) / SR) * 0.33 + rng.normal(0, 0.06, len(t))) * env

    # Warm sub thump
    t = np.linspace(0, 0.26, int(SR * 0.26), endpoint=False)
    f = 135 * np.exp(-11.0 * t) + 46
    sfx["thump"] = np.tanh(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-10.5 * t) * 1.4) * 0.78

    # Crisp UI click
    t = np.linspace(0, 0.06, int(SR * 0.06), endpoint=False)
    sfx["click"] = (np.sin(2 * np.pi * 1450 * t) * np.exp(-75 * t) +
                    np.sin(2 * np.pi * 520 * t) * np.exp(-90 * t) * 0.5) * 0.62

    # Soft bubble pop
    t = np.linspace(0, 0.14, int(SR * 0.14), endpoint=False)
    f = np.linspace(260, 780, len(t))
    sfx["pop"] = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-24 * t) * 0.45

    # Refined warning pulse
    t = np.linspace(0, 0.34, int(SR * 0.34), endpoint=False)
    p1 = np.where(t < 0.14, np.sin(2 * np.pi * 392 * t) * np.exp(-10 * t), 0)
    p2 = np.where(t >= 0.16, np.sin(2 * np.pi * 330 * (t - 0.16)) * np.exp(-10 * (t - 0.16)), 0)
    sfx["warn"] = (p1 + p2) * 0.52

    # Ascending magic chime
    t = np.linspace(0, 0.72, int(SR * 0.72), endpoint=False)
    ch = np.zeros_like(t)
    for start, freq_n in [(0.00, 523.25), (0.08, 659.25), (0.16, 783.99), (0.24, 1046.50)]:
        m = t >= start
        dt = t[m] - start
        ch[m] += np.sin(2 * np.pi * freq_n * dt) * np.exp(-6.5 * dt) * 0.30
    sfx["chime"] = ch
    return sfx


async def _tts_with_words(text: str, out_mp3: Path, voices: List[str], rate: str = "+6%"):
    for voice in voices:
        try:
            comm = edge_tts.Communicate(text, voice=voice, rate=rate, boundary="WordBoundary")
            words = []
            with open(out_mp3, "wb") as f:
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
                    elif chunk["type"] == "WordBoundary":
                        s = chunk["offset"] / 10_000_000.0
                        d = chunk["duration"] / 10_000_000.0
                        words.append({"word": chunk["text"], "start": round(s, 3), "end": round(s + d, 3)})
            if out_mp3.exists() and out_mp3.stat().st_size > 1500 and words:
                print(f"Edge TTS OK ({voice}): {len(words)} words")
                return voice, words
        except Exception as exc:
            print(f"Edge TTS failed ({voice}): {exc}")
    raise RuntimeError("All Arabic female Edge TTS voices failed.")


def _compute_lip_visemes(raw_voice: np.ndarray, words: List[Dict], total_dur: float) -> List[int]:
    """15 Hz pure-voice phonetic + energy viseme timeline (0..4), computed BEFORE SFX mixing."""
    hz = 15
    n_frames = int(math.ceil(total_dur * hz))
    step = max(1, int(SR / hz))

    energies = []
    for i in range(n_frames):
        seg = raw_voice[i * step:(i + 1) * step]
        rms = float(np.sqrt(np.mean(seg ** 2))) if len(seg) else 0.0
        energies.append(rms)
    max_e = max(energies) if energies and max(energies) > 0 else 1.0
    e_norm = [min(1.0, (e / max_e) ** 0.72) for e in energies]

    vis = []
    for i in range(n_frames):
        t = i / hz
        en = e_norm[i]
        if en < 0.14:
            vis.append(0)
            continue
        # Find active word for Arabic phonetic shape hint
        active_word = ""
        for w in words:
            if w["start"] - 0.03 <= t <= w["end"] + 0.03:
                active_word = w["word"]
                break
        if active_word:
            # Approximate char inside active word
            frac = max(0.0, min(0.99, (t - w["start"]) / max(0.05, w["end"] - w["start"]))) if active_word else 0.0
            ch = active_word[min(len(active_word) - 1, int(frac * len(active_word)))]
        else:
            ch = ""

        if ch in ("و", "ؤ", "ُ"):
            v = 4
        elif ch in ("ب", "م", "ف") and en < 0.45:
            v = 1
        elif ch in ("ا", "أ", "آ", "ع", "ح", "ق", "َ") or en > 0.72:
            v = 3
        elif ch in ("ي", "س", "ش", "ت", "د", "ل", "ر", "ن", "ة") or en > 0.38:
            v = 2
        else:
            v = 1
        vis.append(v)

    # 1-frame anti-flicker smoothing
    smoothed = vis[:]
    for i in range(1, len(vis) - 1):
        if vis[i - 1] == vis[i + 1] and vis[i] != vis[i - 1]:
            smoothed[i] = vis[i - 1]
    return smoothed


def _pick_sprites() -> Dict[str, str]:
    """Load available transparent PNG sprites from assets/sprites/ gracefully."""
    if not SPRITES_DIR.exists():
        return {"hook": "", "mid": "", "end": ""}
    files = sorted(SPRITES_DIR.glob("*.png"))
    if not files:
        return {"hook": "", "mid": "", "end": ""}
    by_name = {f.stem.lower(): _data_uri(f) for f in files}
    uris = [_data_uri(f) for f in files]

    hook = next((v for k, v in by_name.items() if any(w in k for w in ("sun", "fever", "hook"))), uris[0])
    mid = next((v for k, v in by_name.items() if any(w in k for w in ("drop", "milk", "sleep", "med"))), uris[min(1, len(uris) - 1)])
    end = next((v for k, v in by_name.items() if any(w in k for w in ("happy", "smile", "cheer"))), uris[-1])
    return {"hook": hook, "mid": mid, "end": end}


def _load_doctor_frames() -> Dict[str, str]:
    """Use custom PNG visemes from assets/brand/doctor_m0..m4.png & doctor_blink.png if provided."""
    keys = ["m0", "m1", "m2", "m3", "m4", "blink"]
    paths = [BRAND_DIR / f"doctor_{k}.png" for k in keys]
    if all(p.exists() for p in paths):
        return {k: _data_uri(p) for k, p in zip(keys, paths)}
    return {}


def _build_html(
    title: str,
    bullets: List[str],
    category: str,
    settings: Dict,
    meta: Dict,
    sprites: Dict[str, str],
    logo_uri: str,
    doc_pngs: Dict[str, str],
) -> str:
    words = meta["words"]
    cues = meta["cues"]
    env = meta["voice_env"]
    visemes = meta["lip_visemes"]
    dur = meta["duration"]

    doctor_name = settings.get("doctor_name") or settings.get("clinic_name") or "د. طبيبة الأطفال"
    doctor_sub = settings.get("doctor_specialty") or "طب الأطفال وحديثي الولادة"
    doctor_mission = settings.get("doctor_mission") or "معلومات طبية موثوقة ومبسّطة لصحة طفلكِ كل يوم"
    handle = settings.get("handle") or "@dr.pediatrics"

    # Build readable 3-5 word RTL caption phrases with zero overlap
    phrases = []
    cur = []
    for w in words:
        cur.append(w)
        if len(cur) >= 4 or any(w["word"].endswith(ch) for ch in ("؟", "!", ".", ":")):
            phrases.append({"start": cur[0]["start"], "end": cur[-1]["end"] + 0.14, "words": cur})
            cur = []
    if cur:
        phrases.append({"start": cur[0]["start"], "end": cur[-1]["end"] + 0.25, "words": cur})
    for i in range(len(phrases) - 1):
        if phrases[i]["end"] > phrases[i + 1]["start"] - 0.04:
            phrases[i]["end"] = max(phrases[i]["start"] + 0.14, phrases[i + 1]["start"] - 0.04)

    orange_kw = {"فيتامين", "دال", "طبيب", "الحرارة", "الطفل", "الرضيع", "الأطفال", "الذهبية", "متابعة", "المتابعة"}
    red_kw = {"خطر", "لا", "تجنبي", "ممنوع", "تحذير", "فوري", "حذر", "تمنع", "وحده"}
    green_kw = {"صحي", "آمن", "ممتاز", "قوية", "أفضل", "منتظمة", "بدقة", "سليم", "دائماً"}

    def wcls(txt: str) -> str:
        c = txt.strip("؟!.,:،؛")
        if c in red_kw:
            return "hi-red"
        if any(k in c for k in green_kw):
            return "hi-green"
        if any(k in c for k in orange_kw):
            return "hi-orange"
        return ""

    phrases_js = json.dumps([
        {"start": p["start"], "end": p["end"], "words": [{"t": w["word"], "s": w["start"], "e": w["end"], "c": wcls(w["word"])} for w in p["words"]]}
        for p in phrases
    ], ensure_ascii=False)

    # Doctor talking widget HTML (custom PNG visemes if uploaded, else expressive illustrated SVG female pediatrician)
    if doc_pngs:
        doc_inner = "".join(
            f'<img id="doc-f{i}" class="doc-frame" src="{doc_pngs[k]}" style="opacity:{1 if i == 0 else 0};" alt="doc" />'
            for i, k in enumerate(["m0", "m1", "m2", "m3", "m4", "blink"])
        )
    else:
        doc_inner = """
        <svg viewBox="0 0 180 180" class="doc-svg">
          <defs>
            <linearGradient id="hijabGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#0E7C7B"/><stop offset="100%" stop-color="#084E4E"/>
            </linearGradient>
            <linearGradient id="coatGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#FFFFFF"/><stop offset="100%" stop-color="#E6EEF0"/>
            </linearGradient>
          </defs>
          <!-- Background warm cream -->
          <rect width="180" height="180" fill="#FAF6EE"/>
          <!-- Shoulders / Lab coat -->
          <path d="M22 182 C26 138, 60 124, 90 124 C120 124, 154 138, 158 182 Z" fill="url(#coatGrad)" stroke="#CBD5E1" stroke-width="2"/>
          <!-- Hijab / Hair frame -->
          <ellipse cx="90" cy="84" rx="54" ry="58" fill="url(#hijabGrad)"/>
          <path d="M40 112 C42 140, 138 140, 140 112 C136 146, 44 146, 40 112 Z" fill="#0A5C5C"/>
          <!-- Face -->
          <ellipse cx="90" cy="84" rx="38" ry="41" fill="#FBD8C0"/>
          <!-- Rosy cheeks -->
          <ellipse cx="66" cy="94" rx="7" ry="4.5" fill="#F59E8E" opacity="0.45"/>
          <ellipse cx="114" cy="94" rx="7" ry="4.5" fill="#F59E8E" opacity="0.45"/>
          <!-- Eyebrows -->
          <path d="M68 69 Q75 64 82 68" fill="none" stroke="#4A2E20" stroke-width="3" stroke-linecap="round"/>
          <path d="M98 68 Q105 64 112 69" fill="none" stroke="#4A2E20" stroke-width="3" stroke-linecap="round"/>
          <!-- Open Eyes -->
          <g id="svg-eyes-open">
            <circle cx="75" cy="79" r="5" fill="#2A1B14"/>
            <circle cx="76.5" cy="77.2" r="1.8" fill="#fff"/>
            <circle cx="105" cy="79" r="5" fill="#2A1B14"/>
            <circle cx="106.5" cy="77.2" r="1.8" fill="#fff"/>
          </g>
          <!-- Blink Eyes -->
          <g id="svg-eyes-blink" opacity="0">
            <path d="M69 80 Q75 85 81 80" fill="none" stroke="#2A1B14" stroke-width="3.2" stroke-linecap="round"/>
            <path d="M99 80 Q105 85 111 80" fill="none" stroke="#2A1B14" stroke-width="3.2" stroke-linecap="round"/>
          </g>
          <!-- Nose -->
          <path d="M88 87 Q90 91 92 87" fill="none" stroke="#D9A382" stroke-width="2.2" stroke-linecap="round"/>
          <!-- 5 Mouth Visemes -->
          <g id="doc-f0"><path d="M78 103 Q90 112 102 103" fill="none" stroke="#5A2E22" stroke-width="3.4" stroke-linecap="round"/></g>
          <g id="doc-f1" opacity="0"><ellipse cx="90" cy="105" rx="9" ry="4.5" fill="#B84B47" stroke="#5A2E22" stroke-width="2.4"/></g>
          <g id="doc-f2" opacity="0"><path d="M78 101 Q90 116 102 101 Z" fill="#C44D49" stroke="#5A2E22" stroke-width="2.4"/><rect x="82" y="102" width="16" height="3.5" rx="1.5" fill="#FFF"/></g>
          <g id="doc-f3" opacity="0"><ellipse cx="90" cy="106" rx="12" ry="9" fill="#B83E3A" stroke="#5A2E22" stroke-width="2.5"/><rect x="82" y="99" width="16" height="4" rx="2" fill="#FFF"/><ellipse cx="90" cy="111" rx="7" ry="3.5" fill="#F08A8A"/></g>
          <g id="doc-f4" opacity="0"><ellipse cx="90" cy="106" rx="6.5" ry="7.5" fill="#B84B47" stroke="#5A2E22" stroke-width="2.4"/></g>
          <!-- Stethoscope -->
          <path d="M62 128 C58 152, 74 166, 90 164 C106 166, 122 152, 118 128" fill="none" stroke="#F47A1F" stroke-width="4.5" stroke-linecap="round"/>
          <circle cx="90" cy="166" r="8" fill="#F47A1F" stroke="#fff" stroke-width="2"/>
        </svg>"""

    bullets_html = []
    for idx, b in enumerate(bullets[:4], 1):
        bullets_html.append(
            f'<div class="rule-row" id="pt-{idx}"><div class="num-badge">0{idx}</div><p>{b}</p></div>'
        )
    bullets_block = "\n".join(bullets_html)

    logo_img = f'<img src="{logo_uri}" alt="logo" />' if logo_uri else '<span style="font-size:46px;font-weight:900;color:#0D6E6E;">+</span>'
    hook_sprite_html = f'<img id="spr-hook" class="sprite-img" src="{sprites["hook"]}" alt="sprite" />' if sprites["hook"] else ""
    mid_sprite_html = f'<img id="spr-mid" class="sprite-img" style="width:330px;" src="{sprites["mid"]}" alt="sprite" />' if sprites["mid"] else ""
    end_sprite_html = f'<img id="spr-end" class="sprite-img" style="width:280px;" src="{sprites["end"]}" alt="sprite" />' if sprites["end"] else ""

    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
<meta charset="UTF-8">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Cairo:wght@600;700;800;900&display=swap" rel="stylesheet">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: {W}px; height: {H}px; overflow: hidden;
    font-family: 'Cairo', system-ui, sans-serif;
    background: #0E1318; color: #F8FAFC;
  }}
  #root {{
    position: relative; width: {W}px; height: {H}px; overflow: hidden;
    background: radial-gradient(circle at 50% 42%, #232D38 0%, #182028 55%, #0E1318 100%);
  }}
  .orb {{ position: absolute; border-radius: 50%; filter: blur(110px); opacity: 0.20; pointer-events: none; }}
  #orb-orange {{ width: 620px; height: 620px; background: #F47A1F; top: -120px; right: -160px; }}
  #orb-teal {{ width: 680px; height: 680px; background: #2DD4BF; bottom: -140px; left: -180px; }}
  #bg-ring {{ position: absolute; width: 920px; height: 920px; left: 80px; top: 500px; opacity: 0.08; pointer-events: none; }}

  /* v4.5 FIXED TOP-LEFT CIRCULAR LOGO */
  #brand-logo-wrap {{
    position: absolute; top: 30px; left: 38px; width: 124px; height: 124px;
    border-radius: 50%; overflow: hidden; z-index: 84;
    background: #FAF7F0; border: 4px solid #2DD4BF;
    box-shadow: 0 12px 28px rgba(0,0,0,0.45);
    display: grid; place-items: center;
  }}
  #brand-logo-wrap img {{ width: 100%; height: 100%; object-fit: cover; }}

  /* v4.5 TOP-CENTER LIP-SYNCED TALKING DOCTOR */
  #doctor-talk-wrap {{
    position: absolute; top: 20px; left: 459px; width: 162px; height: 162px; z-index: 84;
    display: grid; place-items: center;
  }}
  #doctor-voice-ring {{
    position: absolute; inset: -10px; border-radius: 50%;
    border: 4px solid #2DD4BF; opacity: 0.45;
    box-shadow: 0 0 26px rgba(45,212,191,0.5);
  }}
  #doctor-bob {{
    width: 162px; height: 162px; border-radius: 50%; overflow: hidden;
    background: #FAF6EE; border: 5px solid #F47A1F;
    box-shadow: 0 14px 32px rgba(0,0,0,0.5); position: relative;
  }}
  .doc-frame, .doc-svg {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }}

  /* Top Kinetic Captions (22px below doctor medallion -> ZERO overlap) */
  #captions-layer {{
    position: absolute; top: 204px; left: 56px; right: 56px; min-height: 136px;
    display: flex; align-items: center; justify-content: center; z-index: 30;
  }}
  .cap-group {{
    display: flex; flex-wrap: wrap; justify-content: center; align-items: center;
    gap: 8px 16px; direction: rtl; text-align: center;
  }}
  .kw {{
    display: inline-block; font-size: 52px; font-weight: 900; line-height: 1.24;
    color: #F8FAFC; text-shadow: 0 8px 24px rgba(0,0,0,0.65); opacity: 0.30;
  }}
  .kw.hi-orange {{ color: #FF9438; }}
  .kw.hi-red {{ color: #FF6259; }}
  .kw.hi-green {{ color: #34D399; }}

  /* Stage */
  #shake-rig, #camera-rig {{ position: absolute; inset: 0; transform-origin: 50% 50%; }}
  .scene {{
    position: absolute; top: 368px; bottom: 330px; left: 82px; right: 82px;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    opacity: 0; pointer-events: none;
  }}

  /* Tactile Surfaces */
  .glass-card {{
    width: 100%; border-radius: 36px; padding: 36px 34px;
    background: linear-gradient(180deg, rgba(39,50,61,0.95), rgba(24,32,40,0.97));
    border: 2px solid rgba(255,255,255,0.12);
    box-shadow: 0 34px 76px rgba(0,0,0,0.55);
  }}
  .cream-card {{
    width: 100%; border-radius: 36px; padding: 30px 30px;
    background: linear-gradient(180deg, #FAF7F0, #F1ECE0);
    color: #102A33;
    box-shadow: 0 14px 0 #C5BCA9, 0 32px 60px rgba(0,0,0,0.48);
  }}
  .orange-badge {{
    display: inline-flex; align-items: center; justify-content: center;
    padding: 10px 28px; border-radius: 20px; font-size: 30px; font-weight: 900; color: #fff;
    background: linear-gradient(155deg, #FFA047, #F47A1F 55%, #D45804);
    box-shadow: 0 10px 0 #8F3B03, 0 22px 42px rgba(244,122,31,0.36);
  }}
  .sprite-wrap {{ position: relative; display: flex; justify-content: center; margin: 14px 0; }}
  .sprite-img {{ width: 360px; height: auto; filter: drop-shadow(0 26px 30px rgba(0,0,0,0.52)); }}
  .rule-row {{
    display: flex; align-items: center; gap: 20px;
    background: rgba(13,110,110,0.08); border: 2px solid rgba(13,110,110,0.16);
    border-radius: 22px; padding: 20px 22px; margin-bottom: 14px;
  }}
  .rule-row:last-child {{ margin-bottom: 0; }}
  .rule-row p {{ font-size: 31px; font-weight: 800; line-height: 1.4; color: #102A33; }}
  .num-badge {{
    width: 60px; height: 60px; border-radius: 18px; flex-shrink: 0;
    background: linear-gradient(155deg, #FFA047, #F47A1F);
    color: #fff; font-size: 28px; font-weight: 900; display: grid; place-items: center;
    box-shadow: 0 6px 0 #943D03;
  }}

  /* Scene 9: Personal Doctor Outro */
  #s9-halo {{
    position: absolute; width: 256px; height: 256px; border-radius: 50%;
    border: 4px solid #2DD4BF; opacity: 0.55; box-shadow: 0 0 40px rgba(45,212,191,0.45);
  }}
  #s9-logo {{
    width: 224px; height: 224px; border-radius: 50%; overflow: hidden;
    background: #FAF7F0; border: 6px solid #F47A1F; display: grid; place-items: center;
    box-shadow: 0 20px 50px rgba(0,0,0,0.55); position: relative; z-index: 2;
  }}
  #s9-logo img {{ width: 100%; height: 100%; object-fit: cover; }}
  .spec-pill {{
    display: inline-block; margin-top: 12px; padding: 8px 28px; border-radius: 999px;
    background: rgba(16,185,129,0.2); border: 2px solid #2DD4BF;
    font-size: 28px; font-weight: 800; color: #99F6E4;
  }}
  .mission-box {{
    margin-top: 18px; padding: 18px 24px; border-radius: 22px; width: 100%;
    background: rgba(255,255,255,0.06); border: 1.5px solid rgba(255,255,255,0.12);
    font-size: 28px; font-weight: 700; color: #E2E8F0; line-height: 1.45;
  }}
  .follow-btn {{
    display: inline-flex; align-items: center; justify-content: center;
    padding: 22px 62px; border-radius: 999px; font-size: 38px; font-weight: 900; color: #fff;
    background: linear-gradient(155deg, #FFA047, #F47A1F 55%, #D45804);
    box-shadow: 0 12px 0 #8F3B03, 0 28px 54px rgba(244,122,31,0.42);
    margin-top: 22px; position: relative;
  }}
  .follow-btn.done {{
    background: linear-gradient(155deg, #34D399, #10B981 55%, #059669);
    box-shadow: 0 12px 0 #047857, 0 28px 54px rgba(16,185,129,0.42);
  }}
  .spark {{ position: absolute; width: 14px; height: 14px; border-radius: 50%; background: #FDE047; opacity: 0; }}

  /* Cursor, Stinger, Callout, EQ, Scrub, Footer */
  #ui-cursor {{ position: absolute; width: 62px; height: 62px; z-index: 90; opacity: 0; filter: drop-shadow(0 12px 18px rgba(0,0,0,0.55)); }}
  #tap-ripple {{ position: absolute; width: 92px; height: 92px; border-radius: 50%; border: 5px solid #FF9438; z-index: 88; opacity: 0; transform: translate(-50%,-50%) scale(0.3); }}
  #stinger {{ position: absolute; inset: 0; z-index: 95; pointer-events: none; opacity: 0; display: flex; align-items: center; justify-content: center; overflow: hidden; }}
  .slash-a, .slash-b {{ position: absolute; width: 1800px; height: 500px; transform: rotate(-18deg); }}
  .slash-a {{ background: linear-gradient(90deg, #D45804, #FF9438, #F47A1F); }}
  .slash-b {{ background: #111921; height: 220px; border-top: 6px solid #FF9438; border-bottom: 6px solid #2DD4BF; }}
  #stinger-badge {{ position: relative; z-index: 5; width: 210px; height: 210px; border-radius: 52px; background: linear-gradient(155deg, #FFA047, #F47A1F 55%, #C94F00); box-shadow: 0 20px 0 #7E3100, 0 40px 90px rgba(0,0,0,0.65); display: grid; place-items: center; font-size: 86px; font-weight: 900; color: #fff; }}
  #callout {{ position: absolute; bottom: 298px; left: 0; right: 0; display: flex; justify-content: center; z-index: 35; opacity: 0; }}
  .callout-pill {{ padding: 10px 32px; border-radius: 999px; font-size: 28px; font-weight: 900; background: rgba(244,122,31,0.22); border: 2px solid #FF9438; color: #FFEDD5; }}
  #voice-eq {{ position: absolute; bottom: 226px; left: 250px; width: 580px; height: 54px; display: flex; align-items: center; justify-content: center; gap: 11px; z-index: 25; }}
  .eq-bar {{ width: 11px; height: 12px; border-radius: 999px; background: linear-gradient(180deg, #FF9438, #2DD4BF); }}
  #scrub-track {{ position: absolute; bottom: 186px; left: 150px; right: 150px; height: 7px; border-radius: 999px; background: rgba(255,255,255,0.12); overflow: hidden; z-index: 25; }}
  #scrub-fill {{ height: 100%; width: 0%; background: linear-gradient(90deg, #2DD4BF, #F47A1F); }}
  .footer {{ position: absolute; bottom: 88px; left: 0; right: 0; text-align: center; font-size: 25px; font-weight: 700; color: rgba(226,232,240,0.65); z-index: 20; }}
</style>
</head>
<body>
<div id="root">
  <div id="orb-orange" class="orb"></div>
  <div id="orb-teal" class="orb"></div>
  <svg id="bg-ring" viewBox="0 0 900 900"><circle cx="450" cy="450" r="420" fill="none" stroke="#fff" stroke-width="3" stroke-dasharray="18 26"/></svg>

  <!-- v4.5 Fixed Top-Left Circular Logo -->
  <div id="brand-logo-wrap">{logo_img}</div>

  <!-- v4.5 Top-Center Lip-Synced Talking Doctor -->
  <div id="doctor-talk-wrap">
    <div id="doctor-voice-ring"></div>
    <div id="doctor-bob">{doc_inner}</div>
  </div>

  <div id="captions-layer"></div>

  <div id="shake-rig">
    <div id="camera-rig">
      <!-- SCENE 1: HOOK -->
      <section class="scene" id="scene-hook">
        <div class="glass-card" style="text-align:center;">
          <div class="orange-badge" style="margin-bottom:18px;">{category}</div>
          <h2 style="font-size:44px;font-weight:900;line-height:1.35;margin-bottom:14px;">{title}</h2>
          <div class="sprite-wrap">{hook_sprite_html}</div>
        </div>
      </section>

      <!-- SCENE 2: KEY POINTS (Tactile 3D Cream Card) -->
      <section class="scene" id="scene-points">
        <div class="cream-card">{bullets_block}</div>
        <div class="sprite-wrap" style="margin-top:16px;">{mid_sprite_html}</div>
      </section>

      <!-- SCENE 9: PERSONAL DOCTOR OUTRO -->
      <section class="scene" id="scene-outro">
        <div class="glass-card" style="text-align:center;padding:38px 34px;">
          <div style="position:relative;display:grid;place-items:center;margin:6px auto 14px;">
            <div id="s9-halo"></div>
            <div id="s9-logo">{logo_img}</div>
          </div>
          <h2 style="font-size:44px;font-weight:900;color:#fff;">{doctor_name}</h2>
          <div class="spec-pill">{doctor_sub}</div>
          <div class="mission-box">{doctor_mission}</div>
          <div id="follow-btn" class="follow-btn">
            <span id="follow-text">تابعني الآن</span>
            <div class="spark" id="sp1"></div><div class="spark" id="sp2"></div>
            <div class="spark" id="sp3"></div><div class="spark" id="sp4"></div>
            <div class="spark" id="sp5"></div><div class="spark" id="sp6"></div>
            <div class="spark" id="sp7"></div><div class="spark" id="sp8"></div>
          </div>
        </div>
      </section>
    </div>
  </div>

  <div id="callout"><div id="callout-inner" class="callout-pill">معلومة طبية موثوقة</div></div>
  <svg id="ui-cursor" viewBox="0 0 64 64"><path d="M14 6 L52 34 L34 38 L42 56 L33 60 L25 42 L14 52 Z" fill="#fff" stroke="#0C1116" stroke-width="4" stroke-linejoin="round"/></svg>
  <div id="tap-ripple"></div>
  <div id="stinger"><div class="slash-a" id="slash-a"></div><div class="slash-b" id="slash-b"></div><div id="stinger-badge">01</div></div>
  <div id="voice-eq"></div>
  <div id="scrub-track"><div id="scrub-fill"></div></div>
  <div class="footer">{doctor_name} | {handle} · محتوى تثقيفي لا يغني عن الفحص الطبي</div>
</div>

<script>
const PHRASES = {phrases_js};
const ENV = {json.dumps(env)};
const LIP = {json.dumps(visemes)};
const CUES = {json.dumps(cues)};
const DURATION = {dur};
const HAS_CUSTOM_DOC = {'true' if doc_pngs else 'false'};

const eqEl = document.getElementById('voice-eq');
const eqBars = [];
for (let i = 0; i < 24; i++) {{
  const b = document.createElement('div');
  b.className = 'eq-bar';
  eqEl.appendChild(b);
  eqBars.push(b);
}}

const capLayer = document.getElementById('captions-layer');
const phraseNodes = PHRASES.map(p => {{
  const g = document.createElement('div');
  g.className = 'cap-group';
  g.style.display = 'none';
  const spans = p.words.map(w => {{
    const s = document.createElement('span');
    s.className = 'kw ' + (w.c || '');
    s.textContent = w.t;
    g.appendChild(s);
    return {{ el: s, w }};
  }});
  capLayer.appendChild(g);
  return {{ g, p, spans }};
}});

const clamp01 = x => Math.max(0, Math.min(1, x));
const easeOutCubic = x => 1 - Math.pow(1 - x, 3);
const easeOutBack = x => {{ const c1 = 1.70158, c3 = c1 + 1; return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2); }};

function sampleEnv(t) {{
  const pos = t / 0.12;
  const i = Math.floor(pos);
  if (i < 0) return 0;
  if (i >= ENV.length - 1) return ENV[ENV.length - 1] || 0;
  return ENV[i] * (1 - (pos - i)) + ENV[i + 1] * (pos - i);
}}

function setScene(id, op, ty = 0, sc = 1) {{
  const el = document.getElementById(id);
  el.style.opacity = op;
  el.style.transform = `translate3d(0, ${{ty}}px, 0) scale(${{sc}})`;
}}

function renderStinger(t, at, label) {{
  const d = t - at;
  if (d < -0.22 || d > 0.36) return false;
  const st = document.getElementById('stinger');
  const p = clamp01((d + 0.22) / 0.58);
  st.style.opacity = p < 0.15 ? p / 0.15 : (p > 0.8 ? (1 - p) / 0.2 : 1);
  document.getElementById('stinger-badge').textContent = label;
  const xOff = (0.5 - p) * 2600;
  document.getElementById('slash-a').style.transform = `translateX(${{xOff}}px) rotate(-18deg)`;
  document.getElementById('slash-b').style.transform = `translateX(${{-xOff * 0.9}}px) rotate(-18deg)`;
  const bScale = p < 0.5 ? easeOutBack(p / 0.5) : 1 + (p - 0.5) * 0.5;
  document.getElementById('stinger-badge').style.transform = `scale(${{bScale}}) rotate(${{(p - 0.5) * 14}}deg)`;
  return true;
}}

function updateAudioVisuals(t) {{
  const amp = sampleEnv(t);
  // 24-bar EQ
  for (let i = 0; i < 24; i++) {{
    const wave = 0.5 + 0.5 * Math.sin(t * 9.5 + i * 0.65);
    const center = 1 - Math.abs(i - 11.5) / 13.5;
    eqBars[i].style.height = `${{(10 + amp * 44 * (0.45 + 0.55 * wave) * (0.55 + 0.45 * center)).toFixed(1)}}px`;
    eqBars[i].style.opacity = (0.4 + amp * 0.6).toFixed(2);
  }}
  // Talking Doctor lip-sync + natural blink + voice ring + organic head-bob
  const vIdx = Math.min(LIP.length - 1, Math.max(0, Math.floor(t * 15)));
  const vis = LIP[vIdx] || 0;
  const isBlink = ((t + 0.9) % 3.45) > 3.31;
  if (HAS_CUSTOM_DOC) {{
    for (let f = 0; f <= 5; f++) {{
      const el = document.getElementById('doc-f' + f);
      if (el) el.style.opacity = (isBlink ? f === 5 : f === vis) ? 1 : 0;
    }}
  }} else {{
    for (let f = 0; f <= 4; f++) {{
      const el = document.getElementById('doc-f' + f);
      if (el) el.style.opacity = (f === vis) ? 1 : 0;
    }}
    document.getElementById('svg-eyes-open').style.opacity = isBlink ? 0 : 1;
    document.getElementById('svg-eyes-blink').style.opacity = isBlink ? 1 : 0;
  }}
  document.getElementById('doctor-bob').style.transform =
    `translateY(${{(-amp * 4 + Math.sin(t * 3.1) * 1.6).toFixed(1)}}px) rotate(${{(Math.sin(t * 2.2) * 1.8 * (0.3 + amp)).toFixed(2)}}deg)`;
  document.getElementById('doctor-voice-ring').style.transform = `scale(${{(1 + amp * 0.14).toFixed(3)}})`;
  document.getElementById('doctor-voice-ring').style.opacity = (0.28 + amp * 0.68).toFixed(2);
}}

window.seekTo = function(t) {{
  document.getElementById('bg-ring').style.transform = `rotate(${{t * 7.5}}deg)`;
  document.getElementById('orb-orange').style.transform = `translate(${{Math.sin(t * 0.5) * 36}}px, ${{Math.cos(t * 0.4) * 28}}px)`;
  document.getElementById('orb-teal').style.transform = `translate(${{Math.cos(t * 0.45) * 38}}px, ${{Math.sin(t * 0.55) * 32}}px)`;
  document.getElementById('scrub-fill').style.width = `${{clamp01(t / DURATION) * 100}}%`;
  updateAudioVisuals(t);

  // Kinetic karaoke captions
  for (const node of phraseNodes) {{
    if (t >= node.p.start - 0.05 && t <= node.p.end) {{
      node.g.style.display = 'flex';
      node.g.style.opacity = t > node.p.end - 0.12 ? clamp01((node.p.end - t) / 0.12) : 1;
      for (const sp of node.spans) {{
        const dt = t - sp.w.s;
        if (dt < 0) {{ sp.el.style.opacity = 0.28; sp.el.style.transform = 'scale(0.92)'; }}
        else if (dt < 0.22) {{
          const q = dt / 0.22;
          const sc = 0.92 + ((sp.w.c ? 1.18 : 1.10) - 0.92) * easeOutBack(q);
          sp.el.style.opacity = Math.min(1, 0.28 + q * 1.4);
          sp.el.style.transform = `translateY(${{-7 * Math.sin(q * Math.PI)}}px) scale(${{sc}})`;
        }} else {{
          sp.el.style.opacity = 1;
          sp.el.style.transform = `scale(${{sp.w.c ? 1.05 : 1.0}})`;
        }}
      }}
    }} else node.g.style.display = 'none';
  }}

  // Camera rig
  let camScale = 1.0 + 0.025 * Math.sin(t * 0.65);
  let shakeX = 0;
  const fDt = t - CUES.points_start;
  if (fDt >= -0.05 && fDt < 0.28) shakeX = Math.sin((fDt + 0.05) * 90) * 12 * (1 - clamp01((fDt + 0.05) / 0.33));
  document.getElementById('camera-rig').style.transform = `scale(${{camScale.toFixed(4)}})`;
  document.getElementById('shake-rig').style.transform = `translateX(${{shakeX.toFixed(1)}}px)`;

  const sp = CUES.points_start - 0.16;
  const so = CUES.outro_start - 0.16;
  ['scene-hook','scene-points','scene-outro'].forEach(id => setScene(id, 0));
  document.getElementById('callout').style.opacity = 0;
  document.getElementById('ui-cursor').style.opacity = 0;
  document.getElementById('tap-ripple').style.opacity = 0;

  if (t < sp) {{
    const p = clamp01(t / 0.45);
    setScene('scene-hook', easeOutCubic(p), (1 - easeOutCubic(p)) * 38, 0.94 + 0.06 * easeOutBack(p));
    const sh = document.getElementById('spr-hook');
    if (sh) sh.style.transform = `translateY(${{Math.sin(t * 3.0) * 10}}px)`;
  }} else if (t < so) {{
    const d = t - sp;
    setScene('scene-points', clamp01(d / 0.25), (1 - clamp01(d / 0.25)) * 28, 1);
    const step = (so - sp) / 4.3;
    for (let i = 1; i <= 4; i++) {{
      const el = document.getElementById('pt-' + i);
      if (!el) continue;
      const bp = clamp01((d - 0.15 - (i - 1) * step) / 0.42);
      el.style.opacity = bp;
      el.style.transform = `translateX(${{(1 - easeOutCubic(bp)) * 54}}px)`;
    }}
    const sm = document.getElementById('spr-mid');
    if (sm) sm.style.transform = `translateY(${{Math.sin(t * 2.8) * 9}}px)`;
    document.getElementById('callout').style.opacity = clamp01((d - 0.6) / 0.25);
    document.getElementById('callout-inner').textContent = '{category}';
  }} else {{
    const d = t - so;
    setScene('scene-outro', clamp01(d / 0.30), (1 - clamp01(d / 0.30)) * 30, 1);
    document.getElementById('s9-halo').style.transform = `scale(${{1 + 0.08 * Math.sin(t * 3.5)}})`;
    const tapT = CUES.follow_tap;
    const cursor = document.getElementById('ui-cursor');
    const btn = document.getElementById('follow-btn');
    const bText = document.getElementById('follow-text');
    if (t > so + 0.4) {{
      cursor.style.opacity = 1;
      const mp = easeOutCubic(clamp01((t - (so + 0.4)) / Math.max(0.3, tapT - (so + 0.4))));
      cursor.style.left = `${{800 - 275 * mp}}px`;
      cursor.style.top = `${{1460 - 210 * mp}}px`;
      cursor.style.transform = `scale(${{(t >= tapT && t < tapT + 0.16) ? 0.78 : 1}})`;
    }}
    if (t >= tapT) {{
      btn.classList.add('done');
      bText.textContent = '✓ تمت المتابعة';
      const rd = clamp01((t - tapT) / 0.45);
      const rip = document.getElementById('tap-ripple');
      rip.style.left = '540px'; rip.style.top = '1268px';
      rip.style.opacity = 1 - rd;
      rip.style.transform = `translate(-50%,-50%) scale(${{0.35 + rd * 2.1}})`;
      for (let i = 1; i <= 8; i++) {{
        const s = document.getElementById('sp' + i);
        const a = (i / 8) * Math.PI * 2;
        s.style.opacity = 1 - rd;
        s.style.transform = `translate(${{Math.cos(a) * (58 + rd * 130)}}px, ${{Math.sin(a) * (58 + rd * 130)}}px)`;
      }}
    }} else {{
      btn.classList.remove('done');
      bText.textContent = 'تابعني الآن';
      for (let i = 1; i <= 8; i++) document.getElementById('sp' + i).style.opacity = 0;
    }}
  }}

  const stActive = renderStinger(t, CUES.points_start - 0.16, '01') || renderStinger(t, CUES.outro_start - 0.16, '★');
  if (!stActive) document.getElementById('stinger').style.opacity = 0;
}};
window.seekTo(0);
</script>
</body>
</html>"""


def _find_external_voice(explicit_path: Optional[str] = None) -> Optional[Path]:
    if explicit_path:
        p = Path(explicit_path)
        if p.exists() and p.stat().st_size > 1000:
            return p
    audio_dir = ROOT / "assets" / "audio"
    for ext in ("mp3", "wav", "m4a", "ogg"):
        cand = audio_dir / f"voice_override.{ext}"
        if cand.exists() and cand.stat().st_size > 1000:
            return cand
    return None


def _extract_words_for_audio(voice_wav: Path, fallback_text: str, total_dur: float) -> List[Dict]:
    """Use faster-whisper word timestamps when available; else proportional alignment over speech duration."""
    try:
        from faster_whisper import WhisperModel
        raw_path = voice_wav.with_suffix(".raw16k")
        subprocess.run([
            "ffmpeg", "-v", "error", "-y", "-i", str(voice_wav),
            "-ac", "1", "-ar", "16000", "-f", "f32le", str(raw_path)
        ], check=True)
        audio = np.fromfile(str(raw_path), dtype=np.float32)
        if raw_path.exists():
            raw_path.unlink()
        model = WhisperModel("small", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(audio, word_timestamps=True, language="ar")
        words = [
            {"word": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3)}
            for s in segments for w in (s.words or []) if w.word.strip()
        ]
        if words:
            print(f"[v4.5] Whisper extracted {len(words)} word timestamps")
            return words
    except Exception as exc:
        print(f"[v4.5] Whisper unavailable ({exc}); using proportional alignment.")

    tokens = [t.strip() for t in fallback_text.split() if t.strip()]
    if not tokens:
        return []
    weights = [max(2, len(t)) for t in tokens]
    total_w = float(sum(weights))
    usable = max(1.0, total_dur - 0.35)
    cursor = 0.15
    aligned = []
    for tok, w in zip(tokens, weights):
        seg_d = usable * (w / total_w)
        aligned.append({"word": tok, "start": round(cursor, 3), "end": round(cursor + seg_d, 3)})
        cursor += seg_d
    return aligned


def render_v45_reel(
    title: str,
    bullets: List[str],
    category: str,
    settings: Dict,
    out_mp4: str,
    qa_dir: Optional[str] = None,
    voice_file: Optional[str] = None,
) -> bool:
    """Build and render a full pédiatrie v4.5 animated Arabic Reel MP4."""
    from playwright.sync_api import sync_playwright

    # Build clean natural Arabic spoken script + personal closing doctor outro
    bullets_clean = [b.strip().rstrip(".") for b in bullets[:4] if b.strip()]
    doctor_name = settings.get("doctor_name") or settings.get("clinic_name") or "طبيبة الأطفال"
    main_speech = f"{title}. " + " ".join(f"{b}." for b in bullets_clean)
    outro_speech = f"معكم {doctor_name}. احفظي هذا الفيديو وشاركيه مع أم قد تحتاجه، ولا تنسي المتابعة!"
    full_speech = f"{main_speech} {outro_speech}"

    preferred_voice = (settings.get("voice") or "ar-EG-SalmaNeural").strip()
    voices = [preferred_voice, "ar-EG-SalmaNeural", "ar-JO-SanaNeural", "ar-AE-FatimaNeural", "ar-SA-ZariyahNeural"]
    voices = list(dict.fromkeys(voices))

    ext_voice = _find_external_voice(voice_file)

    with tempfile.TemporaryDirectory(prefix="pcs_v45_") as td:
        tdir = Path(td)
        raw_mp3 = tdir / "voice_raw.mp3"
        voice_wav = tdir / "voice.wav"
        pre_master = tdir / "master_pre.wav"
        master_m4a = tdir / "master.m4a"
        html_path = tdir / "comp.html"

        if ext_voice:
            print(f"[v4.5] Using EXTERNAL voiceover: {ext_voice} (zero speed/pitch shift)")
            used_voice = f"external:{ext_voice.name}"
            subprocess.run([
                "ffmpeg", "-v", "error", "-y", "-i", str(ext_voice),
                "-af", "highpass=f=75,acompressor=threshold=-18dB:ratio=2.2,alimiter=limit=0.95",
                "-ac", "1", "-ar", str(SR), str(voice_wav)
            ], check=True)
            dur_str = subprocess.check_output([
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(voice_wav)
            ]).decode().strip()
            voice_dur = float(dur_str)
            words = _extract_words_for_audio(voice_wav, full_speech, voice_dur)
        else:
            used_voice, words = asyncio.run(_tts_with_words(full_speech, raw_mp3, voices, rate="+6%"))
            subprocess.run([
                "ffmpeg", "-v", "error", "-y", "-i", str(raw_mp3),
                "-af", "highpass=f=80,acompressor=threshold=-18dB:ratio=2.3,alimiter=limit=0.95",
                "-ac", "1", "-ar", str(SR), str(voice_wav)
            ], check=True)
            dur_str = subprocess.check_output([
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(voice_wav)
            ]).decode().strip()
            voice_dur = float(dur_str)

        with wave.open(str(voice_wav), "rb") as wf:
            raw_voice = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0

        # Pure-voice analysis BEFORE mixing SFX!
        step_eq = int(SR * 0.12)
        env = [float(np.sqrt(np.mean(raw_voice[i:i + step_eq] ** 2))) for i in range(0, len(raw_voice), step_eq)]
        max_env = max(env) if env and max(env) > 0 else 1.0
        env_norm = [round(min(1.0, (v / max_env) ** 0.75), 3) for v in env]
        lip_visemes = _compute_lip_visemes(raw_voice, words, voice_dur + 0.8)

        def find_t(substr: str, fallback: float) -> float:
            for w in words:
                if substr in w["word"]:
                    return w["start"]
            return fallback

        cues = {
            "points_start": find_t(bullets_clean[0].split()[0], voice_dur * 0.22) if bullets_clean else voice_dur * 0.25,
            "outro_start": find_t("معكم", voice_dur * 0.78),
            "follow_tap": find_t("المتابعة", voice_dur * 0.94),
        }

        sfx = _synth_sfx()
        total_dur = voice_dur + 0.85
        mix = np.zeros(int(total_dur * SR), dtype=np.float32)
        mix[:len(raw_voice)] = raw_voice

        def place(name: str, at_s: float, gain: float):
            arr = sfx[name] * gain
            idx = max(0, int(at_s * SR))
            end = min(len(mix), idx + len(arr))
            if end > idx:
                mix[idx:end] += arr[:end - idx]

        place("zoom_in", 0.05, 0.22)
        place("stinger", max(0.0, cues["points_start"] - 0.18), 0.35)
        place("pop", cues["points_start"] + 0.35, 0.22)
        place("stinger", max(0.0, cues["outro_start"] - 0.18), 0.35)
        place("click", cues["follow_tap"], 0.28)
        place("chime", cues["follow_tap"] + 0.08, 0.34)

        _write_wav(pre_master, mix)
        subprocess.run([
            "ffmpeg", "-v", "error", "-y", "-i", str(pre_master),
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=7",
            "-c:a", "aac", "-b:a", "192k", "-ar", str(SR), "-ac", "2",
            str(master_m4a)
        ], check=True)

        meta = {
            "voice": used_voice,
            "duration": round(total_dur, 3),
            "cues": {k: round(v, 3) for k, v in cues.items()},
            "words": words,
            "voice_env": env_norm,
            "lip_visemes": lip_visemes,
        }

        sprites = _pick_sprites()
        logo_uri = _data_uri(BRAND_DIR / "logo_circle.png")
        doc_pngs = _load_doctor_frames()

        html_path.write_text(
            _build_html(title, bullets_clean, category, settings, meta, sprites, logo_uri, doc_pngs),
            encoding="utf-8",
        )

        total_frames = int(math.ceil(total_dur * FPS))
        os.makedirs(os.path.dirname(out_mp4), exist_ok=True)

        ffmpeg_cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-f", "image2pipe", "-vcodec", "mjpeg", "-r", str(FPS), "-i", "-",
            "-i", str(master_m4a),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k",
            "-shortest", "-movflags", "+faststart",
            out_mp4
        ]
        proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE)
        t0 = time.time()

        chrome_exe = "/usr/bin/google-chrome" if os.path.exists("/usr/bin/google-chrome") else None
        with sync_playwright() as p:
            browser = p.chromium.launch(
                executable_path=chrome_exe,
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            page = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
            page.goto(f"file://{html_path}", wait_until="networkidle")
            page.evaluate("() => document.fonts.ready")
            page.wait_for_timeout(350)

            if qa_dir:
                qpath = Path(qa_dir)
                qpath.mkdir(parents=True, exist_ok=True)
                for idx, qt in enumerate([1.2, cues["points_start"] + 2.2, cues["follow_tap"] + 0.15], 1):
                    page.evaluate(f"window.seekTo({qt:.3f})")
                    page.screenshot(path=str(qpath / f"v45_qa_{idx}.jpg"), type="jpeg", quality=90)

            for i in range(total_frames):
                page.evaluate(f"window.seekTo({i / FPS:.4f})")
                proc.stdin.write(page.screenshot(type="jpeg", quality=86))
                if i % 150 == 0 or i == total_frames - 1:
                    print(f"[v4.5] Rendered {i + 1}/{total_frames} frames ({time.time() - t0:.1f}s)")
            browser.close()

        proc.stdin.close()
        proc.wait()
        ok = os.path.exists(out_mp4) and os.path.getsize(out_mp4) > 50_000
        print(f"[v4.5] Done: {out_mp4} (voice={used_voice}, ok={ok})")
        return ok
