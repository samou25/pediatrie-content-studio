#!/usr/bin/env python3
"""Render crisp editorial Arabic social cards (1080x1350) and 9:16 video covers (1080x1920)."""

import os
import re
import textwrap
from pathlib import Path
from typing import List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont, features

HAS_RAQM = bool(features.check("raqm"))

try:
    import arabic_reshaper
    from bidi.algorithm import get_display
    HAS_ARABIC_SHAPING = True
except ImportError:
    HAS_ARABIC_SHAPING = False


def strip_emojis(text: str) -> str:
    """Remove emojis that TTF fonts like DejaVu render as empty boxes."""
    return re.sub(
        r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0f]+",
        "",
        text or "",
    ).strip()


def ar(text: str) -> str:
    """Shape and reorder Arabic text ONLY when Pillow lacks native HarfBuzz/raqm."""
    cleaned = strip_emojis(text)
    if not cleaned:
        return ""
    if HAS_RAQM:
        return cleaned
    if HAS_ARABIC_SHAPING:
        reshaped = arabic_reshaper.reshape(cleaned)
        return get_display(reshaped)
    return cleaned


def hex_to_rgb(hex_color: str, fallback: Tuple[int, int, int] = (13, 110, 110)) -> Tuple[int, int, int]:
    try:
        h = hex_color.strip().lstrip("#")
        if len(h) == 6:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except Exception:
        pass
    return fallback


def find_arabic_font(bold: bool = True) -> str:
    """Find best available Arabic-capable TTF font."""
    candidates = [
        "/usr/share/fonts/truetype/cairo/Cairo-Bold.ttf" if bold else "/usr/share/fonts/truetype/cairo/Cairo-Regular.ttf",
        str(Path(__file__).parent / "fonts" / ("Cairo-Bold.ttf" if bold else "Cairo-Regular.ttf")),
        "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf" if bold else "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSerifBold.ttf" if bold else "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return candidates[-2]


def wrap_arabic(text: str, width: int) -> List[str]:
    lines: List[str] = []
    for paragraph in strip_emojis(text).split("\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        lines.extend(textwrap.wrap(paragraph, width=width, break_long_words=False))
    return lines


def draw_rounded_card(
    draw: ImageDraw.ImageDraw,
    box: Tuple[int, int, int, int],
    radius: int,
    fill: Tuple[int, int, int],
    outline: Optional[Tuple[int, int, int]] = None,
    width: int = 2,
) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def _draw_ar_text(draw: ImageDraw.ImageDraw, xy, text: str, fill, font, anchor: str) -> None:
    kwargs = {"fill": fill, "font": font, "anchor": anchor}
    if HAS_RAQM:
        kwargs["direction"] = "rtl"
    draw.text(xy, ar(text), **kwargs)


def render_post_card(
    output_path: str,
    title: str,
    bullets: List[str],
    category: str = "طب الأطفال",
    clinic_name: str = "استوديو طب الأطفال",
    handle: str = "@dr.pediatrics",
    brand_color: str = "#0D6E6E",
    cta: str = "احفظ المنشور وشاركه مع أم قد تحتاجه",
    size: Tuple[int, int] = (1080, 1350),
) -> str:
    """Create a polished medical infographic card with crisp RTL Arabic typography."""
    W, H = size
    primary = hex_to_rgb(brand_color)
    primary_dark = tuple(max(0, int(c * 0.72)) for c in primary)
    bg = (244, 248, 249)
    white = (255, 255, 255)
    ink = (16, 42, 51)
    muted = (90, 115, 125)
    soft_teal = (
        int(primary[0] * 0.12 + 255 * 0.88),
        int(primary[1] * 0.12 + 255 * 0.88),
        int(primary[2] * 0.12 + 255 * 0.88),
    )
    coral = (217, 107, 79)

    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)

    font_bold_path = find_arabic_font(bold=True)
    font_reg_path = find_arabic_font(bold=False)

    f_badge = ImageFont.truetype(font_bold_path, 28)
    f_title = ImageFont.truetype(font_bold_path, 48 if H == 1350 else 56)
    f_bullet = ImageFont.truetype(font_reg_path, 32 if H == 1350 else 38)
    f_num = ImageFont.truetype(font_bold_path, 32)
    f_clinic = ImageFont.truetype(font_bold_path, 32)
    f_handle = ImageFont.truetype(font_reg_path, 24)
    f_cta = ImageFont.truetype(font_bold_path, 28)

    # Top decorative header band
    header_h = 185 if H == 1350 else 255
    draw.rectangle([0, 0, W, header_h], fill=primary)
    draw.ellipse([W - 260, -140, W + 140, 260], fill=primary_dark)
    draw.ellipse([-130, -90, 190, 230], fill=tuple(min(255, c + 18) for c in primary))

    # Category pill
    pill_text = ar(category)
    bbox_kwargs = {"font": f_badge}
    if HAS_RAQM:
        bbox_kwargs["direction"] = "rtl"
    pw = draw.textbbox((0, 0), pill_text, **bbox_kwargs)[2]
    pill_x2 = W - 64
    pill_x1 = pill_x2 - pw - 58
    pill_y1 = 48 if H == 1350 else 86
    draw_rounded_card(draw, (pill_x1, pill_y1, pill_x2, pill_y1 + 58), 29, white)
    _draw_ar_text(draw, (pill_x2 - 29, pill_y1 + 29), category, primary, f_badge, "rm")

    # Small medical cross emblem on the left
    cx, cy = 98, pill_y1 + 29
    draw.ellipse([cx - 32, cy - 32, cx + 32, cy + 32], fill=white)
    draw.rectangle([cx - 6, cy - 17, cx + 6, cy + 17], fill=primary)
    draw.rectangle([cx - 17, cy - 6, cx + 17, cy + 6], fill=primary)

    # Title card container
    title_top = header_h - 46
    title_lines = wrap_arabic(title, width=30)
    line_step = 74 if H == 1350 else 88
    title_box_h = max(175, len(title_lines[:3]) * line_step + 74)
    draw_rounded_card(draw, (64, title_top, W - 64, title_top + title_box_h), 30, white, outline=(221, 232, 235), width=2)

    # Coral accent bar inside title card (right side)
    draw.rounded_rectangle([W - 94, title_top + 36, W - 82, title_top + title_box_h - 36], radius=6, fill=coral)

    y_cursor = title_top + 38
    for line in title_lines[:3]:
        _draw_ar_text(draw, (W - 116, y_cursor), line, ink, f_title, "ra")
        y_cursor += line_step

    # Bullet cards
    y_cursor = title_top + title_box_h + (28 if H == 1350 else 48)
    footer_h = 160 if H == 1350 else 210
    cta_top = H - footer_h - 86
    max_y = cta_top - 20
    for idx, bullet in enumerate(bullets[:4], start=1):
        b_lines = wrap_arabic(bullet, width=42)
        b_step = 48 if H == 1350 else 56
        card_h = max(112, len(b_lines[:3]) * b_step + 44)
        if y_cursor + card_h > max_y:
            break
        draw_rounded_card(draw, (64, y_cursor, W - 64, y_cursor + card_h), 24, white, outline=(224, 234, 237), width=2)

        # Number badge on the right
        bx = W - 120
        by = y_cursor + card_h // 2
        draw.ellipse([bx - 28, by - 28, bx + 28, by + 28], fill=soft_teal)
        draw.text((bx, by), str(idx), fill=primary, font=f_num, anchor="mm")

        # Bullet text aligned right
        total_text_h = len(b_lines[:3]) * b_step
        ty = y_cursor + (card_h - total_text_h) // 2 + b_step // 2 - 2
        for line in b_lines[:3]:
            _draw_ar_text(draw, (W - 168, ty), line, ink, f_bullet, "rm")
            ty += b_step
        y_cursor += card_h + (20 if H == 1350 else 28)

    # CTA strip above footer
    draw_rounded_card(draw, (64, cta_top, W - 64, cta_top + 66), 20, soft_teal)
    _draw_ar_text(draw, (W // 2, cta_top + 33), cta, primary_dark, f_cta, "mm")

    # Footer bar
    draw.rectangle([0, H - footer_h + 10, W, H], fill=white)
    draw.line([(0, H - footer_h + 10), (W, H - footer_h + 10)], fill=(221, 232, 235), width=2)

    _draw_ar_text(draw, (W - 68, H - footer_h + 62), clinic_name, ink, f_clinic, "ra")
    if handle:
        draw.text((W - 68, H - footer_h + 108), handle, fill=muted, font=f_handle, anchor="ra")

    _draw_ar_text(draw, (68, H - footer_h + 84), "محتوى تثقيفي · لا يغني عن الفحص الطبي", muted, f_handle, "lm")

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    img.save(output_path, "PNG", optimize=True)
    return output_path


def render_app_icon(output_path: str, size: int, brand_color: str = "#0D6E6E") -> str:
    """Create crisp medical studio icon for PWA home screen."""
    primary = hex_to_rgb(brand_color)
    img = Image.new("RGBA", (size, size), primary + (255,))
    draw = ImageDraw.Draw(img)

    pad = int(size * 0.22)
    mid = size // 2
    thick = max(8, int(size * 0.11))
    # Subtle soft circle
    draw.ellipse([int(size * 0.12), int(size * 0.12), int(size * 0.88), int(size * 0.88)], fill=(255, 255, 255, 34))
    # Crisp white medical cross
    draw.rounded_rectangle([mid - thick, pad, mid + thick, size - pad], radius=thick, fill=(255, 255, 255, 255))
    draw.rounded_rectangle([pad, mid - thick, size - pad, mid + thick], radius=thick, fill=(255, 255, 255, 255))
    # Small warm coral heart/dot center accent
    r = max(6, int(size * 0.055))
    draw.ellipse([mid - r, mid - r, mid + r, mid + r], fill=(217, 107, 79, 255))

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    img.convert("RGB").save(output_path, "PNG", optimize=True)
    return output_path


if __name__ == "__main__":
    base = Path(__file__).resolve().parent.parent
    render_app_icon(str(base / "icons" / "icon-192.png"), 192)
    render_app_icon(str(base / "icons" / "icon-512.png"), 512)
    print("Icons rendered successfully.")
