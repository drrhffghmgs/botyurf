# -*- coding: utf-8 -*-
"""
Dark Panel — Telegram Stars, Premium, Crypto & Gifts Shop Bot
=========================================================================
Single-file bot built with aiogram 3.x + SQLite (stdlib sqlite3).

Coloured buttons (Bot API 9.x):
  Telegram inline/reply buttons support `style`:
      "success" -> green, "primary" -> blue/teal, "danger" -> red.
  There is NO brown style in the Bot API. In the original bot the brown
  buttons are the Back / secondary / cancel buttons, so in this replica:

      COLOR_MAP = {
          "green": "success",   # buy / confirm rows in the original
          "blue":  "primary",   # teal/blue service rows in the original
          "red":   "danger",    # destructive rows
          "brown": None,        # back/secondary -> default (no style)
      }

  btn()/kbtn() below pass style= and icon_custom_emoji_id= when the
  installed aiogram version supports them and silently fall back to plain
  buttons on older aiogram versions.

Custom (premium) emojis:
  The original bot decorates many labels with Telegram custom emojis.
  Their custom_emoji_id values CANNOT be extracted from Telegram Web, so
  CUSTOM_EMOJI_IDS ships EMPTY (all None) and the labels keep their standard
  emoji prefixes. To use the real premium emojis: open your own bot, send
  yourself a message containing each premium emoji, read its
  custom_emoji_id (e.g. via a debug handler printing message.entities),
  paste the IDs into CUSTOM_EMOJI_IDS and the buttons will render them via
  icon_custom_emoji_id automatically.
"""

import asyncio
import logging
import os
import random
import sqlite3
import subprocess
import sys
import time
from contextlib import closing

try:
    import aiogram  # noqa: F401
    import aiohttp  # noqa: F401
    import tonutils  # noqa: F401
except ImportError:
    subprocess.check_call(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "aiogram>=3.13",
            "aiohttp>=3.9",
            "tonutils>=0.4.0",
            "pytoniq-core>=0.1.36",
        ]
    )

from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

# ---------------------------------------------------------------------------
# Config (.env)
# ---------------------------------------------------------------------------

def _load_dotenv(path: str = ".env") -> None:
    """Tiny .env loader (no external dependency)."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


_load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

BOT_TOKEN = os.environ.get("BOT_TOKEN", "9091578581:AAGwBdiCHrVl5a9QQONzYiawB-_Ocnr4p0s")
ADMIN_IDS = {
    int(x) for x in os.environ.get("ADMIN_IDS", "8248647747").replace(";", ",").split(",")
    if x.strip().lstrip("-").isdigit()
}
# Forced-join channels (also editable in the settings table / admin panel).
REQUIRED_CHANNELS = [
    c.strip() for c in os.environ.get(
        "REQUIRED_CHANNELS", "@DarkPanel,@DarkPanelReport").split(",") if c.strip()
]
SUPPORT_USERNAME = os.environ.get("SUPPORT_USERNAME", "@DarkPanelSup")
DB_PATH = os.environ.get("DB_PATH", os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "bot.db"))

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("dark-panel")

# ---------------------------------------------------------------------------
# Custom emoji IDs — EMPTY placeholders (see module docstring).
# Paste real custom_emoji_id values here and buttons pick them up via
# icon_custom_emoji_id. Labels keep their standard emoji prefix either way.
# ---------------------------------------------------------------------------
CUSTOM_EMOJI_IDS = {
    "star": None,        # premium star used next to «خرید استارز»
    "premium": None,     # premium diamond next to «خرید پرمیوم»
    "crypto": None,      # coin next to «خرید ارز دیجیتال»
    "gift": None,        # gift box next to «خرید گیفت»
    "reaction": None,    # heart next to «خرید ری‌اکشن»
    "boost": None,       # rocket next to «خرید بوست»
    "wallet": None,      # wallet next to «افزایش موجودی»
    "account": None,     # person next to «حساب کاربری»
    "check": None,       # magnifier on «بررسی عضویت»
}

# Colour mapping observed in the original bot (see module docstring).
STYLE_SUCCESS = "success"   # green  — buy / confirm
STYLE_PRIMARY = "primary"   # blue/teal — service rows
STYLE_DANGER = "danger"     # red
STYLE_DEFAULT = None        # brown in the original = back/secondary (no style)


def btn(text, callback_data=None, *, style=None, emoji_key=None, url=None):
    """InlineKeyboardButton with optional Bot API style + custom emoji icon.

    Falls back to a plain button when the installed aiogram version does not
    know the style/icon_custom_emoji_id fields yet.
    """
    kwargs = {"text": text}
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    if url is not None:
        kwargs["url"] = url
    icon = CUSTOM_EMOJI_IDS.get(emoji_key) if emoji_key else None
    if style or icon:
        try:
            return InlineKeyboardButton(
                **kwargs, style=style, icon_custom_emoji_id=icon)
        except TypeError:
            pass  # older aiogram: plain button below
    return InlineKeyboardButton(**kwargs)


def kbtn(text, *, style=None, emoji_key=None, request_contact=False):
    """Reply-keyboard KeyboardButton with optional style + custom emoji icon."""
    kwargs = {"text": text}
    if request_contact:
        kwargs["request_contact"] = True
    icon = CUSTOM_EMOJI_IDS.get(emoji_key) if emoji_key else None
    if style or icon:
        try:
            return KeyboardButton(
                **kwargs, style=style, icon_custom_emoji_id=icon)
        except TypeError:
            pass
    return KeyboardButton(**kwargs)


def ikb(rows):
    return InlineKeyboardMarkup(inline_keyboard=rows)


def fmt(n) -> str:
    """1234567 -> '1,234,567' (the original formats Toman with commas)."""
    try:
        n = float(n)
    except (TypeError, ValueError):
        return str(n)
    if n == int(n):
        return f"{int(n):,}"
    return f"{n:,.2f}".rstrip("0").rstrip(".")


# ---------------------------------------------------------------------------
# Database (SQLite)
# ---------------------------------------------------------------------------

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


DEFAULT_TRUST_TEXT = (
    "🛡 اعتماد و نمادهای دارک پنل\n"
    "\n"
    "📢 کانال اصلی و اطلاع‌رسانی: @DarkPanel\n"
    "📣 کانال گزارش سفارش‌ها و رسیدها: @DarkPanelReport\n"
    "👥 گروه گفتگوی کاربران: @DarkPanel_Chat\n"
    "🎧 پشتیبانی: @DarkPanelSup\n"
    "\n"
    "✅ همه سفارش‌ها به صورت خودکار و آنی تحویل داده می‌شوند و در صورت بروز"
    " مشکل، مبلغ به کیف پول شما بازگردانده می‌شود."
)

DEFAULT_SETTINGS = {
    # Prices — editable in /admin -> «تنظیمات قیمت‌ها».
    "price_per_star": "4523.24",        # 50 stars = 226,162 Toman
    # 7 Fake Member Plans (price per 1,000 members in Toman)
    "mem_plan_1": "25000",              # 3 days guaranteed no-drop per 1000
    "mem_plan_2": "40000",              # 7 days guaranteed no-drop per 1000
    "mem_plan_3": "50000",              # 14 days guaranteed no-drop per 1000
    "mem_plan_4": "65000",              # 1 month guaranteed no-drop per 1000
    "mem_plan_5": "70000",              # Iranian 2 months guaranteed no-drop per 1000
    "mem_plan_6": "80000",              # 3 months guaranteed no-drop per 1000
    "mem_plan_7": "180000",             # 6 months guaranteed no-drop per 1000
    "min_members_qty": "1000",          # minimum fake members per order
    "ton_wallet_activation": "35864",   # fixed price of 0.1 TON wallet activation
    "ton_personal_price": "329354",     # fallback Toman per 1 TON if Nobitex offline
    "ton_profit_percent": "0",          # % markup added on top of live Nobitex TON price (0 = pure price)
    "ton_profit_toman": "0",            # fixed Toman markup per 1 TON on top of Nobitex (0 = pure price)
    # Live Stars & Star Gifts pricing (via Nobitex live USDT rate) + Admin Profit Controls
    "usdt_nobitex_price": "90400",      # fallback Toman per 1 USDT if Nobitex offline
    "star_base_usdt": "0.015",          # exact Telegram/Fragment base rate of 1 Star in USDT ($0.015)
    "star_profit_percent": "0",         # % profit on each Star (0 = pure live price)
    "star_profit_toman": "0",           # fixed Toman profit on each Star (0 = pure live price)
    "gift_profit_percent": "0",         # % profit on each Star Gift (0 = pure live price)
    "gift_profit_toman": "0",           # fixed Toman profit on each Star Gift (0 = pure live price)
    "flash_sale_percent": "0",          # global automatic flash-sale discount % (0 = off)
    "notify_new_user": "1",             # notify admins when a brand-new user starts the bot
    "notify_phone_verified": "1",       # notify admins when a user verifies their phone number
    "notify_discount_used": "1",        # notify admins when a discount code is applied
    "wallet_address": "UQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
    "wallet_memo": "000000",
    "required_channels": ",".join(REQUIRED_CHANNELS),
    "gate_enabled": "0",
    "bot_enabled": "1",
    "orders_locked": "0",
    "trust_text": DEFAULT_TRUST_TEXT,
    "welcome_text": "",
    "admin_card_number": "6037-9975-0000-0000",
    "admin_card_holder": "دارک پنل",
    "support_id": "@DarkPanelSup",
    "support_id_2": "@DarkPanel_Sup",
    "support_group": "@DarkPanel_Chat",
    "report_channel": "@DarkPanelReport",
    "welcome_gift": "0",
    "min_stars_qty": "50",
    "min_reaction_qty": "5",
    "min_ton_personal_qty": "0.1",
    # Product / Crypto open-close toggles (1 = open, 0 = closed)
    "prod_stars": "1",
    "prod_members": "1",
    "prod_gifts": "1",
    "prod_reactions": "1",
    "prod_boost": "0",
    "prod_crypto": "1",
    "prod_ton": "1",
    "prod_ton_wallet": "0",
    "prod_ton_personal": "1",
    # Tonkeeper W5 (V5R1) Auto-Payout Settings
    "ton_seed_phrase": os.environ.get("TON_SEED_PHRASE", ""),
    "ton_wallet_version": "W5",
    "toncenter_api_key": os.environ.get("TONCENTER_API_KEY", ""),
}


def init_db() -> None:
    with closing(db()) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY,
                name TEXT DEFAULT '',
                username TEXT DEFAULT '',
                phone TEXT DEFAULT '',
                card_number TEXT DEFAULT '',
                card_status TEXT DEFAULT '',
                balance INTEGER DEFAULT 0,
                discount_balance INTEGER DEFAULT 0,
                points INTEGER DEFAULT 0,
                ref_by INTEGER DEFAULT 0,
                ref_count INTEGER DEFAULT 0,
                ref_earnings INTEGER DEFAULT 0,
                total_ref_earned INTEGER DEFAULT 0,
                verified INTEGER DEFAULT 0,
                banned INTEGER DEFAULT 0,
                dice_last TEXT DEFAULT '',
                bowling_last TEXT DEFAULT '',
                joined_at INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS orders(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                kind TEXT DEFAULT '',
                title TEXT DEFAULT '',
                qty REAL DEFAULT 0,
                recipient TEXT DEFAULT '',
                total INTEGER DEFAULT 0,
                paid_from TEXT DEFAULT '',
                status TEXT DEFAULT 'pending',
                tracking_code TEXT UNIQUE,
                extra TEXT DEFAULT '',
                created_at INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS topups(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                amount INTEGER NOT NULL,
                receipt_text TEXT DEFAULT '',
                receipt_photo TEXT DEFAULT '',
                status TEXT DEFAULT 'pending',
                created_at INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS discount_codes(
                code TEXT PRIMARY KEY,
                percent INTEGER NOT NULL,
                active INTEGER DEFAULT 1,
                owner_id INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS user_discount_codes(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                code TEXT NOT NULL,
                percent INTEGER NOT NULL,
                created_at INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS settings(
                key TEXT PRIMARY KEY,
                value TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS wallet_gift_codes(
                code TEXT PRIMARY KEY,
                amount INTEGER NOT NULL,
                max_uses INTEGER DEFAULT 1,
                used_count INTEGER DEFAULT 0,
                active INTEGER DEFAULT 1,
                created_at INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS wallet_gift_claims(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL,
                user_id INTEGER NOT NULL,
                claimed_at INTEGER DEFAULT 0,
                UNIQUE(code, user_id)
            );
            """
        )
        try:
            conn.execute("ALTER TABLE users ADD COLUMN banned INTEGER DEFAULT 0")
        except sqlite3.OperationalError:
            pass
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)",
                (key, value))
        conn.execute(
            "INSERT OR IGNORE INTO discount_codes(code,percent,active,owner_id)"
            " VALUES('WelcomeCode',5,1,0)")
        conn.commit()


def get_setting(key: str) -> str:
    with closing(db()) as conn:
        row = conn.execute(
            "SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else DEFAULT_SETTINGS.get(key, "")


def set_setting(key: str, value: str) -> None:
    with closing(db()) as conn:
        conn.execute(
            "INSERT INTO settings(key,value) VALUES(?,?)"
            " ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value))
        conn.commit()


def price(key: str) -> float:
    try:
        return float(get_setting(key))
    except ValueError:
        return 0.0


# ---------------------------------------------------------------------------
# Live TON Price from Nobitex Exchange API (Rial -> Toman) + Admin Profit
# ---------------------------------------------------------------------------

_NOBITEX_TON_CACHE = {"raw_toman": 0, "ts": 0.0}


async def fetch_nobitex_ton_price_toman(force: bool = False) -> int:
    """Fetch exact live TON price in Toman from Nobitex API (no profit added here).

    Nobitex returns prices in Rials (IRT/RLS). We divide by 10 to get exact Toman.
    """
    now = time.time()
    if not force and _NOBITEX_TON_CACHE["raw_toman"] > 0 and (now - _NOBITEX_TON_CACHE["ts"] < 15):
        return int(_NOBITEX_TON_CACHE["raw_toman"])

    from aiohttp import ClientSession, ClientTimeout
    timeout = ClientTimeout(total=6)
    headers = {"User-Agent": "DarkPanelBot/2.0", "Accept": "application/json"}
    raw_toman = 0
    try:
        async with ClientSession(timeout=timeout, headers=headers) as session:
            # 1) Primary Nobitex v3 orderbook endpoint for TONIRT
            for url in (
                "https://apiv2.nobitex.ir/v3/orderbook/TONIRT",
                "https://api.nobitex.ir/v2/orderbook/TONIRT",
            ):
                try:
                    async with session.get(url) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            ltp = data.get("lastTradePrice")
                            if not ltp and data.get("asks"):
                                ltp = data["asks"][0][0]
                            if ltp and str(ltp).isdigit():
                                rial_val = int(float(ltp))
                                if rial_val > 10000:
                                    raw_toman = rial_val // 10
                                    break
                except Exception:
                    continue

            # 2) Fallback Nobitex market/stats endpoint
            if raw_toman <= 0:
                try:
                    async with session.get(
                        "https://api.nobitex.ir/market/stats?srcCurrency=ton&dstCurrency=rls"
                    ) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            st = (data.get("stats") or {}).get("ton-rls") or {}
                            latest = st.get("latest") or st.get("bestSell")
                            if latest:
                                rial_val = int(float(latest))
                                if rial_val > 10000:
                                    raw_toman = rial_val // 10
                except Exception:
                    pass
    except Exception as exc:
        log.warning("Nobitex TON price fetch warning: %s", exc)

    if raw_toman > 0:
        _NOBITEX_TON_CACHE["raw_toman"] = raw_toman
        _NOBITEX_TON_CACHE["ts"] = now
        set_setting("ton_personal_price", str(raw_toman))
        return raw_toman

    # If Nobitex is temporarily unreachable, use last cached or saved price
    if _NOBITEX_TON_CACHE["raw_toman"] > 0:
        return int(_NOBITEX_TON_CACHE["raw_toman"])
    return int(round(price("ton_personal_price") or 329354))


async def get_effective_ton_price(force: bool = False) -> tuple[int, int, float, int]:
    """Return (final_price_toman, raw_nobitex_toman, profit_percent, profit_toman).

    By default profit_percent=0 and profit_toman=0 so final_price_toman == raw_nobitex_toman.
    """
    raw_toman = await fetch_nobitex_ton_price_toman(force=force)
    try:
        profit_pct = float(get_setting("ton_profit_percent") or "0")
    except ValueError:
        profit_pct = 0.0
    try:
        profit_fixed = int(float(get_setting("ton_profit_toman") or "0"))
    except ValueError:
        profit_fixed = 0
    final_toman = int(round(raw_toman * (1.0 + (profit_pct / 100.0)) + profit_fixed))
    return max(1, final_toman), raw_toman, profit_pct, profit_fixed


# ---------------------------------------------------------------------------
# Live & Exact Telegram Star & Star Gift Pricing (via Nobitex USDT API)
# ---------------------------------------------------------------------------

_NOBITEX_USDT_CACHE = {"raw_toman": 0, "ts": 0.0}


async def fetch_nobitex_usdt_price_toman(force: bool = False) -> int:
    """Fetch exact live Tether (USDT) price in Toman from Nobitex API (Rial // 10)."""
    now = time.time()
    if not force and _NOBITEX_USDT_CACHE["raw_toman"] > 0 and (now - _NOBITEX_USDT_CACHE["ts"] < 15):
        return int(_NOBITEX_USDT_CACHE["raw_toman"])

    from aiohttp import ClientSession, ClientTimeout
    timeout = ClientTimeout(total=6)
    headers = {"User-Agent": "DarkPanelBot/2.0", "Accept": "application/json"}
    raw_toman = 0
    try:
        async with ClientSession(timeout=timeout, headers=headers) as session:
            for url in (
                "https://apiv2.nobitex.ir/v3/orderbook/USDTIRT",
                "https://api.nobitex.ir/v2/orderbook/USDTIRT",
            ):
                try:
                    async with session.get(url) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            ltp = data.get("lastTradePrice")
                            if not ltp and data.get("asks"):
                                ltp = data["asks"][0][0]
                            if ltp and str(ltp).isdigit():
                                rial_val = int(float(ltp))
                                if rial_val > 10000:
                                    raw_toman = rial_val // 10
                                    break
                except Exception:
                    continue

            if raw_toman <= 0:
                try:
                    async with session.get(
                        "https://api.nobitex.ir/market/stats?srcCurrency=usdt&dstCurrency=rls"
                    ) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            st = (data.get("stats") or {}).get("usdt-rls") or {}
                            latest = st.get("latest") or st.get("bestSell")
                            if latest:
                                rial_val = int(float(latest))
                                if rial_val > 10000:
                                    raw_toman = rial_val // 10
                except Exception:
                    pass
    except Exception as exc:
        log.warning("Nobitex USDT price fetch warning: %s", exc)

    if raw_toman > 0:
        _NOBITEX_USDT_CACHE["raw_toman"] = raw_toman
        _NOBITEX_USDT_CACHE["ts"] = now
        set_setting("usdt_nobitex_price", str(raw_toman))
        return raw_toman

    if _NOBITEX_USDT_CACHE["raw_toman"] > 0:
        return int(_NOBITEX_USDT_CACHE["raw_toman"])
    return int(round(price("usdt_nobitex_price") or 90400))


def _compute_star_prices_from_usdt(usdt_toman: int) -> tuple[int, int, float, int]:
    """Compute (final_star_toman, raw_star_toman, profit_pct, profit_fixed) from USDT Toman."""
    try:
        base_usdt = float(get_setting("star_base_usdt") or "0.015")
        if base_usdt <= 0:
            base_usdt = 0.015
    except ValueError:
        base_usdt = 0.015
    raw_star = max(1, int(round(usdt_toman * base_usdt)))
    try:
        profit_pct = float(get_setting("star_profit_percent") or "0")
    except ValueError:
        profit_pct = 0.0
    try:
        profit_fixed = int(float(get_setting("star_profit_toman") or "0"))
    except ValueError:
        profit_fixed = 0
    final_star = max(1, int(round(raw_star * (1.0 + (profit_pct / 100.0)) + profit_fixed)))
    return final_star, raw_star, profit_pct, profit_fixed


def get_cached_star_price() -> int:
    """Synchronous access to the latest live effective price of 1 Star in Toman."""
    usdt_toman = int(_NOBITEX_USDT_CACHE["raw_toman"] or round(price("usdt_nobitex_price") or 90400))
    final_star, _, _, _ = _compute_star_prices_from_usdt(usdt_toman)
    return final_star


def get_cached_raw_star_price() -> int:
    """Synchronous access to the latest live raw (0-profit) price of 1 Star in Toman."""
    usdt_toman = int(_NOBITEX_USDT_CACHE["raw_toman"] or round(price("usdt_nobitex_price") or 90400))
    _, raw_star, _, _ = _compute_star_prices_from_usdt(usdt_toman)
    return raw_star


async def get_effective_star_price(force: bool = False) -> tuple[int, int, int, float, int]:
    """Return (final_star_toman, raw_star_toman, usdt_toman, profit_pct, profit_fixed).

    By default star_profit_percent=0 and star_profit_toman=0 so final_star_toman == raw_star_toman.
    """
    usdt_toman = await fetch_nobitex_usdt_price_toman(force=force)
    final_star, raw_star, profit_pct, profit_fixed = _compute_star_prices_from_usdt(usdt_toman)
    set_setting("price_per_star", str(final_star))
    return final_star, raw_star, usdt_toman, profit_pct, profit_fixed


def get_cached_gift_price(stars_count: int) -> int:
    """Synchronous calculation of a Gift's live Toman price for `stars_count` stars."""
    raw_star = get_cached_raw_star_price()
    raw_gift = int(stars_count) * raw_star
    try:
        g_pct = float(get_setting("gift_profit_percent") or "0")
    except ValueError:
        g_pct = 0.0
    try:
        g_fixed = int(float(get_setting("gift_profit_toman") or "0"))
    except ValueError:
        g_fixed = 0
    return max(1, int(round(raw_gift * (1.0 + (g_pct / 100.0)) + g_fixed)))


async def get_effective_gift_price(stars_count: int, force: bool = False) -> tuple[int, int, int, float, int]:
    """Return (final_gift_toman, raw_gift_toman, raw_star_toman, gift_profit_pct, gift_profit_fixed)."""
    _, raw_star, _, _, _ = await get_effective_star_price(force=force)
    raw_gift = int(stars_count) * raw_star
    try:
        g_pct = float(get_setting("gift_profit_percent") or "0")
    except ValueError:
        g_pct = 0.0
    try:
        g_fixed = int(float(get_setting("gift_profit_toman") or "0"))
    except ValueError:
        g_fixed = 0
    final_gift = max(1, int(round(raw_gift * (1.0 + (g_pct / 100.0)) + g_fixed)))
    return final_gift, raw_gift, raw_star, g_pct, g_fixed


def required_channels() -> list:
    raw = get_setting("required_channels") or ",".join(REQUIRED_CHANNELS)
    return [c.strip() for c in raw.split(",") if c.strip()]


def ensure_user(user_id: int, name: str = "", username: str = "",
                ref_by: int = 0) -> sqlite3.Row:
    with closing(db()) as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if row is None:
            gift = int(float(get_setting("welcome_gift") or "0"))
            conn.execute(
                "INSERT INTO users(id,name,username,balance,ref_by,joined_at)"
                " VALUES(?,?,?,?,?,?)",
                (user_id, name, username or "", gift, ref_by, int(time.time())))
            if ref_by and ref_by != user_id:
                conn.execute(
                    "UPDATE users SET ref_count=ref_count+1 WHERE id=?",
                    (ref_by,))
            conn.commit()
            row = conn.execute(
                "SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        else:
            conn.execute(
                "UPDATE users SET name=?, username=? WHERE id=?",
                (name, username or "", user_id))
            conn.commit()
            row = conn.execute(
                "SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    return row


def get_user(user_id: int) -> sqlite3.Row | None:
    with closing(db()) as conn:
        return conn.execute(
            "SELECT * FROM users WHERE id=?", (user_id,)).fetchone()


def update_user(user_id: int, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    with closing(db()) as conn:
        conn.execute(f"UPDATE users SET {cols} WHERE id=?",
                     (*fields.values(), user_id))
        conn.commit()


def add_balance(user_id: int, amount: int, column: str = "balance") -> None:
    assert column in ("balance", "discount_balance", "ref_earnings",
                      "total_ref_earned", "points")
    with closing(db()) as conn:
        conn.execute(
            f"UPDATE users SET {column}={column}+? WHERE id=?",
            (amount, user_id))
        conn.commit()


def new_tracking_code() -> str:
    while True:
        code = "DRK-" + "".join(random.choices("0123456789", k=8))
        with closing(db()) as conn:
            exists = conn.execute(
                "SELECT 1 FROM orders WHERE tracking_code=?",
                (code,)).fetchone()
        if not exists:
            return code


def create_order(user_id: int, kind: str, title: str, qty: float,
                 recipient: str, total: int, paid_from: str,
                 extra: str = "") -> str:
    code = new_tracking_code()
    with closing(db()) as conn:
        conn.execute(
            "INSERT INTO orders(user_id,kind,title,qty,recipient,total,"
            "paid_from,status,tracking_code,extra,created_at)"
            " VALUES(?,?,?,?,?,?,?, 'pending', ?, ?, ?)",
            (user_id, kind, title, qty, recipient, total, paid_from, code,
             extra, int(time.time())))
        conn.commit()
    return code


def set_order_status(code: str, status: str) -> None:
    with closing(db()) as conn:
        conn.execute(
            "UPDATE orders SET status=? WHERE tracking_code=?",
            (status, code))
        conn.commit()


def referral_percent(ref_count: int) -> int:
    """Referral commission levels (see §14): 5% / 6% / 8%."""
    if ref_count >= 30:
        return 8
    if ref_count >= 10:
        return 6
    return 5


def referral_level_name(ref_count: int) -> str:
    if ref_count >= 30:
        return "طلایی 🥇"
    if ref_count >= 10:
        return "نقره‌ای 🥈"
    return "برنزی 🥉"


# ---------------------------------------------------------------------------
# FSM states
# ---------------------------------------------------------------------------

class Shop(StatesGroup):
    stars_qty = State()
    member_qty = State()
    member_link = State()
    recipient = State()          # generic recipient step (stars/gift/ton)
    crypto_qty = State()
    ton_memo_input = State()
    gift_qty = State()
    gift_comment = State()
    reaction_qty = State()
    reaction_link = State()
    discount_code = State()


class TopUp(StatesGroup):
    rial_amount = State()
    rial_receipt = State()
    gift_code_claim = State()


class Account(StatesGroup):
    card_number = State()
    track_code = State()


class Referral(StatesGroup):
    code_name = State()
    code_percent = State()


class Admin(StatesGroup):
    setting_value = State()
    trust_text_input = State()
    welcome_text_input = State()
    discount_add = State()
    broadcast_text = State()
    broadcast_confirm = State()
    user_adjust_id = State()
    user_adjust_amount = State()
    user_discount_id = State()
    user_discount_amount = State()
    user_points_id = State()
    user_points_amount = State()
    user_search_query = State()
    user_ban_id = State()
    dm_user_id = State()
    dm_user_text = State()
    gift_all_amount = State()
    card_number_edit = State()
    card_holder_edit = State()
    support_direct_edit = State()
    support_indirect_edit = State()
    support_group_edit = State()
    report_channel_edit = State()
    ton_seed_edit = State()
    ton_api_edit = State()
    ton_profit_pct_edit = State()
    ton_profit_toman_edit = State()
    star_profit_pct_edit = State()
    star_profit_toman_edit = State()
    star_base_usdt_edit = State()
    gift_profit_pct_edit = State()
    gift_profit_toman_edit = State()
    giftcard_create = State()
    bulk_price_percent = State()
    order_lookup_code = State()
    min_stars_edit = State()
    min_reaction_edit = State()
    min_ton_edit = State()
    min_members_edit = State()
    member_plan_price_edit = State()
    restore_db_file = State()
    ui_custom_edit = State()
    target_broadcast_text = State()
    user_orders_lookup = State()
    flash_sale_edit = State()
    vip_reward_amount = State()


router = Router()
BOT_USERNAME = ""  # filled in main() via get_me()


# ---------------------------------------------------------------------------
# Texts (verbatim from the exploration report where quoted there)
# ---------------------------------------------------------------------------

WELCOME_TEXT = (
    "🌟 به دارک پنل ، مرجع اصلی خرید استارز ، تون و ممبر تلگرام خوش آمدید! 🌟\n"
    "با بهترین قیمت و تحویل سریع 🚀 خدمات موردنیاز خود را با خیال راحت تهیه کنید.\n"
    "\n"
    "🛍️ خدمات ما:\n"
    "⭐️ استارز تلگرام\n"
    "👥 خرید ممبر تلگرام (تضمینی و بدون ریزش)\n"
    "💎 خرید ارز تون (TON) با قیمت لحظه‌ای نوبیتکس\n"
    "🎁 گیفت‌های استارزی\n"
    "❤️ ری‌اکشن استارزی\n"
    "⚡️ بوست تلگرام\n"
    "\n"
    "⭐️ برای شروع ، یکی از گزینه‌های منو را انتخاب کنید 👇"
)


def get_welcome_text() -> str:
    custom = (get_setting("welcome_text") or "").strip()
    return custom if custom else WELCOME_TEXT


def gate_text() -> str:
    chs = required_channels()
    ch_lines = "\n".join(f"📢 {c}" for c in chs) if chs else "📢 @DarkPanel"
    return (
        "⚠️ برای استفاده از ربات، باید در کانالهای زیر عضو شوید:\n"
        "\n"
        f"{ch_lines}"
    )


GATE_SUCCESS_POPUP = "✅ عضویت شما با موفقیت تأیید شد!"
GATE_FAIL_POPUP = "❌ هنوز در همه کانال‌ها عضو نشده‌اید!\nلطفاً ابتدا عضو شوید و دوباره تلاش کنید."

CANCEL_TEXT = "🚫 عملیات لغو شد.\n\nاز منوی اصلی می‌توانید دوباره شروع کنید 👇"


def get_min_stars() -> int:
    try:
        return max(1, int(float(get_setting("min_stars_qty") or "50")))
    except ValueError:
        return 50


def get_min_reactions() -> int:
    try:
        return max(1, int(float(get_setting("min_reaction_qty") or "5")))
    except ValueError:
        return 5


def get_min_ton_personal() -> float:
    try:
        return max(0.01, float(get_setting("min_ton_personal_qty") or "0.1"))
    except ValueError:
        return 0.1


def get_min_members() -> int:
    try:
        return max(100, int(float(get_setting("min_members_qty") or "1000")))
    except ValueError:
        return 1000


def stars_intro_text(live_star_price: int | None = None) -> str:
    custom = (get_setting("ui_txt_stars") or "").strip()
    unit = live_star_price if live_star_price is not None else get_cached_star_price()
    if custom:
        return custom + f"\n\n💹 <b>قیمت لحظه‌ای هر ۱ استارز: {fmt(unit)} تومان</b>"
    min_s = get_min_stars()
    return (
        "🌟 <b>خرید استارز تلگرام (Telegram Stars)</b>\n"
        "\n"
        "💫 <b>کاربردهای استارز:</b>\n"
        "✨ فعال‌سازی ری‌اکشن‌های استارزی در چت‌ها و کانال‌ها\n"
        "🎁 ارسال گیفت‌های استارزی برای دوستان\n"
        "💸 پرداخت درون‌برنامه‌ای در ربات‌ها و مینی‌اپ‌های تلگرام\n"
        "📢 ارتقا و حمایت از کانال‌ها و سازندگان محتوا\n"
        "\n"
        "🚀 سفارش‌های استارز در کمترین زمان ممکن و بدون نیاز به لاگین، فقط با آیدی تلگرام انجام می‌شوند!\n"
        "\n"
        f"📊 حداقل خرید: <b>{min_s} استارز</b>\n"
        f"💹 قیمت لحظه‌ای هر ۱ استارز: <b>{fmt(unit)} تومان</b>\n"
        "\n"
        "🔢 لطفاً تعداد استارز مورد نظر خود را به عدد ارسال کنید:"
    )


MEMBERS_INTRO_DEFAULT = (
    "👥 <b>بخش خرید ممبر تلگرام در دارک پنل</b>\n"
    "\n"
    "🚀 افزایش سریع و تضمینی اعضای کانال تلگرام شما با بالاترین کیفیت و بدون ریزش!\n"
    "\n"
    "🔻 لطفاً نوع سرویس ممبر مورد نظر خود را انتخاب کنید:"
)


def members_intro_text() -> str:
    custom = (get_setting("ui_txt_members") or "").strip()
    return custom if custom else MEMBERS_INTRO_DEFAULT


RECIPIENT_TEXT = (
    "👤 <b>انتخاب اکانت دریافت‌کننده</b>\n"
    "\n"
    "✅ اگر قصد خرید برای اکانت خودتان را دارید، روی دکمه <b>«👤 برای خودم»</b> در زیر کلیک کنید.\n"
    "✅ اگر قصد خرید برای شخص دیگری را دارید، یوزرنیم (آیدی) تلگرام او را ارسال کنید:\n"
    "\n"
    "📌 نمونه صحیح: <code>Pedarfarsi</code> یا <code>@Pedarfarsi</code>"
)


def reaction_intro_text() -> str:
    custom = (get_setting("ui_txt_reactions") or "").strip()
    if custom:
        return custom
    min_r = get_min_reactions()
    return (
        "⭐️ <b>خرید ری‌اکشن استارزی تلگرام</b>\n"
        "\n"
        "💫 <b>ری‌اکشن استارزی چیست؟</b>\n"
        "ما به تعداد دلخواه شما روی پست کانال موردنظرتان ری‌اکشن ⭐️ ثبت می‌کنیم — سریع، امن و معتبر.\n"
        "\n"
        "⭐️ <b>مزایا:</b>\n"
        "✨ افزایش جذابیت و اعتبار پست‌های کانال\n"
        "🚀 جلب توجه بیشتر مخاطبان\n"
        "🔥 کمک به دیده‌شدن و وایرال شدن محتوا\n"
        "\n"
        f"📊 حداقل خرید: <b>{min_r} عدد</b>\n"
        "⚡️ لطفاً تعداد ری‌اکشن استارزی موردنظر خود را به عدد ارسال کنید 👇"
    )


REACTION_LINK_TEXT = (
    "🔗 <b>ارسال لینک پست کانال</b>\n"
    "\n"
    "لطفاً لینک پستی که می‌خواهید ری‌اکشن‌های استارزی روی آن ثبت شود را ارسال کنید 👇\n"
    "\n"
    "⚠️ قبل از ارسال لینک، موارد زیر را بررسی کنید:\n"
    "✅ کانال شما باید عمومی (Public) باشد.\n"
    "✅ قابلیت دریافت ری‌اکشن ⭐️ روی پست موردنظر فعال باشد.\n"
    "\n"
    "📎 نمونه لینک صحیح: <code>https://t.me/yourchannel/123</code>"
)

BOOST_DISABLED_TEXT = "بوست فعلاً غیرفعال است."
PRODUCT_CLOSED_TEXT = "⛔️ خرید این محصول در حال حاضر توسط مدیریت بسته شده است."

TOPUP_TEXT = (
    "💰 افـزایـش مـوجـودی حساب شما در دارک پنل\n"
    "\n"
    "👛 موجودی فعلی شما: {balance} تومان\n"
    "\n"
    "💳 روش شارژ حساب: پرداخت کارت به کارت\n"
    "شما می‌توانید به راحتی و در کمترین زمان ممکن از طریق کارت به کارت موجودی حساب خود را در دارک پنل افزایش دهید.\n"
    "پس از واریز و ارسال رسید، موجودی شما به سرعت توسط پشتیبانی تایید و شارژ می‌شود.\n"
    "\n"
    "📱 نکته: برای استفاده از پرداخت کارت به کارت کافیست فقط شماره موبایل خود را در ربات ارسال و تایید کنید و نیاز به هیچ کار دیگری نیست.\n"
    "\n"
    "🚀 جهت شروع افزایش موجودی، روی دکمه «پــرداخـت کـارت بـه کـارت» در زیر کلیک کنید ✔️"
)

VERIFICATION_REQUIRED_TEXT = (
    "🔐 برای افزایش موجودی از طریق کارت به کارت، ابتدا کافیست فقط شماره موبایل خود را ارسال و تایید کنید (نیاز به هیچ کار دیگری نیست).\n"
    "\n"
    "📱 روی دکمه زیر بزنید تا شماره موبایل شما در ربات تایید شود:"
)

SUPPORT_TEXT = (
    "🎧 پشتیبانی دارک پنل 🎧\n"
    "\n"
    "💬 پشتیبانی آنلاین: {sup1}\n"
    "📢 آیدی پشتیبانی دوم: {sup2}\n"
    "👥 گروه گفتگو: {sup_grp}\n"
    "\n"
    "⏰ پشتیبانی ۲۴ ساعته، حتی در روزهای تعطیل\n"
    "📌 برای پیگیری سفارش، کد رهگیری را برای پشتیبانی ارسال کنید."
)

TRACK_INTRO_TEXT = (
    "✍️ پیگیری سفارش\n"
    "\n"
    "🔢 لطفاً کد پیگیری سفارش خود را وارد کنید:"
)
TRACK_NOT_FOUND = "❌ سفارش با کد پیگیری {code} یافت نشد!"


def insufficient_text(need: int, have: int) -> str:
    """Insufficient-balance error, in the original bot's format."""
    return (
        "❌ موجودی کیف پول شما کافی نیست!\n"
        "\n"
        f"💵 مبلغ مورد نیاز: {fmt(need)} تومان\n"
        f"👛 موجودی شما: {fmt(have)} تومان\n"
        f"📉 کسری موجودی: {fmt(max(0, need - have))} تومان\n"
        "\n"
        "💰 از بخش «افزایش موجودی» کیف پول خود را شارژ کنید."
    )


# ---------------------------------------------------------------------------
# Keyboards & Customizable UI Button / Text Labels
# ---------------------------------------------------------------------------

LBL_SHOP = "🛒 خـریـد مـحـصـول"
LBL_TOPUP = "➕ افـزایـش مـوجـودی"
LBL_ACCOUNT = "💳 حـسـاب کـاربـری"
LBL_REFERRAL = "👥 زیـر مـجـمـوعه گیـری"
LBL_SUPPORT = "📞 پـشتـیـبـانـی"
LBL_TRACK = "📋 پـیـگیـری سـفـارش"
LBL_TRUST = "🤔 چـطـوری مـیتوانـم بـه شـمـا اعـتـماد کـنـم"
LBL_ADMIN = "👑 پـنـل ادمـیـن"

UI_BUTTON_DEFAULTS = {
    "ui_btn_shop": (LBL_SHOP, "دکمه منوی اصلی: خرید محصول"),
    "ui_btn_topup": (LBL_TOPUP, "دکمه منوی اصلی: افزایش موجودی"),
    "ui_btn_account": (LBL_ACCOUNT, "دکمه منوی اصلی: حساب کاربری"),
    "ui_btn_referral": (LBL_REFERRAL, "دکمه منوی اصلی: زیرمجموعه‌گیری"),
    "ui_btn_support": (LBL_SUPPORT, "دکمه منوی اصلی: پشتیبانی"),
    "ui_btn_track": (LBL_TRACK, "دکمه منوی اصلی: پیگیری سفارش"),
    "ui_btn_trust": (LBL_TRUST, "دکمه منوی اصلی: چگونه اعتماد کنم"),
    "ui_btn_s_orders": ("سفارش های اخیر من", "دکمه فروشگاه: سفارش‌های اخیر من"),
    "ui_btn_s_stars": ("استارز", "دکمه فروشگاه: استارز"),
    "ui_btn_s_members": ("خرید ممبر تلگرام 👥", "دکمه فروشگاه: خرید ممبر تلگرام"),
    "ui_btn_s_crypto": ("خرید رمز ارز", "دکمه فروشگاه: خرید رمز ارز"),
    "ui_btn_s_gifts": ("گــیفــت اسـتــارزی", "دکمه فروشگاه: گیفت استارزی"),
    "ui_btn_s_reactions": ("ریاکـشـن اسـتــارزی", "دکمه فروشگاه: ری‌اکشن استارزی"),
    "ui_btn_s_boost": ("بــوســت تـلـگـرام", "دکمه فروشگاه: بوست تلگرام"),
}

UI_TEXT_SECTIONS = {
    "welcome_text": ("متن استارت (خوش‌آمدگویی)", WELCOME_TEXT),
    "ui_txt_shop": (
        "متن منوی خرید محصول",
        "🛒 وقتشه محصولت رو انتخاب کنی! 🚀 تمامی سفارشات با بالاترین سرعت و همراه با پشتیبانی کامل انجام میشن تا تجربه‌ای مطمئن و بی‌دغدغه داشته باشی! 🫶 از لیست زیر ، گزینه مورد نظرت رو انتخاب کن:",
    ),
    "ui_txt_stars": ("متن بخش خرید استارز", ""),
    "ui_txt_members": ("متن بخش خرید ممبر تلگرام", MEMBERS_INTRO_DEFAULT),
    "ui_txt_ton": (
        "متن بخش خرید ارز تون (TON)",
        "💎 <b>خرید تون‌کوین (TON) در دارک پنل</b>\n\n"
        "🔹 <b>واریز آنی به ولت شخصی:</b> خرید تون با قیمت لحظه‌ای صرافی نوبیتکس و انتقال خودکار در کمتر از ۵ ثانیه به کیف پول شخصی شما (Tonkeeper و ...).\n\n"
        "🔻 روش دریافت تون را انتخاب کنید:",
    ),
    "ui_txt_gifts": (
        "متن بخش خرید گیفت استارزی",
        "🎁 <b>هدیه دادن گیفت استارزی؛ تجربه‌ای خاص در تلگرام!</b>\n\n"
        "🌟 با گیفت‌های استارزی می‌توانید دوستان، خانواده یا مخاطب خاص خود را شگفت‌زده کنید!\n\n"
        "💫 <b>مزایای گیفت‌های استارزی:</b>\n"
        "• 🎁 ارسال هدیه به اکانت تلگرام دوستان همراه با پیام دلخواه\n"
        "• 👾 قابل نمایش در پروفایل تلگرام یا تبدیل به استارز توسط گیرنده\n\n"
        "💱 لطفاً دسته‌بندی گیفت مورد نظر خود را انتخاب کنید:",
    ),
    "ui_txt_reactions": ("متن بخش خرید ری‌اکشن استارزی", ""),
    "ui_txt_support": (
        "متن بخش پشتیبانی",
        "لطفاً یکی از گزینه‌های زیر را انتخاب کنید تا با پشتیبانی ارتباط بگیرید 👇",
    ),
    "trust_text": ("متن بخش چگونه اعتماد کنم", DEFAULT_TRUST_TEXT),
}


def ui_btn(key: str) -> str:
    custom = (get_setting(key) or "").strip()
    if custom:
        return custom
    return UI_BUTTON_DEFAULTS[key][0]


def get_ui_text(key: str) -> str:
    custom = (get_setting(key) or "").strip()
    if custom:
        return custom
    return UI_TEXT_SECTIONS[key][1]


def main_reply_kb(user_id: int = 0) -> ReplyKeyboardMarkup:
    rows = [
        [kbtn(ui_btn("ui_btn_shop"), style=STYLE_SUCCESS, emoji_key="star")],
        [kbtn(ui_btn("ui_btn_topup"), style=STYLE_PRIMARY, emoji_key="wallet"),
         kbtn(ui_btn("ui_btn_account"), style=STYLE_PRIMARY, emoji_key="account")],
        [kbtn(ui_btn("ui_btn_referral"), style=STYLE_DANGER)],
        [kbtn(ui_btn("ui_btn_support"), style=STYLE_PRIMARY),
         kbtn(ui_btn("ui_btn_track"), style=STYLE_PRIMARY)],
        [kbtn(ui_btn("ui_btn_trust"), style=STYLE_DANGER)],
    ]
    if user_id in ADMIN_IDS:
        rows.append([kbtn(LBL_ADMIN, style=STYLE_SUCCESS)])
    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
    )


def gate_kb() -> InlineKeyboardMarkup:
    return ikb([[btn("🔍 بررسی عضویت 🔍", "gate:check",
                     style=STYLE_SUCCESS, emoji_key="check")]])


def back_kb(callback: str = "nav:shop") -> InlineKeyboardMarkup:
    return ikb([[btn("بــرگـشـت", callback)]])


def shop_menu_kb() -> InlineKeyboardMarkup:
    """Product inline menu: Premium replaced with Telegram Member Shop."""
    return ikb([
        [btn(ui_btn("ui_btn_s_orders"), "acc:orders", style=STYLE_SUCCESS)],
        [btn(ui_btn("ui_btn_s_stars"), "shop:stars", style=STYLE_PRIMARY, emoji_key="star"),
         btn(ui_btn("ui_btn_s_members"), "shop:members", style=STYLE_PRIMARY, emoji_key="premium")],
        [btn(ui_btn("ui_btn_s_crypto"), "shop:crypto", style=STYLE_PRIMARY, emoji_key="crypto")],
        [btn(ui_btn("ui_btn_s_gifts"), "shop:gifts", style=STYLE_PRIMARY, emoji_key="gift"),
         btn(ui_btn("ui_btn_s_reactions"), "shop:reactions", style=STYLE_PRIMARY, emoji_key="reaction")],
        [btn(ui_btn("ui_btn_s_boost"), "shop:boost", style=STYLE_PRIMARY, emoji_key="boost")],
        [btn("بــرگـشـت", "nav:main")],
    ])


def recipient_kb(first_name: str) -> InlineKeyboardMarkup:
    clean_name = (first_name or "من")[:24]
    return ikb([
        [btn(f"👤 برای خودم ({clean_name})", "rcpt:self", style=STYLE_SUCCESS)],
        [btn("بــرگـشـت", "nav:shop")],
    ])


def gift_recipient_kb(first_name: str, hide: bool = False, has_comment: bool = False) -> InlineKeyboardMarkup:
    """Recipient keyboard for gifts, with the hide/comment toggles (§9)."""
    clean_name = (first_name or "من")[:24]
    hide_lbl = "🙈 مخفی از پروفایل: روشن ✅" if hide else "🙈 مخفی کردن از پروفایل"
    comm_lbl = "✍️ ویرایش متن همراه ✅" if has_comment else "✍️ افزودن متن همراه"
    return ikb([
        [btn(f"👤 برای خودم ({clean_name})", "rcpt:self", style=STYLE_SUCCESS)],
        [btn(hide_lbl, "giftx:hide", style=STYLE_PRIMARY),
         btn(comm_lbl, "giftx:comment", style=STYLE_PRIMARY)],
        [btn("بــرگـشـت", "nav:shop")],
    ])


def invoice_kb(has_discount_balance: bool, has_code: bool) -> InlineKeyboardMarkup:
    rows = [
        [btn("تــایــیــد ✅", "inv:confirm", style=STYLE_SUCCESS),
         btn("لــغــو خـریـد", "inv:cancel")],
    ]
    second = []
    if has_discount_balance:
        second.append(btn("اعمال تخفیف", "inv:use_discount",
                          style=STYLE_PRIMARY))
    if has_code:
        second.append(btn("حذف کد تخفیف", "inv:remove_code",
                          style=STYLE_DANGER))
    else:
        second.append(btn("اعمال کد تخفیف", "inv:code",
                          style=STYLE_PRIMARY))
    if second:
        rows.append(second)
    return ikb(rows)


def invoice_text(data: dict, user) -> str:
    title = data.get("title", "")
    disc_bal = int(user["discount_balance"]) if user else 0
    lines = [f"🧾 <b>فاکتور خرید {title}</b>".rstrip(), ""]
    if data.get("qty_label"):
        lines.append(f"💫 مقدار خرید: <b>{data['qty_label']}</b>")
    rec_lbl = "🔗 لینک کانال مقصد" if data.get("kind") == "member" else "🔗 دریافت‌کننده"
    lines.append(f"{rec_lbl}: <code>{data.get('recipient', '—')}</code>")
    if data.get("kind") in ("ton_personal", "ton_wallet"):
        memo_val = (data.get("ton_memo") or "").strip()
        lines.append(f"📝 ممو (Memo): <code>{memo_val if memo_val else 'بدون ممو'}</code>")
    if data.get("kind") == "gift":
        hide_st = "بله (مخفی) 🙈" if data.get("gift_hide") else "خیر (نمایش در پروفایل) 👁"
        lines.append(f"👁 مخفی از پروفایل: {hide_st}")
        if data.get("gift_comment"):
            lines.append(f"💬 متن همراه گیفت: {data['gift_comment']}")
    lines.append(f"💰 مبلغ فاکتور: {fmt(data['gross'])} تومان")
    if data.get("flash_percent", 0) > 0 and not data.get("code"):
        lines.append(
            f"⚡️ تخفیف جشنواره همگانی ({data['flash_percent']}%): "
            f"{fmt(data.get('code_discount', 0))} تومان")
    elif data.get("code"):
        lines.append(
            f"🎫 تخفیف کد ({data['code']}): {data['code_percent']}% "
            f"({fmt(data.get('code_discount', 0))} تومان)")
    lines.append(f"🎁 کل موجودی تخفیف شما: {fmt(disc_bal)} تومان")
    max_disc = min(disc_bal, int(data["gross"]))
    lines.append(f"💡 حداکثر تخفیف قابل اعمال: {fmt(max_disc)} تومان")
    if data.get("use_discount"):
        lines.append(
            f"🎁 کسر از موجودی تخفیف: {fmt(data.get('discount_used', 0))} تومان")
    lines.append(f"💳 <b>مبلغ نهایی قابل پرداخت: {fmt(data['payable'])} تومان</b>")
    lines.append("")
    lines.append("💼 در صورتی که جزئیات بالا مورد تأیید شماست ✓ روی دکمه «تــایــیــد ✅» کلیک کنید.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Forced-join gate
# ---------------------------------------------------------------------------

async def is_member(bot: Bot, user_id: int) -> bool:
    if get_setting("gate_enabled") != "1" or user_id in ADMIN_IDS:
        return True
    for ch in required_channels():
        try:
            member = await bot.get_chat_member(ch, user_id)
        except TelegramBadRequest:
            return False
        if member.status in ("left", "kicked"):
            return False
    return True


@router.callback_query(F.data == "gate:check")
async def gate_check(call: CallbackQuery, state: FSMContext):
    if await is_member(call.bot, call.from_user.id):
        await call.answer(GATE_SUCCESS_POPUP, show_alert=True)
        await state.clear()
        user = ensure_user(call.from_user.id, call.from_user.full_name,
                           call.from_user.username)
        try:
            await call.message.delete()
        except TelegramBadRequest:
            pass
        await call.message.answer(
            get_welcome_text(), reply_markup=main_reply_kb(call.from_user.id))
        _ = user
    else:
        await call.answer(GATE_FAIL_POPUP, show_alert=True)


async def require_member(message: Message, state: FSMContext) -> bool:
    """Returns True when the user may continue; otherwise sends the gate."""
    uid = message.from_user.id
    if uid not in ADMIN_IDS:
        if get_setting("bot_enabled") == "0":
            await state.clear()
            await message.answer("⛔️ ربات در حال حاضر جهت بروزرسانی موقتاً غیرفعال است.")
            return False
        u = get_user(uid)
        if u and u["banned"]:
            await state.clear()
            await message.answer("⛔️ حساب کاربری شما توسط مدیریت مسدود شده است.")
            return False
    if await is_member(message.bot, uid):
        return True
    await state.clear()
    await message.answer(gate_text(), reply_markup=gate_kb())
    return False


def is_product_open(key: str) -> bool:
    return get_setting(key) != "0"


# ---------------------------------------------------------------------------
# Waiting-state rule:
# pressing another menu button — or /start / /cancel — ALWAYS exits the
# current FSM state and the newly pressed button works immediately.
# ---------------------------------------------------------------------------

def _match_main_menu_action(text: str):
    if not text:
        return None
    if text == LBL_ADMIN:
        return "admin"
    mapping = {
        LBL_SHOP: show_shop_menu,
        ui_btn("ui_btn_shop"): show_shop_menu,
        LBL_TOPUP: show_topup,
        ui_btn("ui_btn_topup"): show_topup,
        LBL_ACCOUNT: show_account,
        ui_btn("ui_btn_account"): show_account,
        LBL_REFERRAL: show_referral,
        ui_btn("ui_btn_referral"): show_referral,
        LBL_SUPPORT: show_support,
        ui_btn("ui_btn_support"): show_support,
        LBL_TRACK: ask_track_code,
        ui_btn("ui_btn_track"): ask_track_code,
        LBL_TRUST: show_trust,
        ui_btn("ui_btn_trust"): show_trust,
    }
    return mapping.get(text)


@router.message(F.text.func(lambda t: _match_main_menu_action(t) is not None))
async def menu_button_any_state(message: Message, state: FSMContext):
    await state.clear()
    action = _match_main_menu_action(message.text or "")
    if action == "admin":
        if message.from_user.id in ADMIN_IDS:
            await cmd_admin(message, state)
        return
    if not await require_member(message, state):
        return
    ensure_user(message.from_user.id, message.from_user.full_name,
                message.from_user.username)
    await action(message, state)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, command=None):
    await state.clear()
    args = (message.text or "").split(maxsplit=1)
    ref_by = 0
    if len(args) == 2 and args[1].startswith("ref_"):
        try:
            ref_by = int(args[1][4:])
        except ValueError:
            ref_by = 0
    existed = get_user(message.from_user.id) is not None
    ensure_user(message.from_user.id, message.from_user.full_name,
                message.from_user.username, ref_by=ref_by)
    if not existed and get_setting("notify_new_user") == "1":
        uname = f"@{message.from_user.username}" if message.from_user.username else "بدون یوزرنیم"
        for adm_id in ADMIN_IDS:
            try:
                await message.bot.send_message(
                    adm_id,
                    "🔔 <b>عضویت کاربر جدید در دارک پنل</b>\n"
                    f"👤 نام: <b>{message.from_user.full_name}</b>\n"
                    f"🆔 آیدی عددی: <code>{message.from_user.id}</code>\n"
                    f"🔗 یوزرنیم: {uname}\n"
                    + (f"👥 دعوت‌شده توسط: <code>{ref_by}</code>" if ref_by else ""))
            except Exception:
                pass
    if not await require_member(message, state):
        return
    await message.answer(get_welcome_text(), reply_markup=main_reply_kb(message.from_user.id))


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(CANCEL_TEXT, reply_markup=main_reply_kb(message.from_user.id))


@router.message(F.text == "❌ لغو")
async def text_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(CANCEL_TEXT, reply_markup=main_reply_kb(message.from_user.id))


# ---------------------------------------------------------------------------
# Main sections (reply-keyboard destinations)
# ---------------------------------------------------------------------------

async def show_shop_menu(message: Message, state: FSMContext):
    await message.answer(
        get_ui_text("ui_txt_shop"),
        reply_markup=shop_menu_kb())


def support_kb() -> InlineKeyboardMarkup:
    sup1 = get_setting("support_id").lstrip("@") or "DarkPanelSup"
    sup2 = get_setting("support_id_2").lstrip("@") or "DarkPanel_Sup"
    grp = get_setting("support_group").lstrip("@") or "DarkPanel_Chat"
    return ikb([
        [btn("ارتباط غیرمستقیم 📧", url=f"https://t.me/{sup1}",
             style=STYLE_PRIMARY),
         btn("ارتباط مستقیم 💬", url=f"https://t.me/{sup2}",
             style=STYLE_PRIMARY)],
        [btn("گروه دارک پنل 👥", url=f"https://t.me/{grp}",
             style=STYLE_SUCCESS)],
        [btn("بــرگـشـت", "nav:main")],
    ])


async def show_support(message: Message, state: FSMContext):
    await message.answer(
        get_ui_text("ui_txt_support"),
        reply_markup=support_kb())


async def show_trust(message: Message, state: FSMContext):
    trust_txt = get_ui_text("trust_text") or DEFAULT_TRUST_TEXT
    await message.answer(trust_txt, reply_markup=back_kb("nav:main"))


async def ask_track_code(message: Message, state: FSMContext):
    await state.set_state(Account.track_code)
    await message.answer(TRACK_INTRO_TEXT, reply_markup=back_kb("nav:main"))


@router.message(Account.track_code, F.text)
async def track_code_input(message: Message, state: FSMContext):
    code = (message.text or "").strip()
    await state.clear()
    with closing(db()) as conn:
        row = conn.execute(
            "SELECT * FROM orders WHERE tracking_code=?", (code,)).fetchone()
    if row is None:
        await message.answer(TRACK_NOT_FOUND.format(code=code),
                             reply_markup=main_reply_kb(message.from_user.id))
        return
    status_fa = {
        "pending": "⏳ در انتظار انجام",
        "paid": "✅ پرداخت شده — در حال انجام",
        "delivered": "🎉 تحویل داده شده",
        "rejected": "❌ رد شده",
        "refunded": "↩️ بازگشت وجه",
    }.get(row["status"], row["status"])
    await message.answer(
        "🧾 وضعیت سفارش\n"
        "\n"
        f"🔎 کد رهگیری: <code>{row['tracking_code']}</code>\n"
        f"📦 محصول: {row['title']}\n"
        f"💵 مبلغ: {fmt(row['total'])} تومان\n"
        f"📌 وضعیت: {status_fa}",
        reply_markup=main_reply_kb(message.from_user.id))


@router.callback_query(F.data == "nav:main")
async def nav_main(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.answer()
    await call.message.answer(get_welcome_text(), reply_markup=main_reply_kb(call.from_user.id))


@router.callback_query(F.data == "nav:shop")
async def nav_shop(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.answer()
    try:
        await call.message.edit_text(
            "🛍 دسته‌بندی محصولات را انتخاب کنید:", reply_markup=shop_menu_kb())
    except TelegramBadRequest:
        await call.message.answer(
            "🛍 دسته‌بندی محصولات را انتخاب کنید:", reply_markup=shop_menu_kb())


# ---------------------------------------------------------------------------
# Invoice engine (shared by stars / premium / crypto / gifts / reactions)
# FSM data keys: kind, title, qty, qty_label, unit_price, gross, recipient,
#                code, code_percent, code_discount, use_discount,
#                discount_used, payable, extra
# ---------------------------------------------------------------------------

async def open_invoice(message: Message, state: FSMContext, user_id: int | None = None, **inv):
    uid = user_id or message.from_user.id
    user = get_user(uid) or ensure_user(uid)
    inv.setdefault("code", None)
    inv.setdefault("code_percent", 0)
    inv.setdefault("code_discount", 0)
    inv.setdefault("use_discount", False)
    inv.setdefault("discount_used", 0)
    # Apply global automatic flash-sale discount if active and no code applied yet
    try:
        flash_pct = int(float(get_setting("flash_sale_percent") or "0"))
    except ValueError:
        flash_pct = 0
    if flash_pct > 0 and not inv.get("code"):
        inv["flash_percent"] = flash_pct
        inv["code_discount"] = int(inv["gross"] * flash_pct / 100)
    else:
        inv.setdefault("flash_percent", 0)
    inv["payable"] = int(inv["gross"] - inv["code_discount"])
    await state.set_data(inv)
    await state.set_state(None)
    disc_bal = int(user["discount_balance"]) if user else 0
    await message.answer(
        invoice_text(inv, user),
        reply_markup=invoice_kb(disc_bal > 0, bool(inv["code"])))


async def refresh_invoice(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    user = get_user(call.from_user.id) or ensure_user(
        call.from_user.id, call.from_user.full_name, call.from_user.username)
    disc_bal = int(user["discount_balance"]) if user else 0
    try:
        await call.message.edit_text(
            invoice_text(data, user),
            reply_markup=invoice_kb(disc_bal > 0, bool(data.get("code"))))
    except TelegramBadRequest:
        pass


@router.callback_query(F.data == "inv:code")
async def invoice_code_prompt(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.set_state(Shop.discount_code)
    await call.message.answer(
        "🎟 کد تخفیف خود را ارسال کنید:\n"
        "📌 مثال: WelcomeCode\n\n"
        "برای انصراف /cancel را بزنید.")


@router.message(Shop.discount_code, F.text)
async def invoice_code_input(message: Message, state: FSMContext):
    code = (message.text or "").strip()
    with closing(db()) as conn:
        row = conn.execute(
            "SELECT * FROM discount_codes WHERE code=? AND active=1",
            (code,)).fetchone()
    data = await state.get_data()
    if row is None:
        await message.answer(
            "❌ کد تخفیف وارد شده معتبر نیست یا منقضی شده است!\n"
            "دوباره تلاش کنید یا /cancel را بزنید.")
        return
    await state.set_state(None)
    percent = row["percent"]
    code_discount = int(data["gross"] * percent / 100)
    data.update(code=code, code_percent=percent, code_discount=code_discount, flash_percent=0)
    data["payable"] = int(data["gross"] - code_discount - data.get("discount_used", 0))
    await state.set_data(data)
    user = get_user(message.from_user.id)
    if get_setting("notify_discount_used") == "1":
        for adm_id in ADMIN_IDS:
            try:
                await message.bot.send_message(
                    adm_id,
                    f"🎟 کاربر <code>{message.from_user.id}</code> کد تخفیف <code>{code}</code> ({percent}٪) را روی فاکتور {data.get('title','')} اعمال کرد.")
            except Exception:
                pass
    await message.answer(
        f"✅ کد تخفیف «{code}» با {percent}٪ تخفیف اعمال شد.")
    await message.answer(
        invoice_text(data, user),
        reply_markup=invoice_kb(user["discount_balance"] > 0, True))


@router.callback_query(F.data == "inv:remove_code")
async def invoice_remove_code(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    data.update(code=None, code_percent=0, code_discount=0)
    data["payable"] = int(data["gross"] - data.get("discount_used", 0))
    await state.set_data(data)
    await call.answer("🗑 کد تخفیف حذف شد.")
    await refresh_invoice(call, state)


@router.callback_query(F.data == "inv:use_discount")
async def invoice_use_discount(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    user = get_user(call.from_user.id)
    remaining = int(data["gross"] - data.get("code_discount", 0))
    use = min(user["discount_balance"], remaining)
    if use <= 0:
        await call.answer("🎁 موجودی تخفیف شما صفر است.", show_alert=True)
        return
    data["use_discount"] = True
    data["discount_used"] = use
    data["payable"] = remaining - use
    await state.set_data(data)
    await call.answer(f"🎁 {fmt(use)} تومان از موجودی تخفیف شما اعمال شد.")
    await refresh_invoice(call, state)


@router.callback_query(F.data == "inv:cancel")
async def invoice_cancel(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.answer("🚫 خرید لغو شد.")
    try:
        await call.message.edit_text(CANCEL_TEXT, reply_markup=shop_menu_kb())
    except TelegramBadRequest:
        await call.message.answer(CANCEL_TEXT, reply_markup=shop_menu_kb())


@router.callback_query(F.data == "inv:confirm")
async def invoice_confirm(call: CallbackQuery, state: FSMContext):
    if get_setting("orders_locked") == "1" and call.from_user.id not in ADMIN_IDS:
        await call.answer("⛔️ ثبت سفارش در حال حاضر به صورت موقت توسط مدیریت قفل شده است.", show_alert=True)
        return
    data = await state.get_data()
    if not data or "payable" not in data:
        await call.answer("❌ فاکتوری یافت نشد.", show_alert=True)
        return
    user = get_user(call.from_user.id) or ensure_user(
        call.from_user.id, call.from_user.full_name, call.from_user.username)
    payable = int(data["payable"])
    if user["balance"] < payable:
        await call.answer("❌ موجودی کافی نیست!", show_alert=True)
        await call.message.answer(
            insufficient_text(payable, user["balance"]),
            reply_markup=main_reply_kb(call.from_user.id))
        return
    # Deduct: discount balance first (if applied), then main balance.
    if data.get("use_discount") and data.get("discount_used"):
        add_balance(call.from_user.id, -int(data["discount_used"]),
                    "discount_balance")
    if payable:
        add_balance(call.from_user.id, -payable, "balance")
    paid_from = "wallet+discount" if data.get("use_discount") else "wallet"
    extra_parts = []
    if data.get("extra"):
        extra_parts.append(str(data["extra"]))
    if data.get("ton_memo"):
        extra_parts.append(f"memo={data['ton_memo']}")
    if data.get("plan_title"):
        extra_parts.append(f"plan={data['plan_title']}")
    if data.get("qty_label"):
        extra_parts.append(f"qty_label={data['qty_label']}")
    if data.get("gross") is not None:
        extra_parts.append(f"gross={data['gross']}")
    if data.get("code"):
        extra_parts.append(f"code={data['code']}({data.get('code_percent', 0)}%)")
    if data.get("code_discount"):
        extra_parts.append(f"code_disc={data['code_discount']}")
    if data.get("discount_used"):
        extra_parts.append(f"bal_disc={data['discount_used']}")
    extra_str = " | ".join(extra_parts)
    total_paid = payable + int(data.get("discount_used", 0))
    code = create_order(
        call.from_user.id, data["kind"], data["title"], data.get("qty", 0),
        data.get("recipient", ""), total_paid,
        paid_from, extra_str)
    await state.clear()
    await call.answer("✅ پرداخت با موفقیت انجام شد.")
    rec_lbl = "🔗 لینک کانال" if data.get("kind") == "member" else "🎯 دریافت‌کننده"
    memo_line = (
        f"📝 ممو (Memo): <code>{data.get('ton_memo') or 'بدون ممو'}</code>\n"
        if data.get("kind") in ("ton_personal", "ton_wallet") else ""
    )
    await call.message.answer(
        "✅ <b>سفارش شما با موفقیت ثبت شد!</b>\n"
        "\n"
        f"📦 محصول: <b>{data['title']}</b>\n"
        f"💫 مقدار/پلن: <b>{data.get('qty_label', data.get('qty', '—'))}</b>\n"
        f"{rec_lbl}: <code>{data.get('recipient', '—')}</code>\n"
        f"{memo_line}"
        f"💵 مبلغ کل: <b>{fmt(total_paid)} تومان</b>\n"
        f"🔎 کد رهگیری: <code>{code}</code>\n"
        "\n"
        "🚀 سفارش شما ثبت گردید و در حال انجام است.\n"
        "📌 با دکمه «پیگیری سفارش» می‌توانید وضعیت آن را ببینید.",
        reply_markup=main_reply_kb(call.from_user.id))
    await deliver_order(call.bot, code, inv_data=data)


async def send_ton_instant(destination: str, amount_ton: float, memo: str = "") -> tuple[bool, str]:
    """Send TON instantly from the connected Tonkeeper W5 (or v4r2) wallet with optional Memo."""
    seed_raw = (get_setting("ton_seed_phrase") or os.environ.get("TON_SEED_PHRASE", "")).strip()
    api_key = (get_setting("toncenter_api_key") or os.environ.get("TONCENTER_API_KEY", "")).strip()
    version = (get_setting("ton_wallet_version") or "W5").strip().upper()
    words = [w.strip() for w in seed_raw.split() if w.strip()]
    if len(words) not in (12, 24):
        return False, "کیف پول Tonkeeper در پنل ادمین متصل نشده است (۲۴ کلمه تنظیم نشده)."
    try:
        from tonutils.client import ToncenterClient
        from tonutils.wallet import WalletV5R1, WalletV4R2

        client = ToncenterClient(api_key=api_key or None, is_testnet=False)
        wallet_cls = WalletV5R1 if version in ("W5", "V5R1", "V5") else WalletV4R2
        wallet_res = wallet_cls.from_mnemonic(client, words)
        wallet = wallet_res[0] if isinstance(wallet_res, tuple) else wallet_res
        tx_body = memo.strip() if (memo and memo.strip()) else None

        try:
            tx_res = await wallet.transfer(
                destination=destination.strip(),
                amount=float(amount_ton),
                body=tx_body,
            )
        except (TypeError, ValueError):
            from tonutils.wallet.data import TransferData
            tx_res = await wallet.batch_transfer(
                data_list=[
                    TransferData(
                        destination=destination.strip(),
                        amount=float(amount_ton),
                        body=tx_body,
                    )
                ]
            )
        tx_hash = getattr(tx_res, "normalized_hash", None) or str(tx_res)
        return True, tx_hash
    except Exception as exc:
        log.exception("TON instant transfer error")
        return False, str(exc)


async def get_connected_ton_wallet_info() -> tuple[bool, str]:
    """Return (is_connected, address_or_error) for the admin Tonkeeper W5 panel."""
    seed_raw = (get_setting("ton_seed_phrase") or os.environ.get("TON_SEED_PHRASE", "")).strip()
    api_key = (get_setting("toncenter_api_key") or os.environ.get("TONCENTER_API_KEY", "")).strip()
    version = (get_setting("ton_wallet_version") or "W5").strip().upper()
    words = [w.strip() for w in seed_raw.split() if w.strip()]
    if len(words) not in (12, 24):
        return False, "متصل نیست ❌"
    try:
        from tonutils.client import ToncenterClient
        from tonutils.wallet import WalletV5R1, WalletV4R2

        client = ToncenterClient(api_key=api_key or None, is_testnet=False)
        wallet_cls = WalletV5R1 if version in ("W5", "V5R1", "V5") else WalletV4R2
        wallet_res = wallet_cls.from_mnemonic(client, words)
        wallet = wallet_res[0] if isinstance(wallet_res, tuple) else wallet_res
        try:
            addr = wallet.address.to_str(is_user_friendly=True, is_bounceable=False)
        except TypeError:
            addr = wallet.address.to_str()
        return True, addr
    except Exception as exc:
        return False, f"خطا در کلیدها: {exc}"


def _mask_recipient(rec: str) -> str:
    rec = (rec or "—").strip()
    if len(rec) > 16 and not rec.startswith("http"):
        return f"{rec[:6]}...{rec[-6:]}"
    if rec.startswith("@") and len(rec) > 5:
        return f"{rec[:4]}***{rec[-2:]}"
    return rec


async def send_purchase_report_to_channel(bot: Bot, order, buyer, inv_data: dict | None = None,
                                          tx_hash_info: str = "") -> None:
    """Send a complete, product-specific purchase report to the configured report_channel
    with a blue inline button linking to the bot.
    """
    ch = (get_setting("report_channel") or "").strip()
    if not ch or ch == "0":
        return
    inv_data = inv_data or {}
    kind = order["kind"]
    code = order["tracking_code"]
    qty = order["qty"]
    rec_masked = _mask_recipient(order["recipient"])
    buyer_id_str = str(buyer["id"]) if buyer else str(order["user_id"])
    masked_uid = buyer_id_str[:3] + "***" + buyer_id_str[-2:] if len(buyer_id_str) > 5 else buyer_id_str
    buyer_name = (buyer["name"] if buyer and buyer["name"] else "کاربر دارک پنل")
    now_str = time.strftime("%Y/%m/%d - %H:%M")

    if kind == "stars":
        header = "⭐️ <b>گزارش خرید موفق استارز تلگرام</b> ⭐️"
        prod_lines = [
            "📦 نوع محصول: <b>استارز تلگرام (Telegram Stars)</b>",
            f"✨ تعداد استارز: <b>{int(qty)} ⭐️</b>",
            f"🎯 اکانت دریافت‌کننده: <code>{rec_masked}</code>",
        ]
    elif kind == "member":
        header = "👥 <b>گزارش ثبت سفارش ممبر فیک تلگرام</b> 👥"
        prod_lines = [
            f"📦 پلن انتخابی: <b>{order['title']}</b>",
            f"🔢 تعداد ممبر درخواستی: <b>{fmt(int(qty))} عدد</b>",
            f"🔗 کانال مقصد: <code>{rec_masked}</code>",
        ]
    elif kind in ("ton_personal", "ton_wallet"):
        header = "💎 <b>گزارش خرید و واریز آنی ارز تون (TON)</b> 💎"
        prod_lines = [
            f"📦 نوع سفارش: <b>{order['title']}</b>",
            f"🪙 مقدار ارز: <b>{fmt(qty)} TON</b>",
            f"👛 کیف پول مقصد: <code>{rec_masked}</code>",
        ]
        if tx_hash_info:
            prod_lines.append(f"🔗 هش تراکنش: <code>{tx_hash_info[:18]}...</code>")
    elif kind == "gift":
        header = "🎁 <b>گزارش ارسال گیفت استارزی تلگرام</b> 🎁"
        gift_label = inv_data.get("qty_label") or order["title"]
        prod_lines = [
            "📦 نوع محصول: <b>گیفت استارزی تلگرام</b>",
            f"🎀 مشخصات گیفت: <b>{gift_label}</b>",
            f"🔢 تعداد: <b>{int(qty) if qty else 1} عدد</b>",
            f"🎯 اکانت دریافت‌کننده: <code>{rec_masked}</code>",
        ]
    elif kind == "reaction":
        header = "❤️ <b>گزارش ثبت ری‌اکشن استارزی تلگرام</b> ❤️"
        prod_lines = [
            "📦 نوع محصول: <b>ری‌اکشن استارزی پست</b>",
            f"⚡️ تعداد ری‌اکشن: <b>{int(qty)} عدد ⭐️</b>",
            f"🔗 پست هدف: <code>{order['recipient']}</code>",
        ]
    else:
        header = "🛍 <b>گزارش خرید موفق از دارک پنل</b> 🛍"
        prod_lines = [
            f"📦 محصول: <b>{order['title']}</b>",
            f"🔢 مقدار: <b>{fmt(qty)}</b>",
            f"🎯 دریافت‌کننده: <code>{rec_masked}</code>",
        ]

    report_text = (
        f"{header}\n"
        "━━━━━━━━━━━━━━━\n"
        + "\n".join(prod_lines)
        + "\n"
        f"👤 خریدار: <b>{buyer_name}</b> (<code>{masked_uid}</code>)\n"
        f"💵 مبلغ کل سفارش: <b>{fmt(order['total'])} تومان</b>\n"
        f"🔎 کد رهگیری: <code>{code}</code>\n"
        f"📅 تاریخ و ساعت: <code>{now_str}</code>\n"
        "✅ وضعیت: <b>ثبت و تحویل موفق</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "🌟 <b>دارک پنل؛ مرجع تخصصی استارز، ممبر و تون تلگرام</b>"
    )
    bot_url = f"https://t.me/{BOT_USERNAME}" if BOT_USERNAME else "https://t.me/"
    kb = ikb([[btn("🤖 ورود به ربات دارک پنل", url=bot_url, style=STYLE_PRIMARY)]])
    try:
        target_chat = int(ch) if ch.lstrip("-").isdigit() else ch
        await bot.send_message(target_chat, report_text, reply_markup=kb)
    except Exception as exc:
        log.warning("Could not send purchase report to channel %s: %s", ch, exc)


async def send_full_order_details_to_admins(bot: Bot, order, buyer, inv_data: dict | None = None,
                                            status_note: str = "", tx_hash_info: str = "",
                                            with_action_buttons: bool = True) -> None:
    """Send complete order + buyer details to all admins whenever an order is placed."""
    inv_data = inv_data or {}
    code = order["tracking_code"]
    b_name = buyer["name"] if buyer else "—"
    b_uname = f"@{buyer['username']}" if buyer and buyer["username"] else "بدون یوزرنیم"
    b_phone = buyer["phone"] if buyer and buyer["phone"] else "تایید نشده"
    b_bal = fmt(buyer["balance"]) if buyer else "0"
    qty_label = inv_data.get("qty_label") or fmt(order["qty"])
    gross = inv_data.get("gross", order["total"])
    code_used = inv_data.get("code") or "—"
    code_disc = inv_data.get("code_discount", 0)
    bal_disc = inv_data.get("discount_used", 0)
    payable = inv_data.get("payable", order["total"])

    extra_detail_lines = ""
    if order["kind"] == "gift":
        hide_flag = "بله (مخفی از پروفایل) 🙈" if inv_data.get("gift_hide") else "خیر (نمایش در پروفایل) 👁"
        g_comm = inv_data.get("gift_comment") or "بدون متن همراه"
        extra_detail_lines = (
            f"• مخفی شدن گیفت: <b>{hide_flag}</b>\n"
            f"• متن همراه گیفت: <code>{g_comm}</code>\n"
        )
    elif order["kind"] == "member":
        extra_detail_lines = (
            f"• پلن ممبر فیک: <b>{order['title']}</b>\n"
            f"• تعداد ممبر درخواستی: <b>{fmt(int(order['qty']))} عدد</b>\n"
            f"• لینک عمومی/خصوصی کانال:\n<code>{order['recipient']}</code>\n"
        )
    elif order["kind"] in ("ton_personal", "ton_wallet"):
        memo_str = inv_data.get("ton_memo") or "بدون ممو"
        extra_detail_lines = f"• ممو (Memo) کیف پول: <code>{memo_str}</code>\n"

    tx_line = f"🔗 هش تراکنش شبکه:\n<code>{tx_hash_info}</code>\n" if tx_hash_info else ""
    now_str = time.strftime("%Y/%m/%d - %H:%M:%S")

    admin_text = (
        "🛎 <b>گزارش کامل سفارش جدید در دارک پنل</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"🔎 کد رهگیری: <code>{code}</code>\n"
        f"📌 وضعیت: <b>{status_note or order['status']}</b>\n"
        f"📅 زمان ثبت: <code>{now_str}</code>\n"
        "━━━━━━━━━━━━━━━\n"
        "📦 <b>مشخصات کامل محصول:</b>\n"
        f"• نوع سرویس: <code>{order['kind']}</code>\n"
        f"• عنوان محصول: <b>{order['title']}</b>\n"
        f"• مقدار / پلن: <b>{qty_label}</b>\n"
        f"• مقصد / گیرنده / لینک کانال:\n<code>{order['recipient']}</code>\n"
        f"{extra_detail_lines}"
        + (f"• جزئیات تکمیلی: <code>{order['extra']}</code>\n" if order["extra"] else "")
        + "━━━━━━━━━━━━━━━\n"
        "💵 <b>جزئیات مالی سفارش:</b>\n"
        f"• مبلغ اولیه فاکتور: <b>{fmt(gross)} تومان</b>\n"
        f"• کد تخفیف: <code>{code_used}</code> ({fmt(code_disc)} تومان)\n"
        f"• کسر از موجودی تخفیف: <b>{fmt(bal_disc)} تومان</b>\n"
        f"• کسر از کیف پول اصلی: <b>{fmt(payable)} تومان</b>\n"
        f"• جمع پرداخت‌شده: <b>{fmt(order['total'])} تومان</b>\n"
        f"{tx_line}"
        "━━━━━━━━━━━━━━━\n"
        "👤 <b>مشخصات کامل خریدار:</b>\n"
        f"• نام: <b>{b_name}</b>\n"
        f"• آیدی عددی: <code>{order['user_id']}</code>\n"
        f"• یوزرنیم: {b_uname}\n"
        f"• شماره موبایل: <code>{b_phone}</code>\n"
        f"• موجودی فعلی کیف پول: <b>{b_bal} تومان</b>"
    )
    markup = None
    if with_action_buttons:
        if order["kind"] in ("ton_personal", "ton_wallet") and tx_hash_info:
            # Automatic TON transfer already succeeded
            markup = ikb([[
                btn("🔄 ارسال مجدد پیام تکمیل به کاربر", f"admok:{code}", style=STYLE_PRIMARY),
            ]])
        else:
            # Non-TON products (fake members, stars, gifts, reactions) or failed TON awaiting manual completion
            markup = ikb([
                [btn("✅ انجام شد (ارسال پیام تکمیل با جزئیات به کاربر)", f"admok:{code}", style=STYLE_SUCCESS)],
                [btn("❌ رد سفارش و بازگشت وجه به کیف پول", f"admno:{code}", style=STYLE_DANGER)],
            ])
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, admin_text, reply_markup=markup)
        except Exception:
            pass


def _extract_order_memo(order, inv_data: dict | None) -> str:
    if inv_data and inv_data.get("ton_memo"):
        return str(inv_data["ton_memo"]).strip()
    extra = order["extra"] or ""
    for part in extra.split(" | "):
        if part.startswith("memo="):
            return part[5:].strip()
    return ""


def _parse_order_extra_kv(extra_str: str) -> dict[str, str]:
    res: dict[str, str] = {}
    if not extra_str:
        return res
    for chunk in extra_str.split(" | "):
        for sub in chunk.split(";"):
            if "=" in sub:
                k, _, v = sub.partition("=")
                res[k.strip()] = v.strip()
    return res


def build_order_completed_user_text(order) -> str:
    """Build a detailed, product-specific 'سفارش شما با موفقیت انجام شد' message for the user."""
    kind = order["kind"]
    code = order["tracking_code"]
    qty = order["qty"]
    rec = order["recipient"] or "—"
    total = order["total"]
    now_str = time.strftime("%Y/%m/%d - %H:%M:%S")
    kv = _parse_order_extra_kv(order["extra"] or "")

    if kind == "member":
        plan_name = kv.get("plan") or order["title"]
        details = (
            "📦 نوع سرویس: <b>خرید ممبر فیک تلگرام (تضمینی و بدون ریزش)</b>\n"
            f"📋 پلن انتخابی: <b>{plan_name}</b>\n"
            f"👥 تعداد ممبر درخواستی: <b>{fmt(int(qty))} عدد</b>\n"
            f"🔗 لینک کانال مقصد:\n<code>{rec}</code>\n"
        )
    elif kind == "stars":
        details = (
            "📦 نوع سرویس: <b>خرید استارز تلگرام (Telegram Stars)</b>\n"
            f"⭐️ تعداد استارز واریزشده: <b>{fmt(int(qty))} عدد ⭐️</b>\n"
            f"🎯 اکانت دریافت‌کننده: <code>{rec}</code>\n"
        )
    elif kind == "gift":
        hide_val = kv.get("hide", "0") == "1"
        hide_str = "بله (ارسال به صورت مخفی) 🙈" if hide_val else "خیر (نمایش نام در پروفایل) 👁"
        comm_str = kv.get("comment") or "بدون متن همراه"
        qty_lbl = kv.get("qty_label") or f"{int(qty) if qty else 1} عدد"
        details = (
            "📦 نوع سرویس: <b>ارسال گیفت استارزی تلگرام</b>\n"
            f"🎁 مشخصات گیفت: <b>{order['title']}</b>\n"
            f"🔢 تعداد ارسالی: <b>{qty_lbl}</b>\n"
            f"🎯 اکانت دریافت‌کننده: <code>{rec}</code>\n"
            f"👁 مخفی بودن نام فرستنده: <b>{hide_str}</b>\n"
            f"💬 متن همراه گیفت: <code>{comm_str}</code>\n"
        )
    elif kind == "reaction":
        details = (
            "📦 نوع سرویس: <b>ثبت ری‌اکشن استارزی پست تلگرام</b>\n"
            f"❤️ تعداد ری‌اکشن ثبت‌شده: <b>{fmt(int(qty))} عدد ⭐️</b>\n"
            f"🔗 لینک پست کانال:\n<code>{rec}</code>\n"
        )
    else:
        details = (
            f"📦 محصول: <b>{order['title']}</b>\n"
            f"🔢 مقدار: <b>{fmt(qty)}</b>\n"
            f"🎯 دریافت‌کننده / مقصد: <code>{rec}</code>\n"
        )

    return (
        "🎉 <b>سفارش شما با موفقیت انجام و تکمیل شد!</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"{details}"
        f"💵 مبلغ کل سفارش: <b>{fmt(total)} تومان</b>\n"
        f"🔎 کد رهگیری سفارش: <code>{code}</code>\n"
        f"📅 تاریخ و ساعت تکمیل: <code>{now_str}</code>\n"
        "📌 وضعیت نهایی: <b>✅ انجام شد</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "🌟 از خرید و اعتماد شما به <b>دارک پنل</b> سپاسگزاریم!"
    )


def _credit_buyer_points_and_referral(bot: Bot, order, buyer) -> None:
    """Credit points and referral commission for a newly paid order."""
    if buyer is None:
        return
    points = max(1, int(order["total"]) // 100000)
    add_balance(buyer["id"], points, "points")

    if buyer["ref_by"]:
        referrer = get_user(buyer["ref_by"])
        if referrer is not None:
            pct = referral_percent(referrer["ref_count"])
            commission = int(order["total"] * pct / 100)
            if commission > 0:
                add_balance(referrer["id"], commission, "balance")
                add_balance(referrer["id"], commission, "ref_earnings")
                add_balance(referrer["id"], commission, "total_ref_earned")
                asyncio.create_task(_notify_referrer_commission(bot, referrer["id"], commission, pct))


async def _notify_referrer_commission(bot: Bot, referrer_id: int, commission: int, pct: int) -> None:
    try:
        await bot.send_message(
            referrer_id,
            "🎉 <b>پاداش زیرمجموعه‌گیری به کیف پول شما اضافه شد!</b>\n\n"
            f"💰 مبلغ <b>{fmt(commission)} تومان</b> ({pct}٪ از خرید زیرمجموعه شما) "
            "مستقیماً به موجودی کیف پول شما در ربات اضافه گردید.\n"
            "🛍 هم‌اکنون می‌توانید با این موجودی از خدمات و محصولات ربات خرید کنید.")
    except Exception:
        pass


async def deliver_order(bot: Bot, tracking_code: str, inv_data: dict | None = None) -> None:
    """Process a newly paid order.

    - For `ton_personal` (and `ton_wallet`): automatically transfers TON from the
      connected Tonkeeper W5 wallet and immediately notifies the buyer with glass
      inline buttons containing the transaction hash.
    - For all other products (`member`, `stars`, `gift`, `reaction`, etc.): marks
      the order as `paid` (waiting for admin execution) and sends the full order
      card to all admins with the `✅ انجام شد` button so when the admin taps it,
      the buyer receives the complete `سفارش شما با موفقیت انجام شد` message with
      all order details.
    """
    with closing(db()) as conn:
        order = conn.execute(
            "SELECT * FROM orders WHERE tracking_code=?",
            (tracking_code,)).fetchone()
    if order is None:
        return

    buyer = get_user(order["user_id"])
    tx_hash_info = ""
    order_memo = _extract_order_memo(order, inv_data)

    # Credit buyer points & referral commission on initial order payment
    if order["status"] == "pending":
        _credit_buyer_points_and_referral(bot, order, buyer)

    # 1) Instant automatic payout for TON wallet orders
    if order["kind"] in ("ton_personal", "ton_wallet"):
        ok, result = await send_ton_instant(order["recipient"], float(order["qty"]), memo=order_memo)
        if not ok:
            set_order_status(tracking_code, "paid")
            await send_full_order_details_to_admins(
                bot, order, buyer, inv_data=inv_data,
                status_note=f"⚠️ خطا در واریز آنی تون: {result}",
                with_action_buttons=True)
            return
        tx_hash_info = result
        set_order_status(tracking_code, "delivered")

        if buyer is not None:
            short_hash = (tx_hash_info[:16] + "...") if len(tx_hash_info) > 16 else (tx_hash_info or "ثبت‌شده")
            tx_url = (
                f"https://tonviewer.com/transaction/{tx_hash_info}"
                if tx_hash_info and len(tx_hash_info) >= 20 and " " not in tx_hash_info
                else f"https://tonviewer.com/{order['recipient']}"
            )
            wallet_url = f"https://tonviewer.com/{order['recipient']}"
            glass_kb = ikb([
                [btn(f"🔗 هش تراکنش: {short_hash}", url=tx_url, style=STYLE_PRIMARY)],
                [btn("🔍 استعلام کیف پول در Tonviewer", url=wallet_url, style=STYLE_SUCCESS)],
            ])
            memo_line = f"📝 ممو (Memo): <code>{order_memo}</code>\n" if order_memo else "📝 ممو (Memo): <b>بدون ممو</b>\n"
            try:
                await bot.send_message(
                    buyer["id"],
                    "🎉 <b>سفارش شما به صورت خودکار انجام و به کیف پولتان واریز شد!</b>\n"
                    "━━━━━━━━━━━━━━━\n"
                    f"📦 محصول: <b>{order['title']}</b>\n"
                    f"💎 مقدار واریزشده: <b>{fmt(order['qty'])} TON</b>\n"
                    f"👛 آدرس کیف پول مقصد:\n<code>{order['recipient']}</code>\n"
                    f"{memo_line}"
                    f"🔎 کد رهگیری سفارش: <code>{tracking_code}</code>\n"
                    + (f"🔗 هش تراکنش شبکه:\n<code>{tx_hash_info}</code>\n" if tx_hash_info else "")
                    + "━━━━━━━━━━━━━━━\n"
                    "⚡️ واریز آنی توسط دارک پنل انجام شد. از دکمه شیشه‌ای زیر می‌توانید تراکنش خود را در بلاکچین مشاهده کنید 👇",
                    reply_markup=glass_kb)
            except Exception:
                pass

        await send_full_order_details_to_admins(
            bot, order, buyer, inv_data=inv_data,
            status_note="✅ واریز آنی تون به صورت خودکار انجام شد",
            tx_hash_info=tx_hash_info,
            with_action_buttons=True)
        await send_purchase_report_to_channel(
            bot, order, buyer, inv_data=inv_data, tx_hash_info=tx_hash_info)
        return

    # 2) Non-TON products (fake members, stars, gifts, reactions, etc.):
    # Keep status as 'paid' (waiting for admin) and send admin card with '✅ انجام شد' button
    set_order_status(tracking_code, "paid")
    await send_full_order_details_to_admins(
        bot, order, buyer, inv_data=inv_data,
        status_note="⏳ پرداخت‌شده — منتظر انجام توسط ادمین (روی «✅ انجام شد» بزنید)",
        with_action_buttons=True)


async def complete_order_by_admin(bot: Bot, tracking_code: str) -> tuple[bool, str]:
    """Mark a non-TON order (or retry a TON order) as completed by admin and
    send the full detailed 'سفارش شما با موفقیت انجام شد' message to the buyer.
    """
    with closing(db()) as conn:
        order = conn.execute(
            "SELECT * FROM orders WHERE tracking_code=?",
            (tracking_code,)).fetchone()
    if order is None:
        return False, "❌ سفارش یافت نشد."

    if order["kind"] in ("ton_personal", "ton_wallet") and order["status"] != "delivered":
        await deliver_order(bot, tracking_code)
        with closing(db()) as conn:
            updated = conn.execute(
                "SELECT * FROM orders WHERE tracking_code=?",
                (tracking_code,)).fetchone()
        if updated and updated["status"] == "delivered":
            return True, "✅ واریز آنی تون با موفقیت انجام شد و پیام تکمیل سفارش برای کاربر ارسال گردید."
        return False, "⚠️ تلاش مجدد واریز آنی تون ناموفق بود؛ تنظیمات ولت یا موجودی ولت را بررسی کنید."

    was_already_delivered = (order["status"] == "delivered")
    set_order_status(tracking_code, "delivered")
    buyer = get_user(order["user_id"])

    # Send full detailed completion message to the user
    completion_text = build_order_completed_user_text(order)
    try:
        await bot.send_message(order["user_id"], completion_text)
    except Exception as exc:
        log.warning("Could not send completion message to user %s: %s", order["user_id"], exc)

    # Send report to the purchase report channel on first completion
    if not was_already_delivered:
        await send_purchase_report_to_channel(bot, order, buyer)

    return True, "✅ سفارش «انجام شد» علامت‌گذاری گردید و پیام تکمیل سفارش با تمامی جزئیات برای کاربر ارسال شد."


# ---------------------------------------------------------------------------
# Stars (§6) — Live & Exact Per-Star Price from Nobitex + Admin Profit
# ---------------------------------------------------------------------------

def stars_kb() -> InlineKeyboardMarkup:
    return ikb([
        [btn("محاسبه با موجودی من", "stars:calc", style=STYLE_PRIMARY),
         btn("بــرگـشـت", "nav:shop")],
    ])


@router.callback_query(F.data == "shop:stars")
async def stars_start(call: CallbackQuery, state: FSMContext):
    if not is_product_open("prod_stars"):
        await call.answer(PRODUCT_CLOSED_TEXT, show_alert=True)
        return
    await call.answer()
    live_star, _, _, _, _ = await get_effective_star_price()
    await state.set_state(Shop.stars_qty)
    await state.set_data({"kind": "stars", "unit_price": live_star})
    await call.message.answer(stars_intro_text(live_star), reply_markup=stars_kb())


@router.callback_query(F.data == "stars:calc", Shop.stars_qty)
async def stars_calc(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id) or ensure_user(
        call.from_user.id, call.from_user.full_name, call.from_user.username)
    unit, _, _, _, _ = await get_effective_star_price()
    min_s = get_min_stars()
    affordable = int(user["balance"] // unit) if unit else 0
    if affordable < min_s:
        need = int(round(min_s * unit))
        await call.answer()
        await call.message.answer(
            "❌ موجودی ناکافی!\n"
            f"💰 موجودی اصلی شما: {fmt(user['balance'])} تومان\n"
            f"🎁 موجودی تخفیف: {fmt(user['discount_balance'])} تومان\n"
            f"💹 قیمت لحظه‌ای هر ۱ استارز: {fmt(unit)} تومان\n"
            f"‼️ راهکار: شما می‌توانید حساب موجودی اصلی خود را به مبلغ {fmt(need)} تومان شارژ کنید و حداقل {min_s} استارز را خریداری کنید!")
        return
    data = await state.get_data()
    data.update(kind="stars", qty=affordable, unit_price=unit)
    await state.set_data(data)
    await state.set_state(Shop.recipient)
    await call.answer()
    await call.message.answer(
        RECIPIENT_TEXT, reply_markup=recipient_kb(call.from_user.first_name))


@router.message(Shop.stars_qty, F.text)
async def stars_qty_input(message: Message, state: FSMContext):
    text = (message.text or "").strip()
    if not text.isdigit():
        await message.answer("❌ لطفاً فقط عدد انگلیسی ارسال کنید.\n📌 مثال: 100")
        return
    qty = int(text)
    min_s = get_min_stars()
    if qty < min_s:
        await message.answer(
            f"❌ حداقل خرید استارز {min_s} عدد است!\n"
            f"🔢 تعداد وارد شده: {qty}\n"
            "لطفاً تعداد بیشتری وارد کنید.")
        return
    live_star, _, _, _, _ = await get_effective_star_price()
    data = await state.get_data()
    data.update(kind="stars", qty=qty, unit_price=live_star)
    await state.set_data(data)
    await state.set_state(Shop.recipient)
    await message.answer(
        RECIPIENT_TEXT, reply_markup=recipient_kb(message.from_user.first_name))


async def after_recipient(message_or_call, state: FSMContext, recipient: str):
    """Build the invoice once the recipient is known (shared by shops)."""
    data = await state.get_data()
    kind = data.get("kind")
    if not kind:
        msg = message_or_call.message if isinstance(message_or_call, CallbackQuery) else message_or_call
        await msg.answer("⚠️ جلسه خرید منقضی شده است؛ لطفاً دوباره محصول مورد نظر را انتخاب کنید.",
                         reply_markup=shop_menu_kb())
        return

    # Normalize recipient formatting for Telegram username products
    recipient = (recipient or "").strip()
    if kind in ("stars", "gift"):
        clean = recipient.replace("https://t.me/", "").replace("http://t.me/", "").replace("t.me/", "").strip().lstrip("@")
        recipient = f"@{clean}" if not clean.isdigit() else clean

    data["recipient"] = recipient
    if kind == "stars":
        live_star, _, _, _, _ = await get_effective_star_price()
        unit = float(live_star)
        qty = int(data.get("qty", get_min_stars()))
        gross = int(round(qty * unit))
        data.update(title=f"⭐️ استارز تلگرام ({qty} عدد)",
                    qty=qty,
                    qty_label=f"{qty} استارز ⭐️ (هر عدد {fmt(int(unit))} تومان)",
                    unit_price=unit,
                    gross=gross)
    elif kind == "member":
        plan_title = data.get("plan_title", "ممبر فیک تضمینی بدون ریزش")
        qty = int(data.get("qty", get_min_members()))
        price_1000 = float(data.get("price_per_1000", 25000))
        gross = int(round((qty / 1000.0) * price_1000))
        data.update(
            title=f"👥 {plan_title}",
            qty=qty,
            qty_label=f"{fmt(qty)} عدد ({plan_title})",
            unit_price=price_1000 / 1000.0,
            gross=gross,
            extra=f"channel={recipient};plan={plan_title};qty={qty}",
        )
    elif kind == "gift":
        g_stars = int(data.get("gift_stars", 15))
        g_qty = int(data.get("gift_qty", 1))
        g_name = data.get("gift_name", "گیفت استارزی")
        single_gift_price, _, _, _, _ = await get_effective_gift_price(g_stars)
        gross = int(round(single_gift_price * g_qty))
        data["extra"] = (
            f"comment={data.get('gift_comment', '')};"
            f"hide={int(bool(data.get('gift_hide')))}"
        )
        data.update(
            title=f"🎁 گیفت {g_name} ({g_stars} ⭐️)",
            qty=g_qty,
            qty_label=f"{g_qty} عدد گیفت {g_name} ({g_stars} ⭐️ — هر عدد {fmt(single_gift_price)} تومان)",
            unit_price=single_gift_price,
            gross=gross)
    elif kind in ("ton_wallet", "ton_personal"):
        data["gross"] = int(round(float(data["qty"]) * float(data["unit_price"])))
    elif kind == "reaction":
        live_star, _, _, _, _ = await get_effective_star_price()
        unit = live_star / 10.0
        data["unit_price"] = unit
        qty = int(data.get("qty", 5))
        data.update(title=f"❤️ ری‌اکشن استارزی تلگرام ({qty} عدد)",
                    qty=qty,
                    qty_label=f"{qty} ری‌اکشن استارزی ⭐️",
                    gross=int(round(qty * unit)))
    await state.set_data(data)
    user_id = message_or_call.from_user.id
    ensure_user(user_id, message_or_call.from_user.full_name,
                message_or_call.from_user.username)
    msg = message_or_call.message if isinstance(message_or_call, CallbackQuery) \
        else message_or_call
    await open_invoice(msg, state, user_id=user_id, **data)


@router.callback_query(F.data == "rcpt:self")
async def recipient_self(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if not data or not data.get("kind"):
        await call.answer("⚠️ لطفاً ابتدا محصول مورد نظر خود را انتخاب کنید.", show_alert=True)
        return
    await call.answer("✅ اکانت خودتان انتخاب شد.")
    recip = f"@{call.from_user.username}" if call.from_user.username \
        else str(call.from_user.id)
    await after_recipient(call, state, recip)


def ton_memo_choice_kb() -> InlineKeyboardMarkup:
    return ikb([
        [btn("✍️ وارد کردن ممو (Memo)", "tonmemo:enter", style=STYLE_PRIMARY),
         btn("⏭ رد کردن (بدون ممو)", "tonmemo:skip", style=STYLE_SUCCESS)],
        [btn("بــرگـشـت", "nav:shop")],
    ])


@router.message(Shop.recipient, F.text)
async def recipient_input(message: Message, state: FSMContext):
    recip = (message.text or "").strip()
    data = await state.get_data()
    kind = data.get("kind", "")
    if kind in ("stars", "gift"):
        clean = recip.replace("https://t.me/", "").replace("http://t.me/", "").replace("t.me/", "").strip().lstrip("@")
        if len(clean) < 3 or " " in clean:
            await message.answer(
                "❌ یوزرنیم (آیدی) وارد شده معتبر نیست!\n"
                "📌 لطفاً یوزرنیم تلگرام گیرنده را به صورت <code>Pedarfarsi</code> یا <code>@Pedarfarsi</code> ارسال کنید\n"
                "و یا روی دکمه <b>«👤 برای خودم»</b> کلیک کنید:")
            return
        await after_recipient(message, state, f"@{clean}")
        return
    if len(recip) < 3:
        await message.answer("❌ آدرس یا آیدی گیرنده معتبر نیست، دوباره ارسال کنید:")
        return
    # For TON orders: before opening the invoice, ask if the wallet has a Memo
    if kind in ("ton_personal", "ton_wallet"):
        data["recipient"] = recip
        await state.set_data(data)
        await state.set_state(None)
        await message.answer(
            "📝 <b>آیا ولت مقصد شما ممو (Memo / تگ) دارد؟</b>\n"
            "━━━━━━━━━━━━━━━\n"
            f"👛 آدرس ولت وارد شده:\n<code>{recip}</code>\n"
            f"💎 مقدار تون: <b>{fmt(data.get('qty', 0))} TON</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "💡 اگر به ولت‌های شخصی مثل <b>Tonkeeper</b> واریز می‌کنید، ممو نیاز نیست و روی <b>«⏭ رد کردن (بدون ممو)»</b> بزنید.\n"
            "اگر به صرافی واریز می‌کنید و ولت شما ممو دارد، روی <b>«✍️ وارد کردن ممو»</b> بزنید:",
            reply_markup=ton_memo_choice_kb())
        return
    await after_recipient(message, state, recip)


@router.callback_query(F.data == "tonmemo:skip")
async def ton_memo_skip(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if not data or not data.get("recipient"):
        await call.answer("⚠️ اطلاعات سفارش یافت نشد؛ لطفاً دوباره از منو اقدام کنید.", show_alert=True)
        return
    data["ton_memo"] = ""
    await state.set_data(data)
    await call.answer("✅ ارسال بدون ممو انتخاب شد.")
    await after_recipient(call, state, data["recipient"])


@router.callback_query(F.data == "tonmemo:enter")
async def ton_memo_enter_prompt(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if not data or not data.get("recipient"):
        await call.answer("⚠️ اطلاعات سفارش یافت نشد؛ لطفاً دوباره از منو اقدام کنید.", show_alert=True)
        return
    await call.answer()
    await state.set_state(Shop.ton_memo_input)
    await call.message.answer(
        "✍️ <b>لطفاً ممو (Memo / تگ) کیف پول مقصد خود را ارسال کنید:</b>\n\n"
        "📌 اگر منصرف شدید و می‌خواهید بدون ممو ارسال شود، روی دکمه زیر بزنید:",
        reply_markup=ikb([[btn("⏭ رد کردن (بدون ممو)", "tonmemo:skip", style=STYLE_SUCCESS)]]))


@router.message(Shop.ton_memo_input, F.text)
async def ton_memo_input_received(message: Message, state: FSMContext):
    memo = (message.text or "").strip()
    if len(memo) > 120:
        await message.answer("❌ طول ممو بیش از حد مجاز است! لطفاً مموی صحیح را ارسال کنید:")
        return
    data = await state.get_data()
    data["ton_memo"] = memo
    await state.set_data(data)
    await message.answer(f"✅ ممو (<code>{memo}</code>) برای تراکنش ثبت شد.")
    await after_recipient(message, state, data["recipient"])


# ---------------------------------------------------------------------------
# Telegram Member Shop (§7 — Replaces Premium)
# ---------------------------------------------------------------------------

FAKE_MEMBER_PLANS = [
    ("1", "ممبر فیک 3 روز تضمینی بدون ریزش", "mem_plan_1"),
    ("2", "ممبر فیک تضمینی 7 روز بدون ریزش", "mem_plan_2"),
    ("3", "ممبر فیک 14 روز تضمینی بدون ریزش", "mem_plan_3"),
    ("4", "ممبر فیک تضمینی 1 ماه بدون ریزش", "mem_plan_4"),
    ("5", "ممبر فیک ایرانی 2 ماه تضمینی بدون ریزش", "mem_plan_5"),
    ("6", "ممبر فیک 3 ماه تضمینی بدون ریزش", "mem_plan_6"),
    ("7", "ممبر فیک 6 ماه تضمینی بدون ریزش", "mem_plan_7"),
]


def members_category_kb() -> InlineKeyboardMarkup:
    return ikb([
        [btn("👤 خرید ممبر فیک تلگرام", "members:fake", style=STYLE_SUCCESS)],
        [btn("بــرگـشـت", "nav:shop")],
    ])


def fake_members_plans_kb() -> InlineKeyboardMarkup:
    rows = []
    for plan_id, plan_title, setting_key in FAKE_MEMBER_PLANS:
        p_1000 = int(round(price(setting_key)))
        rows.append([
            btn(
                f"👤 {plan_title} | هر ۱۰۰۰ عدد {fmt(p_1000)} تومان",
                f"mplan:{plan_id}",
                style=STYLE_PRIMARY,
            )
        ])
    rows.append([btn("بــرگـشـت", "shop:members")])
    return ikb(rows)


@router.callback_query(F.data == "shop:members")
async def members_start(call: CallbackQuery, state: FSMContext):
    if not is_product_open("prod_members"):
        await call.answer(PRODUCT_CLOSED_TEXT, show_alert=True)
        return
    await call.answer()
    try:
        await call.message.edit_text(members_intro_text(), reply_markup=members_category_kb())
    except TelegramBadRequest:
        await call.message.answer(members_intro_text(), reply_markup=members_category_kb())


@router.callback_query(F.data == "members:fake")
async def members_fake_list(call: CallbackQuery, state: FSMContext):
    if not is_product_open("prod_members"):
        await call.answer(PRODUCT_CLOSED_TEXT, show_alert=True)
        return
    await call.answer()
    lines = [
        "👤 <b>پلن‌های خرید ممبر فیک تلگرام (تضمینی و بدون ریزش)</b>",
        "━━━━━━━━━━━━━━━",
    ]
    for _, p_title, s_key in FAKE_MEMBER_PLANS:
        lines.append(f"🔹 <b>{p_title}:</b> هر ۱۰۰۰ عدد <b>{fmt(int(round(price(s_key))))} تومان</b>")
    lines.append("━━━━━━━━━━━━━━━")
    lines.append(f"📊 حداقل خرید هر پلن: <b>{fmt(get_min_members())} ممبر</b>")
    lines.append("🔻 لطفاً پلن مورد نظر خود را از دکمه‌های زیر انتخاب کنید:")
    text = "\n".join(lines)
    try:
        await call.message.edit_text(text, reply_markup=fake_members_plans_kb())
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=fake_members_plans_kb())


@router.callback_query(F.data.startswith("mplan:"))
async def member_plan_pick(call: CallbackQuery, state: FSMContext):
    if not is_product_open("prod_members"):
        await call.answer(PRODUCT_CLOSED_TEXT, show_alert=True)
        return
    plan_id = call.data.split(":", 1)[1]
    found = next((item for item in FAKE_MEMBER_PLANS if item[0] == plan_id), None)
    if not found:
        await call.answer("❌ پلن یافت نشد.", show_alert=True)
        return
    _, plan_title, setting_key = found
    p_1000 = int(round(price(setting_key)))
    min_m = get_min_members()
    await call.answer()
    await state.set_data({
        "kind": "member",
        "plan_id": plan_id,
        "plan_title": plan_title,
        "price_per_1000": p_1000,
    })
    await state.set_state(Shop.member_qty)
    await call.message.answer(
        f"👥 <b>{plan_title}</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"💰 تعرفه هر ۱۰۰۰ عدد: <b>{fmt(p_1000)} تومان</b>\n"
        f"📊 حداقل تعداد سفارش: <b>{fmt(min_m)} ممبر</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "🔢 لطفاً <b>تعداد ممبری که می‌خواهید</b> را به عدد ارسال کنید (مثلاً <code>1000</code> یا <code>3000</code>):",
        reply_markup=back_kb("members:fake"))


@router.message(Shop.member_qty, F.text)
async def member_qty_input(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", "")
    if not raw.isdigit():
        await message.answer("❌ لطفاً تعداد ممبر را فقط به صورت عدد انگلیسی ارسال کنید (مثال: <code>1000</code>):")
        return
    qty = int(raw)
    min_m = get_min_members()
    if qty < min_m:
        await message.answer(
            f"❌ حداقل خرید برای این پلن <b>{fmt(min_m)} ممبر</b> است!\n"
            f"🔢 تعداد وارد شده: {fmt(qty)}\n"
            f"لطفاً عددی برابر یا بیشتر از {fmt(min_m)} ارسال کنید:")
        return
    data = await state.get_data()
    p_1000 = float(data.get("price_per_1000", 25000))
    gross = int(round((qty / 1000.0) * p_1000))
    data["qty"] = qty
    data["gross"] = gross
    await state.set_data(data)
    await state.set_state(Shop.member_link)
    await message.answer(
        f"✅ تعداد <b>{fmt(qty)} ممبر</b> انتخاب شد (مبلغ: <b>{fmt(gross)} تومان</b>).\n\n"
        "🔗 اکنون لطفاً <b>لینک عمومی یا خصوصی کانال</b> خود را ارسال کنید:\n"
        "📌 نمونه لینک عمومی: <code>https://t.me/YourChannel</code> یا <code>@YourChannel</code>\n"
        "📌 نمونه لینک خصوصی: <code>https://t.me/+AbCdEfGhIjK</code>",
        reply_markup=back_kb("members:fake"))


@router.message(Shop.member_link, F.text)
async def member_link_input(message: Message, state: FSMContext):
    link = (message.text or "").strip()
    if len(link) < 4 or ("t.me/" not in link and not link.startswith("@")):
        await message.answer(
            "❌ لینک کانال معتبر نیست!\n"
            "لطفاً لینک عمومی (با <code>@</code> یا <code>https://t.me/...</code>) و یا لینک خصوصی (<code>https://t.me/+...</code>) کانال خود را ارسال کنید:")
        return
    await after_recipient(message, state, link)


# ---------------------------------------------------------------------------
# Crypto (§8) — TON Only with Live Nobitex Pricing & No TON Balance Option
# ---------------------------------------------------------------------------

def ton_menu_kb() -> InlineKeyboardMarkup:
    rows = []
    first_row = []
    if is_product_open("prod_ton_wallet"):
        first_row.append(btn("فعالسازی ولت تلگرام", "crypto:ton_wallet", style=STYLE_SUCCESS))
    if is_product_open("prod_ton_personal"):
        first_row.append(btn("💎 واریز آنی تون به ولت شخصی", "crypto:ton_personal", style=STYLE_PRIMARY))
    if first_row:
        rows.append(first_row)
    rows.append([btn("بــرگـشـت", "nav:shop")])
    return ikb(rows)


@router.callback_query(F.data == "shop:crypto")
async def crypto_start(call: CallbackQuery, state: FSMContext):
    if not is_product_open("prod_crypto") or not is_product_open("prod_ton"):
        await call.answer(PRODUCT_CLOSED_TEXT, show_alert=True)
        return
    await call.answer()
    live_ton, _, _, _ = await get_effective_ton_price()
    intro = (
        get_ui_text("ui_txt_ton")
        + f"\n\n💹 <b>قیمت لحظه‌ای هر ۱ تون: {fmt(live_ton)} تومان</b>"
    )
    try:
        await call.message.edit_text(intro, reply_markup=ton_menu_kb())
    except TelegramBadRequest:
        await call.message.answer(intro, reply_markup=ton_menu_kb())


@router.callback_query(F.data == "crypto:ton")
async def crypto_ton(call: CallbackQuery, state: FSMContext):
    if not is_product_open("prod_crypto") or not is_product_open("prod_ton"):
        await call.answer(PRODUCT_CLOSED_TEXT, show_alert=True)
        return
    await call.answer()
    live_ton, _, _, _ = await get_effective_ton_price()
    intro = (
        get_ui_text("ui_txt_ton")
        + f"\n\n💹 <b>قیمت لحظه‌ای هر ۱ تون: {fmt(live_ton)} تومان</b>"
    )
    await call.message.answer(intro, reply_markup=ton_menu_kb())


@router.callback_query(F.data == "crypto:calc")
async def crypto_calc(call: CallbackQuery, state: FSMContext):
    """«محاسبه با موجودی من»: how much TON the wallet balance buys."""
    user = get_user(call.from_user.id)
    unit, _, _, _ = await get_effective_ton_price()
    amount = (user["balance"] / unit) if unit else 0
    await call.answer(
        f"👛 موجودی شما: {fmt(user['balance'])} تومان\n"
        f"💎 معادل تقریبی: {amount:.4f} تون (با نرخ لحظه‌ای {fmt(unit)} تومان)",
        show_alert=True)


CRYPTO_SPECS = {
    "ton_personal": ("💎 تون‌کوین — واریز به کیف پول شخصی", "ton_personal_price", 0.1, ""),
}

CRYPTO_TOGGLE_KEY = {
    "ton_wallet": "prod_ton_wallet",
    "ton_personal": "prod_ton_personal",
}


@router.callback_query(F.data.startswith("crypto:"))
async def crypto_pick(call: CallbackQuery, state: FSMContext):
    kind = call.data.split(":", 1)[1]
    toggle_key = CRYPTO_TOGGLE_KEY.get(kind)
    if not is_product_open("prod_crypto") or not is_product_open("prod_ton") or (
        toggle_key and not is_product_open(toggle_key)
    ):
        await call.answer(PRODUCT_CLOSED_TEXT, show_alert=True)
        return
    if kind == "ton_wallet":
        await call.answer()
        unit = price("ton_wallet_activation") / 0.1
        await state.set_data({"kind": "ton_wallet",
                              "title": "💎 فعال‌سازی کیف پول تون (0.1 TON)",
                              "qty": 0.1, "qty_label": "0.1 TON",
                              "unit_price": unit})
        await state.set_state(Shop.recipient)
        await call.message.answer(
            "👛 آدرس کیف پول تون خود را ارسال کنید تا 0.1 تون فعال‌سازی "
            "به آن واریز شود:")
        return
    if kind not in CRYPTO_SPECS:
        return
    title, _, default_min_qty, fee = CRYPTO_SPECS[kind]
    min_qty = get_min_ton_personal() if kind == "ton_personal" else default_min_qty
    live_unit_price, _, _, _ = await get_effective_ton_price()
    await call.answer()
    await state.set_data({"kind": kind, "unit_price": live_unit_price,
                          "min_qty": min_qty})
    await state.set_state(Shop.crypto_qty)
    text = (
        f"<b>{title}</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"💹 قیمت لحظه‌ای هر ۱ تون: <b>{fmt(live_unit_price)} تومان</b>\n"
        f"🔢 حداقل خرید: <b>{fmt(min_qty)} TON</b>\n"
        "━━━━━━━━━━━━━━━\n"
    )
    if fee:
        text += f"{fee}\n"
    text += (
        "📝 در مرحله بعد آدرس کیف پول شخصی (Tonkeeper و ...) و در صورت نیاز ممو (Memo) از شما دریافت می‌شود.\n"
        "✍️ لطفاً مقدار تون مورد نظر را به عدد ارسال کنید (مثال: <code>1.5</code>):"
    )
    await call.message.answer(text, reply_markup=back_kb())


@router.message(Shop.crypto_qty, F.text)
async def crypto_qty_input(message: Message, state: FSMContext):
    raw = (message.text or "").strip().replace(",", ".")
    try:
        qty = float(raw)
    except ValueError:
        await message.answer("❌ لطفاً مقدار تون را به عدد ارسال کنید.\n📌 مثال: 1.5")
        return
    data = await state.get_data()
    if qty < data["min_qty"]:
        await message.answer(
            f"❌ حداقل خرید این بخش {fmt(data['min_qty'])} TON است!\n"
            f"🔢 مقدار وارد شده: {fmt(qty)}")
        return
    live_unit_price, _, _, _ = await get_effective_ton_price()
    titles = {k: v[0] for k, v in CRYPTO_SPECS.items()}
    data.update(qty=qty,
                unit_price=live_unit_price,
                qty_label=f"{fmt(qty)} TON",
                title=titles[data["kind"]])
    await state.set_data(data)
    await state.set_state(Shop.recipient)
    await message.answer(
        "👛 لطفاً <b>آدرس کیف پول تون شخصی (Tonkeeper و ...)</b> خود را ارسال کنید:\n"
        "📌 مثال: <code>UQ...</code>",
        reply_markup=back_kb())


# ---------------------------------------------------------------------------
# Gifts (§9) — 11 gifts, prices in Stars
# ---------------------------------------------------------------------------

GIFTS = [
    ("💝", "قلب", 15), ("🧸", "تدی", 15),
    ("🎁", "کادو", 25), ("🌹", "گل رز", 25),
    ("🎂", "کیک", 50), ("💐", "گل", 50),
    ("🍾", "بطری", 50), ("🚀", "سفینه", 50),
    ("🏆", "جام", 100), ("💍", "حلقه", 100),
    ("💎", "الماس", 100),
]


def gifts_kb() -> InlineKeyboardMarkup:
    rows, row = [], []
    for idx, (emoji, name, stars) in enumerate(GIFTS):
        g_price = get_cached_gift_price(stars)
        row.append(btn(f"{emoji} {name} ({stars}⭐️) | {fmt(g_price)} ت", f"gift:{idx}",
                       style=STYLE_SUCCESS, emoji_key="gift"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([btn("بــرگـشـت", "nav:shop")])
    return ikb(rows)


def gift_qty_kb(qty: int) -> InlineKeyboardMarkup:
    return ikb([
        [btn("➖ کم کردن", "gqty:-", style=STYLE_DANGER),
         btn(f"{qty}", "gqty:noop", style=STYLE_PRIMARY),
         btn("➕ اضافه کردن", "gqty:+", style=STYLE_SUCCESS)],
        [btn("ادامه", "gqty:go", style=STYLE_SUCCESS)],
        [btn("بــرگـشـت", "shop:gifts")],
    ])


@router.callback_query(F.data == "shop:gifts")
async def gifts_start(call: CallbackQuery, state: FSMContext):
    if not is_product_open("prod_gifts"):
        await call.answer(PRODUCT_CLOSED_TEXT, show_alert=True)
        return
    await call.answer()
    await get_effective_star_price()
    p15 = get_cached_gift_price(15)
    p25 = get_cached_gift_price(25)
    p50 = get_cached_gift_price(50)
    p100 = get_cached_gift_price(100)
    live_info = (
        "\n\n💹 <b>تعرفه لحظه‌ای گیفت‌های استارزی:</b>\n"
        f"• گیفت ۱۵ استارزی (💝/🧸): <b>{fmt(p15)} تومان</b>\n"
        f"• گیفت ۲۵ استارزی (🎁/🌹): <b>{fmt(p25)} تومان</b>\n"
        f"• گیفت ۵۰ استارزی (🎂/💐/🍾/🚀): <b>{fmt(p50)} تومان</b>\n"
        f"• گیفت ۱۰۰ استارزی (🏆/💍/💎): <b>{fmt(p100)} تومان</b>"
    )
    await call.message.answer(
        get_ui_text("ui_txt_gifts") + live_info,
        reply_markup=ikb([
            [btn("🎁 گیفت‌های عادی استارزی", "gifts:normal", style=STYLE_PRIMARY)],
            [btn("بــرگـشـت", "nav:shop")],
        ]))


@router.callback_query(F.data == "gifts:normal")
async def gifts_normal(call: CallbackQuery, state: FSMContext):
    if not is_product_open("prod_gifts"):
        await call.answer(PRODUCT_CLOSED_TEXT, show_alert=True)
        return
    await call.answer()
    await get_effective_star_price()
    await call.message.answer(
        "🎁 <b>لیست گیفت‌های استارزی تلگرام (با قیمت لحظه‌ای و دقیق)</b>\n"
        "\n"
        "💫 لطفاً گیفت مورد نظر خود را از دکمه‌های زیر انتخاب کنید:",
        reply_markup=gifts_kb())


@router.callback_query(F.data.startswith("gift:"))
async def gift_pick(call: CallbackQuery, state: FSMContext):
    idx = int(call.data.split(":")[1])
    emoji, name, stars = GIFTS[idx]
    single_gift_price, _, raw_star, _, _ = await get_effective_gift_price(stars)
    await call.answer()
    await state.set_data({"kind": "gift", "gift_idx": idx,
                          "gift_name": f"{emoji} {name}",
                          "gift_stars": stars, "gift_qty": 1,
                          "qty": 1, "unit_price": single_gift_price})
    await call.message.answer(
        f"🎁 <b>گیفت {emoji} {name}</b>\n"
        f"⭐️ ارزش گیفت: <b>{stars} استارز</b>\n"
        f"💹 قیمت لحظه‌ای هر عدد: <b>{fmt(single_gift_price)} تومان</b>\n"
        "\n"
        "🔢 تعداد مورد نظر را با دکمه‌های زیر مشخص کنید و سپس روی <b>«ادامه»</b> بزنید:",
        reply_markup=gift_qty_kb(1))


@router.callback_query(F.data.startswith("gqty:"))
async def gift_qty_buttons(call: CallbackQuery, state: FSMContext):
    action = call.data.split(":")[1]
    data = await state.get_data()
    if not data.get("kind"):
        data["kind"] = "gift"
    qty = int(data.get("gift_qty", 1))
    if action == "+":
        qty = min(100, qty + 1)
    elif action == "-":
        qty = max(1, qty - 1)
    elif action == "noop":
        await call.answer(f"🔢 تعداد فعلی: {qty}")
        return
    elif action == "go":
        await call.answer()
        data["gift_qty"] = qty
        data["qty"] = qty
        await state.set_data(data)
        await state.set_state(Shop.recipient)
        await call.message.answer(
            RECIPIENT_TEXT
            + "\n\n🎁 <b>تنظیمات اختیاری گیفت:</b>\n"
              "قبل از انتخاب گیرنده، می‌توانید با دکمه‌های زیر مخفی‌کردن نام خود یا افزودن متن همراه گیفت (رایگان) را تنظیم کنید:",
            reply_markup=gift_recipient_kb(
                call.from_user.first_name,
                hide=bool(data.get("gift_hide")),
                has_comment=bool(data.get("gift_comment")),
            ))
        return
    data["gift_qty"] = qty
    data["qty"] = qty
    await state.set_data(data)
    await call.answer()
    try:
        await call.message.edit_reply_markup(reply_markup=gift_qty_kb(qty))
    except TelegramBadRequest:
        pass


# Gift invoice extras: hide-from-profile toggle + comment (max 128 chars).
@router.callback_query(F.data.startswith("giftx:"))
async def gift_extras(call: CallbackQuery, state: FSMContext):
    """Toggle 'hide gift' / set comment before the gift invoice is paid."""
    data = await state.get_data()
    if not data.get("kind"):
        data["kind"] = "gift"
    if call.data == "giftx:hide":
        data["gift_hide"] = not data.get("gift_hide", False)
        data["extra"] = (
            f"comment={data.get('gift_comment', '')};"
            f"hide={int(bool(data.get('gift_hide')))}"
        )
        await state.set_data(data)
        await state.set_state(Shop.recipient)
        await call.answer(
            "🙈 گیفت به صورت مخفی ارسال می‌شود." if data["gift_hide"]
            else "👁 گیفت با نام قابل مشاهده ارسال می‌شود.")
        try:
            await call.message.edit_reply_markup(
                reply_markup=gift_recipient_kb(
                    call.from_user.first_name,
                    hide=bool(data.get("gift_hide")),
                    has_comment=bool(data.get("gift_comment")),
                ))
        except TelegramBadRequest:
            pass
    elif call.data == "giftx:comment":
        await call.answer()
        await state.set_state(Shop.gift_comment)
        await call.message.answer(
            "✍️ <b>متن همراه گیفت را ارسال کنید (حداکثر ۱۲۸ کاراکتر):</b>\n"
            "📌 ثبت متن روی گیفت کاملاً رایگان است.")


@router.message(Shop.gift_comment, F.text)
async def gift_comment_input(message: Message, state: FSMContext):
    text = (message.text or "").strip()
    if len(text) > 128:
        await message.answer(
            f"❌ متن همراه گیفت حداکثر ۱۲۸ کاراکتر است! (الان: {len(text)})\n"
            "لطفاً متن کوتاه‌تری ارسال کنید:")
        return
    data = await state.get_data()
    data["kind"] = "gift"
    data["gift_comment"] = text
    data["extra"] = f"comment={text};hide={int(bool(data.get('gift_hide')))}"
    await state.set_data(data)
    await state.set_state(Shop.recipient)
    await message.answer(f"✅ متن همراه گیفت ثبت شد:\n«{text}»")
    await message.answer(
        RECIPIENT_TEXT,
        reply_markup=gift_recipient_kb(
            message.from_user.first_name,
            hide=bool(data.get("gift_hide")),
            has_comment=True,
        ))


# ---------------------------------------------------------------------------
# Reactions (§10) & Boost (§11)
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "shop:reactions")
async def reactions_start(call: CallbackQuery, state: FSMContext):
    if not is_product_open("prod_reactions"):
        await call.answer(PRODUCT_CLOSED_TEXT, show_alert=True)
        return
    await call.answer()
    await state.set_data({"kind": "reaction"})
    await state.set_state(Shop.reaction_qty)
    await call.message.answer(reaction_intro_text(), reply_markup=back_kb())


@router.message(Shop.reaction_qty, F.text)
async def reaction_qty_input(message: Message, state: FSMContext):
    text = (message.text or "").strip()
    if not text.isdigit():
        await message.answer("❌ لطفاً فقط عدد ارسال کنید.\n📌 مثال: 100")
        return
    qty = int(text)
    min_r = get_min_reactions()
    if qty < min_r:
        await message.answer(
            f"❌ حداقل سفارش ری‌اکشن {min_r} عدد است!\n"
            f"🔢 تعداد وارد شده: {qty}")
        return
    data = await state.get_data()
    data["qty"] = qty
    await state.set_data(data)
    await state.set_state(Shop.reaction_link)
    await message.answer(REACTION_LINK_TEXT)


@router.message(Shop.reaction_link, F.text)
async def reaction_link_input(message: Message, state: FSMContext):
    link = (message.text or "").strip()
    if "t.me/" not in link:
        await message.answer(
            "❌ لینک معتبر نیست!\n📌 مثال: https://t.me/channel/123")
        return
    data = await state.get_data()
    data["recipient"] = link
    data["extra"] = f"post={link}"
    await state.set_data(data)
    await after_recipient(message, state, link)


@router.callback_query(F.data == "shop:boost")
async def boost_click(call: CallbackQuery, state: FSMContext):
    if not is_product_open("prod_boost"):
        await call.answer(BOOST_DISABLED_TEXT, show_alert=True)
        return
    await call.answer("⚡️ جهت ثبت سفارش بوست تلگرام با پشتیبانی در ارتباط باشید.", show_alert=True)


# ---------------------------------------------------------------------------
# Top-up (§12) — Card-to-Card Only (requires phone verification only)
# ---------------------------------------------------------------------------

def topup_kb() -> InlineKeyboardMarkup:
    return ikb([
        [btn("💳 پــرداخـت کـارت بـه کـارت", "topup:rial", style=STYLE_SUCCESS, emoji_key="wallet")],
        [btn("🎁 ثبت کد هدیه شارژ کیف پول", "topup:giftcode", style=STYLE_PRIMARY)],
        [btn("بــرگـشـت", "nav:main")],
    ])


async def show_topup(message: Message, state: FSMContext):
    user = ensure_user(message.from_user.id, message.from_user.full_name,
                       message.from_user.username)
    await message.answer(TOPUP_TEXT.format(balance=fmt(user["balance"])),
                         reply_markup=topup_kb())


@router.callback_query(F.data == "topup:rial")
async def topup_rial(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    if not user["verified"] or not user["phone"]:
        await call.answer()
        kb = ReplyKeyboardMarkup(
            keyboard=[[kbtn("📱 ارسال و تایید شماره موبایل", request_contact=True,
                            style=STYLE_SUCCESS)],
                      [kbtn("❌ لغو")]],
            resize_keyboard=True, one_time_keyboard=True)
        await call.message.answer(VERIFICATION_REQUIRED_TEXT, reply_markup=kb)
        return
    await call.answer()
    await state.set_state(TopUp.rial_amount)
    await call.message.answer(
        "💳 افزایش موجودی از طریق کارت به کارت\n"
        "\n"
        "✍️ لطفاً مبلغ مورد نظر برای شارژ حساب را به تومان (عدد) ارسال کنید:\n"
        "📌 حداقل مبلغ: 20,000 تومان\n"
        "📌 مثال: 250000",
        reply_markup=back_kb("nav:main"))


@router.message(TopUp.rial_amount, F.text)
async def topup_rial_amount_input(message: Message, state: FSMContext):
    text = (message.text or "").strip().replace(",", "")
    if not text.isdigit() or int(text) < 20000:
        await message.answer(
            "❌ مبلغ وارد شده معتبر نیست! حداقل مبلغ شارژ 20,000 تومان می‌باشد.\n"
            "📌 مثال: 250000")
        return
    amount = int(text)
    await state.update_data(rial_amount=amount)
    await state.set_state(TopUp.rial_receipt)
    card_num = get_setting("admin_card_number") or "6037-9975-0000-0000"
    card_holder = get_setting("admin_card_holder") or "دارک پنل"
    await message.answer(
        "💳 اطلاعات واریز کارت به کارت\n"
        "━━━━━━━━━━━━━━━\n"
        f"💵 مبلغ قابل واریز: <b>{fmt(amount)} تومان</b>\n"
        f"💳 شماره کارت:\n<code>{card_num}</code>\n"
        f"👤 به نام: <b>{card_holder}</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "📸 لطفاً پس از واریز، <b>عکس رسید</b> یا <b>متن/کد پیگیری فیش واریزی</b> خود را در همین‌جا ارسال کنید:",
        reply_markup=back_kb("nav:main"))


@router.message(TopUp.rial_receipt)
async def topup_rial_receipt_input(message: Message, state: FSMContext):
    data = await state.get_data()
    amount = int(data.get("rial_amount", 0))
    if amount <= 0:
        await state.clear()
        return
    photo_id = message.photo[-1].file_id if message.photo else ""
    receipt_text = (message.text or message.caption or "").strip()
    if not photo_id and not receipt_text:
        await message.answer("❌ لطفاً عکس رسید یا متن فیش واریزی را ارسال کنید.")
        return
    await state.clear()
    with closing(db()) as conn:
        cur = conn.execute(
            "INSERT INTO topups(user_id,amount,receipt_text,receipt_photo,status,created_at)"
            " VALUES(?,?,?,?, 'pending', ?)",
            (message.from_user.id, amount, receipt_text, photo_id, int(time.time())))
        topup_id = cur.lastrowid
        conn.commit()
    user = get_user(message.from_user.id)
    await message.answer(
        "✅ رسید واریزی شما با موفقیت ثبت و برای پشتیبانی ارسال شد!\n"
        f"🔢 شماره پیگیری شارژ: <code>TOP-{topup_id}</code>\n"
        f"💵 مبلغ: {fmt(amount)} تومان\n"
        "⏳ پس از بررسی توسط ادمین، حساب شما بلافاصله شارژ خواهد شد.",
        reply_markup=main_reply_kb(message.from_user.id))
    admin_caption = (
        "💳 <b>درخواست جدید شارژ کارت به کارت</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"🔢 کد درخواست: <code>TOP-{topup_id}</code>\n"
        f"👤 کاربر: {user['name']} (<code>{user['id']}</code>)\n"
        f"🔗 یوزرنیم: @{user['username'] or '—'}\n"
        f"📱 شماره تایید شده: <code>{user['phone']}</code>\n"
        f"💵 مبلغ ادعایی: <b>{fmt(amount)} تومان</b>\n"
        f"📝 توضیحات/متن رسید: {receipt_text or '—'}"
    )
    adm_markup = ikb([
        [btn("✅ تایید و شارژ حساب", f"topok:{topup_id}", style=STYLE_SUCCESS),
         btn("❌ رد درخواست", f"topno:{topup_id}", style=STYLE_DANGER)],
    ])
    for admin_id in ADMIN_IDS:
        try:
            if photo_id:
                await message.bot.send_photo(
                    admin_id, photo=photo_id, caption=admin_caption,
                    reply_markup=adm_markup)
            else:
                await message.bot.send_message(
                    admin_id, admin_caption, reply_markup=adm_markup)
        except Exception:
            pass


@router.callback_query(F.data == "topup:giftcode")
async def topup_giftcode_start(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.set_state(TopUp.gift_code_claim)
    await call.message.answer(
        "🎁 <b>ثبت کد هدیه شارژ کیف پول</b>\n\n"
        "✍️ لطفاً کد هدیه دریافتی خود را ارسال کنید تا موجودی کیف پول شما به صورت آنی شارژ شود:",
        reply_markup=back_kb("nav:main"))


@router.message(TopUp.gift_code_claim, F.text)
async def topup_giftcode_claim_input(message: Message, state: FSMContext):
    code = (message.text or "").strip()
    await state.clear()
    with closing(db()) as conn:
        row = conn.execute(
            "SELECT * FROM wallet_gift_codes WHERE code=? AND active=1",
            (code,)).fetchone()
        if not row or row["used_count"] >= row["max_uses"]:
            await message.answer(
                "❌ کد هدیه وارد شده معتبر نیست یا ظرفیت استفاده از آن تکمیل شده است!",
                reply_markup=main_reply_kb(message.from_user.id))
            return
        already = conn.execute(
            "SELECT 1 FROM wallet_gift_claims WHERE code=? AND user_id=?",
            (code, message.from_user.id)).fetchone()
        if already:
            await message.answer(
                "⚠️ شما قبلاً از این کد هدیه استفاده کرده‌اید!",
                reply_markup=main_reply_kb(message.from_user.id))
            return
        conn.execute(
            "INSERT INTO wallet_gift_claims(code,user_id,claimed_at) VALUES(?,?,?)",
            (code, message.from_user.id, int(time.time())))
        conn.execute(
            "UPDATE wallet_gift_codes SET used_count=used_count+1 WHERE code=?",
            (code,))
        conn.commit()
    amount = int(row["amount"])
    add_balance(message.from_user.id, amount, "balance")
    user = get_user(message.from_user.id)
    await message.answer(
        f"🎉 تبریک! کد هدیه <code>{code}</code> با موفقیت ثبت شد.\n"
        f"💰 مبلغ <b>{fmt(amount)} تومان</b> به کیف پول شما اضافه گردید.\n"
        f"👛 موجودی جدید شما: <b>{fmt(user['balance'])} تومان</b>",
        reply_markup=main_reply_kb(message.from_user.id))


# ---------------------------------------------------------------------------
# Account (§13) — Challenges completely removed
# ---------------------------------------------------------------------------

def account_kb() -> InlineKeyboardMarkup:
    return ikb([
        [btn("احراز هویت شماره ✓", "acc:phone", style=STYLE_SUCCESS),
         btn("مدیریت کارت 💳", "acc:card", style=STYLE_SUCCESS)],
        [btn("🎁 ثبت کد هدیه شارژ", "topup:giftcode", style=STYLE_PRIMARY),
         btn("سفارش های معلق من 📋", "acc:pending", style=STYLE_SUCCESS)],
        [btn("سفارش های اخیر من", "acc:orders", style=STYLE_SUCCESS)],
        [btn("بــرگـشـت", "nav:main")],
    ])


def profile_text(user) -> str:
    name = user["name"] or "—"
    username = f"@{user['username']}" if user["username"] else "—"
    phone = user["phone"] or "تایید نشده ❌"
    card = ("****" + user["card_number"][-4:]) if user["card_number"] else "ثبت نشده ❌"
    level = referral_level_name(user["ref_count"])
    return (
        "👤 حساب کاربری شما\n"
        "\n"
        f"📛 نام: {name}\n"
        f"🆔 آیدی عددی: <code>{user['id']}</code>\n"
        f"🔗 یوزرنیم: {username}\n"
        f"📱 شماره موبایل: {phone}\n"
        f"🏅 سطح کاربری: برنز\n"
        f"💳 کارت بانکی: {card}\n"
        f"👥 سطح زیرمجموعه‌گیری: {level} ({user['ref_count']} نفر)\n"
        f"⭐️ امتیاز: {fmt(user['points'])}\n"
        "\n"
        f"👛 موجودی اصلی کیف پول: {fmt(user['balance'])} تومان\n"
        f"🎁 موجودی تخفیف: {fmt(user['discount_balance'])} تومان\n"
        f"💸 مجموع پاداش زیرمجموعه‌گیری (اضافه‌شده به کیف پول): {fmt(user['total_ref_earned'])} تومان"
    )


async def show_account(message: Message, state: FSMContext):
    user = ensure_user(message.from_user.id, message.from_user.full_name,
                       message.from_user.username)
    await message.answer(profile_text(user), reply_markup=account_kb())


@router.callback_query(F.data == "acc:phone")
async def account_phone(call: CallbackQuery, state: FSMContext):
    await call.answer()
    kb = ReplyKeyboardMarkup(
        keyboard=[[kbtn("📱 ارسال شماره موبایل", request_contact=True,
                        style=STYLE_SUCCESS)],
                  [kbtn("❌ لغو")]],
        resize_keyboard=True, one_time_keyboard=True)
    await call.message.answer(
        "📱 برای تایید شماره، دکمه زیر را بزنید و شماره تلگرام خود را به "
        "اشتراک بگذارید:", reply_markup=kb)


@router.message(F.contact)
async def contact_received(message: Message, state: FSMContext):
    if message.contact.user_id != message.from_user.id:
        await message.answer("❌ فقط شماره خودتان قابل قبول است!")
        return
    update_user(message.from_user.id, phone=message.contact.phone_number,
                verified=1)
    await state.clear()
    if get_setting("notify_phone_verified") == "1":
        for adm_id in ADMIN_IDS:
            try:
                await message.bot.send_message(
                    adm_id,
                    "📱 <b>تایید شماره موبایل کاربر</b>\n"
                    f"👤 کاربر: <code>{message.from_user.id}</code> ({message.from_user.full_name})\n"
                    f"📞 شماره تاییدشده: <code>{message.contact.phone_number}</code>")
            except Exception:
                pass
    await message.answer(
        f"✅ شماره {message.contact.phone_number} با موفقیت تایید شد.\n"
        "💳 اکنون می‌توانید بدون نیاز به هیچ مرحله دیگری از بخش «افزایش موجودی» کارت به کارت انجام دهید.",
        reply_markup=main_reply_kb(message.from_user.id))


@router.callback_query(F.data == "acc:card")
async def account_card(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    await call.answer()
    if user["card_number"]:
        status_fa = {"pending": "⏳ در انتظار تایید پشتیبانی",
                     "approved": "✅ تایید شده",
                     "rejected": "❌ رد شده"}.get(user["card_status"], "—")
        await call.message.answer(
            "💳 کارت بانکی شما\n"
            "\n"
            f"🔢 شماره کارت: ****{user['card_number'][-4:]}\n"
            f"📌 وضعیت: {status_fa}",
            reply_markup=ikb([
                [btn("✏️ تغییر کارت", "acc:card_add", style=STYLE_PRIMARY)],
                [btn("بــرگـشـت", "nav:main")]]))
    else:
        await call.message.answer(
            "💳 مدیریت کارت بانکی\n"
            "\n"
            "❌ هنوز کارت بانکی ثبت نکرده‌اید.\n"
            "📌 در صورت تمایل می‌توانید شماره کارت بانکی خود را در پروفایل ثبت کنید.",
            reply_markup=ikb([
                [btn("➕ افزودن کارت", "acc:card_add", style=STYLE_SUCCESS)],
                [btn("بــرگـشـت", "nav:main")]]))


@router.callback_query(F.data == "acc:card_add")
async def card_add_start(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await state.set_state(Account.card_number)
    await call.message.answer(
        "💳 شماره کارت ۱۶ رقمی خود را ارسال کنید:\n"
        "📌 کارت باید به نام خودتان باشد.")


@router.message(Account.card_number, F.text)
async def card_number_input(message: Message, state: FSMContext):
    num = (message.text or "").strip().replace(" ", "")
    if not num.isdigit() or len(num) != 16:
        await message.answer(
            "❌ شماره کارت معتبر نیست! شماره کارت باید ۱۶ رقم باشد.\n"
            "دوباره ارسال کنید یا /cancel را بزنید.")
        return
    await state.clear()
    update_user(message.from_user.id, card_number=num, card_status="pending")
    await message.answer(
        "✅ کارت شما ثبت شد و در انتظار تایید پشتیبانی است.\n"
        f"🔢 شماره کارت: ****{num[-4:]}\n"
        "🎧 نتیجه بررسی از طریق همین ربات اطلاع‌رسانی می‌شود.",
        reply_markup=main_reply_kb(message.from_user.id))


async def _orders_list(call: CallbackQuery, statuses: tuple, empty_text: str):
    with closing(db()) as conn:
        rows = conn.execute(
            "SELECT * FROM orders WHERE user_id=? AND status IN ({})"
            " ORDER BY id DESC LIMIT 10".format(
                ",".join("?" * len(statuses))),
            (call.from_user.id, *statuses)).fetchall()
    if not rows:
        await call.message.answer(empty_text, reply_markup=back_kb("nav:main"))
        return
    lines = []
    for r in rows:
        lines.append(
            f"📦 {r['title']}\n"
            f"💵 {fmt(r['total'])} تومان | 🔎 <code>{r['tracking_code']}</code>"
            f" | 📌 {r['status']}")
    await call.message.answer("\n\n".join(lines), reply_markup=back_kb("nav:main"))


@router.callback_query(F.data == "acc:orders")
async def account_orders(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await _orders_list(call, ("delivered", "paid", "pending", "rejected"),
                       "🧾 هنوز سفارشی ثبت نکرده‌اید.")


@router.callback_query(F.data == "acc:pending")
async def account_pending(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await _orders_list(call, ("pending", "paid"),
                       "⏳ سفارش در انتظاری ندارید.")


# ---------------------------------------------------------------------------
# Referral (§14) — Earnings credited directly to wallet (non-withdrawable)
# ---------------------------------------------------------------------------

def ref_level_thresholds_text() -> str:
    return (
        "👥 <b>زیرمجموعه‌گیری و کسب اعتبار خرید رایگان</b>\n"
        "\n"
        "💸 از هر خرید زیرمجموعه‌های شما، پورسانت دائمی به کیف پولتان در ربات اضافه می‌شود:\n"
        "🥉 سطح برنزی (۰ تا ۹ زیرمجموعه): ۵٪\n"
        "🥈 سطح نقره‌ای (۱۰ تا ۲۹ زیرمجموعه): ۶٪\n"
        "🥇 سطح طلایی (۳۰ زیرمجموعه به بالا): ۸٪\n"
        "\n"
        "⭐️ با امتیازهای خود می‌توانید کد تخفیف اختصاصی بسازید (۳۰ امتیاز).\n"
        "👛 <b>نکته مهم:</b> درآمد حاصل از زیرمجموعه‌گیری به صورت خودکار و آنی به <b>موجودی کیف پول شما در ربات</b> اضافه می‌شود و می‌توانید با آن تمامی محصولات ربات (استارز، پرمیوم، تون، گیفت و...) را خریداری کنید (غیرقابل برداشت نقدی)."
    )


def referral_kb() -> InlineKeyboardMarkup:
    return ikb([
        [btn("آمار تفصیلی 📊", "ref:stats", style=STYLE_PRIMARY),
         btn("ساخت بنر رفرال 🖼️", "ref:banner", style=STYLE_PRIMARY)],
        [btn("ساخت کد تخفیف 🎫", "ref:create_code", style=STYLE_PRIMARY),
         btn("لیست کد تخفیفهای من 📋", "ref:my_codes", style=STYLE_PRIMARY)],
        [btn("بــرگـشـت", "nav:main")],
    ])


async def show_referral(message: Message, state: FSMContext):
    user = ensure_user(message.from_user.id, message.from_user.full_name,
                       message.from_user.username)
    link = f"https://t.me/{BOT_USERNAME}?start=ref_{user['id']}"
    await message.answer(
        ref_level_thresholds_text()
        + f"\n\n🔗 لینک دعوت اختصاصی شما:\n{link}",
        reply_markup=referral_kb())


@router.callback_query(F.data == "ref:stats")
async def referral_stats(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    await call.answer()
    await call.message.answer(
        "📊 <b>آمار زیرمجموعه‌گیری شما</b>\n"
        "\n"
        f"👥 تعداد زیرمجموعه‌ها: <b>{user['ref_count']} نفر</b>\n"
        f"🏅 سطح فعلی: <b>{referral_level_name(user['ref_count'])} "
        f"({referral_percent(user['ref_count'])}٪)</b>\n"
        f"💰 مجموع پورسانت اضافه‌شده به کیف پول: <b>{fmt(user['total_ref_earned'])} تومان</b>\n"
        f"👛 موجودی فعلی کیف پول برای خرید: <b>{fmt(user['balance'])} تومان</b>\n"
        f"⭐️ امتیاز شما: <b>{fmt(user['points'])}</b>\n\n"
        "💡 پورسانت زیرمجموعه‌ها مستقیماً به کیف پول شما اضافه می‌شود تا با آن در ربات خرید کنید.",
        reply_markup=back_kb("nav:main"))


@router.callback_query(F.data == "ref:banner")
async def referral_banner(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    link = f"https://t.me/{BOT_USERNAME}?start=ref_{user['id']}"
    await call.answer()
    await call.message.answer(
        "🖼 بنر دعوت شما\n"
        "━━━━━━━━━━━━━━━\n"
        "🌟 دارک پنل 🌟\n"
        "⭐️ خرید آنی استارز، تون و پرمیوم تلگرام\n"
        "🎁 همین حالا عضو شو و با بهترین قیمت خرید کن!\n"
        f"🔗 {link}\n"
        "━━━━━━━━━━━━━━━\n"
        "📌 این متن را کپی و برای دوستانتان ارسال کنید.")


@router.callback_query(F.data == "ref:create_code")
async def referral_create_code(call: CallbackQuery, state: FSMContext):
    user = get_user(call.from_user.id)
    if user["points"] < 30:
        await call.answer(
            "❌ برای ساخت کد تخفیف به 30 امتیاز نیاز دارید!\n"
            f"⭐️ امتیاز فعلی شما: {fmt(user['points'])}",
            show_alert=True)
        return
    await call.answer()
    await state.set_state(Referral.code_name)
    await call.message.answer(
        "🎟 ساخت کد تخفیف اختصاصی\n"
        "\n"
        "✍️ نام کد را ارسال کنید (انگلیسی، بدون فاصله):\n"
        "📌 مثال: MyCode20")


@router.message(Referral.code_name, F.text)
async def ref_code_name(message: Message, state: FSMContext):
    code = (message.text or "").strip()
    if len(code) < 4 or " " in code:
        await message.answer("❌ نام کد معتبر نیست! حداقل ۴ کاراکتر و بدون فاصله.")
        return
    with closing(db()) as conn:
        exists = conn.execute(
            "SELECT 1 FROM discount_codes WHERE code=?", (code,)).fetchone()
    if exists:
        await message.answer("❌ این کد قبلاً ثبت شده است؛ نام دیگری انتخاب کنید.")
        return
    await state.update_data(new_code=code)
    await state.set_state(Referral.code_percent)
    await message.answer("🎟 درصد تخفیف را ارسال کنید (۵ تا ۵۰):")


@router.message(Referral.code_percent, F.text)
async def ref_code_percent(message: Message, state: FSMContext):
    text = (message.text or "").strip()
    if not text.isdigit() or not (5 <= int(text) <= 50):
        await message.answer("❌ درصد باید عددی بین ۵ تا ۵۰ باشد.")
        return
    data = await state.get_data()
    await state.clear()
    code, percent = data["new_code"], int(text)
    with closing(db()) as conn:
        conn.execute(
            "INSERT INTO discount_codes(code,percent,active,owner_id)"
            " VALUES(?,?,1,?)", (code, percent, message.from_user.id))
        conn.execute(
            "INSERT INTO user_discount_codes(user_id,code,percent,created_at)"
            " VALUES(?,?,?,?)",
            (message.from_user.id, code, percent, int(time.time())))
        conn.commit()
    add_balance(message.from_user.id, -30, "points")
    await message.answer(
        f"✅ کد تخفیف «{code}» با {percent}٪ تخفیف ساخته شد!\n"
        "⭐️ ۳۰ امتیاز از حساب شما کسر شد.",
        reply_markup=main_reply_kb(message.from_user.id))


@router.callback_query(F.data == "ref:my_codes")
async def referral_my_codes(call: CallbackQuery, state: FSMContext):
    with closing(db()) as conn:
        rows = conn.execute(
            "SELECT * FROM user_discount_codes WHERE user_id=? ORDER BY id DESC",
            (call.from_user.id,)).fetchall()
    await call.answer()
    if not rows:
        await call.message.answer(
            "🎟 هنوز کد تخفیفی نساخته‌اید.\n"
            "⭐️ با ۳۰ امتیاز می‌توانید از بخش زیرمجموعه‌گیری کد اختصاصی بسازید.",
            reply_markup=back_kb("nav:main"))
        return
    lines = ["🎟 کدهای تخفیف شما:\n"]
    for r in rows:
        lines.append(f"🔹 <code>{r['code']}</code> — {r['percent']}٪ تخفیف")
    await call.message.answer("\n".join(lines), reply_markup=back_kb("nav:main"))


# ---------------------------------------------------------------------------
# Admin panel (/admin & reply button «👑 پـنـل ادمـیـن»)
# ---------------------------------------------------------------------------

def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def admin_kb() -> InlineKeyboardMarkup:
    bot_st = "🟢 روشن" if get_setting("bot_enabled") != "0" else "🔴 خاموش"
    ord_lock = "🔴 قفل" if get_setting("orders_locked") == "1" else "🟢 باز"
    return ikb([
        # Core admin controls (preserved)
        [btn("📊 آمار کلی", "adm:stats", style=STYLE_PRIMARY),
         btn("🧾 سفارش‌های در انتظار", "adm:pending", style=STYLE_PRIMARY)],
        [btn("⚙️ تنظیمات قیمت‌ها", "adm:settings", style=STYLE_PRIMARY),
         btn("🎟 کدهای تخفیف", "adm:codes", style=STYLE_PRIMARY)],
        [btn("👥 کاربران", "adm:users", style=STYLE_PRIMARY),
         btn("💰 تنظیم موجودی کاربر", "adm:adjust", style=STYLE_PRIMARY)],
        [btn("📣 ارسال همگانی", "adm:broadcast", style=STYLE_SUCCESS)],
        # Tonkeeper W5 + Live Nobitex TON / Stars / Gift Pricing & Profit Controls
        [btn("💎 اتصال کیف پول Tonkeeper (W5) واریز آنی", "adm:ton_wallet", style=STYLE_SUCCESS)],
        [btn("💹 قیمت لحظه‌ای تون (نوبیتکس) و تنظیم سود", "adm:ton_pricing", style=STYLE_SUCCESS)],
        [btn("⭐️🎁 قیمت لحظه‌ای استارز و گیفت + تنظیم سود", "adm:stars_gift_pricing", style=STYLE_SUCCESS)],
        [btn("👥 تنظیم قیمت پلن‌های ممبر فیک", "adm:member_prices", style=STYLE_PRIMARY),
         btn("🛍 بستن / باز کردن محصولات", "adm:products", style=STYLE_SUCCESS)],
        # 5 Brand-New Practical Admin Features
        [btn("✅ تحویل دسته‌جمعی سفارش‌های منتظر", "adm:bulk_deliver", style=STYLE_SUCCESS)],
        [btn("👑 لیست VIP (برترین خریداران) + پاداش", "adm:vip_buyers", style=STYLE_PRIMARY),
         btn("🧾 سفارش‌های یک کاربر خاص", "adm:user_orders", style=STYLE_PRIMARY)],
        [btn("⚡️ جشنواره تخفیف خودکار همگانی", "adm:flash_sale", style=STYLE_SUCCESS),
         btn("🔔 تنظیمات اعلان‌های مدیریت", "adm:notify_cfg", style=STYLE_PRIMARY)],
        # Full UI Text & Button Name Editor + Trust & Welcome Text
        [btn("✏️ ویرایش متن بخش‌ها و نام دکمه‌ها", "adm:ui_custom", style=STYLE_SUCCESS)],
        [btn("📝 ویرایش متن «چگونه اعتماد کنم»", "adm:trust_edit", style=STYLE_PRIMARY),
         btn("👋 ویرایش متن استارت ربات", "adm:welcome_edit", style=STYLE_PRIMARY)],
        # Backup & Restore Backup
        [btn("💾 دریافت بکاپ دیتابیس", "adm:backup", style=STYLE_SUCCESS),
         btn("♻️ بازگردانی بکاپ دیتابیس", "adm:restore_backup", style=STYLE_SUCCESS)],
        # Support, Report Channel, Bank Card, Topups
        [btn("🎧 تنظیم آیدی پشتیبانی و گروه", "adm:support_cfg", style=STYLE_SUCCESS),
         btn("📢 تنظیم کانال گزارش خرید", "adm:report_ch", style=STYLE_SUCCESS)],
        [btn("💳 رسیدهای کارت به کارت", "adm:topups", style=STYLE_SUCCESS),
         btn("🏦 تنظیم کارت بانکی ربات", "adm:bank_card", style=STYLE_PRIMARY)],
        # User & Gift management
        [btn("🔎 جستجوی کاربر", "adm:search_user", style=STYLE_PRIMARY),
         btn("🚫 مسدود / آزادسازی کاربر", "adm:ban_user", style=STYLE_DANGER)],
        [btn("🎁 موجودی تخفیف کاربر", "adm:adj_disc", style=STYLE_PRIMARY),
         btn("⭐️ تنظیم امتیاز کاربر", "adm:adj_pts", style=STYLE_PRIMARY)],
        [btn("🎉 هدیه همگانی به همه", "adm:gift_all", style=STYLE_SUCCESS),
         btn("🎁 ساخت کد هدیه شارژ کیف پول", "adm:giftcard_menu", style=STYLE_SUCCESS)],
        [btn("✉️ پیام مستقیم به کاربر", "adm:dm_user", style=STYLE_PRIMARY),
         btn("🎯 پیام هدفمند به خریداران", "adm:target_broadcast", style=STYLE_PRIMARY)],
        # Pricing, Limits, Orders, Finance & Extra Admin Capabilities
        [btn("📈 تغییر درصدی همه قیمت‌ها", "adm:bulk_price", style=STYLE_PRIMARY),
         btn("🔢 تنظیم حداقل خرید محصولات", "adm:min_limits", style=STYLE_PRIMARY)],
        [btn("📋 آخرین سفارش‌های کل ربات", "adm:recent_orders", style=STYLE_PRIMARY),
         btn("🔍 مدیریت سفارش با کد رهگیری", "adm:order_lookup", style=STYLE_PRIMARY)],
        [btn("🏆 برترین زیرمجموعه‌گیرها", "adm:top_refs", style=STYLE_PRIMARY),
         btn("💵 گزارش مالی و فروش تفصیلی", "adm:finance_report", style=STYLE_SUCCESS)],
        [btn("📤 خروجی اکسل (CSV) اطلاعات", "adm:export_csv", style=STYLE_PRIMARY),
         btn("🧹 پاکسازی سفارش‌های ردشده", "adm:cleanup_db", style=STYLE_DANGER)],
        [btn(f"🤖 وضعیت ربات: {bot_st}", "adm:toggle_bot", style=STYLE_PRIMARY),
         btn(f"🛒 قفل سفارش‌ها: {ord_lock}", "adm:toggle_orders", style=STYLE_PRIMARY)],
        [btn("🔙 خروج", "nav:main")],
    ])


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    await message.answer("👑 پنل مدیریت دارک پنل", reply_markup=admin_kb())


@router.callback_query(F.data == "adm:home")
async def admin_home(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await state.clear()
    await call.answer()
    try:
        await call.message.edit_text("👑 پنل مدیریت دارک پنل", reply_markup=admin_kb())
    except TelegramBadRequest:
        await call.message.answer("👑 پنل مدیریت دارک پنل", reply_markup=admin_kb())


@router.callback_query(F.data == "adm:stats")
async def admin_stats(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    with closing(db()) as conn:
        users = conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
        banned = conn.execute("SELECT COUNT(*) c FROM users WHERE banned=1").fetchone()["c"]
        orders = conn.execute("SELECT COUNT(*) c FROM orders").fetchone()["c"]
        pending = conn.execute(
            "SELECT COUNT(*) c FROM orders WHERE status IN ('pending','paid')"
        ).fetchone()["c"]
        delivered = conn.execute(
            "SELECT COUNT(*) c FROM orders WHERE status='delivered'"
        ).fetchone()["c"]
        revenue = conn.execute(
            "SELECT COALESCE(SUM(total),0) s FROM orders"
            " WHERE status='delivered'").fetchone()["s"]
        pending_topups = conn.execute(
            "SELECT COUNT(*) c FROM topups WHERE status='pending'"
        ).fetchone()["c"]
    await call.answer()
    await call.message.answer(
        "📊 آمار کلی دارک پنل\n"
        "\n"
        f"👥 کل کاربران: {fmt(users)} (مسدود: {fmt(banned)})\n"
        f"🧾 کل سفارش‌ها: {fmt(orders)}\n"
        f"⏳ سفارش‌های در انتظار انجام: {fmt(pending)}\n"
        f"💳 رسیدهای کارت به کارت در انتظار: {fmt(pending_topups)}\n"
        f"🎉 سفارش‌های تحویل‌شده: {fmt(delivered)}\n"
        f"💰 کل فروش (تحویل‌شده): {fmt(revenue)} تومان",
        reply_markup=admin_kb())


@router.callback_query(F.data == "adm:pending")
async def admin_pending(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    with closing(db()) as conn:
        rows = conn.execute(
            "SELECT * FROM orders WHERE status IN ('pending','paid')"
            " ORDER BY id DESC LIMIT 15").fetchall()
    await call.answer()
    if not rows:
        await call.message.answer("✅ هیچ سفارش در انتظاری وجود ندارد.",
                                  reply_markup=admin_kb())
        return
    for r in rows:
        await call.message.answer(
            f"🧾 سفارش <code>{r['tracking_code']}</code>\n"
            f"📦 محصول: <b>{r['title']}</b> (<code>{r['kind']}</code>)\n"
            f"🔢 مقدار: <b>{fmt(r['qty'])}</b>\n"
            f"👤 کاربر: <code>{r['user_id']}</code>\n"
            f"🎯 گیرنده / لینک: <code>{r['recipient']}</code>\n"
            f"💵 مبلغ: <b>{fmt(r['total'])} تومان</b> | 📌 وضعیت: <b>{r['status']}</b>",
            reply_markup=ikb([
                [btn("✅ انجام شد (ارسال پیام تکمیل با جزئیات به کاربر)", f"admok:{r['tracking_code']}",
                     style=STYLE_SUCCESS)],
                [btn("❌ رد سفارش و بازگشت وجه", f"admno:{r['tracking_code']}",
                     style=STYLE_DANGER)],
            ]))


@router.callback_query(F.data.startswith("admok:"))
async def admin_approve(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    code = call.data.split(":", 1)[1]
    ok, msg_note = await complete_order_by_admin(call.bot, code)
    await call.answer(msg_note, show_alert=not ok)
    if ok:
        try:
            await call.message.edit_text(
                (call.message.html_text or call.message.text or "")
                + "\n\n✅ <b>وضعیت: انجام شد (پیام تکمیل سفارش با تمامی جزئیات برای کاربر ارسال گردید).</b>"
            )
        except TelegramBadRequest:
            pass


@router.callback_query(F.data.startswith("admno:"))
async def admin_reject(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    code = call.data.split(":", 1)[1]
    with closing(db()) as conn:
        order = conn.execute(
            "SELECT * FROM orders WHERE tracking_code=?", (code,)).fetchone()
    if order is None or order["status"] in ("rejected", "refunded"):
        await call.answer("❌ سفارش یافت نشد یا قبلاً بسته شده است.",
                          show_alert=True)
        return
    set_order_status(code, "refunded")
    add_balance(order["user_id"], int(order["total"]), "balance")
    await call.answer("↩️ سفارش رد و مبلغ به کیف پول کاربر برگشت.")
    try:
        await call.bot.send_message(
            order["user_id"],
            "❌ سفارش شما رد شد و مبلغ به کیف پولتان بازگشت.\n"
            f"🔎 کد رهگیری: <code>{code}</code>\n"
            f"💵 مبلغ بازگشتی: {fmt(order['total'])} تومان")
    except Exception:
        pass


# --- Editable Trust Text («چگونه میتوانم به شما اعتماد کنم») ---------------

@router.callback_query(F.data == "adm:trust_edit")
async def admin_trust_edit(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.trust_text_input)
    curr = get_setting("trust_text") or DEFAULT_TRUST_TEXT
    await call.message.answer(
        "📝 <b>ویرایش متن بخش «چطوری میتوانم به شما اعتماد کنم»</b>\n\n"
        f"📌 متن فعلی:\n{curr}\n\n"
        "✍️ لطفاً متن جدید را ارسال کنید (برای انصراف /cancel را بزنید):",
        reply_markup=ikb([[btn("بــرگـشـت", "adm:home")]]))


@router.message(Admin.trust_text_input, F.text)
async def admin_trust_text_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    new_txt = (message.text or "").strip()
    await state.clear()
    set_setting("trust_text", new_txt)
    await message.answer(
        "✅ متن بخش «چطوری میتوانم به شما اعتماد کنم» با موفقیت تغییر یافت!",
        reply_markup=admin_kb())


# --- Tonkeeper W5 (V5R1) Auto-Payout Configuration in Admin -----------------

@router.callback_query(F.data == "adm:ton_wallet")
async def admin_ton_wallet_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    ok, addr_info = await get_connected_ton_wallet_info()
    ver = get_setting("ton_wallet_version") or "W5"
    api_key = get_setting("toncenter_api_key")
    api_status = f"✅ ثبت شده (<code>{api_key[:8]}...</code>)" if api_key else "⚪️ ثبت نشده (اختیاری - پیشنهاد می‌شود از @tonapibot بگیرید)"
    text = (
        "💎 <b>تنظیمات اتصال کیف پول Tonkeeper (واریز آنی TON)</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"📌 وضعیت اتصال ولت: {'🟢 متصل و فعال' if ok else '🔴 غیرفعال'}\n"
        f"👛 آدرس ولت شناسایی‌شده:\n<code>{addr_info}</code>\n"
        f"⚙️ نسخه قرارداد ولت: <b>{ver} (WalletV5R1)</b>\n"
        f"🔑 کلید Toncenter API: {api_status}\n"
        "📝 کامنت تراکنش: <b>بدون کامنت (غیرفعال طبق دستور شما)</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "💡 <b>راهنمای دریافت رایگان API Key در ۱۰ ثانیه:</b>\n"
        "۱. در تلگرام وارد ربات رسمی <b>@tonapibot</b> شوید و استارت بزنید.\n"
        "۲. گزینه <b>Mainnet</b> را بزنید تا یک کلید API به شما بدهد.\n"
        "۳. آن کلید و ۲۴ کلمه بازیابی ولت Tonkeeper خود را با دکمه‌های زیر ثبت کنید."
    )
    markup = ikb([
        [btn("🔐 ثبت / تغییر ۲۴ کلمه Tonkeeper", "adm:ton_seed", style=STYLE_SUCCESS)],
        [btn("🔑 ثبت / تغییر Toncenter API Key", "adm:ton_api", style=STYLE_PRIMARY)],
        [btn(f"🔄 تغییر نسخه ولت (فعلی: {ver})", "adm:ton_ver", style=STYLE_PRIMARY)],
        [btn("بــرگـشـت", "adm:home")],
    ])
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "adm:ton_seed")
async def admin_ton_seed_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.ton_seed_edit)
    await call.message.answer(
        "🔐 <b>ثبت ۲۴ کلمه بازیابی کیف پول Tonkeeper (نسخه W5)</b>\n\n"
        "✍️ لطفاً ۲۴ کلمه بازیابی ولت خود را با یک فاصله بین هر کلمه ارسال کنید:\n"
        "🔒 <i>پیام شما پس از ذخیره در دیتابیس، برای امنیت بیشتر به صورت خودکار از چت پاک می‌شود.</i>",
        reply_markup=ikb([[btn("بــرگـشـت", "adm:ton_wallet")]]))


@router.message(Admin.ton_seed_edit, F.text)
async def admin_ton_seed_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    words = [w.strip() for w in (message.text or "").strip().split() if w.strip()]
    if len(words) not in (12, 24):
        await message.answer(
            f"❌ تعداد کلمات وارد شده ({len(words)} کلمه) معتبر نیست! باید ۲۴ کلمه باشد.\n"
            "دوباره ارسال کنید یا /cancel را بزنید.")
        return
    await state.clear()
    set_setting("ton_seed_phrase", " ".join(words))
    try:
        await message.delete()
    except TelegramBadRequest:
        pass
    ok, addr = await get_connected_ton_wallet_info()
    await message.answer(
        "✅ ۲۴ کلمه کیف پول Tonkeeper با موفقیت ذخیره شد و پیام شما از چت حذف گردید!\n\n"
        f"👛 آدرس کیف پول متصل‌شده (نسخه {get_setting('ton_wallet_version')}):\n<code>{addr}</code>",
        reply_markup=admin_kb())


@router.callback_query(F.data == "adm:ton_api")
async def admin_ton_api_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.ton_api_edit)
    await call.message.answer(
        "🔑 <b>ثبت کلید Toncenter API</b>\n\n"
        "۱. وارد ربات رسمی <b>@tonapibot</b> در تلگرام شوید.\n"
        "۲. روی <b>Mainnet</b> بزنید و کلیدی که به شما می‌دهد را کپی کنید و اینجا بفرستید:",
        reply_markup=ikb([[btn("بــرگـشـت", "adm:ton_wallet")]]))


@router.message(Admin.ton_api_edit, F.text)
async def admin_ton_api_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    key = (message.text or "").strip()
    await state.clear()
    set_setting("toncenter_api_key", key)
    await message.answer(
        "✅ کلید Toncenter API با موفقیت ذخیره شد! اکنون واریزهای آنی با حداکثر سرعت انجام می‌شوند.",
        reply_markup=admin_kb())


@router.callback_query(F.data == "adm:ton_ver")
async def admin_ton_ver_toggle(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    curr = (get_setting("ton_wallet_version") or "W5").upper()
    new_ver = "V4R2" if curr == "W5" else "W5"
    set_setting("ton_wallet_version", new_ver)
    await call.answer(f"نسخه ولت به {new_ver} تغییر یافت.")
    await admin_ton_wallet_menu(call, state)


# --- Product & Crypto Open / Close Toggles ----------------------------------

PRODUCT_TOGGLE_LIST = [
    ("prod_stars", "⭐️ خرید استارز"),
    ("prod_members", "👥 خرید ممبر فیک تلگرام"),
    ("prod_gifts", "🎁 خرید گیفت استارزی"),
    ("prod_reactions", "❤️ خرید ری‌اکشن استارزی"),
    ("prod_boost", "⚡️ خرید بوست تلگرام"),
    ("prod_crypto", "🪙 کل بخش ارز دیجیتال"),
    ("prod_ton", "💎 خرید ارز تون (TON)"),
    ("prod_ton_wallet", "🔹 فعال‌سازی ولت تلگرام (0.1 TON)"),
    ("prod_ton_personal", "🔹 واریز تون به ولت شخصی"),
]


def products_toggle_kb() -> InlineKeyboardMarkup:
    rows = []
    for key, label in PRODUCT_TOGGLE_LIST:
        is_open = is_product_open(key)
        status_str = "🟢 باز" if is_open else "🔴 بسته"
        st = STYLE_SUCCESS if is_open else STYLE_DANGER
        rows.append([btn(f"{label} : {status_str}", f"admtog:{key}", style=st)])
    rows.append([btn("بــرگـشـت", "adm:home")])
    return ikb(rows)


@router.callback_query(F.data == "adm:products")
async def admin_products_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    text = (
        "🛍 <b>مدیریت باز و بسته کردن خرید محصولات و ارزها</b>\n\n"
        "با کلیک روی هر محصول یا ارز، وضعیت خرید آن بین <b>🟢 باز</b> و <b>🔴 بسته</b> تغییر می‌کند:"
    )
    try:
        await call.message.edit_text(text, reply_markup=products_toggle_kb())
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=products_toggle_kb())


@router.callback_query(F.data.startswith("admtog:"))
async def admin_product_toggle(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    key = call.data.split(":", 1)[1]
    new_val = "0" if is_product_open(key) else "1"
    set_setting(key, new_val)
    label = dict(PRODUCT_TOGGLE_LIST).get(key, key)
    st_word = "باز 🟢" if new_val == "1" else "بسته 🔴"
    await call.answer(f"وضعیت «{label}» به {st_word} تغییر کرد.")
    try:
        await call.message.edit_reply_markup(reply_markup=products_toggle_kb())
    except TelegramBadRequest:
        pass


# --- Feature 1: Pending Card-to-Card Top-up Approvals -----------------------

@router.callback_query(F.data == "adm:topups")
async def admin_topups_list(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    with closing(db()) as conn:
        rows = conn.execute(
            "SELECT * FROM topups WHERE status='pending' ORDER BY id DESC LIMIT 10"
        ).fetchall()
    await call.answer()
    if not rows:
        await call.message.answer("✅ هیچ رسید کارت به کارت در انتظاری وجود ندارد.",
                                  reply_markup=admin_kb())
        return
    for r in rows:
        u = get_user(r["user_id"])
        uname = f"@{u['username']}" if u and u["username"] else "—"
        phone = u["phone"] if u else "—"
        caption = (
            f"💳 <b>رسید کارت به کارت</b> <code>TOP-{r['id']}</code>\n"
            f"👤 کاربر: <code>{r['user_id']}</code> ({uname})\n"
            f"📱 تلفن: <code>{phone}</code>\n"
            f"💵 مبلغ: <b>{fmt(r['amount'])} تومان</b>\n"
            f"📝 توضیحات: {r['receipt_text'] or '—'}"
        )
        markup = ikb([[
            btn("✅ تایید و شارژ", f"topok:{r['id']}", style=STYLE_SUCCESS),
            btn("❌ رد رسید", f"topno:{r['id']}", style=STYLE_DANGER),
        ]])
        if r["receipt_photo"]:
            try:
                await call.message.answer_photo(
                    photo=r["receipt_photo"], caption=caption, reply_markup=markup)
                continue
            except Exception:
                pass
        await call.message.answer(caption, reply_markup=markup)


@router.callback_query(F.data.startswith("topok:"))
async def admin_topup_approve(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    topup_id = int(call.data.split(":", 1)[1])
    with closing(db()) as conn:
        row = conn.execute("SELECT * FROM topups WHERE id=?", (topup_id,)).fetchone()
        if not row or row["status"] != "pending":
            await call.answer("❌ این رسید قبلاً بررسی شده است.", show_alert=True)
            return
        conn.execute("UPDATE topups SET status='approved' WHERE id=?", (topup_id,))
        conn.commit()
    add_balance(row["user_id"], int(row["amount"]), "balance")
    await call.answer("✅ حساب کاربر شارژ شد.")
    try:
        await call.bot.send_message(
            row["user_id"],
            "🎉 <b>حساب شما با موفقیت شارژ شد!</b>\n\n"
            f"🔢 کد پیگیری: <code>TOP-{topup_id}</code>\n"
            f"💵 مبلغ افزوده شده: <b>{fmt(row['amount'])} تومان</b>")
    except Exception:
        pass
    try:
        if call.message.photo:
            await call.message.edit_caption(caption=(call.message.caption or "") + "\n\n✅ تایید و شارژ شد.")
        else:
            await call.message.edit_text((call.message.text or "") + "\n\n✅ تایید و شارژ شد.")
    except TelegramBadRequest:
        pass


@router.callback_query(F.data.startswith("topno:"))
async def admin_topup_reject(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    topup_id = int(call.data.split(":", 1)[1])
    with closing(db()) as conn:
        row = conn.execute("SELECT * FROM topups WHERE id=?", (topup_id,)).fetchone()
        if not row or row["status"] != "pending":
            await call.answer("❌ این رسید قبلاً بررسی شده است.", show_alert=True)
            return
        conn.execute("UPDATE topups SET status='rejected' WHERE id=?", (topup_id,))
        conn.commit()
    await call.answer("❌ رسید رد شد.")
    try:
        await call.bot.send_message(
            row["user_id"],
            f"❌ درخواست شارژ کارت به کارت شما (کد <code>TOP-{topup_id}</code>) به مبلغ {fmt(row['amount'])} تومان توسط پشتیبانی رد شد.")
    except Exception:
        pass
    try:
        if call.message.photo:
            await call.message.edit_caption(caption=(call.message.caption or "") + "\n\n❌ رد شد.")
        else:
            await call.message.edit_text((call.message.text or "") + "\n\n❌ رد شد.")
    except TelegramBadRequest:
        pass


# --- Feature 2: Admin Bank Card Settings ------------------------------------

@router.callback_query(F.data == "adm:bank_card")
async def admin_bank_card_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    c_num = get_setting("admin_card_number")
    c_holder = get_setting("admin_card_holder")
    await call.message.answer(
        "🏦 <b>تنظیمات کارت بانکی جهت کارت به کارت</b>\n\n"
        f"💳 شماره کارت فعلی: <code>{c_num}</code>\n"
        f"👤 نام صاحب کارت: <b>{c_holder}</b>",
        reply_markup=ikb([
            [btn("✏️ تغییر شماره کارت", "adm:edit_card_num", style=STYLE_PRIMARY),
             btn("✏️ تغییر نام صاحب کارت", "adm:edit_card_holder", style=STYLE_PRIMARY)],
            [btn("بــرگـشـت", "adm:home")],
        ]))


@router.callback_query(F.data == "adm:edit_card_num")
async def admin_edit_card_num(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.card_number_edit)
    await call.message.answer("💳 شماره کارت جدید را ارسال کنید:")


@router.message(Admin.card_number_edit, F.text)
async def admin_save_card_num(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    set_setting("admin_card_number", (message.text or "").strip())
    await message.answer("✅ شماره کارت با موفقیت ذخیره شد.", reply_markup=admin_kb())


@router.callback_query(F.data == "adm:edit_card_holder")
async def admin_edit_card_holder(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.card_holder_edit)
    await call.message.answer("👤 نام صاحب کارت جدید را ارسال کنید:")


@router.message(Admin.card_holder_edit, F.text)
async def admin_save_card_holder(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.clear()
    set_setting("admin_card_holder", (message.text or "").strip())
    await message.answer("✅ نام صاحب کارت با موفقیت ذخیره شد.", reply_markup=admin_kb())


# --- Feature 3: Search User by ID / Username / Phone ------------------------

@router.callback_query(F.data == "adm:search_user")
async def admin_search_user_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.user_search_query)
    await call.message.answer(
        "🔎 <b>جستجوی کاربر</b>\n\n"
        "✍️ آیدی عددی، یوزرنیم (بدون @) یا شماره موبایل کاربر را ارسال کنید:")


@router.message(Admin.user_search_query, F.text)
async def admin_search_user_input(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    q = (message.text or "").strip().lstrip("@")
    await state.clear()
    with closing(db()) as conn:
        if q.isdigit():
            row = conn.execute(
                "SELECT * FROM users WHERE id=? OR phone LIKE ?",
                (int(q), f"%{q}%")).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM users WHERE LOWER(username)=LOWER(?) OR name LIKE ?",
                (q, f"%{q}%")).fetchone()
    if not row:
        await message.answer("❌ کاربری با این مشخصات یافت نشد.", reply_markup=admin_kb())
        return
    st_ban = "🚫 مسدود" if row["banned"] else "✅ فعال"
    await message.answer(
        "👤 <b>اطلاعات کامل کاربر</b>\n\n"
        f"🆔 آیدی عددی: <code>{row['id']}</code>\n"
        f"📛 نام: {row['name']}\n"
        f"🔗 یوزرنیم: @{row['username'] or '—'}\n"
        f"📱 شماره موبایل: <code>{row['phone'] or 'تایید نشده'}</code>\n"
        f"📌 وضعیت حساب: {st_ban}\n"
        f"👛 موجودی اصلی: {fmt(row['balance'])} تومان\n"
        f"🎁 موجودی تخفیف: {fmt(row['discount_balance'])} تومان\n"
        f"⭐️ امتیاز: {fmt(row['points'])}\n"
        f"👥 زیرمجموعه‌ها: {row['ref_count']} نفر\n"
        f"💸 درآمد رفرال: {fmt(row['ref_earnings'])} تومان",
        reply_markup=admin_kb())


# --- Feature 4: Ban / Unban User --------------------------------------------

@router.callback_query(F.data == "adm:ban_user")
async def admin_ban_user_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.user_ban_id)
    await call.message.answer(
        "🚫 <b>مسدود / آزادسازی کاربر</b>\n\n"
        "✍️ آیدی عددی کاربر را ارسال کنید تا وضعیت مسدودیت او تغییر کند:")


@router.message(Admin.user_ban_id, F.text)
async def admin_ban_user_input(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    t = (message.text or "").strip()
    if not t.isdigit() or get_user(int(t)) is None:
        await message.answer("❌ کاربر یافت نشد! آیدی عددی معتبر ارسال کنید.")
        return
    await state.clear()
    u = get_user(int(t))
    new_ban = 0 if u["banned"] else 1
    update_user(u["id"], banned=new_ban)
    msg = "🚫 مسدود شد." if new_ban else "✅ آزاد (رفع مسدودیت) شد."
    await message.answer(f"کاربر <code>{u['id']}</code> با موفقیت {msg}",
                         reply_markup=admin_kb())


# --- Feature 5: Adjust User Discount Balance --------------------------------

@router.callback_query(F.data == "adm:adj_disc")
async def admin_adj_disc_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.user_discount_id)
    await call.message.answer("🎁 <b>تنظیم موجودی تخفیف کاربر</b>\n✍️ آیدی عددی کاربر را ارسال کنید:")


@router.message(Admin.user_discount_id, F.text)
async def admin_adj_disc_id(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    t = (message.text or "").strip()
    if not t.isdigit() or get_user(int(t)) is None:
        await message.answer("❌ کاربر یافت نشد.")
        return
    await state.update_data(disc_uid=int(t))
    await state.set_state(Admin.user_discount_amount)
    await message.answer("✍️ مبلغ موجودی تخفیف را ارسال کنید (مثبت=افزایش، منفی=کاهش):")


@router.message(Admin.user_discount_amount, F.text)
async def admin_adj_disc_amount(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    t = (message.text or "").strip().replace(",", "")
    if not t.lstrip("-").isdigit():
        await message.answer("❌ عدد معتبر ارسال کنید.")
        return
    data = await state.get_data()
    await state.clear()
    add_balance(data["disc_uid"], int(t), "discount_balance")
    u = get_user(data["disc_uid"])
    await message.answer(
        f"✅ موجودی تخفیف کاربر <code>{u['id']}</code> به‌روزرسانی شد.\n"
        f"🎁 موجودی تخفیف جدید: {fmt(u['discount_balance'])} تومان",
        reply_markup=admin_kb())


# --- Feature 6: Adjust User Points ------------------------------------------

@router.callback_query(F.data == "adm:adj_pts")
async def admin_adj_pts_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.user_points_id)
    await call.message.answer("⭐️ <b>تنظیم امتیاز کاربر</b>\n✍️ آیدی عددی کاربر را ارسال کنید:")


@router.message(Admin.user_points_id, F.text)
async def admin_adj_pts_id(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    t = (message.text or "").strip()
    if not t.isdigit() or get_user(int(t)) is None:
        await message.answer("❌ کاربر یافت نشد.")
        return
    await state.update_data(pts_uid=int(t))
    await state.set_state(Admin.user_points_amount)
    await message.answer("✍️ تعداد امتیاز را ارسال کنید (مثبت=افزایش، منفی=کاهش):")


@router.message(Admin.user_points_amount, F.text)
async def admin_adj_pts_amount(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    t = (message.text or "").strip().replace(",", "")
    if not t.lstrip("-").isdigit():
        await message.answer("❌ عدد معتبر ارسال کنید.")
        return
    data = await state.get_data()
    await state.clear()
    add_balance(data["pts_uid"], int(t), "points")
    u = get_user(data["pts_uid"])
    await message.answer(
        f"✅ امتیاز کاربر <code>{u['id']}</code> به‌روزرسانی شد.\n"
        f"⭐️ امتیاز جدید: {fmt(u['points'])}",
        reply_markup=admin_kb())


# --- Feature 7: Universal Gift Balance to All Users -------------------------

@router.callback_query(F.data == "adm:gift_all")
async def admin_gift_all_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.gift_all_amount)
    await call.message.answer(
        "🎉 <b>اهدای موجودی هدیه همگانی به تمام کاربران ربات</b>\n\n"
        "✍️ مبلغ هدیه (به تومان) را ارسال کنید تا به حساب همه کاربران اضافه شود:")


@router.message(Admin.gift_all_amount, F.text)
async def admin_gift_all_input(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    t = (message.text or "").strip().replace(",", "")
    if not t.isdigit() or int(t) <= 0:
        await message.answer("❌ مبلغ معتبر به عدد ارسال کنید.")
        return
    amount = int(t)
    await state.clear()
    with closing(db()) as conn:
        conn.execute("UPDATE users SET balance=balance+?", (amount,))
        count = conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
        conn.commit()
    await message.answer(
        f"🎉 مبلغ <b>{fmt(amount)} تومان</b> به حساب تمامی <b>{fmt(count)} کاربر</b> اضافه شد!",
        reply_markup=admin_kb())


# --- Feature 8: Direct Message to a User ------------------------------------

@router.callback_query(F.data == "adm:dm_user")
async def admin_dm_user_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.dm_user_id)
    await call.message.answer("✉️ <b>ارسال پیام مستقیم به کاربر</b>\n✍️ آیدی عددی کاربر را ارسال کنید:")


@router.message(Admin.dm_user_id, F.text)
async def admin_dm_user_id_input(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    t = (message.text or "").strip()
    if not t.isdigit():
        await message.answer("❌ آیدی عددی معتبر ارسال کنید.")
        return
    await state.update_data(dm_uid=int(t))
    await state.set_state(Admin.dm_user_text)
    await message.answer("✍️ متن پیامی که می‌خواهید برای کاربر ارسال شود را بنویسید:")


@router.message(Admin.dm_user_text, F.text)
async def admin_dm_user_send(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    data = await state.get_data()
    await state.clear()
    try:
        await message.bot.send_message(
            data["dm_uid"],
            f"📩 <b>پیام از طرف مدیریت دارک پنل:</b>\n\n{message.text}")
        await message.answer("✅ پیام با موفقیت برای کاربر ارسال شد.", reply_markup=admin_kb())
    except Exception as exc:
        await message.answer(f"❌ ارسال پیام ناموفق بود: {exc}", reply_markup=admin_kb())


# --- Feature 9: Toggle Bot Global Maintenance On / Off ----------------------

@router.callback_query(F.data == "adm:toggle_bot")
async def admin_toggle_bot(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    curr = get_setting("bot_enabled")
    new_val = "0" if curr != "0" else "1"
    set_setting("bot_enabled", new_val)
    st = "روشن 🟢" if new_val == "1" else "خاموش (حالت تعمیرات) 🔴"
    await call.answer(f"وضعیت ربات به {st} تغییر کرد.", show_alert=True)
    try:
        await call.message.edit_reply_markup(reply_markup=admin_kb())
    except TelegramBadRequest:
        pass


# --- Feature 10: Database Backup Download -----------------------------------

@router.callback_query(F.data == "adm:backup")
async def admin_backup_db(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer("📦 در حال آماده‌سازی فایل بکاپ...")
    from aiogram.types import FSInputFile
    if os.path.exists(DB_PATH):
        await call.message.answer_document(
            FSInputFile(DB_PATH, filename=f"darkpanel_backup_{int(time.time())}.db"),
            caption="💾 فایل بکاپ دیتابیس دارک پنل")
    else:
        await call.message.answer("❌ فایل دیتابیس یافت نشد.")


# --- New Feature 1: Support & Group ID Configuration (`adm:support_cfg`) ----

@router.callback_query(F.data == "adm:support_cfg")
async def admin_support_cfg_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    sup_indirect = get_setting("support_id") or "@DarkPanelSup"
    sup_direct = get_setting("support_id_2") or "@DarkPanel_Sup"
    sup_group = get_setting("support_group") or "@DarkPanel_Chat"
    text = (
        "🎧 <b>تنظیم آیدی پشتیبانی مستقیم، غیرمستقیم و گروه</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"💬 آیدی ارتباط مستقیم پشتیبانی: <code>{sup_direct}</code>\n"
        f"📧 آیدی ارتباط غیرمستقیم پشتیبانی: <code>{sup_indirect}</code>\n"
        f"👥 آیدی گروه دارک پنل: <code>{sup_group}</code>\n"
        "━━━━━━━━━━━━━━━\n"
        "🔻 روی هر گزینه بزنید تا آیدی جدید را ثبت کنید:"
    )
    markup = ikb([
        [btn("💬 تغییر آیدی ارتباط مستقیم پشتیبانی", "adm:edit_sup_direct", style=STYLE_SUCCESS)],
        [btn("📧 تغییر آیدی ارتباط غیرمستقیم", "adm:edit_sup_indirect", style=STYLE_PRIMARY)],
        [btn("👥 تغییر آیدی گروه", "adm:edit_sup_group", style=STYLE_PRIMARY)],
        [btn("بــرگـشـت", "adm:home")],
    ])
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "adm:edit_sup_direct")
async def admin_edit_sup_direct(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.support_direct_edit)
    await call.message.answer(
        "💬 <b>تغییر آیدی ارتباط مستقیم پشتیبانی</b>\n\n"
        f"آیدی فعلی: <code>{get_setting('support_id_2')}</code>\n"
        "✍️ یوزرنیم جدید را ارسال کنید (مثال: <code>@DarkPanel_Sup</code>):")


@router.message(Admin.support_direct_edit, F.text)
async def admin_save_sup_direct(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    val = (message.text or "").strip().replace("https://t.me/", "").lstrip("@")
    await state.clear()
    set_setting("support_id_2", f"@{val}")
    await message.answer(f"✅ آیدی ارتباط مستقیم پشتیبانی به <code>@{val}</code> تغییر یافت.",
                         reply_markup=admin_kb())


@router.callback_query(F.data == "adm:edit_sup_indirect")
async def admin_edit_sup_indirect(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.support_indirect_edit)
    await call.message.answer(
        "📧 <b>تغییر آیدی ارتباط غیرمستقیم پشتیبانی</b>\n\n"
        f"آیدی فعلی: <code>{get_setting('support_id')}</code>\n"
        "✍️ یوزرنیم جدید را ارسال کنید (مثال: <code>@DarkPanelSup</code>):")


@router.message(Admin.support_indirect_edit, F.text)
async def admin_save_sup_indirect(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    val = (message.text or "").strip().replace("https://t.me/", "").lstrip("@")
    await state.clear()
    set_setting("support_id", f"@{val}")
    await message.answer(f"✅ آیدی ارتباط غیرمستقیم پشتیبانی به <code>@{val}</code> تغییر یافت.",
                         reply_markup=admin_kb())


@router.callback_query(F.data == "adm:edit_sup_group")
async def admin_edit_sup_group(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.support_group_edit)
    await call.message.answer(
        "👥 <b>تغییر آیدی گروه</b>\n\n"
        f"آیدی فعلی: <code>{get_setting('support_group')}</code>\n"
        "✍️ یوزرنیم گروه جدید را ارسال کنید (مثال: <code>@DarkPanel_Chat</code>):")


@router.message(Admin.support_group_edit, F.text)
async def admin_save_sup_group(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    val = (message.text or "").strip().replace("https://t.me/", "").lstrip("@")
    await state.clear()
    set_setting("support_group", f"@{val}")
    await message.answer(f"✅ آیدی گروه به <code>@{val}</code> تغییر یافت.",
                         reply_markup=admin_kb())


# --- New Feature 2: Purchase Report Channel Config (`adm:report_ch`) --------

@router.callback_query(F.data == "adm:report_ch")
async def admin_report_channel_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    ch = (get_setting("report_channel") or "").strip()
    ch_display = f"<code>{ch}</code> (فعال 🟢)" if ch and ch != "0" else "غیرفعال 🔴"
    text = (
        "📢 <b>تنظیم کانال گزارش خریدهای ربات</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"📌 کانال فعلی گزارش خرید: {ch_display}\n"
        "━━━━━━━━━━━━━━━\n"
        "💡 پس از هر خرید، یک گزارش اختصاصی متناسب با نوع محصول (استارز، پرمیوم، تون، گیفت، ری‌اکشن) به همراه <b>دکمه آبی ورود به ربات</b> در این کانال ارسال می‌شود.\n"
        "⚠️ نکته: ربات باید در کانال مورد نظر <b>ادمین (Admin)</b> باشد."
    )
    markup = ikb([
        [btn("✏️ تنظیم / تغییر آیدی کانال گزارش", "adm:report_ch_set", style=STYLE_SUCCESS)],
        [btn("🧪 ارسال گزارش تست به کانال", "adm:report_ch_test", style=STYLE_PRIMARY)],
        [btn("🔕 غیرفعال کردن ارسال گزارش به کانال", "adm:report_ch_off", style=STYLE_DANGER)],
        [btn("بــرگـشـت", "adm:home")],
    ])
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "adm:report_ch_set")
async def admin_report_ch_set_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.report_channel_edit)
    await call.message.answer(
        "📢 <b>تنظیم آیدی کانال گزارش خرید</b>\n\n"
        "✍️ یوزرنیم کانال (با @ مانند <code>@DarkPanelReport</code>) یا آیدی عددی کانال (مانند <code>-1001234567890</code>) را ارسال کنید:")


@router.message(Admin.report_channel_edit, F.text)
async def admin_report_ch_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip().replace("https://t.me/", "")
    if not raw.startswith("@") and not raw.lstrip("-").isdigit():
        raw = f"@{raw}"
    await state.clear()
    set_setting("report_channel", raw)
    await message.answer(
        f"✅ کانال گزارش خرید به <code>{raw}</code> تغییر یافت!\n"
        "📌 مطمئن شوید ربات در این کانال ادمین است.",
        reply_markup=admin_kb())


@router.callback_query(F.data == "adm:report_ch_off")
async def admin_report_ch_off(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    set_setting("report_channel", "")
    await call.answer("🔕 ارسال گزارش به کانال غیرفعال شد.", show_alert=True)
    await admin_report_channel_menu(call, state)


@router.callback_query(F.data == "adm:report_ch_test")
async def admin_report_ch_test(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    ch = (get_setting("report_channel") or "").strip()
    if not ch or ch == "0":
        await call.answer("❌ ابتدا آیدی کانال گزارش خرید را ثبت کنید!", show_alert=True)
        return
    dummy_order = {
        "kind": "ton_personal",
        "title": "💎 تون‌کوین — واریز به کیف پول شخصی",
        "qty": 2.5,
        "recipient": "UQCD39VS5jcptHL8vMjEXrzGaRcCVYto7HUn4bpAOg8xqB2N",
        "total": int(round(2.5 * price("ton_personal_price"))),
        "tracking_code": "DRK-TEST9999",
        "user_id": call.from_user.id,
    }
    buyer = get_user(call.from_user.id)
    await send_purchase_report_to_channel(call.bot, dummy_order, buyer)
    await call.answer("✅ گزارش تست به کانال ارسال شد (در صورت ادمین بودن ربات).", show_alert=True)


# --- New Feature 3: Editable Start / Welcome Message (`adm:welcome_edit`) ---

@router.callback_query(F.data == "adm:welcome_edit")
async def admin_welcome_edit_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.welcome_text_input)
    curr = get_welcome_text()
    await call.message.answer(
        "👋 <b>ویرایش متن خوش‌آمدگویی (پیام استارت ربات)</b>\n\n"
        f"📌 متن فعلی:\n{curr}\n\n"
        "✍️ متن جدید استارت را ارسال کنید (یا کلمه <code>پیشفرض</code> را بفرستید تا به حالت اولیه برگردد):",
        reply_markup=ikb([[btn("بــرگـشـت", "adm:home")]]))


@router.message(Admin.welcome_text_input, F.text)
async def admin_welcome_edit_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    txt = (message.text or "").strip()
    await state.clear()
    if txt in ("پیشفرض", "default", "پیش فرض"):
        set_setting("welcome_text", "")
        await message.answer("✅ متن استارت ربات به حالت پیش‌فرض بازگردانده شد.", reply_markup=admin_kb())
    else:
        set_setting("welcome_text", txt)
        await message.answer("✅ متن خوش‌آمدگویی استارت با موفقیت ذخیره شد!", reply_markup=admin_kb())


# --- New Feature 4: Wallet Gift Codes Generator (`adm:giftcard_menu`) -------

@router.callback_query(F.data == "adm:giftcard_menu")
async def admin_giftcard_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    with closing(db()) as conn:
        rows = conn.execute(
            "SELECT * FROM wallet_gift_codes ORDER BY created_at DESC LIMIT 12"
        ).fetchall()
    lines = ["🎁 <b>مدیریت کدهای هدیه شارژ کیف پول</b>\n"]
    kb_rows = []
    if not rows:
        lines.append("⚪️ هنوز کد هدیه‌ای ساخته نشده است.")
    for r in rows:
        lines.append(
            f"🔹 <code>{r['code']}</code> — <b>{fmt(r['amount'])} تومان</b> "
            f"(استفاده: {r['used_count']}/{r['max_uses']})")
        kb_rows.append([btn(f"🗑 حذف کد {r['code']}", f"admdelgc:{r['code']}", style=STYLE_DANGER)])
    kb_rows.append([btn("➕ ساخت کد هدیه جدید", "adm:giftcard_add", style=STYLE_SUCCESS)])
    kb_rows.append([btn("بــرگـشـت", "adm:home")])
    await call.message.answer("\n".join(lines), reply_markup=ikb(kb_rows))


@router.callback_query(F.data.startswith("admdelgc:"))
async def admin_giftcard_delete(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    code = call.data.split(":", 1)[1]
    with closing(db()) as conn:
        conn.execute("DELETE FROM wallet_gift_codes WHERE code=?", (code,))
        conn.commit()
    await call.answer(f"🗑 کد هدیه {code} حذف شد.")
    await admin_giftcard_menu(call, state)


@router.callback_query(F.data == "adm:giftcard_add")
async def admin_giftcard_add_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.giftcard_create)
    await call.message.answer(
        "🎁 <b>ساخت کد هدیه شارژ کیف پول</b>\n\n"
        "✍️ لطفاً اطلاعات کد را با فرمت <code>کد:مبلغ:تعداد_استفاده</code> ارسال کنید:\n"
        "📌 مثال (کد GIFT50 به مبلغ ۵۰,۰۰۰ تومان برای ۱۰ نفر):\n"
        "<code>GIFT50:50000:10</code>")


@router.message(Admin.giftcard_create, F.text)
async def admin_giftcard_create_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    parts = [p.strip() for p in (message.text or "").strip().split(":")]
    if len(parts) not in (2, 3) or not parts[1].replace(",", "").isdigit():
        await message.answer("❌ فرمت نادرست است!\n📌 نمونه صحیح: <code>GIFT50:50000:10</code>")
        return
    code = parts[0]
    amount = int(parts[1].replace(",", ""))
    max_uses = int(parts[2]) if len(parts) == 3 and parts[2].isdigit() else 1
    await state.clear()
    with closing(db()) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO wallet_gift_codes(code,amount,max_uses,used_count,active,created_at)"
            " VALUES(?,?,?,0,1,?)",
            (code, amount, max_uses, int(time.time())))
        conn.commit()
    await message.answer(
        f"✅ کد هدیه <code>{code}</code> به مبلغ <b>{fmt(amount)} تومان</b> (ظرفیت: {max_uses} نفر) ساخته شد!\n"
        "کاربران می‌توانند از دکمه «🎁 ثبت کد هدیه شارژ» در بخش افزایش موجودی یا حساب کاربری آن را ثبت کنند.",
        reply_markup=admin_kb())


# --- New Feature 5: Bulk Percentage Price Adjustment (`adm:bulk_price`) -----

PRICE_SETTING_KEYS = [
    "price_per_star",
    "mem_plan_1",
    "mem_plan_2",
    "mem_plan_3",
    "mem_plan_4",
    "mem_plan_5",
    "mem_plan_6",
    "mem_plan_7",
    "ton_wallet_activation",
]


@router.callback_query(F.data == "adm:bulk_price")
async def admin_bulk_price_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.bulk_price_percent)
    await call.message.answer(
        "📈 <b>تغییر درصدی همزمان تمام قیمت‌های ربات</b>\n\n"
        "✍️ درصد تغییر را ارسال کنید:\n"
        "• برای افزایش قیمت‌ها عدد مثبت بفرستید (مثلاً <code>10</code> یعنی ۱۰٪ افزایش)\n"
        "• برای کاهش قیمت‌ها عدد منفی بفرستید (مثلاً <code>-5</code> یعنی ۵٪ کاهش):",
        reply_markup=ikb([[btn("بــرگـشـت", "adm:home")]]))


@router.message(Admin.bulk_price_percent, F.text)
async def admin_bulk_price_apply(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip().replace("%", "").replace("+", "")
    try:
        pct = float(raw)
    except ValueError:
        await message.answer("❌ لطفاً عدد معتبر ارسال کنید (مثال: <code>10</code> یا <code>-5</code>):")
        return
    if pct <= -95 or pct > 500:
        await message.answer("❌ درصد وارد شده خارج از محدوده مجاز است.")
        return
    await state.clear()
    factor = 1.0 + (pct / 100.0)
    updated_lines = []
    for k in PRICE_SETTING_KEYS:
        old_val = price(k)
        new_val = round(old_val * factor, 2) if k == "price_per_star" else int(round(old_val * factor))
        set_setting(k, str(new_val))
        updated_lines.append(f"• <code>{k}</code>: {fmt(old_val)} ⬅️ <b>{fmt(new_val)} تومان</b>")
    await message.answer(
        f"✅ تمام قیمت‌ها به اندازه <b>{pct:+}٪</b> تغییر کردند:\n\n" + "\n".join(updated_lines),
        reply_markup=admin_kb())


# --- New Feature 6: Minimum Order Limits Config (`adm:min_limits`) ----------

@router.callback_query(F.data == "adm:min_limits")
async def admin_min_limits_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    text = (
        "🔢 <b>تنظیم حداقل تعداد خرید محصولات</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"⭐️ حداقل خرید استارز: <b>{get_min_stars()} عدد</b>\n"
        f"👥 حداقل خرید ممبر فیک: <b>{fmt(get_min_members())} عدد</b>\n"
        f"❤️ حداقل خرید ری‌اکشن استارزی: <b>{get_min_reactions()} عدد</b>\n"
        f"💎 حداقل خرید تون (ولت شخصی): <b>{fmt(get_min_ton_personal())} TON</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "🔻 گزینه مورد نظر را برای ویرایش انتخاب کنید:"
    )
    markup = ikb([
        [btn(f"⭐️ تغییر حداقل استارز ({get_min_stars()})", "adm:min_stars", style=STYLE_PRIMARY)],
        [btn(f"👥 تغییر حداقل ممبر ({fmt(get_min_members())})", "adm:min_members", style=STYLE_PRIMARY)],
        [btn(f"❤️ تغییر حداقل ری‌اکشن ({get_min_reactions()})", "adm:min_react", style=STYLE_PRIMARY)],
        [btn(f"💎 تغییر حداقل تون ({fmt(get_min_ton_personal())})", "adm:min_ton", style=STYLE_PRIMARY)],
        [btn("بــرگـشـت", "adm:home")],
    ])
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "adm:min_stars")
async def admin_min_stars_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.min_stars_edit)
    await call.message.answer("⭐️ حداقل تعداد خرید استارز را به عدد ارسال کنید (پیش‌فرض: 50):")


@router.message(Admin.min_stars_edit, F.text)
async def admin_min_stars_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    t = (message.text or "").strip()
    if not t.isdigit() or int(t) < 1:
        await message.answer("❌ عدد صحیح بزرگ‌تر از صفر ارسال کنید.")
        return
    await state.clear()
    set_setting("min_stars_qty", t)
    await message.answer(f"✅ حداقل خرید استارز روی <b>{t} عدد</b> تنظیم شد.", reply_markup=admin_kb())


@router.callback_query(F.data == "adm:min_members")
async def admin_min_members_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.min_members_edit)
    await call.message.answer("👥 حداقل تعداد خرید ممبر فیک را به عدد ارسال کنید (پیش‌فرض: 1000):")


@router.message(Admin.min_members_edit, F.text)
async def admin_min_members_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    t = (message.text or "").strip().replace(",", "")
    if not t.isdigit() or int(t) < 100:
        await message.answer("❌ عدد صحیح بزرگ‌تر یا مساوی 100 ارسال کنید.")
        return
    await state.clear()
    set_setting("min_members_qty", t)
    await message.answer(f"✅ حداقل خرید ممبر فیک روی <b>{fmt(int(t))} عدد</b> تنظیم شد.", reply_markup=admin_kb())


@router.callback_query(F.data == "adm:min_react")
async def admin_min_react_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.min_reaction_edit)
    await call.message.answer("❤️ حداقل تعداد خرید ری‌اکشن استارزی را به عدد ارسال کنید (پیش‌فرض: 5):")


@router.message(Admin.min_reaction_edit, F.text)
async def admin_min_react_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    t = (message.text or "").strip()
    if not t.isdigit() or int(t) < 1:
        await message.answer("❌ عدد صحیح بزرگ‌تر از صفر ارسال کنید.")
        return
    await state.clear()
    set_setting("min_reaction_qty", t)
    await message.answer(f"✅ حداقل خرید ری‌اکشن روی <b>{t} عدد</b> تنظیم شد.", reply_markup=admin_kb())


@router.callback_query(F.data == "adm:min_ton")
async def admin_min_ton_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.min_ton_edit)
    await call.message.answer("💎 حداقل مقدار خرید تون (ولت شخصی) را ارسال کنید (پیش‌فرض: 0.1):")


@router.message(Admin.min_ton_edit, F.text)
async def admin_min_ton_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    t = (message.text or "").strip().replace(",", ".")
    try:
        val = float(t)
        if val <= 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ عدد معتبر بزرگ‌تر از صفر ارسال کنید (مثال: 0.1).")
        return
    await state.clear()
    set_setting("min_ton_personal_qty", str(val))
    await message.answer(f"✅ حداقل خرید تون شخصی روی <b>{fmt(val)} TON</b> تنظیم شد.", reply_markup=admin_kb())


# --- New Feature 7: Recent Orders Across Bot (`adm:recent_orders`) ----------

@router.callback_query(F.data == "adm:recent_orders")
async def admin_recent_orders(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    with closing(db()) as conn:
        rows = conn.execute(
            "SELECT * FROM orders ORDER BY id DESC LIMIT 15"
        ).fetchall()
    if not rows:
        await call.message.answer("📋 هنوز هیچ سفارشی در ربات ثبت نشده است.", reply_markup=admin_kb())
        return
    lines = ["📋 <b>۱۵ سفارش اخیر ثبت‌شده در دارک پنل:</b>\n"]
    for r in rows:
        lines.append(
            f"🔹 <code>{r['tracking_code']}</code> | <b>{r['title']}</b>\n"
            f"   👤 کاربر: <code>{r['user_id']}</code> | 🎯 گیرنده: <code>{r['recipient']}</code>\n"
            f"   💵 {fmt(r['total'])} تومان | 📌 وضعیت: <b>{r['status']}</b>")
    await call.message.answer("\n\n".join(lines), reply_markup=admin_kb())


# --- New Feature 8: Lookup & Manage Order by Tracking Code (`adm:order_lookup`)

@router.callback_query(F.data == "adm:order_lookup")
async def admin_order_lookup_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.order_lookup_code)
    await call.message.answer(
        "🔍 <b>جستجو و مدیریت سفارش با کد رهگیری</b>\n\n"
        "✍️ کد رهگیری سفارش را ارسال کنید (مثال: <code>DRK-12345678</code>):")


@router.message(Admin.order_lookup_code, F.text)
async def admin_order_lookup_input(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    code = (message.text or "").strip().upper()
    await state.clear()
    with closing(db()) as conn:
        order = conn.execute(
            "SELECT * FROM orders WHERE tracking_code=?", (code,)).fetchone()
    if not order:
        await message.answer(f"❌ سفارشی با کد <code>{code}</code> یافت نشد.", reply_markup=admin_kb())
        return
    buyer = get_user(order["user_id"])
    b_name = buyer["name"] if buyer else "—"
    b_uname = f"@{buyer['username']}" if buyer and buyer["username"] else "—"
    b_phone = buyer["phone"] if buyer and buyer["phone"] else "—"
    await message.answer(
        "🧾 <b>جزئیات کامل سفارش</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"🔎 کد رهگیری: <code>{order['tracking_code']}</code>\n"
        f"📦 محصول: <b>{order['title']}</b> (<code>{order['kind']}</code>)\n"
        f"🔢 مقدار: <b>{fmt(order['qty'])}</b>\n"
        f"🎯 گیرنده: <code>{order['recipient']}</code>\n"
        f"💵 مبلغ: <b>{fmt(order['total'])} تومان</b>\n"
        f"📌 وضعیت فعلی: <b>{order['status']}</b>\n"
        + (f"📝 جزئیات: <code>{order['extra']}</code>\n" if order["extra"] else "")
        + "━━━━━━━━━━━━━━━\n"
        f"👤 خریدار: {b_name} (<code>{order['user_id']}</code>)\n"
        f"🔗 یوزرنیم: {b_uname} | 📱 تلفن: <code>{b_phone}</code>",
        reply_markup=ikb([
            [btn("✅ تایید / ارسال مجدد", f"admok:{code}", style=STYLE_SUCCESS),
             btn("❌ رد و بازگشت وجه به کیف پول", f"admno:{code}", style=STYLE_DANGER)],
            [btn("بــرگـشـت به پنل ادمین", "adm:home")],
        ]))


# --- New Feature 9: Top Referrers Leaderboard (`adm:top_refs`) --------------

@router.callback_query(F.data == "adm:top_refs")
async def admin_top_referrers(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    with closing(db()) as conn:
        rows = conn.execute(
            "SELECT * FROM users WHERE ref_count > 0 ORDER BY ref_count DESC, total_ref_earned DESC LIMIT 15"
        ).fetchall()
    if not rows:
        await call.message.answer("🏆 هنوز هیچ کاربری زیرمجموعه جذب نکرده است.", reply_markup=admin_kb())
        return
    lines = ["🏆 <b>لیست ۱۵ زیرمجموعه‌گیر برتر دارک پنل:</b>\n"]
    for idx, r in enumerate(rows, start=1):
        uname = f"@{r['username']}" if r["username"] else "—"
        lines.append(
            f"{idx}. <code>{r['id']}</code> — {r['name']} ({uname})\n"
            f"   👥 دعوت‌ها: <b>{r['ref_count']} نفر</b> | 💰 کل پاداش: <b>{fmt(r['total_ref_earned'])} تومان</b>")
    await call.message.answer("\n".join(lines), reply_markup=admin_kb())


# --- New Feature 10: Detailed Financial & Sales Report (`adm:finance_report`)

@router.callback_query(F.data == "adm:finance_report")
async def admin_finance_report(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    day_ago = int(time.time()) - 86400
    with closing(db()) as conn:
        total_rev = conn.execute(
            "SELECT COALESCE(SUM(total),0) s FROM orders WHERE status='delivered'"
        ).fetchone()["s"]
        today_rev = conn.execute(
            "SELECT COALESCE(SUM(total),0) s FROM orders WHERE status='delivered' AND created_at>=?",
            (day_ago,)).fetchone()["s"]
        today_cnt = conn.execute(
            "SELECT COUNT(*) c FROM orders WHERE status='delivered' AND created_at>=?",
            (day_ago,)).fetchone()["c"]
        total_topups = conn.execute(
            "SELECT COALESCE(SUM(amount),0) s FROM topups WHERE status='approved'"
        ).fetchone()["s"]
        total_user_bal = conn.execute(
            "SELECT COALESCE(SUM(balance),0) s FROM users"
        ).fetchone()["s"]
        total_ref_paid = conn.execute(
            "SELECT COALESCE(SUM(total_ref_earned),0) s FROM users"
        ).fetchone()["s"]
        by_kind = conn.execute(
            "SELECT kind, COUNT(*) c, COALESCE(SUM(total),0) s FROM orders"
            " WHERE status='delivered' GROUP BY kind"
        ).fetchall()

    kind_map = {
        "stars": "⭐️ استارز تلگرام",
        "member": "👥 ممبر فیک تلگرام",
        "ton_personal": "💎 تون (ولت شخصی)",
        "ton_wallet": "💎 فعال‌سازی ولت تون",
        "gift": "🎁 گیفت استارزی",
        "reaction": "❤️ ری‌اکشن استارزی",
    }
    kind_lines = []
    for row in by_kind:
        k_title = kind_map.get(row["kind"], row["kind"])
        kind_lines.append(f"• {k_title}: <b>{fmt(row['c'])} سفارش</b> ({fmt(row['s'])} تومان)")
    if not kind_lines:
        kind_lines.append("• هنوز سفارش تحویل‌شده‌ای ثبت نشده است.")

    text = (
        "💵 <b>گزارش مالی و فروش تفصیلی دارک پنل</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"💰 کل فروش موفق ربات: <b>{fmt(total_rev)} تومان</b>\n"
        f"📆 فروش ۲۴ ساعت اخیر: <b>{fmt(today_rev)} تومان</b> ({fmt(today_cnt)} سفارش)\n"
        f"💳 کل شارژهای کارت‌به‌کارت تاییدشده: <b>{fmt(total_topups)} تومان</b>\n"
        f"👛 مجموع موجودی فعلی کیف پول کاربران: <b>{fmt(total_user_bal)} تومان</b>\n"
        f"👥 کل پورسانت رفرال اضافه‌شده به کیف پول‌ها: <b>{fmt(total_ref_paid)} تومان</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "📊 <b>تفکیک فروش بر اساس محصول:</b>\n"
        + "\n".join(kind_lines)
    )
    await call.message.answer(text, reply_markup=admin_kb())


# --- Live Nobitex TON Price & Profit Settings (`adm:ton_pricing`) -----------

@router.callback_query(F.data == "adm:ton_pricing")
async def admin_ton_pricing_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer("🔄 در حال استعلام قیمت لحظه‌ای از نوبیتکس...")
    final_toman, raw_toman, pct, fixed = await get_effective_ton_price(force=True)
    profit_status = (
        "🟢 <b>بدون سود (قیمت خالص و دقیق نوبیتکس)</b>"
        if pct == 0 and fixed == 0
        else f"📈 <b>{pct:+}%</b> درصد سود + <b>{fmt(fixed)} تومان</b> سود ثابت"
    )
    text = (
        "💹 <b>قیمت لحظه‌ای تون‌کوین (API صرافی نوبیتکس) و تنظیمات سود</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"🏦 قیمت خالص لحظه‌ای نوبیتکس: <b>{fmt(raw_toman)} تومان</b>\n"
        f"⚙️ وضعیت سود فعلی: {profit_status}\n"
        f"💎 <b>قیمت نهایی هر ۱ تون در ربات: {fmt(final_toman)} تومان</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "💡 شما می‌توانید سود را روی ۰ بگذارید تا دقیقاً قیمت اصلی نوبیتکس بدون هیچ سودی در ربات لحاظ شود، و هر زمان خواستید درصد یا مبلغ سود دلخواه به آن اضافه کنید:"
    )
    markup = ikb([
        [btn("📊 تنظیم درصد سود روی قیمت تون", "adm:ton_profit_pct", style=STYLE_PRIMARY)],
        [btn("💵 تنظیم سود ثابت (تومان) روی هر تون", "adm:ton_profit_fixed", style=STYLE_PRIMARY)],
        [btn("🟢 حذف کامل سود (قیمت خالص نوبیتکس)", "adm:ton_profit_zero", style=STYLE_SUCCESS)],
        [btn("🔄 بروزرسانی مجدد نرخ نوبیتکس", "adm:ton_pricing", style=STYLE_PRIMARY)],
        [btn("بــرگـشـت", "adm:home")],
    ])
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "adm:ton_profit_zero")
async def admin_ton_profit_zero(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    set_setting("ton_profit_percent", "0")
    set_setting("ton_profit_toman", "0")
    await call.answer("✅ سود تون صفر شد؛ اکنون قیمت خالص و دقیق نوبیتکس فعال است.", show_alert=True)
    await admin_ton_pricing_menu(call, state)


@router.callback_query(F.data == "adm:ton_profit_pct")
async def admin_ton_profit_pct_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.ton_profit_pct_edit)
    await call.message.answer(
        "📊 <b>تنظیم درصد سود روی قیمت لحظه‌ای نوبیتکس</b>\n\n"
        f"مقدار فعلی: <code>{get_setting('ton_profit_percent')}%</code>\n"
        "✍️ درصد سود مورد نظر را به عدد ارسال کنید (مثلاً <code>3</code> برای ۳٪ سود یا <code>0</code> برای بدون سود):")


@router.message(Admin.ton_profit_pct_edit, F.text)
async def admin_ton_profit_pct_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip().replace("%", "")
    try:
        val = float(raw)
    except ValueError:
        await message.answer("❌ لطفاً عدد معتبر ارسال کنید (مثال: <code>2.5</code> یا <code>0</code>):")
        return
    await state.clear()
    set_setting("ton_profit_percent", str(val))
    final_toman, raw_toman, _, _ = await get_effective_ton_price(force=True)
    await message.answer(
        f"✅ درصد سود تون روی <b>{val}%</b> تنظیم شد.\n"
        f"🏦 نرخ خالص نوبیتکس: {fmt(raw_toman)} تومان\n"
        f"💎 قیمت نهایی در ربات: <b>{fmt(final_toman)} تومان</b>",
        reply_markup=admin_kb())


@router.callback_query(F.data == "adm:ton_profit_fixed")
async def admin_ton_profit_fixed_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.ton_profit_toman_edit)
    await call.message.answer(
        "💵 <b>تنظیم مبلغ سود ثابت (تومان) روی هر ۱ تون</b>\n\n"
        f"مقدار فعلی: <code>{fmt(get_setting('ton_profit_toman'))} تومان</code>\n"
        "✍️ مبلغ سود ثابت به تومان را ارسال کنید (مثلاً <code>5000</code> یا <code>0</code> برای بدون سود):")


@router.message(Admin.ton_profit_toman_edit, F.text)
async def admin_ton_profit_fixed_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip().replace(",", "")
    if not raw.lstrip("-").isdigit():
        await message.answer("❌ لطفاً مبلغ را به عدد ارسال کنید (مثال: <code>5000</code> یا <code>0</code>):")
        return
    await state.clear()
    set_setting("ton_profit_toman", str(int(raw)))
    final_toman, raw_toman, _, _ = await get_effective_ton_price(force=True)
    await message.answer(
        f"✅ سود ثابت هر ۱ تون روی <b>{fmt(int(raw))} تومان</b> تنظیم شد.\n"
        f"🏦 نرخ خالص نوبیتکس: {fmt(raw_toman)} تومان\n"
        f"💎 قیمت نهایی در ربات: <b>{fmt(final_toman)} تومان</b>",
        reply_markup=admin_kb())


# --- Restore Database Backup (`adm:restore_backup`) -------------------------

@router.callback_query(F.data == "adm:restore_backup")
async def admin_restore_backup_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.restore_db_file)
    await call.message.answer(
        "♻️ <b>بازگردانی بکاپ دیتابیس ربات</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "📂 لطفاً فایل بکاپ دیتابیس (با پسوند <code>.db</code> که قبلاً از ربات دریافت کرده‌اید) را در همین‌جا ارسال کنید تا تمامی اطلاعات کاربران، موجودی‌ها، سفارش‌ها و تنظیمات بازگردانی شوند:\n\n"
        "برای انصراف /cancel را بزنید.",
        reply_markup=ikb([[btn("بــرگـشـت", "adm:home")]]))


@router.message(Admin.restore_db_file, F.document)
async def admin_restore_backup_receive(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    doc = message.document
    tmp_path = DB_PATH + ".restore_tmp"
    try:
        file_info = await message.bot.get_file(doc.file_id)
        await message.bot.download_file(file_info.file_path, destination=tmp_path)
        with open(tmp_path, "rb") as fh:
            header = fh.read(16)
        if not header.startswith(b"SQLite format 3"):
            os.remove(tmp_path)
            await message.answer("❌ فایل ارسال شده یک دیتابیس معتبر SQLite (.db) نیست! لطفاً فایل بکاپ صحیح را بفرستید:")
            return
        with closing(sqlite3.connect(tmp_path)) as test_conn:
            chk = test_conn.execute("PRAGMA integrity_check").fetchone()[0]
            if chk != "ok":
                raise ValueError(f"Integrity check failed: {chk}")
        os.replace(tmp_path, DB_PATH)
        init_db()
        await state.clear()
        with closing(db()) as conn:
            u_cnt = conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"]
            o_cnt = conn.execute("SELECT COUNT(*) c FROM orders").fetchone()["c"]
            t_bal = conn.execute("SELECT COALESCE(SUM(balance),0) s FROM users").fetchone()["s"]
        await message.answer(
            "✅ <b>بکاپ دیتابیس با موفقیت بازگردانی شد!</b>\n"
            "━━━━━━━━━━━━━━━\n"
            f"👥 تعداد کاربران بازیابی‌شده: <b>{fmt(u_cnt)} نفر</b>\n"
            f"🧾 تعداد سفارش‌های بازیابی‌شده: <b>{fmt(o_cnt)} سفارش</b>\n"
            f"👛 مجموع موجودی کیف پول کاربران: <b>{fmt(t_bal)} تومان</b>",
            reply_markup=admin_kb())
    except Exception as exc:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        await message.answer(f"❌ خطا در بازگردانی فایل بکاپ: <code>{exc}</code>", reply_markup=admin_kb())


# --- Customize Any Section Text or Button Label (`adm:ui_custom`) -----------

@router.callback_query(F.data == "adm:ui_custom")
async def admin_ui_custom_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    text = (
        "✏️ <b>ویرایش متن بخش‌های ربات و نام دکمه‌ها</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "از این بخش می‌توانید متن هر قسمت از ربات یا نام هر کدام از دکمه‌های منوی اصلی و فروشگاه را به دلخواه تغییر دهید:"
    )
    markup = ikb([
        [btn("📝 ویرایش متن بخش‌های ربات", "adm:ui_texts", style=STYLE_SUCCESS)],
        [btn("🔘 تغییر نام دکمه‌های ربات", "adm:ui_btns", style=STYLE_PRIMARY)],
        [btn("🔄 بازگردانی همه متون و دکمه‌ها به پیش‌فرض", "adm:ui_reset_all", style=STYLE_DANGER)],
        [btn("بــرگـشـت", "adm:home")],
    ])
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "adm:ui_texts")
async def admin_ui_texts_list(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    rows = []
    for key, (label, _) in UI_TEXT_SECTIONS.items():
        rows.append([btn(f"📝 {label}", f"admuipick:{key}", style=STYLE_PRIMARY)])
    rows.append([btn("بــرگـشـت", "adm:ui_custom")])
    try:
        await call.message.edit_text(
            "📝 <b>کدام متن از بخش‌های ربات را می‌خواهید تغییر دهید؟</b>",
            reply_markup=ikb(rows))
    except TelegramBadRequest:
        await call.message.answer(
            "📝 <b>کدام متن از بخش‌های ربات را می‌خواهید تغییر دهید؟</b>",
            reply_markup=ikb(rows))


@router.callback_query(F.data == "adm:ui_btns")
async def admin_ui_btns_list(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    rows = []
    for key, (_, desc) in UI_BUTTON_DEFAULTS.items():
        curr_lbl = ui_btn(key)
        rows.append([btn(f"🔘 {desc} ({curr_lbl})", f"admuipick:{key}", style=STYLE_PRIMARY)])
    rows.append([btn("بــرگـشـت", "adm:ui_custom")])
    try:
        await call.message.edit_text(
            "🔘 <b>کدام دکمه را می‌خواهید تغییر نام دهید؟</b>",
            reply_markup=ikb(rows))
    except TelegramBadRequest:
        await call.message.answer(
            "🔘 <b>کدام دکمه را می‌خواهید تغییر نام دهید؟</b>",
            reply_markup=ikb(rows))


@router.callback_query(F.data.startswith("admuipick:"))
async def admin_ui_pick_item(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    key = call.data.split(":", 1)[1]
    await call.answer()
    if key in UI_BUTTON_DEFAULTS:
        label = UI_BUTTON_DEFAULTS[key][1]
        curr = ui_btn(key)
    elif key in UI_TEXT_SECTIONS:
        label = UI_TEXT_SECTIONS[key][0]
        curr = get_ui_text(key) or "پیش‌فرض سیستم"
    else:
        return
    await state.update_data(ui_edit_key=key)
    await state.set_state(Admin.ui_custom_edit)
    await call.message.answer(
        f"✏️ <b>ویرایش «{label}»</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"📌 مقدار فعلی:\n{curr}\n"
        "━━━━━━━━━━━━━━━\n"
        "✍️ مقدار جدید را ارسال کنید (یا کلمه <code>پیشفرض</code> را بفرستید تا به حالت اولیه برگردد):",
        reply_markup=ikb([[btn("بــرگـشـت", "adm:ui_custom")]]))


@router.message(Admin.ui_custom_edit, F.text)
async def admin_ui_custom_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    data = await state.get_data()
    key = data.get("ui_edit_key", "")
    val = (message.text or "").strip()
    await state.clear()
    if not key:
        return
    if val in ("پیشفرض", "پیش فرض", "default"):
        default_val = DEFAULT_TRUST_TEXT if key == "trust_text" else ""
        set_setting(key, default_val)
        await message.answer(
            "✅ مورد انتخاب‌شده به حالت پیش‌فرض بازگردانده شد.",
            reply_markup=main_reply_kb(message.from_user.id))
    else:
        set_setting(key, val)
        await message.answer(
            "✅ تغییرات با موفقیت ذخیره و در ربات اعمال شد!",
            reply_markup=main_reply_kb(message.from_user.id))
    await message.answer("👑 پنل مدیریت دارک پنل", reply_markup=admin_kb())


@router.callback_query(F.data == "adm:ui_reset_all")
async def admin_ui_reset_all(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    for k in UI_BUTTON_DEFAULTS:
        set_setting(k, "")
    for k in UI_TEXT_SECTIONS:
        if k == "trust_text":
            set_setting(k, DEFAULT_TRUST_TEXT)
        else:
            set_setting(k, "")
    await call.answer("✅ تمام متون و نام دکمه‌ها به حالت پیش‌فرض بازگردانده شدند.", show_alert=True)
    await call.message.answer("🔄 منوی اصلی به حالت پیش‌فرض بازگشت.",
                              reply_markup=main_reply_kb(call.from_user.id))


# --- Extra Admin Feature 1: Dedicated Fake Member Plan Prices (`adm:member_prices`)

@router.callback_query(F.data == "adm:member_prices")
async def admin_member_prices_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    rows = []
    for plan_id, plan_title, s_key in FAKE_MEMBER_PLANS:
        rows.append([
            btn(
                f"✏️ {plan_title}: {fmt(int(round(price(s_key))))} تومان",
                f"admmemprice:{s_key}",
                style=STYLE_PRIMARY,
            )
        ])
    rows.append([btn("بــرگـشـت", "adm:home")])
    text = (
        "👥 <b>تنظیم تعرفه پلن‌های خرید ممبر فیک تلگرام (به ازای هر ۱۰۰۰ عدد)</b>\n\n"
        "🔻 روی هر پلن بزنید تا قیمت جدید آن (به تومان) را تنظیم کنید:"
    )
    try:
        await call.message.edit_text(text, reply_markup=ikb(rows))
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=ikb(rows))


@router.callback_query(F.data.startswith("admmemprice:"))
async def admin_member_price_pick(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    s_key = call.data.split(":", 1)[1]
    found = next((item for item in FAKE_MEMBER_PLANS if item[2] == s_key), None)
    p_title = found[1] if found else s_key
    await call.answer()
    await state.update_data(mem_price_key=s_key, mem_price_title=p_title)
    await state.set_state(Admin.member_plan_price_edit)
    await call.message.answer(
        f"👥 <b>ویرایش تعرفه «{p_title}»</b>\n"
        f"💰 قیمت فعلی هر ۱۰۰۰ عدد: <b>{fmt(int(round(price(s_key))))} تومان</b>\n\n"
        "✍️ قیمت جدید هر ۱۰۰۰ ممبر را به تومان ارسال کنید (مثلاً <code>25000</code>):")


@router.message(Admin.member_plan_price_edit, F.text)
async def admin_member_price_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip().replace(",", "")
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("❌ لطفاً مبلغ را به صورت عدد صحیح به تومان ارسال کنید:")
        return
    data = await state.get_data()
    await state.clear()
    set_setting(data["mem_price_key"], str(int(raw)))
    await message.answer(
        f"✅ قیمت هر ۱۰۰۰ عدد «{data['mem_price_title']}» به <b>{fmt(int(raw))} تومان</b> تغییر یافت.",
        reply_markup=admin_kb())


# --- Extra Admin Feature 2: Lock / Unlock New Orders (`adm:toggle_orders`) --

@router.callback_query(F.data == "adm:toggle_orders")
async def admin_toggle_orders(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    curr = get_setting("orders_locked")
    new_val = "0" if curr == "1" else "1"
    set_setting("orders_locked", new_val)
    msg = "🔴 ثبت سفارش موقتاً قفل شد." if new_val == "1" else "🟢 ثبت سفارش برای کاربران باز شد."
    await call.answer(msg, show_alert=True)
    try:
        await call.message.edit_reply_markup(reply_markup=admin_kb())
    except TelegramBadRequest:
        pass


# --- Extra Admin Feature 3: Export Users & Orders to CSV (`adm:export_csv`) -

@router.callback_query(F.data == "adm:export_csv")
async def admin_export_csv(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer("📊 در حال ساخت فایل‌های اکسل (CSV)...")
    import csv
    from aiogram.types import FSInputFile

    users_csv_path = os.path.join(os.path.dirname(DB_PATH), "darkpanel_users.csv")
    orders_csv_path = os.path.join(os.path.dirname(DB_PATH), "darkpanel_orders.csv")
    with closing(db()) as conn:
        u_rows = conn.execute("SELECT * FROM users ORDER BY id DESC").fetchall()
        o_rows = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()

    with open(users_csv_path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["ID", "Name", "Username", "Phone", "Balance", "DiscountBalance", "Points", "RefCount", "TotalRefEarned"])
        for u in u_rows:
            writer.writerow([u["id"], u["name"], u["username"], u["phone"], u["balance"], u["discount_balance"], u["points"], u["ref_count"], u["total_ref_earned"]])

    with open(orders_csv_path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["OrderID", "TrackingCode", "UserID", "Kind", "Title", "Qty", "Recipient", "TotalToman", "Status", "Extra"])
        for o in o_rows:
            writer.writerow([o["id"], o["tracking_code"], o["user_id"], o["kind"], o["title"], o["qty"], o["recipient"], o["total"], o["status"], o["extra"]])

    await call.message.answer_document(
        FSInputFile(users_csv_path, filename=f"users_{int(time.time())}.csv"),
        caption=f"👥 فایل اکسل (CSV) لیست کاربران ({len(u_rows)} کاربر)")
    await call.message.answer_document(
        FSInputFile(orders_csv_path, filename=f"orders_{int(time.time())}.csv"),
        caption=f"🧾 فایل اکسل (CSV) لیست سفارش‌ها ({len(o_rows)} سفارش)")


# --- Extra Admin Feature 4: Cleanup Rejected Orders & Topups (`adm:cleanup_db`)

@router.callback_query(F.data == "adm:cleanup_db")
async def admin_cleanup_db(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    with closing(db()) as conn:
        c1 = conn.execute("DELETE FROM orders WHERE status IN ('rejected','refunded')").rowcount
        c2 = conn.execute("DELETE FROM topups WHERE status='rejected'").rowcount
        conn.commit()
    await call.answer(f"🧹 پاکسازی انجام شد: {c1} سفارش ردشده و {c2} رسید ردشده حذف گردید.", show_alert=True)


# --- Extra Admin Feature 5: Targeted Broadcast (`adm:target_broadcast`) -----

@router.callback_query(F.data == "adm:target_broadcast")
async def admin_target_broadcast_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    markup = ikb([
        [btn("💎 ارسال به خریداران ارز تون", "admtb:ton_personal", style=STYLE_PRIMARY),
         btn("👥 ارسال به خریداران ممبر", "admtb:member", style=STYLE_PRIMARY)],
        [btn("⭐️ ارسال به خریداران استارز", "admtb:stars", style=STYLE_PRIMARY),
         btn("👛 ارسال به کاربران دارای موجودی", "admtb:has_balance", style=STYLE_SUCCESS)],
        [btn("بــرگـشـت", "adm:home")],
    ])
    await call.message.answer(
        "🎯 <b>ارسال پیام هدفمند به گروه خاصی از کاربران</b>\n\n"
        "🔻 جامعه هدف پیام خود را انتخاب کنید:",
        reply_markup=markup)


@router.callback_query(F.data.startswith("admtb:"))
async def admin_target_broadcast_pick(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    target = call.data.split(":", 1)[1]
    await call.answer()
    await state.update_data(tb_target=target)
    await state.set_state(Admin.target_broadcast_text)
    await call.message.answer("✍️ متن پیام خود را برای ارسال به این گروه از کاربران بنویسید:")


@router.message(Admin.target_broadcast_text, F.text)
async def admin_target_broadcast_send(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    data = await state.get_data()
    target = data.get("tb_target", "")
    text = message.text or ""
    await state.clear()
    with closing(db()) as conn:
        if target == "has_balance":
            rows = conn.execute("SELECT id FROM users WHERE balance > 0").fetchall()
        else:
            rows = conn.execute("SELECT DISTINCT user_id AS id FROM orders WHERE kind=?", (target,)).fetchall()
    ok = fail = 0
    for r in rows:
        try:
            await message.bot.send_message(r["id"], text)
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await message.answer(
        f"🎯 ارسال پیام هدفمند به پایان رسید.\n✅ موفق: {ok}\n❌ ناموفق: {fail}",
        reply_markup=admin_kb())


# --- Live Stars & Star Gifts Pricing + Profit Controls (`adm:stars_gift_pricing`)

@router.callback_query(F.data == "adm:stars_gift_pricing")
async def admin_stars_gift_pricing_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer("🔄 در حال استعلام نرخ لحظه‌ای از نوبیتکس...")
    final_star, raw_star, usdt_toman, s_pct, s_fixed = await get_effective_star_price(force=True)
    g15, raw15, _, g_pct, g_fixed = await get_effective_gift_price(15)
    g25, raw25, _, _, _ = await get_effective_gift_price(25)
    g50, raw50, _, _, _ = await get_effective_gift_price(50)
    g100, raw100, _, _, _ = await get_effective_gift_price(100)
    base_usdt = get_setting("star_base_usdt") or "0.015"

    star_profit_str = (
        "🟢 <b>بدون سود (قیمت خالص و دقیق لحظه‌ای)</b>"
        if s_pct == 0 and s_fixed == 0
        else f"📈 <b>{s_pct:+}%</b> درصد سود + <b>{fmt(s_fixed)} تومان</b> سود ثابت هر استارز"
    )
    gift_profit_str = (
        "🟢 <b>بدون سود (قیمت خالص و دقیق لحظه‌ای)</b>"
        if g_pct == 0 and g_fixed == 0
        else f"📈 <b>{g_pct:+}%</b> درصد سود + <b>{fmt(g_fixed)} تومان</b> سود ثابت هر گیفت"
    )
    text = (
        "⭐️🎁 <b>قیمت لحظه‌ای استارز و گیفت‌های استارزی + تنظیمات سود</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"🏦 نرخ لحظه‌ای تتر (USDT) نوبیتکس: <b>{fmt(usdt_toman)} تومان</b>\n"
        f"⚙️ ضریب پایه جهانی هر ۱ استارز: <code>{base_usdt} USDT</code>\n"
        "━━━━━━━━━━━━━━━\n"
        "⭐️ <b>وضعیت قیمت هر ۱ دونه استارز:</b>\n"
        f"• قیمت خالص لحظه‌ای هر استارز: <b>{fmt(raw_star)} تومان</b>\n"
        f"• وضعیت سود استارز: {star_profit_str}\n"
        f"• <b>قیمت نهایی هر ۱ استارز در ربات: {fmt(final_star)} تومان</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "🎁 <b>وضعیت قیمت لحظه‌ای گیفت‌ها:</b>\n"
        f"• وضعیت سود گیفت: {gift_profit_str}\n"
        f"• گیفت ۱۵ استارزی (خالص {fmt(raw15)} ت): <b>{fmt(g15)} تومان</b>\n"
        f"• گیفت ۲۵ استارزی (خالص {fmt(raw25)} ت): <b>{fmt(g25)} تومان</b>\n"
        f"• گیفت ۵۰ استارزی (خالص {fmt(raw50)} ت): <b>{fmt(g50)} تومان</b>\n"
        f"• گیفت ۱۰۰ استارزی (خالص {fmt(raw100)} ت): <b>{fmt(g100)} تومان</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "🔻 از دکمه‌های زیر می‌توانید روی قیمت لحظه‌ای استارز یا گیفت سود بکشید یا آن‌ها را بدون سود بگذارید:"
    )
    markup = ikb([
        [btn("📊 درصد سود هر استارز", "adm:star_profit_pct", style=STYLE_PRIMARY),
         btn("💵 سود ثابت (تومان) هر استارز", "adm:star_profit_fixed", style=STYLE_PRIMARY)],
        [btn("🟢 حذف سود استارز (قیمت خالص لحظه‌ای)", "adm:star_profit_zero", style=STYLE_SUCCESS)],
        [btn("📊 درصد سود گیفت‌ها", "adm:gift_profit_pct", style=STYLE_PRIMARY),
         btn("💵 سود ثابت (تومان) هر گیفت", "adm:gift_profit_fixed", style=STYLE_PRIMARY)],
        [btn("🟢 حذف سود گیفت (قیمت خالص لحظه‌ای)", "adm:gift_profit_zero", style=STYLE_SUCCESS)],
        [btn(f"⚙️ تغییر ضریب دلاری هر استارز ({base_usdt}$)", "adm:star_base_usdt", style=STYLE_PRIMARY)],
        [btn("🔄 بروزرسانی مجدد نرخ لحظه‌ای", "adm:stars_gift_pricing", style=STYLE_PRIMARY)],
        [btn("بــرگـشـت", "adm:home")],
    ])
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "adm:star_profit_zero")
async def admin_star_profit_zero(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    set_setting("star_profit_percent", "0")
    set_setting("star_profit_toman", "0")
    await call.answer("✅ سود استارز صفر شد؛ اکنون قیمت خالص و دقیق لحظه‌ای فعال است.", show_alert=True)
    await admin_stars_gift_pricing_menu(call, state)


@router.callback_query(F.data == "adm:gift_profit_zero")
async def admin_gift_profit_zero(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    set_setting("gift_profit_percent", "0")
    set_setting("gift_profit_toman", "0")
    await call.answer("✅ سود گیفت‌ها صفر شد؛ اکنون قیمت خالص و دقیق لحظه‌ای فعال است.", show_alert=True)
    await admin_stars_gift_pricing_menu(call, state)


@router.callback_query(F.data == "adm:star_profit_pct")
async def admin_star_profit_pct_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.star_profit_pct_edit)
    await call.message.answer(
        "📊 <b>تنظیم درصد سود روی قیمت لحظه‌ای هر استارز</b>\n\n"
        f"مقدار فعلی: <code>{get_setting('star_profit_percent')}%</code>\n"
        "✍️ درصد سود مورد نظر را به عدد ارسال کنید (مثلاً <code>5</code> برای ۵٪ سود یا <code>0</code> برای بدون سود):")


@router.message(Admin.star_profit_pct_edit, F.text)
async def admin_star_profit_pct_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip().replace("%", "")
    try:
        val = float(raw)
    except ValueError:
        await message.answer("❌ لطفاً عدد معتبر ارسال کنید (مثال: <code>5</code> یا <code>0</code>):")
        return
    await state.clear()
    set_setting("star_profit_percent", str(val))
    final_star, raw_star, _, _, _ = await get_effective_star_price(force=True)
    await message.answer(
        f"✅ درصد سود هر استارز روی <b>{val}%</b> تنظیم شد.\n"
        f"⭐️ قیمت خالص لحظه‌ای: {fmt(raw_star)} تومان\n"
        f"💰 قیمت نهایی هر استارز در ربات: <b>{fmt(final_star)} تومان</b>",
        reply_markup=admin_kb())


@router.callback_query(F.data == "adm:star_profit_fixed")
async def admin_star_profit_fixed_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.star_profit_toman_edit)
    await call.message.answer(
        "💵 <b>تنظیم سود ثابت (تومان) روی هر ۱ دونه استارز</b>\n\n"
        f"مقدار فعلی: <code>{fmt(get_setting('star_profit_toman'))} تومان</code>\n"
        "✍️ مبلغ سود ثابت به تومان برای هر ۱ استارز را ارسال کنید (مثلاً <code>200</code> یا <code>0</code> برای بدون سود):")


@router.message(Admin.star_profit_toman_edit, F.text)
async def admin_star_profit_fixed_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip().replace(",", "")
    if not raw.lstrip("-").isdigit():
        await message.answer("❌ لطفاً مبلغ را به عدد ارسال کنید (مثال: <code>200</code> یا <code>0</code>):")
        return
    await state.clear()
    set_setting("star_profit_toman", str(int(raw)))
    final_star, raw_star, _, _, _ = await get_effective_star_price(force=True)
    await message.answer(
        f"✅ سود ثابت هر ۱ استارز روی <b>{fmt(int(raw))} تومان</b> تنظیم شد.\n"
        f"⭐️ قیمت خالص لحظه‌ای: {fmt(raw_star)} تومان\n"
        f"💰 قیمت نهایی هر استارز در ربات: <b>{fmt(final_star)} تومان</b>",
        reply_markup=admin_kb())


@router.callback_query(F.data == "adm:gift_profit_pct")
async def admin_gift_profit_pct_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.gift_profit_pct_edit)
    await call.message.answer(
        "📊 <b>تنظیم درصد سود روی قیمت لحظه‌ای گیفت‌های استارزی</b>\n\n"
        f"مقدار فعلی: <code>{get_setting('gift_profit_percent')}%</code>\n"
        "✍️ درصد سود مورد نظر را به عدد ارسال کنید (مثلاً <code>5</code> برای ۵٪ سود یا <code>0</code> برای بدون سود):")


@router.message(Admin.gift_profit_pct_edit, F.text)
async def admin_gift_profit_pct_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip().replace("%", "")
    try:
        val = float(raw)
    except ValueError:
        await message.answer("❌ لطفاً عدد معتبر ارسال کنید (مثال: <code>5</code> یا <code>0</code>):")
        return
    await state.clear()
    set_setting("gift_profit_percent", str(val))
    g15, raw15, _, _, _ = await get_effective_gift_price(15, force=True)
    await message.answer(
        f"✅ درصد سود گیفت‌ها روی <b>{val}%</b> تنظیم شد.\n"
        f"🎁 نمونه گیفت ۱۵ استارزی: خالص {fmt(raw15)} تومان ⬅️ نهایی <b>{fmt(g15)} تومان</b>",
        reply_markup=admin_kb())


@router.callback_query(F.data == "adm:gift_profit_fixed")
async def admin_gift_profit_fixed_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.gift_profit_toman_edit)
    await call.message.answer(
        "💵 <b>تنظیم مبلغ سود ثابت (تومان) روی هر گیفت استارزی</b>\n\n"
        f"مقدار فعلی: <code>{fmt(get_setting('gift_profit_toman'))} تومان</code>\n"
        "✍️ مبلغ سود ثابت به تومان برای هر گیفت را ارسال کنید (مثلاً <code>5000</code> یا <code>0</code> برای بدون سود):")


@router.message(Admin.gift_profit_toman_edit, F.text)
async def admin_gift_profit_fixed_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip().replace(",", "")
    if not raw.lstrip("-").isdigit():
        await message.answer("❌ لطفاً مبلغ را به عدد ارسال کنید (مثال: <code>5000</code> یا <code>0</code>):")
        return
    await state.clear()
    set_setting("gift_profit_toman", str(int(raw)))
    g15, raw15, _, _, _ = await get_effective_gift_price(15, force=True)
    await message.answer(
        f"✅ سود ثابت هر گیفت روی <b>{fmt(int(raw))} تومان</b> تنظیم شد.\n"
        f"🎁 نمونه گیفت ۱۵ استارزی: خالص {fmt(raw15)} تومان ⬅️ نهایی <b>{fmt(g15)} تومان</b>",
        reply_markup=admin_kb())


@router.callback_query(F.data == "adm:star_base_usdt")
async def admin_star_base_usdt_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.star_base_usdt_edit)
    await call.message.answer(
        "⚙️ <b>تنظیم ضریب پایه دلاری (USDT) هر ۱ دونه استارز</b>\n\n"
        f"ضریب فعلی: <code>{get_setting('star_base_usdt') or '0.015'} USDT</code>\n"
        "💡 قیمت خالص هر ۱ استارز از ضرب این عدد در قیمت لحظه‌ای تتر نوبیتکس محاسبه می‌شود (نرخ استاندارد تلگرام/فرگمنت حدود <code>0.015</code> است).\n"
        "✍️ ضریب جدید را ارسال کنید (مثال: <code>0.015</code>):")


@router.message(Admin.star_base_usdt_edit, F.text)
async def admin_star_base_usdt_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip().replace(",", ".")
    try:
        val = float(raw)
        if val <= 0 or val > 10:
            raise ValueError
    except ValueError:
        await message.answer("❌ عدد اعشاری معتبر ارسال کنید (مثال: <code>0.015</code>):")
        return
    await state.clear()
    set_setting("star_base_usdt", str(val))
    final_star, raw_star, usdt_toman, _, _ = await get_effective_star_price(force=True)
    await message.answer(
        f"✅ ضریب پایه هر استارز روی <code>{val} USDT</code> تنظیم شد.\n"
        f"🏦 تتر نوبیتکس: {fmt(usdt_toman)} تومان\n"
        f"⭐️ قیمت خالص هر استارز: <b>{fmt(raw_star)} تومان</b>\n"
        f"💰 قیمت نهایی هر استارز: <b>{fmt(final_star)} تومان</b>",
        reply_markup=admin_kb())


# --- 5 Additional Practical Admin Features ----------------------------------

# 1) Bulk Deliver Waiting Orders (`adm:bulk_deliver`)
@router.callback_query(F.data == "adm:bulk_deliver")
async def admin_bulk_deliver_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    with closing(db()) as conn:
        all_cnt = conn.execute(
            "SELECT COUNT(*) c FROM orders WHERE status IN ('pending','paid') AND kind NOT IN ('ton_personal','ton_wallet')"
        ).fetchone()["c"]
        mem_cnt = conn.execute(
            "SELECT COUNT(*) c FROM orders WHERE status IN ('pending','paid') AND kind='member'"
        ).fetchone()["c"]
        star_cnt = conn.execute(
            "SELECT COUNT(*) c FROM orders WHERE status IN ('pending','paid') AND kind='stars'"
        ).fetchone()["c"]
        gift_cnt = conn.execute(
            "SELECT COUNT(*) c FROM orders WHERE status IN ('pending','paid') AND kind='gift'"
        ).fetchone()["c"]
        react_cnt = conn.execute(
            "SELECT COUNT(*) c FROM orders WHERE status IN ('pending','paid') AND kind='reaction'"
        ).fetchone()["c"]

    text = (
        "✅ <b>تحویل دسته‌جمعی سفارش‌های در انتظار انجام</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "با انتخاب هر دسته، تمام سفارش‌های منتظر آن بخش به صورت یکجا <b>«✅ انجام شد»</b> علامت‌گذاری می‌شوند و پیام تکمیل سفارش با تمامی جزئیات برای تک‌تک خریداران ارسال می‌گردد:\n\n"
        f"📦 کل سفارش‌های منتظر (غیر از تون): <b>{fmt(all_cnt)} سفارش</b>\n"
        f"👥 سفارش‌های ممبر فیک منتظر: <b>{fmt(mem_cnt)} سفارش</b>\n"
        f"⭐️ سفارش‌های استارز منتظر: <b>{fmt(star_cnt)} سفارش</b>\n"
        f"🎁 سفارش‌های گیفت منتظر: <b>{fmt(gift_cnt)} سفارش</b>\n"
        f"❤️ سفارش‌های ری‌اکشن منتظر: <b>{fmt(react_cnt)} سفارش</b>"
    )
    markup = ikb([
        [btn(f"✅ تکمیل همه سفارش‌های منتظر ({all_cnt})", "admbulkok:all", style=STYLE_SUCCESS)],
        [btn(f"👥 تکمیل همه ممبرهای فیک ({mem_cnt})", "admbulkok:member", style=STYLE_PRIMARY),
         btn(f"⭐️ تکمیل همه استارزها ({star_cnt})", "admbulkok:stars", style=STYLE_PRIMARY)],
        [btn(f"🎁 تکمیل همه گیفت‌ها ({gift_cnt})", "admbulkok:gift", style=STYLE_PRIMARY),
         btn(f"❤️ تکمیل همه ری‌اکشن‌ها ({react_cnt})", "admbulkok:reaction", style=STYLE_PRIMARY)],
        [btn("بــرگـشـت", "adm:home")],
    ])
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("admbulkok:"))
async def admin_bulk_deliver_exec(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    target = call.data.split(":", 1)[1]
    with closing(db()) as conn:
        if target == "all":
            rows = conn.execute(
                "SELECT tracking_code FROM orders WHERE status IN ('pending','paid') AND kind NOT IN ('ton_personal','ton_wallet')"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT tracking_code FROM orders WHERE status IN ('pending','paid') AND kind=?",
                (target,)).fetchall()
    if not rows:
        await call.answer("❌ هیچ سفارش منتظری در این بخش وجود ندارد.", show_alert=True)
        return
    await call.answer(f"⏳ در حال تکمیل و ارسال پیام برای {len(rows)} سفارش...")
    done_cnt = 0
    for r in rows:
        ok, _ = await complete_order_by_admin(call.bot, r["tracking_code"])
        if ok:
            done_cnt += 1
        await asyncio.sleep(0.05)
    await call.message.answer(
        f"✅ تعداد <b>{fmt(done_cnt)} سفارش</b> با موفقیت «انجام شد» علامت‌گذاری گردید و پیام تکمیل سفارش با تمامی جزئیات برای خریداران ارسال شد!",
        reply_markup=admin_kb())


# 2) VIP Buyers Leaderboard & VIP Reward (`adm:vip_buyers`)
@router.callback_query(F.data == "adm:vip_buyers")
async def admin_vip_buyers_list(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    with closing(db()) as conn:
        rows = conn.execute(
            """
            SELECT u.id, u.name, u.username, u.balance,
                   COUNT(o.id) AS ord_cnt,
                   COALESCE(SUM(o.total), 0) AS total_spent
            FROM users u
            JOIN orders o ON o.user_id = u.id
            WHERE o.status IN ('delivered', 'paid')
            GROUP BY u.id
            ORDER BY total_spent DESC
            LIMIT 15
            """
        ).fetchall()
    if not rows:
        await call.message.answer("👑 هنوز خریدی ثبت نشده است.", reply_markup=admin_kb())
        return
    lines = ["👑 <b>لیست ۱۵ خریدار برتر (VIP) دارک پنل:</b>\n"]
    for idx, r in enumerate(rows, start=1):
        uname = f"@{r['username']}" if r["username"] else "—"
        lines.append(
            f"{idx}. <code>{r['id']}</code> — <b>{r['name']}</b> ({uname})\n"
            f"   🛍 خریدها: <b>{r['ord_cnt']} سفارش</b> | 💰 جمع خرید: <b>{fmt(r['total_spent'])} تومان</b> | 👛 موجودی: {fmt(r['balance'])} ت"
        )
    markup = ikb([
        [btn("🎁 اهدای هدیه نقدی به ۱۰ خریدار برتر VIP", "adm:vip_reward", style=STYLE_SUCCESS)],
        [btn("بــرگـشـت", "adm:home")],
    ])
    await call.message.answer("\n".join(lines), reply_markup=markup)


@router.callback_query(F.data == "adm:vip_reward")
async def admin_vip_reward_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.vip_reward_amount)
    await call.message.answer(
        "🎁 <b>اهدای پاداش نقدی به ۱۰ خریدار برتر (VIP) ربات</b>\n\n"
        "✍️ مبلغ هدیه (به تومان) را ارسال کنید تا به کیف پول ۱۰ مشتری برتر اضافه شود و پیام تبریک VIP برایشان برود:")


@router.message(Admin.vip_reward_amount, F.text)
async def admin_vip_reward_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip().replace(",", "")
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("❌ مبلغ معتبر به عدد ارسال کنید:")
        return
    amount = int(raw)
    await state.clear()
    with closing(db()) as conn:
        rows = conn.execute(
            """
            SELECT u.id, COALESCE(SUM(o.total), 0) AS total_spent
            FROM users u
            JOIN orders o ON o.user_id = u.id
            WHERE o.status IN ('delivered', 'paid')
            GROUP BY u.id
            ORDER BY total_spent DESC
            LIMIT 10
            """
        ).fetchall()
    rewarded = 0
    for r in rows:
        add_balance(r["id"], amount, "balance")
        rewarded += 1
        try:
            await message.bot.send_message(
                r["id"],
                "👑 <b>پاداش ویژه مشتریان VIP دارک پنل!</b>\n\n"
                f"🎁 به پاس خریدها و همراهی شما، مبلغ <b>{fmt(amount)} تومان</b> هدیه ویژه مدیریت به کیف پول شما اضافه گردید!")
        except Exception:
            pass
    await message.answer(
        f"✅ مبلغ <b>{fmt(amount)} تومان</b> به کیف پول <b>{rewarded} خریدار برتر VIP</b> اضافه شد!",
        reply_markup=admin_kb())


# 3) View & Manage Orders of a Specific User (`adm:user_orders`)
@router.callback_query(F.data == "adm:user_orders")
async def admin_user_orders_prompt(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.user_orders_lookup)
    await call.message.answer(
        "🧾 <b>مشاهده و مدیریت سفارش‌های یک کاربر خاص</b>\n\n"
        "✍️ آیدی عددی یا یوزرنیم کاربر را ارسال کنید:")


@router.message(Admin.user_orders_lookup, F.text)
async def admin_user_orders_show(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    q = (message.text or "").strip().lstrip("@")
    await state.clear()
    with closing(db()) as conn:
        if q.isdigit():
            u = conn.execute("SELECT * FROM users WHERE id=?", (int(q),)).fetchone()
        else:
            u = conn.execute("SELECT * FROM users WHERE LOWER(username)=LOWER(?)", (q,)).fetchone()
        if not u:
            await message.answer("❌ کاربری با این مشخصات یافت نشد.", reply_markup=admin_kb())
            return
        orders = conn.execute(
            "SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 10",
            (u["id"],)).fetchall()
    if not orders:
        await message.answer(
            f"👤 کاربر <code>{u['id']}</code> ({u['name']}) هنوز هیچ سفارشی ثبت نکرده است.",
            reply_markup=admin_kb())
        return
    await message.answer(
        f"🧾 <b>۱۰ سفارش اخیر کاربر <code>{u['id']}</code> ({u['name']}):</b>")
    for r in orders:
        kb = ikb([
            [btn("✅ انجام شد (ارسال پیام تکمیل)", f"admok:{r['tracking_code']}", style=STYLE_SUCCESS)],
            [btn("❌ رد و بازگشت وجه", f"admno:{r['tracking_code']}", style=STYLE_DANGER)],
        ])
        await message.answer(
            f"🔎 کد: <code>{r['tracking_code']}</code>\n"
            f"📦 محصول: <b>{r['title']}</b>\n"
            f"🔢 مقدار: <b>{fmt(r['qty'])}</b> | 🎯 مقصد: <code>{r['recipient']}</code>\n"
            f"💵 مبلغ: <b>{fmt(r['total'])} تومان</b> | 📌 وضعیت: <b>{r['status']}</b>",
            reply_markup=kb)


# 4) Global Automatic Flash Sale Discount (`adm:flash_sale`)
@router.callback_query(F.data == "adm:flash_sale")
async def admin_flash_sale_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    curr = get_setting("flash_sale_percent") or "0"
    st_text = f"🟢 فعال ({curr}٪ تخفیف خودکار روی تمام فاکتورها)" if float(curr or 0) > 0 else "🔴 غیرفعال (۰٪)"
    text = (
        "⚡️ <b>جشنواره تخفیف خودکار همگانی (Flash Sale)</b>\n"
        "━━━━━━━━━━━━━━━\n"
        f"📌 وضعیت فعلی جشنواره: <b>{st_text}</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "💡 وقتی جشنواره فعال باشد، بدون نیاز به وارد کردن کد تخفیف، درصد تعیین‌شده به صورت خودکار روی فاکتور خرید تمام محصولات برای کاربران اعمال می‌شود!"
    )
    markup = ikb([
        [btn("⚡️ فعال‌سازی ۵٪ تخفیف همگانی", "admflash:5", style=STYLE_PRIMARY),
         btn("🔥 فعال‌سازی ۱۰٪ تخفیف همگانی", "admflash:10", style=STYLE_PRIMARY)],
        [btn("✍️ تعیین درصد دلخواه جشنواره", "admflash:custom", style=STYLE_SUCCESS)],
        [btn("🔴 خاموش کردن جشنواره تخفیف (۰٪)", "admflash:0", style=STYLE_DANGER)],
        [btn("بــرگـشـت", "adm:home")],
    ])
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("admflash:"))
async def admin_flash_sale_action(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    val = call.data.split(":", 1)[1]
    if val == "custom":
        await call.answer()
        await state.set_state(Admin.flash_sale_edit)
        await call.message.answer("✍️ درصد تخفیف خودکار جشنواره (بین 0 تا 80) را به عدد ارسال کنید:")
        return
    set_setting("flash_sale_percent", val)
    msg = "🔴 جشنواره تخفیف خودکار خاموش شد." if val == "0" else f"⚡️ جشنواره تخفیف خودکار {val}٪ روی کل ربات فعال شد!"
    await call.answer(msg, show_alert=True)
    await admin_flash_sale_menu(call, state)


@router.message(Admin.flash_sale_edit, F.text)
async def admin_flash_sale_save(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip().replace("%", "")
    if not raw.isdigit() or not (0 <= int(raw) <= 80):
        await message.answer("❌ لطفاً عددی بین 0 تا 80 ارسال کنید:")
        return
    await state.clear()
    set_setting("flash_sale_percent", raw)
    await message.answer(
        f"✅ درصد تخفیف خودکار جشنواره روی <b>{raw}٪</b> تنظیم شد.",
        reply_markup=admin_kb())


# 5) Admin Notification & Alert Toggles (`adm:notify_cfg`)
@router.callback_query(F.data == "adm:notify_cfg")
async def admin_notify_cfg_menu(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    n_user = get_setting("notify_new_user") == "1"
    n_phone = get_setting("notify_phone_verified") == "1"
    n_disc = get_setting("notify_discount_used") == "1"
    text = (
        "🔔 <b>تنظیمات اعلان‌ها و هشدارهای لحظه‌ای مدیریت</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "با کلیک روی هر گزینه می‌توانید ارسال اعلان آن رویداد به پی‌وی ادمین را روشن یا خاموش کنید:"
    )
    markup = ikb([
        [btn(f"👤 اعلان استارت کاربر جدید: {'🟢 روشن' if n_user else '🔴 خاموش'}",
             "admnotiftog:notify_new_user",
             style=STYLE_SUCCESS if n_user else STYLE_DANGER)],
        [btn(f"📱 اعلان تایید شماره موبایل: {'🟢 روشن' if n_phone else '🔴 خاموش'}",
             "admnotiftog:notify_phone_verified",
             style=STYLE_SUCCESS if n_phone else STYLE_DANGER)],
        [btn(f"🎟 اعلان استفاده از کد تخفیف: {'🟢 روشن' if n_disc else '🔴 خاموش'}",
             "admnotiftog:notify_discount_used",
             style=STYLE_SUCCESS if n_disc else STYLE_DANGER)],
        [btn("بــرگـشـت", "adm:home")],
    ])
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest:
        await call.message.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("admnotiftog:"))
async def admin_notify_cfg_toggle(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    key = call.data.split(":", 1)[1]
    new_val = "0" if get_setting(key) == "1" else "1"
    set_setting(key, new_val)
    await call.answer("✅ وضعیت اعلان تغییر کرد.")
    await admin_notify_cfg_menu(call, state)


SETTING_LABELS = [
    ("price_per_star", "⭐️ قیمت هر استارز (تومان)"),
    ("mem_plan_1", "👥 ممبر فیک ۳ روزه (هر ۱۰۰۰ عدد)"),
    ("mem_plan_2", "👥 ممبر فیک ۷ روزه (هر ۱۰۰۰ عدد)"),
    ("mem_plan_3", "👥 ممبر فیک ۱۴ روزه (هر ۱۰۰۰ عدد)"),
    ("mem_plan_4", "👥 ممبر فیک ۱ ماهه (هر ۱۰۰۰ عدد)"),
    ("mem_plan_5", "👥 ممبر فیک ایرانی ۲ ماهه (هر ۱۰۰۰ عدد)"),
    ("mem_plan_6", "👥 ممبر فیک ۳ ماهه (هر ۱۰۰۰ عدد)"),
    ("mem_plan_7", "👥 ممبر فیک ۶ ماهه (هر ۱۰۰۰ عدد)"),
    ("ton_profit_percent", "📊 درصد سود روی قیمت تون نوبیتکس"),
    ("ton_profit_toman", "💵 سود ثابت (تومان) روی هر ۱ تون"),
    ("ton_wallet_activation", "💎 فعال‌سازی کیف پول تون (ثابت)"),
    ("welcome_gift", "🎁 هدیه ورود کاربران جدید (تومان)"),
    ("support_id", "🎧 آیدی پشتیبانی غیرمستقیم"),
    ("support_id_2", "🎧 آیدی پشتیبانی مستقیم"),
    ("support_group", "👥 آیدی گروه پشتیبانی"),
    ("report_channel", "📢 آیدی کانال گزارش خرید"),
    ("required_channels", "📢 کانال‌های عضویت اجباری (با کاما)"),
    ("gate_enabled", "🔒 عضویت اجباری (1=فعال، 0=غیرفعال)"),
]


@router.callback_query(F.data == "adm:settings")
async def admin_settings(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    rows = [[btn(f"{label}: {get_setting(key)}", f"admset:{key}",
                 style=STYLE_PRIMARY)] for key, label in SETTING_LABELS]
    rows.append([btn("بــرگـشـت", "adm:home")])
    await call.message.answer("⚙️ تنظیمات — برای ویرایش روی هر مورد بزنید:",
                              reply_markup=ikb(rows))


@router.callback_query(F.data.startswith("admset:"))
async def admin_setting_pick(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    key = call.data.split(":", 1)[1]
    label = dict(SETTING_LABELS).get(key, key)
    await call.answer()
    await state.set_state(Admin.setting_value)
    await state.update_data(setting_key=key)
    await call.message.answer(
        f"⚙️ ویرایش «{label}»\nمقدار فعلی: <code>{get_setting(key)}</code>\n"
        "✍️ مقدار جدید را ارسال کنید:")


@router.message(Admin.setting_value, F.text)
async def admin_setting_value(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    data = await state.get_data()
    await state.clear()
    set_setting(data["setting_key"], (message.text or "").strip())
    await message.answer(
        f"✅ تنظیم «{data['setting_key']}» به‌روزرسانی شد: "
        f"<code>{(message.text or '').strip()}</code>",
        reply_markup=admin_kb())


@router.callback_query(F.data == "adm:codes")
async def admin_codes(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    with closing(db()) as conn:
        rows = conn.execute(
            "SELECT * FROM discount_codes ORDER BY code").fetchall()
    await call.answer()
    lines = ["🎟 کدهای تخفیف:\n"]
    kb_rows = []
    for r in rows:
        lines.append(
            f"🔹 <code>{r['code']}</code> — {r['percent']}٪ "
            f"({'فعال' if r['active'] else 'غیرفعال'})")
        kb_rows.append([btn(f"🗑 حذف {r['code']}", f"admdel:{r['code']}",
                            style=STYLE_DANGER)])
    kb_rows.append([btn("➕ افزودن کد", "adm:addcode", style=STYLE_SUCCESS)])
    kb_rows.append([btn("بــرگـشـت", "adm:home")])
    await call.message.answer("\n".join(lines), reply_markup=ikb(kb_rows))


@router.callback_query(F.data.startswith("admdel:"))
async def admin_code_delete(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    code = call.data.split(":", 1)[1]
    with closing(db()) as conn:
        conn.execute("DELETE FROM discount_codes WHERE code=?", (code,))
        conn.commit()
    await call.answer(f"🗑 کد «{code}» حذف شد.")


@router.callback_query(F.data == "adm:addcode")
async def admin_code_add(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.discount_add)
    await call.message.answer(
        "🎟 افزودن کد تخفیف\n✍️ به صورت «کد:درصد» ارسال کنید.\n📌 مثال: Sale20:20")


@router.message(Admin.discount_add, F.text)
async def admin_code_add_input(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    raw = (message.text or "").strip()
    if ":" not in raw:
        await message.answer("❌ فرمت اشتباه است. مثال: Sale20:20")
        return
    code, _, pct = raw.partition(":")
    if not pct.strip().isdigit():
        await message.answer("❌ درصد باید عدد باشد. مثال: Sale20:20")
        return
    await state.clear()
    with closing(db()) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO discount_codes(code,percent,active,owner_id)"
            " VALUES(?,?,1,0)", (code.strip(), int(pct)))
        conn.commit()
    await message.answer(f"✅ کد «{code.strip()}» با {pct.strip()}٪ تخفیف ثبت شد.",
                         reply_markup=admin_kb())


@router.callback_query(F.data == "adm:users")
async def admin_users(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    with closing(db()) as conn:
        rows = conn.execute(
            "SELECT * FROM users ORDER BY id DESC LIMIT 15").fetchall()
    await call.answer()
    lines = ["👥 آخرین کاربران:\n"]
    for r in rows:
        uname = f"@{r['username']}" if r["username"] else "—"
        lines.append(
            f"🔹 <code>{r['id']}</code> {r['name']} ({uname})\n"
            f"    👛 {fmt(r['balance'])} | 🎁 {fmt(r['discount_balance'])}"
            f" | 👥 {r['ref_count']} زیرمجموعه")
    await call.message.answer("\n".join(lines), reply_markup=admin_kb())


@router.callback_query(F.data == "adm:adjust")
async def admin_adjust_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.user_adjust_id)
    await call.message.answer(
        "💰 تنظیم موجودی\n✍️ آیدی عددی کاربر را ارسال کنید:")


@router.message(Admin.user_adjust_id, F.text)
async def admin_adjust_id(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    text = (message.text or "").strip()
    if not text.lstrip("-").isdigit() or get_user(int(text)) is None:
        await message.answer("❌ کاربر یافت نشد؛ آیدی عددی معتبر ارسال کنید.")
        return
    await state.update_data(adjust_uid=int(text))
    await state.set_state(Admin.user_adjust_amount)
    await message.answer(
        "✍️ مبلغ را ارسال کنید (مثبت = افزایش، منفی = کاهش).\n📌 مثال: 50000 یا -20000")


@router.message(Admin.user_adjust_amount, F.text)
async def admin_adjust_amount(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    text = (message.text or "").strip().replace(",", "")
    if not text.lstrip("-").isdigit():
        await message.answer("❌ مبلغ معتبر نیست.")
        return
    data = await state.get_data()
    await state.clear()
    add_balance(data["adjust_uid"], int(text), "balance")
    user = get_user(data["adjust_uid"])
    await message.answer(
        f"✅ موجودی کاربر {data['adjust_uid']} به‌روزرسانی شد.\n"
        f"👛 موجودی جدید: {fmt(user['balance'])} تومان",
        reply_markup=admin_kb())


@router.callback_query(F.data == "adm:broadcast")
async def admin_broadcast_start(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    await call.answer()
    await state.set_state(Admin.broadcast_text)
    await call.message.answer("📣 متن پیام همگانی را ارسال کنید:")


@router.message(Admin.broadcast_text, F.text)
async def admin_broadcast_text(message: Message, state: FSMContext):
    if not is_admin(message.from_user.id):
        return
    await state.update_data(broadcast=message.text)
    await state.set_state(Admin.broadcast_confirm)
    await message.answer(
        "📣 پیش‌نمایش پیام همگانی:\n\n" + message.text,
        reply_markup=ikb([[
            btn("✅ ارسال به همه", "adm:send", style=STYLE_SUCCESS),
            btn("❌ لغو", "adm:home", style=STYLE_DANGER)]]))


@router.callback_query(F.data == "adm:send")
async def admin_broadcast_send(call: CallbackQuery, state: FSMContext):
    if not is_admin(call.from_user.id):
        return
    data = await state.get_data()
    text = data.get("broadcast", "")
    await state.clear()
    with closing(db()) as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM users").fetchall()]
    ok = fail = 0
    for uid in ids:
        try:
            await call.bot.send_message(uid, text)
            ok += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await call.answer()
    await call.message.answer(
        f"📣 ارسال همگانی تمام شد.\n✅ موفق: {ok}\n❌ ناموفق: {fail}",
        reply_markup=admin_kb())


# ---------------------------------------------------------------------------
# Fallback: unknown text while idle
# ---------------------------------------------------------------------------

@router.message(StateFilter(None), F.text)
async def fallback_text(message: Message, state: FSMContext):
    if not await require_member(message, state):
        return
    ensure_user(message.from_user.id, message.from_user.full_name,
                message.from_user.username)
    await message.answer(
        "🤔 این گزینه را پیدا نکردم!\nاز منوی زیر یکی را انتخاب کنید 👇",
        reply_markup=main_reply_kb(message.from_user.id))


# ---------------------------------------------------------------------------
# Render Keep-Alive Web Server + 5-Minute Anti-Sleep Signal
# ---------------------------------------------------------------------------

async def _start_render_web_and_pinger() -> None:
    from aiohttp import web, ClientSession, ClientTimeout

    async def _health_handler(request: web.Request) -> web.Response:
        return web.json_response({
            "status": "ok",
            "bot": BOT_USERNAME or "dark_panel",
            "timestamp": int(time.time()),
        })

    app = web.Application()
    app.router.add_get("/", _health_handler)
    app.router.add_get("/health", _health_handler)

    port = int(os.environ.get("PORT", "10000"))
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    log.info("Render HTTP keep-alive server listening on 0.0.0.0:%s", port)

    async def _ping_loop() -> None:
        await asyncio.sleep(15)
        timeout = ClientTimeout(total=20)
        async with ClientSession(timeout=timeout) as session:
            while True:
                base_url = (
                    os.environ.get("RENDER_EXTERNAL_URL", "").strip()
                    or f"http://127.0.0.1:{port}"
                )
                target = f"{base_url.rstrip('/')}/health?t={int(time.time())}"
                try:
                    async with session.get(
                        target,
                        headers={
                            "User-Agent": "Render-KeepAlive-5Min/1.0",
                            "Cache-Control": "no-cache",
                        },
                    ) as resp:
                        log.info("Render 5-min keep-alive signal -> %s (%s)", target, resp.status)
                except Exception as exc:
                    log.warning("Render keep-alive ping warning: %s", exc)
                await asyncio.sleep(300)

    asyncio.create_task(_ping_loop())


# ---------------------------------------------------------------------------
# main()
# ---------------------------------------------------------------------------

async def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN is not set — copy .env.example to .env "
                         "and put your bot token there.")
    init_db()
    await _start_render_web_and_pinger()
    from aiogram.client.default import DefaultBotProperties
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    global BOT_USERNAME
    me = await bot.get_me()
    BOT_USERNAME = me.username or "DarkPanel_Bot"
    dp = Dispatcher()
    dp.include_router(router)
    log.info("Starting Dark Panel bot as @%s (admins: %s)", BOT_USERNAME, ADMIN_IDS)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
