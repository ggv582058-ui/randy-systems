from __future__ import annotations

import asyncio
import hashlib
import hmac
import threading
import html
import io
import json
import logging
import os
import re
import secrets
import signal
import sqlite3
import time
import zipfile
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlparse, urlsplit
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto, InputMediaVideo, InputMediaDocument, KeyboardButton, MessageEntity, ReplyKeyboardMarkup, Update, WebAppInfo
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import Application, ApplicationBuilder, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from config import load_settings
from chungchi_api import ChungChiClient, ChungChiError
from database import Database, InsufficientBalance, NotApproved, NotFound, OutOfStock, ProductRestricted, StoreError
from health import BotHTTPServer, HealthHandler
from zentry_api import ZentryClient, ZentryError
from admin_records import AdminRecords
from external_keys import ExternalKeys
from stock_keys import StockKeys
from typography import DeveloperBot, developer_text
import emoji_style
from emoji_style import GLOBAL_SLOTS


logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("randy-reseller")
settings = load_settings()
db = Database(settings.database_path)
admin_records = AdminRecords(db)
stock_keys = StockKeys(db)
zentry = ZentryClient(
    settings.zentry_base_url,
    settings.zentry_seller_key,
    settings.zentry_seller_secret,
)
external_keys = ExternalKeys(db, zentry)
chungchi = ChungChiClient(settings.chungchi_base_url, settings.chungchi_api_key)
_delivery_in_progress: set[int] = set()
_delivery_retry_after: dict[int, float] = {}
_delivery_notice_sent: set[int] = set()
_wait_status_updated: dict[int, float] = {}


ADMIN_MENU = ReplyKeyboardMarkup(
    [[KeyboardButton("📦 Productos"), KeyboardButton("🔑 Añadir keys")],
     [KeyboardButton("📎 Archivos"), KeyboardButton("🎨 Multimedia")],
     [KeyboardButton("➕ Crear socio"), KeyboardButton("👥 Revendedores")],
     [KeyboardButton("💳 Recargas"), KeyboardButton("📢 Anuncio global")],
     [KeyboardButton("⚡ API Zentry"), KeyboardButton("🛡️ Control keys")],
     [KeyboardButton("📊 Estadísticas"), KeyboardButton("🌐 Idioma / Language")],
     [KeyboardButton("👤 Clientes"), KeyboardButton("🍎 Certificados")],
     [KeyboardButton("📚 Compras"), KeyboardButton("💎 API RS Premium")]],
    resize_keyboard=True,
)
ADMIN_MENU_EN = ReplyKeyboardMarkup(
    [[KeyboardButton("📦 Products"), KeyboardButton("🔑 Add keys")],
     [KeyboardButton("📎 Files"), KeyboardButton("🎨 Media")],
     [KeyboardButton("➕ Create partner"), KeyboardButton("👥 Resellers")],
     [KeyboardButton("💳 Top-ups"), KeyboardButton("📢 Global announcement")],
     [KeyboardButton("⚡ Zentry API"), KeyboardButton("🛡️ Key control")],
     [KeyboardButton("📊 Statistics"), KeyboardButton("🌐 Language / Idioma")],
     [KeyboardButton("👤 Customers"), KeyboardButton("🍎 Certificates")],
     [KeyboardButton("📚 Purchases"), KeyboardButton("💎 RS Premium API")]],
    resize_keyboard=True,
)
VIP_ADMIN_MENU = ReplyKeyboardMarkup(
    [[KeyboardButton("🛡️ Control keys")], [KeyboardButton("🌐 Idioma / Language")]], resize_keyboard=True
)
VIP_ADMIN_MENU_EN = ReplyKeyboardMarkup(
    [[KeyboardButton("🛡️ Key control")], [KeyboardButton("🌐 Language / Idioma")]], resize_keyboard=True
)
USER_MENU = ReplyKeyboardMarkup(
    [[KeyboardButton("🍎 Certificado iOS"), KeyboardButton("🔑 Use Key")],
     [KeyboardButton("🔍 Check UDID"), KeyboardButton("⚙️ Settings")],
     [KeyboardButton("🛒 Comprar keys"), KeyboardButton("💳 Recargar saldo")],
     [KeyboardButton("🔑 Mis keys"), KeyboardButton("🔍 Consultar key")],
     [KeyboardButton("👤 Mi cuenta"), KeyboardButton("🧾 Historial")],
     [KeyboardButton("🆘 Soporte"), KeyboardButton("🌐 Idioma / Language")],
    ],
    resize_keyboard=True,
)
USER_MENU_EN = ReplyKeyboardMarkup(
    [[KeyboardButton("🍎 iOS Certificate"), KeyboardButton("🔑 Use Key")],
     [KeyboardButton("🔍 Check UDID"), KeyboardButton("⚙️ Settings")],
     [KeyboardButton("🛒 Buy keys"), KeyboardButton("💳 Add balance")],
     [KeyboardButton("🔑 My keys"), KeyboardButton("🔍 Check key")],
     [KeyboardButton("👤 My account"), KeyboardButton("🧾 History")],
     [KeyboardButton("🆘 Support"), KeyboardButton("🌐 Language / Idioma")]],
    resize_keyboard=True,
)


def announcement_panel(now: datetime | None = None) -> str:
    """Show the next local send and a countdown for the admin panel."""
    now = now or datetime.now(ZoneInfo("America/New_York"))
    rows = db.scheduled_announcements()
    active = []
    for row in rows:
        if not row["enabled"]:
            continue
        scheduled = datetime.combine(now.date(), datetime.strptime(row["send_time"], "%H:%M").time(),
                                     tzinfo=now.tzinfo)
        if scheduled <= now:
            scheduled += timedelta(days=1)
        active.append((scheduled, row))
    schedule_list = " · ".join(f"{'🟢' if row['enabled'] else '⏸️'} {row['send_time']}"
                                for row in rows) or "Sin horarios"
    if not active:
        next_send = "⏸️ No hay envíos activos."
    else:
        scheduled, _ = min(active, key=lambda item: item[0].astimezone(timezone.utc))
        remaining = max(0, int((scheduled.astimezone(timezone.utc) - now.astimezone(timezone.utc)).total_seconds()))
        hours, minutes = divmod((remaining + 59) // 60, 60)
        day = "hoy" if scheduled.date() == now.date() else "mañana"
        next_send = (f"📨 <b>Próximo envío:</b> {day} a las <b>{scheduled:%H:%M}</b>\n"
                     f"⏳ <b>Faltan:</b> {hours} h {minutes:02d} min")
    return ("📢 <b>Anuncio global · todos los vendedores</b>\n"
            f"{next_send}\n\n🕒 <b>Todos los días · Nueva York</b>\n{schedule_list}\n\n"
            "📷 Foto + 🎬 video + ⚠️ pasos del parche en cada aviso.\n"
            "Toca «Actualizar tiempo» para consultar la cuenta regresiva.")


def announcement_buttons() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🔄 Actualizar tiempo", callback_data="announcement:refresh")],
        [InlineKeyboardButton("👁️ Ver aviso antes de enviar", callback_data="announcement:preview")],
        [InlineKeyboardButton("📤 Enviar ahora", callback_data="announcement:now")],
        [InlineKeyboardButton("🗓️ Programar diario", callback_data="announcement:daily")],
        [InlineKeyboardButton("⏸️ Pausar diario", callback_data="announcement:pause")],
        [InlineKeyboardButton("▶️ Reactivar diario", callback_data="announcement:resume")],
    ])
CERTIFICATE_MENU = ReplyKeyboardMarkup(
    [[KeyboardButton("👋 Welcome!")],
     [KeyboardButton("🍎 Certificado iOS")],
     [KeyboardButton("🔍 Check UDID"), KeyboardButton("🔑 Use Key")],
     [KeyboardButton("⚙️ Settings")]],
    resize_keyboard=True,
)
CERTIFICATE_MENU_EN = ReplyKeyboardMarkup(
    [[KeyboardButton("👋 Welcome!")],
     [KeyboardButton("🍎 iOS Certificate")],
     [KeyboardButton("🔍 Check UDID"), KeyboardButton("🔑 Use Key")],
     [KeyboardButton("⚙️ Settings")]],
    resize_keyboard=True,
)
PENDING_MENU = ReplyKeyboardMarkup(
    [[KeyboardButton("🔐 Iniciar sesión"), KeyboardButton("📨 Solicitar acceso")],
     [KeyboardButton("🌐 Idioma / Language")]], resize_keyboard=True
)
PENDING_MENU_EN = ReplyKeyboardMarkup(
    [[KeyboardButton("🔐 Sign in"), KeyboardButton("📨 Request access")],
     [KeyboardButton("🌐 Language / Idioma")]], resize_keyboard=True
)


def language_of(user) -> str:
    return user["language"] if user and user["language"] in ("es", "en") else "es"


def is_vip_row(user) -> bool:
    return bool(user and user["role"] == "reseller" and user["tier"] == "vip")


CERTIFICATE_MENU_ACTIONS = {"ios", "use_key", "my_certificate", "check_udid", "settings",
                            "balance", "account", "support", "language"}
PRODUCT_MENU_ACTIONS = {"settings", "buy", "balance", "my_keys", "lookup_key",
                        "account", "history", "support", "language"}


def access_scope(user) -> str:
    return user["access_scope"] if user and "access_scope" in user.keys() else "all"


def scope_allows(user, section: str) -> bool:
    return not user or user["role"] == "admin" or access_scope(user) in ("all", section)


def user_menu(language: str, scope: str = "all"):
    markup = USER_MENU_EN if language == "en" else USER_MENU
    styled = style_menu(markup, "seller")
    if scope == "all":
        return styled
    allowed = CERTIFICATE_MENU_ACTIONS if scope == "certificates" else PRODUCT_MENU_ACTIONS
    rows = [[button for column, button in enumerate(row)
             if menu_slot("seller", row_number, column).removeprefix("seller_") in allowed]
            for row_number, row in enumerate(styled.keyboard)]
    return ReplyKeyboardMarkup([row for row in rows if row], resize_keyboard=True)


EMOJI_MENU_GROUPS = {
    "seller": ("Menú de vendedores", USER_MENU),
    "admin": ("Menú de administración", ADMIN_MENU),
    "vip": ("Menú VIP", VIP_ADMIN_MENU),
    "access": ("Menú de acceso", PENDING_MENU),
    "certificate": ("Menú del certificado", CERTIFICATE_MENU),
}

MENU_SLOT_NAMES = {
    "seller": (("ios", "use_key"), ("check_udid", "settings"),
               ("buy", "balance"), ("my_keys", "lookup_key"),
               ("account", "history"), ("support", "language")),
    "admin": (("products", "add_keys"), ("files", "media"),
              ("partner", "resellers"), ("topups", "announcement"),
              ("zentry", "control_keys"), ("stats", "language")),
    "vip": (("control_keys",), ("language",)),
    "access": (("login", "request"), ("language",)),
    "certificate": (("welcome",), ("ios",), ("check_udid", "use_key"), ("settings",)),
}
MENU_ACTION_LABELS = {
    "Welcome!": "welcome", "Certificado iOS": "ios", "iOS Certificate": "ios",
    "Use Key": "use_key", "Check UDID": "check_udid",
    "Tu certificado": "my_certificate", "My certificate": "my_certificate",
    "Settings": "settings", "Comprar keys": "buy", "Buy keys": "buy",
    "Recargar saldo": "balance", "Add balance": "balance",
    "Mis keys": "my_keys", "My keys": "my_keys",
    "Consultar key": "lookup_key", "Check key": "lookup_key",
    "Mi cuenta": "account", "My account": "account",
    "Historial": "history", "History": "history",
    "Soporte": "support", "Support": "support",
    "Idioma / Language": "language", "Language / Idioma": "language",
    "Productos": "products", "Products": "products",
    "Añadir keys": "add_keys", "Add keys": "add_keys",
    "Archivos": "files", "Files": "files", "Multimedia": "media", "Media": "media",
    "Crear socio": "partner", "Create partner": "partner",
    "Revendedores": "resellers", "Resellers": "resellers",
    "Recargas": "topups", "Top-ups": "topups",
    "Anuncio global": "announcement", "Global announcement": "announcement",
    "API Zentry": "zentry", "Zentry API": "zentry",
    "API RS Premium": "rs_premium", "RS Premium API": "rs_premium",
    "Control keys": "control_keys", "Key control": "control_keys",
    "Estadísticas": "stats", "Statistics": "stats",
    "Iniciar sesión": "login", "Sign in": "login",
    "Solicitar acceso": "request", "Request access": "request",
    "Clientes": "clients", "Customers": "clients",
    "Certificados": "certificates", "Certificates": "certificates",
    "Compras": "purchases", "Purchases": "purchases",
}


def current_group_markup(group: str):
    return {"seller": USER_MENU, "admin": ADMIN_MENU, "vip": VIP_ADMIN_MENU,
            "access": PENDING_MENU, "certificate": CERTIFICATE_MENU}[group]


def plain_button_label(label: str) -> str:
    return label.split(" ", 1)[-1] if " " in label else label
EXTRA_EMOJI_SLOTS = {
    "get_certificate": "Obtener certificado",
    "web_certificate": "Mi certificado en la web",
    "prepare_gbox": "Preparar GBox",
    "prepare_esign": "Preparar ESign",
    "open_gbox": "Abrir GBox",
    "open_esign": "Abrir ESign",
    "confirm_purchase": "Confirmar compra",
}
MESSAGE_EMOJI_SLOTS = {
    **GLOBAL_SLOTS,
    "account_title": "Mi cuenta · título", "account_user": "Mi cuenta · usuario",
    "account_rank": "Mi cuenta · rango", "account_balance": "Mi cuenta · saldo",
    "receipt_title": "Entrega de key · título", "receipt_product": "Entrega · producto",
    "receipt_key": "Entrega · key", "receipt_reference": "Entrega · referencia",
    "receipt_duration": "Entrega · duración", "receipt_expiry": "Entrega · vencimiento",
    "receipt_balance": "Entrega · saldo", "receipt_activation": "Entrega · activación",
    "certificate_paid": "Certificado · key entregada",
}


def menu_slot(group: str, row: int, column: int) -> str:
    label = current_group_markup(group).keyboard[row][column].text
    name = MENU_ACTION_LABELS.get(plain_button_label(label))
    if not name:
        raise ValueError(f"No hay ID de menú para {group}: {label}")
    return name if group == "certificate" and name != "settings" else f"{group}_{name}"


def menu_button_label(slot: str) -> str:
    for group, (group_label, _) in EMOJI_MENU_GROUPS.items():
        markup = current_group_markup(group)
        for row, buttons in enumerate(markup.keyboard):
            for column, button in enumerate(buttons):
                if slot == menu_slot(group, row, column):
                    return f"{group_label} · {button.text}"
    return (EXTRA_EMOJI_SLOTS | MESSAGE_EMOJI_SLOTS).get(slot, {"gbox": "GBox", "esign": "ESign"}.get(slot, slot))


def emoji_button(label: str, slot: str, **kwargs) -> InlineKeyboardButton:
    emoji_id = certificate_emoji(slot)
    if emoji_id and re.match(r"^[^\w\s]+\s", label):
        label = label.split(" ", 1)[1]
    return InlineKeyboardButton(label, icon_custom_emoji_id=emoji_id, **kwargs)


def style_menu(markup: ReplyKeyboardMarkup, group: str) -> ReplyKeyboardMarkup:
    rows = []
    for row_number, row in enumerate(markup.keyboard):
        buttons = []
        for column, button in enumerate(row):
            emoji_id = certificate_emoji(menu_slot(group, row_number, column))
            label = button.text.split(" ", 1)[-1] if emoji_id and " " in button.text else button.text
            buttons.append(KeyboardButton(label, icon_custom_emoji_id=emoji_id))
        rows.append(buttons)
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


def canonical_menu_text(value: str) -> str:
    for group in EMOJI_MENU_GROUPS:
        markup = current_group_markup(group)
        for row in markup.keyboard:
            for button in row:
                if value in (button.text.split(" ", 1)[-1], developer_text(button.text),
                             developer_text(button.text.split(" ", 1)[-1])):
                    return button.text
    for markup in (USER_MENU_EN, ADMIN_MENU_EN, VIP_ADMIN_MENU_EN, PENDING_MENU_EN, CERTIFICATE_MENU_EN):
        for row in markup.keyboard:
            for button in row:
                if value in (button.text.split(" ", 1)[-1], developer_text(button.text),
                             developer_text(button.text.split(" ", 1)[-1])):
                    return button.text
    return value


CERTIFICATE_EMOJI_DEFAULTS = {
    "welcome": "5319007286004299794",
    "ios": "5278343321624787703",
    "use_key": "5454386656628991407",
    "check_udid": "5429571366384842791",
    "gbox": "",
    "esign": "",
}


def certificate_emoji(slot: str) -> str | None:
    if slot not in CERTIFICATE_EMOJI_DEFAULTS and slot not in EXTRA_EMOJI_SLOTS and slot not in MESSAGE_EMOJI_SLOTS and not any(
        slot == menu_slot(group, row, column)
        for group in EMOJI_MENU_GROUPS
        for markup in (current_group_markup(group),)
        for row, buttons in enumerate(markup.keyboard)
        for column, _ in enumerate(buttons)
    ):
        return None
    try:
        value = db.private_setting(f"certemoji:{slot}")
        if not value:
            for group, (_, markup) in EMOJI_MENU_GROUPS.items():
                for row, buttons in enumerate(markup.keyboard):
                    for column, _ in enumerate(buttons):
                        legacy = MENU_SLOT_NAMES[group]
                        if row >= len(legacy) or column >= len(legacy[row]):
                            continue
                        old_name = legacy[row][column]
                        old_slot = old_name if group == "certificate" and old_name != "settings" else f"{group}_{old_name}"
                        if slot == old_slot and slot not in CERTIFICATE_EMOJI_DEFAULTS:
                            value = db.private_setting(f"certemoji:{group}_{row}_{column}")
    except sqlite3.OperationalError:
        value = ""
    return None if value == "-" else value or CERTIFICATE_EMOJI_DEFAULTS.get(slot) or None


emoji_style.resolve_icon = certificate_emoji


def certificate_menu(language: str, custom_icons: bool = False):
    if not custom_icons:
        return CERTIFICATE_MENU_EN if language == "en" else CERTIFICATE_MENU
    return style_menu(CERTIFICATE_MENU_EN if language == "en" else CERTIFICATE_MENU, "certificate")


async def reply_certificate_menu(message, text: str, language: str, **kwargs):
    try:
        return await message.reply_text(text, reply_markup=certificate_menu(language, custom_icons=True), **kwargs)
    except BadRequest as exc:
        if not any(part in str(exc).lower() for part in ("emoji", "button", "icon")):
            raise
        return await message.reply_text(text, reply_markup=certificate_menu(language), **kwargs)


def pending_menu(language: str):
    return style_menu(PENDING_MENU_EN if language == "en" else PENDING_MENU, "access")


def admin_menu(user):
    language = language_of(user)
    if user["role"] == "admin":
        return style_menu(ADMIN_MENU_EN if language == "en" else ADMIN_MENU, "admin")
    return style_menu(VIP_ADMIN_MENU_EN if language == "en" else VIP_ADMIN_MENU, "vip")


def money(cents: int) -> str:
    return f"${cents / 100:.2f}"


def product_name_html(product) -> str:
    return product["name_html"] or html.escape(product["name"])


@lru_cache(maxsize=1)
def randy_cover() -> bytes:
    try:
        return Path(__file__).with_name("randy-mod-cover.jpg").read_bytes()
    except OSError:
        log.warning("La portada Randy Mod no está disponible")
        return b""


def product_cover(product, media) -> tuple[bytes, str]:
    if media and media["photo_data"]:
        return media["photo_data"], media["photo_name"] or "product.jpg"
    if "randy" in product["name"].lower() and "mod" in product["name"].lower():
        return randy_cover(), "randy-mod-cover.jpg"
    return b"", ""


def custom_emoji_id(message) -> str:
    return next((entity.custom_emoji_id for entity in (message.entities or ())
                 if entity.type == MessageEntity.CUSTOM_EMOJI), "")


def parse_amount(value: str) -> int:
    try:
        amount = Decimal(value.replace("$", "").replace(",", "").strip())
        cents = int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        raise ValueError("Cantidad inválida")
    if cents <= 0 or cents > 10_000_000:
        raise ValueError("Cantidad fuera de rango")
    return cents


def format_date(value: str) -> str:
    return datetime.fromisoformat(value).astimezone(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")


DEFAULT_KEY_RECEIPT_TITLE = "RS SYSTEMS · LICENCIA ENTREGADA"
ANNOUNCEMENT_HEADING = "𝙍𝘼𝙉𝘿𝙔 𝙈𝙊𝘿 // 𝘼𝙑𝙄𝙎𝙊"


def branded_announcement(body: str, caption: bool = False) -> str:
    header = ANNOUNCEMENT_HEADING + "\n\n"
    return header + body if len(header + body) <= (1024 if caption else 4096) else body


def message_icon(slot: str, fallback: str) -> str:
    emoji_id = certificate_emoji(slot)
    return f'<tg-emoji emoji-id="{emoji_id}">{fallback}</tg-emoji>' if emoji_id else fallback


async def reply_with_icons(message, body: str, **kwargs):
    try:
        return await message.reply_text(body, parse_mode=ParseMode.HTML, **kwargs)
    except BadRequest as exc:
        if "emoji" not in str(exc).lower():
            raise
        return await message.reply_text(re.sub(r'<tg-emoji[^>]*>(.*?)</tg-emoji>', r'\1', body),
                                        parse_mode=ParseMode.HTML, **kwargs)


def key_receipt_text(sale: dict) -> str:
    template = db.private_setting("key_receipt_template_html")
    if template:
        fields = {"producto": sale['product_name'], "key": sale['key'], "referencia": f"#{sale['order_id']}",
                  "dias": str(sale['duration_days']), "vence": format_date(sale['expires_at']),
                  "saldo": money(sale['balance_cents']), "instrucciones": sale['instructions']}
        for name, value in fields.items():
            replacement = html.escape(str(value))
            if name == "key" and "<code>{key}</code>" not in template:
                replacement = f"<code>{replacement}</code>"
            template = template.replace("{" + name + "}", replacement)
        return template
    title = db.private_setting("key_receipt_title") or DEFAULT_KEY_RECEIPT_TITLE
    title_html = db.private_setting("key_receipt_title_html") or html.escape(title)
    custom_footer = db.private_setting("key_receipt_footer")
    footer_html = (db.private_setting("key_receipt_footer_html") or html.escape(custom_footer) if custom_footer else
                   "Puedes revisar el tiempo restante cuando quieras en <b>🔑 Mis keys</b>.")
    return (
        f"{message_icon('receipt_title', '🎉')} <b>{title_html}</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{message_icon('receipt_product', '📦')} Producto: <b>{html.escape(sale['product_name'])}</b>\n"
        f"{message_icon('receipt_key', '🔑')} Tu key: <code>{html.escape(sale['key'])}</code>\n"
        f"{message_icon('receipt_reference', '🧾')} Referencia: <code>#{sale['order_id']}</code>\n"
        f"{message_icon('receipt_duration', '⏳')} Duración: <b>{sale['duration_days']} días</b>\n"
        f"{message_icon('receipt_expiry', '⌛')} Vence: <b>{format_date(sale['expires_at'])}</b>\n"
        f"{message_icon('receipt_balance', '💰')} Saldo restante: <b>{money(sale['balance_cents'])}</b>\n\n"
        f"{message_icon('receipt_activation', '📋')} <b>Activación</b>\n{html.escape(sale['instructions'])}\n\n"
        + footer_html
    )



def premium_license_card(name, rows, cover=None, receipt=False, instructions=""):
    """Render dynamic glass artwork; credentials remain copyable Telegram text."""
    import unicodedata
    from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter

    def clean(value):
        # DejaVu cannot display Telegram custom emoji. Preserve letters and
        # punctuation, but remove pictographic characters and joiners.
        return "".join(c for c in str(value or "") if
                       unicodedata.category(c) not in ("So", "Cf", "Cs")
                       and c not in "\ufe0f\ufe0e").strip()

    @lru_cache(maxsize=64)
    def font(size, bold=False):
        return ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", size)

    width = 1080
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines = []
    if receipt and instructions:
        for paragraph in str(instructions).splitlines():
            words = clean(paragraph).split()
            line = ""
            for word in words:
                if probe.textlength((line + " " + word).strip(), font=font(29)) > 910 and line:
                    lines.append(line)
                    line = word
                else:
                    line = (line + " " + word).strip()
            if line:
                lines.append(line)
        if len(lines) > 19:
            lines = lines[:18] + ["Consulta las instrucciones completas en el mensaje."]
    height = 630 + (96 + len(lines) * 37 if lines else 0)
    image = Image.new("RGB", (width, height), "#07111e")
    draw = ImageDraw.Draw(image)
    for y in range(height):
        t = y / max(height - 1, 1)
        draw.line((0, y, width, y), fill=(5 + int(5*t), 12 + int(12*t), 25 + int(22*t)))
    # Layered light sources and crystalline facets.
    glow = Image.new("RGB", image.size)
    gd = ImageDraw.Draw(glow)
    gd.ellipse((-350, -260, 490, 410), fill=(8, 60, 129))
    gd.ellipse((700, -180, 1350, 510), fill=(6, 52, 114))
    gd.ellipse((760, height-290, 1400, height+160), fill=(4, 40, 90))
    glow = glow.filter(ImageFilter.GaussianBlur(105))
    from PIL import ImageChops
    image = ImageChops.add(image, glow)
    draw = ImageDraw.Draw(image)
    for points, color in [
        ([(0,0),(290,0),(0,220)],"#112e4d"),
        ([(0,0),(175,0),(0,115)],"#214b70"),
        ([(1080,0),(885,0),(1080,210)],"#102e51"),
        ([(1080,0),(1020,0),(1080,91)],"#39749a"),
        ([(0,height),(0,height-140),(150,height)],"#123358"),
        ([(1080,height),(895,height),(1080,height-192)],"#153b5e"),
    ]:
        draw.polygon(points, fill=color)
    draw.rounded_rectangle((16, 16, 1063, height-17), radius=39, outline="#467dac", width=2)
    draw.rounded_rectangle((23, 23, 1056, height-24), radius=34, outline="#1b436a", width=2)
    for xy in [(28,145,145,28),(935,28,1052,145),(28,height-145,145,height-28),(935,height-28,1052,height-145)]:
        draw.line(xy, fill="#63bfff", width=3)

    def fitted(value, xy, size, max_width, fill="#edf7ff", bold=False):
        value = " ".join(clean(value).split())
        while size > 16 and draw.textlength(value, font=font(size, bold)) > max_width:
            size -= 1
        if draw.textlength(value, font=font(size, bold)) > max_width:
            while value and draw.textlength(value + "…", font=font(size, bold)) > max_width:
                value = value[:-1]
            value += "…"
        draw.text(xy, value, font=font(size, bold), fill=fill)

    def glass(x, y, w, h, accent="#62baff", green=False):
        draw.rounded_rectangle((x-2,y-2,x+w+2,y+h+2), radius=24, outline="#284b6f", width=3)
        tile = Image.new("RGB", (w,h))
        td = ImageDraw.Draw(tile)
        for j in range(h):
            t = j / max(h-1,1)
            base = (13+int(10*(1-t)), 31+int(21*(1-t)), 45+int(28*(1-t)))
            if green:
                base = (9+int(7*(1-t)), 37+int(19*(1-t)), 39+int(15*(1-t)))
            td.line((0,j,w,j), fill=base)
        mask = Image.new("L",(w,h))
        ImageDraw.Draw(mask).rounded_rectangle((0,0,w-1,h-1), radius=22, fill=255)
        image.paste(tile,(x,y),mask)
        draw.rounded_rectangle((x,y,x+w-1,y+h-1), radius=22, outline=accent, width=2)
        draw.line((x+24,y+2,x+w-24,y+2), fill="#c1e9ff" if not green else "#b6ffe2", width=2)
        draw.line((x+24,y+h-3,x+w-24,y+h-3), fill="#285e88", width=2)

    fitted("RS SYSTEMS   /   " + ("LICENCIA ENTREGADA" if receipt else "LICENCIA PREMIUM"),
           (49,43), 29, 980, "#cdeeff", True)
    draw.line((48,88,1031,88), fill="#3b83c4", width=2)
    glass(53,110,220,205)
    if cover:
        try:
            with Image.open(io.BytesIO(cover)) as source:
                logo = ImageOps.fit(source.convert("RGB"), (204,189))
                mask = Image.new("L",logo.size)
                ImageDraw.Draw(mask).rounded_rectangle((0,0,203,188),radius=17,fill=255)
                image.paste(logo,(61,118),mask)
        except (OSError, ValueError):
            cover = None
    if not cover:
        draw.text((163,205),"RS",font=font(76,True),fill="#b8e7ff",anchor="mm")
        draw.text((163,268),"SYSTEMS",font=font(22,True),fill="#8ac6fa",anchor="mm")

    fitted("SECURE LICENSE DELIVERY" if receipt else "PREMIUM LICENSE STORE",
           (302,121),22,717,"#83c9ff",True)
    fitted(name,(299,169),45,728,"#f3f9ff",True)
    glass(302,238,716,61,accent="#43cba1" if receipt else "#5ca7e8",green=receipt)
    fitted("COMPRA EXITOSA  /  ENTREGA PRIVADA" if receipt else "ACCESO DIGITAL  /  RS SYSTEMS",
           (324,254),24,670,"#a4ffdc" if receipt else "#bce5ff",True)

    for idx,(label,value) in enumerate(rows):
        col,row = idx%2,idx//2
        x,y = 53+col*489,337+row*113
        green = (label == "ESTADO" and value == "DISPONIBLE") or label in ("PRECIO SOCIO","SALDO RESTANTE")
        glass(x,y,475,99,accent="#45bfa8" if green else "#619bce",green=green)
        fitted(label,(x+22,y+11),19,430,"#a6c7e4",True)
        fitted(value,(x+22,y+39),36,430,"#a9ffde" if green else "#f1f8ff",True)

    if lines:
        top = 569
        glass(53,top,964,73+len(lines)*37)
        fitted("GUÍA DE ACTIVACIÓN  /  RS SYSTEMS",(75,top+15),26,915,"#9fdbff",True)
        draw.line((75,top+53,994,top+53),fill="#386b97",width=2)
        for i,line in enumerate(lines):
            fitted(line,(75,top+63+i*37),29,918,"#e4f1ff")
    footer_y = height-48
    fitted("© 2026 RS SYSTEMS  •  PRIVATE DIGITAL SERVICES",(53,footer_y),20,970,"#9ab8d4",True)
    output = io.BytesIO()
    image.save(output,format="JPEG",quality=93,optimize=True)
    return output.getvalue()


async def send_premium_license_receipt(message, sale):
    """Preserve the editable receipt and native copy; fall back to plain text."""
    from telegram import CopyTextButton

    body = key_receipt_text(sale)
    key = str(sale["key"])
    buttons = (InlineKeyboardMarkup([[InlineKeyboardButton("Copiar key", copy_text=CopyTextButton(key))]])
               if 1 <= len(key) <= 256 else None)
    try:
        cover = randy_cover()
        picture = await asyncio.to_thread(
            premium_license_card, sale["product_name"],
            [("REFERENCIA", f"#{sale['order_id']}"), ("DURACIÓN", f"{sale['duration_days']} días"),
             ("VENCIMIENTO", format_date(sale["expires_at"])), ("SALDO RESTANTE", money(sale["balance_cents"]))],
            cover, True, sale["instructions"])
        photo = io.BytesIO(picture)
        photo.name = "rs-license-receipt.jpg"
        # Keep custom templates intact. Default delivery puts the key directly
        # under the artwork; long activation text is sent separately, collapsed.
        if db.private_setting("key_receipt_template_html"):
            if len(developer_text(body).encode("utf-16-le")) // 2 <= 1024:
                await message.reply_photo(photo, caption=body, reply_markup=buttons, parse_mode=ParseMode.HTML)
                return
            await message.reply_photo(photo)
        else:
            title = db.private_setting("key_receipt_title_html") or html.escape(
                db.private_setting("key_receipt_title") or DEFAULT_KEY_RECEIPT_TITLE)
            caption = (
                f"<b>{title}</b>\n"
                f"🔑 <code>{html.escape(key)}</code>\n"
                f"Referencia: <code>#{sale['order_id']}</code>\n"
                f"Vence: {format_date(sale['expires_at'])}"
            )
            instructions = html.escape(str(sale["instructions"] or ""))
            footer = db.private_setting("key_receipt_footer_html") or html.escape(
                db.private_setting("key_receipt_footer") or "")
            detail = "\n\n" + "<blockquote expandable>" + instructions + "</blockquote>" if instructions else ""
            if footer:
                detail += "\n\n" + footer
            full_caption = caption + detail
            if len(developer_text(full_caption).encode("utf-16-le")) // 2 <= 1024:
                await message.reply_photo(photo, caption=full_caption, reply_markup=buttons, parse_mode=ParseMode.HTML)
                return
            await message.reply_photo(photo, caption=caption, reply_markup=buttons, parse_mode=ParseMode.HTML)
            if detail:
                try:
                    await reply_with_icons(message, "<b>Guía de activación</b>" + detail)
                except BadRequest:
                    await reply_with_icons(message, "<b>Guía de activación</b>\n" + instructions + "\n\n" + footer)
            return
    except Exception as exc:
        log.warning("Premium receipt fallback: %s", type(exc).__name__)
    try:
        await reply_with_icons(message, body, reply_markup=buttons)
    except BadRequest:
        await reply_with_icons(message, body)


def key_receipt_preview() -> str:
    return key_receipt_text({
        "product_name": "Randy Mod · 30 días", "key": "RANDY-EJEMPLO-1234",
        "order_id": 123, "duration_days": 30,
        "expires_at": "2026-11-02T16:00:00+00:00",
        "balance_cents": 1850,
        "instructions": "Abre la app y pega tu key para activarla.",
    })


def remaining_time(expires_at: str) -> tuple[str, bool]:
    seconds = int((datetime.fromisoformat(expires_at) - datetime.now(timezone.utc)).total_seconds())
    if seconds <= 0:
        return "Expirada", False
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    return f"{days}d {hours}h {minutes}m", True


async def notify_key_api(sale: dict, user_id: int) -> None:
    if not settings.key_api_url:
        return
    payload = json.dumps({
        "event": "key_purchased",
        "order_id": sale["order_id"],
        "telegram_user_id": user_id,
        "product": sale["product_name"],
        "key": sale["key"],
        "duration_days": sale["duration_days"],
        "expires_at": sale["expires_at"],
    }).encode()

    def post() -> None:
        headers = {"Content-Type": "application/json"}
        if settings.key_api_token:
            headers["Authorization"] = f"Bearer {settings.key_api_token}"
        request = urllib.request.Request(settings.key_api_url, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=15) as response:
            if response.status >= 300:
                raise RuntimeError(f"API respondió {response.status}")

    try:
        await asyncio.to_thread(post)
    except Exception as exc:
        log.warning("No se pudo notificar al API de keys: %s", exc)


def current_user(update: Update):
    tg = update.effective_user
    return db.ensure_user(tg.id, tg.username, tg.full_name, tg.id in settings.admin_ids)


def is_admin(user_id: int) -> bool:
    row = db.user(user_id)
    return bool(row and row["role"] == "admin")


def can_control_keys(user_id: int) -> bool:
    row = db.user(user_id)
    return bool(row and (row["role"] == "admin" or is_vip_row(row)))


def panel(context: ContextTypes.DEFAULT_TYPE) -> str:
    return context.application.bot_data.get("panel", "reseller")


def reseller_bot(context: ContextTypes.DEFAULT_TYPE):
    return context.application.bot_data.get("reseller_bot", context.bot)


def admin_bot(context: ContextTypes.DEFAULT_TYPE):
    return context.application.bot_data.get("admin_bot", context.bot)


async def send_home(update: Update, context: ContextTypes.DEFAULT_TYPE, note: str | None = None) -> None:
    user = current_user(update)
    language = language_of(user)
    chat = update.effective_chat
    if panel(context) == "admin":
        if not can_control_keys(update.effective_user.id):
            await chat.send_message("⛔ This bot is private." if language == "en" else "⛔ Este bot es privado.")
            return
        if note:
            text = note
        elif user["role"] == "admin":
            text = (f"🛡️ <b>{html.escape(settings.store_name)}</b>\n━━━━━━━━━━━━━━━━━━\n"
                    + ("⚙️ <b>ADMINISTRATION CENTER</b>\nManage products, partners, balances and announcements."
                       if language == "en" else
                       "⚙️ <b>CENTRO DE ADMINISTRACIÓN</b>\nAdministra productos, socios, saldos y anuncios."))
        else:
            text = (f"💎 <b>{html.escape(settings.store_name)} · VIP</b>\n━━━━━━━━━━━━━━━━━━\n"
                    + ("Limited license controls: check, reset, ban and unban."
                       if language == "en" else
                       "Control limitado de licencias: consultar, resetear, bloquear y desbloquear."))
        await chat.send_message(text, reply_markup=admin_menu(user), parse_mode=ParseMode.HTML)
    elif user["role"] in ("reseller", "admin"):
        rank = "Admin" if user["role"] == "admin" else ("VIP Partner" if is_vip_row(user) and language == "en" else ("Socio VIP" if is_vip_row(user) else ("Regular Partner" if language == "en" else "Socio Regular")))
        text = note or (f"💎 <b>𝙍𝘼𝙉𝘿𝙔 𝙈𝙊𝘿 // 𝙋𝘼𝙉𝙀𝙇</b>\n━━━━━━━━━━━━━━━━━━\n"
                        + (f"👤 Verified: <b>{rank}</b>\n💰 Available balance: <b>{money(user['balance_cents'])}</b>\nChoose an option."
                           if language == "en" else
                           f"👤 Rango: <b>{rank}</b>\n💰 Saldo disponible: <b>{money(user['balance_cents'])}</b>\nSelecciona una opción."))
        if rs_mini2(user) and not note:
            text=text.replace(rank,"Mini Admin 2",1)
        await chat.send_message(text, reply_markup=rs_mini2_keyboard(user,user_menu(language, access_scope(user))), parse_mode=ParseMode.HTML)
    else:
        if language == "en":
            label = "Your request is waiting for review." if user["requested_access"] else "Request access to become a reseller."
            text = f"🔒 <b>Restricted access</b>\n{label}"
        else:
            label = "Tu solicitud está esperando revisión." if user["requested_access"] else "Solicita acceso para entrar como revendedor."
            text = f"🔒 <b>Acceso restringido</b>\n{label}"
        await chat.send_message(text, reply_markup=pending_menu(language), parse_mode=ParseMode.HTML)


async def choose_language(update: Update) -> None:
    keys = InlineKeyboardMarkup([[
        InlineKeyboardButton("🇲🇽 Español", callback_data="lang:es"),
        InlineKeyboardButton("🇺🇸 English", callback_data="lang:en"),
    ]])
    await update.effective_message.reply_text("🌐 Selecciona tu idioma / Choose your language", reply_markup=keys)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    args = getattr(context, "args", None) or []
    if args and args[0].startswith("udid_"):
        await use_captured_udid(update, context, args[0][5:])
        return
    context.user_data.clear()
    await send_home(update, context)


async def notify_access_request(context: ContextTypes.DEFAULT_TYPE, user) -> None:
    tag = f"@{user['username']}" if user["username"] else "Sin username"
    text = (
        "📨 <b>Nueva solicitud de revendedor</b>\n"
        f"Nombre: {html.escape(user['full_name'])}\nUsuario: {html.escape(tag)}\nID: <code>{user['telegram_id']}</code>"
    )
    keys = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Aprobar", callback_data=f"user:approve:{user['telegram_id']}"),
        InlineKeyboardButton("❌ Rechazar", callback_data=f"user:reject:{user['telegram_id']}"),
    ]])
    for admin_id in set(settings.admin_ids) | set(db.admin_ids()):
        try:
            await admin_bot(context).send_message(admin_id, text, reply_markup=keys, parse_mode=ParseMode.HTML)
        except Exception as exc:
            log.warning("No se notificó al admin %s: %s", admin_id, exc)


async def access_request(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = current_user(update)
    first = db.request_access(user["telegram_id"])
    if first:
        await notify_access_request(context, db.user(user["telegram_id"]))
        await update.effective_message.reply_text("✅ Solicitud enviada. Un administrador debe aprobarte.", reply_markup=style_menu(PENDING_MENU, "access"))
    else:
        await update.effective_message.reply_text("⏳ Tu solicitud ya está pendiente.", reply_markup=style_menu(PENDING_MENU, "access"))


def product_buttons(prefix: str, active_only: bool = True, user_id: int | None = None,
                    custom_icons: bool = True) -> InlineKeyboardMarkup:
    rows = []
    products = db.products_for_user(user_id, active_only=active_only) if user_id else db.products(active_only=active_only)
    for p in products:
        price = p["effective_price_cents"] if user_id else p["price_cents"]
        rows.append([InlineKeyboardButton(
            (f"{p['duration_days']}d · {money(price)} · {p['name']} · Stock {p['stock']}" if prefix == "buy" else f"{p['name']} · {money(price)} · Stock {p['stock']}"),
            callback_data=f"{prefix}:{p['id']}",
            icon_custom_emoji_id=p["custom_emoji_id"] if prefix == "buy" and custom_icons and p["custom_emoji_id"] else None,
        )])
    return InlineKeyboardMarkup(rows or [[InlineKeyboardButton("Sin productos", callback_data="noop")]])


async def show_buy(update: Update) -> None:
    user = current_user(update)
    if user["role"] not in ("reseller", "admin") or not scope_allows(user, "products"):
        await update.effective_message.reply_text("🔒 Acceso no autorizado.")
        return
    base = os.getenv("RENDER_EXTERNAL_URL", os.getenv("WEBHOOK_BASE_URL", "")).rstrip("/")
    native = product_buttons("buy", user_id=update.effective_user.id)
    rows = list(native.inline_keyboard)
    if base.startswith("https://") and update.effective_chat.type == "private":
        rows.insert(0, [InlineKeyboardButton("💎 Abrir catálogo premium", web_app=WebAppInfo(base + "/catalog"), style="primary")])
    try:
        await update.effective_message.reply_text(
            "💎 <b>RS SYSTEMS · CATÁLOGO</b>\n━━━━━━━━━━━━━━━━━━\n"
            "Selecciona un producto. Consulta su duración, precio y disponibilidad.\n\n"
            "Abre el catálogo premium o elige una licencia directamente.",
            reply_markup=InlineKeyboardMarkup(rows), parse_mode=ParseMode.HTML,
        )
    except BadRequest:
        await update.effective_message.reply_text(
            "🛒 <b>Selecciona un producto · duración y precio</b>",
            reply_markup=product_buttons("buy", user_id=update.effective_user.id, custom_icons=False),
            parse_mode=ParseMode.HTML,
        )


def product_key_mode(product_id: int) -> str:
    return "manual" if db.private_setting(f"product_key_mode:{product_id}") == "manual" else "api"


async def show_products_admin(update: Update) -> None:
    products = db.products(active_only=False)
    lines = ["📦 <b>Catálogo</b>"]
    rows = [[InlineKeyboardButton("➕ Crear producto", callback_data="product:new")]]
    for p in products:
        status = "✅" if p["active"] else "⛔"
        lines.append(
            f"{status} ID {p['id']} · {html.escape(p['name'])} · {money(p['price_cents'])} · "
            f"{p['duration_days']} días · Stock {p['stock']}"
        )
        rows.append([InlineKeyboardButton(
            f"{'Desactivar' if p['active'] else 'Activar'} · {p['name']}", callback_data=f"product:toggle:{p['id']}"
        ), InlineKeyboardButton("✏️ Editar", callback_data=f"product:edit:{p['id']}")])
        rows.append([InlineKeyboardButton("🔑 Gestionar / quitar keys", callback_data=f"stockkeys:list:{p['id']}:0:0")])
        mode = "Stock manual" if product_key_mode(p["id"]) == "manual" else "Verificar ZentryAuth"
        rows.append([InlineKeyboardButton(f"🔧 Entrega: {mode}", callback_data=f"product:keymode:{p['id']}")])
    await update.effective_message.reply_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(rows), parse_mode=ParseMode.HTML)


async def show_resellers(update: Update) -> None:
    pending = db.pending_users()
    approved = db.approved_users()
    lines = [f"👥 <b>Revendedores</b>\nPendientes: {len(pending)} · Aprobados: {len(approved)}"]
    rows = []
    for u in pending:
        label = f"{u['full_name']} ({u['telegram_id']})"
        rows.append([
            InlineKeyboardButton(f"✅ {label}", callback_data=f"user:approve:{u['telegram_id']}"),
            InlineKeyboardButton("❌", callback_data=f"user:reject:{u['telegram_id']}"),
        ])
    for u in approved:
        tag = f"@{u['username']}" if u["username"] else u["full_name"]
        lines.append(f"• {html.escape(tag)} · {money(u['balance_cents'])}")
        rows.append([InlineKeyboardButton(f"⚙️ Administrar {tag}", callback_data=f"partner:manage:{u['telegram_id']}")])
    await update.effective_message.reply_text(
        "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows) if rows else None, parse_mode=ParseMode.HTML
    )


async def show_partner_manager(message, target: int) -> None:
    partner = db.reseller(target)
    if not partner:
        await message.reply_text("❌ Socio no encontrado.")
        return
    tag = f"@{partner['username']}" if partner["username"] else partner["full_name"]
    login = partner["login"] or "Cuenta aprobada manualmente"
    keys = InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Agregar saldo", callback_data=f"partner:add:{target}"),
         InlineKeyboardButton("➖ Quitar saldo", callback_data=f"partner:subtract:{target}")],
        [InlineKeyboardButton("💲 Precio especial", callback_data=f"partner:prices:{target}")],
        [InlineKeyboardButton("💎 Tarifas RS Premium", callback_data=f"rsp:clientprice:{target}")],
        [InlineKeyboardButton("🔐 Límites de compra", callback_data=f"partner:limits:{target}")],
        [InlineKeyboardButton("🧭 Tipo de catálogo", callback_data=f"partner:scope:{target}")],
        [InlineKeyboardButton("💎 Hacer VIP", callback_data=f"partner:tier-vip:{target}"),
         InlineKeyboardButton("👤 Hacer Regular", callback_data=f"partner:tier-regular:{target}")],
        [InlineKeyboardButton("💎 "+("Revocar Mini Admin 2" if rs_mini2(partner) else "Activar Mini Admin 2"), callback_data=f"rsp:grant:{target}")],
        [InlineKeyboardButton("⚠️ Enviar advertencia", callback_data=f"partner:warn:{target}")],
        [InlineKeyboardButton("🚫 Revocar acceso", callback_data=f"user:revoke:{target}")],
    ])
    await message.reply_text(
        f"⚙️ <b>Administrar socio</b>\nNombre: {html.escape(tag)}\n"
        f"Usuario de acceso: <code>{html.escape(login)}</code>\nID: <code>{target}</code>\n"
        f"Rango: <b>{'Mini Admin 2' if rs_mini2(partner) else ('VIP' if partner['tier'] == 'vip' else 'Regular')}</b>\n"
        f"Catálogo: <b>{ {'all': 'Todo', 'certificates': 'Solo certificados', 'products': 'Solo productos'}.get(access_scope(partner), 'Todo') }</b>\n"
        f"Saldo: <b>{money(partner['balance_cents'])}</b>",
        reply_markup=keys,
        parse_mode=ParseMode.HTML,
    )


async def show_topups(update: Update) -> None:
    rows = db.pending_topups()
    if not rows:
        await update.effective_message.reply_text("✅ No hay recargas pendientes.")
        return
    for item in rows:
        tag = f"@{item['username']}" if item["username"] else item["full_name"]
        method = {"zelle": "Zelle", "cashapp": "Cash App", "paypal": "PayPal"}.get(item["payment_method"], "No indicado")
        text = f"💳 <b>Recarga #{item['id']}</b>\nUsuario: {html.escape(tag)}\nMétodo: <b>{method}</b>\nCantidad: <b>{money(item['amount_cents'])}</b>"
        keys = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Aprobar", callback_data=f"topup:approve:{item['id']}"),
            InlineKeyboardButton("❌ Rechazar", callback_data=f"topup:reject:{item['id']}"),
        ]])
        if item["proof_type"] == "photo":
            if item["proof_blob"]:
                await update.effective_chat.send_photo(io.BytesIO(item["proof_blob"]), caption=text, reply_markup=keys, parse_mode=ParseMode.HTML)
            else:
                await update.effective_chat.send_message(text + "\n⚠️ Comprobante antiguo no disponible.", reply_markup=keys, parse_mode=ParseMode.HTML)
        elif item["proof_type"] == "document":
            if item["proof_blob"]:
                stream = io.BytesIO(item["proof_blob"])
                stream.name = item["proof_name"] or "comprobante"
                await update.effective_chat.send_document(stream, caption=text, reply_markup=keys, parse_mode=ParseMode.HTML)
            else:
                await update.effective_chat.send_message(text + "\n⚠️ Comprobante antiguo no disponible.", reply_markup=keys, parse_mode=ParseMode.HTML)
        else:
            await update.effective_chat.send_message(text + f"\nReferencia: <code>{html.escape(item['proof_value'])}</code>", reply_markup=keys, parse_mode=ParseMode.HTML)


async def show_account(update: Update) -> None:
    u = current_user(update)
    language = language_of(u)
    tag = f"@{u['username']}" if u["username"] else "Sin username"
    rank = "Admin" if u["role"] == "admin" else ("Mini Admin 2" if rs_mini2(u) else ("VIP" if is_vip_row(u) else "Regular"))
    scope = {"all": "Todo", "certificates": "Certificados", "products": "Productos"}[access_scope(u)]
    body = (f"{message_icon('account_title', '👤')} <b>𝙍𝘼𝙉𝘿𝙔 𝙈𝙊𝘿 // {'𝘼𝘾𝘾𝙊𝙐𝙉𝙏' if language == 'en' else '𝙈𝙄 𝘾𝙐𝙀𝙉𝙏𝘼'}</b>\n"
            f"ID: <code>{u['telegram_id']}</code>\n"
            f"{message_icon('account_user', '👤')} {'User' if language == 'en' else 'Usuario'}: {html.escape(tag)}\n"
            f"{message_icon('account_rank', '💎')} {'Rank' if language == 'en' else 'Rango'}: <b>{rank}</b>\n"
            f"🧭 {'Catalog' if language == 'en' else 'Catálogo'}: <b>{scope}</b>\n"
            f"{message_icon('account_balance', '💰')} {'Balance' if language == 'en' else 'Saldo'}: <b>{money(u['balance_cents'])}</b>")
    await reply_with_icons(update.effective_message, body)


async def show_history(update: Update) -> None:
    language = language_of(current_user(update))
    rows = db.history(update.effective_user.id)
    if not rows:
        await update.effective_message.reply_text("🧾 You do not have any transactions yet." if language == "en" else "🧾 Todavía no tienes movimientos.")
        return
    lines = ["🧾 <b>Recent transactions</b>" if language == "en" else "🧾 <b>Últimos movimientos</b>"]
    for row in rows:
        sign = "+" if row["amount_cents"] > 0 else ""
        lines.append(f"• {row['kind']} · {sign}{money(row['amount_cents'])} · Saldo {money(row['balance_after_cents'])}")
    await update.effective_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def show_my_keys(update: Update) -> None:
    language = language_of(current_user(update))
    rows = db.user_keys(update.effective_user.id)
    linked = db.external_keys_for_user(update.effective_user.id)
    if not rows and not linked:
        text = "🔑 <b>My keys</b>\nYou have not purchased any keys yet." if language == "en" else "🔑 <b>Mis keys</b>\nTodavía no has comprado ninguna key."
        await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)
        return
    for row in rows:
        await send_key_status(update.effective_message, row, language)
    for row in linked:
        await external_keys.send_status(update.effective_message, row, language)


def new_certificate_key() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    groups = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3)]
    return "CERT-" + "-".join(groups)


def valid_udid(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Fa-f0-9-]{20,50}", value.strip()))


def safe_certificate_name(value: str) -> str:
    clean = "".join(c for c in value.strip() if c.isalnum() or c in "-_ ").strip()
    return clean[:40]


def certificate_price_cents(uid):
    raw = db.private_setting(f"certificate_special_price:{uid}") or db.private_setting(f"certificate_price:{uid}")
    try:
        amount = int(raw)
        if 1 <= amount <= 1000000:
            return amount
    except (ValueError, TypeError):
        pass
    return int(settings.chungchi_sell_price_cents)


async def certificate_price_command(update, context):
    if context.bot_data.get("panel") != "admin" or not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("🔒 Solo administrador.")
        return
    args = context.args or []
    try:
        if len(args) not in (1, 2):
            raise ValueError()
        uid = int(args[0])
        row = db.user(uid)
        if not row or row["role"] not in ("reseller", "admin"):
            raise ValueError()
        if len(args) == 2:
            if args[1].lower() == "default":
                db.set_private_setting(f"certificate_special_price:{uid}", "")
                db.set_private_setting(f"certificate_price:{uid}", "")
            else:
                value = Decimal(args[1].replace(",", "."))
                if not value.is_finite() or not Decimal("0.01") <= value <= Decimal("10000") or value != value.quantize(Decimal("0.01")):
                    raise ValueError()
                db.set_private_setting(f"certificate_special_price:{uid}", str(int(value * 100)))
                db.set_private_setting(f"certificate_price:{uid}", "")
        await update.effective_message.reply_text(f"✅ Certificados · socio {uid} · precio efectivo {money(certificate_price_cents(uid))}")
    except (ValueError, InvalidOperation, TypeError):
        await update.effective_message.reply_text("Uso: /certprice ID 2.75 | /certprice ID default | /certprice ID")


def certificate_purchase_buttons(price=None):
    callback = f"cert:confirm:{price}" if price is not None else "cert:confirm"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Comprar certificado", callback_data=callback, style="success")],
        [InlineKeyboardButton("❌ Cancelar", callback_data="cancel", style="danger")],
    ] + ([[InlineKeyboardButton("💎 Abrir RS Crystal", web_app=WebAppInfo(base + "/catalog?view=certificates"), style="primary")]] if (base := os.getenv("RENDER_EXTERNAL_URL", os.getenv("WEBHOOK_BASE_URL", "")).rstrip("/")).startswith("https://") else []))


def certificate_purchase_caption(price, validity):
    return (
        "💎 <b>RANDY CERTIFICATE SYSTEM</b>\n"
        "🍎 <b>Certificado iOS · Acceso privado</b>\n\n"
        f"💵 Precio: <b>{money(price)}</b>\n"
        f"📅 Validez: <b>{html.escape(str(validity))}</b>\n"
        "🛡️ Garantía de la tienda: <b>50 días</b>\n\n"
        "📦 P12, contraseña, MobileProvision y GBox.\n"
        "🔐 Entrega privada y registro de tu UDID después de pagar.\n"
        "💳 El importe se descuenta de tu saldo."
    )


async def show_certificate_offer(update: Update) -> None:
    if not scope_allows(current_user(update), "certificates"):
        await update.effective_message.reply_text("🔒 Tu catálogo no incluye certificados.")
        return
    if not chungchi.configured:
        await update.effective_message.reply_text(
            "⚠️ Certificados temporalmente no disponibles. Falta configurar el API en Render."
        )
        return
    try:
        plans, balance = await asyncio.gather(
            asyncio.to_thread(chungchi.plans), asyncio.to_thread(chungchi.balance)
        )
    except ChungChiError as exc:
        await update.effective_message.reply_text("⚠️ No pude verificar el servicio de certificados. Inténtalo más tarde.", parse_mode=ParseMode.HTML)
        return
    plan = next((p for p in plans if int(p.get("id", -1)) == settings.chungchi_plan_id), None)
    if not plan:
        await update.effective_message.reply_text("⚠️ Este plan de certificado no está disponible en este momento.")
        return
    provider_balance = float(balance.get("wallet", 0) or 0)
    provider_cost = float(plan.get("amount", 0) or 0)
    if provider_balance < provider_cost:
        await update.effective_message.reply_text("⚠️ Certificados agotados temporalmente. Contacta al soporte.")
        return
    validity = str(plan.get("validity") or "12 meses")
    if validity.strip().lower() == "valid for 12 months":
        validity = "12 meses"
    price = certificate_price_cents(update.effective_user.id)
    caption = certificate_purchase_caption(price, validity)
    cover = db.certificate_offer_photo() or randy_cover()
    if cover:
        try:
            await update.effective_message.reply_photo(io.BytesIO(cover), caption=caption,
                reply_markup=certificate_purchase_buttons(price), parse_mode=ParseMode.HTML)
            return
        except BadRequest:
            log.warning("No se pudo mostrar la portada del certificado")
    await update.effective_message.reply_text(caption, reply_markup=certificate_purchase_buttons(price),
                                              parse_mode=ParseMode.HTML)


async def begin_certificate_key(update: Update, context: ContextTypes.DEFAULT_TYPE, key_code: str | None = None) -> None:
    if not scope_allows(db.user(update.effective_user.id), "certificates"):
        await update.effective_message.reply_text("🔒 Tu catálogo no incluye certificados.")
        return
    if key_code:
        row = db.certificate_key(update.effective_user.id, key_code)
        if not row or row["status"] != "available":
            await update.effective_message.reply_text("❌ Esa key no existe, no te pertenece o ya fue utilizada.")
            return
        context.user_data["flow"] = {"name": "certificate_device", "certificate_key": row["key_code"]}
        await ask_certificate_device(update.effective_message)
        return
    context.user_data["flow"] = {"name": "certificate_key"}
    await reply_certificate_menu(update.effective_message, "🔑 Envía tu key de certificado:",
                                 language_of(current_user(update)))


async def ask_certificate_device(message) -> None:
    await message.reply_text(
        "🍎 <b>REGISTRAR CERTIFICADO</b>\n━━━━━━━━━━━━━━━━━━\n"
        "<b>01 / Dispositivo</b>\nSelecciona el equipo donde lo usarás:",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("📱 iPhone", callback_data="certdevice:iphone"),
            InlineKeyboardButton("▣ iPad", callback_data="certdevice:ipad"),
        ]]),
    )


async def use_captured_udid(update, context, token):
    row = db.udid_session(token)
    if not row or row["user_id"] != update.effective_user.id or not row["udid"]:
        await update.effective_message.reply_text("Este enlace expiró o pertenece a otra cuenta. Obtén uno nuevo desde Obtener mi UDID.")
        return
    await reply_with_icons(update.effective_message,
        f"🆔 <b>Tu dispositivo</b>\nEquipo: {html.escape(row['model'] or 'iPhone / iPad')}\nUDID: <code>{html.escape(row['udid'])}</code>")
    if context.user_data.get("flow", {}).get("name") in ("certificate_udid", "certificate_lookup_udid"):
        await handle_flow(update, context, text_override=row["udid"])
    else:
        await update.effective_message.reply_text("Tu UDID está listo. Puedes usarlo al registrar tu certificado.")


async def begin_udid_lookup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["flow"] = {"name": "certificate_lookup_udid"}
    await reply_certificate_menu(update.effective_message, "🔍 Envía el UDID que deseas consultar:",
                                 language_of(current_user(update)))
    await update.effective_message.reply_text("¿Necesitas obtener el UDID de este equipo? Abre el enlace privado en Safari.",
                                            reply_markup=udid_buttons(update.effective_user.id))


def udid_buttons(user_id: int):
    base = os.getenv("RENDER_EXTERNAL_URL", os.getenv("WEBHOOK_BASE_URL", "")).rstrip("/")
    if not base.startswith("https://"):
        return None
    token = secrets.token_urlsafe(32)
    db.create_udid_session(token, user_id)
    return InlineKeyboardMarkup([[InlineKeyboardButton("🆔 Obtener mi UDID", web_app=WebAppInfo(f"{base}/udid/{token}"))]])


async def show_certificate_welcome(update: Update, context: ContextTypes.DEFAULT_TYPE, language: str) -> None:
    context.user_data.pop("flow", None)
    context.user_data.pop("certificate_pending", None)
    if language == "en":
        message = (
            "👋 <b>Welcome to Randy Certificates</b>\n━━━━━━━━━━━━━━━━━━\n"
            "🍎 <b>iOS Certificate:</b> buy a certificate key.\n"
            "🔑 <b>Use Key:</b> enter an unused key and your device UDID.\n"
            "🔍 <b>Check UDID:</b> see the status of your orders.\n\n"
            "Choose an option below to get started."
        )
    else:
        message = (
            "👋 <b>Bienvenido a Randy Certificates</b>\n━━━━━━━━━━━━━━━━━━\n"
            "🍎 <b>Certificado iOS:</b> compra tu key.\n"
            "🔑 <b>Use Key:</b> ingresa una key sin usar y el UDID de tu dispositivo.\n"
            "🔍 <b>Check UDID:</b> consulta el estado de tus pedidos.\n\n"
            "Elige una opción de abajo para comenzar."
        )
    decorated = message
    for emoji, slot in (("👋", "welcome"), ("🍎", "ios"), ("🔑", "use_key"), ("🔍", "check_udid")):
        emoji_id = certificate_emoji(slot)
        if emoji_id:
            decorated = decorated.replace(emoji, f'<tg-emoji emoji-id="{emoji_id}">{emoji}</tg-emoji>')
    try:
        await update.effective_message.reply_text(
            decorated, parse_mode=ParseMode.HTML, reply_markup=certificate_menu(language, custom_icons=True)
        )
    except BadRequest as exc:
        if not any(word in str(exc).lower() for word in ("emoji", "button", "entity", "parse")):
            raise
        await update.effective_message.reply_text(
            message, parse_mode=ParseMode.HTML, reply_markup=certificate_menu(language)
        )


def certificate_status_text(order) -> str:
    labels = {
        "submitting": "Enviando", "pending": "Procesando", "processing": "Procesando",
        "review": "Verificación", "completed": "Firmado", "failed": "Fallido", "cancelled": "Cancelado",
        "revoked": "Revocado",
    }
    label = labels.get(order["status"], order["status"])
    waiting_note = ("Espera unos minutos; sigo consultando al proveedor. Te avisaré aquí cuando esté listo. "
                    "El tiempo final depende de la revisión del proveedor; puedes salir del chat."
                    if order["status"] in ("submitting", "pending", "processing", "review") else
                    "Contacta al soporte para revisar este pedido.")
    elapsed = 0
    try:
        elapsed = max(0, int((datetime.now(timezone.utc) - datetime.fromisoformat(order["created_at"].replace("Z", "+00:00"))).total_seconds() // 60))
    except (ValueError, TypeError, KeyError):
        pass
    if order["status"] == "completed":
        registered = HealthHandler._pretty_date(order["completed_at"] or order["created_at"])
        device = "iPhone" if order["device"] == "iphone" else "iPad" if order["device"] == "ipad" else str(order["device"] or "iPhone")
        return (
            "<b>RANDY MOD  /  TU CERTIFICADO</b>\n\n"
            "✅ Estado: <b>Firmado</b>\n"
            f"👤 Nombre: <b>{html.escape(str(order['display_name'] or 'Certificado'))}</b>\n"
            f"🆔 UDID: <code>{html.escape(str(order['udid']))}</code>\n"
            f"📅 Registrado: <b>{html.escape(registered)}</b>\n"
            f"🛡️ Garantía estimada: <b>{html.escape(HealthHandler._warranty(order))}</b>\n"
            f"⚡ Plan: <b>#{html.escape(str(order['plan_id']))}</b>\n"
            f"📱 Equipo: <b>{html.escape(device)}</b>"
        )
    return (
        "🍎 <b>RANDY MOD · TU CERTIFICADO</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"🟢 Estado: <b>{html.escape(label)}</b>\n"
        f"👤 Nombre: <b>{html.escape(str(order['display_name'] or 'Certificado'))}</b>\n"
        f"🆔 UDID: <code>{html.escape(order['udid'])}</code>\n"
        f"📱 Equipo: <b>{html.escape(str(order['device'] or 'iPhone'))}</b>\n"
        f"📅 Registro: <b>{html.escape(str(order['completed_at'] or order['created_at'] or 'Pendiente')[:10])}</b>\n"
        f"🧾 Pedido: <code>{html.escape(order['provider_order_code'] or 'pendiente')}</code>\n\n"
        f"⏱ Tiempo transcurrido: <b>{elapsed} min</b>\n"
        + waiting_note
    )


def certificate_file_buttons(order) -> InlineKeyboardMarkup | None:
    base_url = os.getenv("RENDER_EXTERNAL_URL", os.getenv("WEBHOOK_BASE_URL", "")).rstrip("/")
    rows = []
    if order["status"] == "completed" and order["download_url"]:
        rows.append([InlineKeyboardButton("📦 Obtener certificado", callback_data=f"cert:files:{order['id']}")])
    if base_url.startswith("https://") and order["install_token"]:
        rows.append([InlineKeyboardButton("🌐 Mi certificado en la web",
            url=f"{base_url}/certificate/install/{order['install_token']}")])
    return InlineKeyboardMarkup(rows) if rows else None


def certificate_gbox_card(order):
    signed = db.signed_certificate_app(order["id"], "gbox")
    base = os.getenv("RENDER_EXTERNAL_URL", os.getenv("WEBHOOK_BASE_URL", "")).rstrip("/")
    if signed and base.startswith("https://") and order["install_token"]:
        version = html.escape(str(signed["version"] or ""))
        return (f"✅ <b>GBox v{version} lista para instalar</b>\n"
                "Toca Instalar GBox y confirma cuando iOS lo solicite.",
                InlineKeyboardMarkup([[InlineKeyboardButton("🟩 Instalar GBox",
                    web_app=WebAppInfo(f"{base}/certificate/mini/{order['install_token']}?app=gbox"), style="success")]]))
    return ("🟩 <b>RANDY MOD / INSTALACIÓN PRIVADA · GBox</b>\n"
            "Firma GBox con tu certificado. Cuando esté lista podrás instalarla.",
            InlineKeyboardMarkup([[InlineKeyboardButton("🟩 Firmar / comprobar GBox",
                callback_data=f"cert:gb:{order['id']}", style="success")]]))


async def send_certificate_package(bot, order):
    data = await asyncio.to_thread(chungchi.download, order["download_url"])
    name = safe_certificate_name(order["display_name"]) or "certificate"
    media = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for extension, label in ((".p12", "P12"), (".mobileprovision", "Perfil")):
                matches = [item for item in archive.infolist() if not item.is_dir()
                           and item.filename.lower().endswith(extension) and item.file_size <= 10 * 1024 * 1024]
                if matches:
                    stream = io.BytesIO(archive.read(min(matches, key=lambda item: len(item.filename))))
                    stream.name = name + extension
                    media.append(InputMediaDocument(stream, caption=f"{label} · {name}"))
    except (zipfile.BadZipFile, RuntimeError, OSError, ValueError):
        log.warning("No se pudieron extraer componentes del certificado %s", order["id"])
        media = []
    stream = io.BytesIO(data)
    stream.name = name + ".zip"
    media.append(InputMediaDocument(stream, caption=f"ZIP · {name} | P12 + Perfil"))
    if len(media) > 1:
        await bot.send_media_group(order["user_id"], media=media)
    else:
        await bot.send_document(order["user_id"], stream, caption=f"ZIP · {name}")


async def send_certificate_receipt(bot, order):
    await bot.send_message(order["user_id"],
        "📦 <b>RANDY MOD / ENTREGA PRIVADA</b>\n━━━━━━━━━━━━━━━━━━\n"
        "✅ Paquete ZIP del certificado\n"
        f"🔐 Contraseña P12: <code>{html.escape(order['p12_password'])}</code>\n"
        "Guarda tus archivos y contraseña en privado.\n"
        "Puedes recuperar tu enlace web desde el bot.",
        reply_markup=certificate_file_buttons(order), parse_mode=ParseMode.HTML, protect_content=True)
    caption, buttons = certificate_gbox_card(order)
    logo = db.certificate_logo("gbox")
    if logo:
        try:
            await bot.send_photo(order["user_id"], io.BytesIO(logo), caption=caption,
                reply_markup=buttons, parse_mode=ParseMode.HTML, protect_content=True)
            return
        except BadRequest:
            pass
    await bot.send_message(order["user_id"], caption, reply_markup=buttons, parse_mode=ParseMode.HTML,
                           protect_content=True)


async def deliver_certificate(bot, order) -> None:
    if order["status"] != "completed" or not order["download_url"]:
        return
    order_id = order["id"]
    if order_id in _delivery_in_progress or time.monotonic() < _delivery_retry_after.get(order_id, 0):
        return
    _delivery_in_progress.add(order_id)
    try:
        current = db.certificate_order(order_id, order["user_id"])
        if not current or current["status"] != "completed" or current["delivered_at"]:
            return
        await send_certificate_package(bot, current)
        db.mark_certificate_delivered(order_id)
        _delivery_retry_after.pop(order_id, None)
        try:
            await send_certificate_receipt(bot, current)
        except Exception:
            log.warning("No se pudo mostrar el recibo de certificado %s", order_id)
    except Exception as exc:
        log.warning("No se pudo enviar el certificado %s: %s", order_id, type(exc).__name__)
        _delivery_retry_after[order_id] = time.monotonic() + 90
        if order_id not in _delivery_notice_sent:
            _delivery_notice_sent.add(order_id)
            try:
                await bot.send_message(order["user_id"],
                    "✅ Tu certificado está listo. Usa el enlace privado mientras reintento enviarte los archivos.",
                    reply_markup=certificate_file_buttons(order))
            except Exception:
                log.warning("No se pudo notificar la entrega alternativa del pedido %s", order_id)
    finally:
        _delivery_in_progress.discard(order_id)


async def submit_certificate_order(message, context: ContextTypes.DEFAULT_TYPE, user_id: int) -> None:
    flow = context.user_data.get("certificate_pending")
    if not flow:
        await message.reply_text("La solicitud expiró. Pulsa 🔑 Use Key para comenzar de nuevo.")
        return
    install_token = secrets.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(hours=settings.certificate_link_ttl_hours)).isoformat(timespec="seconds")
    try:
        local = db.create_certificate_order(
            user_id, flow["certificate_key"], settings.chungchi_plan_id,
            flow["udid"], flow["device"], flow["p12_password"], flow["display_name"],
            install_token, expires,
        )
    except StoreError as exc:
        await message.reply_text(f"❌ {html.escape(str(exc))}", parse_mode=ParseMode.HTML)
        return
    context.user_data.pop("certificate_pending", None)
    base_url = os.getenv("RENDER_EXTERNAL_URL", os.getenv("WEBHOOK_BASE_URL", "")).rstrip("/")
    status_link = f"{base_url}/certificate/install/{install_token}"
    status_buttons = InlineKeyboardMarkup([[InlineKeyboardButton("🌐 Ver estado privado", url=status_link)]]) if base_url.startswith("https://") else None
    status_message = await message.reply_text(
        "⏳ Registrando tu certificado. Puedes ver su estado mientras se prepara.",
        reply_markup=status_buttons,
    )
    db.set_private_setting(f"certificate_wait:{local['id']}", json.dumps({"chat_id": status_message.chat_id, "message_id": status_message.message_id}))
    try:
        provider = await asyncio.to_thread(
            chungchi.create_order, settings.chungchi_plan_id, flow["udid"], flow["device"], flow["p12_password"]
        )
        order = db.attach_provider_order(local["id"], provider)
    except ChungChiError as exc:
        release = exc.status is not None and exc.status < 500 and exc.status != 429
        db.mark_certificate_error(local["id"], str(exc), release)
        if release:
            await status_message.edit_text("❌ No se pudo crear el certificado. Tu key no fue consumida.")
        else:
            await status_message.edit_text("⚠️ El pedido necesita verificación. Lo revisaré antes de cualquier reintento para evitar un cobro duplicado.")
        return
    await status_message.edit_text(certificate_status_text(order), parse_mode=ParseMode.HTML,
                                   reply_markup=certificate_file_buttons(order) or status_buttons)
    if order["status"] == "completed":
        await deliver_certificate(context.bot, order)


async def refresh_certificate_order(bot, row) -> None:
    if not row["provider_order_code"]:
        return
    try:
        provider = await asyncio.to_thread(chungchi.order, row["provider_order_code"])
    except ChungChiError as exc:
        log.warning("No se actualizó certificado %s: %s", row["id"], exc)
        return
    updated = db.update_certificate_order(row["provider_order_code"], provider)
    if updated and time.monotonic() - _wait_status_updated.get(int(updated["id"]), 0) > 60:
        saved = db.private_setting(f"certificate_wait:{updated['id']}")
        if saved:
            try:
                target = json.loads(saved)
                await bot.edit_message_text(certificate_status_text(updated), **target, parse_mode=ParseMode.HTML,
                                             reply_markup=certificate_file_buttons(updated))
            except Exception as exc:
                log.debug("No se pudo actualizar el contador del certificado %s: %s", updated["id"], exc)
        _wait_status_updated[int(updated["id"])] = time.monotonic()
    if updated and updated["status"] == "completed" and not updated["delivered_at"]:
        await deliver_certificate(bot, updated)


async def send_key_status(message, row, language: str) -> None:
    if not row["expires_at"]:
        status, active = ("No tracking (old purchase)" if language == "en" else "Sin seguimiento (compra antigua)"), False
    else:
        status, active = remaining_time(row["expires_at"])
    icon = "🟢" if active else "🔴"
    if language == "en":
        text = ("🔐 <b>DIGITAL LICENSE</b>\n━━━━━━━━━━━━━━━━━━\n"
                f"📦 Product: <b>{html.escape(row['name'])}</b>\n"
                f"🔑 Key: <code>{html.escape(row['secret_value'])}</code>\n"
                f"🧾 Reference: <code>#{row['id']}</code>\n"
                f"📅 Purchase date: {format_date(row['created_at'])}\n"
                f"⏳ Duration: {row['duration_days'] or '?'} days\n"
                f"{icon} Time remaining: <b>{status}</b>"
                + (f"\n⌛ Expires: {format_date(row['expires_at'])}" if row["expires_at"] else ""))
    else:
        text = ("🔐 <b>LICENCIA DIGITAL</b>\n━━━━━━━━━━━━━━━━━━\n"
                f"📦 Producto: <b>{html.escape(row['name'])}</b>\n"
                f"🔑 Key: <code>{html.escape(row['secret_value'])}</code>\n"
                f"🧾 Referencia: <code>#{row['id']}</code>\n"
                f"📅 Fecha de compra: {format_date(row['created_at'])}\n"
                f"⏳ Duración: {row['duration_days'] or '?'} días\n"
                f"{icon} Tiempo restante: <b>{status}</b>"
                + (f"\n⌛ Vence: {format_date(row['expires_at'])}" if row["expires_at"] else ""))
    await message.reply_text(text, parse_mode=ParseMode.HTML)


async def begin_key_lookup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    language = language_of(current_user(update))
    context.user_data["flow"] = {"name": "lookup_own_key"}
    await update.effective_message.reply_text(
        "🔍 Send the key to view its purchase date, history and time remaining."
        if language == "en" else
        "🔍 Escribe la key para ver su fecha de compra, historial y tiempo restante."
    )


async def show_stats(update: Update) -> None:
    s = db.stats()
    await update.effective_message.reply_text(
        "📊 <b>Estadísticas</b>\n"
        f"Revendedores: {s['resellers']}\nSolicitudes: {s['pending_users']}\nKeys disponibles: {s['available_keys']}\n"
        f"Ventas: {s['orders']}\nTotal vendido: {money(s['revenue_cents'])}\nRecargas pendientes: {s['pending_topups']}",
        parse_mode=ParseMode.HTML,
    )


async def begin_topup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data["flow"] = {"name": "topup_choose_method"}
    await update.effective_message.reply_text(
        "💳 <b>Recargar saldo</b>\nElige tu método de pago:",
        reply_markup=payment_methods_keyboard(), parse_mode=ParseMode.HTML,
    )


def payment_url(method: str) -> str:
    value, allowed_host = {
        "cashapp": (settings.cash_app_url, "cash.app"),
        "paypal": (settings.paypal_url, "paypal.me"),
    }.get(method, ("", ""))
    parsed = urlparse(value)
    return value if parsed.scheme == "https" and parsed.hostname in (allowed_host, f"www.{allowed_host}") else ""


def payment_ready(method: str) -> bool:
    return (bool(settings.zelle_number and settings.zelle_holder)
            if method == "zelle" else bool(payment_url(method)))


def payment_methods_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"💜 Zelle · {'disponible' if payment_ready('zelle') else 'pendiente'}", callback_data="pay:method:zelle")],
        [InlineKeyboardButton(f"💚 Cash App · {'disponible' if payment_ready('cashapp') else 'pendiente'}", callback_data="pay:method:cashapp")],
        [InlineKeyboardButton(f"💙 PayPal · {'disponible' if payment_ready('paypal') else 'pendiente'}", callback_data="pay:method:paypal")],
    ])


async def show_payment_method(message, context: ContextTypes.DEFAULT_TYPE, method: str) -> None:
    flow = context.user_data.get("flow", {})
    amount = money(flow["amount_cents"])
    if method == "zelle" and payment_ready(method):
        details = (
            "💜 <b>RANDY SYSTEMS | ZELLE</b>\n"
            f"💰 Recarga: <b>{amount}</b>\n\n"
            f"📱 Número: <code>{html.escape(settings.zelle_number)}</code>\n"
            f"👤 Titular: <b>{html.escape(settings.zelle_holder)}</b>\n\n"
            "Envía el pago y luego toca «Enviar comprobante». "
            "El saldo se agrega cuando el administrador lo apruebe."
        )
        buttons = InlineKeyboardMarkup([
            [InlineKeyboardButton("📎 Enviar comprobante", callback_data="pay:proof")],
            [InlineKeyboardButton("⬅️ Otros métodos", callback_data="pay:methods")],
        ])
    elif payment_ready(method):
        name = "Cash App" if method == "cashapp" else "PayPal"
        url = payment_url(method)
        details = (f"💳 <b>RANDY SYSTEMS | {name}</b>\n"
                   f"💰 Recarga: <b>{amount}</b>\n\n"
                   f"🔗 <a href=\"{html.escape(url, quote=True)}\">Abrir enlace de pago</a>\n\n"
                   "Comprueba el destinatario y el importe antes de pagar. "
                   "Después envía tu comprobante para revisión del administrador; "
                   "el saldo no se acredita automáticamente.")
        buttons = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"🔗 Abrir {name}", url=url)],
            [InlineKeyboardButton("📎 Enviar comprobante", callback_data="pay:proof")],
            [InlineKeyboardButton("⬅️ Otros métodos", callback_data="pay:methods")],
        ])
    else:
        name = {"cashapp": "Cash App", "paypal": "PayPal", "zelle": "Zelle"}[method]
        details = (f"💳 <b>RANDY SYSTEMS | {name}</b>\n"
                   f"💰 Recarga: <b>{amount}</b>\n\n"
                   "⏳ Este método está en proceso. "
                   "No envíes dinero a enlaces que no aparezcan aquí.")
        buttons = InlineKeyboardMarkup([[
            InlineKeyboardButton("⬅️ Otros métodos", callback_data="pay:methods")
        ]])
    image_path = Path(__file__).with_name(f"payment-{method}.png")
    if image_path.is_file():
        with image_path.open("rb") as picture:
            await message.reply_photo(picture, caption=details, reply_markup=buttons, parse_mode=ParseMode.HTML)
    else:
        await message.reply_text(details, reply_markup=buttons, parse_mode=ParseMode.HTML)


async def begin_add_keys(update: Update) -> None:
    await update.effective_message.reply_text("🔑 Selecciona el producto:", reply_markup=product_buttons("addkeys", active_only=False))


async def begin_product_file(update: Update) -> None:
    await update.effective_message.reply_text("📎 Selecciona el producto:", reply_markup=product_buttons("addfile", active_only=False))


async def begin_product_media(update: Update) -> None:
    await update.effective_message.reply_text(
        "🎨 <b>Multimedia del producto</b>\nSelecciona el producto para agregar foto o sticker animado:",
        reply_markup=product_buttons("media", active_only=False),
        parse_mode=ParseMode.HTML,
    )


async def begin_zentry_generate(update: Update) -> None:
    if not zentry.configured:
        await update.effective_message.reply_text(
            "⚠️ <b>ZentryAuth todavía no está conectado.</b>\n"
            "Guarda <code>ZENTRY_SELLER_KEY</code> y <code>ZENTRY_SELLER_SECRET</code> en Render. "
            "Nunca los envíes por Telegram ni por este chat.",
            parse_mode=ParseMode.HTML,
        )
        return
    await update.effective_message.reply_text(
        "⚡ <b>Generar keys en ZentryAuth</b>\nSelecciona el producto; se usará su duración configurada:",
        reply_markup=product_buttons("zentrygen", active_only=False),
        parse_mode=ParseMode.HTML,
    )


async def begin_zentry_control(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not zentry.configured:
        await begin_zentry_generate(update)
        return
    context.user_data["flow"] = {"name": "zentry_control_key"}
    await update.effective_message.reply_text("🛡️ Envía la key que deseas consultar o administrar:")


async def run_key_command(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str) -> None:
    user = current_user(update)
    language = language_of(user)
    if not can_control_keys(user["telegram_id"]):
        await update.effective_message.reply_text(
            "⛔ Only Admin or VIP partners can use this command."
            if language == "en" else "⛔ Este comando es solo para Admin o Socio VIP."
        )
        return
    if not context.args:
        await update.effective_message.reply_text(f"Uso: /{action} KEY")
        return
    license_key = context.args[0].strip()
    operations = {
        "reset": zentry.reset_hwid,
        "bankey": zentry.ban_license,
        "unbankey": zentry.unban_license,
        "keyinfo": zentry.license_info,
    }
    try:
        result = await asyncio.to_thread(operations[action], license_key)
    except ZentryError as exc:
        await update.effective_message.reply_text(f"❌ {html.escape(str(exc))}", parse_mode=ParseMode.HTML)
        return
    if action == "keyinfo":
        data_result = result.get("data", result)
        pretty = json.dumps(data_result, ensure_ascii=False, indent=2, default=str)[:3500]
        await update.effective_message.reply_text(
            f"🔎 <b>{'License status' if language == 'en' else 'Estado de la licencia'}</b>\n"
            f"<pre>{html.escape(pretty)}</pre>", parse_mode=ParseMode.HTML,
        )
    else:
        label = {"reset": "Reset HWID", "bankey": "Key bloqueada", "unbankey": "Key desbloqueada"}[action]
        await update.effective_message.reply_text(f"✅ {label}")


async def reset_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await run_key_command(update, context, "reset")


async def ban_key_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await run_key_command(update, context, "bankey")


async def unban_key_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await run_key_command(update, context, "unbankey")


async def key_info_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await run_key_command(update, context, "keyinfo")


RS_PREMIUM_URL = "https://randy-rs-premium-api-h8ky.onrender.com"
RS_PREMIUM_ACTIONS = {"create":"Crear key","reset":"Reset HWID","block":"Bloquear key","unblock":"Desbloquear key","extend":"Agregar días a key","shorten":"Quitar días a key","info":"Consultar key","list":"Buscar licencias"}

class RSPremiumError(Exception):
    pass

class RSPremiumNotFound(RSPremiumError):
    pass

class RSPremiumNoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def rs_premium_request(path, payload):
    secret = os.getenv("RS_BOT_TOKEN", "").strip()
    if len(secret) < 32:
        raise RSPremiumError("Falta configurar el token de integración en Render.")
    req = urllib.request.Request(RS_PREMIUM_URL+"/admin/v1/keys"+path,
        data=json.dumps(payload).encode(), headers={"Content-Type":"application/json","X-RS-Admin-Token":secret}, method="POST")
    try:
        with urllib.request.build_opener(RSPremiumNoRedirect()).open(req, timeout=25) as response:
            result=json.loads(response.read(524288))
        if not isinstance(result,dict):
            raise RSPremiumError("Respuesta inválida. Comprueba el panel antes de repetir.")
        return result
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and path == "/manage":
            raise RSPremiumNotFound("Licencia no encontrada en el ámbito autorizado.") from None
        raise RSPremiumError({400:"Datos inválidos.",401:"Token de integración rechazado.",404:"Ruta de API no disponible."}.get(exc.code,"API HTTP "+str(exc.code)+". Comprueba el panel antes de repetir.")) from None
    except (OSError,ValueError):
        raise RSPremiumError("API no disponible o resultado incierto. Comprueba el panel antes de repetir.") from None

def rs_premium_is_owner(update,context):
    return (panel(context)=="admin" and update.effective_chat.type=="private"
            and update.effective_user.id in settings.admin_ids and is_admin(update.effective_user.id))

def rs_mini2_owner_test(user):
    return bool(user and user["role"]=="admin" and user["telegram_id"] in settings.admin_ids
                and db.private_setting("rs_mini2_owner_test:"+str(user["telegram_id"]))=="1")

def rs_mini2(user):
    return bool(rs_mini2_owner_test(user) or (user and user["role"]=="reseller" and db.private_setting("rs_mini2:"+str(user["telegram_id"]))=="1"))

def rs_premium_global(update,context):
    return rs_premium_is_owner(update,context) and not rs_mini2_owner_test(db.user(update.effective_user.id))

async def rs_mini2_test(update,context,enabled=True):
    user=current_user(update)
    if not update.effective_chat or update.effective_chat.type!="private" or user["role"]!="admin" or update.effective_user.id not in settings.admin_ids:
        await update.effective_message.reply_text("🔒 Prueba reservada al propietario.")
        return
    db.set_private_setting("rs_mini2_owner_test:"+str(update.effective_user.id),"1" if enabled else "0")
    context.user_data.pop("rs_premium",None)
    context.user_data.pop("flow",None)
    context.user_data.pop("rs_mini2_preview",None)
    if enabled:
        await update.effective_message.reply_text("🧪 Modo Mini Admin 2 activado. Tu rango Owner no cambia. También puedes abrir el bot de clientes y usar /start. Solo administra tus propias licencias de prueba.")
        await rs_premium_menu(update,context)
    else:
        await send_home(update,context,"✅ Prueba finalizada. Permisos Owner conservados.")

async def rs_mini2_test_on(update,context):
    await rs_mini2_test(update,context,True)

async def rs_mini2_test_off(update,context):
    await rs_mini2_test(update,context,False)

def rs_premium_allowed(update,context):
    return bool(update.effective_chat and update.effective_user and update.effective_chat.type=="private" and
                (rs_premium_is_owner(update,context) or (panel(context)!="admin" and rs_mini2(db.user(update.effective_user.id)))))

def rs_mini2_keyboard(user, markup):
    if not rs_mini2(user): return markup
    rows=[list(row) for row in markup.keyboard]
    rows.append([KeyboardButton("💎 RS Premium API" if language_of(user)=="en" else "💎 API RS Premium")])
    return ReplyKeyboardMarkup(rows,resize_keyboard=True)

def rs_price_in(con, uid, days):
    def setting(key):
        row=con.execute("SELECT value FROM private_settings WHERE key=?",(key,)).fetchone()
        return str(row["value"]) if row else ""
    if not 1<=days<=365: return None
    mapped=setting("rs_premium_product:"+str(days))
    product=None
    if mapped:
        if not mapped.isdigit() or int(mapped)<=0: return None
        product=con.execute("""SELECT p.id,p.name,p.price_cents AS base, r.price_cents AS special
            FROM products p LEFT JOIN reseller_prices r ON r.product_id=p.id AND r.user_id=?
            LEFT JOIN reseller_product_access a ON a.product_id=p.id AND a.user_id=?
            WHERE p.id=? AND p.active=1 AND p.duration_days=? AND COALESCE(a.allowed,1)=1""",(uid,uid,int(mapped),days)).fetchone()
        if not product: return None
    exact=setting("rs_premium_client:"+str(uid)+":"+str(days))
    daily=setting("rs_premium_client:"+str(uid)+":daily")
    pid=product["id"] if product else 0
    name=product["name"] if product else "RS Premium"
    if exact.isdigit() and int(exact)>0: return {"id":pid,"name":name,"price":int(exact)}
    if daily.isdigit() and int(daily)>0: return {"id":pid,"name":name,"price":int(daily)*days}
    if product: return {"id":pid,"name":name,"price":product["special"] if product["special"] is not None else product["base"]}
    rate=setting("rs_premium_daily_rate")
    if rate.isdigit() and 0<int(rate)<=100000: return {"id":0,"name":name,"price":int(rate)*days}
    return None

def rs_price(uid,days):
    with db.connect() as con: return rs_price_in(con,uid,days)

def rs_order_table(con):
    con.execute("""CREATE TABLE IF NOT EXISTS rs_premium_orders(
        ref TEXT PRIMARY KEY,user_id INTEGER NOT NULL, product_id INTEGER NOT NULL,
        price_cents INTEGER NOT NULL,payload TEXT NOT NULL, status TEXT NOT NULL,
        balance_after INTEGER NOT NULL, license_id TEXT, created_at TEXT NOT NULL)""")

def rs_reserve(uid,payload):
    qty=payload.get("quantity",1)
    if payload.get("max_devices")!=1 or not isinstance(qty,int) or not 1<=qty<=10:
        raise RSPremiumError("Cada key admite un dispositivo; máximo 10 keys por compra.")
    ref=payload["request_id"]
    refs=[ref] if qty==1 else [hashlib.sha256((ref+":"+str(i)).encode()).hexdigest()[:32] for i in range(1,qty+1)]
    with db.transaction() as con:
        rs_order_table(con)
        old=[con.execute("SELECT * FROM rs_premium_orders WHERE ref=? AND user_id=?",(r,uid)).fetchone() for r in refs]
        if all(old): return [dict(r) for r in old]
        if any(old): raise RSPremiumError("Compra ya registrada. Revisa el historial antes de repetir.")
        user=con.execute("SELECT * FROM users WHERE telegram_id=?",(uid,)).fetchone()
        role=user["role"] if user else ""
        permission_key=("rs_mini2_owner_test:" if role=="admin" else "rs_mini2:")+str(uid)
        permission=con.execute("SELECT value FROM private_settings WHERE key=?",(permission_key,)).fetchone()
        if not user or role not in ("admin","reseller") or (role=="admin" and uid not in settings.admin_ids) or not permission or permission["value"]!="1" or (role!="admin" and user["access_scope"]=="certificates"):
            raise RSPremiumError("Tu cuenta no tiene acceso a estas compras.")
        price=rs_price_in(con,uid,payload["duration_days"])
        if not price or price["id"]!=payload["product_id"] or price["price"]!=payload["quoted_price"]:
            raise RSPremiumError("El precio cambió o el plan ya no está disponible. No se descontó saldo.")
        cents=int(price["price"])
        total=cents*qty
        if cents<=0 or user["balance_cents"]<total:
            raise RSPremiumError("Saldo insuficiente. No se generó ninguna key.")
        balance=user["balance_cents"]-total
        now=datetime.now(timezone.utc).isoformat()
        con.execute("UPDATE users SET balance_cents=?,updated_at=? WHERE telegram_id=?",(balance,now,uid))
        orders=[]
        for i,child_ref in enumerate(refs,1):
            remote={k:payload[k] for k in ("duration_days","max_devices","label","delegated_owner")}
            remote["request_id"]=child_ref
            if qty>1: remote["label"]=remote["label"][:110]+" #"+str(i).zfill(2)
            after=user["balance_cents"]-cents*i
            con.execute("INSERT INTO ledger(user_id,kind,amount_cents,balance_after_cents,reference,created_at) VALUES(?,?,?,?,?,?)",(uid,"purchase",-cents,after,"rs-premium:"+child_ref,now))
            con.execute("INSERT INTO rs_premium_orders(ref,user_id,product_id,price_cents,payload,status,balance_after,created_at) VALUES(?,?,?,?,?,'pending',?,?)",(child_ref,uid,price["id"],cents,json.dumps(remote),after,now))
            orders.append({"ref":child_ref,"user_id":uid,"price_cents":cents,"payload":json.dumps(remote),"status":"pending","balance_after":after})
        return orders


def rs_order_complete(uid,ref,license_id):
    with db.transaction() as con:
        rs_order_table(con)
        con.execute("UPDATE rs_premium_orders SET status='completed',license_id=? WHERE ref=? AND user_id=?",(license_id,ref,uid))

def rs_copy_markup(key):
    from telegram import CopyTextButton
    return InlineKeyboardMarkup([[InlineKeyboardButton("📋 Copiar key",copy_text=CopyTextButton(str(key)),style="primary")]])

async def rs_paid_delivery(message,row):
    try:
        result=await asyncio.to_thread(rs_premium_request,"",json.loads(row["payload"]))
        if not isinstance(result.get("key"),str) or not result.get("id") or result.get("request_id")!=row["ref"]:
            raise RSPremiumError("Emisión no confirmada.")
        await asyncio.to_thread(rs_order_complete,row["user_id"],row["ref"],result["id"])
        expiry=datetime.fromtimestamp(int(result["expires_at"]),timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
        payload=json.loads(row["payload"])
        await message.reply_text("💎 <b>RS EXTERNAL IOS</b>\n<code>PREMIUM · LICENCIA DIGITAL</code>\n━━━━━━━━━━━━━━━━━━\n✅ <b>COMPRA CONFIRMADA</b>\nCliente: <b>"+html.escape(payload["label"])+"</b>\n\n<b>KEY DE ACTIVACIÓN</b>\n<code>"+html.escape(result["key"])+"</code>\n\nVigencia: "+str(payload["duration_days"])+" días\nDispositivos: "+str(payload["max_devices"])+"\nVencimiento: "+expiry+"\n━━━━━━━━━━━━━━━━━━\n<b>Importe: "+money(row["price_cents"])+"</b>\nSaldo después de la compra: "+money(row["balance_after"])+"\nReferencia: <code>"+row["ref"]+"</code>\n━━━━━━━━━━━━━━━━━━\nConserva tu key en un lugar seguro.",parse_mode=ParseMode.HTML,protect_content=True,reply_markup=rs_copy_markup(result["key"]))
        return True
    except Exception:
        log.warning("RS Premium paid order %s requires recovery",row["ref"])
        await message.reply_text("⚠️ Compra registrada, entrega pendiente. Recupera tu pedido desde Mis compras; no vuelvas a comprar la misma licencia.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📦 Recuperar pedido",callback_data="rsp:recover:"+row["ref"])]]),protect_content=True)
        return False

def rs_client_price_target(target):
    user=db.user(target)
    return user if user and (user["role"]=="reseller" or (user["role"]=="admin" and target in settings.admin_ids)) else None

async def rs_client_pricing(update,context,target,page=0):
    if not rs_premium_is_owner(update,context): return
    user=rs_client_price_target(target)
    if not user:
        await update.effective_message.reply_text("Revendedor no disponible.")
        return
    context.user_data.pop("rs_premium",None)
    context.user_data.pop("flow",None)
    days=[1,3,5,6,7,10,15,20,25,30,31,45,60,90,120,180,365]
    daily=db.private_setting("rs_premium_client:"+str(target)+":daily")
    rows=[]
    con=db.connect()
    try:
        for n in days:
            p=rs_price_in(con,target,n)
            rows.append(InlineKeyboardButton(str(n)+"d · "+(money(p["price"]) if p else "Sin tarifa"),callback_data="rsp:clientset:"+str(target)+":"+str(n)))
    finally: con.close()
    buttons=[rows[i:i+2] for i in range(0,len(rows),2)]
    buttons.insert(0,[InlineKeyboardButton("💵 Precio por día",callback_data="rsp:clientset:"+str(target)+":daily")])
    buttons.append([InlineKeyboardButton("✏️ Otra duración",callback_data="rsp:clientcustom:"+str(target))])
    buttons.append([InlineKeyboardButton("↩ Volver",callback_data="rsp:clientback:"+str(target))])
    name=html.escape(str(user["full_name"]))
    await update.effective_message.reply_text("💎 <b>RS PREMIUM | TARIFAS PRIVADAS</b>\n━━━━━━━━━━━━━━━━━━\n<b>"+name+"</b>\nID: <code>"+str(target)+"</code>\nPrecio diario personal: <b>"+(money(int(daily)) if daily.isdigit() and int(daily)>0 else "No asignado")+"</b>\n━━━━━━━━━━━━━━━━━━\nSelecciona una duración para cambiar el precio total de esa key. La tarifa exacta tiene prioridad sobre la diaria personal y los precios del catálogo. Escribe 0 para retirar un precio personalizado.",parse_mode=ParseMode.HTML,reply_markup=InlineKeyboardMarkup(buttons))

async def rs_pricing_menu(update,context,page=0):
    if not rs_premium_is_owner(update,context):
        await update.effective_message.reply_text("🔒 Solo el propietario.")
        return
    products=[p for p in db.products() if 1<=int(p["duration_days"])<=365]
    page=max(0,min(page,max(0,(len(products)-1)//8)))
    rate=db.private_setting("rs_premium_daily_rate")
    rate_label=money(int(rate)) if rate.isdigit() and int(rate)>0 else "Sin configurar"
    rows=[]
    for p in products[page*8:(page+1)*8]:
        linked=db.private_setting("rs_premium_product:"+str(p["duration_days"]))==str(p["id"])
        rows.append([InlineKeyboardButton(("✓ " if linked else "")+str(p["duration_days"])+"d · "+money(p["price_cents"])+" · "+str(p["name"])[:28],callback_data="rsp:link:"+str(p["id"]))])
    nav=[]
    if page>0: nav.append(InlineKeyboardButton("‹ Anterior",callback_data="rsp:prices:"+str(page-1)))
    if (page+1)*8<len(products): nav.append(InlineKeyboardButton("Siguiente ›",callback_data="rsp:prices:"+str(page+1)))
    if nav: rows.append(nav)
    rows.append([InlineKeyboardButton("💵 Configurar precio por día",callback_data="rsp:rate")])
    rows.append([InlineKeyboardButton("🧪 Mis tarifas de prueba",callback_data="rsp:clientprice:"+str(update.effective_user.id))])
    rows.append([InlineKeyboardButton("↩ Volver",callback_data="rsp:panel")])
    await update.effective_message.reply_text("💎 <b>RS PREMIUM | TARIFAS</b>\n━━━━━━━━━━━━━━━━━━\nTarifa diaria general: <b>"+rate_label+"</b>\n\nVincula los productos del catálogo para respetar el precio especial de cada socio. La tarifa diaria se usa únicamente para duraciones sin producto vinculado. El importe es por licencia, sin multiplicarlo por dispositivos.\n\nSelecciona un producto para revisar su vinculación.",parse_mode=ParseMode.HTML,reply_markup=InlineKeyboardMarkup(rows))

async def rs_price_config(update,context):
    if not rs_premium_is_owner(update,context):
        await update.effective_message.reply_text("🔒 Solo el propietario.")
        return
    args=context.args or []
    if not args:
        await rs_pricing_menu(update,context)
        return
    try:
        days,product_id=map(int,args)
        p=db.product(product_id)
        if not 1<=days<=365 or not p or not p["active"] or int(p["duration_days"])!=days: raise ValueError()
    except (ValueError,TypeError):
        await update.effective_message.reply_text("Uso: /rspprice DIAS ID_PRODUCTO. El producto debe estar activo y tener esa duración.")
        return
    db.set_private_setting("rs_premium_product:"+str(days),str(product_id))
    await update.effective_message.reply_text("✅ Tarifa vinculada: "+str(days)+" días · "+str(p["name"])+" · "+money(p["price_cents"])+". Se respetan precios especiales por socio.")

async def rs_premium_scoped_call(update,context,action,payload):
    if not rs_premium_allowed(update,context):
        await update.effective_message.reply_text("🔒 Acceso revocado. Vuelve al menú.")
        return
    owner=rs_premium_global(update,context)
    if action in ("extend","shorten") and not owner:
        await update.effective_message.reply_text("🔒 Solo el propietario puede modificar la vigencia.")
        return
    if action=="create" and not 1<=int(payload.get("duration_days",0))<=365:
        await update.effective_message.reply_text("Vigencia permitida: 1 a 365 días. No se descontó saldo.")
        return
    if action=="create" and (payload.get("max_devices")!=1 or not isinstance(payload.get("quantity",1),int) or not 1<=payload.get("quantity",1)<=10):
        await update.effective_message.reply_text("Cada key admite un dispositivo. Inicia una nueva emisión. No se descontó saldo.")
        return
    if action=="create" and owner==("quoted_price" in payload):
        await update.effective_message.reply_text("El modo de acceso cambió. Abre Emitir licencia otra vez.")
        return
    if not owner:
        scope=str(update.effective_user.id)
        try:
            probe=await asyncio.to_thread(rs_premium_request,"/list",{"delegated_owner":scope,"search":"","offset":0})
            if probe.get("scope_version")!=1 or probe.get("billing_version")!=1 or probe.get("delegated_owner")!=scope:
                raise RSPremiumError("El aislamiento de licencias aún no está disponible.")
        except Exception:
            await update.effective_message.reply_text("⚠️ Acceso temporalmente no disponible. No se ejecutó la operación.")
            return
        if not rs_premium_allowed(update,context):
            await update.effective_message.reply_text("🔒 Acceso revocado.")
            return
        payload={**payload,"delegated_owner":scope}
        if action=="extend":
            await update.effective_message.reply_text("La renovación de clientes requiere tarifa propia. Contacta al administrador.")
            return
        if action=="create":
            try:
                orders=await asyncio.to_thread(rs_reserve,update.effective_user.id,payload)
            except RSPremiumError as exc:
                await update.effective_message.reply_text("⚠️ "+str(exc))
                return
            except Exception:
                await update.effective_message.reply_text("⚠️ No se confirmó el registro de la compra. Revisa Mis compras antes de repetir.")
                return
            delivered=0
            for row in orders:
                if not await rs_paid_delivery(update.effective_message,row): break
                delivered+=1
            if len(orders)>1:
                await update.effective_message.reply_text("🔷 LOTE PREMIUM · "+str(delivered)+"/"+str(len(orders))+" entregadas\nTotal registrado: "+money(sum(r["price_cents"] for r in orders))+"\nSaldo: "+money(orders[-1]["balance_after"])+("\nRecupera las pendientes desde el historial sin volver a pagar." if delivered<len(orders) else ""),reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Historial de compras",callback_data="rsp:orders",style="primary")]]),protect_content=True)
            return
    if action=="create":
        qty=payload.get("quantity",1)
        for i in range(1,qty+1):
            child={k:payload[k] for k in ("duration_days","max_devices","label")}
            if qty>1: child["label"]=child["label"][:110]+" #"+str(i).zfill(2)
            if not await rs_premium_call(update.effective_message,action,child): break
        return
    await rs_premium_call(update.effective_message,action,payload,
        owner_test=rs_premium_is_owner(update,context) and rs_mini2_owner_test(db.user(update.effective_user.id)))


def rs_premium_summary(row):
    expiration=datetime.fromtimestamp(int(row["expires_at"]),timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    remaining=max(0,(int(row["expires_at"])-int(datetime.now(timezone.utc).timestamp())+86399)//86400)
    status={"active":"Activa","blocked":"Bloqueada","expired":"Vencida"}.get(row.get("status"),str(row.get("status","")))
    return (str(row.get("label") or "Sin nombre")+" · "+status+"\nDías restantes: "+str(remaining)+
            "\nVence: "+expiration+"\nDispositivos: "+str(row.get("devices",0))+"/"+str(row.get("max_devices",1))+"\nID: "+str(row["id"]))

def rs_owner_card(balance=None, row=None, action="info"):
    from certificate_card import _crystal, _font, _fit, _panel, _jpeg
    height = 460 if row is None else 735
    picture, draw = _crystal(960, height)
    # Faceted sapphire corners, independent of Telegram's message theme.
    for x, y, dx, dy in ((15,15,1,1),(944,15,-1,1),(15,height-16,1,-1),(944,height-16,-1,-1)):
        def p(a,b): return (x+a*dx,y+b*dy)
        draw.polygon([p(0,0),p(104,0),p(38,42),p(0,108)],fill="#144ba8")
        draw.polygon([p(0,0),p(38,42),p(0,68)],fill="#49c9ff")
        draw.polygon([p(38,42),p(104,0),p(69,75)],fill="#0a2b70")
        draw.line([p(104,0),p(38,42),p(0,108)],fill="#a8efff",width=3)
        draw.line([p(0,0),p(69,75)],fill="#3e9eff",width=2)
    if row is None:
        draw.rounded_rectangle((48,45,212,205),radius=30,fill="#071e42",outline="#57c6ff",width=3)
        draw.text((130,125),"RS",anchor="mm",font=_font(67,True),fill="#a9e8ff",stroke_width=1,stroke_fill="#2069c4")
        draw.text((239,55),"RANDY MOD",font=_font(24,True),fill="#86cbff")
        draw.text((239,94),"PREMIUM LICENSE",font=_font(41,True),fill="#f1f9ff")
        draw.text((239,145),"STUDIO  /  OWNER",font=_font(30,True),fill="#74c8ff")
        draw.line((48,228,912,228),fill="#49baff",width=3)
        _panel(draw,(48,250,912,347))
        draw.text((75,266),"ACCESO ADMINISTRATIVO PRIVADO",font=_font(23,True),fill="#a1d8ff")
        draw.text((75,304),"Emisión gratuita  ·  1 a 365 días",font=_font(28,True),fill="white")
        draw.text((48,389),"CREAR  /  CONSULTAR  /  RESET  /  BLOQUEAR",font=_font(21,True),fill="#8ac8ff")
    else:
        draw.text((48, 42), "RS  /  PREMIUM LICENSE STUDIO", font=_font(25, True), fill="#80ceff")
        draw.text((48, 88), {"block":"KEY BLOQUEADA","unblock":"KEY DESBLOQUEADA","reset":"HWID RESTABLECIDO","info":"DETALLE DE LICENCIA","extend":"VIGENCIA AMPLIADA","shorten":"VIGENCIA REDUCIDA"}.get(action,"LICENCIA RS"), font=_font(38, True), fill="white")
        draw.line((48, 145, 912, 145), fill="#49baff", width=2)
        expiry = int(row["expires_at"])
        remaining = max(0, (expiry - int(datetime.now(timezone.utc).timestamp()) + 86399) // 86400)
        status = {"blocked":"BLOQUEADA","active":"ACTIVA","expired":"VENCIDA"}.get(row.get("status"),"NO DISPONIBLE")
        draw.rounded_rectangle((48, 166, 912, 227), radius=18, fill="#471d35" if status=="BLOQUEADA" else "#123648", outline="#ff6580" if status=="BLOQUEADA" else "#50c8ff", width=2)
        draw.text((70, 181), status, font=_font(29, True), fill="#ffd4db" if status=="BLOQUEADA" else "#d5f5ff")
        fields = [("NOMBRE", str(row.get("label") or "Sin nombre")), ("DIAS RESTANTES", str(remaining)), ("VENCE UTC", datetime.fromtimestamp(expiry, timezone.utc).strftime("%Y-%m-%d %H:%M")), ("DISPOSITIVOS", str(row.get("devices",0))+"/"+str(row.get("max_devices",1))), ("ID", str(row["id"]))]
        for i, (label, value) in enumerate(fields):
            y=247+i*48
            draw.text((50,y), label, font=_font(18,True), fill="#8dbdf1")
            draw.text((319,y-2), value, font=_fit(draw,value,585,23,False), fill="#f0f8ff")
            draw.line((50,y+32,910,y+32),fill="#254c78",width=1)
        _panel(draw,(48,499,912,680))
        for i,(label,key) in enumerate((("ULTIMA CONEXION","last_seen"),("ULTIMA IP","last_ip"),("MODELO","device_model"),("iOS","ios_version"))):
            y=516+i*39
            value=str(row.get(key) or "No registrado")
            draw.text((69,y),label,font=_font(18,True),fill="#8dcaff")
            draw.text((350,y),value,font=_fit(draw,value,532,22,False),fill="#eef8ff")
        draw.text((48,700),"RS SYSTEMS  /  ACCESO PRIVADO OWNER",font=_font(17,True),fill="#7cb8eb")
    image = io.BytesIO(_jpeg(picture))
    image.name = "rs-owner.jpg"
    return image


async def rs_premium_menu(update, context):
    if not rs_premium_allowed(update,context):
        await update.effective_message.reply_text("🔒 Acceso reservado al propietario.")
        return
    context.user_data.pop("rs_premium",None)
    context.user_data.pop("flow",None)
    context.user_data.pop("records_searching",None)
    owner=rs_premium_global(update,context)
    testing=rs_mini2_owner_test(db.user(update.effective_user.id))
    rank="OWNER · EMISIÓN GRATUITA" if owner else ("MINI ADMIN 2 · MODO PRUEBA" if testing else "MINI ADMIN 2 · LICENCIAS PROPIAS")
    rows=[
        [InlineKeyboardButton("🔑 Crear keys",callback_data="rsp:create",style="primary")],
        [InlineKeyboardButton("🔎 Consultar keys",callback_data="rsp:list",style="primary"),InlineKeyboardButton("🔄 Reset HWID",callback_data="rsp:reset",style="primary")],
        [InlineKeyboardButton("🔒 Bloquear",callback_data="rsp:block",style="danger"),InlineKeyboardButton("🔓 Desbloquear",callback_data="rsp:unblock",style="success")],
    ]
    if not owner:
        rows.append([InlineKeyboardButton("📦 Historial de compras",callback_data="rsp:orders",style="primary")])
    else:
        rows.append([InlineKeyboardButton("📋 Mis keys · Gestionar días",callback_data="rsp:ownerlist",style="primary")])
        rows.append([InlineKeyboardButton("➕ Agregar días",callback_data="rsp:extend",style="primary"),InlineKeyboardButton("➖ Quitar días",callback_data="rsp:shorten",style="danger")])
        rows.append([InlineKeyboardButton("💎 Tarifas por revendedor",callback_data="rsp:pricing",style="primary")])
        rows.append([InlineKeyboardButton("🧪 Probar Mini Admin 2",callback_data="rsp:teston",style="primary")])
    if testing and rs_premium_is_owner(update,context):
        rows.append([InlineKeyboardButton("💎 Mis tarifas de prueba",callback_data="rsp:clientprice:"+str(update.effective_user.id),style="primary")])
    if testing: rows.append([InlineKeyboardButton("↩ Finalizar prueba",callback_data="rsp:testoff")])
    rows.append([InlineKeyboardButton("↩️ Volver",callback_data="rsp:home")])
    balance = money(db.user(update.effective_user.id)["balance_cents"])
    caption = "💎 <b>RS EXTERNAL IOS</b>\n<code>PREMIUM LICENSE STUDIO · V4</code>\n━━━━━━━━━━━━━━━━━━\n<b>"+rank+"</b>\n💳 Saldo: <b>"+balance+"</b>\n━━━━━━━━━━━━━━━━━━\nLicencias privadas · 1 a 365 días"
    markup = InlineKeyboardMarkup(rows)
    if owner:
        try:
            # The decorative header contains no credentials or customer data.
            # Protected media can appear blank in iOS screenshots.
            await update.effective_message.reply_photo(rs_owner_card(),caption="👑 <b>PANEL OWNER · RS CRYSTAL V5</b>\n💳 Saldo: <b>"+balance+"</b>\nSelecciona una operación.",
                parse_mode=ParseMode.HTML,reply_markup=markup,protect_content=False)
            return
        except Exception:
            log.exception("Owner card unavailable; using native menu")
    await update.effective_message.reply_text(caption,parse_mode=ParseMode.HTML,reply_markup=markup)
    return


async def rs_premium_call(message, action, payload, owner_test=False):
    try:
        if action in ("list","status"):
            result=await asyncio.to_thread(rs_premium_request,"/list",payload)
            if action=="status":
                await message.reply_text("✅ API autenticada y base de datos accesible.")
                return
            rows=result.get("items",[])
            for row in rows[:10]:
                await message.reply_text(rs_premium_summary(row),protect_content=True)
            if not rows:
                await message.reply_text("Sin licencias para esta búsqueda.")
            if len(rows)>10 or result.get("next_offset") is not None:
                await message.reply_text("Más resultados: pulsa Buscar y escribe un nombre más específico.")
        elif action=="create":
            result=await asyncio.to_thread(rs_premium_request,"",payload)
            if not isinstance(result.get("key"),str) or not result.get("id"):
                raise RSPremiumError("Creación no confirmada. Comprueba el panel.")
            expiry=datetime.fromtimestamp(int(result["expires_at"]),timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
            await message.reply_text("✅ RS PREMIUM · LICENCIA OWNER SIN CARGO\n━━━━━━━━━━━━━━━━━━\nNombre: "+payload["label"]+"\nKey: "+result["key"]+"\nDías: "+str(payload["duration_days"])+"\nDispositivos: "+str(payload["max_devices"])+"\nVence: "+expiry+"\nID: "+result["id"]+"\nGuarda la key; solo se muestra al crearla.",protect_content=True,reply_markup=rs_copy_markup(result["key"]))
            return True
        else:
            result=await asyncio.to_thread(rs_premium_request,"/manage",{"action":action,**payload})
            title = {"block":"Key bloqueada","unblock":"Key desbloqueada","reset":"HWID restablecido","info":"Detalle de licencia"}.get(action,RS_PREMIUM_ACTIONS[action])
            receipt = "✅ "+title+"\n"+rs_premium_summary(result)
            if action=="extend":
                receipt += "\nDías solicitados: +"+str(payload["days"])
            elif action=="shorten":
                receipt += "\nReducción solicitada: -"+str(payload["days"])
            owner_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📋 Mis keys",callback_data="rsp:ownerlist",style="primary")]]) if action in ("extend","shorten") and "delegated_owner" not in payload else None
            if "delegated_owner" not in payload:
                receipt += "\n━━━━━━━━━━━━━━━━━━\n" + "\n".join(label+": "+str(result.get(key) or "No registrado") for label,key in (("Última conexión","last_seen"),("Última IP","last_ip"),("Dispositivo","device_model"),("iOS","ios_version")))
                try:
                    await message.reply_photo(rs_owner_card(row=result,action=action),caption=receipt,protect_content=True,reply_markup=owner_markup)
                    return
                except Exception:
                    log.warning("Owner receipt image unavailable; sending text")
            await message.reply_text(receipt,protect_content=True,reply_markup=owner_markup)
    except RSPremiumNotFound:
        rows=[[InlineKeyboardButton("🔎 Consultar mis keys" if "delegated_owner" in payload else "🔎 Consultar keys",callback_data="rsp:list",style="primary")]]
        if owner_test:
            rows.append([InlineKeyboardButton("↩ Finalizar prueba · Panel Owner",callback_data="rsp:testoff")])
            explanation="En modo prueba solo puedes gestionar las keys compradas desde Mini Admin 2. Para gestionar keys del administrador, finaliza la prueba y vuelve a seleccionar la operación."
        elif "delegated_owner" in payload:
            explanation="Comprueba la key o su ID en tu historial. Solo puedes gestionar licencias de tu cuenta."
        else:
            explanation="Comprueba la key completa o su ID en el listado de licencias."
        await message.reply_text("⚠️ Licencia no encontrada.\n"+explanation+"\nNo se confirmó ningún cambio.",reply_markup=InlineKeyboardMarkup(rows),protect_content=True)
    except RSPremiumError as exc:
        await message.reply_text("⚠️ "+str(exc))
    except Exception:
        log.warning("RS Premium: operación no confirmada")
        await message.reply_text("⚠️ Resultado no confirmado. No repitas sin comprobar el panel.")

def rs_duration_keyboard(page=0,uid=None):
    presets=[1,3,5,7,10,15,20,25,30,31,45,60,90,120,180,365]
    visible=presets if page==0 else list(range((max(1,min(13,page))-1)*30+1,min(max(1,min(13,page))*30,365)+1))
    prices={}
    if uid is not None:
        con=db.connect()
        try:
            prices={n:rs_price_in(con,uid,n) for n in visible}
        finally:
            con.close()
    def label(d):
        if uid is None: return ("1 año" if d==365 else str(d)+"d")
        price=prices.get(d)
        return ("1 año" if d==365 else str(d)+"d")+" · "+(money(price["price"]) if price else "Sin tarifa")
    presets=[1,3,5,7,10,15,20,25,30,31,45,60,90,120,180,365]
    if page==0:
        rows=[[InlineKeyboardButton(label(d),callback_data="rsp:day:"+str(d),style="primary") for d in presets[i:i+2]] for i in range(0,len(presets),2)]
        rows.append([InlineKeyboardButton("📅 Todos los días (1–365)",callback_data="rsp:days:1")])
    else:
        page=max(1,min(13,page))
        days=list(range((page-1)*30+1,min(page*30,365)+1))
        rows=[[InlineKeyboardButton(label(d),callback_data="rsp:day:"+str(d),style="primary") for d in days[i:i+2]] for i in range(0,len(days),2)]
        nav=[]
        if page>1: nav.append(InlineKeyboardButton("‹ Anterior",callback_data="rsp:days:"+str(page-1)))
        if page<13: nav.append(InlineKeyboardButton("Siguiente ›",callback_data="rsp:days:"+str(page+1)))
        if nav: rows.append(nav)
        rows.append([InlineKeyboardButton("↩ Duraciones rápidas",callback_data="rsp:days:0")])
    rows.append([InlineKeyboardButton("✏️ Duración personalizada",callback_data="rsp:customday")])
    rows.append([InlineKeyboardButton("Cancelar",callback_data="rsp:cancel")])
    return InlineKeyboardMarkup(rows)

async def rs_create_days(update,context):
    message=update.effective_message
    uid=None if rs_premium_global(update,context) else update.effective_user.id
    context.user_data["rs_premium"]={"action":"create","step":"days","expires":time.monotonic()+600}
    await message.reply_text("💎 RS EXTERNAL IOS • EMISIÓN\n━━━━━━━━━━━━━━━━━━\n01 / 03 · VIGENCIA\nSelecciona la cantidad de días. El plazo empieza al confirmar la emisión.\nVigencia máxima: 365 días (1 año).",reply_markup=rs_duration_keyboard(uid=uid),protect_content=True)

async def rs_create_quantity(message,state,days):
    state.update(step="quantity",days=days,devices=1,expires=time.monotonic()+600)
    rows=[[InlineKeyboardButton(str(n)+" key"+("s" if n>1 else ""),callback_data="rsp:qty:"+str(n),style="primary") for n in range(i,min(i+3,11))] for i in (1,4,7,10)]
    rows.append([InlineKeyboardButton("↩ Cambiar duración",callback_data="rsp:create"),InlineKeyboardButton("Cancelar",callback_data="rsp:cancel",style="danger")])
    await message.reply_text("🔷 02 / 03 · CANTIDAD DE KEYS\nVigencia: "+str(days)+" días por key\nCada key es independiente y admite un dispositivo.\n¿Cuántas keys deseas?",reply_markup=InlineKeyboardMarkup(rows),protect_content=True)

async def rs_create_name(message,state,qty):
    state.update(step="name",quantity=qty,devices=1,expires=time.monotonic()+600)
    rows=[[InlineKeyboardButton("↩ Cambiar cantidad",callback_data="rsp:create"),InlineKeyboardButton("Cancelar",callback_data="rsp:cancel",style="danger")]]
    await message.reply_text("🔷 03 / 03 · NOMBRE PERSONALIZADO\nVigencia: "+str(state["days"])+" días\nCantidad: "+str(qty)+" key(s)\nEscribe el nombre que deseas mostrar. Si compras varias, se numerarán automáticamente.",reply_markup=InlineKeyboardMarkup(rows),protect_content=True)


async def rs_owner_licenses(update,context,offset=0,search=""):
    if not rs_premium_global(update,context):
        return
    try:
        result=await asyncio.to_thread(rs_premium_request,"/list",{"search":search,"offset":offset})
        items=result.get("items",[])
        rows=[]
        for row in items[:10]:
            ident=str(row["id"])
            if not re.fullmatch(r"[0-9a-fA-F-]{36}",ident):
                continue
            remaining=max(0,(int(row["expires_at"])-int(datetime.now(timezone.utc).timestamp())+86399)//86400)
            status={"active":"🟢","blocked":"🔴","expired":"⚪"}.get(row.get("status"),"⚪")
            label=str(row.get("label") or "Sin nombre").replace("\n"," ")[:30]
            rows.append([InlineKeyboardButton(status+" "+label+" · "+str(remaining)+"d · "+ident[-6:],callback_data="rsp:opick:"+ident,style="primary")])
        nav=[]
        if offset>0:
            nav.append(InlineKeyboardButton("‹ Anterior",callback_data="rsp:opage:"+str(max(0,offset-10))))
        if len(items)>10 or result.get("next_offset") is not None:
            nav.append(InlineKeyboardButton("Siguiente ›",callback_data="rsp:opage:"+str(offset+10)))
        if nav: rows.append(nav)
        rows.append([InlineKeyboardButton("🔎 Buscar key / nombre / ID",callback_data="rsp:osearch"),InlineKeyboardButton("↻ Todas",callback_data="rsp:ownerlist")])
        rows.append([InlineKeyboardButton("↩ Panel Owner",callback_data="rsp:panel")])
        context.user_data["rs_owner_search"]=search
        context.user_data.pop("rs_premium",None)
        heading="💎 RS CRYSTAL · MIS KEYS\n━━━━━━━━━━━━━━━━━━\nLicencias Premium · Más recientes primero\n"
        if search: heading+="Filtro: "+search+"\n"
        heading+="Página "+str(offset//10+1)+" · "+str(min(len(items),10))+" licencias\n🟢 Activa · 🔴 Bloqueada · ⚪ Vencida\n"
        heading+=("Selecciona una licencia para modificar su vigencia." if items else "No se encontraron licencias.")
        await update.effective_message.reply_text(heading,reply_markup=InlineKeyboardMarkup(rows),protect_content=True)
    except Exception:
        await update.effective_message.reply_text("⚠️ No se pudo cargar el listado de licencias. Intenta consultar de nuevo.")

async def rs_owner_pick(update,context,ident,action="info"):
    if not rs_premium_global(update,context):
        return
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,128}",ident):
        await update.effective_message.reply_text("ID o key inválida.")
        return
    try:
        row=await asyncio.to_thread(rs_premium_request,"/manage",{"action":"info","target":ident})
        ident=str(row["id"])
        expiry=int(row["expires_at"])
        if not re.fullmatch(r"[0-9a-fA-F-]{36}",ident): raise ValueError()
        summary=rs_premium_summary(row)
    except RSPremiumNotFound:
        await update.effective_message.reply_text("⚠️ Licencia no encontrada.")
        return
    except Exception:
        await update.effective_message.reply_text("⚠️ No se pudo consultar la licencia. No se modificó nada.")
        return
    back=[InlineKeyboardButton("↩ Mis keys",callback_data="rsp:ownerlist")]
    if action=="info":
        context.user_data.pop("rs_premium",None)
        rows=[[InlineKeyboardButton("➕ Agregar días",callback_data="rsp:oadd:"+ident,style="success"),InlineKeyboardButton("➖ Quitar días",callback_data="rsp:orem:"+ident,style="danger")],back]
        await update.effective_message.reply_text("💎 RS CRYSTAL · LICENCIA\n━━━━━━━━━━━━━━━━━━\n"+summary,reply_markup=InlineKeyboardMarkup(rows),protect_content=True)
    else:
        context.user_data["rs_premium"]={"action":action,"step":"extra_days","target":ident,"expiry":expiry,"expires":time.monotonic()+600}
        verb="sumar" if action=="extend" else "quitar"
        await update.effective_message.reply_text("💎 RS CRYSTAL · VIGENCIA\n━━━━━━━━━━━━━━━━━━\n"+summary+"\n━━━━━━━━━━━━━━━━━━\nEscribe los días que quieres "+verb+" (1–365).",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Cancelar",callback_data="rsp:cancel",style="danger")],back]),protect_content=True)

async def rs_premium_callback(update,context):
    q=update.callback_query
    if q.data in ("rsp:teston","rsp:testoff"):
        await q.answer()
        await rs_mini2_test(update,context,q.data=="rsp:teston")
        return
    if q.data.startswith("rsp:grant:"):
        if not rs_premium_is_owner(update,context):
            await q.answer("Solo el propietario",show_alert=True)
            return
        try: target=int(q.data.rsplit(":",1)[1])
        except ValueError:
            await q.answer("ID inválido",show_alert=True)
            return
        user=db.user(target)
        if not user or user["role"]!="reseller":
            await q.answer("Solo clientes aprobados",show_alert=True)
            return
        enabled=not rs_mini2(user)
        db.set_private_setting("rs_mini2:"+str(target),"1" if enabled else "0")
        await q.answer("Mini Admin 2 activado" if enabled else "Mini Admin 2 revocado")
        await show_partner_manager(q.message,target)
        return
    if not rs_premium_allowed(update,context):
        await q.answer("Acceso restringido",show_alert=True)
        return
    action=q.data.split(":",1)[1]
    if action in ("ownerlist","osearch") or action.startswith(("opage:","opick:","oadd:","orem:")):
        if not rs_premium_global(update,context):
            await q.answer("Solo propietario",show_alert=True)
            return
        await q.answer()
        context.user_data.pop("rs_premium",None)
        if action=="ownerlist":
            await rs_owner_licenses(update,context)
        elif action=="osearch":
            context.user_data["rs_premium"]={"action":"owner_search","expires":time.monotonic()+600}
            await q.message.reply_text("🔎 Envía la key completa, el nombre o el ID de la licencia.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Cancelar",callback_data="rsp:cancel")]]),protect_content=True)
        elif action.startswith("opage:"):
            try: offset=int(action.split(":",1)[1])
            except ValueError: return
            if 0<=offset<=1000000:
                await rs_owner_licenses(update,context,offset,context.user_data.get("rs_owner_search",""))
        else:
            kind,ident=action.split(":",1)
            await rs_owner_pick(update,context,ident,{"opick":"info","oadd":"extend","orem":"shorten"}[kind])
        return
    if action.startswith(("clientprice:","clientset:","clientcustom:","clientback:","clientok:")):
        if not rs_premium_is_owner(update,context):
            await q.answer("Solo propietario",show_alert=True)
            return
        await q.answer()
        parts=action.split(":")
        if parts[0]=="clientok":
            state=context.user_data.get("rs_premium",{})
            if state.get("action")!="client_price" or state.get("nonce")!=parts[1] or time.monotonic()>state.get("expires",0):
                await q.message.reply_text("Confirmación vencida.")
                return
            context.user_data.pop("rs_premium",None)
            target=state["target"]
            if not rs_client_price_target(target):
                await q.message.reply_text("Revendedor no disponible.")
                return
            db.set_private_setting("rs_premium_client:"+str(target)+":"+str(state["days"]),str(state["cents"]))
            await q.message.reply_text("✅ Precio individual guardado. Solo afecta a esta cuenta.")
            await rs_client_pricing(update,context,target)
            return
        try: target=int(parts[1])
        except (ValueError,IndexError): return
        if not rs_client_price_target(target): return
        if parts[0]=="clientprice":
            await rs_client_pricing(update,context,target)
        elif parts[0]=="clientback":
            context.user_data.pop("rs_premium",None)
            if target in settings.admin_ids: await rs_pricing_menu(update,context)
            else: await show_partner_manager(q.message,target)
        else:
            days=parts[2] if len(parts)>2 else ""
            if days!="daily" and days and (not days.isdigit() or not 1<=int(days)<=365): return
            context.user_data["rs_premium"]={"action":"client_price","target":target,"days":days,"expires":time.monotonic()+300}
            prompt="Escribe la duración en días (1–365)." if not days else "Escribe el precio en USD "+("por día" if days=="daily" else "total para "+days+" días")+". Escribe 0 para retirar el precio individual."
            await q.message.reply_text(prompt,reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Cancelar",callback_data="rsp:cancel")]]))
        return
    if action=="panel":
        await q.answer()
        await rs_premium_menu(update,context)
        return
    if action=="pricing" or action.startswith(("prices:","link:","linkok:","rateok:")) or action=="rate":
        if not rs_premium_is_owner(update,context):
            await q.answer("Solo propietario",show_alert=True)
            return
        await q.answer()
        if action=="pricing" or action.startswith("prices:"):
            context.user_data.pop("rs_premium",None)
            page=int(action.split(":")[1]) if action.startswith("prices:") else 0
            await rs_pricing_menu(update,context,page)
        elif action=="rate":
            context.user_data["rs_premium"]={"action":"pricing_rate","expires":time.monotonic()+300}
            await q.message.reply_text("Escribe el precio en USD por cada día, por ejemplo 0.50. Escribe 0 para desactivar la tarifa diaria. No se aplicará hasta que confirmes.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Cancelar",callback_data="rsp:cancel")]]))
        elif action.startswith("rateok:"):
            state=context.user_data.get("rs_premium",{})
            if state.get("action")!="pricing_rate" or state.get("nonce")!=action.split(":")[1] or time.monotonic()>state.get("expires",0):
                await q.message.reply_text("Confirmación vencida.")
                return
            context.user_data.pop("rs_premium",None)
            db.set_private_setting("rs_premium_daily_rate",str(state["cents"]))
            await q.message.reply_text("✅ Tarifa diaria: "+(money(state["cents"]) if state["cents"] else "Desactivada"))
            await rs_pricing_menu(update,context)
        elif action.startswith("link:"):
            p=db.product(int(action.split(":")[1]))
            if not p or not p["active"] or not 1<=int(p["duration_days"])<=365:
                await q.message.reply_text("Producto no disponible.")
                return
            nonce=secrets.token_hex(8)
            context.user_data["rs_premium"]={"action":"pricing_link","nonce":nonce,"product_id":p["id"],"days":p["duration_days"],"expires":time.monotonic()+120}
            await q.message.reply_text("Vincular "+str(p["duration_days"])+" días a "+str(p["name"])+" · "+money(p["price_cents"])+"? Se aplicarán los precios especiales por socio.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Confirmar",callback_data="rsp:linkok:"+nonce),InlineKeyboardButton("Cancelar",callback_data="rsp:cancel")]]))
        elif action.startswith("linkok:"):
            state=context.user_data.get("rs_premium",{})
            if state.get("action")!="pricing_link" or state.get("nonce")!=action.split(":")[1] or time.monotonic()>state.get("expires",0):
                await q.message.reply_text("Confirmación vencida.")
                return
            context.user_data.pop("rs_premium",None)
            p=db.product(state["product_id"])
            if not p or not p["active"] or p["duration_days"]!=state["days"] or not 1<=int(p["duration_days"])<=365:
                await q.message.reply_text("El producto cambió. Selecciónalo de nuevo.")
                return
            db.set_private_setting("rs_premium_product:"+str(state["days"]),str(p["id"]))
            await q.message.reply_text("✅ Tarifa vinculada.")
            await rs_pricing_menu(update,context)
        return
    if action=="orders" or action.startswith("recover:"):
        if rs_premium_global(update,context):
            await q.answer("Usa la vista Mini Admin 2",show_alert=True)
            return
        await q.answer()
        uid=update.effective_user.id
        with db.transaction() as con:
            rs_order_table(con)
            if action=="orders":
                orders=con.execute("SELECT * FROM rs_premium_orders WHERE user_id=? ORDER BY created_at DESC,ref DESC LIMIT 10",(uid,)).fetchall()
            else:
                orders=con.execute("SELECT * FROM rs_premium_orders WHERE user_id=? AND ref=?",(uid,action[8:])).fetchall()
        if not orders:
            await q.message.reply_text("Sin compras registradas.")
        elif action=="orders":
            rows=[[InlineKeyboardButton(("✅ " if r["status"]=="completed" else "⏳ ")+json.loads(r["payload"])["label"][:25]+" · "+money(r["price_cents"]),callback_data="rsp:recover:"+r["ref"])] for r in orders]
            await q.message.reply_text("📦 <b>HISTORIAL PREMIUM</b>\nSelecciona una compra para recuperar su licencia sin otro cargo.",parse_mode=ParseMode.HTML,reply_markup=InlineKeyboardMarkup(rows),protect_content=True)
        else:
            try:
                probe=await asyncio.to_thread(rs_premium_request,"/list",{"delegated_owner":str(uid),"search":"","offset":0})
                if probe.get("billing_version")!=1 or probe.get("delegated_owner")!=str(uid) or not rs_premium_allowed(update,context):
                    raise RSPremiumError("API pendiente.")
            except Exception:
                await q.message.reply_text("⚠️ API no disponible. No se realizó ningún cargo adicional.")
                return
            await rs_paid_delivery(q.message,dict(orders[0]))
        return
    if action.startswith("qty:"):
        state=context.user_data.get("rs_premium",{})
        if state.get("action")!="create" or state.get("step")!="quantity" or time.monotonic()>state.get("expires",0):
            await q.answer("Abre Crear keys de nuevo.",show_alert=True)
            return
        try: qty=int(action.split(":",1)[1])
        except ValueError: qty=0
        if not 1<=qty<=10:
            await q.answer("Cantidad inválida.",show_alert=True)
            return
        await q.answer()
        await rs_create_name(q.message,state,qty)
        return
    if action.startswith("dev:"):
        await q.answer("Cada key es para un dispositivo. Inicia una nueva emisión.",show_alert=True)
        return
    if action.startswith(("days:","day:")) or action=="customday":
        state=context.user_data.get("rs_premium",{})
        expected="days"
        if state.get("action")!="create" or state.get("step")!=expected or time.monotonic()>state.get("expires",0):
            await q.answer("Abre Emitir licencia de nuevo.",show_alert=True)
            return
        if action=="customday":
            state.update(step="customday",expires=time.monotonic()+600)
            await q.answer()
            await q.message.reply_text("Escribe solo la cantidad de días (1–365).",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Cancelar",callback_data="rsp:cancel")]]))
            return
        try: n=int(action.split(":",1)[1])
        except ValueError:
            await q.answer("Opción inválida",show_alert=True)
            return
        if action.startswith("days:"):
            if not 0<=n<=13:
                await q.answer("Página inválida",show_alert=True)
                return
            await q.answer()
            try:
                await q.edit_message_reply_markup(reply_markup=rs_duration_keyboard(n,None if rs_premium_global(update,context) else update.effective_user.id))
            except BadRequest:
                pass
        elif action.startswith("day:"):
            if not 1<=n<=365:
                await q.answer("Duración inválida",show_alert=True)
                return
            if not rs_premium_global(update,context) and not rs_price(update.effective_user.id,n):
                await q.answer("Sin tarifa asignada para esta duración.",show_alert=True)
                return
            await q.answer()
            await rs_create_quantity(q.message,state,n)
        return
    if action.startswith("ok:"):
        state=context.user_data.get("rs_premium",{})
        if state.get("nonce")!=action[3:] or time.monotonic()>state.get("expires",0):
            await q.answer("Confirmación vencida o utilizada.",show_alert=True)
            return
        context.user_data.pop("rs_premium",None)
        await q.answer("Procesando")
        try:
            await q.edit_message_reply_markup(reply_markup=None)
        except BadRequest:
            pass
        await rs_premium_scoped_call(update,context,state["action"],state["payload"])
        return
    await q.answer()
    context.user_data.pop("rs_premium",None)
    if action=="home":
        context.user_data.pop("rs_mini2_preview",None)
        await send_home(update,context)
    elif action=="cancel":
        await q.message.reply_text("Operación cancelada.")
    elif action=="status":
        await rs_premium_scoped_call(update,context,"status",{"search":"","offset":0})
    elif action=="create":
        await rs_create_days(update,context)
    elif action in ("extend","shorten"):
        if not rs_premium_global(update,context):
            await q.message.reply_text("🔒 Solo el propietario puede modificar días.")
            return
        context.user_data["rs_premium"]={"action":action,"step":"target","expires":time.monotonic()+600}
        await q.message.reply_text("💎 RS PREMIUM · MODIFICAR VIGENCIA\n━━━━━━━━━━━━━━━━━━\nEnvía la key completa o su ID, o selecciónala en Mis keys.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📋 Mis keys",callback_data="rsp:ownerlist",style="primary")],[InlineKeyboardButton("Cancelar",callback_data="rsp:cancel",style="danger")]]),protect_content=True)
    elif action in RS_PREMIUM_ACTIONS:
        context.user_data["rs_premium"]={"action":action,"expires":time.monotonic()+180}
        prompt={"create":"Selecciona la vigencia y escribe el nombre de la key.",
                "extend":"Escribe DÍAS KEY_O_ID. Ejemplo: 30 RSR-...",
                "list":"Busca por nombre, ID o key completa. Envía * para ver tus últimas licencias."}.get(action,"Envía la key completa o el ID de la licencia.")
        if action in ("list","info","reset","block","unblock","extend") and not rs_premium_global(update,context):
            prompt+="\nSolo licencias propias. Puedes consultar tus keys enviando * en Consultar keys."
        await q.message.reply_text(prompt,reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Cancelar",callback_data="rsp:cancel")]]),protect_content=True)

async def rs_premium_input(update,context,text):
    state=context.user_data.get("rs_premium")
    if not state:
        return False
    if not rs_premium_allowed(update,context):
        context.user_data.pop("rs_premium",None)
        return False
    if time.monotonic()>state.get("expires",0):
        context.user_data.pop("rs_premium",None)
        await update.effective_message.reply_text("Solicitud vencida. Abre API RS Premium otra vez.")
        return True
    if state.get("nonce"):
        await update.effective_message.reply_text("Confirma o cancela usando el botón anterior.")
        return True
    action=state["action"]
    if action=="owner_search":
        if not rs_premium_global(update,context):
            context.user_data.pop("rs_premium",None)
            return True
        search=text.strip()
        # Full keys are stored as hashes: resolve them through the authenticated
        # exact-key lookup, never by label search or in the displayed filter.
        key=re.sub(r"\s+","",search).upper()
        if re.fullmatch(r"RSR-(?:[A-F0-9]{6}-){4}[A-F0-9]{6}",key):
            await rs_owner_pick(update,context,key)
            return True
        if len(search)>120:
            await update.effective_message.reply_text("Búsqueda demasiado larga.")
            return True
        await rs_owner_licenses(update,context,0,"" if search=="*" else search)
        return True
    if action in ("extend","shorten"):
        if not rs_premium_global(update,context):
            context.user_data.pop("rs_premium",None)
            await update.effective_message.reply_text("🔒 Solo el propietario puede modificar días.")
            return True
        if state.get("step")=="target":
            await rs_owner_pick(update,context,text.strip(),action)
            return True
        if state.get("step")=="extra_days":
            try:
                days=int(text.strip())
                if not 1<=days<=365: raise ValueError()
            except ValueError:
                await update.effective_message.reply_text("Escribe un número entero de 1 a 365.")
                return True
            now=int(datetime.now(timezone.utc).timestamp())
            old=state["expiry"]
            new=max(now,old)+days*86400 if action=="extend" else min(old,max(now,old-days*86400))
            expiry=datetime.fromtimestamp(new,timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
            old_expiry=datetime.fromtimestamp(old,timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
            nonce=secrets.token_hex(8)
            target=state["target"]
            verb="Agregar" if action=="extend" else "Quitar"
            sign="+" if action=="extend" else "-"
            warning="\n⚠️ La licencia quedará vencida." if new<=now else ""
            context.user_data["rs_premium"]={"action":action,"payload":{"target":target,"days":days},"nonce":nonce,"expires":time.monotonic()+120}
            await update.effective_message.reply_text("💎 RS PREMIUM · CONFIRMAR VIGENCIA\n━━━━━━━━━━━━━━━━━━\nID: "+target+"\nCambio: "+sign+str(days)+" días\nVencimiento actual: "+old_expiry+"\nNuevo vencimiento estimado: "+expiry+warning+"\nSe conserva la misma key y dispositivo. Sin cargo Owner.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Confirmar · "+verb+" "+str(days)+"d",callback_data="rsp:ok:"+nonce,style="success" if action=="extend" else "danger"),InlineKeyboardButton("Cancelar",callback_data="rsp:cancel")]]),protect_content=True)
            return True
        context.user_data.pop("rs_premium",None)
        return True
    if action=="client_price":
        if not rs_premium_is_owner(update,context) or not rs_client_price_target(state["target"]):
            context.user_data.pop("rs_premium",None)
            return True
        if not state["days"]:
            try:
                days=int(text.strip())
                if not 1<=days<=365: raise ValueError()
            except ValueError:
                await update.effective_message.reply_text("Duración inválida (1–365).")
                return True
            state.update(days=str(days),expires=time.monotonic()+300)
            await update.effective_message.reply_text("Escribe el precio total en USD para "+str(days)+" días.")
            return True
        try:
            amount=Decimal(text.strip().replace("$",""))
            cents=amount*100
            cap=100000 if state["days"]=="daily" else 100000000
            if not amount.is_finite() or cents!=cents.to_integral_value() or not 0<=cents<=cap: raise ValueError()
            cents=int(cents)
        except (InvalidOperation,ValueError,OverflowError):
            await update.effective_message.reply_text("Importe inválido. Escribe un precio con hasta dos decimales.")
            return True
        nonce=secrets.token_hex(8)
        state.update(nonce=nonce,cents=cents,expires=time.monotonic()+120)
        description="por día" if state["days"]=="daily" else "por "+state["days"]+" días"
        await update.effective_message.reply_text("Confirmar tarifa individual: "+(money(cents)+" "+description if cents else "retirar tarifa personalizada")+" para ID "+str(state["target"])+"?",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Guardar precio",callback_data="rsp:clientok:"+nonce),InlineKeyboardButton("Cancelar",callback_data="rsp:cancel")]]))
        return True
    if action=="pricing_rate":
        if not rs_premium_is_owner(update,context):
            context.user_data.pop("rs_premium",None)
            return True
        try:
            amount=Decimal(text.strip().replace("$",""))
            cents=amount*100
            if not amount.is_finite() or cents!=cents.to_integral_value() or not 0<=cents<=100000: raise ValueError()
            cents=int(cents)
        except (InvalidOperation,ValueError,OverflowError):
            await update.effective_message.reply_text("Importe inválido. Escribe un precio con hasta dos decimales.")
            return True
        nonce=secrets.token_hex(8)
        state.update(nonce=nonce,cents=cents,expires=time.monotonic()+120)
        await update.effective_message.reply_text("Confirmar tarifa diaria de "+money(cents)+"? Se aplicará a todos los clientes y duraciones sin producto vinculado. Ejemplo: 31 días = "+money(cents*31)+". Con 0 se desactiva.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Confirmar tarifa",callback_data="rsp:rateok:"+nonce),InlineKeyboardButton("Cancelar",callback_data="rsp:cancel")]]))
        return True
    try:
        if action=="create":
            step=state.get("step")
            if step=="customday":
                days=int(text.strip())
                if not 1<=days<=365: raise ValueError()
                if not rs_premium_global(update,context) and not rs_price(update.effective_user.id,days):
                    await update.effective_message.reply_text("Duración sin tarifa asignada. Elige otra.")
                    return True
                await rs_create_quantity(update.effective_message,state,days)
                return True
            if step=="days":
                await update.effective_message.reply_text("Selecciona una duración con los botones, o pulsa Duración personalizada.")
                return True
            if step=="devices":
                await rs_create_quantity(update.effective_message,state,state["days"])
                return True
            if step=="quantity":
                await update.effective_message.reply_text("Selecciona la cantidad de keys con los botones.")
                return True
            if step!="name":
                context.user_data.pop("rs_premium",None)
                await update.effective_message.reply_text("Abre Emitir licencia de nuevo para usar el selector actualizado.")
                return True
            days,devices,label=state["days"],1,text.strip()
            if not 1<=days<=365 or not 1<=len(label)<=120: raise ValueError()
            qty=state.get("quantity",1)
            if not 1<=qty<=10: raise ValueError()
            payload={"duration_days":days,"max_devices":devices,"label":label,"quantity":qty}
            if not rs_premium_global(update,context):
                price=rs_price(update.effective_user.id,days)
                if not price:
                    await update.effective_message.reply_text("⚠️ Esta duración no tiene tarifa asignada. Contacta al administrador o elige otra.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Cambiar duración",callback_data="rsp:create")]]))
                    return True
                payload.update(product_id=price["id"],quoted_price=price["price"],request_id=secrets.token_hex(16))
            expiry=(datetime.now(timezone.utc)+timedelta(days=days)).strftime("%d/%m/%Y %H:%M UTC")
            target="Nombre: "+label+"\nCantidad: "+str(qty)+" keys\nVigencia por key: "+str(days)+" días\nDispositivos por key: 1\nInicio: al confirmar la emisión\nVencimiento estimado: "+expiry
            if "quoted_price" not in payload:
                target+="\nModo Owner: emisión gratuita, sin cargo al saldo. Para probar compras usa /miniadmin2test."
            if "quoted_price" in payload:
                balance=db.user(update.effective_user.id)["balance_cents"]
                total=payload["quoted_price"]*qty
                target+="\n━━━━━━━━━━━━━━━━━━\nPrecio unitario: "+money(payload["quoted_price"])+"\nTotal: "+money(total)+"\nSaldo disponible: "+money(balance)+"\n"+("Saldo restante: "+money(balance-total) if balance>=total else "Saldo insuficiente")
        elif action=="list":
            query=text.strip()
            if re.fullmatch(r"RSR-(?:[A-Fa-f0-9]{6}-){4}[A-Fa-f0-9]{6}",query):
                action="info"
                payload={"target":query}
            else:
                if len(query)>120: raise ValueError()
                payload={"search":"" if query=="*" else query,"offset":0}
        else:
            if action=="extend":
                days,key=text.split(maxsplit=1)
                days=int(days)
                if not 1<=days<=365: raise ValueError()
                payload={"target":key.strip(),"days":days}
            else:
                payload={"target":text.strip()}
            if not re.fullmatch(r"[A-Za-z0-9_-]{4,128}",payload["target"]):
                raise ValueError()
            target="Licencia terminada en "+payload["target"][-4:]
            if action=="extend": target+=" · "+str(payload["days"])+" días"
    except (ValueError,TypeError):
        await update.effective_message.reply_text("Formato inválido. Comprueba los datos o cancela.")
        return True
    if action in ("list","info"):
        context.user_data.pop("rs_premium",None)
        await rs_premium_scoped_call(update,context,action,payload)
        return True
    nonce=secrets.token_hex(8)
    context.user_data["rs_premium"]={"action":action,"payload":payload,"nonce":nonce,"expires":time.monotonic()+120}
    await update.effective_message.reply_text("Confirmar: "+RS_PREMIUM_ACTIONS[action]+"\n"+target,reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Confirmar compra" if "quoted_price" in payload else ("Confirmar sin cargo (Owner)" if action=="create" else "✅ Confirmar"),callback_data="rsp:ok:"+nonce,style="success"),InlineKeyboardButton("Cancelar",callback_data="rsp:cancel",style="danger")]]),protect_content=True)
    return True


async def handle_text_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = current_user(update)
    text = canonical_menu_text((update.effective_message.text or "").strip())
    admin_panel = panel(context) == "admin"
    if getattr(update, "edited_message", None) and admin_panel and is_admin(update.effective_user.id):
        source = f"{update.effective_chat.id}:{update.effective_message.message_id}"
        field = next((field for field in ("title", "footer", "template")
                      if db.private_setting(f"key_receipt_source:{field}") == source), None)
        if field:
            context.user_data["flow"] = {"name": "key_receipt_edit", "field": field}
            await handle_flow(update, context)
        return
    if not admin_panel and user["role"] == "reseller":
        product_texts = ("🛒 Comprar keys", "🛒 Buy keys", "🔑 Mis keys", "🔑 My keys",
                         "🔍 Consultar key", "🔍 Check key", "🧾 Historial", "🧾 History")
        certificate_texts = ("👋 Welcome!", "Welcome!", "🍎 Certificado iOS", "🍎 iOS Certificate",
                             "🔑 Use Key", "Use Key", "💠 Tu certificado", "💠 My certificate",
                             "🔍 Check UDID", "Check UDID")
        if (text in product_texts and not scope_allows(user, "products") or
                text in certificate_texts and not scope_allows(user, "certificates")):
            await update.effective_message.reply_text("🔒 Esta opción no está incluida en tu catálogo.")
            return
    if admin_panel and not can_control_keys(update.effective_user.id):
        await update.effective_message.reply_text("⛔ Este bot es privado.")
        return
    if text in ("💎 API RS Premium", "💎 RS Premium API", "API RS Premium", "RS Premium API", developer_text("💎 API RS Premium"), developer_text("💎 RS Premium API"), developer_text("API RS Premium"), developer_text("RS Premium API")):
        await rs_premium_menu(update,context)
        return
    if text in {b.text for m in (ADMIN_MENU, ADMIN_MENU_EN, USER_MENU, USER_MENU_EN) for r in m.keyboard for b in r}:
        context.user_data.pop("rs_premium",None)
    elif update.effective_message.text and await rs_premium_input(update,context,update.effective_message.text.strip()):
        return
    if text == "🌐 Idioma / Language":
        await choose_language(update)
        return
    if text in ("📨 Solicitar acceso", "📨 Request access"):
        if admin_panel:
            await send_home(update, context)
            return
        await access_request(update, context)
        return
    if not admin_panel and text in ("🔐 Iniciar sesión", "🔐 Sign in"):
        context.user_data["flow"] = {"name": "partner_login"}
        await update.effective_message.reply_text("👤 Escribe el usuario que te dio el Admin:")
        return
    # Certificate menu buttons must be processed before handle_flow. Otherwise
    # an active UDID/key prompt consumes them as input and the menu seems broken.
    if not admin_panel and user["role"] in ("reseller", "admin"):
        if text in ("👋 Welcome!", "Welcome!"):
            await show_certificate_welcome(update, context, language_of(user))
            return
        if text in ("🍎 Certificado iOS", "🍎 iOS Certificate", "Certificado iOS", "iOS Certificate"):
            context.user_data.pop("flow", None)
            context.user_data.pop("certificate_pending", None)
            await show_certificate_offer(update)
            return
        if text in ("💠 Tu certificado", "💠 My certificate", "Tu certificado", "My certificate"):
            if not scope_allows(user, "certificates"):
                await update.effective_message.reply_text("🔒 Tu catálogo no incluye certificados.")
                return
            context.user_data.pop("flow", None)
            rows = db.certificate_orders_for_user(update.effective_user.id, limit=10)
            if not rows:
                await update.effective_message.reply_text("💠 Todavía no tienes certificados registrados.")
                return
            for row in rows:
                row = db.renew_certificate_link(row["id"], update.effective_user.id,
                    settings.certificate_link_ttl_hours) or row
                await update.effective_message.reply_text(certificate_status_text(row),
                    reply_markup=certificate_file_buttons(row), parse_mode=ParseMode.HTML, protect_content=True)
            return
        if text in ("🔑 Use Key", "Use Key"):
            context.user_data.pop("certificate_pending", None)
            await begin_certificate_key(update, context)
            return
        if text in ("🔍 Check UDID", "Check UDID"):
            context.user_data.pop("certificate_pending", None)
            await begin_udid_lookup(update, context)
            return
        if text == "⚙️ Settings":
            context.user_data.pop("flow", None)
            keys = InlineKeyboardMarkup([[
                InlineKeyboardButton("🌐 Idioma", callback_data="certsettings:language"),
                InlineKeyboardButton("👤 Mi cuenta", callback_data="certsettings:account"),
            ]])
            await update.effective_message.reply_text(
                "⚙️ <b>Settings</b>", reply_markup=keys, parse_mode=ParseMode.HTML
            )
            return
    if text in {b.text for m in (ADMIN_MENU, ADMIN_MENU_EN) for r in m.keyboard for b in r}:
        context.user_data.pop("records_searching", None)
    if await admin_records.menu(update, context, text):
        return
    if await external_keys.handle_text(update, context):
        return
    if await handle_flow(update, context):
        return
    if user["role"] not in ("reseller", "admin"):
        await send_home(update, context)
        return

    if not admin_panel and text in ("🛒 Comprar keys", "🛒 Buy keys"):
        await show_buy(update)
    elif not admin_panel and text in ("💳 Recargar saldo", "💳 Add balance"):
        await begin_topup(update, context)
    elif not admin_panel and text in ("🔑 Mis keys", "🔑 My keys"):
        await show_my_keys(update)
    elif not admin_panel and text in ("🔍 Consultar key", "🔍 Check key"):
        await begin_key_lookup(update, context)
    elif not admin_panel and text in ("👤 Mi cuenta", "👤 My account"):
        await show_account(update)
    elif not admin_panel and text in ("🧾 Historial", "🧾 History"):
        await show_history(update)
    elif not admin_panel and text in ("🆘 Soporte", "🆘 Support"):
        label = "Support" if language_of(user) == "en" else "Soporte"
        await update.effective_message.reply_text(f"🆘 {label}: {settings.support_username}")
    elif admin_panel and can_control_keys(user["telegram_id"]) and text in ("🛡️ Control keys", "🛡️ Key control"):
        await begin_zentry_control(update, context)
    elif admin_panel and user["role"] == "admin" and text in ("📦 Productos", "📦 Products"):
        await show_products_admin(update)
    elif admin_panel and user["role"] == "admin" and text in ("🔑 Añadir keys", "🔑 Add keys"):
        await begin_add_keys(update)
    elif admin_panel and user["role"] == "admin" and text in ("📎 Archivos", "📎 Files"):
        await begin_product_file(update)
    elif admin_panel and user["role"] == "admin" and text in ("🎨 Multimedia", "🎨 Media"):
        await update.effective_message.reply_text(
            "🎨 <b>Fotos del catálogo</b>\nElige dónde quieres cambiar la foto:",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("📦 Foto de producto", callback_data="media:products")],
                [InlineKeyboardButton("🍎 Portada del certificado", callback_data="certcover:upload")],
                [InlineKeyboardButton("🖼️ Logos · GBox / ESign / archivos", callback_data="certlogos:menu")],
                [InlineKeyboardButton("🎭 Editar emojis de todos los menús", callback_data="certemoji:menu")],
                [InlineKeyboardButton("💎 Mensaje de entrega de keys", callback_data="keyreceipt:menu")],
                [InlineKeyboardButton("ID de emoji Premium", callback_data="certemoji:get")],
                [InlineKeyboardButton("📱 IPA para instalar · GBox / ESign", callback_data="certipa:menu")],
            ]),
        )
    elif admin_panel and user["role"] == "admin" and text in ("⚡ API Zentry", "⚡ Zentry API"):
        await begin_zentry_generate(update)
    elif admin_panel and user["role"] == "admin" and text in ("➕ Crear socio", "➕ Create partner"):
        context.user_data["flow"] = {"name": "partner_create_login"}
        await update.effective_message.reply_text("👤 Escribe el usuario para el socio:")
    elif admin_panel and user["role"] == "admin" and text in ("📢 Anuncio global", "📢 Global announcement", "📢 Anuncios", "📢 Announcements"):
        await update.effective_message.reply_text(
            announcement_panel(),
            parse_mode=ParseMode.HTML,
            reply_markup=announcement_buttons(),
        )
    elif admin_panel and user["role"] == "admin" and text in ("👥 Revendedores", "👥 Resellers"):
        await show_resellers(update)
    elif admin_panel and user["role"] == "admin" and text in ("💳 Recargas", "💳 Top-ups"):
        await show_topups(update)
    elif admin_panel and user["role"] == "admin" and text in ("📊 Estadísticas", "📊 Statistics"):
        await show_stats(update)
    elif admin_panel and user["role"] == "admin" and text == "👤 Vista revendedor":
        await update.effective_message.reply_text("La vista del revendedor está en el bot de ventas.")
    else:
        await send_home(update, context)


async def handle_flow(update: Update, context: ContextTypes.DEFAULT_TYPE, text_override: str | None = None) -> bool:
    flow = context.user_data.get("flow")
    if not flow:
        return False
    message = update.effective_message
    text = text_override if text_override is not None else (message.text or "").strip()

    if flow["name"] == "certificate_key":
        row = db.certificate_key(message.from_user.id, text)
        if not row or row["status"] != "available":
            await message.reply_text("❌ Key inválida, usada o perteneciente a otra cuenta.")
            return True
        flow["name"], flow["certificate_key"] = "certificate_device", row["key_code"]
        await ask_certificate_device(message)
        return True

    if flow["name"] == "certificate_udid":
        if not valid_udid(text):
            await message.reply_text("❌ UDID inválido. Debe contener únicamente letras A-F, números y guiones.")
            return True
        flow["udid"] = text.upper()
        if flow.get("device"):
            flow["name"] = "certificate_password"
            await message.reply_text("🔐 <b>03 / Contraseña P12</b>\nElige una contraseña para tu certificado:", parse_mode=ParseMode.HTML)
            return True
        flow["name"] = "certificate_device"
        keys = InlineKeyboardMarkup([[
            InlineKeyboardButton("📱 iPhone", callback_data="certdevice:iphone"),
            InlineKeyboardButton("▣ iPad", callback_data="certdevice:ipad"),
        ]])
        await message.reply_text("Selecciona el tipo de dispositivo:", reply_markup=keys)
        return True

    if flow["name"] == "certificate_device":
        await message.reply_text("Usa los botones para seleccionar iPhone o iPad.")
        return True

    if flow["name"] == "certificate_password":
        if not 1 <= len(text) <= 64:
            await message.reply_text("❌ La contraseña debe tener entre 1 y 64 caracteres.")
            return True
        flow["p12_password"] = text
        flow["name"] = "certificate_name"
        await message.reply_text("✏️ Escribe el nombre que deseas para el archivo del certificado:")
        return True

    if flow["name"] == "certificate_name":
        display_name = safe_certificate_name(text)
        if not display_name:
            await message.reply_text("❌ Escribe un nombre válido usando letras, números, espacios, guion o guion bajo.")
            return True
        flow["display_name"] = display_name
        context.user_data["certificate_pending"] = dict(flow)
        context.user_data.pop("flow", None)
        keys = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Crear certificado", callback_data="cert:create"),
            InlineKeyboardButton("❌ Cancelar", callback_data="cancel"),
        ]])
        await message.reply_text(
            "🍎 <b>Confirma los datos</b>\n"
            f"UDID: <code>{html.escape(flow['udid'])}</code>\n"
            f"Dispositivo: <b>{html.escape(flow['device'])}</b>\n"
            f"Nombre: <b>{html.escape(display_name)}</b>\n"
            f"Contraseña P12: <code>{html.escape(flow['p12_password'])}</code>",
            reply_markup=keys,
            parse_mode=ParseMode.HTML,
        )
        return True

    if flow["name"] == "certificate_lookup_udid":
        if not valid_udid(text):
            await message.reply_text("❌ UDID inválido.")
            return True
        rows = db.certificate_orders_for_user(update.effective_user.id, text.upper())
        context.user_data.pop("flow", None)
        if not rows:
            await reply_certificate_menu(message, "🔍 No encontré certificados tuyos para ese UDID.",
                                         language_of(current_user(update)))
            return True
        for index, row in enumerate(rows[:5]):
            row = db.renew_certificate_link(row["id"], update.effective_user.id, settings.certificate_link_ttl_hours)
            if row["provider_order_code"] and row["status"] not in ("failed", "cancelled"):
                await refresh_certificate_order(context.bot, row)
                row = db.certificate_order(row["id"], update.effective_user.id)
            buttons = certificate_file_buttons(row)
            cover = (db.certificate_offer_photo() or randy_cover()) if index == 0 and row["status"] != "completed" else None
            if cover:
                picture = io.BytesIO(cover)
                picture.name = "randy-certificate.jpg"
                await message.reply_photo(picture, caption=certificate_status_text(row),
                                          reply_markup=buttons, parse_mode=ParseMode.HTML)
            elif row["status"] == "completed" and callable(globals().get("send_certificate_status")):
                await send_certificate_status(context.bot, row, reply_markup=buttons)
            else:
                await message.reply_text(certificate_status_text(row), reply_markup=buttons, parse_mode=ParseMode.HTML)
        return True

    if flow["name"] == "partner_login":
        flow["name"], flow["login"] = "partner_password", text
        await message.reply_text("🔑 Escribe tu contraseña:")
        return True

    if flow["name"] == "lookup_own_key":
        language = language_of(current_user(update))
        if len(text) < 4 or len(text) > 200:
            await message.reply_text("❌ Invalid key." if language == "en" else "❌ La key no parece válida.")
            return True
        row = db.user_key(message.from_user.id, text)
        context.user_data.pop("flow", None)
        linked = db.external_key_by_value(text, message.from_user.id)
        if linked:
            await external_keys.send_status(message, linked, language)
            return True
        if row:
            await send_key_status(message, row, language)
            return True
        if zentry.configured:
            try:
                result = await asyncio.to_thread(zentry.license_info, text)
                data_result = result.get("data", result)
                pretty = json.dumps(data_result, ensure_ascii=False, indent=2, default=str)[:3000]
                title = "🔎 <b>License status</b>" if language == "en" else "🔎 <b>Estado de la licencia</b>"
                await message.reply_text(f"{title}\n<pre>{html.escape(pretty)}</pre>", parse_mode=ParseMode.HTML)
            except ZentryError:
                await message.reply_text("❌ Key not found in your history." if language == "en" else "❌ La key no aparece en tu historial.")
        else:
            await message.reply_text("❌ Key not found in your history." if language == "en" else "❌ La key no aparece en tu historial.")
        return True

    if flow["name"] == "zentry_generate_quantity":
        try:
            quantity = int(text)
            if quantity < 1 or quantity > 100:
                raise ValueError
        except ValueError:
            await message.reply_text("❌ Escribe una cantidad entre 1 y 100.")
            return True
        product = db.product(flow["product_id"])
        if not product:
            context.user_data.pop("flow", None)
            await message.reply_text("❌ Producto no encontrado.", reply_markup=style_menu(ADMIN_MENU, "admin"))
            return True
        context.user_data.pop("flow", None)
        keys = InlineKeyboardMarkup([[
            InlineKeyboardButton(
                f"✅ Generar {quantity} keys", callback_data=f"zentryconfirm:{product['id']}:{quantity}"
            ),
            InlineKeyboardButton("❌ Cancelar", callback_data="cancel"),
        ]])
        await message.reply_text(
            "⚡ <b>Confirmar generación</b>\n"
            f"Producto: <b>{html.escape(product['name'])}</b>\n"
            f"Cantidad: <b>{quantity}</b>\nDuración: <b>{product['duration_days']} días</b>",
            reply_markup=keys,
            parse_mode=ParseMode.HTML,
        )
        return True

    if flow["name"] == "zentry_control_key":
        if len(text) < 4 or len(text) > 200:
            await message.reply_text("❌ La key no parece válida. Inténtalo otra vez.")
            return True
        context.user_data.pop("flow", None)
        context.user_data["zentry_control_key"] = text
        actions = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔎 Consultar", callback_data="zentryctl:info")],
            [InlineKeyboardButton("♻️ Reset HWID", callback_data="zentryctl:reset")],
            [InlineKeyboardButton("🚫 Bloquear", callback_data="zentryctl:ban"),
             InlineKeyboardButton("✅ Desbloquear", callback_data="zentryctl:unban")],
        ])
        await message.reply_text(
            f"🛡️ <b>Control de licencia</b>\nKey: <code>{html.escape(text)}</code>",
            reply_markup=actions,
            parse_mode=ParseMode.HTML,
        )
        return True
    if flow["name"] == "partner_password":
        ok = db.activate_partner(flow["login"], text, message.from_user.id)
        context.user_data.pop("flow", None)
        if not ok:
            await message.reply_text("❌ Usuario o contraseña incorrectos, o la cuenta ya fue vinculada.", reply_markup=style_menu(PENDING_MENU, "access"))
        else:
            linked = db.user(message.from_user.id)
            if linked["role"] == "admin":
                await message.reply_text(
                    "✅ Cuenta vinculada con rol <b>Administrador</b>.\nYa puedes abrir el bot privado de administración.",
                    parse_mode=ParseMode.HTML,
                    reply_markup=user_menu(language_of(linked), access_scope(linked)),
                )
            else:
                await message.reply_text("✅ Cuenta vinculada. Ya eres socio comprador.", reply_markup=user_menu(language_of(linked), access_scope(linked)))
        return True
    if flow["name"] == "partner_create_login":
        flow["name"], flow["login"] = "partner_create_password", text
        await message.reply_text("🔑 Escribe una contraseña de mínimo 6 caracteres:")
        return True
    if flow["name"] == "partner_create_password":
        if len(text) < 6:
            await message.reply_text("❌ La contraseña debe tener mínimo 6 caracteres.")
            return True
        flow["name"], flow["password"] = "partner_create_role", text
        keys = InlineKeyboardMarkup([
            [InlineKeyboardButton("🛡️ Administrador", callback_data="newrole:admin")],
            [InlineKeyboardButton("💎 Socio VIP", callback_data="newrole:vip"),
             InlineKeyboardButton("👤 Socio Regular", callback_data="newrole:regular")],
        ])
        await message.reply_text("👤 <b>Elige el rol de la nueva cuenta:</b>", reply_markup=keys, parse_mode=ParseMode.HTML)
        return True
    if flow["name"] == "partner_create_balance":
        try:
            initial_balance = 0 if text in ("0", "0.00", "$0") else parse_amount(text)
            db.create_partner(
                flow["login"], flow["password"], initial_balance,
                flow["target_role"], flow.get("target_tier", "regular"),
            )
        except (ValueError, sqlite3.IntegrityError) as exc:
            await message.reply_text(f"❌ {exc}")
            return True
        login = flow["login"]
        password = flow["password"]
        context.user_data.pop("flow", None)
        await message.reply_text(
            "✅ <b>Socio creado</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"Usuario: <code>{html.escape(login)}</code>\n"
            f"Contraseña: <code>{html.escape(password)}</code>\n"
            f"Rango: <b>{'Administrador' if flow['target_role'] == 'admin' else ('Socio VIP' if flow.get('target_tier') == 'vip' else 'Socio Regular')}</b>\n"
            f"Saldo al vincularse: <b>{money(initial_balance)}</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=style_menu(ADMIN_MENU, "admin"),
        )
        return True
    if flow["name"] == "broadcast":
        sent = failed = 0
        payload = None
        kind = "text"
        caption = message.caption or ""
        filename = None
        if message.photo:
            kind = "photo"
            tg_file = await context.bot.get_file(message.photo[-1].file_id)
            payload = bytes(await tg_file.download_as_bytearray())
        elif message.animation:
            kind = "animation"
            filename = message.animation.file_name or "anuncio.gif"
            tg_file = await context.bot.get_file(message.animation.file_id)
            payload = bytes(await tg_file.download_as_bytearray())
        elif message.video:
            kind = "video"
            filename = message.video.file_name or "anuncio.mp4"
            tg_file = await context.bot.get_file(message.video.file_id)
            payload = bytes(await tg_file.download_as_bytearray())
        elif message.sticker:
            kind = "sticker"
            filename = "anuncio.tgs" if message.sticker.is_animated else ("anuncio.webm" if message.sticker.is_video else "anuncio.webp")
            tg_file = await context.bot.get_file(message.sticker.file_id)
            payload = bytes(await tg_file.download_as_bytearray())
        elif message.document:
            kind = "document"
            filename = message.document.file_name or "anuncio"
            tg_file = await context.bot.get_file(message.document.file_id)
            payload = bytes(await tg_file.download_as_bytearray())
        elif not text:
            await message.reply_text("❌ Envía texto, una foto o un documento.")
            return True
        caption = branded_announcement(caption, caption=True) if caption else caption
        announcement_text = branded_announcement(text)
        for target in db.reseller_ids(include_certificates=False):
            try:
                if kind == "photo":
                    await reseller_bot(context).send_photo(target, io.BytesIO(payload), caption=caption)
                elif kind == "animation":
                    stream = io.BytesIO(payload)
                    stream.name = filename
                    await reseller_bot(context).send_animation(target, stream, caption=caption)
                elif kind == "video":
                    stream = io.BytesIO(payload)
                    stream.name = filename
                    await reseller_bot(context).send_video(target, stream, caption=caption)
                elif kind == "sticker":
                    stream = io.BytesIO(payload)
                    stream.name = filename
                    await reseller_bot(context).send_sticker(target, stream)
                elif kind == "document":
                    stream = io.BytesIO(payload)
                    stream.name = filename
                    await reseller_bot(context).send_document(target, stream, caption=caption)
                else:
                    await reseller_bot(context).send_message(target, announcement_text)
                sent += 1
            except Exception:
                failed += 1
        context.user_data.pop("flow", None)
        await message.reply_text(
            f"📢 <b>Reporte del anuncio</b>\n✅ Entregados: {sent}\n❌ No entregados: {failed}",
            parse_mode=ParseMode.HTML,
            reply_markup=style_menu(ADMIN_MENU, "admin"),
        )
        return True
    if flow["name"] == "product_file":
        if not message.document:
            await message.reply_text("❌ Envía el archivo como documento.")
            return True
        if message.document.file_size and message.document.file_size > 20 * 1024 * 1024:
            await message.reply_text("❌ El archivo no puede superar 20 MB.")
            return True
        tg_file = await context.bot.get_file(message.document.file_id)
        file_data = bytes(await tg_file.download_as_bytearray())
        db.set_product_file(
            flow["product_id"], message.document.file_id,
            message.document.file_name or "producto", file_data,
        )
        context.user_data.pop("flow", None)
        await message.reply_text("✅ Archivo vinculado al producto.", reply_markup=style_menu(ADMIN_MENU, "admin"))
        return True

    if flow["name"] == "product_photo":
        if not message.photo and not (message.document and message.document.mime_type in ("image/jpeg", "image/png")):
            await message.reply_text("❌ Envía una foto o un archivo JPG/PNG.")
            return True
        photo_info = message.photo[-1] if message.photo else message.document
        if photo_info.file_size and photo_info.file_size > 10 * 1024 * 1024:
            await message.reply_text("❌ La imagen no puede superar 10 MB.")
            return True
        tg_file = await context.bot.get_file(photo_info.file_id)
        data = bytes(await tg_file.download_as_bytearray())
        filename = "product.png" if message.document and message.document.mime_type == "image/png" else "product.jpg"
        db.set_product_photo(flow["product_id"], data, filename)
        context.user_data.pop("flow", None)
        await message.reply_text("✅ Portada guardada. Ya aparece en 🛒 Comprar keys y al abrir el producto.", reply_markup=style_menu(ADMIN_MENU, "admin"))
        return True

    if flow["name"] == "certificate_cover_photo":
        if not message.photo and not (message.document and message.document.mime_type in ("image/jpeg", "image/png")):
            await message.reply_text("❌ Envía una foto o un archivo JPG/PNG.")
            return True
        photo_info = message.photo[-1] if message.photo else message.document
        if photo_info.file_size and photo_info.file_size > 10 * 1024 * 1024:
            await message.reply_text("❌ La imagen no puede superar 10 MB.")
            return True
        tg_file = await context.bot.get_file(photo_info.file_id)
        db.set_certificate_offer_photo(bytes(await tg_file.download_as_bytearray()))
        context.user_data.pop("flow", None)
        await message.reply_text("✅ Foto del certificado guardada. Aparecerá en 🍎 Certificado iOS y en la página privada de entrega.", reply_markup=style_menu(ADMIN_MENU, "admin"))
        return True

    if flow["name"] == "certificate_logo_photo":
        if not message.photo and not (message.document and message.document.mime_type in ("image/jpeg", "image/png")):
            await message.reply_text("❌ Envía una foto o un archivo JPG/PNG.")
            return True
        photo_info = message.photo[-1] if message.photo else message.document
        if photo_info.file_size and photo_info.file_size > 2 * 1024 * 1024:
            await message.reply_text("❌ El logo no puede superar 2 MB.")
            return True
        tg_file = await context.bot.get_file(photo_info.file_id)
        data = bytes(await tg_file.download_as_bytearray())
        if not (data.startswith(b"\xff\xd8\xff") or data.startswith(b"\x89PNG\r\n\x1a\n")):
            await message.reply_text("❌ Envía una imagen JPG o PNG válida.")
            return True
        kind = flow["kind"]
        db.set_certificate_logo(kind, data)
        context.user_data.pop("flow", None)
        await message.reply_text(f"✅ Logo de {kind} guardado para el certificado y la web.", reply_markup=style_menu(ADMIN_MENU, "admin"))
        return True

    if flow["name"] == "key_receipt_edit":
        field = flow["field"]
        value = (message.text or "").strip()
        limit = 70 if field == "title" else 300 if field == "footer" else 1400
        if not value or len(value) > limit:
            await message.reply_text(f"Envía un texto de 1 a {limit} caracteres. Usa /start para cancelar.")
            return True
        if field == "template" and "{key}" not in value:
            await message.reply_text("Incluye {key} para entregar la key automáticamente. Los otros campos son opcionales.")
            return True
        key = f"key_receipt_{field}"
        if field != "template":
            db.set_private_setting("key_receipt_template_html", "")
        db.set_private_setting(key, value)
        db.set_private_setting(key + "_html", message.text_html or html.escape(value))
        db.set_private_setting(f"key_receipt_source:{field}", f"{message.chat_id}:{message.message_id}")
        context.user_data.pop("flow", None)
        await message.reply_text("✅ Guardado. Puedes editar este mismo mensaje desde Telegram: actualizaré la plantilla y sus emojis.")
        await reply_with_icons(message, key_receipt_preview(),
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✏️ Seguir editando", callback_data="keyreceipt:menu")]]))
        return True

    if flow["name"] == "certificate_emoji_assign":
        slot = flow["slot"]
        value = (message.text or "").strip()
        emoji_id = custom_emoji_id(message) or (value if re.fullmatch(r"\d{15,25}", value) else "")
        if value.lower() in ("borrar", "quitar", "remove"):
            db.set_private_setting(f"certemoji:{slot}", "-")
            context.user_data.pop("flow", None)
            await message.reply_text(f"✅ Icono de {menu_button_label(slot)} quitado.", reply_markup=style_menu(ADMIN_MENU, "admin"))
            return True
        if not emoji_id:
            await message.reply_text("Envía un emoji Premium como mensaje, pega su ID numérico, o escribe borrar.")
            return True
        try:
            stickers = await context.bot.get_custom_emoji_stickers([emoji_id])
        except BadRequest:
            stickers = []
        if not stickers:
            await message.reply_text("❌ Telegram no reconoce ese ID como emoji personalizado. Envíame el emoji directamente desde Telegram o prueba con otro ID.")
            return True
        db.set_private_setting(f"certemoji:{slot}", emoji_id)
        context.user_data.pop("flow", None)
        preview = stickers[0].emoji or "⭐"
        try:
            await message.reply_text(
                f"✅ Guardado para <b>{html.escape(flow.get('label', slot))}</b>. Vista previa abajo. Abre /start para ver el menú actualizado.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
                    flow.get("label", slot)[:50], callback_data="certemoji:menu",
                    icon_custom_emoji_id=emoji_id)]]))
        except BadRequest as exc:
            db.set_private_setting(f"certemoji:{slot}", "-")
            await message.reply_text(
                f"⚠️ Telegram aceptó el emoji {preview}, pero rechazó usarlo en un botón ({html.escape(str(exc))}). "
                "El dueño del bot necesita Premium activo o un nombre adicional comprado en Fragment. No se aplicó el cambio.",
                parse_mode=ParseMode.HTML, reply_markup=style_menu(ADMIN_MENU, "admin"))
        return True

    if flow["name"] == "certificate_emoji_id":
        emoji_id = custom_emoji_id(message)
        if not emoji_id:
            await message.reply_text("Envía un emoji animado de tu paquete Premium como mensaje, no un sticker ni el enlace del paquete.")
            return True
        context.user_data.pop("flow", None)
        await message.reply_text(f"ID del emoji: <code>{html.escape(emoji_id)}</code>\nCópialo y envíamelo aquí para ponerlo en los botones.",
                                 parse_mode=ParseMode.HTML, reply_markup=style_menu(ADMIN_MENU, "admin"))
        return True

    if flow["name"] == "certificate_ipa_upload":
        from app_signing import SigningError, ipa_info
        document = message.document
        if not document or not document.file_name.lower().endswith((".ipa", ".zip")):
            await message.reply_text("❌ Envía la IPA de la app como documento .ipa o .zip.")
            return True
        if document.file_size and document.file_size > 19 * 1024 * 1024:
            await message.reply_text("❌ Para subirla por Telegram, la IPA debe pesar menos de 19 MB.")
            return True
        tg_file = await context.bot.get_file(document.file_id)
        payload = bytes(await tg_file.download_as_bytearray())
        try:
            bundle_id, version = ipa_info(payload)
        except SigningError as exc:
            await message.reply_text(f"❌ {exc}")
            return True
        kind = flow["kind"]
        db.set_certificate_ipa(kind, payload, bundle_id, version)
        context.user_data.pop("flow", None)
        await message.reply_text(
            f"✅ IPA {kind.upper()} v{version} guardada. ID: {bundle_id}.\n"
            "Cada cliente con certificado listo podrá preparar su instalación privada.",
            reply_markup=style_menu(ADMIN_MENU, "admin"),
        )
        return True

    if flow["name"] == "product_sticker":
        if not message.sticker:
            await message.reply_text("❌ Envía un sticker de Telegram; puede ser animado 3D.")
            return True
        tg_file = await context.bot.get_file(message.sticker.file_id)
        data = bytes(await tg_file.download_as_bytearray())
        name = "product.tgs" if message.sticker.is_animated else ("product.webm" if message.sticker.is_video else "product.webp")
        db.set_product_sticker(flow["product_id"], data, name)
        context.user_data.pop("flow", None)
        await message.reply_text("✅ Sticker guardado para el producto.", reply_markup=style_menu(ADMIN_MENU, "admin"))
        return True

    if flow["name"] in ("partner_balance_add", "partner_balance_subtract"):
        try:
            amount = parse_amount(text)
            if flow["name"] == "partner_balance_subtract":
                amount = -amount
            balance = db.adjust_balance(flow["target"], amount, message.from_user.id)
        except (ValueError, InsufficientBalance, NotFound) as exc:
            await message.reply_text(f"❌ {exc}")
            return True
        target = flow["target"]
        context.user_data.pop("flow", None)
        action = "agregó" if amount > 0 else "retiró"
        await message.reply_text(
            f"✅ Se {action} {money(abs(amount))}. Nuevo saldo: {money(balance)}", reply_markup=style_menu(ADMIN_MENU, "admin")
        )
        try:
            await reseller_bot(context).send_message(
                target, f"💰 El administrador actualizó tu saldo.\nMovimiento: {'+' if amount > 0 else '-'}{money(abs(amount))}\nSaldo actual: {money(balance)}"
            )
        except Exception:
            pass
        return True

    if flow["name"] == "partner_warning":
        if not text:
            await message.reply_text("❌ Escribe el mensaje de advertencia.")
            return True
        target = flow["target"]
        try:
            await reseller_bot(context).send_message(target, f"⚠️ ADVERTENCIA DEL ADMIN\n\n{text}")
        except Exception:
            await message.reply_text("❌ No se pudo entregar. El socio debe iniciar el bot de revendedores.")
            return True
        context.user_data.pop("flow", None)
        await message.reply_text("✅ Advertencia enviada al socio.", reply_markup=style_menu(ADMIN_MENU, "admin"))
        return True

    if flow["name"] == "partner_price":
        try:
            price = parse_amount(text)
            db.set_reseller_price(flow["target"], flow["product_id"], price)
        except (ValueError, NotFound) as exc:
            await message.reply_text(f"❌ {exc}")
            return True
        target = flow["target"]
        product = db.product(flow["product_id"])
        context.user_data.pop("flow", None)
        await message.reply_text(
            f"✅ Precio para este socio: {html.escape(product['name'])} = {money(price)}", reply_markup=style_menu(ADMIN_MENU, "admin")
        )
        try:
            await reseller_bot(context).send_message(target, f"💲 Tienes un precio especial en {product['name']}: {money(price)}")
        except Exception:
            pass
        return True

    if flow["name"] == "topup_amount":
        try:
            flow["amount_cents"] = parse_amount(text)
        except ValueError:
            await message.reply_text("❌ Cantidad inválida. Ejemplo: 25.00")
            return True
        flow["name"] = "topup_method"
        if flow.get("method") and payment_ready(flow["method"]):
            await show_payment_method(message, context, flow["method"])
        else:
            await message.reply_text(
                f"💳 <b>Recarga: {money(flow['amount_cents'])}</b>\nElige cómo deseas pagar:",
                reply_markup=payment_methods_keyboard(), parse_mode=ParseMode.HTML,
            )
        return True

    if flow["name"] == "topup_choose_method":
        await message.reply_text("💳 Primero elige un método usando los botones:", reply_markup=payment_methods_keyboard())
        return True

    if flow["name"] == "topup_method":
        await message.reply_text("Selecciona un método usando los botones:", reply_markup=payment_methods_keyboard())
        return True

    if flow["name"] == "topup_proof":
        proof_blob = None
        proof_name = None
        if message.photo:
            proof_type, proof = "photo", message.photo[-1].file_id
            tg_file = await context.bot.get_file(proof)
            proof_blob = bytes(await tg_file.download_as_bytearray())
            proof_name = "comprobante.jpg"
        elif message.document:
            proof_type, proof = "document", message.document.file_id
            tg_file = await context.bot.get_file(proof)
            proof_blob = bytes(await tg_file.download_as_bytearray())
            proof_name = message.document.file_name or "comprobante"
        elif text:
            proof_type, proof = "text", text[:500]
        else:
            await message.reply_text("❌ Envía una imagen, documento o referencia escrita.")
            return True
        topup_id = db.create_topup(
            message.from_user.id, flow["amount_cents"], proof_type, proof, proof_blob, proof_name,
            payment_method=flow.get("method", "unknown"),
        )
        method = {"zelle": "Zelle", "cashapp": "Cash App", "paypal": "PayPal"}.get(flow.get("method"), "No indicado")
        context.user_data.pop("flow", None)
        partner = db.user(message.from_user.id)
        await message.reply_text(f"✅ Recarga #{topup_id} enviada. Espera la aprobación del Admin.", reply_markup=user_menu(language_of(partner), access_scope(partner)))
        item = db.topup(topup_id)
        keys = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Aprobar", callback_data=f"topup:approve:{topup_id}"),
            InlineKeyboardButton("❌ Rechazar", callback_data=f"topup:reject:{topup_id}"),
        ]])
        caption = f"💳 <b>Nueva recarga #{topup_id}</b>\nUsuario: <code>{item['user_id']}</code>\nMétodo: <b>{method}</b>\nCantidad: <b>{money(item['amount_cents'])}</b>"
        for admin_id in set(settings.admin_ids) | set(db.admin_ids()):
            try:
                if proof_type == "photo":
                    await admin_bot(context).send_photo(admin_id, io.BytesIO(proof_blob), caption=caption, reply_markup=keys, parse_mode=ParseMode.HTML)
                elif proof_type == "document":
                    stream = io.BytesIO(proof_blob)
                    stream.name = proof_name
                    await admin_bot(context).send_document(admin_id, stream, caption=caption, reply_markup=keys, parse_mode=ParseMode.HTML)
                else:
                    await admin_bot(context).send_message(admin_id, caption + f"\nReferencia: <code>{html.escape(proof)}</code>", reply_markup=keys, parse_mode=ParseMode.HTML)
            except Exception as exc:
                log.warning("No se notificó recarga al admin %s: %s", admin_id, exc)
        return True

    if flow["name"] == "daily_announcement_text":
        if not text or len(text) > 4000:
            await message.reply_text("❌ Escribe un mensaje de hasta 4000 caracteres.")
            return True
        flow["body"] = text
        flow["name"] = "daily_announcement_time"
        await message.reply_text("🕒 ¿A qué hora todos los días? Escribe HH:MM, hora de Nueva York. Ejemplo: 10:30")
        return True

    if flow["name"] == "daily_announcement_time":
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", text):
            await message.reply_text("❌ Hora inválida. Usa HH:MM, por ejemplo 10:30.")
            return True
        now = datetime.now(ZoneInfo("America/New_York"))
        db.set_daily_announcement(flow["body"], text, now.date().isoformat() if now.strftime("%H:%M") >= text else None)
        context.user_data.pop("flow", None)
        await message.reply_text(f"✅ Anuncio diario guardado para las {text} (Nueva York).", reply_markup=style_menu(ADMIN_MENU, "admin"))
        return True

    if flow["name"] == "product_edit":
        product_id, field = flow["product_id"], flow["field"]
        if not db.product(product_id):
            context.user_data.pop("flow", None)
            await message.reply_text("❌ Producto no encontrado.")
            return True
        try:
            if field == "price_cents":
                value = parse_amount(text)
            elif field == "duration_days":
                value = int(text)
            elif field == "name":
                value = text.strip()
                if not 2 <= len(value) <= 100:
                    raise ValueError("El nombre debe tener de 2 a 100 caracteres")
            else:
                value = "" if text == "-" else text[:1500 if field == "instructions" else 500]
            if field == "name":
                saved = db.update_product_name(product_id, value, message.text_html or html.escape(value), custom_emoji_id(message))
            else:
                saved = db.update_product(product_id, field, value)
            if not saved:
                raise ValueError("Producto no encontrado")
        except (ValueError, TypeError) as exc:
            await message.reply_text(f"❌ {html.escape(str(exc))}. Inténtalo otra vez.")
            return True
        context.user_data.pop("flow", None)
        await message.reply_text("✅ Producto actualizado sin borrar sus keys, archivos ni precios por socio. Reabre 🛒 Comprar keys para ver la lista nueva.", reply_markup=style_menu(ADMIN_MENU, "admin"))
        return True

    if flow["name"] == "product_name":
        if not 2 <= len(text) <= 100:
            await message.reply_text("Escribe un nombre de 2 a 100 caracteres.")
            return True
        flow["name"], flow["product_name"] = "product_price", text
        flow["product_name_html"] = message.text_html or html.escape(text)
        flow["custom_emoji_id"] = custom_emoji_id(message)
        await message.reply_text("💵 Escribe el precio de venta. Ejemplo: 14.99")
        return True

    if flow["name"] == "product_price":
        try:
            flow["price_cents"] = parse_amount(text)
        except ValueError:
            await message.reply_text("❌ Precio inválido. Ejemplo: 14.99")
            return True
        flow["name"] = "product_duration"
        await message.reply_text("⏳ Escribe la duración de la key en días. Ejemplos: <code>1</code>, <code>7</code>, <code>31</code>, <code>365</code>.", parse_mode=ParseMode.HTML)
        return True

    if flow["name"] == "product_duration":
        try:
            days = int(text)
            if days < 1 or days > 3650:
                raise ValueError
        except ValueError:
            await message.reply_text("❌ Duración inválida. Escribe solamente el número de días.")
            return True
        flow["duration_days"] = days
        flow["name"] = "product_description"
        await message.reply_text("📝 Escribe una descripción corta o envía <code>-</code> para omitirla.", parse_mode=ParseMode.HTML)
        return True

    if flow["name"] == "product_description":
        flow["description"] = "" if text == "-" else text[:500]
        flow["name"] = "product_instructions"
        await message.reply_text(
            "📋 Escribe las instrucciones que recibirá el comprador. Ejemplo: cómo activar la key y usar la IPA. Envía <code>-</code> para usar un mensaje básico.",
            parse_mode=ParseMode.HTML,
        )
        return True

    if flow["name"] == "product_instructions":
        instructions = "Activa tu key siguiendo las instrucciones incluidas con el archivo." if text == "-" else text[:1500]
        product_id = db.create_product(
            flow["product_name"], flow["price_cents"], flow["description"], flow["duration_days"], instructions,
            flow.get("product_name_html", ""), flow.get("custom_emoji_id", ""),
        )
        context.user_data.pop("flow", None)
        await message.reply_text(
            f"✅ Producto #{product_id} creado con duración de {flow['duration_days']} días.\n"
            "Ahora puedes agregar sus keys, archivo, foto y sticker animado.",
            reply_markup=style_menu(ADMIN_MENU, "admin"),
        )
        return True

    if flow["name"] == "add_keys":
        values = [line.strip() for line in text.splitlines()]
        added, duplicates = db.add_keys(flow["product_id"], values)
        context.user_data.pop("flow", None)
        await message.reply_text(f"✅ Keys añadidas: {added}\nDuplicadas/omitidas: {duplicates}", reply_markup=style_menu(ADMIN_MENU, "admin"))
        return True

    return False


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    user = current_user(update)
    data = query.data or ""
    admin_panel = panel(context) == "admin"
    if data.startswith("rsp:"):
        await rs_premium_callback(update,context)
        return
    if await stock_keys.callback(update, context):
        return
    if await external_keys.callback(update, context):
        return
    if await admin_records.callback(update, context):
        return
    if data.startswith("udid:use:"):
        await query.answer()
        await use_captured_udid(update, context, data.split(":", 2)[2])
        return
    if data == "noop":
        await query.answer()
        return

    if data.startswith("pay:"):
        flow = context.user_data.get("flow", {})
        if admin_panel or user["role"] not in ("reseller", "admin") or flow.get("name") not in ("topup_choose_method", "topup_method"):
            await query.answer("Inicia otra recarga desde el menú", show_alert=True)
            return
        await query.answer()
        if data == "pay:methods":
            await query.message.reply_text("💳 Elige tu método:", reply_markup=payment_methods_keyboard())
        elif data == "pay:proof" and flow["name"] == "topup_method" and payment_ready(flow.get("method", "")):
            flow["name"] = "topup_proof"
            await query.message.reply_text("📎 Envía una captura/documento del pago o escribe la referencia.")
        elif data.startswith("pay:method:"):
            method = data.split(":", 2)[2]
            if method in ("zelle", "cashapp", "paypal"):
                flow["method"] = method if payment_ready(method) else None
                if flow["name"] == "topup_choose_method" and payment_ready(method):
                    flow["name"] = "topup_amount"
                    await query.message.reply_text(
                        "💰 Escribe la cantidad que deseas recargar. Ejemplo: <code>25.00</code>",
                        parse_mode=ParseMode.HTML,
                    )
                elif flow["name"] == "topup_choose_method":
                    await query.message.reply_text("⏳ Este método aún no está disponible. Elige otro:", reply_markup=payment_methods_keyboard())
                else:
                    await show_payment_method(query.message, context, method)
        return

    if data.startswith("lang:"):
        language = data.split(":", 1)[1]
        db.set_language(query.from_user.id, language)
        await query.answer("Language saved" if language == "en" else "Idioma guardado")
        await query.edit_message_reply_markup(reply_markup=None)
        await send_home(update, context)
        return

    if data.startswith("certsettings:"):
        await query.answer()
        if data.endswith(":language"):
            await choose_language(update)
        else:
            await show_account(update)
        return

    if data == "cert:confirm" or data.startswith("cert:confirm:"):
        if admin_panel or user["role"] not in ("reseller", "admin") or not scope_allows(user, "certificates"):
            await query.answer("Acceso no autorizado", show_alert=True)
            return
        price = certificate_price_cents(query.from_user.id)
        if data != f"cert:confirm:{price}":
            await query.answer("Precio actualizado; confirma de nuevo.", show_alert=True)
            await query.edit_message_reply_markup(reply_markup=None)
            await query.message.reply_text(certificate_purchase_caption(price, "12 meses"), reply_markup=certificate_purchase_buttons(price), parse_mode=ParseMode.HTML)
            return
        await query.answer("Verificando disponibilidad…")
        try:
            plans, balance = await asyncio.gather(
                asyncio.to_thread(chungchi.plans), asyncio.to_thread(chungchi.balance)
            )
            plan = next((p for p in plans if int(p.get("id", -1)) == settings.chungchi_plan_id), None)
            if not plan or float(balance.get("wallet", 0) or 0) < float(plan.get("amount", 0) or 0):
                raise ChungChiError("Certificados agotados temporalmente")
            digest = hashlib.sha256(
                f"{query.from_user.id}:{query.message.chat_id}:{query.message.message_id}:{settings.bot_token}".encode()
            ).hexdigest().upper()
            key_code = f"CERT-{digest[:4]}-{digest[4:8]}-{digest[8:12]}"
            if certificate_price_cents(query.from_user.id) != price:
                await query.message.reply_text("La tarifa cambió. Abre una nueva oferta; no se descontó saldo.")
                return
            issued = db.buy_certificate_key(query.from_user.id, key_code, price)
        except sqlite3.IntegrityError:
            await query.answer("Esta compra ya fue procesada", show_alert=True)
            return
        except (ChungChiError, InsufficientBalance, NotApproved) as exc:
            await query.message.reply_text(f"❌ {html.escape(str(exc))}", parse_mode=ParseMode.HTML)
            return
        await query.edit_message_reply_markup(reply_markup=None)
        await reply_certificate_menu(query.message,
            "✅ <b>RANDY MOD // KEY ENTREGADA</b>\n"
            "<code>certificate.payment = ACCEPTED</code>\n━━━━━━━━━━━━━━━━━━\n"
            f"🔑 Key: <code>{issued['key_code']}</code>\n"
            f"💵 Precio aplicado: <b>{money(price)}</b>\n"
            f"💰 Saldo restante: <b>{money(issued['balance_cents'])}</b>\n\n"
            "📲 Primero elige iPhone o iPad; después registrarás el UDID. "
            "Cuando esté listo quedará guardado en 💠 Tu certificado.",
            language_of(user),
            parse_mode=ParseMode.HTML,
        )
        context.user_data["flow"] = {"name": "certificate_device", "certificate_key": issued["key_code"]}
        await ask_certificate_device(query.message)
        return

    if data.startswith("certdevice:"):
        flow = context.user_data.get("flow")
        device = data.split(":", 1)[1]
        if not flow or flow.get("name") != "certificate_device" or device not in ("iphone", "ipad"):
            await query.answer("La solicitud expiró", show_alert=True)
            return
        flow["device"] = device
        flow["name"] = "certificate_password" if flow.get("udid") else "certificate_udid"
        await query.answer()
        await query.edit_message_reply_markup(reply_markup=None)
        if flow["name"] == "certificate_udid":
            await query.message.reply_text(
                "🆔 <b>02 / UDID</b>\nEnvía el UDID de tu iPhone o iPad.\n"
                "Revísalo antes de continuar: debe corresponder al dispositivo seleccionado.",
                parse_mode=ParseMode.HTML, reply_markup=udid_buttons(query.from_user.id))
        else:
            await query.message.reply_text(
                "🔐 <b>03 / Contraseña P12</b>\nEscribe una contraseña para tu certificado.",
                parse_mode=ParseMode.HTML)
        return

    if data.startswith(("cert:files:", "cert:gb:")):
        if admin_panel or user["role"] not in ("reseller", "admin") or not scope_allows(user, "certificates"):
            await query.answer("Acceso no autorizado", show_alert=True)
            return
        try:
            order_id = int(data.rsplit(":", 1)[-1])
        except ValueError:
            await query.answer("Pedido inválido", show_alert=True)
            return
        row = db.certificate_order(order_id, query.from_user.id)
        if not row or row["status"] != "completed" or not row["download_url"]:
            await query.answer("Certificado no disponible", show_alert=True)
            return
        row = db.renew_certificate_link(order_id, query.from_user.id,
            settings.certificate_link_ttl_hours) or row
        if data.startswith("cert:files:"):
            if order_id in _delivery_in_progress or time.monotonic() < _delivery_retry_after.get(order_id, 0):
                await query.answer("Espera antes de solicitar otra copia.", show_alert=True)
                return
            _delivery_in_progress.add(order_id)
            _delivery_retry_after[order_id] = time.monotonic() + 30
            try:
                await query.answer("Preparando tus archivos…")
                await send_certificate_package(context.bot, row)
                db.mark_certificate_delivered(order_id)
                await send_certificate_receipt(context.bot, row)
            except Exception:
                log.warning("No se pudo recuperar el certificado %s", order_id)
                await query.message.reply_text("No pude enviar todos los archivos. Usa Mi certificado en la web.")
            finally:
                _delivery_in_progress.discard(order_id)
            return
        state = await queue_catalog_gbox(query.from_user.id, order_id)
        if state == "ready":
            caption, buttons = certificate_gbox_card(row)
            await query.answer("Firma lista")
            if query.message.photo:
                await query.edit_message_caption(caption=caption, reply_markup=buttons, parse_mode=ParseMode.HTML)
            else:
                await query.edit_message_text(caption, reply_markup=buttons, parse_mode=ParseMode.HTML)
        else:
            await query.answer({"processing": "Firma en proceso. Pulsa de nuevo para comprobar.",
                                "busy": "Firmador ocupado. Intenta de nuevo.",
                                "unavailable": "GBox no está disponible."}.get(state, "No se pudo firmar."),
                               show_alert=True)
        return

    if data == "cert:create":
        if admin_panel:
            await query.answer("Usa el bot de ventas", show_alert=True)
            return
        await query.answer("Creando pedido…")
        await query.edit_message_reply_markup(reply_markup=None)
        await submit_certificate_order(query.message, context, query.from_user.id)
        return

    if data.startswith("newrole:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        flow = context.user_data.get("flow")
        if not flow or flow.get("name") != "partner_create_role":
            await query.answer("Esta creación ya terminó", show_alert=True)
            return
        selected = data.split(":", 1)[1]
        if selected not in ("admin", "vip", "regular"):
            await query.answer("Rol inválido", show_alert=True)
            return
        flow["name"] = "partner_create_balance"
        flow["target_role"] = "admin" if selected == "admin" else "reseller"
        flow["target_tier"] = "vip" if selected == "vip" else "regular"
        await query.answer()
        await query.edit_message_reply_markup(reply_markup=None)
        await query.message.reply_text(
            "💰 Escribe el saldo inicial. Usa <code>0</code> si no tendrá saldo.", parse_mode=ParseMode.HTML
        )
        return

    if data.startswith("partner:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        parts = data.split(":")
        action, target = parts[1], int(parts[2])
        if action == "manage":
            await query.answer()
            await show_partner_manager(query.message, target)
        elif action == "scope":
            await query.answer()
            partner = db.reseller(target)
            if not partner:
                await query.message.reply_text("Socio no encontrado.")
                return
            await query.message.reply_text(
                f"🧭 <b>Catálogo del socio</b>\nActual: <b>{html.escape(access_scope(partner))}</b>\n"
                "El rango VIP y el saldo se conservan.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🍎 Solo certificados", callback_data=f"partnerscope:{target}:certificates")],
                    [InlineKeyboardButton("📦 Solo productos", callback_data=f"partnerscope:{target}:products")],
                    [InlineKeyboardButton("🌐 Todo", callback_data=f"partnerscope:{target}:all")],
                ]))
        elif action in ("add", "subtract"):
            await query.answer()
            context.user_data["flow"] = {
                "name": "partner_balance_add" if action == "add" else "partner_balance_subtract",
                "target": target,
            }
            await query.message.reply_text(
                f"💰 Escribe cuánto quieres {'agregar' if action == 'add' else 'quitar'}. Ejemplo: <code>25.00</code>",
                parse_mode=ParseMode.HTML,
            )
        elif action in ("tier-vip", "tier-regular"):
            tier = "vip" if action == "tier-vip" else "regular"
            changed = db.set_tier(target, tier)
            await query.answer("Rango actualizado" if changed else "Socio no encontrado", show_alert=True)
            if changed:
                await query.message.reply_text(f"✅ El socio ahora tiene rango <b>{tier.upper()}</b>.", parse_mode=ParseMode.HTML)
                try:
                    await reseller_bot(context).send_message(target, f"💎 Tu rango cambió a {tier.upper()}.")
                except Exception:
                    pass
            return
        elif action == "warn":
            await query.answer()
            context.user_data["flow"] = {"name": "partner_warning", "target": target}
            await query.message.reply_text("⚠️ Escribe la advertencia privada para este socio:")
        elif action == "prices":
            await query.answer()
            prices = db.reseller_prices(target)
            rows = []
            lines = ["💲 <b>Precio especial del socio</b>"]
            for p in prices:
                current = p["reseller_price_cents"]
                lines.append(
                    f"• {html.escape(p['name'])}: {money(current) if current else 'normal ' + money(p['regular_price_cents'])}"
                )
                rows.append([InlineKeyboardButton(p["name"], callback_data=f"partnerprice:{target}:{p['id']}")])
            await query.message.reply_text(
                "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows) if rows else None, parse_mode=ParseMode.HTML
            )
        elif action == "limits":
            await query.answer()
            access = db.product_access(target)
            rows = [[InlineKeyboardButton(
                f"{'✅ Permitido' if p['allowed'] else '🚫 Bloqueado'} · {p['name']}",
                callback_data=f"access:{target}:{p['id']}",
            )] for p in access]
            await query.message.reply_text(
                "🔐 <b>Límites de compra</b>\nToca un producto para permitirlo o bloquearlo.",
                reply_markup=InlineKeyboardMarkup(rows) if rows else None,
                parse_mode=ParseMode.HTML,
            )
        return

    if data.startswith("partnerscope:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        _, target_text, scope = data.split(":", 2)
        target = int(target_text)
        if scope not in ("all", "certificates", "products"):
            await query.answer("Opción inválida", show_alert=True)
            return
        changed = db.set_access_scope(target, scope)
        await query.answer("Catálogo actualizado" if changed else "Socio no encontrado", show_alert=True)
        if changed:
            label = {"all": "Todo", "certificates": "Solo certificados", "products": "Solo productos"}[scope]
            await query.message.reply_text(f"✅ {label}. El menú del socio se actualizará en /start.")
            try:
                partner = db.user(target)
                await reseller_bot(context).send_message(target, f"🧭 Tu catálogo cambió a {label}.",
                    reply_markup=user_menu(language_of(partner), scope))
            except Exception as exc:
                log.warning("No se pudo actualizar el menú de %s: %s", target, exc)
        return

    if data.startswith("access:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        _, raw_target, raw_product = data.split(":")
        allowed = db.toggle_product_access(int(raw_target), int(raw_product))
        await query.answer("Producto permitido" if allowed else "Producto bloqueado", show_alert=True)
        product = db.product(int(raw_product))
        await query.message.reply_text(
            f"{'✅' if allowed else '🚫'} {html.escape(product['name'])}: "
            f"{'el socio puede comprarlo' if allowed else 'el socio no puede comprarlo'}.",
            parse_mode=ParseMode.HTML,
        )
        return

    if data.startswith("partnerprice:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        _, raw_target, raw_product = data.split(":")
        await query.answer()
        context.user_data["flow"] = {
            "name": "partner_price", "target": int(raw_target), "product_id": int(raw_product)
        }
        await query.message.reply_text("💲 Escribe el precio especial para este socio. Ejemplo: <code>20.00</code>", parse_mode=ParseMode.HTML)
        return

    if data.startswith("user:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        _, action, raw_id = data.split(":")
        target = int(raw_id)
        role = {"approve": "reseller", "reject": "rejected", "revoke": "rejected"}[action]
        await query.answer()
        if db.set_role(target, role):
            label = "aprobado" if role == "reseller" else "sin acceso"
            await query.edit_message_reply_markup(reply_markup=None)
            await query.message.reply_text(f"✅ Usuario {target}: {label}.")
            try:
                partner = db.user(target)
                await reseller_bot(context).send_message(target, "✅ Tu cuenta fue aprobada como revendedor." if role == "reseller" else "❌ Tu acceso de revendedor no fue aprobado.", reply_markup=user_menu(language_of(partner), access_scope(partner)) if role == "reseller" else style_menu(PENDING_MENU, "access"))
            except Exception:
                pass
        return

    if data.startswith("keyreceipt:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        await query.answer()
        action = data.split(":")
        if action[1] == "menu":
            await query.message.reply_text(
                "💎 <b>ENTREGA DE KEYS</b>\nEdita el título y el texto final. La key, el producto, "
                "el vencimiento y el saldo se agregan solos. Prueba la vista previa antes de usarlo.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("✏️ Título", callback_data="keyreceipt:edit:title"),
                     InlineKeyboardButton("✏️ Texto final", callback_data="keyreceipt:edit:footer")],
                    [InlineKeyboardButton("👁️ Vista previa", callback_data="keyreceipt:preview")],
                    [InlineKeyboardButton("📝 Mensaje completo + emojis", callback_data="keyreceipt:edit:template")],
                    [InlineKeyboardButton("↩️ Restaurar texto original", callback_data="keyreceipt:reset")],
                ]))
        elif action[1] == "edit" and len(action) == 3 and action[2] in ("title", "footer", "template"):
            field = action[2]
            context.user_data["flow"] = {"name": "key_receipt_edit", "field": field}
            if field == "template":
                await query.message.reply_text("Envía el mensaje completo con tus emojis y formato de Telegram. Campos: {producto}, {key}, {referencia}, {dias}, {vence}, {saldo}, {instrucciones}. Incluye {key}. Puedes editar el mismo mensaje después de guardarlo. Máximo 1400 caracteres.")
                return
            await query.message.reply_text(
                "Escribe el nuevo título (máximo 70 caracteres):" if field == "title"
                else "Escribe el texto final de la entrega (máximo 300 caracteres):")
        elif action[1] == "preview":
            await reply_with_icons(query.message, "👁️ <b>Ejemplo para un comprador</b>\n\n" + key_receipt_preview())
        elif action[1] == "reset":
            for field in ("title", "footer", "template"):
                db.set_private_setting(f"key_receipt_{field}", "")
                db.set_private_setting(f"key_receipt_{field}_html", "")
                db.set_private_setting(f"key_receipt_source:{field}", "")
            await query.message.reply_text("✅ Texto original restaurado.\n\n" + key_receipt_preview(),
                parse_mode=ParseMode.HTML)
        return

    if data in ("media:products", "certcover:upload"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        await query.answer()
        if data == "media:products":
            await begin_product_media(update)
        else:
            context.user_data["flow"] = {"name": "certificate_cover_photo"}
            await query.message.reply_text("🍎 Envía la portada del certificado como foto o archivo JPG/PNG.")
        return

    if data == "certlogos:menu" or data.startswith("certlogos:set:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        await query.answer()
        if data == "certlogos:menu":
            await query.message.reply_text(
                "🖼️ <b>RANDY SYSTEMS · LOGOS</b>\nElige el logo que quieres subir o reemplazar:",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("🟩 GBox", callback_data="certlogos:set:gbox"),
                     InlineKeyboardButton("🔷 ESign", callback_data="certlogos:set:esign")],
                    [InlineKeyboardButton("🔐 Archivo P12", callback_data="certlogos:set:p12"),
                     InlineKeyboardButton("📄 MobileProvision", callback_data="certlogos:set:mobileprovision")],
                ]))
        else:
            kind = data.rsplit(":", 1)[-1]
            if kind not in ("gbox", "esign", "p12", "mobileprovision"):
                return
            context.user_data["flow"] = {"name": "certificate_logo_photo", "kind": kind}
            await query.message.reply_text(f"📷 Envía el logo para {kind} como foto o JPG/PNG (máximo 2 MB).")
        return

    if data == "certemoji:menu" or data.startswith(("certemoji:group:", "certemoji:set:")):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        await query.answer()
        if data == "certemoji:menu":
            await query.message.reply_text(
                "🎭 <b>Emojis del bot</b>\nElige el menú que quieres editar. "
                "También puedes cambiar los botones GBox y ESign.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(label, callback_data=f"certemoji:group:{group}")]
                    for group, (label, _) in EMOJI_MENU_GROUPS.items()
                ] + [
                    [InlineKeyboardButton("Entrega, instalación y compra", callback_data="certemoji:group:actions")],
                    [InlineKeyboardButton("Mensajes · cuenta y keys", callback_data="certemoji:group:messages")],
                    [InlineKeyboardButton("Emojis generales · todo el bot", callback_data="certemoji:group:general:0")],
                    [InlineKeyboardButton("GBox", callback_data="certemoji:set:gbox"),
                     InlineKeyboardButton("ESign", callback_data="certemoji:set:esign")],
                ]))
        elif data.startswith("certemoji:group:"):
            group = data.rsplit(":", 1)[-1]
            if data.startswith("certemoji:group:general:"):
                page = max(0, min(2, int(group))) if group.isdigit() else 0
                entries = list(GLOBAL_SLOTS.items())
                buttons = [[InlineKeyboardButton(label, callback_data=f"certemoji:set:{slot}")]
                           for slot, label in entries[page * 20:(page + 1) * 20]]
                navigation = []
                if page:
                    navigation.append(InlineKeyboardButton("Anterior", callback_data=f"certemoji:group:general:{page-1}"))
                if (page + 1) * 20 < len(entries):
                    navigation.append(InlineKeyboardButton("Siguiente", callback_data=f"certemoji:group:general:{page+1}"))
                if navigation:
                    buttons.append(navigation)
                await query.message.reply_text("Elige el símbolo que quieres reemplazar en los mensajes y botones. Los emojis específicos de cada opción tienen prioridad.", reply_markup=InlineKeyboardMarkup(buttons))
                return
            if group in ("actions", "messages"):
                await query.message.reply_text("Elige un botón de la entrega o compra:",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton(label, callback_data=f"certemoji:set:{slot}")]
                        for slot, label in (EXTRA_EMOJI_SLOTS if group == "actions" else {key: value for key, value in MESSAGE_EMOJI_SLOTS.items() if key not in GLOBAL_SLOTS}).items()
                    ]))
                return
            if group not in EMOJI_MENU_GROUPS:
                return
            markup = current_group_markup(group)
            buttons = []
            for row_number, row in enumerate(markup.keyboard):
                for column, button in enumerate(row):
                    slot = menu_slot(group, row_number, column)
                    buttons.append([InlineKeyboardButton(button.text, callback_data=f"certemoji:set:{slot}")])
            await query.message.reply_text("Elige el botón. Envía después un emoji Premium o su ID; escribe borrar para recuperar el emoji normal.",
                                           reply_markup=InlineKeyboardMarkup(buttons))
        else:
            slot = data.rsplit(":", 1)[-1]
            if slot not in CERTIFICATE_EMOJI_DEFAULTS and slot not in EXTRA_EMOJI_SLOTS and slot not in MESSAGE_EMOJI_SLOTS and certificate_emoji(slot) is None and not any(
                slot == menu_slot(group, row, column)
                for group in EMOJI_MENU_GROUPS
                for markup in (current_group_markup(group),)
                for row, buttons in enumerate(markup.keyboard)
                for column, _ in enumerate(buttons)
            ):
                return
            label = menu_button_label(slot)
            context.user_data["flow"] = {"name": "certificate_emoji_assign", "slot": slot, "label": label}
            await query.message.reply_text(f"Envía el emoji para <b>{html.escape(label)}</b>, su ID, o escribe borrar.",
                                           parse_mode=ParseMode.HTML)
        return

    if data == "certemoji:get":
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        context.user_data["flow"] = {"name": "certificate_emoji_id"}
        await query.answer()
        await query.message.reply_text("Abre tu paquete de emojis Premium y envía aquí el emoji que quieres usar en el botón. Te daré su ID para copiarlo.")
        return

    if data in ("certipa:menu", "certipa:fetch:gbox") or data.startswith("certipa:set:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        await query.answer()
        if data == "certipa:menu":
            await query.message.reply_text(
                "📱 <b>IPAS PARA FIRMAR</b>\nSube una IPA original de cada app. "
                "El bot la firmará con el certificado del cliente cuando él la solicite.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("🟩 Subir GBox", callback_data="certipa:set:gbox"),
                    InlineKeyboardButton("🔷 Subir ESign", callback_data="certipa:set:esign"),
                ], [InlineKeyboardButton("⬇️ Cargar GBox 6.1.2 oficial", callback_data="certipa:fetch:gbox")]]),
            )
        elif data == "certipa:fetch:gbox":
            from app_signing import SigningError, ipa_info
            import urllib.request
            status = await query.message.reply_text("⏳ Descargando la IPA original de GBox…")
            try:
                def download_gbox():
                    request = urllib.request.Request(
                        "https://cdn.gbox.run/d/apps/GBox_v6.1.2.ipa",
                        headers={"User-Agent": "RandyCertificates/1.0"})
                    with urllib.request.urlopen(request, timeout=35) as response:
                        payload = response.read(19 * 1024 * 1024 + 1)
                    bundle_id, version = ipa_info(payload)
                    db.set_certificate_ipa("gbox", payload, bundle_id, version)
                    return bundle_id, version
                bundle_id, version = await asyncio.to_thread(download_gbox)
                await status.edit_text(f"✅ GBox v{version} cargada. ID: {bundle_id}.")
            except (OSError, ValueError, SigningError) as exc:
                log.warning("Descarga GBox falló: %s", exc)
                await status.edit_text("⚠️ No pude descargar GBox desde su servidor. Puedes subir su IPA como documento.")
        else:
            kind = data.rsplit(":", 1)[-1]
            if kind not in ("gbox", "esign"):
                return
            context.user_data["flow"] = {"name": "certificate_ipa_upload", "kind": kind}
            await query.message.reply_text(f"📎 Envía {kind.upper()} como archivo .ipa o .zip (máximo 19 MB).")
        return

    if data.startswith("product:photo:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        product_id = int(data.rsplit(":", 1)[1])
        if not db.product(product_id):
            await query.answer("Producto no encontrado", show_alert=True)
            return
        await query.answer()
        context.user_data["flow"] = {"name": "product_photo", "product_id": product_id}
        await query.message.reply_text(f"📷 Envía la nueva portada del producto #{product_id} como foto o JPG/PNG.")
        return

    if data.startswith("announcement:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        await query.answer()
        action = data.split(":", 1)[1]
        if action == "pause":
            db.pause_daily_announcement()
        elif action == "resume":
            db.resume_daily_announcements()
        elif action == "preview":
            rows = db.scheduled_announcements()
            if not rows:
                await query.message.reply_text("Todavía no hay avisos programados.")
                return
            media_dir = Path(__file__).resolve().parent / "announcement-media"
            await context.bot.send_media_group(query.from_user.id, media=[
                InputMediaPhoto(io.BytesIO((media_dir / "aimbot-avatar.jpg").read_bytes()),
                                caption=developer_text("👁️ VISTA PREVIA · Solo tú ves esto\n\n" + rows[0]["body"])),
                InputMediaVideo(io.BytesIO((media_dir / "aimbot-avatar.mp4").read_bytes())),
            ])
        elif action == "refresh":
            pass
        elif action == "daily":
            context.user_data["flow"] = {"name": "daily_announcement_text"}
            await query.message.reply_text("🗓️ Envía el texto diario. Puedes incluir emojis y emoticones como :) o :D")
        elif action == "now":
            context.user_data["flow"] = {"name": "broadcast"}
            await query.message.reply_text("📤 Envía el mensaje, foto o archivo para todos los socios ahora.")
        if action in ("pause", "resume", "refresh"):
            try:
                await query.edit_message_text(announcement_panel(), parse_mode=ParseMode.HTML,
                                              reply_markup=announcement_buttons())
            except BadRequest as exc:
                if "Message is not modified" not in str(exc):
                    raise
        return

    if data.startswith("product:keymode:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin en el bot privado", show_alert=True)
            return
        parts = data.split(":")
        try:
            product_id = int(parts[2])
        except (ValueError, IndexError):
            await query.answer("Producto inválido", show_alert=True)
            return
        product = db.product(product_id)
        if not product:
            await query.answer("Producto no encontrado", show_alert=True)
            return
        if len(parts) == 4:
            mode = parts[3]
            if mode not in ("manual", "api"):
                await query.answer("Modo inválido", show_alert=True)
                return
            db.set_private_setting(f"product_key_mode:{product_id}", mode)
            log.info("Admin %s configuró entrega %s para producto %s", query.from_user.id, mode, product_id)
            await query.answer("Modo guardado")
            label = "Stock manual" if mode == "manual" else "Verificar ZentryAuth"
            await query.message.reply_text(
                f"✅ <b>{html.escape(product['name'])}</b> · {label}\n"
                + ("Puedes cargar las keys que generas desde la PC. Las compras usarán ese stock sin consultar ZentryAuth. "
                   "La duración real de las keys se configura en su proveedor; este modo no la modifica."
                   if mode == "manual" else "Las compras volverán a comprobar la duración real en ZentryAuth antes de cobrar."),
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔑 Añadir keys", callback_data=f"addkeys:{product_id}")],
                    [InlineKeyboardButton("Cambiar modo de entrega", callback_data=f"product:keymode:{product_id}")]]))
        else:
            await query.answer()
            await query.message.reply_text(
                f"🔧 <b>Entrega · {html.escape(product['name'])}</b>\n"
                "Stock manual: tú generas las keys y las cargas al producto. El bot entrega una key del stock por compra.\n"
                "Verificar ZentryAuth: consulta la duración real mediante la API antes de cobrar.\n\n"
                "En stock manual, comprueba en el proveedor que las keys correspondan a los días de este producto.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("📦 Stock manual · sin consulta API", callback_data=f"product:keymode:{product_id}:manual")],
                    [InlineKeyboardButton("⚡ Verificar ZentryAuth", callback_data=f"product:keymode:{product_id}:api")]]))
        return

    if data.startswith("product:editfield:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        _, _, raw_id, field = data.split(":")
        product = db.product(int(raw_id))
        labels = {"name": "nombre y emojis", "price_cents": "precio (ej. 14.99)",
                  "duration_days": "duración en días", "description": "descripción",
                  "instructions": "instrucciones de entrega"}
        if not product or field not in labels:
            await query.answer("Producto no encontrado", show_alert=True)
            return
        await query.answer()
        context.user_data["flow"] = {"name": "product_edit", "product_id": product["id"], "field": field}
        await query.message.reply_text(f"✏️ Envía el nuevo valor de {labels[field]} para #{product['id']}. Usa - para vaciar descripción o instrucciones.")
        return

    if data.startswith("product:edit:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        product_id = int(data.rsplit(":", 1)[1])
        product = db.product(product_id)
        if not product:
            await query.answer("Producto no encontrado", show_alert=True)
            return
        await query.answer()
        fields = (("📦 Nombre / emojis", "name"), ("📷 Foto", "photo"), ("💵 Precio", "price_cents"),
                  ("⏳ Duración", "duration_days"), ("📝 Descripción", "description"),
                  ("📋 Instrucciones", "instructions"))
        await query.message.reply_text(
            f"✏️ <b>Editar #{product_id}</b> · {html.escape(product['name'])}\nSelecciona un campo:",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(label, callback_data=f"product:photo:{product_id}" if field == "photo" else f"product:editfield:{product_id}:{field}")]
                                             for label, field in fields]),
        )
        return

    if data == "product:new":
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        await query.answer()
        context.user_data["flow"] = {"name": "product_name"}
        await query.message.reply_text("📦 Ingresa el nombre del producto:")
        return

    if data.startswith("product:toggle:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        await query.answer()
        product_id = int(data.rsplit(":", 1)[1])
        product = db.product(product_id)
        if product:
            db.set_product_active(product_id, not bool(product["active"]))
            await query.message.reply_text("✅ Estado del producto actualizado.")
        return

    if data.startswith("addkeys:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        await query.answer()
        product_id = int(data.split(":")[1])
        context.user_data["flow"] = {"name": "add_keys", "product_id": product_id}
        await query.message.reply_text("🔑 Envía las keys, <b>una por línea</b>.", parse_mode=ParseMode.HTML)
        return

    if data.startswith("zentrygen:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        product_id = int(data.split(":", 1)[1])
        product = db.product(product_id)
        if not product:
            await query.answer("Producto no encontrado", show_alert=True)
            return
        await query.answer()
        context.user_data["flow"] = {"name": "zentry_generate_quantity", "product_id": product_id}
        await query.message.reply_text(
            f"⚡ ¿Cuántas keys de <b>{html.escape(product['name'])}</b> quieres generar?\n"
            "Escribe una cantidad entre <b>1 y 100</b>.",
            parse_mode=ParseMode.HTML,
        )
        return

    if data.startswith("zentryconfirm:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        _, raw_product, raw_quantity = data.split(":")
        product = db.product(int(raw_product))
        quantity = int(raw_quantity)
        if not product or quantity < 1 or quantity > 100:
            await query.answer("Solicitud inválida", show_alert=True)
            return
        await query.answer("Generando keys…")
        await query.edit_message_reply_markup(reply_markup=None)
        status_message = await query.message.reply_text(
            f"⏳ Generando {quantity} keys de {product['duration_days']} días en ZentryAuth…"
        )
        generated: list[str] = []
        failure = ""
        for _ in range(quantity):
            try:
                key = await asyncio.to_thread(
                    zentry.create_license, int(product["duration_days"]), settings.zentry_key_prefix
                )
                generated.append(key)
            except ZentryError as exc:
                failure = str(exc)
                break
        added = duplicates = 0
        if generated:
            added, duplicates = db.add_keys(int(product["id"]), generated)
        result = (
            "⚡ <b>Generación terminada</b>\n"
            f"✅ Creadas en ZentryAuth: <b>{len(generated)}</b>\n"
            f"📦 Guardadas en el inventario: <b>{added}</b>\n"
            f"♻️ Duplicadas omitidas: <b>{duplicates}</b>"
        )
        if failure:
            result += f"\n⚠️ Se detuvo por: {html.escape(failure)}"
        await status_message.edit_text(result, parse_mode=ParseMode.HTML)
        return

    if data.startswith("zentryctl:"):
        if not admin_panel or not can_control_keys(query.from_user.id):
            await query.answer("Solo Admin o Socio VIP", show_alert=True)
            return
        license_key = context.user_data.get("zentry_control_key")
        if not license_key:
            await query.answer("Vuelve a enviar la key", show_alert=True)
            return
        action = data.split(":", 1)[1]
        operations = {
            "info": ("Consultar", zentry.license_info),
            "reset": ("Reset HWID", zentry.reset_hwid),
            "ban": ("Bloquear", zentry.ban_license),
            "unban": ("Desbloquear", zentry.unban_license),
        }
        if action not in operations:
            await query.answer("Acción inválida", show_alert=True)
            return
        label, operation = operations[action]
        await query.answer(f"{label}…")
        try:
            result = await asyncio.to_thread(operation, license_key)
        except ZentryError as exc:
            await query.message.reply_text(f"❌ {html.escape(str(exc))}", parse_mode=ParseMode.HTML)
            return
        if action == "info":
            data_result = result.get("data", result)
            pretty = json.dumps(data_result, ensure_ascii=False, indent=2, default=str)[:3500]
            await query.message.reply_text(
                f"🔎 <b>Estado de la licencia</b>\n<pre>{html.escape(pretty)}</pre>",
                parse_mode=ParseMode.HTML,
            )
        else:
            message = result.get("message") or f"{label} completado"
            await query.message.reply_text(f"✅ {html.escape(str(message))}", parse_mode=ParseMode.HTML)
        return

    if data.startswith("addfile:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        await query.answer()
        product_id = int(data.split(":")[1])
        context.user_data["flow"] = {"name": "product_file", "product_id": product_id}
        await query.message.reply_text("📎 Envía el archivo como documento.")
        return

    if data.startswith("media:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        product_id = int(data.split(":")[1])
        await query.answer()
        keys = InlineKeyboardMarkup([[
            InlineKeyboardButton("🖼️ Agregar foto", callback_data=f"media-photo:{product_id}"),
            InlineKeyboardButton("✨ Sticker 3D", callback_data=f"media-sticker:{product_id}"),
        ]])
        await query.message.reply_text("🎨 Selecciona el tipo de multimedia:", reply_markup=keys)
        return

    if data.startswith("media-photo:") or data.startswith("media-sticker:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        product_id = int(data.rsplit(":", 1)[1])
        is_photo = data.startswith("media-photo:")
        context.user_data["flow"] = {"name": "product_photo" if is_photo else "product_sticker", "product_id": product_id}
        await query.answer()
        await query.message.reply_text(
            "🖼️ Envía la foto del producto." if is_photo else "✨ Envía el sticker de Telegram; puede ser animado o 3D."
        )
        return

    if data.startswith("buy:"):
        if admin_panel:
            await query.answer("Usa el bot de revendedores", show_alert=True)
            return
        if user["role"] not in ("reseller", "admin"):
            await query.answer("Acceso no autorizado", show_alert=True)
            return
        product_id = int(data.split(":")[1])
        p = db.product_for_user(product_id, query.from_user.id)
        if not p or not p["active"] or not p["allowed"]:
            await query.answer("Producto no disponible", show_alert=True)
            return
        await query.answer()
        keys = InlineKeyboardMarkup([
            [emoji_button("✅ Confirmar compra", "confirm_purchase", callback_data=f"confirm:{product_id}", style="success")],
            [InlineKeyboardButton("❌ Cancelar", callback_data="cancel", style="danger")],
        ])
        caption = (
            "💎 <b>RS SYSTEMS · LICENCIA PREMIUM</b>\n\n"
            f"📦 <b>{product_name_html(p)}</b>\n"
            f"💵 Precio socio: <b>{money(p['effective_price_cents'])}</b>\n"
            f"⏳ Duración: <b>{p['duration_days']} días</b>\n"
            f"🔑 Stock disponible: <b>{p['stock']}</b>\n"
            f"📝 {html.escape(p['description']) if p['description'] else 'Entrega automática inmediata'}\n\n"
            "¿Confirmar compra?"
        )
        media = db.product_media(product_id)
        if media and media["sticker_data"]:
            try:
                sticker = io.BytesIO(media["sticker_data"])
                sticker.name = media["sticker_name"] or "product.webp"
                await query.message.reply_sticker(sticker)
            except Exception as exc:
                log.warning("No se pudo mostrar sticker del producto %s: %s", product_id, exc)
        cover, cover_name = product_cover(p, media)
        try:
            cover = await asyncio.to_thread(
                premium_license_card, p["name"],
                [("PRECIO SOCIO", money(p["effective_price_cents"])),
                 ("DURACIÓN", f"{p['duration_days']} días"),
                 ("STOCK", str(p["stock"])),
                 ("ESTADO", "DISPONIBLE" if p["stock"] > 0 else "AGOTADO")],
                cover or randy_cover())
            cover_name = "rs-license-offer.jpg"
            # The graphic already contains price, stock, duration and status.
            # Keep the product description and a short native confirmation.
            caption = (
                f"<b>{product_name_html(p)}</b>\n\n"
                f"{html.escape(p['description']) if p['description'] else 'Entrega automática inmediata'}\n\n"
                "¿Confirmar compra?"
            )
        except Exception as exc:
            log.warning("Premium offer fallback: %s", type(exc).__name__)
        if cover:
            photo = io.BytesIO(cover)
            photo.name = cover_name
            try:
                await query.message.reply_photo(photo, caption=caption, reply_markup=keys, parse_mode=ParseMode.HTML)
            except BadRequest as exc:
                if "emoji" not in str(exc).lower():
                    raise
                photo.seek(0)
                await query.message.reply_photo(photo, caption=caption.replace(product_name_html(p), html.escape(p["name"])),
                                                reply_markup=keys, parse_mode=ParseMode.HTML)
        else:
            try:
                await query.message.reply_text(caption, reply_markup=keys, parse_mode=ParseMode.HTML)
            except BadRequest as exc:
                if "emoji" not in str(exc).lower():
                    raise
                await query.message.reply_text(caption.replace(product_name_html(p), html.escape(p["name"])),
                                               reply_markup=keys, parse_mode=ParseMode.HTML)
        return

    if data.startswith("confirm:"):
        if admin_panel:
            await query.answer("Usa el bot de revendedores", show_alert=True)
            return
        product_id = int(data.split(":")[1])
        await query.answer("Verificando la compra…")
        try:
            if zentry.configured and product_key_mode(product_id) != "manual":
                product = db.product_for_user(product_id, query.from_user.id)
                if not product or not product["active"] or not product["allowed"]:
                    raise ProductRestricted("Producto no disponible para tu cuenta")
                candidate = db.purchase_candidate(product_id)
                if candidate is None:
                    raise OutOfStock("Producto sin stock")
                await asyncio.to_thread(zentry.verify_license_duration,
                                        candidate["secret_value"], int(candidate["duration_days"]))
                sale = db.purchase(query.from_user.id, product_id,
                                   expected_key_id=candidate["id"],
                                   expected_duration_days=candidate["duration_days"])
            else:
                sale = db.purchase(query.from_user.id, product_id)
        except (StoreError, ZentryError) as exc:
            await query.message.reply_text(
                f"❌ {html.escape(str(exc))}\nNo se descontó saldo.", parse_mode=ParseMode.HTML)
            return
        await query.edit_message_reply_markup(reply_markup=None)
        await send_premium_license_receipt(query.message, sale)
        if sale["file"]:
            try:
                stream = io.BytesIO(sale["file"]["file_data"])
                stream.name = sale["file"]["file_name"]
                await query.message.reply_document(stream, caption="📎 Archivo del producto")
            except Exception:
                await query.message.reply_text("⚠️ La key fue entregada, pero el archivo necesita que el Admin lo vuelva a subir.")
        await notify_key_api(sale, query.from_user.id)
        return

    if data == "cancel":
        await query.answer()
        context.user_data.pop("flow", None)
        context.user_data.pop("certificate_pending", None)
        await query.edit_message_reply_markup(reply_markup=None)
        await query.message.reply_text("Compra cancelada.")
        return

    if data.startswith("topup:"):
        if not admin_panel or not is_admin(query.from_user.id):
            await query.answer("Solo Admin", show_alert=True)
            return
        _, action, raw_id = data.split(":")
        topup_id = int(raw_id)
        if action == "approve":
            changed, row = db.approve_topup(topup_id, query.from_user.id)
            message = "✅ Recarga aprobada."
        else:
            changed, row = db.reject_topup(topup_id, query.from_user.id)
            message = "❌ Recarga rechazada."
        if not changed or not row:
            await query.answer("Ya fue procesada", show_alert=True)
            return
        await query.answer()
        await query.edit_message_reply_markup(reply_markup=None)
        await query.message.reply_text(message)
        try:
            await reseller_bot(context).send_message(row["user_id"], f"{message}\nCantidad: {money(row['amount_cents'])}")
        except Exception:
            pass
        return

    await query.answer()


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.clear()
    await send_home(update, context, "Operación cancelada.")


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.exception("Error procesando actualización", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text("⚠️ Ocurrió un error. Intenta nuevamente.")


def build_application(token: str, panel_name: str) -> Application:
    app: Application = ApplicationBuilder().bot(DeveloperBot(token=token)).build()
    app.bot_data["panel"] = panel_name
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("menu", start))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CommandHandler("reset", reset_command))
    app.add_handler(CommandHandler("bankey", ban_key_command))
    app.add_handler(CommandHandler("unbankey", unban_key_command))
    app.add_handler(CommandHandler("keyinfo", key_info_command))
    app.add_handler(CommandHandler("rspremium", rs_premium_menu))
    app.add_handler(CommandHandler("rspprice", rs_price_config))
    app.add_handler(CommandHandler("certprice", certificate_price_command))
    app.add_handler(CommandHandler("miniadmin2test", rs_mini2_test_on))
    app.add_handler(CommandHandler("miniadmin2off", rs_mini2_test_off))
    app.add_handler(CallbackQueryHandler(callback))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, handle_text_menu))
    app.add_error_handler(error_handler)
    return app


def find_provider_order(payload):
    if isinstance(payload, dict):
        if payload.get("order_code"):
            return payload
        for value in payload.values():
            found = find_provider_order(value)
            if found:
                return found
    elif isinstance(payload, list):
        for value in payload:
            found = find_provider_order(value)
            if found:
                return found
    return None


async def process_certificate_webhook(bot, payload: dict) -> None:
    provider = find_provider_order(payload)
    if not provider:
        log.warning("Webhook ChungChi sin order_code")
        return
    order = db.update_certificate_order(str(provider["order_code"]), provider)
    if not order:
        log.warning("Webhook ChungChi para pedido desconocido: %s", provider["order_code"])
        return
    if order["status"] == "completed" and not order["delivered_at"]:
        await deliver_certificate(bot, order)
    elif order["status"] in ("failed", "cancelled"):
        await bot.send_message(
            order["user_id"],
            f"⚠️ El pedido <code>{html.escape(order['provider_order_code'])}</code> terminó como "
            f"<b>{html.escape(order['status'])}</b>. Tu key quedó disponible para reintentar.",
            parse_mode=ParseMode.HTML,
        )


async def certificate_poll_loop(bot, stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        if chungchi.configured:
            rows = db.pending_certificate_orders(limit=20)
            semaphore = asyncio.Semaphore(4)

            async def refresh(row):
                async with semaphore:
                    await refresh_certificate_order(bot, row)

            results = await asyncio.gather(*(refresh(row) for row in rows), return_exceptions=True)
            for result in results:
                if isinstance(result, Exception):
                    log.error("No se pudo consultar un certificado pendiente: %s", result)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=15)
        except asyncio.TimeoutError:
            pass


async def daily_announcement_loop(bot, stop_event: asyncio.Event) -> None:
    new_york = ZoneInfo("America/New_York")
    media_dir = Path(__file__).resolve().parent / "announcement-media"
    while not stop_event.is_set():
        now = datetime.now(new_york)
        due = db.claim_daily_announcements(now.date().isoformat(), now.strftime("%H:%M"))
        for announcement in due:
            sent = failed = 0
            photo = (media_dir / "aimbot-avatar.jpg").read_bytes()
            video = (media_dir / "aimbot-avatar.mp4").read_bytes()
            for target in db.reseller_ids(include_certificates=False):
                try:
                    await bot.send_media_group(target, media=[
                        InputMediaPhoto(io.BytesIO(photo), caption=developer_text(branded_announcement(announcement["body"], caption=True))),
                        InputMediaVideo(io.BytesIO(video)),
                    ])
                    sent += 1
                except Exception as exc:
                    failed += 1
                    log.warning("Anuncio %s no entregado a %s: %s", announcement["send_time"], target, exc)
            log.info("Anuncio %s: %s entregados, %s fallidos", announcement["send_time"], sent, failed)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=30)
        except asyncio.TimeoutError:
            pass



# The catalog only reads reseller-visible metadata. Payments remain in Telegram.
CATALOG_PAGE = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="color-scheme" content="dark"><title>RS SYSTEMS | Private Store</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{color-scheme:dark;--ink:#f0f7ff;--muted:#9bb1d0;--line:#5d91c33b;--blue:#80bdff;--surface:#0b1629}
*{box-sizing:border-box}html{background:#050912}body{margin:0;min-height:100vh;color:var(--ink);font:15px -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;background:radial-gradient(ellipse at 15% 0,#15396488,transparent 44%),radial-gradient(ellipse at 100% 45%,#23477c40,transparent 45%),#050912}
main{max-width:540px;margin:auto;padding:22px 18px calc(28px + env(safe-area-inset-bottom))}button,select{font:inherit}button{cursor:pointer}button:disabled{opacity:.45;cursor:default}button:focus-visible,select:focus-visible{outline:2px solid #b9ddff;outline-offset:4px}
.brand{display:flex;align-items:center;gap:11px;margin:0 0 21px}.logo{width:44px;height:44px;display:grid;place-items:center;border-radius:13px;border:1px solid #9bd1ff8c;background:linear-gradient(145deg,#316699,#0d213f 65%);box-shadow:inset 0 1px 0 #c9e5ff60,0 0 25px #4288f228;font-size:20px;letter-spacing:-2px;font-weight:900;font-style:italic}.brand strong{display:block;font-size:14px;letter-spacing:1.8px}.brand small{display:block;margin-top:4px;font-size:9px;letter-spacing:2.3px;color:#7899bc}.private{margin-left:auto;font:9px ui-monospace,monospace;letter-spacing:.9px;color:#a9d4ff;padding:8px 9px;border:1px solid var(--line);border-radius:8px;background:#13263d80}
.hero{position:relative;overflow:hidden;isolation:isolate;padding:24px 20px 21px;border:1px solid #77aee269;border-radius:24px;background:linear-gradient(125deg,#1c3554b0,#0d1b30 67%);box-shadow:inset 0 1px 0 #dceeff26,0 16px 40px #0005}.hero:before{content:"";position:absolute;z-index:-1;inset:-60% -40% -40% 43%;transform:rotate(-18deg);background:repeating-linear-gradient(135deg,transparent 0 18px,#75c0ff12 19px 20px);mask-image:radial-gradient(ellipse,#000,transparent 70%)}.hero:after{content:"";position:absolute;width:260px;height:260px;right:-130px;top:-143px;border:1px solid #8bc7ff78;border-radius:50%;box-shadow:0 0 0 15px #498bff0b,0 0 38px #77b5ff3c;pointer-events:none}.eyebrow{color:#8cbfff;font:10px ui-monospace,monospace;letter-spacing:2px}.hero h1{font-size:30px;line-height:1.06;letter-spacing:-1.2px;margin:12px 0 10px;max-width:290px}.hero p{font-size:13px;line-height:1.6;color:#b6c8e3;max-width:280px;margin:0}.steps{display:flex;align-items:center;gap:8px;margin-top:20px;padding-top:15px;border-top:1px solid var(--line);font-size:10px;color:#89a3c3}.steps b{color:#c1e1ff}.steps i{height:1px;flex:1;background:var(--line)}
.toolbar{display:flex;align-items:center;justify-content:space-between;margin:23px 2px 11px;gap:10px}.toolbar h2{font-size:13px;margin:0;letter-spacing:.8px}.toolbar small{font-size:11px;color:var(--muted);display:block;margin-top:4px}.refresh{border:1px solid var(--line);border-radius:11px;background:#142641a0;color:#b6d9ff;font-size:12px;padding:10px 12px}.filter{display:flex;align-items:center;justify-content:space-between;margin:0 2px 13px;gap:10px}.filter label{font-size:11px;color:var(--muted)}select{color:#cde5ff;border:1px solid var(--line);background:#101e32;border-radius:9px;padding:7px;font-size:11px;max-width:55%}
.product{position:relative;overflow:hidden;margin:0 0 13px;padding:17px;border:1px solid #5996d46e;border-radius:23px;background:linear-gradient(150deg,#1a2d47 0%,#0c172a 55%,#0b1423);box-shadow:inset 0 1px 0 #dbf1ff20,0 13px 35px #0004;animation:arrive .3s both}.product:before{content:"";position:absolute;top:0;left:18%;right:18%;height:1px;background:linear-gradient(90deg,transparent,#a8dbff,transparent)}.product.sold{border-color:#6679944d}.tagline{display:flex;justify-content:space-between;align-items:center;margin-bottom:13px;font-size:9px;letter-spacing:1.5px;color:#8eafce;font-weight:700}.availability{display:flex;align-items:center;gap:6px;letter-spacing:.3px;color:#a7e2cb;font-size:10px}.availability:before{content:"";width:6px;height:6px;border-radius:50%;background:#80e2b8;box-shadow:0 0 8px #80e2b866}.sold .availability{color:#aebbd0}.sold .availability:before{background:#7b899f;box-shadow:none}
.producthead{display:flex;align-items:center;gap:12px}.symbol{width:58px;height:58px;flex:0 0 58px;display:grid;place-items:center;border:1px solid #76adf583;border-radius:17px;color:#d9eeff;background:linear-gradient(145deg,#3b6aa2,#102541 70%);box-shadow:inset 0 1px 0 #ffffff40,0 7px 20px #0003}.symbol svg{width:32px;height:32px;fill:none;stroke:currentColor;stroke-width:1.5;stroke-linecap:round;stroke-linejoin:round}.name{min-width:0}.name h3{font-size:18px;letter-spacing:-.25px;line-height:1.3;overflow-wrap:anywhere;margin:0 0 5px}.name small{color:#8fabc9;font-size:11px}
.metrics{display:grid;grid-template-columns:1.25fr 1fr 1fr;gap:7px;margin:18px 0 12px}.metric{min-width:0;background:#080f1e90;border:1px solid #426b9b50;border-radius:13px;padding:11px 9px}.metric:first-child{background:linear-gradient(140deg,#1b3b64,#132741);border-color:#74b4ff88}.metric small{display:block;color:#8daaca;font-size:9px;letter-spacing:.7px;margin-bottom:5px}.metric strong{display:block;font-size:20px;line-height:1.1;letter-spacing:-.7px;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}.metric:first-child strong{color:#d2edff}.metric strong em{font-style:normal;font-size:11px;font-weight:600;letter-spacing:0;color:#9fb9d8}
.buy{display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;border:1px solid #86bcffb0;border-radius:13px;padding:13px 15px;background:linear-gradient(115deg,#2c6baf,#214b84 67%,#1e3e65);color:#fff;font-weight:750;box-shadow:inset 0 1px 0 #e5f6ff40,0 7px 20px #0c45864a;transition:transform .15s}.buy:active{transform:scale(.98)}.buy span:last-child{font-size:20px;line-height:1}.status{font-size:12px;line-height:1.6;text-align:center;color:#b0c8e6;margin:12px 0}.status:empty{display:none}.foot{margin:22px 0 4px;display:flex;align-items:center;justify-content:center;gap:7px;font-size:10px;color:#8ba5c4;letter-spacing:.3px}.foot svg{width:13px;height:13px;fill:none;stroke:currentColor;stroke-width:1.5}.legal{text-align:center;color:#667e9c;font-size:10px;line-height:1.6;margin:8px 0}
@keyframes arrive{from{opacity:0;transform:translateY(5px)}to{opacity:1;transform:translateY(0)}}@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}@media(max-width:360px){main{padding-left:12px;padding-right:12px}.product{padding:13px}.metric{padding:9px 7px}.metric strong{font-size:17px}.metric small{font-size:8px}.name h3{font-size:16px}}

/* Crystal / robotic collection: the selected palette changes the entire store. */
:root{--accent:#55b9ff;--accent2:#7f79ff;--rgb:85,185,255;--deep:#174e90;--shine:#d5efff}
:root[data-theme="ruby"]{--accent:#ff5d72;--accent2:#ffb65d;--rgb:255,93,114;--deep:#7c263c;--shine:#ffe1d1}
:root[data-theme="gold"]{--accent:#eab75f;--accent2:#ffe0a3;--rgb:234,183,95;--deep:#664719;--shine:#fff0c7}
:root[data-theme="violet"]{--accent:#b79bff;--accent2:#735cf0;--rgb:183,155,255;--deep:#483285;--shine:#eee3ff}
:root[data-theme="emerald"]{--accent:#49d8bd;--accent2:#75f9c4;--rgb:73,216,189;--deep:#19594e;--shine:#c9fff1}
body{background:radial-gradient(ellipse at 0 0,rgba(var(--rgb),.21),transparent 45%),radial-gradient(ellipse at 100% 45%,rgba(var(--rgb),.10),transparent 55%),#05070d}
main{position:relative}.brand strong{color:var(--shine)}.brand small,.private,.eyebrow{color:var(--accent)}.private{border-color:rgba(var(--rgb),.35);background:rgba(var(--rgb),.07)}.logo{background:#080d15;border-color:var(--accent);overflow:hidden;box-shadow:0 0 20px rgba(var(--rgb),.25)}.logo img{width:100%;height:100%;object-fit:cover}.hero{border-color:rgba(var(--rgb),.58);background:linear-gradient(130deg,rgba(var(--rgb),.14),#0c1120 60%);text-align:center;padding:21px 17px 18px}.hero:after{border-color:rgba(var(--rgb),.45);box-shadow:0 0 25px rgba(var(--rgb),.22)}.hero:before{background:repeating-linear-gradient(135deg,transparent 0 18px,rgba(var(--rgb),.07) 19px 20px)}.hero h1{max-width:none;font:700 28px Georgia,serif;letter-spacing:.2px;margin:13px 0 8px;color:var(--shine)}.hero p{max-width:290px;margin:0 auto}.hero .eyebrow{margin-top:17px;font-size:9px}.hero-art{width:103px;height:103px;position:relative;margin:2px auto 10px;border-radius:50%;padding:6px;border:1px solid rgba(var(--rgb),.25)}.hero-art:before{content:"";position:absolute;inset:-5px;border:2px solid transparent;border-top-color:var(--accent);border-right-color:var(--accent2);border-radius:50%;animation:orbit 12s linear infinite}.hero-art img{width:100%;height:100%;object-fit:cover;border-radius:50%;border:1px solid var(--accent);box-shadow:0 0 17px rgba(var(--rgb),.22)}@keyframes orbit{to{transform:rotate(360deg)}}
.theme-panel{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:13px 0 3px;padding:11px 12px;border:1px solid rgba(var(--rgb),.24);border-radius:15px;background:#0d1420}.theme-label{min-width:0}.theme-label b{display:block;font-size:11px;color:var(--shine);letter-spacing:.5px}.theme-label small{display:block;font-size:10px;color:#9bb1d0;margin-top:3px}.swatches{display:flex;gap:7px}.swatch{width:27px;height:32px;border:0;padding:0;background:transparent;display:grid;place-items:center;border-radius:8px}.swatch:before{content:"";width:18px;height:18px;background:var(--sw);border-radius:50%;box-shadow:0 0 8px var(--sw)}.swatch[aria-pressed="true"]{outline:1px solid var(--accent);background:rgba(var(--rgb),.12)}.swatch[data-color="blue"]{--sw:#55b9ff}.swatch[data-color="ruby"]{--sw:#ff5d72}.swatch[data-color="gold"]{--sw:#eab75f}.swatch[data-color="violet"]{--sw:#b79bff}.swatch[data-color="emerald"]{--sw:#49d8bd}
.product{border-color:rgba(var(--rgb),.52);background:linear-gradient(145deg,rgba(var(--rgb),.13),#0b1220 55%,#080e19);box-shadow:inset 0 1px 0 rgba(var(--rgb),.22),0 10px 24px #0005}.product:before{background:linear-gradient(90deg,transparent,var(--accent),transparent)}.product .symbol{position:relative;overflow:hidden;width:72px;height:72px;flex-basis:72px;background:#0a1019;border-color:rgba(var(--rgb),.6);box-shadow:0 0 16px rgba(var(--rgb),.16)}.symbol img{width:100%;height:100%;object-fit:cover}.product .symbol:after{content:"";position:absolute;inset:0;box-shadow:inset 0 0 12px #0007;pointer-events:none;border-radius:inherit}.tagline,.name small{color:var(--accent)}.metric{border-color:rgba(var(--rgb),.22)}.metric:first-child{background:linear-gradient(145deg,rgba(var(--rgb),.24),#101826);border-color:rgba(var(--rgb),.62)}.metric:first-child strong{color:var(--shine)}.buy{background:linear-gradient(110deg,var(--deep),#182439);border-color:var(--accent);box-shadow:inset 0 1px 0 rgba(var(--rgb),.4),0 5px 20px rgba(var(--rgb),.12);color:var(--shine)}.buy span:last-child{color:var(--accent)}.refresh,select{border-color:rgba(var(--rgb),.34);color:var(--shine)}.steps b,.foot{color:var(--accent)}.foot{letter-spacing:1px}.divider-accent{width:50%;height:1px;margin:14px auto;background:linear-gradient(90deg,transparent,var(--accent),transparent)}@media(max-width:350px){.theme-panel{padding:9px 7px}.swatches{gap:4px}.swatch{width:24px}.product .symbol{width:60px;height:60px;flex-basis:60px}.hero h1{font-size:25px}}@media(prefers-reduced-motion:reduce){.hero-art:before{animation:none}}
/* RS certificate storefront: gold accents, real prices, existing checkout. */
.hero{background-image:linear-gradient(0deg,#050a16 3%,#081325d9 48%,#08132528 100%),var(--rs-art,none)!important;background-size:cover!important;background-position:center 38%!important}.hero .hero-art{background:#081323;box-shadow:0 0 30px #efb44555}.hero .eyebrow{color:#f7ce83}.hero .divider-accent{background:linear-gradient(90deg,transparent,#f4c16b,transparent)}
.hero{background:radial-gradient(ellipse at 80% 15%,#b7793026,transparent 56%),linear-gradient(145deg,#102a50,#060b16 68%);border-color:#c6a15c8c}.hero-art{width:130px;height:130px;border-color:#d9b46580}.hero-art:before{border-top-color:#ffd477;border-right-color:#57baff}.hero h1{color:#fff1cf;font-family:inherit;font-weight:900;letter-spacing:1px}.rs-tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:16px 0}.rs-tabs button{min-width:0;min-height:74px;padding:10px 5px;border-radius:15px;border:1px solid #65afff70;background:linear-gradient(145deg,#19375d,#08101e);color:#eaf5ff;font-size:11px;font-weight:750;box-shadow:inset 0 1px #ffffff30}.rs-tabs button span{display:block;font-size:25px;margin-bottom:5px}.rs-tabs button[aria-pressed=true]{background:linear-gradient(145deg,#533814,#191927);border-color:#ffd175;box-shadow:0 0 14px #ecac4333;color:#ffe3a5}.cert-card{position:relative;padding:19px;border:1px solid #d9ab5c99;border-radius:22px;background:radial-gradient(ellipse at 100% 0,#1569ba42,transparent 58%),linear-gradient(145deg,#111e35,#080d18);box-shadow:inset 0 1px #ffffff26,0 12px 28px #0006}.cert-card h2{margin:9px 0;font-size:23px;letter-spacing:-.5px}.cert-card p{color:#b4c9e3;line-height:1.6;font-size:13px}.cert-bullets{line-height:1.9;color:#e2ecf9;font-size:13px}.cert-price{padding:14px;border:1px solid #e7ba6477;border-radius:14px;background:#392b1870;margin:15px 0}.cert-price small{display:block;color:#e9cd90;font-size:11px}.cert-price strong{display:block;font-size:30px;color:#ffe1a0;margin-top:4px}.cert-gold{width:100%;min-height:46px;padding:12px;border:1px solid #ffe0a0;border-radius:13px;background:linear-gradient(115deg,#9b661b,#543311);color:#fff6d7;font-weight:800;box-shadow:inset 0 1px #ffe6b066,0 6px 22px #c68b212b}.cert-link{display:block;text-decoration:none;text-align:center;margin-top:9px;padding:13px;border:1px solid #6ab6ff70;border-radius:13px;background:#102846;color:#dbeeff;font-weight:700;font-size:13px}.cert-order{margin-top:10px;padding:13px;border:1px solid #73b3ff42;border-radius:15px;background:#0a1526}.cert-order strong{display:block;overflow-wrap:anywhere}.cert-order small{color:#a6bbd8}.cert-status{font-size:12px;color:#b7cce7;line-height:1.5;margin:12px 0}.cert-status:empty{display:none}.rs-tabs button[hidden],[hidden]{display:none!important}

/* RS sapphire certificate studio */
.cert-card{border:1px solid #38a8ff;border-radius:24px;padding:20px;background:radial-gradient(ellipse at 100% 0,#075ec94a,transparent 60%),linear-gradient(150deg,#10294a,#050d1c 70%);box-shadow:0 0 22px #167aff30,inset 0 1px #a7e7ff80;isolation:isolate}
.cert-card h2{color:#eaf7ff;letter-spacing:-.6px;font-size:25px}.cert-card .eyebrow{color:#8bd6ff}
.cert-metrics{display:grid;grid-template-columns:1.25fr 1fr 1fr;gap:8px;margin:18px 0}
.cert-metrics .metric{background:linear-gradient(145deg,#183e6a,#08192f);border:1px solid #4daaff9c;box-shadow:inset 0 1px #b7e5ff55,0 4px 14px #0055ca20}.cert-metrics .metric strong{font-size:clamp(15px,4.2vw,22px);color:#f1f9ff}
.cert-card .cert-gold,.cert-card .cert-link{display:flex;align-items:center;justify-content:center;text-align:center;gap:8px;min-height:48px;padding:13px 10px;border:1px solid #7acaff;border-radius:15px;color:#f5fbff;font-size:14px;font-weight:750;background:linear-gradient(180deg,#2665ad,#0b2854 53%,#1759a2);box-shadow:inset 0 1px 1px #dbf5ff9c,inset 0 -1px 0 #52aaff,0 0 15px #168aff38;transition:transform .15s,filter .15s}
.cert-card .cert-gold:active,.cert-card .cert-link:active{transform:scale(.98);filter:brightness(1.15)}.cert-card .cert-gold:disabled{opacity:.55}
.cert-card .gbox-action{border-color:#7dffc4;background:linear-gradient(180deg,#168955,#075031 55%,#139252);box-shadow:inset 0 1px #c4ffe9a8,0 0 18px #14d67d42;color:#eafff4}
.cert-order{padding:15px;border:1px solid #3f9eff9c;border-radius:19px;background:linear-gradient(145deg,#112c4d,#070f20);box-shadow:inset 0 1px #8acaff44;margin-top:14px}.cert-order>strong{font-size:19px;color:#fff}.cert-order>small{display:block;margin:7px 0 12px;color:#a6d9ff}.cert-order .cert-link{margin-top:8px}
.cert-meta{padding:11px 12px;border:1px solid #386b9e80;border-radius:12px;background:#061427;color:#a9cff6;font-size:12px;overflow-wrap:anywhere;line-height:1.6;margin:8px 0}.cert-flow{display:grid;grid-template-columns:repeat(4,1fr);gap:5px;margin:17px 0 5px}.cert-flow span{padding:9px 3px;border:1px solid #2e6ca480;border-radius:9px;background:#0a213c;text-align:center;color:#a2c8ed;font-size:10px}.cert-flow b{display:block;color:#72c9ff;font-size:15px;margin-bottom:4px}
.rs-tabs button[aria-pressed=true]{border-color:var(--accent);color:#e5f5ff;background:linear-gradient(155deg,#1d4e84,#0a1629);box-shadow:0 0 14px #007bff44}
</style></head><body><main>
<header class="brand"><div class="logo"><img src="data:image/webp;base64,UklGRtgJAABXRUJQVlA4IMwJAACQJgCdASpgAGAAPuVip1ApJiOiur1dUSAciWQAwcRkbbBCPgKr/ebPxSxR8xfyqQscX9s0azJHgBOv/IH7P0ArPHVT8I+wBwO1AfxY9CH2H7B26zftU8IkrgHbaeJt/IeBStYtdnYsGpIcGztkYBsITXRDZnnoU5aPajfvoHLgotNQi7D/TcEDPDqO5YGtVeFK1DYcAsEqAZp4SA2EZVFd/TypEjqD2GG4wGvFeUkAtpff5EPtatHlJC5zhUxIy6pCuavkHRKAAeOD2rZM1Pc4ARZfrdfr6QAUu6Qti2czWXZHWKTAyqZC86yq12f9o+1di7Fr6lZ4NEmYZd3zrQNemWFXz33gGIV0RLVPgZHLg0NOFYGR6nc6Ee+pDyt+eKhImjlN6tPtcAIkLwteG3/k+guh0AxXxu0MxX6aAAD++9o/JNqVvNeM//Drr4rQFVS8JjGqQG6Xz/Cy6ej1oYRRVhSKBnBMd3xJ1PE0Ml3DE9Yj4R4ehwUZBO2/94QKnSDjL80rBUqPNzbDdHa6s8Zx9iVfZfjo2mO+MgSH3NIBYs2x6MXNq/IXAQQwKA5+zDrTBggXJxjivzrFeWklwbB7EfxKjvJ+GPjHgLz0iwpbdn+56VIIGtn5uAWd+taAtBRNPb1+vTxhKaVpVCgg8ptEe7GQMmCZ7nrABa+5a1gkob2G8ZAHAVrRjqPr365xLvJ/+oMzXpa7wzrFWlk0see2MVgYUS7EgyZwwwiECAZ5rr2jXVxRLJFc5u7TfEEtjUILrmlrSVtQw7C53vBALtxLCTCcKl253z4e3P1IfW036Nj/KmqE8PrBDdTXfzpq+fhwA1OPbRGGhWi/5ZPdYM285uywk7/RyZoOvj8TWEeQqnQM3ggDpKlnElBsbAf995P3RfvfafUHIg2028ez7e6mYstJLLpcXV7b686/+W+HJOk2lkHoViR2Bqh1sY4A60Ubw6Tdb8f8RRRirRpSzkyCzSoWr2S0wPt1PGJ1zUTQRivm9JxXhEaxfylijP7prS5/ODJpn/VhLiScPDww3BddNO8wxT49SztwoKC1HOuMFzSr4Fgwi4L1YCvh/e2HYXGSmQw1uO273SkoJQC1mu9QqrueoYBUws2vov4qeW9agiGmRq7pg/bpjsvt/WS71pxLN0SOm/PbW6wys8UiknhKHcUFHFiXH2X4oxlrTajHxnSPAj1KKg1Zd6OgNsJ6P+Qe3urRxBymsTw9OcSj4OKM17EgATebjA1H0N8wXN+LprF3Tg2zy4Zi8E7ItpwLUGqhgP4iBy/9xZz6qFYvK80E7Zm4jFSvIcpy0C9/pmr0dg+afvvi7f1mbQDp0etk3FwlVandYREeNUHIjjS7NN/JimjERoL6NJ1cl0OvoTiqI/SMzux+rLQKnMWDcuSPvZoiTc8XH+DgdTn4jMum5q54/XhK4JmTF6o8cyA6qTW801+IdHedshXK8OPO8/KywCvHCxQZmeu4POh5eKAgCibxypMPr/5vT/M5dK/VI/TBxf5z8TEWdiuU7/W02JaLLobTY6XmxsFxQBxYmGqNdmitnO8W34tyrvvtQmAT3qdm/hMpOROEcwu+yAAf3ymn7fhKG9HFcvqqXVUSWss+rapHsgH/2N0uxOSqbL6UtAzB8hh8bbhqjA5f7T01h6v04nRkFXazi/OmOAu/2lxZskdkU2qdkEiZc6UoEYDhCJlwZKSymvDIBmEAqCisoepRfAkwj0F2v6HUiT4BAfz/AHQR3yPPmk7u69ArzM6ck8un/ugzYu3xmLbdyXcRwmkcqAF6f+LTDu8RxGhiDWiqjNdQWySCdWtVSdmsRg47znBhJkmdN19q0thEVthot+PIFMr+waDIwvTOHZhk5F1Twj49La2ovRohYP0Es25W/4BvhTt0pDAL/+wr/mVfkS9qHNA9MtdkjkYo3gKODIt5jLjiZ5h2a+SMUxU6qiIR216HU/P8yOBMVnw6U69B5umsZMII9g7qeAaVF8y/x/y7E4uS6WbEFQm9kHCJ59T13o7/9YL77G8Cf7mI34BxEStahmRSujsUFTNB7LBuzi5Sq7FjFvI8fEYjXVOqAr15bNzM/OFlczqfqLXEXpIKNDThPAQH1Z98vL7Wbh0/l5n1tFOEWWsY6zwwkxsBfeowj/oRq+kk84Uyr1Qf2Fqb3wNs1YYbBCPchb/k0pyr1LzA0dXsDGVXs/maD7Ftp5YLBa8BStHyBuroaTtN+u8nnUOcxs7fZsbPAOL0HXcIFuYL+RhQr1xAjrnON/QKc9V7mu885XeWNNVMX3tB+9e2csVpcVjplkAOXfXEIdJRug7ZBK646AjBDxVqfrUmepaJlRdK0cec+TpKLwrn5Zpc0ytwWykf9Zjzo7QiNDpemk4eRrba6V+La06yIe6vzY7TO1hr5o5Jv2D4cVlRIPzGNn2u0aVw6rB0kxDLWU3uwJrs028VrEx0Xv1BAMd9mZE4U2h+yfwuyXhm2IyQbDlGXiZkp9O/rJPSkSeyoor/UkToLyh1E0LqI2msorGP083xVOiFiTF4gmu4rhpOAJs4yZBui25gVafa96jH3KFwVc/K6xBQFNEYUdWyrf0UXum7ioEbIpcdkmPxl/VVhhmPqYwk1sL6Hz4HIPKa9G2HWVQOWf7Hl/EvnmoRkqeyOvcXw809RcDh0z+7j91aHVNWDtU/gxDleB89cNnjoDdanMaLnlr1uRhhhPgfzCiNm55EX+IFM9L3X1Ufu5d3M1uctcRN0r8pac3PWwZJubyw9MlLgIzXAZJzVn/t24c2X/rYCLeQa5C0Tu8ApO+ToetfDd6mObJL4S4+Ph4eQIXXjK8TXayd1zd4anrvqDVL7KkLMvFzw3RzuMfBCCSQFQrd6EWIUL81uRyxL8Ll6ExynwR3D9MdkTqec7+W4a5tInZYhm5Cy/oFfKPyHMg9yS3uQNarqn05S2UvnhcCqNKAHJhIAy+n/NnelDTzz+kNqVxDXbbMuPAv0+LERH9oxuvW6/Ua4ujGcJSwsuRZX8qj5lRlRw6TzEv/cmL0TwZep7NApyVZvM9PN7Be9qGWafYgrgzCEQ+LNMLdTZhFqgb+U4fmjErrr1MnlM5WYSIncV+0im2O/+DaWYW1k0o0HsrYBV9uMPSTEiRIVt2Aoq/ApXKS0XXVaNyRgA9DbcQMS0zXNjwZRcUYBegGR1+rIrOhZlQheUErB4poT8JmNZr/pps1tscYKvtRuAEcfrbk0NK4pRl/s0AdAXiJrEpmS5GO7jpIOwEv6/20Ok9KEHMBnGPjb/bpOlCMYojJuNnBUxkuonpEj3dUdTfQstHLAFhyAYArYKAj0G8qTnoV6oUEAAA=" alt="RS"></div><div><strong>RS SYSTEMS</strong><small>LICENSE DIVISION</small></div><span class="private">PRIVATE STORE</span></header>
<section class="hero"><div class="hero-art"><img src="data:image/webp;base64,UklGRtgJAABXRUJQVlA4IMwJAACQJgCdASpgAGAAPuVip1ApJiOiur1dUSAciWQAwcRkbbBCPgKr/ebPxSxR8xfyqQscX9s0azJHgBOv/IH7P0ArPHVT8I+wBwO1AfxY9CH2H7B26zftU8IkrgHbaeJt/IeBStYtdnYsGpIcGztkYBsITXRDZnnoU5aPajfvoHLgotNQi7D/TcEDPDqO5YGtVeFK1DYcAsEqAZp4SA2EZVFd/TypEjqD2GG4wGvFeUkAtpff5EPtatHlJC5zhUxIy6pCuavkHRKAAeOD2rZM1Pc4ARZfrdfr6QAUu6Qti2czWXZHWKTAyqZC86yq12f9o+1di7Fr6lZ4NEmYZd3zrQNemWFXz33gGIV0RLVPgZHLg0NOFYGR6nc6Ee+pDyt+eKhImjlN6tPtcAIkLwteG3/k+guh0AxXxu0MxX6aAAD++9o/JNqVvNeM//Drr4rQFVS8JjGqQG6Xz/Cy6ej1oYRRVhSKBnBMd3xJ1PE0Ml3DE9Yj4R4ehwUZBO2/94QKnSDjL80rBUqPNzbDdHa6s8Zx9iVfZfjo2mO+MgSH3NIBYs2x6MXNq/IXAQQwKA5+zDrTBggXJxjivzrFeWklwbB7EfxKjvJ+GPjHgLz0iwpbdn+56VIIGtn5uAWd+taAtBRNPb1+vTxhKaVpVCgg8ptEe7GQMmCZ7nrABa+5a1gkob2G8ZAHAVrRjqPr365xLvJ/+oMzXpa7wzrFWlk0see2MVgYUS7EgyZwwwiECAZ5rr2jXVxRLJFc5u7TfEEtjUILrmlrSVtQw7C53vBALtxLCTCcKl253z4e3P1IfW036Nj/KmqE8PrBDdTXfzpq+fhwA1OPbRGGhWi/5ZPdYM285uywk7/RyZoOvj8TWEeQqnQM3ggDpKlnElBsbAf995P3RfvfafUHIg2028ez7e6mYstJLLpcXV7b686/+W+HJOk2lkHoViR2Bqh1sY4A60Ubw6Tdb8f8RRRirRpSzkyCzSoWr2S0wPt1PGJ1zUTQRivm9JxXhEaxfylijP7prS5/ODJpn/VhLiScPDww3BddNO8wxT49SztwoKC1HOuMFzSr4Fgwi4L1YCvh/e2HYXGSmQw1uO273SkoJQC1mu9QqrueoYBUws2vov4qeW9agiGmRq7pg/bpjsvt/WS71pxLN0SOm/PbW6wys8UiknhKHcUFHFiXH2X4oxlrTajHxnSPAj1KKg1Zd6OgNsJ6P+Qe3urRxBymsTw9OcSj4OKM17EgATebjA1H0N8wXN+LprF3Tg2zy4Zi8E7ItpwLUGqhgP4iBy/9xZz6qFYvK80E7Zm4jFSvIcpy0C9/pmr0dg+afvvi7f1mbQDp0etk3FwlVandYREeNUHIjjS7NN/JimjERoL6NJ1cl0OvoTiqI/SMzux+rLQKnMWDcuSPvZoiTc8XH+DgdTn4jMum5q54/XhK4JmTF6o8cyA6qTW801+IdHedshXK8OPO8/KywCvHCxQZmeu4POh5eKAgCibxypMPr/5vT/M5dK/VI/TBxf5z8TEWdiuU7/W02JaLLobTY6XmxsFxQBxYmGqNdmitnO8W34tyrvvtQmAT3qdm/hMpOROEcwu+yAAf3ymn7fhKG9HFcvqqXVUSWss+rapHsgH/2N0uxOSqbL6UtAzB8hh8bbhqjA5f7T01h6v04nRkFXazi/OmOAu/2lxZskdkU2qdkEiZc6UoEYDhCJlwZKSymvDIBmEAqCisoepRfAkwj0F2v6HUiT4BAfz/AHQR3yPPmk7u69ArzM6ck8un/ugzYu3xmLbdyXcRwmkcqAF6f+LTDu8RxGhiDWiqjNdQWySCdWtVSdmsRg47znBhJkmdN19q0thEVthot+PIFMr+waDIwvTOHZhk5F1Twj49La2ovRohYP0Es25W/4BvhTt0pDAL/+wr/mVfkS9qHNA9MtdkjkYo3gKODIt5jLjiZ5h2a+SMUxU6qiIR216HU/P8yOBMVnw6U69B5umsZMII9g7qeAaVF8y/x/y7E4uS6WbEFQm9kHCJ59T13o7/9YL77G8Cf7mI34BxEStahmRSujsUFTNB7LBuzi5Sq7FjFvI8fEYjXVOqAr15bNzM/OFlczqfqLXEXpIKNDThPAQH1Z98vL7Wbh0/l5n1tFOEWWsY6zwwkxsBfeowj/oRq+kk84Uyr1Qf2Fqb3wNs1YYbBCPchb/k0pyr1LzA0dXsDGVXs/maD7Ftp5YLBa8BStHyBuroaTtN+u8nnUOcxs7fZsbPAOL0HXcIFuYL+RhQr1xAjrnON/QKc9V7mu885XeWNNVMX3tB+9e2csVpcVjplkAOXfXEIdJRug7ZBK646AjBDxVqfrUmepaJlRdK0cec+TpKLwrn5Zpc0ytwWykf9Zjzo7QiNDpemk4eRrba6V+La06yIe6vzY7TO1hr5o5Jv2D4cVlRIPzGNn2u0aVw6rB0kxDLWU3uwJrs028VrEx0Xv1BAMd9mZE4U2h+yfwuyXhm2IyQbDlGXiZkp9O/rJPSkSeyoor/UkToLyh1E0LqI2msorGP083xVOiFiTF4gmu4rhpOAJs4yZBui25gVafa96jH3KFwVc/K6xBQFNEYUdWyrf0UXum7ioEbIpcdkmPxl/VVhhmPqYwk1sL6Hz4HIPKa9G2HWVQOWf7Hl/EvnmoRkqeyOvcXw809RcDh0z+7j91aHVNWDtU/gxDleB89cNnjoDdanMaLnlr1uRhhhPgfzCiNm55EX+IFM9L3X1Ufu5d3M1uctcRN0r8pac3PWwZJubyw9MlLgIzXAZJzVn/t24c2X/rYCLeQa5C0Tu8ApO+ToetfDd6mObJL4S4+Ph4eQIXXjK8TXayd1zd4anrvqDVL7KkLMvFzw3RzuMfBCCSQFQrd6EWIUL81uRyxL8Ll6ExynwR3D9MdkTqec7+W4a5tInZYhm5Cy/oFfKPyHMg9yS3uQNarqn05S2UvnhcCqNKAHJhIAy+n/NnelDTzz+kNqVxDXbbMuPAv0+LERH9oxuvW6/Ua4ujGcJSwsuRZX8qj5lRlRw6TzEv/cmL0TwZep7NApyVZvM9PN7Be9qGWafYgrgzCEQ+LNMLdTZhFqgb+U4fmjErrr1MnlM5WYSIncV+0im2O/+DaWYW1k0o0HsrYBV9uMPSTEiRIVt2Aoq/ApXKS0XXVaNyRgA9DbcQMS0zXNjwZRcUYBegGR1+rIrOhZlQheUErB4poT8JmNZr/pps1tscYKvtRuAEcfrbk0NK4pRl/s0AdAXiJrEpmS5GO7jpIOwEv6/20Ok9KEHMBnGPjb/bpOlCMYojJuNnBUxkuonpEj3dUdTfQstHLAFhyAYArYKAj0G8qTnoV6oUEAAA=" alt="Logo Randy Mod Store"></div><div class="eyebrow">CRYSTAL / ROBOTIC</div><h1>RS SYSTEMS</h1><div class="divider-accent"></div><p>PRIVATE LICENSE &amp; CERTIFICATE STORE</p><div class="steps"><b>01 Seleccionar</b><i></i><span>02 Confirmar</span><i></i><span>03 Recibir</span></div></section>
<section class="theme-panel" aria-label="Personalizar color"><div class="theme-label"><b>ESTILO CRYSTAL</b><small id="theme-name">Azul zafiro</small></div><div class="swatches"><button type="button" class="swatch" data-color="blue" aria-label="Azul zafiro" aria-pressed="true"></button><button type="button" class="swatch" data-color="ruby" aria-label="Rojo rubí" aria-pressed="false"></button><button type="button" class="swatch" data-color="gold" aria-label="Oro" aria-pressed="false"></button><button type="button" class="swatch" data-color="violet" aria-label="Violeta" aria-pressed="false"></button><button type="button" class="swatch" data-color="emerald" aria-label="Esmeralda" aria-pressed="false"></button></div></section>
<nav class="rs-tabs" aria-label="Tienda"><button type="button" id="tab-keys" aria-pressed="true"><span>◇</span>Keys / Licencias</button><button type="button" id="tab-cert" aria-pressed="false" hidden><span>♛</span>Certificados iOS</button><button type="button" id="tab-orders" aria-pressed="false" hidden><span>▣</span>Mis certificados</button></nav>
<section id="cert-panel" hidden><article class="cert-card"><div class="eyebrow">RS SYSTEMS / PRIVATE CERTIFICATE</div><h2>Certificado iOS Premium</h2><p>Tu certificado, tus archivos, tu dispositivo.</p><div class="cert-bullets">✓ P12 + MobileProvision<br>✓ Validez: 12 meses<br>✓ Garantía de la tienda: 50 días<br>✓ Entrega privada en ZIP<br>✓ Firma e instalación de GBox desde Mis certificados</div><div class="cert-metrics"><div class="metric"><small>TU PRECIO</small><strong id="cert-price">…</strong></div><div class="metric"><small>VALIDEZ</small><strong>12 meses</strong></div><div class="metric"><small>GARANTÍA</small><strong>50 días</strong></div></div><button class="cert-gold" type="button" id="cert-buy" disabled>Comprar certificado</button><button class="cert-link" style="width:100%" type="button" id="cert-udid">Obtener mi UDID ↗</button><div class="cert-flow"><span><b>01</b>Compra</span><span><b>02</b>Registro</span><span><b>03</b>Entrega</span><span><b>04</b>GBox</span></div><p>Confirma la compra y registra tu dispositivo en Telegram.</p><div id="cert-status" class="cert-status" role="status"></div></article></section>
<section id="cert-orders" hidden><article class="cert-card"><div class="eyebrow">PRIVATE DELIVERY</div><h2>Mis certificados</h2><p>Consulta tus pedidos y abre tu entrega privada.</p><button class="cert-link" style="width:100%" type="button" id="cert-refresh">Actualizar pedidos</button><div id="cert-order-list"></div><div id="cert-order-status" class="cert-status" role="status"></div></article></section>
<section id="keys-panel"><div class="toolbar"><div><h2>LICENCIAS</h2><small id="count">Catálogo personalizado</small></div><button id="refresh" class="refresh" type="button">↻ Actualizar</button></div>
<div class="filter"><label for="sort">Ordenar catálogo</label><select id="sort"><option value="default">Predeterminado</option><option value="price">Menor precio</option><option value="days">Mayor duración</option><option value="stock">Mayor stock</option></select></div>
<div id="status" class="status" role="status">Cargando catálogo seguro…</div><section id="products" aria-label="Productos"></section></section>
<div class="foot"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 5v2"/></svg> ACCESO PRIVADO · RANDY MOD RS</div><p class="legal">Precios por socio · Stock en tiempo real<br>La compra se confirma en Telegram.</p>
</main><script>
"use strict";
const tg=window.Telegram && window.Telegram.WebApp;
const status=document.getElementById("status"),list=document.getElementById("products"),refresh=document.getElementById("refresh"),sort=document.getElementById("sort"),count=document.getElementById("count");
let busy=false,items=[];
const themes={blue:"Azul zafiro",ruby:"Rojo rubí",gold:"Oro",violet:"Violeta",emerald:"Esmeralda"};
function setTheme(key){if(!Object.prototype.hasOwnProperty.call(themes,key))key="blue";document.documentElement.dataset.theme=key;document.getElementById("theme-name").textContent=themes[key];for(const b of document.querySelectorAll(".swatch"))b.setAttribute("aria-pressed",String(b.dataset.color===key));try{localStorage.setItem("rs.catalog.theme.v1",key);}catch(e){}}
let savedTheme="blue";try{savedTheme=localStorage.getItem("rs.catalog.theme.v1")||"blue";}catch(e){}setTheme(savedTheme);
for(const b of document.querySelectorAll(".swatch"))b.addEventListener("click",()=>setTheme(b.dataset.color));
const art={polo:"data:image/webp;base64,UklGRrwDAABXRUJQVlA4ILADAACwGACdASpgAGAAPuFcpk2opSOiMBOdURAcCWkACxYIGro9Xf3+WsQnbnp0BU2YinU60q+kf+PfJTjZW7uAkY+H/DRoXgLaHX/0TZ/vrq9j26LHZ0lQeRHgXJq7mcawEClcx3TGE+BB6x2RqEYnhrJHBur0+5EbtAaHkJFRQJIe2T7fOw2Ls4LY6WLh211VxcEnfVHo+rveQGW3U7t3EFGjRAj6juIV1fooyIU6h9jHGtZFkF7hfrpTrEXLtJGQzw3SAS2ZqrCF/LZxIrNUAAD+9CPeay/70afsBVNjgPJg5mB/8owUBgc+cLlscT2rmZQhHFlDe1DxvfMPLuzNPF5AQhdUSz5sxMv7AlUpkRj5uA0eGPoqzv9CXobqfriumRn805uIgAgxY5NaXanlTtkL+vUvquJik1FCMbG601P043z0tmLhfHGe8oGo0OH7Cy2DJ+v8ughgW4zjpH9Y9qrbidg8luRpM6qstLpPyJH0yHtRi9/JbOwRhrv5JlmeTsabvkH/7HCcpSY9By7uq8SdOihUR7Sr/FO/dUNW0AjlTM5AdpVog/kOx8/sLmZ0hLpehebPeHmhLynFALCZc3ZrxvpMyn4bUPRU8qZmvSj2KGuUkRuubDlxk/coC+r4G4TrrhbP6ZYJdtXZ+IJrB6qi7TVFGnBh9a0d1H1RL23UucfbzGyHgZT6HF8RodJ2LZ4qs1Fiapk404uMaBmIplJ9ggq0BICIF4K3l3N7mN8ti5eCjufWmRV7Sb4uPtrBmI8lz8a0tLhH3Tzf1UP2eT93V3VOPWzFt64T0qu3eFRLCb334LwydbcmJpXHGYkh6utjAE6sR2S8IThZb3I6nb8VzZtGuqRBTmZXKauU5b4GjjMhhE3CwdaP8nS2/UEirTrIjKA04DoNbAFLSY/Sv+thl6CUosjdEXUsGs7yNOMkmb83MDooIGgW1dn91RQwIPA8IPxchZ69zFlfO4jliKT6qvf49IfxLmfZsXBhedVi4qC7Vrd93D6hGNz0q7pO2AONmx3x7F8ao7LI+UxrV95jZQqJ6UWERebxpyMTVADDEICCgM7e9+0YJmMy02YiiUXYMhBMJQTMBBEUPc8MVKaBi0wsrlyeLFyBjt5tHaM7PoMCnGRmgsiiOUpj2m46BxJEe69wCobqgtnv+SZNvA73dD3ROv9wQRxbMEv65AEk2IKA68o18MizxBzOmtVjLCmRsMGQ5ODX9arRmiam+3+mlCSxYHYxGM3MIgOVt7wwAA==",eye:"data:image/webp;base64,UklGRpQEAABXRUJQVlA4IIgEAABQGACdASpgAGAAPt1aok2opSMiNVit+RAbiWkAFHv042IHb+9OYJqUmqE1R3aZkQ8fxMkt6k9ctjsxZDjZ4KYtaBOkLTY388VLdYaET+oNaG75EEUQAFludyVrL70TlGBj3qeA58sRXx2Rlr8HrSZpD9xbQ5dPx2D8SjkPULeeIagrGdurzzRKBbiCXehRWYjSImLqZApdq1rU98Cgs7xNwycuFbqpHVs8RH1XZVY+jG/63/e2LNVgTIzZH0RgA3GkmmfbVCVzRyzAAAD+8gO6kRgFzJ/2Uy/Xh6D8432XittKfttjr88EkadVr7uIM3Tz/f5qF6zr00OqieunF1Sd2tulYTx/31pmvNjDrZKMum7rVoDotgxaNTMPcWvyATqbJn/a9KTJ7NBOoXVUGl9QOFyELyCdeweopMQIFiQCNBRi9zuJjqNwsvSimCc2AUIAXm7IkhvTCAZVt4cjOFsjYGJw5ApS4GsoMZVAAV7cDpdVY6fi9zOxQR/zqLUuK9ThIodrv/WusSfWwimme0C55OLSIR9RtTJ72b+xsk5jR/aRXf5051FgytVLZsguXggM3IZh0KIQWmog6zjOQcsqS96F7vR64h2P6MUkKucL5TsWhNfhy+uOv9RK80AIox4CACAJZmWSwi6PjbN7jzIx2P4LyVts6TxTpXEvI3S7DpGf3dqQpmKKOLzRf6ZsZg8rLHxaj2jEmxcagBIXc74HP/SLA/TUKtm4MMoAOzqRevxsCqRaEhS2gb6dl/lmEtNkb58ufQMT7yBY2c+6nHc4jNVJHzdZ3XvsxX7rWZ4DtPmJUEFMqnteGKe9yJ+mwQ7kQsqZUl+jwco5C1twt39HPbv4kUyvTl3h31phpkjMcTyihDwoA1eP87VI55nsc714uSdiu4P/E5o63tW52FJKNse+graYvKicnKBEm3GF9xI/RD/mdEeTt4nh6OpXnyiHdmSLDD6lACwJhqAmZj/SU2LDaf8lNsBMCnUKm4BzEGEEBFP325BIW0UjXtHWzVpJDLySPq6y0rfv5DZSih+JeflSachotExXAFuBrfw0gcKZcGRdKpzFDSf7Z/5fXSha73vRXrSsP8O2mA4YmJMXIg2WL68n+rVSM0GC1K+yfe/m9xquiVxp50A3CrLheEnzmDi0+Rn8YiIK95Aa1agaycIlbft6p0i8lOzpPxQ+kBAJ5RSa57Qp1jMbC6Y6iDaxTpq59dvyf2hVgCvwvi8ECVFOzlVlnuIUTuxrPalEf9nYkTws3yEkJNGYPcUtTyHIv68SJOiMCu6La7Q19B4EMi02/ZMcAQGWtovkD6jbS5JCcu71ZFd+TEqPk3xMQqjmahVhU4TA30HpYz+y9uWQrXjifUizPW+SQRlfUPobqdZUQdfRpkcIsDgmGifouQk3aJR0QRLQKITSkBXBC7tjLg9G6/fU31z0I6MX1Z20Zpwjn0AE541dXHYU5/LVscYwKXLmxaW+opptHw9njIpjTWhsLpOkQLYKlDH3HF0q0Go3Ru1wAx8W+2Hz09mAoySpzPAk7IwAAA=="};
function productArt(name){const s=String(name).toLowerCase();let source=s.includes("26-27")||s.includes("27.2.1")?art.eye:s.includes("external ios")?art.polo:null;if(!source)return icon(/ios/i.test(name));const wrap=node("div","symbol"),img=node("img","");img.alt="";img.src=source;img.addEventListener("error",()=>wrap.replaceChildren(icon(/ios/i.test(name))),{once:true});wrap.append(img);return wrap;}

if(tg){tg.ready();tg.expand();}const rsLogo=document.querySelector(".hero-art img");if(rsLogo)document.querySelector(".hero").style.setProperty("--rs-art","url("+rsLogo.src+")");
function node(tag,cls,value){const n=document.createElement(tag);if(cls)n.className=cls;if(value!==undefined)n.textContent=value;return n;}
function dollars(cents){return "$"+(cents/100).toFixed(2);}
function icon(isIos){const wrap=node("div","symbol");wrap.setAttribute("aria-hidden","true");const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");svg.setAttribute("viewBox","0 0 32 32");const shapes=isIos?[["rect",{x:9,y:3,width:14,height:26,rx:4}],["path",{d:"M13 7h6m-5 18h4"}]]:[["circle",{cx:16,cy:16,r:12}],["circle",{cx:16,cy:16,r:7}],["circle",{cx:16,cy:16,r:2}],["path",{d:"M16 1v5m0 20v5M1 16h5m20 0h5"}]];for(const [tag,attrs] of shapes){const el=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const [key,val] of Object.entries(attrs))el.setAttribute(key,val);svg.append(el);}wrap.append(svg);return wrap;}
function metric(label,value,unit){const m=node("div","metric"),v=node("strong","",value);if(unit)v.append(node("em",""," "+unit));m.append(node("small","",label),v);return m;}
async function call(path,data){const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},cache:"no-store",body:JSON.stringify(Object.assign({init_data:tg.initData},data))});if(!r.ok)throw new Error(r.status===403?"Abre el catálogo desde tu bot con una cuenta autorizada.":r.status===409?"El producto ya no está disponible. Actualiza el catálogo.":"No se pudo completar la solicitud. Intenta nuevamente.");return r.json();}
async function select(product,button){if(busy)return;busy=true;button.disabled=true;refresh.disabled=true;sort.disabled=true;const label=button.firstElementChild;label.textContent="Preparando compra…";status.textContent="Enviando confirmación a Telegram…";try{await call("/catalog/select",{product_id:product.id});label.textContent="Confirma en Telegram";status.textContent="Confirma tu compra en el chat.";tg.close();}catch(e){status.textContent=e.message;label.textContent="Seleccionar licencia";busy=false;button.disabled=false;refresh.disabled=false;sort.disabled=false;}}
function render(){const products=items.slice();if(sort.value==="price")products.sort((a,b)=>a.price_cents-b.price_cents);else if(sort.value==="days")products.sort((a,b)=>b.duration_days-a.duration_days);else if(sort.value==="stock")products.sort((a,b)=>b.stock-a.stock);list.replaceChildren();count.textContent=products.length+" productos · "+products.filter(p=>p.stock>0).length+" disponibles";for(const p of products){const card=node("article","product"+(p.stock<1?" sold":""));const top=node("div","tagline");top.append(node("span","","LICENCIA DIGITAL"),node("span","availability",p.stock>0?"Disponible":"Agotado"));const head=node("div","producthead"),name=node("div","name");name.append(node("h3","",p.name),node("small","","RS SYSTEMS / PRIVATE LICENSE"));head.append(productArt(p.name),name);const metrics=node("div","metrics");metrics.append(metric("DURACIÓN",p.duration_days,"días"),metric("PRECIO",dollars(p.price_cents)),metric("STOCK",p.stock));const button=node("button","buy");button.type="button";button.disabled=p.stock<1;button.append(node("span","",p.stock>0?"Seleccionar licencia":"Sin existencias"),node("span","","›"));button.addEventListener("click",()=>select(p,button));card.append(top,head,metrics,button);list.append(card);}}
async function load(){if(busy)return;busy=true;refresh.disabled=true;sort.disabled=true;status.textContent="Actualizando catálogo…";try{if(!tg||!tg.initData)throw new Error("Abre esta Mini App desde el bot de Telegram.");const d=await call("/catalog/api",{});items=d.products;setupCertificates(d.certificate);render();status.textContent=items.length?"":"No hay productos disponibles para tu cuenta.";}catch(e){items=[];render();status.textContent=e.message;}finally{busy=false;refresh.disabled=false;sort.disabled=false;}}
const certPanel=document.getElementById("cert-panel"),ordersPanel=document.getElementById("cert-orders"),keysPanel=document.getElementById("keys-panel"),certBuy=document.getElementById("cert-buy"),certStatus=document.getElementById("cert-status"),orderStatus=document.getElementById("cert-order-status");
const tabs=[document.getElementById("tab-keys"),document.getElementById("tab-cert"),document.getElementById("tab-orders")];
function switchTab(index){[keysPanel,certPanel,ordersPanel].forEach((p,i)=>p.hidden=i!==index);tabs.forEach((b,i)=>b.setAttribute("aria-pressed",String(i===index)));if(index===2)loadCertificates();}
tabs.forEach((b,i)=>b.addEventListener("click",()=>switchTab(i)));
function setupCertificates(cert){tabs[1].hidden=tabs[2].hidden=!cert;if(!cert){switchTab(0);return;}document.getElementById("cert-price").textContent=dollars(cert.price_cents);certBuy.disabled=!cert.configured;certStatus.textContent=cert.configured?"":"Certificados temporalmente no disponibles.";const requested=new URLSearchParams(location.search).get("view");if(requested==="certificates")switchTab(1);if(requested==="orders")switchTab(2);}
certBuy.addEventListener("click",async()=>{if(certBuy.disabled)return;certBuy.disabled=true;certStatus.textContent="Verificando disponibilidad…";try{await call("/catalog/certificate",{});certStatus.textContent="Confirma la compra en Telegram.";tg.close();}catch(e){certStatus.textContent=e.message;certBuy.disabled=false;}});
document.getElementById("cert-udid").addEventListener("click",async(e)=>{const b=e.currentTarget;b.disabled=true;try{const d=await call("/catalog/udid",{});tg.openLink(d.url,{try_instant_view:false});}catch(err){certStatus.textContent=err.message;}finally{b.disabled=false;}});
function deliveryLink(label,url){const a=node("a","cert-link",label);a.href=url;a.addEventListener("click",e=>{e.preventDefault();tg.openLink(url,{try_instant_view:false});});return a;}
let orderLoading=false;
async function loadCertificates(){if(orderLoading)return;orderLoading=true;const box=document.getElementById("cert-order-list");orderStatus.textContent="Consultando pedidos…";try{const d=await call("/catalog/certificates",{});box.replaceChildren();for(const o of d.orders){const card=node("div","cert-order");card.append(node("strong","",o.name),node("small","",({completed:"Certificado listo",pending:"En proceso",processing:"En proceso",submitting:"Registrando",failed:"Revisión necesaria",revoked:"Revocado",cancelled:"Cancelado"})[o.status]||o.status));if(o.url)card.append(deliveryLink("Ver certificado · P12 y contraseña",o.url));if(o.gbox==="ready"&&o.install){const a=deliveryLink("⚡ Instalar GBox firmado",o.install);a.classList.add("gbox-action");card.append(a);}else if(o.gbox){const b=node("button","cert-gold gbox-action",o.gbox==="processing"?"Firmando GBox…":o.gbox==="failed"?"Reintentar firma GBox":"Firmar GBox");b.type="button";b.style.marginTop="10px";b.disabled=o.gbox==="processing";b.addEventListener("click",async()=>{b.disabled=true;try{const x=await call("/catalog/sign-gbox",{order_id:o.id});orderStatus.textContent=({processing:"Firma en curso. Actualiza los pedidos para comprobar el resultado.",ready:"Firma lista.",busy:"El firmador está ocupado. Intenta más tarde.",unavailable:"Firma no disponible. Contacta al soporte."})[x.status]||"Consulta el estado.";if(x.status==="ready"||x.status==="processing"){b.textContent=x.status==="ready"?"Firma lista":"Firmando GBox…";setTimeout(()=>{if(!ordersPanel.hidden)loadCertificates();},500);}else b.disabled=false;}catch(e){orderStatus.textContent=e.message;b.disabled=false;}});card.append(b);}if(o.zip)card.append(deliveryLink("📦 Descargar paquete ZIP",o.zip));if(o.p12)card.append(deliveryLink("🔐 Descargar P12",o.p12));if(o.profile)card.append(deliveryLink("📄 Descargar MobileProvision",o.profile));box.append(card);}orderStatus.textContent=d.orders.length?"":"Todavía no tienes pedidos.";if(d.orders.some(o=>o.gbox==="processing"))setTimeout(()=>{if(!ordersPanel.hidden)loadCertificates();},8000);}catch(e){box.replaceChildren();orderStatus.textContent=e.message;}finally{orderLoading=false;}}
document.getElementById("cert-refresh").addEventListener("click",loadCertificates);
refresh.addEventListener("click",load);sort.addEventListener("change",render);load();
</script></body></html>"""


def catalog_user(init_data: str):
    if not isinstance(init_data, str) or not init_data or len(init_data) > 12000:
        return None
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
        fields = dict(pairs)
        if len(fields) != len(pairs):
            return None
        supplied = fields.pop("hash")
        check = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
        secret = hmac.new(b"WebAppData", settings.bot_token.encode(), hashlib.sha256).digest()
        expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, supplied):
            return None
        age = time.time() - int(fields["auth_date"])
        if age < -60 or age > 3600:
            return None
        uid = json.loads(fields["user"])["id"]
        if type(uid) is not int:
            return None
        user = db.user(uid)
        if not user or user["role"] not in ("reseller", "admin") or not scope_allows(user, "products"):
            return None
        return uid
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


async def catalog_send_offer(bot, uid, product_id):
    p = db.product_for_user(product_id, uid)
    if not p or not p["active"] or not p["allowed"] or p["stock"] < 1:
        return False
    buttons = InlineKeyboardMarkup([
        [emoji_button("✅ Confirmar compra", "confirm_purchase", callback_data=f"confirm:{product_id}", style="success")],
        [InlineKeyboardButton("❌ Cancelar", callback_data="cancel", style="danger")],
    ])
    caption = (
        "💎 <b>RS SYSTEMS · LICENCIA PREMIUM</b>\n\n"
        f"📦 <b>{html.escape(p['name'])}</b>\n"
        f"💵 Precio socio: <b>{money(p['effective_price_cents'])}</b>\n"
        f"⏳ Duración: <b>{p['duration_days']} días</b>\n"
        f"🔑 Stock disponible: <b>{p['stock']}</b>\n\n"
        "¿Confirmar compra de una key?"
    )
    await bot.send_message(uid, caption, parse_mode=ParseMode.HTML, reply_markup=buttons)
    return True


async def catalog_send_certificate_offer(bot, uid):
    user = db.user(uid)
    if not user or not scope_allows(user, "certificates") or not chungchi.configured:
        return False
    plans, balance = await asyncio.gather(
        asyncio.to_thread(chungchi.plans), asyncio.to_thread(chungchi.balance)
    )
    plan = next((p for p in plans if int(p.get("id", -1)) == settings.chungchi_plan_id), None)
    if not plan or float(balance.get("wallet", 0) or 0) < float(plan.get("amount", 0) or 0):
        return False
    validity = str(plan.get("validity") or "12 meses")
    if validity.strip().lower() == "valid for 12 months":
        validity = "12 meses"
    price = certificate_price_cents(uid)
    await bot.send_message(uid, certificate_purchase_caption(price, validity),
                           reply_markup=certificate_purchase_buttons(price), parse_mode=ParseMode.HTML)
    return True


_gbox_jobs = {}
_gbox_results = {}


async def prepare_catalog_gbox(uid, order_id):
    from app_signing import sign_ipa
    try:
        row = db.certificate_order(order_id, uid)
        source = db.certificate_ipa("gbox")
        if not row or row["status"] != "completed" or not row["download_url"] or not source:
            _gbox_results[order_id] = "unavailable"
            return
        cert_zip = await asyncio.to_thread(chungchi.download, row["download_url"])
        cache = Path(settings.database_path).resolve().parent / "signer-cache"
        ipa, bundle, version = await asyncio.to_thread(sign_ipa, source["ipa"], cert_zip,
                                                        row["p12_password"], row["udid"], cache)
        current = db.certificate_order(order_id, uid)
        current_source = db.certificate_ipa("gbox")
        if not current or current["status"] != "completed" or not current_source or current_source["uploaded_at"] != source["uploaded_at"]:
            _gbox_results[order_id] = "unavailable"
            return
        db.set_signed_certificate_app(order_id, "gbox", ipa, bundle, version)
        _gbox_results.pop(order_id, None)
    except Exception as exc:
        log.warning("GBox preparation failed for order %s: %s", order_id, type(exc).__name__)
        _gbox_results[order_id] = "failed"
        if len(_gbox_results) > 128:
            _gbox_results.pop(next(iter(_gbox_results)), None)
    finally:
        _gbox_jobs.pop(order_id, None)


async def queue_catalog_gbox(uid, order_id):
    row = db.certificate_order(order_id, uid)
    if not row or row["status"] != "completed" or not row["download_url"]:
        return "unavailable"
    if db.signed_certificate_app(order_id, "gbox"):
        return "ready"
    if order_id in _gbox_jobs:
        return "processing"
    if _gbox_jobs:
        return "busy"
    if not db.certificate_ipa("gbox"):
        return "unavailable"
    _gbox_results.pop(order_id, None)
    _gbox_jobs[order_id] = asyncio.create_task(prepare_catalog_gbox(uid, order_id))
    return "processing"


async def catalog_order_states(uid, order_ids):
    return {oid: ("ready" if db.signed_certificate_app(oid, "gbox") else
                  "processing" if oid in _gbox_jobs else _gbox_results.get(oid, "new"))
            for oid in order_ids}


class CatalogHealthHandler(HealthHandler):
    def _catalog_response(self, status, value, content_type="application/json; charset=utf-8"):
        body = value.encode("utf-8") if isinstance(value, str) else json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlsplit(self.path).path == "/catalog":
            self._catalog_response(200, CATALOG_PAGE, "text/html; charset=utf-8")
            return
        super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/catalog/api", "/catalog/select", "/catalog/certificate", "/catalog/udid", "/catalog/certificates", "/catalog/sign-gbox"):
            super().do_POST()
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 16000:
                self._catalog_response(400, {"error": "bad_request"})
                return
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError("payload")
            uid = catalog_user(payload.get("init_data"))
            if uid is None:
                self._catalog_response(403, {"error": "unauthorized"})
                return
            if path == "/catalog/api":
                products = [{"id": int(p["id"]), "name": p["name"], "price_cents": int(p["effective_price_cents"]),
                             "duration_days": int(p["duration_days"]), "stock": int(p["stock"])}
                            for p in db.products_for_user(uid)]
                user = db.user(uid)
                certificate = ({"price_cents": certificate_price_cents(uid),
                                "configured": bool(chungchi.configured)}
                               if scope_allows(user, "certificates") else None)
                self._catalog_response(200, {"products": products, "certificate": certificate})
                return
            if path in ("/catalog/certificate", "/catalog/udid", "/catalog/certificates", "/catalog/sign-gbox"):
                if not scope_allows(db.user(uid), "certificates"):
                    self._catalog_response(403, {"error": "unauthorized"})
                    return
                base = os.getenv("RENDER_EXTERNAL_URL", os.getenv("WEBHOOK_BASE_URL", "")).rstrip("/")
                if path == "/catalog/udid":
                    if not base.startswith("https://"):
                        self._catalog_response(503, {"error": "not_ready"})
                        return
                    token = secrets.token_urlsafe(32)
                    db.create_udid_session(token, uid)
                    self._catalog_response(200, {"url": f"{base}/udid/{token}"})
                    return
                if path == "/catalog/sign-gbox":
                    order_id = payload.get("order_id")
                    if type(order_id) is not int or order_id <= 0:
                        raise ValueError("order_id")
                    future = asyncio.run_coroutine_threadsafe(queue_catalog_gbox(uid, order_id), self.server.event_loop)
                    self._catalog_response(200, {"status": future.result(timeout=15)})
                    return
                if path == "/catalog/certificates":
                    orders = []
                    rows = db.certificate_orders_for_user(uid)
                    completed = [int(row["id"]) for row in rows if row["status"] == "completed" and row["download_url"]]
                    future = asyncio.run_coroutine_threadsafe(catalog_order_states(uid, completed), self.server.event_loop)
                    states = future.result(timeout=15)
                    for row in rows:
                        token = row["install_token"]
                        link = (f"{base}/certificate/install/{token}"
                                if token and base.startswith("https://") and row["status"] not in ("failed", "cancelled", "revoked") else None)
                        state = states.get(int(row["id"]))
                        root = f"{base}/certificate" if link else ""
                        orders.append({"id": int(row["id"]), "name": str(row["display_name"] or "Certificado iOS"),
                                       "status": str(row["status"]), "url": link, "gbox": state,
                                       "install": f"{root}/launch/{token}?app=gbox" if root and state == "ready" else None,
                                       "zip": f"{root}/download/{token}" if root and state else None,
                                       "p12": f"{root}/component/{token}/p12" if root and state else None,
                                       "profile": f"{root}/component/{token}/mobileprovision" if root and state else None})
                    self._catalog_response(200, {"orders": orders})
                    return
                app = self.server.applications.get("/telegram/reseller")
                if not app:
                    self._catalog_response(503, {"error": "not_ready"})
                    return
                future = asyncio.run_coroutine_threadsafe(catalog_send_certificate_offer(app.bot, uid), self.server.event_loop)
                result = future.result(timeout=15)
                self._catalog_response(200 if result else 409, {"ok": bool(result)})
                return
            product_id = payload.get("product_id")
            if type(product_id) is not int or product_id <= 0:
                raise ValueError("product_id")
            app = self.server.applications.get("/telegram/reseller")
            if not app:
                self._catalog_response(503, {"error": "not_ready"})
                return
            future = asyncio.run_coroutine_threadsafe(catalog_send_offer(app.bot, uid, product_id), self.server.event_loop)
            result = future.result(timeout=15)
            self._catalog_response(200 if result else 409, {"ok": bool(result)})
        except (ValueError, UnicodeError):
            self._catalog_response(400, {"error": "bad_request"})
        except Exception as exc:
            log.warning("Catalog request failed: %s", type(exc).__name__)
            self._catalog_response(503, {"error": "temporarily_unavailable"})


def start_health_server(event_loop):
    port = int(os.getenv("PORT", "10000"))
    server = BotHTTPServer(("0.0.0.0", port), CatalogHealthHandler, event_loop)
    threading.Thread(target=server.serve_forever, name="health-server", daemon=True).start()
    return server


async def run_bots() -> None:
    db.initialize()
    server = start_health_server(asyncio.get_running_loop())
    reseller_app = build_application(settings.bot_token, "reseller")
    admin_app = build_application(settings.admin_bot_token, "admin")
    apps = (reseller_app, admin_app)
    initialized = []
    started = []
    stop_event = asyncio.Event()
    poll_task = None
    announcement_task = None
    loop = asyncio.get_running_loop()
    for signame in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signame, stop_event.set)
        except NotImplementedError:
            pass

    try:
        for app in apps:
            for attempt in range(1, 6):
                try:
                    await app.initialize()
                    initialized.append(app)
                    break
                except Exception:
                    if attempt == 5:
                        raise
                    log.warning("Telegram no respondió al inicializar; reintento %s/5", attempt, exc_info=True)
                    await asyncio.sleep(attempt * 2)
        reseller_app.bot_data["admin_bot"] = admin_app.bot
        reseller_app.bot_data["reseller_bot"] = reseller_app.bot
        admin_app.bot_data["admin_bot"] = admin_app.bot
        admin_app.bot_data["reseller_bot"] = reseller_app.bot
        for app in apps:
            await app.start()
            started.append(app)

        paths = {
            "/telegram/reseller": reseller_app,
            "/telegram/admin": admin_app,
        }
        secrets = {
            "/telegram/reseller": hashlib.sha256(settings.bot_token.encode()).hexdigest(),
            "/telegram/admin": hashlib.sha256(settings.admin_bot_token.encode()).hexdigest(),
        }
        server.configure(paths, secrets)
        from udid_flow import UDIDService
        server.udid_service = UDIDService(db, reseller_app.bot, loop)
        base_url = os.getenv("RENDER_EXTERNAL_URL", os.getenv("WEBHOOK_BASE_URL", "")).rstrip("/")
        if not base_url.startswith("https://"):
            raise RuntimeError("Falta RENDER_EXTERNAL_URL o WEBHOOK_BASE_URL con HTTPS")
        for path, app in paths.items():
            for attempt in range(1, 6):
                try:
                    await app.bot.set_webhook(
                        url=f"{base_url}{path}",
                        secret_token=secrets[path],
                        allowed_updates=Update.ALL_TYPES,
                        drop_pending_updates=False,
                    )
                    break
                except Exception:
                    if attempt == 5:
                        raise
                    log.warning("No se pudo registrar webhook; reintento %s/5", attempt, exc_info=True)
                    await asyncio.sleep(attempt * 2)
        webhook_secret = settings.chungchi_webhook_secret or db.private_setting("chungchi_webhook_secret")
        if chungchi.configured and not webhook_secret:
            try:
                webhook = await asyncio.to_thread(chungchi.configure_webhook, f"{base_url}/chungchi/webhook")
                webhook_secret = str(webhook.get("secret") or "")
                if webhook_secret:
                    db.set_private_setting("chungchi_webhook_secret", webhook_secret)
                else:
                    log.warning("ChungChi no devolvió el secreto del webhook")
            except ChungChiError as exc:
                log.warning("No se pudo configurar webhook ChungChi (HTTP %s, código %s): %s. Se usará consulta periódica.",
                            exc.status, exc.code or "sin código", exc)

        def certificate_lookup(token: str):
            row = db.install_order(token)
            if not row:
                return None
            if row["status"] in ("revoked", "failed", "cancelled"):
                return None
            try:
                expires = datetime.fromisoformat(row["install_expires_at"].replace("Z", "+00:00"))
                if expires.tzinfo is None:
                    expires = expires.replace(tzinfo=timezone.utc)
                # Keep existing links available throughout the store's 50-day warranty.
                # Afterwards the owner can renew the same link via their Telegram account.
                if row["status"] == "completed":
                    completed = datetime.fromisoformat((row["completed_at"] or row["created_at"]).replace("Z", "+00:00"))
                    if completed.tzinfo is None:
                        completed = completed.replace(tzinfo=timezone.utc)
                    expires = max(expires, completed + timedelta(days=50))
                if expires < datetime.now(timezone.utc):
                    return None
            except (ValueError, TypeError, AttributeError):
                return None
            return row

        def certificate_download(order):
            return chungchi.download(order["download_url"])

        def certificate_webhook(raw: bytes, headers) -> bool:
            if not webhook_secret:
                return False
            timestamp = headers.get("X-Webhook-Timestamp", "")
            supplied = headers.get("X-Webhook-Signature", "")
            if not timestamp or not supplied:
                return False
            expected = "v1=" + hmac.new(
                webhook_secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(expected, supplied):
                return False
            try:
                payload = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError):
                return False
            asyncio.run_coroutine_threadsafe(
                process_certificate_webhook(reseller_app.bot, payload), server.event_loop
            )
            return True

        server.configure_certificates(certificate_lookup, certificate_download, certificate_webhook,
                                      db.certificate_offer_photo, db.certificate_logo,
                                      db.signed_certificate_app, db.set_certificate_ipa)
        poll_task = asyncio.create_task(certificate_poll_loop(reseller_app.bot, stop_event))
        announcement_task = asyncio.create_task(daily_announcement_loop(reseller_app.bot, stop_event))
        log.info("Bots iniciados por webhook: revendedores + admin (%s)", settings.store_name)
        await stop_event.wait()
    finally:
        if announcement_task:
            announcement_task.cancel()
            try:
                await announcement_task
            except asyncio.CancelledError:
                pass
        if poll_task:
            poll_task.cancel()
            try:
                await poll_task
            except asyncio.CancelledError:
                pass
        for app in reversed(started):
            if app.running:
                await app.stop()
        for app in reversed(initialized):
            await app.shutdown()
        await asyncio.to_thread(server.shutdown)
        server.server_close()


def main() -> None:
    asyncio.run(run_bots())


if __name__ == "__main__":
    main()
