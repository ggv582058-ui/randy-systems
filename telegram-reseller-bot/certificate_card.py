"""Compact certificate preview with the app logo embedded in the card."""

from __future__ import annotations

import io
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


def _font(size: int, bold: bool = False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(f"/usr/share/fonts/truetype/dejavu/{name}", size)


def _short(value, limit=28):
    value = str(value or "—")
    return value if len(value) <= limit else value[:limit - 1] + "…"


def file_icon(kind: str) -> bytes:
    """Bundled thumbnail for a P12 or provisioning document in Telegram."""
    green = kind == "p12"
    picture = Image.new("RGB", (320, 320), "#0a241d" if green else "#101e37")
    draw = ImageDraw.Draw(picture)
    accent = "#45e0a0" if green else "#75afff"
    fill = "#14523d" if green else "#1c416d"
    draw.rounded_rectangle((27, 27, 293, 293), radius=61, fill=fill, outline=accent, width=5)
    draw.rounded_rectangle((79, 59, 241, 254), radius=21, fill="#effff7" if green else "#eff6ff")
    draw.polygon(((200, 59), (241, 100), (200, 100)), fill="#a4d9bf" if green else "#a7c5ed")
    draw.line((106, 130, 211, 130), fill=fill, width=8)
    draw.line((106, 153, 193, 153), fill=fill, width=8)
    draw.rounded_rectangle((90, 178, 230, 230), radius=13, fill="#087b51" if green else "#2e6cb5")
    draw.text((160, 204), "P12" if green else "PROFILE", anchor="mm", font=_font(27 if green else 17, True), fill="white")
    output = io.BytesIO()
    picture.save(output, format="JPEG", quality=91, optimize=True)
    return output.getvalue()



def _crystal(width, height, green=False):
    picture = Image.new("RGB", (width, height), "#040c19")
    draw = ImageDraw.Draw(picture)
    for y in range(height):
        ratio = y / max(1, height - 1)
        draw.line((0, y, width, y), fill=(3 + int(7 * ratio), 14 + int(18 * ratio), 13 + int(12 * ratio)) if green else (4 + int(7 * ratio), 12 + int(15 * ratio), 27 + int(27 * ratio)))
    edge = "#37dba0" if green else "#319cff"
    draw.rounded_rectangle((12, 12, width-13, height-13), radius=32, outline=edge, width=3)
    draw.rounded_rectangle((19, 19, width-20, height-20), radius=28, outline="#16493d" if green else "#173b70", width=2)
    for i in range(4):
        x = width - 60 - i * 72
        draw.line((x, 24, x - 110, 112), fill="#12664c" if green else "#194d89", width=2)
    return picture, draw


def _jpeg(picture):
    out = io.BytesIO()
    picture.save(out, format="JPEG", quality=90, optimize=True)
    return out.getvalue()


def _fit(draw, text, max_width, size, bold=True):
    while size > 14 and draw.textlength(text, font=_font(size, bold)) > max_width:
        size -= 1
    return _font(size, bold)


def _panel(draw, box, green=False):
    draw.rounded_rectangle(box, radius=19, fill="#0b2c24" if green else "#0b2341", outline="#24745d" if green else "#285f9a", width=2)
    x, y, right, bottom = box
    draw.line((x+22, y+2, right-22, y+2), fill="#62ebba" if green else "#78caff", width=2)

def certificate_card(order, logo: bytes | None = None, app: str | None = None) -> bytes:
    picture, draw = _crystal(960, 440)
    draw.text((48, 43), "RS  /  RANDY MOD", font=_font(24, True), fill="#73c5ff")
    draw.text((48, 84), "TU CERTIFICADO", font=_font(43, True), fill="white")
    draw.rounded_rectangle((685, 45, 909, 99), radius=25, fill="#103f35", outline="#48e1a5", width=2)
    draw.text((797, 72), "FIRMADO" if order["status"] == "completed" else "EN PROCESO", anchor="mm", font=_font(23, True), fill="#adffdf")
    draw.line((48, 145, 910, 145), fill="#3d9df3", width=2)
    _panel(draw, (48, 170, 910, 258))
    name = _short(order["display_name"], 40)
    draw.text((72, 182), "TITULAR", font=_font(19, True), fill="#8eb9e7")
    draw.text((72, 208), name, font=_fit(draw, name, 805, 32), fill="#ffffff")
    _panel(draw, (48, 277, 465, 370))
    _panel(draw, (482, 277, 910, 370))
    draw.text((72, 292), "DISPOSITIVO", font=_font(19, True), fill="#8eb9e7")
    draw.text((72, 321), "iPad" if order["device"] == "ipad" else "iPhone", font=_font(31, True), fill="white")
    draw.text((506, 292), "PLAN", font=_font(19, True), fill="#8eb9e7")
    draw.text((506, 321), "#" + str(order["plan_id"]), font=_font(31, True), fill="white")
    draw.text((48, 393), "PRIVATE ACCESS  /  P12 + MOBILEPROVISION + GBOX", font=_font(18, True), fill="#83bde9")
    return _jpeg(picture)


def app_tile(logo: bytes | None, name: str = "GBox") -> bytes:
    """Small app listing with a real logo, like a Telegram app preview."""
    green = name == "GBox"
    picture, draw = _crystal(960, 245, green)
    draw.rounded_rectangle((16, 15, 943, 229), radius=38, fill="#092b23" if green else "#0a1b38", outline="#42f0ac" if green else "#409dff", width=3)
    draw.rounded_rectangle((43, 39, 209, 205), radius=34, fill="#006d4a" if green else "#21497a")
    if logo:
        try:
            with Image.open(io.BytesIO(logo)) as source:
                icon = ImageOps.fit(source.convert("RGB"), (146, 146))
                mask = Image.new("L", (146, 146), 0)
                ImageDraw.Draw(mask).rounded_rectangle((0, 0, 145, 145), radius=28, fill=255)
                picture.paste(icon, (53, 49), mask)
        except (OSError, ValueError):
            logo = None
    if not logo:
        draw.text((126, 121), name[0], anchor="mm", font=_font(85, True), fill="#99daff")
    draw.text((246, 59), "RANDY MOD  /  INSTALACIÓN PRIVADA", font=_font(19, True), fill="#93ffce" if green else "#8dbdec")
    draw.text((244, 94), name, font=_font(54, True), fill="#ffffff")
    draw.text((246, 164), "Firma privada para tu dispositivo iOS", font=_font(25), fill="#cdf8e4" if green else "#c4dcf5")
    output = io.BytesIO()
    picture.save(output, format="JPEG", quality=86, optimize=True)
    return output.getvalue()


def purchase_offer_card(cover: bytes | None, price: str, validity: str) -> bytes:
    picture, draw = _crystal(960, 580)
    draw.text((48, 43), "RS  /  RANDY MOD", font=_font(25, True), fill="#85cfff")
    draw.text((48, 85), "CERTIFICATE SYSTEM", font=_font(43, True), fill="white")
    draw.text((48, 140), "iOS  /  SECURE PURCHASE", font=_font(23, True), fill="#90cfff")
    if cover:
        try:
            with Image.open(io.BytesIO(cover)) as source:
                icon = ImageOps.fit(source.convert("RGB"), (118, 118))
                mask = Image.new("L", icon.size)
                ImageDraw.Draw(mask).rounded_rectangle((0,0,117,117), radius=23, fill=255)
                picture.paste(icon, (790, 42), mask)
        except (OSError, ValueError):
            pass
    draw.line((48, 192, 910, 192), fill="#47b3ff", width=2)
    for i, (label, value) in enumerate((("PRECIO",str(price)), ("VALIDEZ",str(validity)), ("GARANTÍA","50 días"))):
        x = 48+i*290
        _panel(draw, (x, 221, x+274, 347))
        draw.text((x+20, 242), label, font=_font(20, True), fill="#87b7e8")
        draw.text((x+20, 281), value, font=_fit(draw, value, 234, 34), fill="white")
    _panel(draw, (48, 374, 910, 489))
    draw.text((72, 393), "P12 + MobileProvision + GBox", font=_font(30, True), fill="#d9efff")
    draw.text((72, 441), "Entrega privada  /  Registro por UDID", font=_font(23), fill="#9fc9f0")
    draw.text((48, 528), "RS SYSTEMS  /  CERTIFICATE SERVICE", font=_font(19, True), fill="#72baff")
    return _jpeg(picture)
