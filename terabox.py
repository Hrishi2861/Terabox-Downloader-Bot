import warnings

# pyrotgfork ships docstrings containing invalid escape sequences. Python 3.12
# warns about them while compiling the package, which floods the bot log on a
# fresh container; silence only that specific packaging warning.
warnings.filterwarnings(
    "ignore", category=SyntaxWarning, message=r".*invalid escape sequence.*"
)

from aria2p import API as Aria2API, Client as Aria2Client
import asyncio
from dotenv import load_dotenv
from datetime import datetime, timezone, timedelta
import os
import logging
import math
from pyrogram import Client, filters, idle, StopPropagation, StopTransmission
from pyrogram.types import (
    Message, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto,
    LinkPreviewOptions, WebAppInfo,
)
from pyrogram.enums import ChatMemberStatus, ChatType, ParseMode, ButtonStyle
from pyrogram.errors import (
    FloodWait, InputUserDeactivated, MessageNotModified, PeerIdInvalid,
    UserIsBlocked,
)
from pymongo import MongoClient, ReturnDocument, UpdateOne
from pymongo.errors import DuplicateKeyError
from pyrogram.enums import MessagesFilter
import time
import urllib.parse
from urllib.parse import urlparse
import json
import io
import random
import requests
import re
import secrets
import glob
import hashlib
import hmac
import shutil
import subprocess
import zipfile
from collections import deque
from html import escape
from flask import (
    Flask, jsonify, make_response, redirect, render_template, request,
    send_from_directory, session, url_for,
)
from threading import Thread
from translations import TRANSLATIONS, LANGUAGES, LANGUAGE_CODES
from upload_pool import install_upload_pool

load_dotenv('config.env', override=True)
logging.basicConfig(
    level=logging.INFO,  
    format="[%(asctime)s - %(name)s - %(levelname)s] %(message)s - %(filename)s:%(lineno)d"
)

logger = logging.getLogger(__name__)

logging.getLogger("pyrogram.session").setLevel(logging.ERROR)
logging.getLogger("pyrogram.connection").setLevel(logging.ERROR)
logging.getLogger("pyrogram.dispatcher").setLevel(logging.ERROR)

# PyroFork hardcodes a 3-session upload pool; replace it with the configurable one.
install_upload_pool()

aria2 = Aria2API(
    Aria2Client(
        host="http://localhost",
        port=6800,
        secret=""
    )
)
# Options that aria2 accepts at runtime via changeGlobalOption. Download-level
# options such as split/max-connection-per-server are NOT global and would make
# aria2 reject the whole request, so they are passed per download instead.
GLOBAL_ARIA2_OPTIONS = {
    "max-concurrent-downloads": "8",
}

# Applied to every download queued through add_aria2_download().
DOWNLOAD_ARIA2_OPTIONS = {
    "max-tries": "50",
    "retry-wait": "3",
    "continue": "true",
    "allow-overwrite": "true",
    "min-split-size": "4M",
    "split": "8",
    "max-connection-per-server": "8",
    "connect-timeout": "30",
    "timeout": "120",
}

try:
    aria2.set_global_options(GLOBAL_ARIA2_OPTIONS)
except Exception as e:
    logging.warning(f"Could not set aria2 global options: {e}")

API_ID = os.environ.get('TELEGRAM_API', '')
if len(API_ID) == 0:
    logging.error("TELEGRAM_API variable is missing! Exiting now")
    exit(1)

API_HASH = os.environ.get('TELEGRAM_HASH', '')
if len(API_HASH) == 0:
    logging.error("TELEGRAM_HASH variable is missing! Exiting now")
    exit(1)
    
BOT_TOKEN = os.environ.get('BOT_TOKEN', '')
if len(BOT_TOKEN) == 0:
    logging.error("BOT_TOKEN variable is missing! Exiting now")
    exit(1)

DUMP_CHAT_ID = os.environ.get('DUMP_CHAT_ID', '')
if len(DUMP_CHAT_ID) == 0:
    logging.error("DUMP_CHAT_ID variable is missing! Exiting now")
    exit(1)
else:
    DUMP_CHAT_ID = int(DUMP_CHAT_ID)

FSUB_ID = os.environ.get('FSUB_ID', '')
if len(FSUB_ID) == 0:
    logging.error("FSUB_ID variable is missing! Exiting now")
    exit(1)
else:
    FSUB_ID = int(FSUB_ID)

USER_SESSION_STRING = os.environ.get('USER_SESSION_STRING', '')
if len(USER_SESSION_STRING) == 0:
    logging.info("USER_SESSION_STRING variable is missing! Bot will split Files in 2Gb...")
    USER_SESSION_STRING = None

OWNER_ID = os.environ.get('OWNER_ID', '0')
if len(OWNER_ID) == 0:
    OWNER_ID = '0'
else:
    OWNER_ID = int(OWNER_ID)

MONGO_URI = os.environ.get('MONGO_URI', '')
INDEX_CHAT_ID = os.environ.get('INDEX_CHAT_ID', '')

PREMIUM_INFO_RAW = os.environ.get('PREMIUM_INFO_ID', '').strip()
try:
    PREMIUM_INFO_ID = int(PREMIUM_INFO_RAW) if PREMIUM_INFO_RAW else None
except ValueError:
    PREMIUM_INFO_ID = None
    logging.error("PREMIUM_INFO_ID must be a numeric chat id such as -1001234567890; premium logs disabled")
if PREMIUM_INFO_ID is None and PREMIUM_INFO_RAW == '':
    logging.warning("PREMIUM_INFO_ID is not set; premium audit logging and log-chat commands are disabled")

# Every handled Terabox link is logged here after delivery. Accepts a numeric
# chat id (-100...) or a public @channel username. Leave empty to disable.
LINK_LOG_RAW = os.environ.get('LINK_LOG_ID', '').strip()
if LINK_LOG_RAW:
    try:
        LINK_LOG_ID = int(LINK_LOG_RAW)
    except ValueError:
        LINK_LOG_ID = LINK_LOG_RAW
else:
    LINK_LOG_ID = None
if LINK_LOG_ID is None:
    logging.warning("LINK_LOG_ID is not set; link logging is disabled")

DOWNLOAD_API = os.environ.get('DOWNLOAD_API', '')
if len(DOWNLOAD_API) == 0:
    logging.error("DOWNLOAD_API variable is missing! Exiting now")
    exit(1)
DOWNLOAD_API = DOWNLOAD_API.rstrip('/')

if MONGO_URI and INDEX_CHAT_ID:
    INDEX_CHAT_ID = int(INDEX_CHAT_ID)
    mongo_client = MongoClient(MONGO_URI)
    db = mongo_client.get_database("terabox_bot")
    videos_col = db["videos"]
    videos_col.create_index("message_id", unique=True)
    premium_col = db["premium"]
    premium_col.create_index("user_id", unique=True)
    usage_col = db["usage_daily"]
    usage_col.create_index([("user_id", 1), ("date", 1)])
    users_col = db["users"]
    users_col.create_index("user_id", unique=True)
    settings_col = db["settings"]
    deliveries_col = db["deliveries"]
    deliveries_col.create_index([("user_id", 1), ("active", 1)])
    deliveries_col.create_index([("state", 1), ("delete_at", 1)])
    deliveries_col.create_index("created_at", expireAfterSeconds=30 * 86400)
    broadcasts_col = db["broadcasts"]
    broadcasts_col.create_index("created_at")
    logger.info("MongoDB connected")
else:
    mongo_client = None
    db = None
    videos_col = None
    premium_col = None
    usage_col = None
    users_col = None
    settings_col = None
    deliveries_col = None
    broadcasts_col = None
    INDEX_CHAT_ID = None

app = Client("jetbot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)

user = None
SPLIT_SIZE = 2093796556
if USER_SESSION_STRING:
    user = Client("jetu", api_id=API_ID, api_hash=API_HASH, session_string=USER_SESSION_STRING)
    SPLIT_SIZE = 4241280205

USER_SESSION_INDEXING = os.environ.get('USER_SESSION_INDEXING', '')
if len(USER_SESSION_INDEXING) == 0:
    USER_SESSION_INDEXING = None

user_index = None

FREE_DAILY_TERABOX = 10
FREE_DAILY_RANDOM = 10
FREE_DAILY_SEARCH = 10
FREE_DAILY_FOLDERS = 1
FREE_FOLDER_MAX_FILES = 20
SUBSCRIPTION_DAYS = 30

# Telegram can temporarily rate-limit rapid folder uploads. Keep media sends
# sequential across jobs and retry the same operation for the full duration
# requested by Telegram instead of counting that file as failed. No artificial
# gap is inserted between sends (TELEGRAM_MEDIA_DELAY defaults to 0).
TELEGRAM_MEDIA_DELAY = float(os.environ.get("TELEGRAM_MEDIA_DELAY", "0"))
telegram_media_lock = asyncio.Lock()
telegram_last_media_send = 0.0


async def telegram_call_with_flood_retry(operation, description, paced=False):
    """Run a Telegram API operation, honoring every FloodWait before retrying."""
    global telegram_last_media_send

    async def run():
        global telegram_last_media_send
        if paced:
            elapsed = time.monotonic() - telegram_last_media_send
            delay = TELEGRAM_MEDIA_DELAY - elapsed
            if delay > 0:
                await asyncio.sleep(delay)

        while True:
            try:
                result = await operation()
                if paced:
                    telegram_last_media_send = time.monotonic()
                return result
            except FloodWait as e:
                wait_seconds = max(1, int(e.value)) + 1
                logger.warning(
                    f"Telegram FloodWait while {description}; "
                    f"waiting {wait_seconds}s before retrying the same operation"
                )
                await asyncio.sleep(wait_seconds)

    if paced:
        async with telegram_media_lock:
            return await run()
    return await run()


async def copy_cached_media(client, chat_id, source, has_spoiler=True,
                            caption=None, caption_entities=None,
                            description="copying media"):
    """Copy a cached message while adding a spoiler where Telegram supports it.

    PyroTGFork's ``Message.copy`` no longer accepts ``has_spoiler``, so send the
    cached file id through the matching media method instead.  This keeps
    videos as videos and photos as photos, unlike ``send_cached_media`` which
    would turn every non-photo into a document.
    """
    if caption is None:
        caption = source.caption or ""
        caption_entities = source.caption_entities

    if source.video:
        return await telegram_call_with_flood_retry(
            lambda: client.send_video(
                chat_id, source.video.file_id,
                caption=caption, caption_entities=caption_entities,
                has_spoiler=has_spoiler,
            ),
            description, paced=True,
        )
    if source.photo:
        return await telegram_call_with_flood_retry(
            lambda: client.send_photo(
                chat_id, source.photo.sizes[-1].file_id,
                caption=caption, caption_entities=caption_entities,
                has_spoiler=has_spoiler,
            ),
            description, paced=True,
        )
    if source.animation:
        return await telegram_call_with_flood_retry(
            lambda: client.send_animation(
                chat_id, source.animation.file_id,
                caption=caption, caption_entities=caption_entities,
                has_spoiler=has_spoiler,
            ),
            description, paced=True,
        )
    if source.document:
        return await telegram_call_with_flood_retry(
            lambda: client.send_cached_media(
                chat_id, source.document.file_id,
                caption=caption, caption_entities=caption_entities,
                has_spoiler=has_spoiler,
            ),
            description, paced=True,
        )
    if source.audio:
        return await telegram_call_with_flood_retry(
            lambda: client.send_audio(
                chat_id, source.audio.file_id,
                caption=caption, caption_entities=caption_entities,
            ),
            description, paced=True,
        )
    if source.voice:
        return await telegram_call_with_flood_retry(
            lambda: client.send_voice(
                chat_id, source.voice.file_id,
                caption=caption, caption_entities=caption_entities,
            ),
            description, paced=True,
        )
    if source.video_note:
        return await telegram_call_with_flood_retry(
            lambda: client.send_video_note(
                chat_id, source.video_note.file_id,
            ),
            description, paced=True,
        )
    return await telegram_call_with_flood_retry(
        lambda: source.copy(chat_id),
        description, paced=True,
    )


search_sessions = {}
SEARCH_PAGE_SIZE = 5
SEARCH_SESSION_TTL = 60

# Folder links first open a small menu so the user can download everything or
# pick individual files. Sessions are in memory and expire on their own.
folder_sessions = {}
FOLDER_PAGE_SIZE = 10
FOLDER_SESSION_TTL = 900

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DUMP_DONATION_IMAGE = os.path.join(BASE_DIR, "Pay-QR", "Donation.jpg")
DUMP_QR_FILES = {
    "binance": os.path.join(BASE_DIR, "Pay-QR", "Binance.jpg"),
    "upi": os.path.join(BASE_DIR, "Pay-QR", "upi.jpg")
}

DUMP_OFFER_CAPTION = (
    "💾 Permanent Dump Access — ₹250 / 2.75 USDT\n\n"
    "One payment unlocks:\n"
    "• Permanent access to the whole dump channel\n"
    "• Unlimited TeraBox downloads\n"
    "• Folder downloads\n"
    "• Unlimited /random and /search\n\n"
    "Choose your payment method below. After paying, send the payment "
    "screenshot to @rtx5069 for verification."
)

DUMP_METHOD_LABELS = {
    "binance": "Binance • 2.75 USDT",
    "upi": "UPI • ₹250"
}

MONTHLY_CAPTION = (
    "⭐ Jet Premium — 1 Month\n\n"
    "₹59 via UPI only\n\n"
    "For 30 days you get:\n"
    "• Unlimited TeraBox downloads\n"
    "• Folder downloads\n"
    "• Unlimited /random and /search\n\n"
    "This plan does not include the dump channel.\n"
    "After paying, send the payment screenshot to @rtx5069 for verification."
)

PLANS_CAPTION = (
    "⭐ Jet Premium Plans\n\n"
    "Free tier:\n"
    "• 10 TeraBox files per day\n"
    "• 10 /random uses per day\n"
    "• 10 /search uses per day\n"
    "• Folder downloads locked\n\n"
    "Unlock everything with either plan:\n\n"
    "💾 Permanent Dump Access — ₹250 / 2.75 USDT\n"
    "• Permanent dump channel access\n"
    "• Unlimited downloads, folders, /random and /search\n\n"
    "⭐ 1 Month Subscription — ₹59 UPI only\n"
    "• 30 days of unlimited downloads, folders, /random and /search\n"
    "• Does not include the dump channel\n\n"
    "Pick a plan below. After paying, send the screenshot to @rtx5069."
)


def build_upgrade_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            "💾 Permanent — ₹250 / 2.75 USDT",
            callback_data="plans:dump",
            style=ButtonStyle.PRIMARY
        )],
        [InlineKeyboardButton(
            "⭐ 1 Month — ₹59 UPI",
            callback_data="plans:sub",
            style=ButtonStyle.PRIMARY
        )]
    ])


def build_plan_back_keyboard():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "← Back to plans",
            callback_data="plans:menu",
            style=ButtonStyle.DANGER
        )
    ]])


def build_dump_offer_media():
    return InputMediaPhoto(
        media=DUMP_DONATION_IMAGE,
        caption=DUMP_OFFER_CAPTION,
        parse_mode=None
    )

def build_dump_payment_keyboard(user_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            DUMP_METHOD_LABELS["binance"],
            callback_data=f"dump:binance:{user_id}",
            style=ButtonStyle.PRIMARY
        ),
        InlineKeyboardButton(
            DUMP_METHOD_LABELS["upi"],
            callback_data=f"dump:upi:{user_id}",
            style=ButtonStyle.PRIMARY
        )
    ]])

def build_dump_qr_keyboard(payment_method, user_id):
    other_method = "upi" if payment_method == "binance" else "binance"
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "← Back",
            callback_data=f"dump:back:{user_id}",
            style=ButtonStyle.DANGER
        ),
        InlineKeyboardButton(
            DUMP_METHOD_LABELS[other_method],
            callback_data=f"dump:{other_method}:{user_id}",
            style=ButtonStyle.PRIMARY
        )
    ]])

VALID_DOMAINS = [
    # Keep in sync with BASE_DOMAINS in Terabox-API/terabox.py.
    '1024-terabox.com', '1024box.com', '1024tera.co', '1024tera.com',
    '1024terabox.com', '4funbox.co', '4funbox.com', '4funbox.in',
    'bestclouddrive.com', 'dubox.com', 'fancybox.in', 'freeterabox.com',
    'gibibox.com', 'goaibox.com', 'mirrorbox.com', 'mirrobox.com',
    'momerybox.com', 'nephobox.com', 'pebibox.com', 'terabox.app',
    'terabox.click', 'terabox.club', 'terabox.com', 'terabox.fun',
    'terabox.link', 'teraboxapp.com', 'teraboxcdn.app', 'teraboxcdn.com',
    'teraboxfree.com', 'teraboxlink.com', 'teraboxlite.com',
    'teraboxshare.com', 'teraboxsharefile.com', 'teraboxurl.com',
    'terafileshare.com', 'tera1024box.com', 'terasharefile.com',
    'terasharelink.com', 'terashareus.com', 'tibibox.com',
    'tttturbonet.com',
]
last_update_time = 0

async def is_user_member(client, user_id):
    try:
        member = await client.get_chat_member(FSUB_ID, user_id)
        if member.status in [ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER]:
            return True
        else:
            return False
    except Exception as e:
        logging.error(f"Error checking membership status for user {user_id}: {e}")
        return False
    
def is_valid_url(url):
    parsed_url = urlparse(url)
    if parsed_url.scheme not in ('http', 'https'):
        return False
    host = (parsed_url.hostname or '').lower().rstrip('.')
    return any(host == domain or host.endswith('.' + domain) for domain in VALID_DOMAINS)

def format_size(size):
    if size < 1024:
        return f"{size} B"
    elif size < 1024 * 1024:
        return f"{size / 1024:.2f} KB"
    elif size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.2f} MB"
    else:
        return f"{size / (1024 * 1024 * 1024):.2f} GB"

def parse_size(size_str):
    try:
        size_str = size_str.strip()
        if size_str.endswith('TB'):
            return float(size_str[:-2]) * 1024 * 1024 * 1024 * 1024
        elif size_str.endswith('GB'):
            return float(size_str[:-2]) * 1024 * 1024 * 1024
        elif size_str.endswith('MB'):
            return float(size_str[:-2]) * 1024 * 1024
        elif size_str.endswith('KB'):
            return float(size_str[:-2]) * 1024
        elif size_str.endswith('B'):
            return float(size_str[:-1])
        return float(size_str)
    except:
        return 0

def utcnow():
    return datetime.now(timezone.utc)


def to_utc(value):
    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def ist_today():
    return datetime.now(IST).strftime("%Y-%m-%d")


def format_ist(value):
    dt = to_utc(value)
    if dt is None:
        return "N/A"
    return dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


def time_until_reset():
    now = datetime.now(IST)
    tomorrow = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    total_minutes = max(0, int((tomorrow - now).total_seconds() // 60))
    hours, minutes = divmod(total_minutes, 60)
    return f"{hours}h {minutes}m"


def format_remaining(expires_at):
    expiry = to_utc(expires_at)
    if expiry is None:
        return "Never"
    delta = expiry - utcnow()
    total_minutes = int(delta.total_seconds() // 60)
    if total_minutes <= 0:
        return "Expired"
    days, rem_minutes = divmod(total_minutes, 1440)
    hours, minutes = divmod(rem_minutes, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def get_premium_record(user_id):
    if premium_col is None:
        return None
    try:
        return premium_col.find_one({"user_id": user_id})
    except Exception as e:
        logger.warning(f"Could not load premium record for {user_id}: {e}")
        return None


def record_is_permanent(record):
    if not record:
        return False
    return record.get("plan") == "dump_permanent" or record.get("expires_at") is None


def premium_state(user_id):
    record = get_premium_record(user_id)
    if not record:
        return {
            "record": None, "active": False, "permanent": False,
            "plan": "free", "expires_at": None,
        }
    permanent = record_is_permanent(record)
    expires_at = to_utc(record.get("expires_at"))
    active = permanent or (expires_at is not None and expires_at > utcnow())
    return {
        "record": record,
        "active": active,
        "permanent": permanent,
        "plan": "dump_permanent" if permanent else (record.get("plan") or "bot_monthly"),
        "expires_at": expires_at,
    }


def is_premium(user_id):
    return premium_state(user_id)["active"]


def get_user_usage(user_id, day=None):
    day = day or ist_today()
    result = {"terabox": 0, "random": 0, "search": 0, "folder": 0}
    if usage_col is None:
        return result
    try:
        doc = usage_col.find_one({"_id": f"{user_id}:{day}"})
        if doc:
            for kind in result:
                result[kind] = int(doc.get(kind, 0))
    except Exception as e:
        logger.warning(f"Could not load usage for {user_id}: {e}")
    return result


def reserve_daily_usage(user_id, kind, limit):
    """Atomically reserve one daily use.

    Returns ``(ok, ist_date, used_after)``. ``used_after`` is the exact counter
    value produced by *this* reservation, so callers can show the correct
    "uses left" number even when several links are processed at the same time.
    """
    day = ist_today()
    if usage_col is None:
        return None, day, None
    key = f"{user_id}:{day}"
    try:
        try:
            usage_col.update_one(
                {"_id": key},
                {"$setOnInsert": {
                    "user_id": user_id,
                    "date": day,
                    "terabox": 0,
                    "random": 0,
                    "search": 0,
                    "folder": 0,
                }},
                upsert=True,
            )
        except DuplicateKeyError:
            pass
        # Today's document may have been created before the folder counter
        # existed. Initialise it so the atomic $lt reservation can match.
        usage_col.update_one(
            {"_id": key, kind: {"$exists": False}},
            {"$set": {kind: 0}},
        )
        doc = usage_col.find_one_and_update(
            {"_id": key, kind: {"$lt": limit}},
            {"$inc": {kind: 1}},
            projection={kind: 1},
            return_document=ReturnDocument.AFTER,
        )
        if doc is None:
            return False, day, None
        used = int(doc.get(kind, 0))
        logger.info(f"Daily {kind} reserved for {user_id}: {used}/{limit}")
        return True, day, used
    except Exception as e:
        logger.error(f"Could not reserve {kind} usage for {user_id}: {e}")
        return None, day, None


def refund_daily_usage(user_id, kind, day):
    if usage_col is None or not day:
        return
    try:
        usage_col.update_one(
            {"_id": f"{user_id}:{day}", kind: {"$gt": 0}},
            {"$inc": {kind: -1}},
        )
    except Exception as e:
        logger.warning(f"Could not refund {kind} usage for {user_id}: {e}")


def remaining_daily_usage(user_id):
    used = get_user_usage(user_id)
    return {
        "terabox": max(0, FREE_DAILY_TERABOX - used["terabox"]),
        "random": max(0, FREE_DAILY_RANDOM - used["random"]),
        "search": max(0, FREE_DAILY_SEARCH - used["search"]),
        "folder": max(0, FREE_DAILY_FOLDERS - used["folder"]),
        "used": used,
    }


def daily_limit_text(user_id, kind):
    key = {
        "terabox": "limit_terabox",
        "random": "limit_random",
        "search": "limit_search",
        "folder": "limit_folder",
    }[kind]
    limit = {
        "terabox": FREE_DAILY_TERABOX,
        "random": FREE_DAILY_RANDOM,
        "search": FREE_DAILY_SEARCH,
        "folder": FREE_DAILY_FOLDERS,
    }[kind]
    return t(
        user_id, key, limit=limit, reset=time_until_reset(),
        max=FREE_FOLDER_MAX_FILES,
    )


def days_remaining(expires_at):
    expiry = to_utc(expires_at)
    if expiry is None:
        return 0
    seconds = (expiry - utcnow()).total_seconds()
    if seconds <= 0:
        return 0
    return max(1, math.ceil(seconds / 86400))


def plan_summary(user_id):
    if user_id == OWNER_ID:
        return t(user_id, "plan_owner")
    state = premium_state(user_id)
    if state["permanent"]:
        return t(user_id, "plan_dump")
    if state["active"]:
        return t(
            user_id, "plan_paid",
            days=days_remaining(state["expires_at"]),
        )
    return t(user_id, "plan_free")


async def send_daily_limit(client, message, user_id, kind):
    await client.send_message(
        message.chat.id,
        daily_limit_text(user_id, kind),
        reply_markup=build_upgrade_keyboard(),
        parse_mode=None,
    )


async def send_quota_note(client, message, user_id, kind, used=None):
    fresh = remaining_daily_usage(user_id)[kind]
    if used is None:
        remaining = fresh
    else:
        limit = {
            "terabox": FREE_DAILY_TERABOX,
            "random": FREE_DAILY_RANDOM,
            "search": FREE_DAILY_SEARCH,
        }[kind]
        # Never claim more uses left than this reservation itself implies.
        # That keeps the number honest when two links finish concurrently or
        # a read briefly lags behind the reservation.
        remaining = min(fresh, max(0, limit - used))
    note = await client.send_message(
        message.chat.id,
        t(user_id, "quota_left", remaining=remaining, reset=time_until_reset())
    )
    logger.info(
        f"Quota note sent to {user_id}: {kind} remaining={remaining} "
        f"(used_after={used})"
    )
    asyncio.create_task(delayed_delete(note, 30))


def user_snapshot_from_record(record):
    snapshot = (record or {}).get("user_snapshot") or {}
    return {
        "name": snapshot.get("name") or "Unknown",
        "username": snapshot.get("username"),
        "dc_id": snapshot.get("dc_id"),
    }


async def fetch_user_snapshot(client, user_id):
    try:
        user = await client.get_users(user_id)
        return {
            "name": user.first_name or "Unknown",
            "username": user.username,
            "dc_id": getattr(user, "dc_id", None),
        }
    except Exception as e:
        logger.warning(f"Could not resolve user {user_id}: {e}")
        return None


async def send_premium_log(client, text):
    if PREMIUM_INFO_ID is None:
        return False
    try:
        await client.send_message(
            PREMIUM_INFO_ID, text, parse_mode=ParseMode.HTML,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
        return True
    except Exception as e:
        logger.warning(f"Could not send premium log message: {e}")
        return False


_dump_link_cache = {"checked": False, "username": None}


async def dump_message_link(client, message_id):
    """Build a t.me link for a message in DUMP_CHAT_ID."""
    if not message_id:
        return None

    if not _dump_link_cache["checked"]:
        _dump_link_cache["checked"] = True
        try:
            chat = await client.get_chat(DUMP_CHAT_ID)
            _dump_link_cache["username"] = chat.username or None
        except Exception as e:
            logger.debug(f"Could not resolve dump chat username: {e}")

    # Use Telegram deep links (tg://) instead of https://t.me/... so mobile
    # clients open the dump inside Telegram rather than handing the link to a
    # browser.
    username = _dump_link_cache["username"]
    if username:
        return f"tg://resolve?domain={username}&post={message_id}"

    chat_id = str(DUMP_CHAT_ID)
    if chat_id.startswith("-100"):
        return f"tg://privatepost?channel={chat_id[4:]}&post={message_id}"
    return None


def folder_size_text(info):
    """Sum the per-file sizes of a folder listing for the link log."""
    total = 0
    for entry in info.get("files") or []:
        try:
            total += int(entry.get("size_bytes") or 0)
        except (TypeError, ValueError):
            continue
    if total:
        return format_size(total)
    return info.get("size") or "Unknown"


def _link_log_text(user_id, first_name, url, is_folder, size_text, done,
                   filename=None):
    """Build the link-log body. ``done is None`` means still in progress."""
    name = escape(str(first_name or "User"))
    user_link = f"tg://user?id={user_id}"
    safe_url = escape(str(url))

    # Keep the labels bold so the log is easy to scan. The Terabox URL uses
    # <code> so a tap copies it to the clipboard instead of opening a browser.
    lines = [
        f'<b>🔗 Link:</b> <code>{safe_url}</code>',
        f'<b>👤 By:</b> <a href="{user_link}">{name}</a>',
        f'<b>🆔 ID/UserLink:</b> <a href="{user_link}">{user_link}</a>',
    ]
    if done is None:
        lines.append("<b>⏳ Status:</b> In progress")
        return "\n".join(lines)

    if is_folder is None:
        kind = "unknown"
    else:
        kind = "folder" if is_folder else "file"
    status_icon = "✅" if done else "❌"
    status_text = "Yes" if done else "No"
    lines.extend([
        f"<b>📄 Filename:</b> {escape(str(filename or 'Unknown'))}",
        f"<b>📦 Size:</b> {escape(str(size_text or 'Unknown'))}",
        f"<b>📁 Type:</b> {kind}",
        f"<b>{status_icon} Done:</b> {status_text}",
    ])
    return "\n".join(lines)


def _link_log_keyboard(url, dump_link=None):
    """Always offer the share link; add the dump button once it exists."""
    row = []
    if dump_link:
        row.append(InlineKeyboardButton(
            "📥 Open in Dump",
            url=dump_link,
            style=ButtonStyle.SUCCESS
        ))
    row.append(InlineKeyboardButton(
        "🔗 Open Link",
        url=str(url),
        style=ButtonStyle.PRIMARY
    ))
    return InlineKeyboardMarkup([row])


async def send_link_log_start(client, user_id, first_name, url):
    """Post the in-progress entry as soon as a user submits a link."""
    if LINK_LOG_ID is None:
        return None
    try:
        return await telegram_call_with_flood_retry(
            lambda: client.send_message(
                LINK_LOG_ID,
                _link_log_text(user_id, first_name, url, None, None, None),
                parse_mode=ParseMode.HTML,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
                reply_markup=_link_log_keyboard(url),
            ),
            "sending the link log",
        )
    except Exception as e:
        logger.warning(f"Could not send link log for {url}: {e}")
        return None


async def send_link_log(client, user_id, first_name, url, is_folder,
                        size_text, done, dump_msgs=None, filename=None,
                        log_message=None):
    """Finish a link-log entry, editing the in-progress message when given."""
    if LINK_LOG_ID is None:
        return

    dump_link = None
    if dump_msgs:
        # A partial folder can fail overall yet still have dumped files, so
        # expose the dump whenever there is something to open.
        dump_link = await dump_message_link(client, dump_msgs[0])

    text = _link_log_text(
        user_id, first_name, url, is_folder, size_text, done, filename
    )
    keyboard = _link_log_keyboard(url, dump_link)

    def send_new():
        return client.send_message(
            LINK_LOG_ID,
            text,
            parse_mode=ParseMode.HTML,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
            reply_markup=keyboard,
        )

    if log_message is not None:
        try:
            await telegram_call_with_flood_retry(
                lambda: log_message.edit_text(
                    text,
                    parse_mode=ParseMode.HTML,
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                    reply_markup=keyboard,
                ),
                "editing the link log",
            )
            return
        except MessageNotModified:
            return
        except Exception as e:
            # The in-progress message may have been deleted or is no longer
            # editable; send a fresh entry so the result is never lost.
            logger.warning(
                f"Could not edit link log for {url}: {e}; sending a new one"
            )

    try:
        await telegram_call_with_flood_retry(send_new, "sending the link log")
    except Exception as e:
        logger.warning(f"Could not send link log for {url}: {e}")


async def send_long_html(client, chat_id, text, chunk_size=3800):
    lines = text.splitlines()
    chunk = []
    length = 0
    for line in lines:
        if length + len(line) + 1 > chunk_size and chunk:
            await client.send_message(
                chat_id, "\n".join(chunk), parse_mode=ParseMode.HTML,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
            chunk = []
            length = 0
        chunk.append(line)
        length += len(line) + 1
    if chunk:
        await client.send_message(
            chat_id, "\n".join(chunk), parse_mode=ParseMode.HTML,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )


def parse_addressed_command(text, bot_username):
    """Return (command, args) for /command and /command@ThisBot.

    A command addressed to a different bot is ignored.
    """
    parts = (text or "").split()
    if not parts:
        return None
    token = parts[0]
    if not token.startswith("/"):
        return None
    command, sep, target = token[1:].partition("@")
    if sep and target:
        if not bot_username or target.lower() != bot_username.lower():
            return None
    return command.lower(), parts[1:]

async def delayed_delete(msg, delay):
    await asyncio.sleep(delay)
    try:
        await msg.delete()
    except:
        pass


DELIVERY_TTL_MINUTES = 10
# Files re-sent from a GET NOW button are available for one minute only.
GETNOW_TTL_MINUTES = 1
DELIVERY_SWEEP_SECONDS = 5
getnow_inflight = set()


def _delivery_msg_refs(msgs):
    return [
        {"chat_id": msg.chat.id, "message_id": msg.id}
        for msg in (msgs or [])
        if msg is not None
    ]


async def deactivate_previous_deliveries(client, user_id):
    """Retire the previous GET NOW prompt so only the latest link works."""
    if deliveries_col is None:
        return
    try:
        docs = list(deliveries_col.find({"user_id": user_id, "active": True}))
    except Exception as e:
        logger.warning(f"Could not load previous deliveries for {user_id}: {e}")
        return
    for doc in docs:
        prompt_id = doc.get("prompt_msg_id")
        if prompt_id:
            try:
                await client.delete_messages(user_id, prompt_id)
            except Exception as e:
                logger.debug(f"Could not delete old GET NOW prompt: {e}")
        try:
            deliveries_col.update_one(
                {"_id": doc["_id"]},
                {"$set": {"active": False, "prompt_msg_id": None}},
            )
        except Exception as e:
            logger.warning(f"Could not deactivate delivery {doc.get('_id')}: {e}")


async def record_delivery(client, user_id, url, is_folder, pm_msgs, dump_msgs):
    """Remember the last PM delivery so it can be re-sent after auto-delete."""
    if deliveries_col is None or not pm_msgs or not dump_msgs:
        return
    await deactivate_previous_deliveries(client, user_id)
    now = datetime.now(timezone.utc)
    token = secrets.token_hex(8)
    try:
        deliveries_col.insert_one({
            "_id": token,
            "user_id": user_id,
            "url": url,
            "is_folder": bool(is_folder),
            "dump_msgs": [
                {"chat_id": DUMP_CHAT_ID, "message_id": mid}
                for mid in dump_msgs
            ],
            "pm_msgs": _delivery_msg_refs(pm_msgs),
            "delete_at": now + timedelta(minutes=DELIVERY_TTL_MINUTES),
            "ttl_minutes": DELIVERY_TTL_MINUTES,
            "state": "scheduled",
            "active": True,
            "prompt_msg_id": None,
            "created_at": now,
        })
        logger.info(
            f"Recorded delivery {token} for {user_id} ({len(dump_msgs)} file(s))"
        )
    except Exception as e:
        logger.warning(f"Could not record delivery for {user_id}: {e}")


async def _delete_delivery_messages(client, pm_refs):
    grouped = {}
    for entry in pm_refs or []:
        grouped.setdefault(entry["chat_id"], []).append(entry["message_id"])
    for chat_id, ids in grouped.items():
        try:
            await telegram_call_with_flood_retry(
                lambda: client.delete_messages(chat_id, ids),
                "deleting an expired delivery",
            )
        except Exception as e:
            logger.warning(f"Could not delete expired delivery messages: {e}")


async def process_due_delivery(doc):
    user_id = doc.get("user_id")
    await _delete_delivery_messages(app, doc.get("pm_msgs"))
    updates = {"state": "deleted", "pm_msgs": []}
    if doc.get("active") and doc.get("dump_msgs") and user_id:
        if doc.get("ttl_minutes", DELIVERY_TTL_MINUTES) == GETNOW_TTL_MINUTES:
            text_key = (
                "previous_deleted_folder_1min"
                if doc.get("is_folder")
                else "previous_deleted_1min"
            )
        else:
            text_key = (
                "previous_deleted_folder"
                if doc.get("is_folder")
                else "previous_deleted"
            )
        try:
            prompt = await telegram_call_with_flood_retry(
                lambda: app.send_message(
                    user_id,
                    t(user_id, text_key),
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton(
                            t(user_id, "btn_get_now"),
                            callback_data=f"getnow:{doc['_id']}",
                            style=ButtonStyle.SUCCESS,
                        )
                    ]]),
                    parse_mode=None,
                ),
                "sending the GET NOW prompt",
            )
            updates.update({"state": "prompted", "prompt_msg_id": prompt.id})
        except Exception as e:
            logger.warning(f"Could not send GET NOW prompt to {user_id}: {e}")
            updates["active"] = False
    if deliveries_col is not None:
        try:
            deliveries_col.update_one({"_id": doc["_id"]}, {"$set": updates})
        except Exception as e:
            logger.warning(f"Could not update delivery {doc.get('_id')}: {e}")


async def delivery_sweeper():
    while True:
        try:
            if deliveries_col is not None:
                now = datetime.now(timezone.utc)
                due = list(deliveries_col.find({
                    "state": "scheduled",
                    "delete_at": {"$lte": now},
                }))
                for doc in due:
                    await process_due_delivery(doc)
        except Exception as e:
            logger.exception(f"Delivery sweeper failed: {e}")
        await asyncio.sleep(DELIVERY_SWEEP_SECONDS)


def build_search_query(keywords):
    return {
        "$and": [
            {"file_name": {"$type": "string"}},
            *[
                {"file_name": {"$regex": re.escape(keyword), "$options": "i"}}
                for keyword in keywords
            ]
        ]
    }

def get_search_session(token):
    return search_sessions.get(token)

async def expire_search_session(token):
    while True:
        session = search_sessions.get(token)
        if not session:
            return

        remaining = SEARCH_SESSION_TTL - (time.time() - session["last_activity"])
        if remaining > 0:
            await asyncio.sleep(remaining)
            continue

        search_sessions.pop(token, None)
        try:
            await session["message"].delete()
        except Exception as e:
            logger.warning(f"Could not delete expired search results message: {e}")
        return

user_lang_cache = {}

def get_user_lang(user_id):
    if user_id in user_lang_cache:
        return user_lang_cache[user_id]
    code = "en"
    if users_col is not None:
        try:
            doc = users_col.find_one({"user_id": user_id}, {"language_code": 1})
            if doc and doc.get("language_code") in LANGUAGE_CODES:
                code = doc["language_code"]
        except Exception as e:
            logger.warning(f"Could not load language for user {user_id}: {e}")
    user_lang_cache[user_id] = code
    return code

def set_user_lang(user_id, code):
    if code not in LANGUAGE_CODES:
        return
    user_lang_cache[user_id] = code
    if users_col is not None:
        try:
            users_col.update_one(
                {"user_id": user_id},
                {"$set": {
                    "language_code": code,
                    "updated_at": datetime.now(timezone.utc)
                }},
                upsert=True
            )
        except Exception as e:
            logger.warning(f"Could not save language for user {user_id}: {e}")

USER_TRACK_CACHE = {}
USER_TRACK_INTERVAL = 6 * 3600


def touch_user(user):
    """Remember every private user so broadcasts can reach them later."""
    if user is None or getattr(user, "is_bot", False):
        return
    uid = getattr(user, "id", None)
    if not uid:
        return
    now = time.time()
    if now - USER_TRACK_CACHE.get(uid, 0) < USER_TRACK_INTERVAL:
        return
    USER_TRACK_CACHE[uid] = now
    if users_col is None:
        return
    try:
        users_col.update_one(
            {"user_id": uid},
            {
                "$set": {
                    "first_name": getattr(user, "first_name", None),
                    "username": getattr(user, "username", None),
                    "last_seen": datetime.now(timezone.utc),
                    "blocked": False,
                },
                "$setOnInsert": {"first_seen": datetime.now(timezone.utc)},
            },
            upsert=True,
        )
    except Exception as e:
        logger.warning(f"Could not track user {uid}: {e}")


def mark_user_blocked(uid):
    if users_col is None:
        return
    try:
        users_col.update_one(
            {"user_id": uid},
            {"$set": {
                "blocked": True,
                "blocked_at": datetime.now(timezone.utc),
            }},
        )
    except Exception as e:
        logger.warning(f"Could not mark user {uid} as blocked: {e}")


def backfill_user_registry():
    """Seed the users collection from history so old users are not missed."""
    if users_col is None:
        return 0
    ids = set()
    for col in (premium_col, usage_col, deliveries_col):
        if col is None:
            continue
        try:
            ids.update(
                uid for uid in col.distinct("user_id")
                if isinstance(uid, int) and uid > 0
            )
        except Exception as e:
            logger.warning(f"Could not read user ids from a collection: {e}")
    ids.discard(OWNER_ID)
    if not ids:
        return 0
    now = datetime.now(timezone.utc)
    ops = [
        UpdateOne(
            {"user_id": uid},
            {"$setOnInsert": {"user_id": uid, "first_seen": now}},
            upsert=True,
        )
        for uid in sorted(ids)
    ]
    for start in range(0, len(ops), 500):
        try:
            users_col.bulk_write(ops[start:start + 500], ordered=False)
        except Exception as e:
            logger.warning(f"Could not backfill users: {e}")
    return len(ids)


def active_premium_ids():
    if premium_col is None:
        return set()
    ids = set()
    try:
        for record in premium_col.find(
            {}, {"user_id": 1, "plan": 1, "expires_at": 1}
        ):
            uid = record.get("user_id")
            if not isinstance(uid, int):
                continue
            expiry = to_utc(record.get("expires_at"))
            if record_is_permanent(record) or (expiry and expiry > utcnow()):
                ids.add(uid)
    except Exception as e:
        logger.warning(f"Could not load premium users: {e}")
    return ids


def collect_broadcast_audience(audience, custom_ids=None):
    if audience == "custom":
        return sorted({
            uid for uid in (custom_ids or [])
            if isinstance(uid, int) and uid > 0
        })
    if users_col is None:
        return []
    try:
        docs = users_col.find({}, {"user_id": 1, "blocked": 1})
        ids = {
            doc.get("user_id") for doc in docs
            if isinstance(doc.get("user_id"), int)
            and not doc.get("blocked")
        }
    except Exception as e:
        logger.warning(f"Could not load broadcast audience: {e}")
        return []
    ids.discard(OWNER_ID)
    if audience == "premium":
        ids &= active_premium_ids()
    elif audience == "free":
        ids -= active_premium_ids()
    return sorted(ids)


def t(user_id, key, **kwargs):
    code = get_user_lang(user_id)
    template = TRANSLATIONS.get(code, {}).get(key)
    if template is None:
        template = TRANSLATIONS["en"].get(key, key)
    if kwargs:
        try:
            return template.format(**kwargs)
        except Exception as e:
            logger.warning(f"Translation format error for {key}: {e}")
            return template
    return template

settings_sessions = {}
SETTINGS_TTL = 300
pending_inputs = {}
PENDING_TTL = 300
user_settings_cache = {}
DEFAULT_FOLDER_MODE = "single"


def folder_mode_label(uid, mode):
    return t(uid, "folder_zip" if mode == "zip" else "folder_single")

def get_user_setting(user_id, key, default=None):
    cache_key = (user_id, key)
    if cache_key in user_settings_cache:
        return user_settings_cache[cache_key]
    value = default
    if users_col is not None:
        try:
            doc = users_col.find_one({"user_id": user_id}, {key: 1})
            if doc and doc.get(key) is not None:
                value = doc[key]
        except Exception as e:
            logger.warning(f"Could not load {key} for user {user_id}: {e}")
    user_settings_cache[cache_key] = value
    return value

def set_user_setting(user_id, **values):
    for key, value in values.items():
        user_settings_cache[(user_id, key)] = value
    if users_col is not None:
        try:
            users_col.update_one(
                {"user_id": user_id},
                {"$set": {**values, "updated_at": datetime.now(timezone.utc)}},
                upsert=True
            )
        except Exception as e:
            logger.warning(f"Could not save settings for user {user_id}: {e}")

async def build_settings_status(client, uid):
    language_name = dict(LANGUAGES).get(get_user_lang(uid), "English")
    thumb_label = "✅" if get_user_setting(uid, "thumbnail_file_id") else "—"
    dest = get_user_setting(uid, "leech_destination")
    if dest:
        dest_label = str(dest)
        try:
            chat = await client.get_chat(int(dest))
            dest_label = chat.title or dest_label
        except Exception as e:
            logger.warning(f"Could not load destination chat title: {e}")
    else:
        dest_label = t(uid, "dest_default")
    folder_mode = get_user_setting(uid, "folder_mode", DEFAULT_FOLDER_MODE)
    folder_label = folder_mode_label(uid, folder_mode)
    return (
        t(uid, "settings_status",
          language=language_name, thumb=thumb_label, dest=dest_label)
        + "\n" + t(uid, "folder_current", mode=folder_label)
        + "\n" + t(uid, "settings_plan", plan=plan_summary(uid))
    )

def build_settings_menu_keyboard(token):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            "🌐 Language/भाषा",
            callback_data=f"us:open:{token}",
            style=ButtonStyle.PRIMARY
        )],
        [InlineKeyboardButton(
            "🖼️ Thumbnail",
            callback_data=f"us:thumb:{token}",
            style=ButtonStyle.PRIMARY
        )],
        [InlineKeyboardButton(
            "📥 Leech Destination",
            callback_data=f"us:dest:{token}",
            style=ButtonStyle.PRIMARY
        )],
        [InlineKeyboardButton(
            "📁 Folder Settings",
            callback_data=f"us:folder:{token}",
            style=ButtonStyle.PRIMARY
        )],
        [InlineKeyboardButton(
            "❌ Close",
            callback_data=f"us:close:{token}",
            style=ButtonStyle.DANGER
        )],
    ])

def build_folder_submenu_keyboard(token, mode, uid):
    zip_label = ("✅ " if mode == "zip" else "") + t(uid, "folder_zip")
    single_label = ("✅ " if mode == "single" else "") + t(uid, "folder_single")
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                zip_label,
                callback_data=f"us:folderset:{token}:zip",
                style=(
                    ButtonStyle.SUCCESS if mode == "zip"
                    else ButtonStyle.PRIMARY
                )
            ),
            InlineKeyboardButton(
                single_label,
                callback_data=f"us:folderset:{token}:single",
                style=(
                    ButtonStyle.SUCCESS if mode == "single"
                    else ButtonStyle.PRIMARY
                )
            ),
        ],
        [InlineKeyboardButton(
            "← Back",
            callback_data=f"us:back:{token}",
            style=ButtonStyle.DANGER
        )],
    ])

def build_thumb_submenu_keyboard(token, has_thumb=False):
    rows = []
    if has_thumb:
        rows.append([
            InlineKeyboardButton(
                "🖼️ Set",
                callback_data=f"us:thumbset:{token}",
                style=ButtonStyle.PRIMARY
            ),
            InlineKeyboardButton(
                "🗑️ Remove",
                callback_data=f"us:thumbdel:{token}",
                style=ButtonStyle.DANGER
            )
        ])
    else:
        rows.append([
            InlineKeyboardButton(
                "🖼️ Set",
                callback_data=f"us:thumbset:{token}",
                style=ButtonStyle.PRIMARY
            )
        ])
    rows.append([InlineKeyboardButton(
        "← Back",
        callback_data=f"us:back:{token}",
        style=ButtonStyle.DANGER
    )])
    return InlineKeyboardMarkup(rows)

def build_dest_submenu_keyboard(token, has_dest=False):
    rows = []
    if has_dest:
        rows.append([
            InlineKeyboardButton(
                "📥 Set",
                callback_data=f"us:destset:{token}",
                style=ButtonStyle.PRIMARY
            ),
            InlineKeyboardButton(
                "🗑️ Remove",
                callback_data=f"us:destdel:{token}",
                style=ButtonStyle.DANGER
            )
        ])
    else:
        rows.append([
            InlineKeyboardButton(
                "📥 Set",
                callback_data=f"us:destset:{token}",
                style=ButtonStyle.PRIMARY
            )
        ])
    rows.append([InlineKeyboardButton(
        "← Back",
        callback_data=f"us:back:{token}",
        style=ButtonStyle.DANGER
    )])
    return InlineKeyboardMarkup(rows)

def build_settings_back_keyboard(token):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            "← Back",
            callback_data=f"us:back:{token}",
            style=ButtonStyle.DANGER
        )],
    ])

def build_language_grid_keyboard(token, selected):
    rows = []
    row = []
    for code, name in LANGUAGES:
        label = ("✅ " + name) if code == selected else name
        row.append(InlineKeyboardButton(
            label,
            callback_data=f"us:lang:{token}:{code}",
            style=(
                ButtonStyle.SUCCESS if code == selected
                else ButtonStyle.PRIMARY
            )
        ))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    if selected:
        confirm_label = (
            TRANSLATIONS.get(selected, {}).get("confirm")
            or TRANSLATIONS["en"]["confirm"]
        )
        rows.append([InlineKeyboardButton(
            confirm_label,
            callback_data=f"us:confirm:{token}",
            style=ButtonStyle.SUCCESS
        )])
    rows.append([InlineKeyboardButton(
        "← Back",
        callback_data=f"us:back:{token}",
        style=ButtonStyle.DANGER
    )])
    return InlineKeyboardMarkup(rows)

async def expire_settings_session(token):
    while True:
        session = settings_sessions.get(token)
        if not session:
            return

        remaining = SETTINGS_TTL - (time.time() - session["last_activity"])
        if remaining > 0:
            await asyncio.sleep(remaining)
            continue

        settings_sessions.pop(token, None)
        try:
            await session["message"].delete()
        except Exception as e:
            logger.warning(f"Could not delete expired settings message: {e}")
        return

def fetch_search_page(keywords, page):
    query = build_search_query(keywords)
    total = videos_col.count_documents(query)
    total_pages = max(1, math.ceil(total / SEARCH_PAGE_SIZE))
    page = min(max(page, 0), total_pages - 1)
    results = list(
        videos_col.find(
            query,
            {"message_id": 1, "file_name": 1, "chat_id": 1}
        )
        .sort([("file_name", 1), ("message_id", 1)])
        .skip(page * SEARCH_PAGE_SIZE)
        .limit(SEARCH_PAGE_SIZE)
    )
    return results, total, total_pages, page

def filename_button_text(file_name):
    if len(file_name) <= 64:
        return file_name
    return f"{file_name[:61]}..."

def build_search_keyboard(token, results, page, total_pages):
    rows = []
    for doc in results:
        file_name = doc.get("file_name") or f"File {doc['message_id']}"
        rows.append([
            InlineKeyboardButton(
                filename_button_text(file_name),
                callback_data=f"search:file:{token}:{doc['message_id']}",
                style=ButtonStyle.PRIMARY
            )
        ])

    previous_callback = (
        f"search:page:{token}:{page - 1}"
        if page > 0 else f"search:noop:{token}"
    )
    next_callback = (
        f"search:page:{token}:{page + 1}"
        if page < total_pages - 1 else f"search:noop:{token}"
    )
    rows.append([
        InlineKeyboardButton(
            "←",
            callback_data=previous_callback,
            style=ButtonStyle.DANGER
        ),
        InlineKeyboardButton(
            f"{page + 1}/{total_pages}",
            callback_data=f"search:noop:{token}",
            style=ButtonStyle.PRIMARY
        ),
        InlineKeyboardButton(
            "→",
            callback_data=next_callback,
            style=ButtonStyle.PRIMARY
        )
    ])
    return InlineKeyboardMarkup(rows)

IST = timezone(timedelta(hours=5, minutes=30))

async def get_video_metadata(file_path):
    try:
        proc = await asyncio.create_subprocess_exec(
            'ffprobe', '-v', 'error',
            '-show_entries', 'format=duration:stream=width,height',
            '-of', 'json',
            file_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await proc.communicate()
        data = json.loads(stdout.decode())
        duration = int(float(data.get('format', {}).get('duration', 0)))
        streams = data.get('streams', [])
        width = 0
        height = 0
        for s in streams:
            if s.get('width') and s.get('height'):
                width = s['width']
                height = s['height']
                break
        return duration, width, height
    except Exception as e:
        logger.error(f"Metadata error: {e}")
        return 0, 0, 0

async def generate_thumbnail(file_path, duration=0):
    try:
        if not os.path.exists(file_path) or os.path.getsize(file_path) < 1024:
            logger.error(f"Thumbnail skipped: file missing or too small ({file_path})")
            return None
        thumb_path = f"{file_path}.jpg"
        ss_time = min(duration * 0.25, 30) if duration > 0 else 5
        proc = await asyncio.create_subprocess_exec(
            'xtra', '-y', '-ss', str(ss_time),
            '-i', file_path, '-vframes', '1',
            '-vf', 'scale=320:-1', '-q:v', '2',
            thumb_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            logger.error(f"Thumbnail ffmpeg error: {stderr.decode()}")
            return None
        if os.path.exists(thumb_path) and os.path.getsize(thumb_path) > 0:
            with open(thumb_path, 'rb') as f:
                thumb_bytes = f.read()
            os.remove(thumb_path)
            return io.BytesIO(thumb_bytes)
    except Exception as e:
        logger.error(f"Thumbnail error: {e}")
    return None

async def index_all_videos():
    if not user_index:
        logger.warning("Indexing user client not available, skipping index")
        return
    start = time.time()
    total = await user_index.search_messages_count(INDEX_CHAT_ID, filter=MessagesFilter.VIDEO)
    logger.info(f"Indexing started — {total} videos total to scan")

    indexed = 0
    for offset in range(0, total, 100):
        async for msg in user_index.search_messages(INDEX_CHAT_ID, filter=MessagesFilter.VIDEO, limit=100, offset=offset):
            try:
                videos_col.update_one(
                    {"message_id": msg.id},
                    {"$set": {
                        "message_id": msg.id,
                        "chat_id": INDEX_CHAT_ID,
                        "file_name": msg.video.file_name if msg.video and msg.video.file_name else None,
                        "file_size": msg.video.file_size if msg.video else 0,
                        "duration": msg.video.duration if msg.video else 0,
                        "date": msg.date
                    }},
                    upsert=True
                )
                indexed += 1
            except:
                pass

    elapsed = time.time() - start
    logger.info(f"Indexing finished — {indexed} videos indexed ({elapsed:.2f}s)")

async def index_new_videos():
    if not user_index:
        return
    last = videos_col.find_one(sort=[("message_id", -1)])
    last_id = last["message_id"] if last else 0

    start = time.time()
    count = 0
    async for msg in user_index.search_messages(INDEX_CHAT_ID, filter=MessagesFilter.VIDEO, limit=100):
        if msg.id <= last_id:
            break
        videos_col.update_one(
            {"message_id": msg.id},
            {"$set": {
                "message_id": msg.id,
                "chat_id": INDEX_CHAT_ID,
                "file_name": msg.video.file_name if msg.video and msg.video.file_name else None,
                "file_size": msg.video.file_size if msg.video else 0,
                "duration": msg.video.duration if msg.video else 0,
                "date": msg.date
            }},
            upsert=True
        )
        count += 1

    if count:
        elapsed = time.time() - start
        logger.info(f"Indexed {count} new videos ({elapsed:.2f}s)")

async def periodic_reindex():
    while True:
        await asyncio.sleep(86400)
        await index_new_videos()

@app.on_message(filters.command("links") & filters.private)
async def links_command(client: Client, message: Message):
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "🚀 Open Library",
            web_app=WebAppInfo(url=MINIAPP_URL),
            style=ButtonStyle.PRIMARY,
        )
    ]])
    await message.reply_text(
        "📚 <b>Jet Terabox Library</b>\n"
        "Browse the latest Terabox links.",
        reply_markup=keyboard,
    )


@app.on_message(filters.command("start"))
async def start_command(client: Client, message: Message):
    uid = message.from_user.id
    if (
        message.chat.type == ChatType.PRIVATE
        and len(message.command) > 1
        and message.command[1].startswith("lnk_")
    ):
        token = message.command[1][4:].strip()
        link_doc = None
        if db is not None and token:
            try:
                link_doc = db["channel_links"].find_one(
                    {"_id": token, "active": True},
                    {"url": 1},
                )
            except Exception as e:
                logger.warning(f"Mini app deep link lookup failed: {e}")
        if not link_doc or not link_doc.get("url"):
            await message.reply_text("❌ This link is no longer available.")
            return
        message.text = link_doc["url"]
        await handle_message(client, message)
        return
    if (
        message.chat.type == ChatType.PRIVATE
        and len(message.command) > 1
        and message.command[1] == "links"
    ):
        await links_command(client, message)
        return
    join_button = InlineKeyboardButton(
        t(uid, "btn_join"),
        url="https://t.me/jetmirror",
        style=ButtonStyle.PRIMARY
    )
    developer_button = InlineKeyboardButton(
        t(uid, "btn_developer"),
        url="https://t.me/rtx5069",
        style=ButtonStyle.DANGER
    )
    repo69 = InlineKeyboardButton(
        t(uid, "btn_repo"),
        url="https://github.com/Hrishi2861/Terabox-Downloader-Bot",
        style=ButtonStyle.SUCCESS
    )
    user_mention = message.from_user.mention
    plans_button = InlineKeyboardButton(
        "⭐ Plans / Subscribe",
        callback_data="plans:menu",
        style=ButtonStyle.PRIMARY
    )
    library_button = InlineKeyboardButton(
        "🚀 Library",
        web_app=WebAppInfo(url=MINIAPP_URL),
        style=ButtonStyle.SUCCESS
    )
    reply_markup = InlineKeyboardMarkup([
        [library_button],
        [join_button, developer_button],
        [repo69],
        [plans_button],
    ])
    final_msg = (
        t(uid, "welcome", mention=user_mention)
        + "\n\n"
        + t(uid, "welcome_plans")
        + "\n\n"
        + t(uid, "welcome_settings")
    )
    video_file_id = "/app/Jet-Mirror.mp4"
    if os.path.exists(video_file_id):
        await client.send_video(
            chat_id=message.chat.id,
            video=video_file_id,
            caption=final_msg,
            reply_markup=reply_markup
            )
    else:
        await message.reply_text(final_msg, reply_markup=reply_markup)

@app.on_message(filters.command("ping"))
async def ping_command(client: Client, message: Message):
    """Reply with the bot's round-trip latency. Open to every user."""
    started = time.perf_counter()
    reply = await message.reply_text("🏓 Pong!")
    latency_ms = (time.perf_counter() - started) * 1000
    try:
        await reply.edit_text(
            f"🏓 Pong!\n⚡ Latency: {latency_ms:.0f} ms",
            parse_mode=None,
        )
    except Exception as e:
        logger.warning(f"Could not update ping reply: {e}")


@app.on_message(filters.command("dump"))
async def dump_access(client: Client, message: Message):
    if not message.from_user:
        return

    if not os.path.exists(DUMP_DONATION_IMAGE):
        logger.error(f"Donation image not found: {DUMP_DONATION_IMAGE}")
        await message.reply_text(
            t(message.from_user.id, "dump_unavailable")
        )
        return

    caption = t(message.from_user.id, "dump_caption")
    await client.send_photo(
        message.chat.id,
        DUMP_DONATION_IMAGE,
        caption=caption,
        reply_markup=build_dump_payment_keyboard(message.from_user.id),
        parse_mode=None,
        reply_to_message_id=message.id
    )

@app.on_callback_query(filters.regex(r"^dump:"))
async def dump_payment_callback(client: Client, callback_query):
    parts = callback_query.data.split(":")
    if len(parts) != 3 or (parts[1] not in DUMP_QR_FILES and parts[1] != "back"):
        await callback_query.answer("Invalid payment method.", show_alert=True)
        return

    try:
        requesting_user_id = int(parts[2])
    except ValueError:
        await callback_query.answer("Invalid payment request.", show_alert=True)
        return

    if callback_query.from_user.id != requesting_user_id:
        await callback_query.answer(
            "These payment buttons belong to another user.",
            show_alert=True
        )
        return

    payment_method = parts[1]

    if payment_method == "back":
        if not os.path.exists(DUMP_DONATION_IMAGE):
            logger.error(f"Donation image not found: {DUMP_DONATION_IMAGE}")
            await callback_query.answer(
                t(requesting_user_id, "dump_menu_unavailable"),
                show_alert=True
            )
            return
        await callback_query.answer()
        try:
            await callback_query.message.edit_media(
                build_dump_offer_media(),
                reply_markup=build_dump_payment_keyboard(requesting_user_id)
            )
        except Exception as e:
            logger.error(f"Could not restore dump payment menu: {e}")
        return

    qr_path = DUMP_QR_FILES[payment_method]
    if not os.path.exists(qr_path):
        logger.error(f"Payment QR not found: {qr_path}")
        await callback_query.answer(
            "Payment QR is temporarily unavailable.",
            show_alert=True
        )
        return

    if payment_method == "binance":
        caption = t(requesting_user_id, "dump_qr_binance")
    else:
        caption = t(requesting_user_id, "dump_qr_upi")

    await callback_query.answer("Opening payment QR...")
    try:
        await callback_query.message.edit_media(
            InputMediaPhoto(
                media=qr_path,
                caption=caption,
                parse_mode=None
            ),
            reply_markup=build_dump_qr_keyboard(
                payment_method, requesting_user_id
            )
        )
    except Exception as e:
        logger.error(f"Could not display {payment_method} QR: {e}")
        try:
            await callback_query.message.edit_text(
                t(requesting_user_id, "dump_qr_error")
            )
        except Exception as edit_error:
            logger.error(f"Could not update failed payment message: {edit_error}")

@app.on_message(filters.command("user_settings"))
async def user_settings_cmd(client: Client, message: Message):
    if not message.from_user:
        return
    uid = message.from_user.id

    token = secrets.token_urlsafe(6)
    while token in settings_sessions:
        token = secrets.token_urlsafe(6)
    settings_sessions[token] = {
        "user_id": uid,
        "selected": get_user_lang(uid),
        "message": None,
        "cmd_message": message,
        "last_activity": time.time()
    }

    status_text = await build_settings_status(client, uid)
    settings_message = await message.reply_text(
        status_text,
        reply_markup=build_settings_menu_keyboard(token),
        parse_mode=None
    )
    settings_sessions[token]["message"] = settings_message
    asyncio.create_task(expire_settings_session(token))

@app.on_callback_query(filters.regex(r"^us:"))
async def user_settings_callback(client: Client, callback_query):
    parts = callback_query.data.split(":")
    if len(parts) < 3:
        await callback_query.answer("Invalid settings action.", show_alert=True)
        return

    action, token = parts[1], parts[2]
    session = settings_sessions.get(token)
    if not session:
        await callback_query.answer(
            "This settings menu has expired. Send /user_settings again.",
            show_alert=True
        )
        return

    if callback_query.from_user.id != session["user_id"]:
        await callback_query.answer(
            "This settings menu belongs to another user.",
            show_alert=True
        )
        return

    uid = session["user_id"]
    session["last_activity"] = time.time()

    if action == "close":
        pending = pending_inputs.get(uid)
        if pending and pending.get("token") == token:
            pending_inputs.pop(uid, None)
        settings_sessions.pop(token, None)
        await callback_query.answer()
        try:
            await callback_query.message.delete()
        except Exception as e:
            logger.warning(f"Could not delete settings menu message: {e}")
        cmd_message = session.get("cmd_message")
        if cmd_message is not None:
            try:
                await cmd_message.delete()
            except Exception as e:
                logger.warning(f"Could not delete /user_settings command message: {e}")
        return

    if action == "open":
        await callback_query.answer()
        try:
            await callback_query.message.edit_text(
                t(uid, "select_language"),
                reply_markup=build_language_grid_keyboard(
                    token, session["selected"]
                ),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not open language grid: {e}")
        return

    if action == "lang":
        code = parts[3] if len(parts) == 4 else ""
        if code not in LANGUAGE_CODES:
            await callback_query.answer("Invalid language.", show_alert=True)
            return
        session["selected"] = code
        await callback_query.answer()
        try:
            await callback_query.message.edit_text(
                t(uid, "select_language"),
                reply_markup=build_language_grid_keyboard(token, code),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not update language selection: {e}")
        return

    if action == "confirm":
        code = session.get("selected") or "en"
        set_user_lang(uid, code)
        await callback_query.answer()
        language_name = dict(LANGUAGES).get(code, code)
        try:
            await callback_query.message.edit_text(
                t(uid, "language_saved", language=language_name),
                reply_markup=build_settings_back_keyboard(token),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not confirm language: {e}")
        return

    if action == "back":
        pending = pending_inputs.get(uid)
        if pending and pending.get("token") == token:
            pending_inputs.pop(uid, None)
        await callback_query.answer()
        try:
            await callback_query.message.edit_text(
                await build_settings_status(client, uid),
                reply_markup=build_settings_menu_keyboard(token),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not return to settings menu: {e}")
        return

    if action == "thumb":
        await callback_query.answer()
        try:
            await callback_query.message.edit_text(
                await build_settings_status(client, uid),
                reply_markup=build_thumb_submenu_keyboard(
                    token, bool(get_user_setting(uid, "thumbnail_file_id"))
                ),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not open thumbnail sub-menu: {e}")
        return

    if action == "thumbset":
        pending_inputs[uid] = {
            "type": "thumb",
            "token": token,
            "expires": time.time() + PENDING_TTL
        }
        await callback_query.answer()
        try:
            await callback_query.message.edit_text(
                t(uid, "thumb_set_prompt"),
                reply_markup=build_settings_back_keyboard(token),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not show thumbnail prompt: {e}")
        return

    if action == "thumbdel":
        set_user_setting(uid, thumbnail_file_id=None)
        await callback_query.answer()
        try:
            await callback_query.message.edit_text(
                t(uid, "thumb_removed"),
                reply_markup=build_settings_back_keyboard(token),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not remove thumbnail: {e}")
        return

    if action == "dest":
        await callback_query.answer()
        try:
            await callback_query.message.edit_text(
                await build_settings_status(client, uid),
                reply_markup=build_dest_submenu_keyboard(
                    token, bool(get_user_setting(uid, "leech_destination"))
                ),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not open destination sub-menu: {e}")
        return

    if action == "destset":
        pending_inputs[uid] = {
            "type": "dest",
            "token": token,
            "expires": time.time() + PENDING_TTL
        }
        await callback_query.answer()
        try:
            await callback_query.message.edit_text(
                t(uid, "dest_set_prompt"),
                reply_markup=build_settings_back_keyboard(token),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not show destination prompt: {e}")
        return

    if action == "destdel":
        set_user_setting(uid, leech_destination=None, leech_destination_title=None)
        await callback_query.answer()
        try:
            await callback_query.message.edit_text(
                t(uid, "dest_removed"),
                reply_markup=build_settings_back_keyboard(token),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not remove destination: {e}")
        return

    if action == "folder":
        await callback_query.answer()
        try:
            await callback_query.message.edit_text(
                t(uid, "folder_settings"),
                reply_markup=build_folder_submenu_keyboard(
                    token,
                    get_user_setting(uid, "folder_mode", DEFAULT_FOLDER_MODE),
                    uid,
                ),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not open folder sub-menu: {e}")
        return

    if action == "folderset":
        mode = parts[3] if len(parts) == 4 else ""
        if mode not in ("zip", "single"):
            await callback_query.answer("Invalid folder mode.", show_alert=True)
            return
        set_user_setting(uid, folder_mode=mode)
        await callback_query.answer()
        try:
            await callback_query.message.edit_text(
                t(uid, "folder_saved", mode=folder_mode_label(uid, mode)),
                reply_markup=build_settings_back_keyboard(token),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not save folder mode: {e}")
        return

    await callback_query.answer("Invalid settings action.", show_alert=True)

DEST_ID_PATTERN = re.compile(r'^-100\d{6,}$')

ADMIN_STATUSES = (
    ChatMemberStatus.OWNER,
    ChatMemberStatus.ADMINISTRATOR,
)

MEMBER_STATUSES = (
    ChatMemberStatus.OWNER,
    ChatMemberStatus.ADMINISTRATOR,
    ChatMemberStatus.MEMBER,
)

def is_destination_admin(member):
    status = getattr(member, "status", None)
    if status in ADMIN_STATUSES:
        return True
    # Fallback for builds where the enum values differ by string.
    return str(getattr(status, "value", status)).lower() in ("admin", "administrator", "owner", "creator")

def is_destination_member(member):
    status = getattr(member, "status", None)
    if status in MEMBER_STATUSES:
        return True
    return str(getattr(status, "value", status)).lower() in ("member", "admin", "administrator", "owner", "creator")

async def can_bot_post_to_chat(client, dest_id):
    try:
        test = await client.send_message(dest_id, "✅ Destination check")
        try:
            await test.delete()
        except Exception:
            pass
        return True
    except Exception as e:
        logger.error(
            f"Destination {dest_id}: post test failed: "
            f"{type(e).__name__}: {e}"
        )
        return False

async def validate_leech_destination(client, uid, raw_text):
    text = raw_text.strip()
    if not DEST_ID_PATTERN.match(text):
        return None, t(uid, "dest_invalid")
    dest_id = int(text)

    bot_id = client.me.id if getattr(client, "me", None) else None
    if bot_id is None:
        try:
            bot_id = (await client.get_me()).id
        except Exception:
            bot_id = "me"

    try:
        chat = await client.get_chat(dest_id)
    except Exception as e:
        logger.error(
            f"Destination {dest_id}: bot cannot access chat "
            f"(bot id {bot_id}): {type(e).__name__}: {e}"
        )
        return None, t(uid, "dest_no_access")

    bot_can_post = False
    try:
        bot_member = await client.get_chat_member(dest_id, bot_id)
        if is_destination_admin(bot_member):
            bot_can_post = True
        elif is_destination_member(bot_member):
            bot_can_post = await can_bot_post_to_chat(client, dest_id)
        logger.info(
            f"Destination {dest_id}: bot status "
            f"{getattr(bot_member, 'status', None)} → can post: {bot_can_post}"
        )
    except Exception as e:
        logger.error(
            f"Destination {dest_id}: bot membership check failed "
            f"(bot id {bot_id}): {type(e).__name__}: {e}"
        )
        bot_can_post = await can_bot_post_to_chat(client, dest_id)

    if not bot_can_post:
        return None, t(uid, "dest_no_access")

    try:
        user_member = await client.get_chat_member(dest_id, uid)
    except Exception as e:
        logger.error(
            f"Destination {dest_id}: user membership check failed "
            f"(user id {uid}): {type(e).__name__}: {e}"
        )
        return None, t(uid, "dest_not_admin")

    user_is_admin = is_destination_admin(user_member)
    logger.info(
        f"Destination {dest_id}: user {uid} status "
        f"{getattr(user_member, 'status', None)} → admin: {user_is_admin}"
    )
    if not user_is_admin:
        return None, t(uid, "dest_not_admin")

    return chat, None

async def handle_pending_input(client, message, pending):
    uid = message.from_user.id
    token = pending.get("token")
    session = settings_sessions.get(token)

    if pending["type"] == "thumb":
        os.makedirs("downloads", exist_ok=True)
        original_path = None
        thumb_path = f"downloads/{uid}_thumb_norm.jpg"
        try:
            original_path = await message.download(
                file_name=f"downloads/{uid}_thumb_orig"
            )
            proc = await asyncio.create_subprocess_exec(
                'xtra', '-y', '-i', original_path,
                '-vf', 'scale=320:-1', '-q:v', '2',
                thumb_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            _, stderr = await proc.communicate()
            if proc.returncode != 0 or not os.path.exists(thumb_path):
                logger.error(f"Thumbnail normalize error: {stderr.decode()}")
                source = original_path
            else:
                source = thumb_path
            sent = await client.send_photo(DUMP_CHAT_ID, source)
            thumb_file_id = sent.photo.file_id
            try:
                await sent.delete()
            except Exception as e:
                logger.warning(f"Could not delete temporary thumbnail copy: {e}")
            set_user_setting(uid, thumbnail_file_id=thumb_file_id)
            pending_inputs.pop(uid, None)
            await message.reply_text(t(uid, "thumb_set_done"))
            try:
                await message.delete()
            except Exception as e:
                logger.warning(f"Could not delete thumbnail photo message: {e}")
            if session:
                session["last_activity"] = time.time()
                try:
                    await session["message"].edit_text(
                        await build_settings_status(client, uid),
                        reply_markup=build_settings_menu_keyboard(token),
                        parse_mode=None
                    )
                except Exception as e:
                    logger.warning(f"Could not refresh settings menu: {e}")
        except Exception as e:
            logger.error(f"Could not set custom thumbnail: {e}")
            await message.reply_text(t(uid, "thumb_invalid"))
        finally:
            for path in (original_path, thumb_path):
                try:
                    if path and os.path.exists(path):
                        os.remove(path)
                except Exception:
                    pass
        return

    if pending["type"] == "dest":
        chat, error = await validate_leech_destination(client, uid, message.text)
        if error:
            await message.reply_text(error)
            return
        if isinstance(chat, int):
            dest_id, dest_title = chat, str(chat)
        else:
            dest_id = chat.id
            dest_title = chat.title or str(chat.id)
        set_user_setting(uid, leech_destination=dest_id,
                         leech_destination_title=dest_title)
        pending_inputs.pop(uid, None)
        confirm = await message.reply_text(t(uid, "dest_set_done", title=dest_title))
        asyncio.create_task(delayed_delete(confirm, 600))
        if session:
            session["last_activity"] = time.time()
            try:
                await session["message"].edit_text(
                    await build_settings_status(client, uid),
                    reply_markup=build_settings_menu_keyboard(token),
                    parse_mode=None
                )
            except Exception as e:
                logger.warning(f"Could not refresh settings menu: {e}")
        return

@app.on_message(filters.photo)
async def custom_thumbnail_photo(client: Client, message: Message):
    if not message.from_user:
        return
    uid = message.from_user.id
    pending = pending_inputs.get(uid)
    if not pending or pending.get("type") != "thumb":
        return
    if time.time() > pending.get("expires", 0):
        pending_inputs.pop(uid, None)
        return
    await handle_pending_input(client, message, pending)

@app.on_message(filters.command("cancel"))
async def cancel_pending_input(client: Client, message: Message):
    if not message.from_user:
        return
    uid = message.from_user.id
    pending = pending_inputs.pop(uid, None)
    if not pending:
        return
    token = pending.get("token")
    session = settings_sessions.get(token)
    if session:
        try:
            await session["message"].edit_text(
                await build_settings_status(client, uid),
                reply_markup=build_settings_menu_keyboard(token),
                parse_mode=None
            )
        except Exception as e:
            logger.warning(f"Could not restore settings menu after /cancel: {e}")
    await message.reply_text(t(uid, "cancel_pending"))

@app.on_message(filters.command("random"))
async def random_video(client: Client, message: Message):
    if videos_col is None:
        await message.reply_text(t(message.from_user.id, "mongo_missing"))
        return

    user_id = message.from_user.id
    privileged = user_id == OWNER_ID or premium_state(user_id)["active"]
    reserved_day = None
    reserved_used = None

    pipeline = [{"$sample": {"size": 1}}]
    result = list(videos_col.aggregate(pipeline))
    if not result:
        await message.reply_text(t(user_id, "no_videos"))
        return

    if not privileged:
        reserved, reserved_day, reserved_used = reserve_daily_usage(
            user_id, "random", FREE_DAILY_RANDOM
        )
        if reserved is None:
            await message.reply_text(t(user_id, "mongo_missing"))
            return
        if not reserved:
            await send_daily_limit(client, message, user_id, "random")
            return

    doc = result[0]
    try:
        source = await client.get_messages(doc["chat_id"], doc["message_id"])
        user_msg = await copy_cached_media(
            client, message.chat.id, source,
            caption="",
            has_spoiler=message.chat.type == ChatType.PRIVATE,
            description=f"copying random media to {message.chat.id}",
        )
    except Exception as e:
        logger.error(f"Random delivery failed for {user_id}: {e}")
        if reserved_day:
            refund_daily_usage(user_id, "random", reserved_day)
        await message.reply_text(t(user_id, "search_send_failed"))
        return

    warn = await client.send_message(
        message.chat.id,
        t(user_id, "file_deleted_warning")
    )
    asyncio.create_task(delayed_delete(user_msg, 600))
    asyncio.create_task(delayed_delete(warn, 600))
    await message.delete()
    if reserved_day:
        await send_quota_note(client, message, user_id, "random", reserved_used)

@app.on_message(filters.command("search"))
async def search_files(client: Client, message: Message):
    if videos_col is None:
        await message.reply_text(t(message.from_user.id, "mongo_missing"))
        return

    keywords = [keyword.strip() for keyword in message.command[1:] if keyword.strip()]
    if not 1 <= len(keywords) <= 3:
        await message.reply_text(t(message.from_user.id, "search_usage"))
        return

    try:
        results, total, total_pages, page = await asyncio.to_thread(
            fetch_search_page, keywords, 0
        )
    except Exception as e:
        logger.error(f"Search failed for {keywords}: {e}")
        await message.reply_text(t(message.from_user.id, "search_unavailable"))
        return

    if total == 0:
        await message.reply_text(t(message.from_user.id, "search_no_results"))
        return

    user_id = message.from_user.id
    privileged = user_id == OWNER_ID or premium_state(user_id)["active"]
    reserved_day = None
    reserved_used = None
    if not privileged:
        reserved, reserved_day, reserved_used = reserve_daily_usage(
            user_id, "search", FREE_DAILY_SEARCH
        )
        if reserved is None:
            await message.reply_text(t(user_id, "mongo_missing"))
            return
        if not reserved:
            await send_daily_limit(client, message, user_id, "search")
            return

    token = secrets.token_urlsafe(6)
    while token in search_sessions:
        token = secrets.token_urlsafe(6)
    search_sessions[token] = {
        "user_id": message.from_user.id,
        "keywords": keywords,
        "last_activity": time.time(),
        "message": None
    }

    try:
        search_message = await message.reply_text(
            t(message.from_user.id, "search_header",
              keywords=" ".join(keywords), count=total),
            reply_markup=build_search_keyboard(token, results, page, total_pages),
            parse_mode=None
        )
    except Exception as e:
        logger.error(f"Search menu failed for {user_id}: {e}")
        search_sessions.pop(token, None)
        if reserved_day:
            refund_daily_usage(user_id, "search", reserved_day)
        await message.reply_text(t(user_id, "search_unavailable"))
        return

    search_sessions[token]["message"] = search_message
    asyncio.create_task(expire_search_session(token))
    try:
        await message.delete()
    except Exception as e:
        logger.warning(f"Could not delete search command message: {e}")
    if reserved_day:
        await send_quota_note(client, message, user_id, "search", reserved_used)

@app.on_callback_query(filters.regex(r"^search:"))
async def search_callback(client: Client, callback_query):
    parts = callback_query.data.split(":")
    if len(parts) < 3:
        await callback_query.answer("Invalid search action.", show_alert=True)
        return

    action = parts[1]
    token = parts[2]
    session = get_search_session(token)
    if not session:
        await callback_query.answer(
            t(callback_query.from_user.id, "search_expired"),
            show_alert=True
        )
        return

    if time.time() - session["last_activity"] >= SEARCH_SESSION_TTL:
        search_sessions.pop(token, None)
        await callback_query.answer(
            t(callback_query.from_user.id, "search_expired"),
            show_alert=True
        )
        try:
            await callback_query.message.delete()
        except Exception as e:
            logger.warning(f"Could not delete expired search results message: {e}")
        return

    if callback_query.from_user.id != session["user_id"]:
        await callback_query.answer(
            t(callback_query.from_user.id, "search_not_yours"),
            show_alert=True
        )
        return

    session["last_activity"] = time.time()

    if action == "noop":
        await callback_query.answer()
        return

    if action == "page":
        if len(parts) != 4:
            await callback_query.answer("Invalid page.", show_alert=True)
            return
        try:
            requested_page = int(parts[3])
            results, total, total_pages, page = await asyncio.to_thread(
                fetch_search_page, session["keywords"], requested_page
            )
        except Exception as e:
            logger.error(f"Search pagination failed: {e}")
            await callback_query.answer(
                "Could not load this page. Please try again.",
                show_alert=True
            )
            return

        if total == 0:
            search_sessions.pop(token, None)
            await callback_query.message.edit_text(
                t(session["user_id"], "search_none_left"),
                parse_mode=None
            )
            await callback_query.answer()
            return

        await callback_query.message.edit_text(
            t(session["user_id"], "search_header",
              keywords=" ".join(session["keywords"]), count=total),
            reply_markup=build_search_keyboard(
                token, results, page, total_pages
            ),
            parse_mode=None
        )
        await callback_query.answer()
        return

    if action == "file":
        if len(parts) != 4:
            await callback_query.answer("Invalid file.", show_alert=True)
            return
        try:
            message_id = int(parts[3])
        except ValueError:
            await callback_query.answer("Invalid file.", show_alert=True)
            return

        query = build_search_query(session["keywords"])
        query["$and"].append({"message_id": message_id})
        try:
            doc = await asyncio.to_thread(videos_col.find_one, query)
        except Exception as e:
            logger.error(f"Search file lookup failed: {e}")
            await callback_query.answer(
                "Could not find this file. Please try again.",
                show_alert=True
            )
            return

        if not doc:
            await callback_query.answer(
                t(callback_query.from_user.id, "search_file_unavailable"),
                show_alert=True
            )
            return

        await callback_query.answer(
            t(callback_query.from_user.id, "search_sending")
        )
        try:
            source = await client.get_messages(doc["chat_id"], doc["message_id"])
            user_msg = await copy_cached_media(
                client, callback_query.message.chat.id, source,
                caption="",
                has_spoiler=callback_query.message.chat.type == ChatType.PRIVATE,
                description=f"copying searched file {message_id} to the user",
            )
        except Exception as e:
            logger.error(f"Failed to send searched file {message_id}: {e}")
            await callback_query.message.reply_text(
                t(callback_query.from_user.id, "search_send_failed")
            )
            return

        asyncio.create_task(delayed_delete(user_msg, 600))
        try:
            warn = await client.send_message(
                callback_query.message.chat.id,
                t(callback_query.from_user.id, "file_deleted_warning")
            )
            asyncio.create_task(delayed_delete(warn, 600))
        except Exception as e:
            logger.warning(f"Could not send auto-delete warning: {e}")

        search_sessions.pop(token, None)
        try:
            await callback_query.message.delete()
        except Exception as e:
            logger.warning(f"Could not delete search results message: {e}")
        return

    await callback_query.answer("Invalid search action.", show_alert=True)

@app.on_message(filters.command("refresh"))
async def refresh_index(client: Client, message: Message):
    if message.from_user.id != OWNER_ID:
        return
    if videos_col is None:
        await message.reply_text("MongoDB not configured.")
        return
    if not user_index:
        await message.reply_text("Indexing user not available. Set USER_SESSION_INDEXING.")
        return
    await message.reply_text("Refreshing video index...")
    await index_all_videos()
    await message.reply_text("Index refreshed.")

def _snapshot_or_record(client_snapshot, record):
    if client_snapshot:
        return client_snapshot
    fallback = user_snapshot_from_record(record)
    return fallback


async def _notify_access_user(client, target_id, text):
    try:
        await client.send_message(target_id, text, parse_mode=None)
    except Exception as e:
        logger.info(f"Could not notify user {target_id}: {e}")


def _access_audit_text(title, target_id, snapshot, plan, expires_at, actor_id):
    username = snapshot.get("username")
    username_text = f"@{escape(username)}" if username else "N/A"
    return (
        f"{title}\n\n"
        f"User: <b>{escape(str(snapshot.get('name') or 'Unknown'))}</b>\n"
        f"Username: {username_text}\n"
        f"User ID: <code>{target_id}</code>\n"
        f"Plan: {plan}\n"
        f"Expires: {format_ist(expires_at) if expires_at else 'Never'}\n"
        f"Action by: <code>{actor_id}</code>\n"
        f"Time: {format_ist(utcnow())}"
    )


async def grant_monthly_subscription(client, target_id, actor_id):
    state = premium_state(target_id)
    if state["permanent"]:
        return "permanent", state["record"]

    now = utcnow()
    record = state["record"]
    snapshot = _snapshot_or_record(
        await fetch_user_snapshot(client, target_id), record
    )

    if record:
        first_joined = (
            record.get("first_joined_at")
            or record.get("added_at")
            or now
        )
        old_expiry = to_utc(record.get("expires_at"))
        if old_expiry and old_expiry > now:
            expires_at = old_expiry + timedelta(days=SUBSCRIPTION_DAYS)
            event = "renewed"
        else:
            expires_at = now + timedelta(days=SUBSCRIPTION_DAYS)
            event = "reactivated"
    else:
        first_joined = now
        expires_at = now + timedelta(days=SUBSCRIPTION_DAYS)
        event = "activated"

    premium_col.update_one(
        {"user_id": target_id},
        {"$set": {
            "user_id": target_id,
            "plan": "bot_monthly",
            "first_joined_at": first_joined,
            "period_started_at": now,
            "expires_at": expires_at,
            "added_at": first_joined,
            "added_by": actor_id,
            "updated_at": now,
            "expiry_notified_at": None,
            "user_snapshot": snapshot,
        }},
        upsert=True,
    )
    return event, premium_col.find_one({"user_id": target_id})


async def grant_dump_access(client, target_id, actor_id):
    state = premium_state(target_id)
    if state["permanent"]:
        return "already_permanent", state["record"]

    now = utcnow()
    record = state["record"]
    snapshot = _snapshot_or_record(
        await fetch_user_snapshot(client, target_id), record
    )
    first_joined = (
        (record or {}).get("first_joined_at")
        or (record or {}).get("added_at")
        or now
    )

    premium_col.update_one(
        {"user_id": target_id},
        {"$set": {
            "user_id": target_id,
            "plan": "dump_permanent",
            "first_joined_at": first_joined,
            "period_started_at": now,
            "expires_at": None,
            "added_at": first_joined,
            "added_by": actor_id,
            "updated_at": now,
            "expiry_notified_at": None,
            "user_snapshot": snapshot,
        }},
        upsert=True,
    )
    return "granted", premium_col.find_one({"user_id": target_id})


def _require_owner(message):
    return message.from_user is not None and message.from_user.id == OWNER_ID


# ---------------------------------------------------------------------------
# Bot access switch (maintenance mode)
# ---------------------------------------------------------------------------
MAINTENANCE_TEXT = (
    "🛠 <b>Maintenance mode</b>\n\n"
    "Bot is under maintenance, please be patient. "
    "Join our Discussion group for any recent updates.\n\n"
    "✅ <b>/random</b> and <b>/search</b> are still available."
)
MAINTENANCE_GROUP_URL = "https://t.me/jetmirrorchatz"
ACCESS_CALLBACK_ON = "access:on"
ACCESS_CALLBACK_OFF = "access:off"

# These features read only from MongoDB (no Terabox/API calls), so they keep
# working while the bot is in maintenance mode.
MAINTENANCE_ALLOWED_COMMANDS = {"random", "search"}
MAINTENANCE_ALLOWED_CALLBACK_PREFIXES = ("search:",)

BOT_ACCESS_ENABLED = True


def load_bot_access():
    """Load the persisted access switch. Defaults to ON when unset."""
    global BOT_ACCESS_ENABLED
    if settings_col is None:
        return BOT_ACCESS_ENABLED
    try:
        doc = settings_col.find_one({"_id": "bot_access"})
    except Exception as e:
        logger.error(f"Could not load bot access setting: {e}")
        return BOT_ACCESS_ENABLED
    BOT_ACCESS_ENABLED = True if not doc else bool(doc.get("enabled", True))
    return BOT_ACCESS_ENABLED


def set_bot_access(enabled):
    """Persist the access switch so it survives restarts."""
    global BOT_ACCESS_ENABLED
    BOT_ACCESS_ENABLED = bool(enabled)
    if settings_col is None:
        return BOT_ACCESS_ENABLED
    try:
        settings_col.update_one(
            {"_id": "bot_access"},
            {"$set": {"enabled": BOT_ACCESS_ENABLED, "updated_at": utcnow()}},
            upsert=True,
        )
    except Exception as e:
        logger.error(f"Could not save bot access setting: {e}")
    return BOT_ACCESS_ENABLED


def maintenance_keyboard():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "💬 Join Discussion Group",
            url=MAINTENANCE_GROUP_URL,
            style=ButtonStyle.PRIMARY
        )
    ]])


def build_access_keyboard():
    on_text = "✅ On" if BOT_ACCESS_ENABLED else "On"
    off_text = "✅ Off" if not BOT_ACCESS_ENABLED else "Off"
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            on_text,
            callback_data=ACCESS_CALLBACK_ON,
            style=(
                ButtonStyle.SUCCESS if BOT_ACCESS_ENABLED
                else ButtonStyle.PRIMARY
            )
        ),
        InlineKeyboardButton(
            off_text,
            callback_data=ACCESS_CALLBACK_OFF,
            style=(
                ButtonStyle.SUCCESS if not BOT_ACCESS_ENABLED
                else ButtonStyle.PRIMARY
            )
        ),
    ]])


def access_status_text():
    if BOT_ACCESS_ENABLED:
        state = "✅ <b>ON</b> — everyone can use the bot."
    else:
        state = (
            "🚫 <b>OFF</b> — only you (the owner) can use the bot. "
            "Premium users are blocked too.\n"
            "<i>/random and /search remain available for everyone.</i>"
        )
    return (
        "🔐 <b>Bot access control</b>\n\n"
        f"Status: {state}\n\n"
        "Tap a button below to change it."
    )


def _private_message_filter(_, __, message):
    chat = getattr(message, "chat", None)
    return chat is not None and chat.type == ChatType.PRIVATE


def _private_callback_filter(_, __, callback_query):
    chat = getattr(getattr(callback_query, "message", None), "chat", None)
    return chat is not None and chat.type == ChatType.PRIVATE


private_message_filter = filters.create(_private_message_filter)
private_callback_filter = filters.create(_private_callback_filter)


def _message_command(message) -> str:
    """Return the lowercase command name without slash or @bot suffix."""
    text = (getattr(message, "text", None) or getattr(message, "caption", None) or "")
    text = text.lstrip()
    if not text.startswith("/"):
        return ""
    name = text[1:].split(None, 1)[0] if len(text) > 1 else ""
    return name.split("@", 1)[0].lower()


def _allowed_during_maintenance(message) -> bool:
    """True for the few commands that stay usable in maintenance mode."""
    return _message_command(message) in MAINTENANCE_ALLOWED_COMMANDS


@app.on_message(private_message_filter, group=-4)
async def bot_access_message_guard(client, message):
    """When access is OFF, block every non-owner in PM but keep /random and /search."""
    touch_user(getattr(message, "from_user", None))
    if BOT_ACCESS_ENABLED:
        return
    user = getattr(message, "from_user", None)
    if user is not None and user.id == OWNER_ID:
        return
    if getattr(message, "service", None):
        return
    if _allowed_during_maintenance(message):
        return
    try:
        await message.reply_text(
            MAINTENANCE_TEXT,
            reply_markup=maintenance_keyboard(),
            parse_mode=ParseMode.HTML,
        )
    except Exception as e:
        logger.warning(f"Could not send maintenance notice: {e}")
    raise StopPropagation


@app.on_callback_query(private_callback_filter, group=-4)
async def bot_access_callback_guard(client, callback_query):
    """When access is OFF, block non-owner buttons but keep search pagination."""
    touch_user(getattr(callback_query, "from_user", None))
    if BOT_ACCESS_ENABLED:
        return
    user = getattr(callback_query, "from_user", None)
    if user is not None and user.id == OWNER_ID:
        return
    data = getattr(callback_query, "data", None) or ""
    if data.startswith(MAINTENANCE_ALLOWED_CALLBACK_PREFIXES):
        return
    try:
        await callback_query.answer(
            "Bot is under maintenance, please be patient.",
            show_alert=True,
        )
    except Exception as e:
        logger.warning(f"Could not answer maintenance callback: {e}")
    raise StopPropagation


@app.on_message(filters.command("access"))
async def access_cmd(client, message):
    if not _require_owner(message):
        return
    await message.reply_text(
        access_status_text(),
        reply_markup=build_access_keyboard(),
        parse_mode=ParseMode.HTML,
    )


@app.on_callback_query(filters.regex(r"^access:(on|off)$"))
async def access_callback(client, callback_query):
    if callback_query.from_user.id != OWNER_ID:
        await callback_query.answer("Owner only.", show_alert=True)
        return
    enabled = callback_query.data.endswith(":on")
    set_bot_access(enabled)
    await callback_query.answer(
        f"Bot access is now {'ON' if enabled else 'OFF'}."
    )
    try:
        await callback_query.message.edit_text(
            access_status_text(),
            reply_markup=build_access_keyboard(),
            parse_mode=ParseMode.HTML,
        )
    except Exception as e:
        logger.warning(f"Could not update access message: {e}")


# ---------------------------------------------------------------------------
# Broadcast composer
# ---------------------------------------------------------------------------
BROADCAST_TTL = 30 * 60
BROADCAST_DELAY = 0.05
BROADCAST_MAX_BUTTONS = 100
BROADCAST_MAX_PER_ROW = 3
BROADCAST_TEXT_LIMIT = 4096

BROADCAST_STYLES = {
    "blue": ButtonStyle.PRIMARY,
    "primary": ButtonStyle.PRIMARY,
    "green": ButtonStyle.SUCCESS,
    "success": ButtonStyle.SUCCESS,
    "red": ButtonStyle.DANGER,
    "danger": ButtonStyle.DANGER,
    "default": None,
    "none": None,
}

broadcast_sessions = {}
broadcast_by_owner = {}
broadcast_log_cache = {}
broadcast_log_anchor = {}
broadcast_log_extras = {}

BROADCAST_CAPTION_LIMIT = 1024


async def broadcast_replace_menu(client, session, text, reply_markup=None,
                                 parse_mode=ParseMode.HTML):
    """Post the new composer step, then delete the previous one.

    Sending first keeps the composer usable if Telegram rejects the new text.
    """
    old = session.get("menu_message")
    try:
        message = await client.send_message(
            session["chat_id"], text,
            reply_markup=reply_markup,
            parse_mode=parse_mode,
        )
    except Exception as e:
        logger.warning(f"Could not send broadcast message: {e}")
        return None
    session["menu_message"] = message
    if old is not None and old is not message:
        try:
            await old.delete()
        except Exception:
            pass
    return message


def broadcast_format_label(parse_mode):
    return "Markdown" if parse_mode == "markdown" else "HTML"


def broadcast_media_label(media_type):
    return {
        "photo": "Photo",
        "video": "Video",
    }.get(media_type, "Text")


def broadcast_parse_mode(session):
    if session.get("parse_mode") == "markdown":
        return ParseMode.MARKDOWN
    return ParseMode.HTML


def broadcast_audience_label(audience):
    return {
        "all": "All users",
        "premium": "Premium users",
        "free": "Free users",
        "custom": "Custom IDs",
    }.get(audience, "Not selected")


def broadcast_cancel_keyboard(token):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "❌ Cancel",
            callback_data=f"bc:{token}:cancel",
            style=ButtonStyle.DANGER,
        )
    ]])


def broadcast_audience_keyboard(token, parse_mode):
    html_style = (
        ButtonStyle.SUCCESS if parse_mode == "html" else ButtonStyle.PRIMARY
    )
    md_style = (
        ButtonStyle.SUCCESS if parse_mode == "markdown" else ButtonStyle.PRIMARY
    )
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "👥 All users", callback_data=f"bc:{token}:aud:all",
                style=ButtonStyle.PRIMARY,
            ),
            InlineKeyboardButton(
                "⭐ Premium", callback_data=f"bc:{token}:aud:premium",
                style=ButtonStyle.PRIMARY,
            ),
            InlineKeyboardButton(
                "🆓 Free", callback_data=f"bc:{token}:aud:free",
                style=ButtonStyle.PRIMARY,
            ),
        ],
        [
            InlineKeyboardButton(
                "✏️ Custom IDs", callback_data=f"bc:{token}:aud:custom",
                style=ButtonStyle.PRIMARY,
            ),
        ],
        [
            InlineKeyboardButton(
                "HTML", callback_data=f"bc:{token}:fmt:html",
                style=html_style,
            ),
            InlineKeyboardButton(
                "Markdown", callback_data=f"bc:{token}:fmt:markdown",
                style=md_style,
            ),
        ],
        [
            InlineKeyboardButton(
                "❌ Cancel", callback_data=f"bc:{token}:cancel",
                style=ButtonStyle.DANGER,
            ),
        ],
    ])


def broadcast_preview_keyboard(token, count):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                f"✅ Send to {count:,} users",
                callback_data=f"bc:{token}:send",
                style=ButtonStyle.SUCCESS,
            ),
        ],
        [
            InlineKeyboardButton(
                "✏️ Edit text", callback_data=f"bc:{token}:edittext",
                style=ButtonStyle.PRIMARY,
            ),
            InlineKeyboardButton(
                "🖼 Edit media", callback_data=f"bc:{token}:editmedia",
                style=ButtonStyle.PRIMARY,
            ),
        ],
        [
            InlineKeyboardButton(
                "🔘 Edit buttons", callback_data=f"bc:{token}:editbtn",
                style=ButtonStyle.PRIMARY,
            ),
            InlineKeyboardButton(
                "👥 Change audience", callback_data=f"bc:{token}:audmenu",
                style=ButtonStyle.PRIMARY,
            ),
        ],
        [
            InlineKeyboardButton(
                "❌ Cancel", callback_data=f"bc:{token}:cancel",
                style=ButtonStyle.DANGER,
            ),
        ],
    ])


def broadcast_media_keyboard(token, media_type=None):
    photo_style = (
        ButtonStyle.SUCCESS if media_type == "photo" else ButtonStyle.PRIMARY
    )
    video_style = (
        ButtonStyle.SUCCESS if media_type == "video" else ButtonStyle.PRIMARY
    )
    skip_label = "🗑 Remove media" if media_type else "⏭ Skip media"
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "🖼 Photo", callback_data=f"bc:{token}:media:photo",
                style=photo_style,
            ),
            InlineKeyboardButton(
                "🎬 Video", callback_data=f"bc:{token}:media:video",
                style=video_style,
            ),
        ],
        [
            InlineKeyboardButton(
                skip_label, callback_data=f"bc:{token}:media:skip",
                style=ButtonStyle.PRIMARY,
            ),
        ],
        [
            InlineKeyboardButton(
                "❌ Cancel", callback_data=f"bc:{token}:cancel",
                style=ButtonStyle.DANGER,
            ),
        ],
    ])


def broadcast_buttons_from_rows(rows):
    keyboard = []
    for row in rows or []:
        keyboard_row = []
        for item in row:
            kwargs = {"text": item["text"], "url": item["url"]}
            style = BROADCAST_STYLES.get(item.get("color"))
            if style is not None:
                kwargs["style"] = style
            keyboard_row.append(InlineKeyboardButton(**kwargs))
        if keyboard_row:
            keyboard.append(keyboard_row)
    return InlineKeyboardMarkup(keyboard) if keyboard else None


def _split_broadcast_button(segment):
    for sep in (" — ", " – ", " - "):
        if sep in segment:
            title, url = segment.rsplit(sep, 1)
            if url.strip().startswith(("http://", "https://", "tg://")):
                return title.strip(), url.strip()
    match = re.match(r"^(.*?)\s*[—–]\s*(\S+)$", segment)
    if match and match.group(2).startswith(("http://", "https://", "tg://")):
        return match.group(1).strip(), match.group(2).strip()
    return None, None


def parse_broadcast_buttons(text):
    """Parse ControllerBot-style URL buttons with optional ::colour tags."""
    rows = []
    errors = []
    total = 0

    for line_no, raw_line in enumerate((text or "").splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue
        segments = re.split(r"\s*\|\s*", line)
        if len(segments) > BROADCAST_MAX_PER_ROW:
            errors.append(
                f"Line {line_no}: max {BROADCAST_MAX_PER_ROW} buttons per row."
            )
            continue

        row = []
        for segment in segments:
            segment = segment.strip()
            if not segment:
                errors.append(f"Line {line_no}: empty button.")
                continue

            color = "default"
            color_match = re.search(r"\s*::\s*([A-Za-z]+)\s*$", segment)
            if color_match:
                color = color_match.group(1).lower()
                if color not in BROADCAST_STYLES:
                    errors.append(
                        f"Line {line_no}: unknown colour '{color}'. "
                        "Use blue, green, red or default."
                    )
                    continue
                segment = segment[:color_match.start()].rstrip()

            title, url = _split_broadcast_button(segment)
            if not title or not url:
                errors.append(
                    f"Line {line_no}: use 'Button title — https://example.com'."
                )
                continue
            if len(title) > 64:
                errors.append(
                    f"Line {line_no}: button text must be 64 characters or fewer."
                )
                continue

            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https", "tg"):
                errors.append(
                    f"Line {line_no}: URL must start with http://, https:// or tg://."
                )
                continue
            if parsed.scheme in ("http", "https") and not parsed.netloc:
                errors.append(f"Line {line_no}: invalid URL.")
                continue

            total += 1
            row.append({"text": title, "url": url, "color": color})

        if row:
            rows.append(row)

    if total > BROADCAST_MAX_BUTTONS:
        errors.append(f"Maximum {BROADCAST_MAX_BUTTONS} buttons allowed.")
    if errors:
        return None, errors
    return rows, []


def broadcast_menu_text(parse_mode):
    return (
        "📣 <b>Broadcast composer</b>\n\n"
        "Choose the audience and text format.\n"
        "You can add a photo or video in the next step.\n"
        f"Format: <b>{broadcast_format_label(parse_mode)}</b>\n\n"
        "You can cancel at any step."
    )


def broadcast_audience_prompt(session):
    if session.get("parse_mode") == "markdown":
        formatting = (
            "Markdown: <code>*bold*</code>, <code>_italic_</code>, "
            "<code>__underline__</code>, <code>~~strike~~</code>, "
            "<code>`code`</code>, <code>```pre```</code>, "
            "<code>[label](https://example.com)</code>."
        )
    else:
        formatting = (
            "HTML tags: <code>&lt;b&gt;</code>, <code>&lt;i&gt;</code>, "
            "<code>&lt;u&gt;</code>, <code>&lt;s&gt;</code>, "
            "<code>&lt;a href=\"...\"&gt;</code>, <code>&lt;code&gt;</code>, "
            "<code>&lt;pre&gt;</code>, <code>&lt;blockquote&gt;</code>, "
            "<code>&lt;tg-spoiler&gt;</code>."
        )
    media_type = session.get("media_type")
    if media_type:
        media_line = (
            f"Media: <b>{broadcast_media_label(media_type)}</b> "
            f"(caption limit {BROADCAST_CAPTION_LIMIT:,} characters)\n"
            "Send the caption, or /skip to send the media without a caption."
        )
    else:
        media_line = "Send the text as your next message."
    return (
        "📝 <b>Send the message text</b>\n\n"
        f"Audience: <b>{broadcast_audience_label(session['audience'])}</b> "
        f"({session.get('target_count', 0):,})\n"
        f"Format: <b>{broadcast_format_label(session['parse_mode'])}</b>\n"
        f"{media_line}\n\n"
        f"{formatting}"
    )


def broadcast_media_prompt(session):
    media_type = session.get("media_type")
    if media_type:
        current = f"Current media: <b>{broadcast_media_label(media_type)}</b>\n\n"
        skip_line = "Press Remove media to send without media."
    else:
        current = "No media attached yet.\n\n"
        skip_line = "Press Skip to send a text-only broadcast."
    return (
        "🖼 <b>Attach photo or video?</b>\n\n"
        f"{current}"
        "Tap Photo or Video, then send the file in this chat. "
        "Send it as a photo or video, not as a file.\n"
        "It will be reused for every recipient.\n\n"
        f"{skip_line}"
    )


def broadcast_buttons_prompt(session):
    return (
        "🔘 <b>Send the buttons</b>\n\n"
        "ControllerBot format:\n"
        "<code>Title — https://example.com</code>\n"
        "<code>Title — https://example.com :: green</code>\n"
        "<code>Title — https://example.com :: blue | "
        "Second — https://example.com :: red</code>\n\n"
        "One line = one row. Use <code>|</code> for buttons in the same "
        f"row (max {BROADCAST_MAX_PER_ROW}).\n"
        "Colours: <code>blue</code>, <code>green</code>, "
        "<code>red</code>, <code>default</code>.\n"
        "No colour tag means the default (uncoloured) button.\n\n"
        "Send the buttons, or press Skip."
    )


def broadcast_custom_prompt(session):
    return (
        "✏️ <b>Send custom user IDs</b>\n\n"
        "Separate IDs with commas, spaces or new lines.\n"
        "Example:\n"
        "<code>123456789, 987654321</code>"
    )


def broadcast_preview_text(session):
    button_count = sum(len(row) for row in (session.get("buttons") or []))
    return (
        "✅ <b>Preview ready</b>\n\n"
        f"Audience: <b>{broadcast_audience_label(session['audience'])}</b>\n"
        f"Recipients: <b>{session.get('target_count', 0):,}</b>\n"
        f"Format: <b>{broadcast_format_label(session['parse_mode'])}</b>\n"
        f"Media: <b>{broadcast_media_label(session.get('media_type'))}</b>\n"
        f"Buttons: <b>{button_count}</b>\n\n"
        "Tap Send to start the broadcast."
    )


async def close_broadcast_session(token, client=None, notify=False,
                                  delete_messages=True):
    session = broadcast_sessions.pop(token, None)
    if not session:
        return
    broadcast_by_owner.pop(session["owner_id"], None)
    if delete_messages:
        for key in ("preview_message", "menu_message"):
            msg = session.get(key)
            if msg is None:
                continue
            try:
                await msg.delete()
            except Exception:
                pass
    if notify:
        sender = client or app
        try:
            await sender.send_message(
                session["chat_id"], "❌ Broadcast cancelled."
            )
        except Exception as e:
            logger.warning(f"Could not send broadcast cancellation notice: {e}")


async def get_broadcast_session(owner_id, client=None):
    token = broadcast_by_owner.get(owner_id)
    if not token:
        return None
    session = broadcast_sessions.get(token)
    if not session:
        broadcast_by_owner.pop(owner_id, None)
        return None
    if (
        session.get("stage") != "sending"
        and time.time() - session.get("last_activity", 0) >= BROADCAST_TTL
    ):
        await close_broadcast_session(token, client=client)
        return None
    return session


async def broadcast_session_sweeper():
    while True:
        try:
            now = time.time()
            for token, session in list(broadcast_sessions.items()):
                if session.get("stage") == "sending":
                    continue
                if now - session.get("last_activity", now) >= BROADCAST_TTL:
                    await close_broadcast_session(token)
        except Exception as e:
            logger.exception(f"Broadcast session sweeper failed: {e}")
        await asyncio.sleep(60)


async def show_broadcast_audience_menu(client, session):
    session["stage"] = "audience"
    session["last_activity"] = time.time()
    await broadcast_replace_menu(
        client, session,
        broadcast_menu_text(session["parse_mode"]),
        reply_markup=broadcast_audience_keyboard(
            session["token"], session["parse_mode"]
        ),
        parse_mode=ParseMode.HTML,
    )


async def prompt_broadcast_media(client, session):
    session["stage"] = "media"
    session["last_activity"] = time.time()
    await broadcast_replace_menu(
        client, session,
        broadcast_media_prompt(session),
        reply_markup=broadcast_media_keyboard(
            session["token"], session.get("media_type")
        ),
        parse_mode=ParseMode.HTML,
    )


async def prompt_broadcast_text(client, session):
    session["stage"] = "text"
    session["last_activity"] = time.time()
    await broadcast_replace_menu(
        client, session,
        broadcast_audience_prompt(session),
        reply_markup=broadcast_cancel_keyboard(session["token"]),
        parse_mode=ParseMode.HTML,
    )


async def prompt_broadcast_buttons(client, session):
    session["stage"] = "buttons"
    session["last_activity"] = time.time()
    await broadcast_replace_menu(
        client, session,
        broadcast_buttons_prompt(session),
        reply_markup=InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "➡️ Skip buttons",
                    callback_data=f"bc:{session['token']}:skipbtn",
                    style=ButtonStyle.PRIMARY,
                )
            ],
            [
                InlineKeyboardButton(
                    "❌ Cancel",
                    callback_data=f"bc:{session['token']}:cancel",
                    style=ButtonStyle.DANGER,
                )
            ],
        ]),
        parse_mode=ParseMode.HTML,
    )


async def prompt_broadcast_custom_ids(client, session):
    session["stage"] = "custom_ids"
    session["last_activity"] = time.time()
    await broadcast_replace_menu(
        client, session,
        broadcast_custom_prompt(session),
        reply_markup=broadcast_cancel_keyboard(session["token"]),
        parse_mode=ParseMode.HTML,
    )


async def send_broadcast_preview(client, session):
    old_preview = session.get("preview_message")
    if old_preview is not None:
        try:
            await old_preview.delete()
        except Exception:
            pass
    session["preview_message"] = None
    media_type = session.get("media_type")
    media_file_id = session.get("media_file_id")
    text = session.get("text") or ""
    try:
        if media_type == "photo":
            preview = await client.send_photo(
                session["chat_id"], media_file_id,
                caption=text or None,
                parse_mode=broadcast_parse_mode(session) if text else None,
                reply_markup=broadcast_buttons_from_rows(
                    session.get("buttons") or []
                ),
            )
        elif media_type == "video":
            preview = await client.send_video(
                session["chat_id"], media_file_id,
                caption=text or None,
                parse_mode=broadcast_parse_mode(session) if text else None,
                reply_markup=broadcast_buttons_from_rows(
                    session.get("buttons") or []
                ),
            )
        else:
            preview = await client.send_message(
                session["chat_id"],
                text,
                parse_mode=broadcast_parse_mode(session),
                reply_markup=broadcast_buttons_from_rows(
                    session.get("buttons") or []
                ),
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        session["preview_message"] = preview
        return True, None
    except Exception as e:
        return False, str(e)


async def show_broadcast_preview_controls(client, session):
    if not session.get("target_ids"):
        await show_broadcast_audience_menu(client, session)
        return
    session["stage"] = "preview"
    session["last_activity"] = time.time()
    await broadcast_replace_menu(
        client, session,
        broadcast_preview_text(session),
        reply_markup=broadcast_preview_keyboard(
            session["token"], session.get("target_count", 0)
        ),
        parse_mode=ParseMode.HTML,
    )


async def continue_after_audience(client, session):
    """Resume the composer after an audience is chosen or changed."""
    if (
        session.get("after_audience") == "preview"
        and session.get("text") is not None
    ):
        ok, error = await send_broadcast_preview(client, session)
        if not ok:
            await broadcast_replace_menu(
                client, session,
                "⚠️ Telegram rejected the preview.\n\n"
                f"<code>{escape(str(error)[:900])}</code>\n\n"
                "Send the text again to fix it.",
                reply_markup=broadcast_cancel_keyboard(session["token"]),
                parse_mode=ParseMode.HTML,
            )
            return
        await show_broadcast_preview_controls(client, session)
        return
    session["after_media"] = "text"
    await prompt_broadcast_media(client, session)


async def handle_broadcast_text(client, session, text):
    media_type = session.get("media_type")
    stripped = (text or "").strip()
    if not stripped and not media_type:
        await broadcast_replace_menu(
            client, session,
            "⚠️ The message text cannot be empty.\n\n"
            + broadcast_audience_prompt(session),
            reply_markup=broadcast_cancel_keyboard(session["token"]),
            parse_mode=ParseMode.HTML,
        )
        return
    limit = BROADCAST_CAPTION_LIMIT if media_type else BROADCAST_TEXT_LIMIT
    if len(text or "") > limit:
        label = "caption" if media_type else "message"
        await broadcast_replace_menu(
            client, session,
            f"⚠️ Telegram allows at most {limit:,} characters "
            f"per {label}. Your text has {len(text):,}.\n\n"
            + broadcast_audience_prompt(session),
            reply_markup=broadcast_cancel_keyboard(session["token"]),
            parse_mode=ParseMode.HTML,
        )
        return

    session["text"] = text or ""
    session["last_activity"] = time.time()
    ok, error = await send_broadcast_preview(client, session)
    if not ok:
        await broadcast_replace_menu(
            client, session,
            "⚠️ Telegram rejected the preview.\n\n"
            f"<code>{escape(str(error)[:900])}</code>\n\n"
            "Fix the formatting and send the text again.",
            reply_markup=broadcast_cancel_keyboard(session["token"]),
            parse_mode=ParseMode.HTML,
        )
        return

    if session.get("after_text") == "preview":
        await show_broadcast_preview_controls(client, session)
    else:
        await prompt_broadcast_buttons(client, session)


async def handle_broadcast_buttons(client, session, text):
    stripped = (text or "").strip()
    if stripped.lower() in ("/skip", "skip"):
        rows = []
    else:
        rows, errors = parse_broadcast_buttons(text)
        if errors:
            error_text = "\n".join(f"• {escape(str(err))}" for err in errors[:8])
            await broadcast_replace_menu(
                client, session,
                "⚠️ <b>Button format errors</b>\n\n"
                f"{error_text}\n\n" + broadcast_buttons_prompt(session),
                reply_markup=InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton(
                            "➡️ Skip buttons",
                            callback_data=f"bc:{session['token']}:skipbtn",
                            style=ButtonStyle.PRIMARY,
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            "❌ Cancel",
                            callback_data=f"bc:{session['token']}:cancel",
                            style=ButtonStyle.DANGER,
                        )
                    ],
                ]),
                parse_mode=ParseMode.HTML,
            )
            return

    session["buttons"] = rows
    session["last_activity"] = time.time()
    ok, error = await send_broadcast_preview(client, session)
    if not ok:
        await broadcast_replace_menu(
            client, session,
            "⚠️ Telegram rejected the preview.\n\n"
            f"<code>{escape(str(error)[:900])}</code>\n\n"
            "Fix the buttons and send them again.",
            reply_markup=broadcast_cancel_keyboard(session["token"]),
            parse_mode=ParseMode.HTML,
        )
        return
    await show_broadcast_preview_controls(client, session)


async def handle_broadcast_media(client, message, session):
    expected = session.get("pending_media_type")
    if not expected:
        if message.photo:
            expected = "photo"
        elif message.video:
            expected = "video"
        else:
            return
    if expected == "photo":
        if not message.photo:
            await message.reply_text(
                "Send a photo, or use the buttons above to skip."
            )
            return
        file_id = message.photo.file_id
    else:
        if not message.video:
            await message.reply_text(
                "Send a video, or use the buttons above to skip."
            )
            return
        file_id = message.video.file_id

    session["media_type"] = expected
    session["media_file_id"] = file_id
    session["pending_media_type"] = None
    session["last_activity"] = time.time()
    try:
        await message.delete()
    except Exception:
        pass

    if session.get("after_media") == "preview":
        ok, error = await send_broadcast_preview(client, session)
        if not ok:
            await broadcast_replace_menu(
                client, session,
                "⚠️ Telegram rejected the preview.\n\n"
                f"<code>{escape(str(error)[:900])}</code>\n\n"
                "Try another file or change the text.",
                reply_markup=broadcast_media_keyboard(
                    session["token"], session.get("media_type")
                ),
                parse_mode=ParseMode.HTML,
            )
            return
        await show_broadcast_preview_controls(client, session)
    else:
        await prompt_broadcast_text(client, session)


async def skip_broadcast_media(client, session):
    session["media_type"] = None
    session["media_file_id"] = None
    session["pending_media_type"] = None
    session["last_activity"] = time.time()
    if session.get("after_media") == "preview":
        ok, error = await send_broadcast_preview(client, session)
        if not ok:
            await broadcast_replace_menu(
                client, session,
                "⚠️ Telegram rejected the preview.\n\n"
                f"<code>{escape(str(error)[:900])}</code>\n\n"
                "Try another file or change the text.",
                reply_markup=broadcast_media_keyboard(session["token"]),
                parse_mode=ParseMode.HTML,
            )
            return
        await show_broadcast_preview_controls(client, session)
    else:
        await prompt_broadcast_text(client, session)


async def handle_broadcast_custom_ids(client, session, text):
    ids = []
    invalid = []
    for part in re.split(r"[\s,]+", (text or "").strip()):
        if not part:
            continue
        try:
            uid = int(part)
        except ValueError:
            invalid.append(part)
            continue
        if uid <= 0:
            invalid.append(part)
        else:
            ids.append(uid)

    ids = sorted(set(ids))
    if invalid:
        await broadcast_replace_menu(
            client, session,
            "⚠️ Invalid user IDs: "
            f"<code>{escape(', '.join(invalid[:10]))}</code>\n\n"
            + broadcast_custom_prompt(session),
            reply_markup=broadcast_cancel_keyboard(session["token"]),
            parse_mode=ParseMode.HTML,
        )
        return
    if not ids:
        await broadcast_replace_menu(
            client, session,
            "⚠️ No valid user IDs found.\n\n" + broadcast_custom_prompt(session),
            reply_markup=broadcast_cancel_keyboard(session["token"]),
            parse_mode=ParseMode.HTML,
        )
        return

    session["audience"] = "custom"
    session["custom_ids"] = ids
    session["target_ids"] = ids
    session["target_count"] = len(ids)
    await continue_after_audience(client, session)


def create_broadcast_record(session):
    if broadcasts_col is None:
        return
    try:
        broadcasts_col.insert_one({
            "_id": session["token"],
            "owner_id": session["owner_id"],
            "text": session.get("text"),
            "parse_mode": session.get("parse_mode"),
            "media_type": session.get("media_type"),
            "media_file_id": session.get("media_file_id"),
            "buttons": session.get("buttons") or [],
            "audience": session.get("audience"),
            "total": session.get("target_count", 0),
            "sent": 0,
            "blocked": 0,
            "failed": 0,
            "status": "sending",
            "created_at": utcnow(),
        })
    except Exception as e:
        logger.warning(f"Could not create broadcast record: {e}")


def finish_broadcast_record(token, status, job):
    if broadcasts_col is None:
        return
    try:
        broadcasts_col.update_one(
            {"_id": token},
            {"$set": {
                "status": status,
                "sent": job.get("sent", 0),
                "blocked": job.get("blocked", 0),
                "failed": job.get("failed", 0),
                "processed": job.get("processed", 0),
                "sent_ids": job.get("sent_ids") or [],
                "blocked_ids": job.get("blocked_ids") or [],
                "failed_ids": job.get("failed_ids") or [],
                "failed_errors": job.get("failed_errors") or {},
                "user_info": job.get("user_info") or {},
                "text_preview": job.get("text_preview") or "",
                "elapsed_seconds": job.get("elapsed_seconds", 0),
                "finished_at": utcnow(),
            }},
        )
    except Exception as e:
        logger.warning(f"Could not update broadcast record: {e}")


def broadcast_elapsed_text(seconds):
    minutes, seconds = divmod(max(0, int(seconds or 0)), 60)
    return f"{minutes}m {seconds}s"


def broadcast_log_text_preview(text, limit=160):
    plain = re.sub(r"<[^>]+>", "", str(text or ""))
    plain = re.sub(r"\s+", " ", plain).strip()
    if len(plain) > limit:
        plain = plain[:limit - 1] + "…"
    return plain


async def resolve_broadcast_user_info(client, ids):
    """Resolve usernames/names for the broadcast audit lists."""
    unique = sorted({
        uid for uid in ids
        if isinstance(uid, int) or (isinstance(uid, str) and uid.isdigit())
    })
    unique = [int(uid) for uid in unique]
    info = {}
    if users_col is not None and unique:
        try:
            docs = users_col.find(
                {"user_id": {"$in": unique}},
                {"user_id": 1, "username": 1, "first_name": 1},
            )
            for doc in docs:
                uid = doc.get("user_id")
                if isinstance(uid, int):
                    info[str(uid)] = {
                        "username": doc.get("username"),
                        "first_name": doc.get("first_name"),
                    }
        except Exception as e:
            logger.warning(f"Could not load broadcast user info: {e}")

    missing = [
        uid for uid in unique
        if not (info.get(str(uid)) or {}).get("username")
    ]
    for start in range(0, len(missing), 200):
        chunk = missing[start:start + 200]
        try:
            users = await telegram_call_with_flood_retry(
                lambda chunk=chunk: client.get_users(chunk),
                f"resolving {len(chunk)} broadcast users",
            )
        except Exception as e:
            logger.warning(
                f"Could not resolve {len(chunk)} broadcast users: {e}"
            )
            continue
        if not isinstance(users, list):
            users = [users]
        for user in users:
            uid = getattr(user, "id", None)
            if not uid:
                continue
            info[str(uid)] = {
                "username": getattr(user, "username", None),
                "first_name": getattr(user, "first_name", None),
            }
    return info


def broadcast_log_user_line(uid, info, error=None):
    info = info or {}
    username = info.get("username")
    first_name = (info.get("first_name") or "").strip()
    if username:
        label = f"@{escape(str(username))}"
    elif first_name:
        label = escape(first_name)
    else:
        label = "User"
    line = (
        f'• <a href="tg://user?id={int(uid)}">{label}</a> '
        f"— <code>{int(uid)}</code>"
    )
    if error:
        short = re.sub(r"\s+", " ", str(error)).strip()[:80]
        if short:
            line += f" — <i>{escape(short)}</i>"
    return line


def _broadcast_log_count(data, category):
    """Per-user list length, falling back to the stored summary count.

    Broadcasts sent before per-user logging existed have counts but no IDs.
    """
    ids = data.get(f"{category}_ids") or []
    if ids:
        return len(ids)
    return max(0, int(data.get(category) or 0))


def broadcast_log_summary_text(data):
    cancelled = data.get("status") == "cancelled"
    title = (
        "⏹ <b>Broadcast cancelled</b>"
        if cancelled else
        "✅ <b>Broadcast finished</b>"
    )
    preview = data.get("text") or ""
    if not preview:
        preview = "(media only)" if data.get("media_type") else "(no text)"
    media = data.get("media_type")
    media_line = (
        f"\n🖼 <b>Media:</b> {broadcast_media_label(media)}"
        if media else ""
    )
    return (
        f"{title}\n\n"
        f"📝 <b>Message:</b> <i>{escape(preview)}</i>\n"
        f"👥 <b>Audience:</b> "
        f"{broadcast_audience_label(data.get('audience'))} "
        f"({data.get('total', 0):,}){media_line}\n\n"
        f"✅ <b>Sent:</b> {_broadcast_log_count(data, 'sent'):,}\n"
        f"🚫 <b>Blocked:</b> {_broadcast_log_count(data, 'blocked'):,}\n"
        f"❌ <b>Failed:</b> {_broadcast_log_count(data, 'failed'):,}\n"
        f"⏱ <b>Time:</b> {broadcast_elapsed_text(data.get('elapsed'))}\n\n"
        "Tap a button to see the users."
    )


def broadcast_log_category_text(data, category):
    titles = {
        "sent": "✅ Successfully sent",
        "blocked": "🚫 Blocked",
        "failed": "❌ Failed",
    }
    ids = data.get(f"{category}_ids") or []
    count = _broadcast_log_count(data, category)
    lines = [
        f"📣 <b>Broadcast — {titles[category]}</b>",
        f"Users: <b>{count:,}</b>",
        "",
    ]
    if not ids:
        if count:
            lines.append(
                "Per-user details were not stored for this broadcast "
                "(it was sent before user-level logging was added)."
            )
        else:
            lines.append("No users in this category.")
        return "\n".join(lines)
    info = data.get("user_info") or {}
    errors = data.get("failed_errors") or {}
    for uid in ids:
        error = errors.get(str(uid)) if category == "failed" else None
        lines.append(broadcast_log_user_line(uid, info.get(str(uid)), error))
    return "\n".join(lines)


def broadcast_log_buttons(token, data):
    sent = _broadcast_log_count(data, "sent")
    blocked = _broadcast_log_count(data, "blocked")
    failed = _broadcast_log_count(data, "failed")
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                f"✅ Sent ({sent:,})",
                callback_data=f"bclog:{token}:sent",
                style=ButtonStyle.SUCCESS,
            ),
            InlineKeyboardButton(
                f"🚫 Blocked ({blocked:,})",
                callback_data=f"bclog:{token}:blocked",
                style=ButtonStyle.DANGER,
            ),
            InlineKeyboardButton(
                f"❌ Failed ({failed:,})",
                callback_data=f"bclog:{token}:failed",
                style=ButtonStyle.DANGER,
            ),
        ],
        [
            InlineKeyboardButton(
                "⬅️ Back",
                callback_data=f"bclog:{token}:summary",
                style=ButtonStyle.PRIMARY,
            ),
        ],
    ])


def split_broadcast_log_text(text, limit=3800):
    chunks = []
    current = []
    length = 0
    for line in (text or "").splitlines():
        if length + len(line) + 1 > limit and current:
            chunks.append("\n".join(current))
            current = []
            length = 0
        current.append(line)
        length += len(line) + 1
    if current:
        chunks.append("\n".join(current))
    return chunks or [""]


def build_broadcast_log_data(token, session, job, status, elapsed):
    return {
        "token": token,
        "status": status,
        "audience": session.get("audience"),
        "total": session.get("target_count", 0),
        "sent": job.get("sent", 0),
        "blocked": job.get("blocked", 0),
        "failed": job.get("failed", 0),
        "sent_ids": list(job.get("sent_ids") or []),
        "blocked_ids": list(job.get("blocked_ids") or []),
        "failed_ids": list(job.get("failed_ids") or []),
        "failed_errors": dict(job.get("failed_errors") or {}),
        "user_info": dict(job.get("user_info") or {}),
        "text": job.get("text_preview") or "",
        "media_type": session.get("media_type"),
        "elapsed": elapsed,
    }


def cache_broadcast_log(token, data):
    broadcast_log_cache[token] = data
    while len(broadcast_log_cache) > 100:
        broadcast_log_cache.pop(next(iter(broadcast_log_cache)))


async def load_broadcast_log(token):
    if broadcasts_col is None:
        return None
    try:
        doc = await asyncio.to_thread(
            broadcasts_col.find_one, {"_id": token}
        )
    except Exception as e:
        logger.warning(f"Could not load broadcast log {token}: {e}")
        return None
    if not doc:
        return None
    return {
        "token": token,
        "status": doc.get("status"),
        "audience": doc.get("audience"),
        "total": doc.get("total", 0),
        "sent": doc.get("sent", 0),
        "blocked": doc.get("blocked", 0),
        "failed": doc.get("failed", 0),
        "sent_ids": doc.get("sent_ids") or [],
        "blocked_ids": doc.get("blocked_ids") or [],
        "failed_ids": doc.get("failed_ids") or [],
        "failed_errors": doc.get("failed_errors") or {},
        "user_info": doc.get("user_info") or {},
        "text": doc.get("text_preview") or "",
        "media_type": doc.get("media_type"),
        "elapsed": doc.get("elapsed_seconds", 0),
    }


async def clear_broadcast_log_extras(client, token):
    ids = broadcast_log_extras.pop(token, [])
    if not ids:
        return
    try:
        await client.delete_messages(LINK_LOG_ID, ids)
    except Exception as e:
        logger.warning(f"Could not delete broadcast log extras: {e}")


async def send_broadcast_log_summary(client, token, data):
    if LINK_LOG_ID is None:
        return
    text = broadcast_log_summary_text(data)
    keyboard = broadcast_log_buttons(token, data)
    try:
        message = await telegram_call_with_flood_retry(
            lambda: client.send_message(
                LINK_LOG_ID,
                text,
                parse_mode=ParseMode.HTML,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
                reply_markup=keyboard,
            ),
            "sending the broadcast summary log",
        )
        message_id = getattr(message, "id", None)
        if message_id:
            broadcast_log_anchor[token] = message_id
    except Exception as e:
        logger.warning(f"Could not send broadcast summary log: {e}")


async def render_broadcast_log_view(client, callback_query, token, data, view):
    if view == "summary":
        text = broadcast_log_summary_text(data)
    else:
        text = broadcast_log_category_text(data, view)
    keyboard = broadcast_log_buttons(token, data)
    chunks = split_broadcast_log_text(text)

    await clear_broadcast_log_extras(client, token)

    candidates = []
    anchor = broadcast_log_anchor.get(token)
    clicked_id = getattr(
        getattr(callback_query, "message", None), "id", None
    )
    for candidate in (anchor, clicked_id):
        if candidate and candidate not in candidates:
            candidates.append(candidate)

    target_id = None
    edited = False
    for candidate in candidates:
        try:
            await telegram_call_with_flood_retry(
                lambda candidate=candidate: client.edit_message_text(
                    LINK_LOG_ID,
                    candidate,
                    chunks[0],
                    parse_mode=ParseMode.HTML,
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                    reply_markup=keyboard,
                ),
                "editing the broadcast summary log",
            )
            target_id = candidate
            edited = True
            break
        except MessageNotModified:
            target_id = candidate
            edited = True
            break
        except Exception as e:
            logger.warning(
                f"Could not edit broadcast summary log {candidate}: {e}"
            )

    if not edited:
        message = await telegram_call_with_flood_retry(
            lambda: client.send_message(
                LINK_LOG_ID,
                chunks[0],
                parse_mode=ParseMode.HTML,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
                reply_markup=keyboard,
            ),
            "sending the broadcast summary log",
        )
        target_id = getattr(message, "id", None)
    if target_id:
        broadcast_log_anchor[token] = target_id

    extras = []
    for chunk in chunks[1:]:
        try:
            message = await telegram_call_with_flood_retry(
                lambda chunk=chunk: client.send_message(
                    LINK_LOG_ID,
                    chunk,
                    parse_mode=ParseMode.HTML,
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                    reply_markup=keyboard,
                ),
                "sending broadcast log details",
            )
            message_id = getattr(message, "id", None)
            if message_id:
                extras.append(message_id)
        except Exception as e:
            logger.warning(f"Could not send broadcast log details: {e}")
    if extras:
        broadcast_log_extras[token] = extras


async def update_broadcast_progress(client, session, job):
    total = session.get("target_count", 0)
    processed = job.get("processed", 0)
    text = (
        "📤 <b>Broadcasting…</b>\n\n"
        f"Sent: <b>{job.get('sent', 0):,}</b> / {total:,}\n"
        f"Blocked: {job.get('blocked', 0):,}\n"
        f"Failed: {job.get('failed', 0):,}\n"
        f"Remaining: {max(0, total - processed):,}"
    )
    await broadcast_replace_menu(
        client, session,
        text,
        reply_markup=broadcast_cancel_keyboard(session["token"]),
        parse_mode=ParseMode.HTML,
    )


async def broadcast_worker(client, token):
    session = broadcast_sessions.get(token)
    if not session:
        return
    job = session.get("job") or {}
    targets = list(session.get("target_ids") or [])
    total = len(targets)
    parse_mode = broadcast_parse_mode(session)
    keyboard = broadcast_buttons_from_rows(session.get("buttons") or [])
    text = session.get("text") or ""
    media_type = session.get("media_type")
    media_file_id = session.get("media_file_id")
    started = time.time()
    last_update = 0.0

    for index, uid in enumerate(targets, 1):
        if job.get("cancelled"):
            break
        if media_type == "photo":
            operation = lambda uid=uid: client.send_photo(
                uid, media_file_id,
                caption=text or None,
                parse_mode=parse_mode if text else None,
                reply_markup=keyboard,
            )
        elif media_type == "video":
            operation = lambda uid=uid: client.send_video(
                uid, media_file_id,
                caption=text or None,
                parse_mode=parse_mode if text else None,
                reply_markup=keyboard,
            )
        else:
            operation = lambda uid=uid: client.send_message(
                uid,
                text,
                parse_mode=parse_mode,
                reply_markup=keyboard,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        try:
            await telegram_call_with_flood_retry(
                operation,
                f"broadcasting to {uid}",
                paced=bool(media_type),
            )
            job["sent"] = job.get("sent", 0) + 1
            job.setdefault("sent_ids", []).append(uid)
        except (UserIsBlocked, InputUserDeactivated, PeerIdInvalid):
            job["blocked"] = job.get("blocked", 0) + 1
            job.setdefault("blocked_ids", []).append(uid)
            await asyncio.to_thread(mark_user_blocked, uid)
        except Exception as e:
            job["failed"] = job.get("failed", 0) + 1
            job.setdefault("failed_ids", []).append(uid)
            job.setdefault("failed_errors", {})[str(uid)] = str(e)[:120]
            if job["failed"] <= 5:
                logger.warning(f"Broadcast send to {uid} failed: {e}")
        job["processed"] = index

        now = time.time()
        if index % 20 == 0 or now - last_update >= 3:
            last_update = now
            await update_broadcast_progress(client, session, job)
        await asyncio.sleep(BROADCAST_DELAY)

    cancelled = bool(job.get("cancelled"))
    status = "cancelled" if cancelled else "completed"
    elapsed = max(0, int(time.time() - started))
    minutes, seconds = divmod(elapsed, 60)
    title = "⏹ <b>Broadcast cancelled</b>" if cancelled else "✅ <b>Broadcast finished</b>"
    summary = (
        f"{title}\n\n"
        f"Sent: <b>{job.get('sent', 0):,}</b>\n"
        f"Blocked: {job.get('blocked', 0):,}\n"
        f"Failed: {job.get('failed', 0):,}\n"
        f"Processed: {job.get('processed', 0):,} / {total:,}\n"
        f"Time: {minutes}m {seconds}s"
    )
    await broadcast_replace_menu(
        client, session, summary, parse_mode=ParseMode.HTML
    )

    all_ids = list(dict.fromkeys(
        (job.get("sent_ids") or [])
        + (job.get("blocked_ids") or [])
        + (job.get("failed_ids") or [])
    ))
    job["user_info"] = await resolve_broadcast_user_info(client, all_ids)
    job["text_preview"] = broadcast_log_text_preview(session.get("text"))
    job["elapsed_seconds"] = elapsed

    log_data = build_broadcast_log_data(
        token, session, job, status, elapsed
    )
    cache_broadcast_log(token, log_data)
    await asyncio.to_thread(finish_broadcast_record, token, status, job)
    await send_broadcast_log_summary(client, token, log_data)

    broadcast_sessions.pop(token, None)
    broadcast_by_owner.pop(session["owner_id"], None)


async def start_broadcast_job(client, session):
    session["target_count"] = len(session.get("target_ids") or [])
    session["stage"] = "sending"
    session["job"] = {
        "cancelled": False,
        "sent": 0,
        "blocked": 0,
        "failed": 0,
        "processed": 0,
        "sent_ids": [],
        "blocked_ids": [],
        "failed_ids": [],
        "failed_errors": {},
    }
    session["last_activity"] = time.time()
    preview = session.get("preview_message")
    if preview is not None:
        try:
            await preview.delete()
        except Exception:
            pass
        session["preview_message"] = None
    await asyncio.to_thread(create_broadcast_record, session)
    await update_broadcast_progress(client, session, session["job"])
    asyncio.create_task(broadcast_worker(client, session["token"]))


@app.on_message(filters.command("broadcast"))
async def broadcast_command(client: Client, message: Message):
    if not _require_owner(message):
        await message.reply_text("Owner only.")
        return
    if users_col is None:
        await message.reply_text(
            "MongoDB is not configured, so broadcasting is unavailable."
        )
        return
    existing = await get_broadcast_session(OWNER_ID, client=client)
    if existing:
        if existing.get("stage") == "sending":
            await message.reply_text(
                "A broadcast is already running. Cancel it first."
            )
        else:
            await message.reply_text(
                "You already have a broadcast draft open. Use /cancel to discard it."
            )
        return

    await asyncio.to_thread(backfill_user_registry)
    token = secrets.token_hex(4)
    menu = await message.reply_text(
        broadcast_menu_text("html"),
        reply_markup=broadcast_audience_keyboard(token, "html"),
        parse_mode=ParseMode.HTML,
    )
    session = {
        "token": token,
        "owner_id": OWNER_ID,
        "chat_id": message.chat.id,
        "stage": "audience",
        "parse_mode": "html",
        "audience": None,
        "custom_ids": [],
        "target_ids": [],
        "target_count": 0,
        "text": None,
        "media_type": None,
        "media_file_id": None,
        "pending_media_type": None,
        "after_media": "text",
        "after_audience": "media",
        "buttons": None,
        "after_text": "buttons",
        "menu_message": menu,
        "preview_message": None,
        "job": None,
        "created_at": time.time(),
        "last_activity": time.time(),
    }
    broadcast_sessions[token] = session
    broadcast_by_owner[OWNER_ID] = token


@app.on_message(private_message_filter & filters.text, group=-3)
async def broadcast_input(client: Client, message: Message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return
    session = await get_broadcast_session(OWNER_ID, client=client)
    if not session:
        return
    text = message.text or ""

    if text.startswith("/"):
        command = text.split()[0].split("@")[0].lower()
        if command == "/cancel":
            if session.get("stage") == "sending":
                job = session.get("job")
                if job:
                    job["cancelled"] = True
                await message.reply_text("Stopping the broadcast…")
            else:
                await close_broadcast_session(
                    session["token"], client=client, notify=True
                )
            raise StopPropagation
        if command == "/skip" and session.get("stage") == "buttons":
            await handle_broadcast_buttons(client, session, "")
            raise StopPropagation
        if command == "/skip" and session.get("stage") == "text":
            await handle_broadcast_text(client, session, "")
            raise StopPropagation
        if command == "/skip" and session.get("stage") == "media":
            await skip_broadcast_media(client, session)
            raise StopPropagation
        if command == "/broadcast":
            await message.reply_text(
                "Finish or cancel the current broadcast first."
            )
            raise StopPropagation
        return

    session["last_activity"] = time.time()
    if session.get("stage") == "text":
        await handle_broadcast_text(client, session, text)
    elif session.get("stage") == "buttons":
        await handle_broadcast_buttons(client, session, text)
    elif session.get("stage") == "custom_ids":
        await handle_broadcast_custom_ids(client, session, text)
    elif session.get("stage") == "media":
        await message.reply_text(
            "Send a photo or video, or use the buttons above to skip."
        )
    elif session.get("stage") == "sending":
        await message.reply_text(
            "This broadcast is still running. Use the Cancel button to stop it."
        )
    elif session.get("stage") == "preview":
        await message.reply_text(
            "Use the buttons above to send, edit or cancel this broadcast."
        )
    else:
        await message.reply_text(
            "Choose an audience using the buttons above."
        )
    raise StopPropagation


@app.on_message(private_message_filter & (filters.photo | filters.video),
                group=-3)
async def broadcast_media_input(client: Client, message: Message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return
    session = await get_broadcast_session(OWNER_ID, client=client)
    if not session or session.get("stage") != "media":
        return
    await handle_broadcast_media(client, message, session)
    raise StopPropagation


@app.on_callback_query(filters.regex(r"^bc:"))
async def broadcast_callback(client: Client, callback_query):
    if (
        not callback_query.from_user
        or callback_query.from_user.id != OWNER_ID
    ):
        await callback_query.answer("Owner only.", show_alert=True)
        return

    parts = (callback_query.data or "").split(":")
    if len(parts) < 3:
        await callback_query.answer("Invalid broadcast action.", show_alert=True)
        return
    token, action = parts[1], parts[2]
    session = broadcast_sessions.get(token)
    if not session:
        await callback_query.answer(
            "This broadcast draft has expired.", show_alert=True
        )
        return
    if session.get("owner_id") != callback_query.from_user.id:
        await callback_query.answer("Owner only.", show_alert=True)
        return
    if (
        session.get("stage") != "sending"
        and time.time() - session.get("last_activity", 0) >= BROADCAST_TTL
    ):
        await close_broadcast_session(token, client=client)
        await callback_query.answer(
            "This broadcast draft has expired.", show_alert=True
        )
        return
    session["last_activity"] = time.time()

    if action == "cancel":
        if session.get("stage") == "sending":
            job = session.get("job")
            if job:
                job["cancelled"] = True
            await broadcast_replace_menu(
                client, session,
                "⏹ Cancelling broadcast…", parse_mode=None,
            )
            await callback_query.answer("Stopping…")
        else:
            await close_broadcast_session(
                token, client=client, notify=True
            )
            await callback_query.answer("Broadcast cancelled.")
        return

    if action == "fmt" and len(parts) >= 4:
        mode = parts[3]
        if mode not in ("html", "markdown"):
            await callback_query.answer("Invalid format.", show_alert=True)
            return
        session["parse_mode"] = mode
        await show_broadcast_audience_menu(client, session)
        await callback_query.answer(
            f"Format: {broadcast_format_label(mode)}"
        )
        return

    if action == "aud" and len(parts) >= 4:
        audience = parts[3]
        if audience not in ("all", "premium", "free", "custom"):
            await callback_query.answer("Invalid audience.", show_alert=True)
            return
        if audience == "custom":
            session["audience"] = "custom"
            await prompt_broadcast_custom_ids(client, session)
            await callback_query.answer()
            return
        ids = await asyncio.to_thread(
            collect_broadcast_audience, audience
        )
        if not ids:
            await callback_query.answer(
                "No users found for this audience.", show_alert=True
            )
            return
        session["audience"] = audience
        session["target_ids"] = ids
        session["target_count"] = len(ids)
        await continue_after_audience(client, session)
        await callback_query.answer()
        return

    if action == "audmenu":
        session["after_audience"] = "preview"
        await show_broadcast_audience_menu(client, session)
        await callback_query.answer()
        return

    if action == "edittext":
        session["after_text"] = "preview"
        await prompt_broadcast_text(client, session)
        await callback_query.answer()
        return

    if action == "editmedia":
        session["after_media"] = "preview"
        session["pending_media_type"] = None
        await prompt_broadcast_media(client, session)
        await callback_query.answer()
        return

    if action == "media" and len(parts) >= 4:
        choice = parts[3]
        if choice == "skip":
            await skip_broadcast_media(client, session)
            await callback_query.answer("Media skipped.")
            return
        if choice not in ("photo", "video"):
            await callback_query.answer("Invalid media type.", show_alert=True)
            return
        session["pending_media_type"] = choice
        session["stage"] = "media"
        await broadcast_replace_menu(
            client, session,
            f"📤 <b>Send the {broadcast_media_label(choice).lower()}</b>\n\n"
            "It will be reused for every recipient.\n"
            "Press Skip to send without media.",
            reply_markup=broadcast_media_keyboard(
                session["token"], session.get("media_type")
            ),
            parse_mode=ParseMode.HTML,
        )
        await callback_query.answer(f"Send a {choice}.")
        return

    if action == "editbtn":
        await prompt_broadcast_buttons(client, session)
        await callback_query.answer()
        return

    if action == "skipbtn":
        if session.get("stage") != "buttons":
            await callback_query.answer("Nothing to skip.", show_alert=True)
            return
        await handle_broadcast_buttons(client, session, "")
        await callback_query.answer("Buttons skipped.")
        return

    if action == "send":
        if session.get("stage") != "preview":
            await callback_query.answer(
                "The preview is not ready yet.", show_alert=True
            )
            return
        if session.get("audience") != "custom":
            ids = await asyncio.to_thread(
                collect_broadcast_audience, session.get("audience")
            )
            if not ids:
                await callback_query.answer(
                    "No users found for this audience.", show_alert=True
                )
                return
            session["target_ids"] = ids
        session["target_count"] = len(session.get("target_ids") or [])
        if not session["target_count"]:
            await callback_query.answer(
                "No recipients selected.", show_alert=True
            )
            return
        await start_broadcast_job(client, session)
        await callback_query.answer("Broadcast started.")
        return

    await callback_query.answer("Unknown broadcast action.", show_alert=True)


@app.on_callback_query(filters.regex(r"^bclog:"))
async def broadcast_log_callback(client: Client, callback_query):
    if (
        not callback_query.from_user
        or callback_query.from_user.id != OWNER_ID
    ):
        await callback_query.answer("Owner only.", show_alert=True)
        return

    parts = (callback_query.data or "").split(":")
    if len(parts) < 3:
        await callback_query.answer("Invalid summary action.", show_alert=True)
        return
    token, view = parts[1], parts[2]
    if view not in ("summary", "sent", "blocked", "failed"):
        await callback_query.answer("Unknown view.", show_alert=True)
        return

    data = broadcast_log_cache.get(token)
    if data is None:
        data = await load_broadcast_log(token)
    if not data:
        await callback_query.answer(
            "This broadcast summary has expired.", show_alert=True
        )
        return

    await callback_query.answer()
    await render_broadcast_log_view(
        client, callback_query, token, data, view
    )


async def handle_add_subscription(client, message, args):
    if not _require_owner(message):
        return
    if db is None:
        await message.reply_text("MongoDB not configured.")
        return
    if not args:
        await message.reply_text("Usage: /add USER_ID")
        return
    try:
        target_id = int(args[0])
    except ValueError:
        await message.reply_text("Invalid user ID.")
        return

    event, record = await grant_monthly_subscription(client, target_id, OWNER_ID)
    if event == "permanent":
        await message.reply_text("This user already has permanent dump access.")
        return

    expires = format_ist(record.get("expires_at"))
    snapshot = _snapshot_or_record(None, record)
    labels = {
        "activated": "Subscription activated",
        "renewed": "Subscription renewed",
        "reactivated": "Subscription reactivated",
    }
    await message.reply_text(
        f"✅ {labels.get(event, 'Subscription updated')} for "
        f"<a href='tg://user?id={target_id}'>{escape(str(snapshot.get('name') or 'Unknown'))}</a>\n"
        f"Expires: {expires}",
        parse_mode=ParseMode.HTML,
    )
    await _notify_access_user(
        client, target_id,
        "⭐ Jet Premium activated!\n\n"
        f"Your unlimited downloads, folders, /random and /search are active until {expires}.",
    )
    await send_premium_log(
        client,
        _access_audit_text(
            f"🟢 <b>{labels.get(event, 'Subscription updated')}</b>",
            target_id, snapshot, "Monthly subscription (30 days)",
            record.get("expires_at"), OWNER_ID,
        ),
    )


async def handle_add_dump(client, message, args):
    if not _require_owner(message):
        return
    if db is None:
        await message.reply_text("MongoDB not configured.")
        return
    if not args:
        await message.reply_text("Usage: /adddump USER_ID")
        return
    try:
        target_id = int(args[0])
    except ValueError:
        await message.reply_text("Invalid user ID.")
        return

    event, record = await grant_dump_access(client, target_id, OWNER_ID)
    if event == "already_permanent":
        await message.reply_text("This user already has permanent dump access.")
        return

    snapshot = _snapshot_or_record(None, record)
    await message.reply_text(
        f"💾 Permanent dump access granted to "
        f"<a href='tg://user?id={target_id}'>{escape(str(snapshot.get('name') or 'Unknown'))}</a>.",
        parse_mode=ParseMode.HTML,
    )
    await _notify_access_user(
        client, target_id,
        "💾 Permanent dump access activated!\n\n"
        "You now have permanent access to the dump channel, unlimited TeraBox "
        "downloads, folder downloads, /random and /search.",
    )
    await send_premium_log(
        client,
        _access_audit_text(
            "💾 <b>Permanent dump access granted</b>",
            target_id, snapshot, "Permanent dump access", None, OWNER_ID,
        ),
    )


async def handle_remove_premium(client, message, args):
    if not _require_owner(message):
        return
    if db is None:
        await message.reply_text("MongoDB not configured.")
        return
    if not args:
        await message.reply_text("Usage: /remove USER_ID")
        return
    try:
        target_id = int(args[0])
    except ValueError:
        await message.reply_text("Invalid user ID.")
        return

    record = get_premium_record(target_id)
    if not record:
        await message.reply_text("No premium record found for this user.")
        return

    snapshot = _snapshot_or_record(None, record)
    premium_col.delete_one({"user_id": target_id})
    await message.reply_text(
        f"🗑 Premium record removed for "
        f"<a href='tg://user?id={target_id}'>{escape(str(snapshot.get('name') or 'Unknown'))}</a>.",
        parse_mode=ParseMode.HTML,
    )
    await _notify_access_user(
        client, target_id,
        "Your Jet Premium access has been removed. Send /subscribe to see the plans.",
    )
    await send_premium_log(
        client,
        _access_audit_text(
            "🔴 <b>Premium record removed</b>",
            target_id, snapshot,
            "Permanent" if record_is_permanent(record) else "Monthly subscription",
            record.get("expires_at"), OWNER_ID,
        ),
    )


def _user_info_entry(target_id, snapshot, record, status):
    username = snapshot.get("username")
    username_text = f"@{escape(username)}" if username else "N/A"
    dc_id = snapshot.get("dc_id")
    first_joined = (
        record.get("first_joined_at")
        or record.get("added_at")
    )
    period_start = record.get("period_started_at") or record.get("added_at")
    permanent = record_is_permanent(record)
    plan = "Permanent dump access" if permanent else "Monthly subscription"
    expires = "Never" if permanent else format_ist(record.get("expires_at"))
    remaining = "Never" if permanent else format_remaining(record.get("expires_at"))
    return (
        f"👤 <b>{escape(str(snapshot.get('name') or 'Unknown'))}</b>\n"
        f"🔗 {username_text}\n"
        f"🆔 <code>{target_id}</code>\n"
        f"📡 DC: {dc_id if dc_id else 'N/A'}\n"
        f"💎 Plan: {plan}\n"
        f"📅 DOJ: {format_ist(first_joined)}\n"
        f"🔁 Period start: {format_ist(period_start)}\n"
        f"⏳ Expires: {expires}\n"
        f"⌛ Remaining: {remaining}\n"
        f"📌 Status: {status}"
    )


async def handle_user_info(client, message, args=None):
    if not _require_owner(message):
        return
    if db is None:
        await message.reply_text("MongoDB not configured.")
        return

    records = list(premium_col.find({}))
    if not records:
        await message.reply_text("No premium users yet.")
        return

    permanent = []
    active = []
    expired = []
    now = utcnow()

    for record in records:
        target_id = record.get("user_id")
        if target_id is None:
            continue
        snapshot = user_snapshot_from_record(record)
        if not snapshot.get("name") or snapshot.get("name") == "Unknown":
            snapshot = _snapshot_or_record(
                await fetch_user_snapshot(client, target_id), record
            )
        if record_is_permanent(record):
            permanent.append((target_id, snapshot, record))
            continue
        expiry = to_utc(record.get("expires_at"))
        if expiry and expiry > now:
            active.append((target_id, snapshot, record))
        else:
            expired.append((target_id, snapshot, record))

    active.sort(key=lambda item: to_utc(item[2].get("expires_at")) or now)
    expired.sort(key=lambda item: to_utc(item[2].get("expires_at")) or now)

    bot_username = client.me.username if client.me else ""
    remove_hint = (
        f"\nTo remove: /remove@{bot_username} USER_ID"
        if bot_username else ""
    )

    text = (
        "📊 <b>Premium Information</b>\n\n"
        f"Permanent: {len(permanent)} | Active: {len(active)} | Expired: {len(expired)}\n"
        f"Updated: {format_ist(now)}"
    )

    if permanent:
        text += "\n\n💾 <b>Permanent dump users</b>"
        for target_id, snapshot, record in permanent:
            text += "\n\n" + _user_info_entry(
                target_id, snapshot, record, "Permanent"
            )

    if active:
        text += "\n\n⭐ <b>Active monthly subscriptions</b>"
        for target_id, snapshot, record in active:
            text += "\n\n" + _user_info_entry(
                target_id, snapshot, record, "Active"
            )

    if expired:
        text += "\n\n⌛ <b>Expired records — not removed</b>"
        for target_id, snapshot, record in expired:
            text += "\n\n" + _user_info_entry(
                target_id, snapshot, record, "Expired — awaiting removal"
            )
        text += f"\n\n{remove_hint}" if remove_hint else ""

    await send_long_html(client, message.chat.id, text)


async def handle_my_status(client, message):
    if not message.from_user:
        return
    user_id = message.from_user.id
    if user_id == OWNER_ID:
        await message.reply_text(
            "👑 Owner access: unlimited downloads, folders, /random and /search."
        )
        return

    state = premium_state(user_id)
    limits = remaining_daily_usage(user_id)

    if state["permanent"]:
        plan_line = "💾 Permanent dump access"
        expiry_line = "Expires: Never"
        access_line = "Downloads: Unlimited | Folders: Unlimited | /random: Unlimited | /search: Unlimited"
    elif state["active"]:
        plan_line = "⭐ Monthly subscription"
        expiry_line = f"Expires: {format_ist(state['expires_at'])}"
        access_line = "Downloads: Unlimited | Folders: Unlimited | /random: Unlimited | /search: Unlimited"
    else:
        plan_line = "🆓 Free tier"
        expiry_line = "Expires: N/A"
        access_line = (
            f"Downloads: {limits['terabox']}/{FREE_DAILY_TERABOX} left | "
            f"/random: {limits['random']}/{FREE_DAILY_RANDOM} left | "
            f"/search: {limits['search']}/{FREE_DAILY_SEARCH} left | "
            f"Folders: {limits['folder']}/{FREE_DAILY_FOLDERS} left "
            f"(max {FREE_FOLDER_MAX_FILES} files)"
        )

    await message.reply_text(
        "👤 <b>Your Jet Premium status</b>\n\n"
        f"Plan: {plan_line}\n"
        f"{expiry_line}\n"
        f"{access_line}\n\n"
        f"Daily limits reset in {time_until_reset()} (12:00 AM IST).\n"
        "Use /subscribe to unlock unlimited access.",
        parse_mode=ParseMode.HTML,
        reply_markup=build_upgrade_keyboard() if not state["active"] else None,
    )


@app.on_message(filters.command("add"))
async def add_premium(client: Client, message: Message):
    await handle_add_subscription(client, message, message.command[1:])


@app.on_message(filters.command("adddump"))
async def add_dump(client: Client, message: Message):
    await handle_add_dump(client, message, message.command[1:])


@app.on_message(filters.command("remove"))
async def remove_premium(client: Client, message: Message):
    await handle_remove_premium(client, message, message.command[1:])


@app.on_message(filters.command("user_info"))
async def user_info_command(client: Client, message: Message):
    # Works in PM and in the audit chat (the audit chat guard handles the
    # latter before this handler is reached).
    await handle_user_info(client, message, message.command[1:])


@app.on_message(filters.command("list"))
async def list_premium(client: Client, message: Message):
    # Owner-only alias kept for convenience outside the log chat.
    if message.chat.id == PREMIUM_INFO_ID:
        return
    await handle_user_info(client, message)


@app.on_message(filters.command(["subscribe", "plans"]))
async def subscribe_command(client: Client, message: Message):
    await message.reply_text(
        PLANS_CAPTION,
        reply_markup=build_upgrade_keyboard(),
        parse_mode=None,
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )


@app.on_message(filters.command("mystatus"))
async def my_status_command(client: Client, message: Message):
    await handle_my_status(client, message)


@app.on_callback_query(filters.regex(r"^plans:"))
async def plans_callback(client: Client, callback_query):
    action = callback_query.data.split(":", 1)[1]
    chat_id = callback_query.message.chat.id

    if action == "dump":
        if not os.path.exists(DUMP_DONATION_IMAGE):
            await callback_query.answer("Payment information is unavailable.", show_alert=True)
            return
        await callback_query.answer("Opening permanent plan...")
        await client.send_photo(
            chat_id, DUMP_DONATION_IMAGE,
            caption=DUMP_OFFER_CAPTION,
            reply_markup=build_dump_payment_keyboard(callback_query.from_user.id),
            parse_mode=None,
        )
        return

    if action == "sub":
        upi_path = DUMP_QR_FILES["upi"]
        if not os.path.exists(upi_path):
            await callback_query.answer("Payment information is unavailable.", show_alert=True)
            return
        await callback_query.answer("Opening monthly plan...")
        await client.send_photo(
            chat_id, upi_path,
            caption=MONTHLY_CAPTION,
            reply_markup=build_plan_back_keyboard(),
            parse_mode=None,
        )
        return

    if action == "menu":
        await callback_query.answer()
        await client.send_message(
            chat_id, PLANS_CAPTION,
            reply_markup=build_upgrade_keyboard(),
            parse_mode=None,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
        return

    await callback_query.answer("Unknown plan.", show_alert=True)

async def premium_expiry_monitor():
    await asyncio.sleep(20)
    while True:
        try:
            if premium_col is not None:
                now = utcnow()
                expired = list(premium_col.find({
                    "plan": "bot_monthly",
                    "expires_at": {"$lte": now},
                    "expiry_notified_at": None,
                }))
                for record in expired:
                    target_id = record.get("user_id")
                    if target_id is None:
                        continue
                    snapshot = _snapshot_or_record(None, record)
                    bot_username = app.me.username if app.me else ""
                    remove_command = (
                        f"/remove@{bot_username} {target_id}"
                        if bot_username else f"/remove {target_id}"
                    )
                    text = (
                        "🔴 <b>Subscription ended</b>\n\n"
                        f"<code>{target_id}</code> "
                        f"({escape(str(snapshot.get('name') or 'Unknown'))}) "
                        "sub has just ended, Should i remove them?\n\n"
                        f"Expired: {format_ist(record.get('expires_at'))}\n"
                        "The record was <b>not</b> removed.\n"
                        f"<code>{escape(remove_command)}</code>"
                    )
                    if await send_premium_log(app, text):
                        premium_col.update_one(
                            {"_id": record["_id"]},
                            {"$set": {"expiry_notified_at": now}},
                        )
                        logger.info(f"Premium expiry notified for {target_id}")
        except Exception as e:
            logger.exception(f"Premium expiry monitor failed: {e}")
        await asyncio.sleep(300)


def _update_chat(update):
    chat = getattr(update, "chat", None)
    if chat is None:
        chat = getattr(getattr(update, "message", None), "chat", None)
    return chat


def _is_audit_chat(chat):
    return (
        PREMIUM_INFO_ID is not None
        and chat is not None
        and chat.id == PREMIUM_INFO_ID
    )


def _audit_chat_filter(_, __, update):
    return _is_audit_chat(_update_chat(update))


def _other_group_message_filter(_, __, message):
    chat = getattr(message, "chat", None)
    if chat is None or chat.type == ChatType.PRIVATE:
        return False
    return not _is_audit_chat(chat)


def _other_group_callback_filter(_, __, callback_query):
    chat = getattr(getattr(callback_query, "message", None), "chat", None)
    if chat is None or chat.type == ChatType.PRIVATE:
        return False
    return not _is_audit_chat(chat)


audit_chat_filter = filters.create(_audit_chat_filter)
other_group_message_filter = filters.create(_other_group_message_filter)
other_group_callback_filter = filters.create(_other_group_callback_filter)


def _is_broadcast_log_callback(callback_query):
    """True for the Sent/Blocked/Failed buttons on a broadcast summary.

    Those summaries live in the link-log chat (a group), so the group guards
    would otherwise stop the callback before the ``bclog:`` handler runs.
    """
    data = getattr(callback_query, "data", "") or ""
    if not data.startswith("bclog:"):
        return False
    chat = getattr(getattr(callback_query, "message", None), "chat", None)
    return (
        LINK_LOG_ID is not None
        and chat is not None
        and chat.id == LINK_LOG_ID
    )


# The bot only works in PM. The audit chat is the sole exception and answers
# only the owner's /user_info. Every other group is completely silent.
@app.on_message(audit_chat_filter, group=-3)
async def audit_chat_guard(client, message):
    try:
        if (
            message.from_user
            and message.from_user.id == OWNER_ID
            and message.text
        ):
            parsed = parse_addressed_command(
                message.text,
                client.me.username if client.me else None,
            )
            if parsed and parsed[0] == "user_info":
                await handle_user_info(client, message, parsed[1])
    except Exception as e:
        logger.exception(f"Audit chat guard failed: {e}")
    raise StopPropagation


@app.on_message(other_group_message_filter, group=-3)
async def group_silence_guard(client, message):
    raise StopPropagation


@app.on_callback_query(audit_chat_filter, group=-3)
async def audit_chat_callback_guard(client, callback_query):
    # Broadcast summaries are posted to the link-log chat; their category
    # buttons must reach the bclog handler in group 0 instead of being
    # silently swallowed by this guard.
    if _is_broadcast_log_callback(callback_query):
        return
    raise StopPropagation


@app.on_callback_query(other_group_callback_filter, group=-3)
async def group_callback_silence_guard(client, callback_query):
    if _is_broadcast_log_callback(callback_query):
        return
    raise StopPropagation


class TaskCancelled(Exception):
    """Raised when a user cancels an active download/upload job."""


class TaskControl:
    """Cancellation token for one link-processing job."""

    def __init__(self, user_id):
        self.token = secrets.token_hex(6)
        self.user_id = user_id
        self.cancelled = False
        self.finished = False
        self.downloads = []

    def check(self):
        if self.cancelled:
            raise TaskCancelled

    def check_upload(self):
        if self.cancelled:
            raise StopTransmission

    def _remove_download(self, download):
        try:
            aria2.remove([download])
        except Exception as e:
            logger.warning(f"Could not remove aria2 download after cancel: {e}")
        for file_info in getattr(download, "files", None) or []:
            path = getattr(file_info, "path", None)
            if not path:
                continue
            for candidate in (path, f"{path}.aria2"):
                try:
                    if os.path.exists(candidate):
                        os.remove(candidate)
                except Exception:
                    pass

    def register_download(self, download):
        self.downloads.append(download)
        if self.cancelled:
            self._remove_download(download)
            raise TaskCancelled

    def cancel(self):
        if self.cancelled or self.finished:
            return False
        self.cancelled = True
        for download in list(self.downloads):
            self._remove_download(download)
        return True


ACTIVE_TASKS = {}
STATUS_TASKS = {}


def build_cancel_keyboard(token):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "❌ Cancel",
            callback_data=f"ct:{token}",
            style=ButtonStyle.DANGER,
        )
    ]])


def register_task(task, status_message):
    ACTIVE_TASKS[task.token] = task
    STATUS_TASKS[(status_message.chat.id, status_message.id)] = task.token


def release_task(task, status_message=None):
    ACTIVE_TASKS.pop(task.token, None)
    if status_message is not None:
        STATUS_TASKS.pop((status_message.chat.id, status_message.id), None)
    task.finished = True


async def update_status_message(status_message, text):
    token = STATUS_TASKS.get((status_message.chat.id, status_message.id))
    task = ACTIVE_TASKS.get(token) if token else None
    try:
        if task is not None and not task.cancelled:
            await status_message.edit_text(
                text, reply_markup=build_cancel_keyboard(token)
            )
        else:
            await status_message.edit_text(text)
    except MessageNotModified:
        # Progress text often rounds to the same value on consecutive polls.
        # That is not an error and must not spam the log.
        pass
    except Exception as e:
        logger.error(f"Failed to update status message: {e}")


def folder_pages(session):
    return max(1, math.ceil(len(session["files"]) / FOLDER_PAGE_SIZE))


def files_size_text(files):
    total = 0
    for entry in files or []:
        try:
            total += int(entry.get("size_bytes") or 0)
        except (TypeError, ValueError):
            continue
    return format_size(total) if total else "Unknown"


def folder_menu_text(uid, session):
    info = session["info"]
    return (
        t(uid, "folder_ready_title") + "\n"
        + t(
            uid, "folder_ready_body",
            name=info.get("filename") or "Folder",
            count=len(session["files"]),
            size=files_size_text(session["files"]),
            mode=folder_mode_label(uid, session["mode"]),
        )
    )


def build_folder_menu_keyboard(token, uid):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(uid, "btn_select_files"),
                callback_data=f"fs:{token}:sel",
                style=ButtonStyle.PRIMARY,
            ),
            InlineKeyboardButton(
                t(uid, "btn_download_all"),
                callback_data=f"fs:{token}:all",
                style=ButtonStyle.SUCCESS,
            ),
        ],
        [
            InlineKeyboardButton(
                t(uid, "btn_cancel_folder"),
                callback_data=f"fs:{token}:cancel",
                style=ButtonStyle.DANGER,
            ),
        ],
    ])


def folder_selection_text(uid, session):
    return t(
        uid, "folder_select_title",
        page=session["page"] + 1,
        pages=folder_pages(session),
        selected=len(session["selected"]),
    )


def build_folder_files_keyboard(token, uid, session):
    files = session["files"]
    pages = folder_pages(session)
    page = min(max(session["page"], 0), pages - 1)
    session["page"] = page
    start = page * FOLDER_PAGE_SIZE
    rows = []
    for index in range(start, min(start + FOLDER_PAGE_SIZE, len(files))):
        entry = files[index]
        name = entry.get("filename") or f"File {index + 1}"
        mark = "✓" if index in session["selected"] else "✗"
        rows.append([
            InlineKeyboardButton(
                filename_button_text(f"{mark} {name}"),
                callback_data=f"fs:{token}:t:{index}",
                style=ButtonStyle.DEFAULT,
            )
        ])
    rows.append([
        InlineKeyboardButton(
            "◀",
            callback_data=f"fs:{token}:page:{page - 1}",
            style=ButtonStyle.PRIMARY,
        ),
        InlineKeyboardButton(
            "▶",
            callback_data=f"fs:{token}:page:{page + 1}",
            style=ButtonStyle.PRIMARY,
        ),
    ])
    rows.append([
        InlineKeyboardButton(
            t(uid, "btn_select_all"),
            callback_data=f"fs:{token}:allsel",
            style=ButtonStyle.PRIMARY,
        ),
        InlineKeyboardButton(
            t(uid, "btn_deselect_all"),
            callback_data=f"fs:{token}:none",
            style=ButtonStyle.PRIMARY,
        ),
    ])
    rows.append([
        InlineKeyboardButton(
            t(uid, "btn_download_now"),
            callback_data=f"fs:{token}:now",
            style=ButtonStyle.SUCCESS,
        )
    ])
    rows.append([
        InlineKeyboardButton(
            t(uid, "btn_close_folder"),
            callback_data=f"fs:{token}:close",
            style=ButtonStyle.DANGER,
        )
    ])
    return InlineKeyboardMarkup(rows)


async def close_folder_session(token, client=None, notify=False):
    session = folder_sessions.pop(token, None)
    if not session:
        return
    task = session.get("task")
    if task is not None and not task.finished:
        task.cancel()
        release_task(task, session.get("message"))
    for key in ("message", "link_message"):
        msg = session.get(key)
        if msg is None:
            continue
        try:
            await msg.delete()
        except Exception:
            pass
    if notify:
        sender = client or app
        try:
            await sender.send_message(
                session["chat_id"], t(session["user_id"], "folder_cancelled")
            )
        except Exception as e:
            logger.warning(f"Could not send folder cancellation notice: {e}")

    # Close the in-progress link-log entry: a menu that expired or was
    # superseded never produced a download, so it must not stay "In progress".
    log_message = session.get("log_message")
    if log_message is not None:
        info = session.get("info") or {}
        await send_link_log(
            client or app,
            session.get("user_id"),
            session.get("first_name"),
            session.get("url"),
            True,
            folder_size_text(info),
            False,
            filename=info.get("filename"),
            log_message=log_message,
        )


async def close_pending_folder_sessions(client, user_id):
    """Close menus still waiting for a choice when the user sends a new link."""
    for token, session in list(folder_sessions.items()):
        if session.get("user_id") == user_id:
            await close_folder_session(token, client=client)


async def folder_session_sweeper():
    while True:
        try:
            now = time.time()
            for token, session in list(folder_sessions.items()):
                if now - session.get("last_activity", now) >= FOLDER_SESSION_TTL:
                    await close_folder_session(token)
        except Exception as e:
            logger.exception(f"Folder session sweeper failed: {e}")
        await asyncio.sleep(60)


@app.on_callback_query(filters.regex(r"^fs:"))
async def folder_select_callback(client, callback_query):
    parts = callback_query.data.split(":")
    if len(parts) < 3:
        await callback_query.answer("Invalid folder action.", show_alert=True)
        return

    token, action = parts[1], parts[2]
    uid = callback_query.from_user.id
    session = folder_sessions.get(token)
    if session is None:
        await callback_query.answer(
            t(uid, "folder_session_expired"), show_alert=True
        )
        return
    if session["user_id"] != uid:
        await callback_query.answer(
            t(uid, "folder_not_yours"), show_alert=True
        )
        return
    if time.time() - session.get("last_activity", 0) >= FOLDER_SESSION_TTL:
        await close_folder_session(token, client=client)
        await callback_query.answer(
            t(uid, "folder_session_expired"), show_alert=True
        )
        return
    session["last_activity"] = time.time()

    if action == "noop":
        await callback_query.answer()
        return

    if action == "sel":
        session["page"] = 0
        await callback_query.message.edit_text(
            folder_selection_text(uid, session),
            reply_markup=build_folder_files_keyboard(token, uid, session),
            parse_mode=None,
        )
        await callback_query.answer()
        return

    if action == "page":
        if len(parts) != 4:
            await callback_query.answer(
                t(uid, "folder_invalid_action"), show_alert=True
            )
            return
        try:
            requested = int(parts[3])
        except ValueError:
            await callback_query.answer(
                t(uid, "folder_invalid_action"), show_alert=True
            )
            return
        pages = folder_pages(session)
        if requested < 0:
            await callback_query.answer(t(uid, "folder_first_page"))
            return
        if requested >= pages:
            await callback_query.answer(t(uid, "folder_last_page"))
            return
        session["page"] = requested
        await callback_query.message.edit_text(
            folder_selection_text(uid, session),
            reply_markup=build_folder_files_keyboard(token, uid, session),
            parse_mode=None,
        )
        await callback_query.answer()
        return

    if action == "t":
        if len(parts) != 4:
            await callback_query.answer(
                t(uid, "folder_invalid_action"), show_alert=True
            )
            return
        try:
            index = int(parts[3])
        except ValueError:
            await callback_query.answer(
                t(uid, "folder_invalid_action"), show_alert=True
            )
            return
        if not 0 <= index < len(session["files"]):
            await callback_query.answer(
                t(uid, "folder_invalid_action"), show_alert=True
            )
            return
        if index in session["selected"]:
            session["selected"].discard(index)
        else:
            session["selected"].add(index)
        await callback_query.message.edit_text(
            folder_selection_text(uid, session),
            reply_markup=build_folder_files_keyboard(token, uid, session),
            parse_mode=None,
        )
        await callback_query.answer()
        return

    if action == "allsel":
        session["selected"] = set(range(len(session["files"])))
        await callback_query.message.edit_text(
            folder_selection_text(uid, session),
            reply_markup=build_folder_files_keyboard(token, uid, session),
            parse_mode=None,
        )
        await callback_query.answer()
        return

    if action == "none":
        session["selected"].clear()
        await callback_query.message.edit_text(
            folder_selection_text(uid, session),
            reply_markup=build_folder_files_keyboard(token, uid, session),
            parse_mode=None,
        )
        await callback_query.answer()
        return

    if action == "now":
        selected = [session["files"][i] for i in sorted(session["selected"])]
        if not selected:
            await callback_query.answer(
                t(uid, "folder_no_selection"), show_alert=True
            )
            return
        await start_folder_download(client, callback_query, session, selected)
        return

    if action == "all":
        await start_folder_download(
            client, callback_query, session, list(session["files"])
        )
        return

    if action in ("cancel", "close"):
        await callback_query.answer(t(uid, "folder_cancelled"))
        await close_folder_session(token, client=client, notify=True)
        return

    await callback_query.answer(
        t(uid, "folder_invalid_action"), show_alert=True
    )


@app.on_callback_query(filters.regex(r"^ct:"))
async def cancel_task_callback(client, callback_query):
    token = callback_query.data.split(":", 1)[1]
    task = ACTIVE_TASKS.get(token)
    if task is None:
        await callback_query.answer(
            "This task has already finished.", show_alert=True
        )
        return
    if callback_query.from_user.id != task.user_id:
        await callback_query.answer("This is not your task.", show_alert=True)
        return
    if not task.cancel():
        await callback_query.answer("Already cancelling…")
        return
    await callback_query.answer("❌ Cancelling…")
    try:
        await callback_query.message.edit_text("❌ Cancelling…", parse_mode=None)
    except Exception:
        pass
    try:
        await callback_query.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass


VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".mov", ".webm", ".ts", ".m4v",
    ".flv", ".wmv", ".mpg", ".mpeg", ".3gp", ".vob", ".m2ts", ".mts",
}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
PHOTO_MAX_SIZE = 10 * 1024 * 1024


def is_video_file(path):
    return os.path.splitext(path)[1].lower() in VIDEO_EXTENSIONS


def is_image_file(path):
    return os.path.splitext(path)[1].lower() in IMAGE_EXTENSIONS


# The download API retries transient TeraBox challenges itself. This is a small
# safety net for quick failures (API restart, brief network blip): retry only
# when the failure is transient and the previous call failed fast, so we never
# stack another long wait on top of the API's own retry budget.
PREFLIGHT_RETRY_DELAYS = (5, 15)
PREFLIGHT_RETRY_MAX_API_SECONDS = 45


def _is_retryable_preflight(info):
    if not isinstance(info, dict):
        return False
    if info.get("retryable") is True:
        # The API's account breaker or hard hold already parked TeraBox. The
        # next attempt cannot succeed, so surface the message immediately
        # instead of adding 20s of local retries on top.
        if info.get("breaker") is True or info.get("hold") is True:
            return False
        try:
            if float(info.get("retry_after") or 0) > PREFLIGHT_RETRY_MAX_API_SECONDS:
                return False
        except (TypeError, ValueError):
            pass
        return True
    message = str(info.get("message") or "").lower()
    return any(
        hint in message
        for hint in (
            "verification right now",
            "temporarily",
            "try again",
            "too many request",
            "timed out",
            "timeout",
            "connection reset",
            "empty reply",
        )
    )


def fetch_link_info(url):
    """Ask the download API whether a Terabox link is a file or a folder."""
    last_info = None
    for attempt in range(len(PREFLIGHT_RETRY_DELAYS) + 1):
        started = time.monotonic()
        try:
            resp = requests.get(
                f"{DOWNLOAD_API}/api", params={"url": url}, timeout=300
            )
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, dict):
                data = {
                    "status": "error",
                    "message": "Invalid response from download API.",
                }
            info = data
        except Exception as e:
            logger.error(f"Link preflight failed for {url}: {e}")
            info = {"status": "error", "message": str(e)}

        last_info = info
        if info.get("status") == "success":
            return info
        if attempt >= len(PREFLIGHT_RETRY_DELAYS):
            return info
        if not _is_retryable_preflight(info):
            return info
        # The API already spent a long time retrying; do not multiply the wait.
        if time.monotonic() - started > PREFLIGHT_RETRY_MAX_API_SECONDS:
            return info

        delay = PREFLIGHT_RETRY_DELAYS[attempt]
        logger.info(
            f"Transient preflight failure for {url}; retrying in {delay}s "
            f"({attempt + 1}/{len(PREFLIGHT_RETRY_DELAYS)})"
        )
        time.sleep(delay)

    return last_info or {"status": "error", "message": "Preflight failed."}


def safe_relative_parts(name, fallback="file"):
    raw = (name or "").replace("\\", "/")
    parts = []
    for part in raw.split("/"):
        part = part.strip()
        if not part or part in (".", ".."):
            continue
        part = re.sub(r'[\x00-\x1f<>:"|?*]', "_", part)
        parts.append(part)
    return parts or [fallback]


def unique_relative_path(used, name, index):
    parts = safe_relative_parts(name, fallback=f"file_{index}")
    rel = os.path.join(*parts)
    if rel in used:
        base, ext = os.path.splitext(rel)
        counter = index
        while rel in used:
            counter += 1
            rel = f"{base}_{counter}{ext}"
    used.add(rel)
    return rel


def truncate_filename(name, limit=180):
    if len(name) <= limit:
        return name
    base, ext = os.path.splitext(name)
    keep = max(1, limit - len(ext))
    return base[:keep] + ext


# Progress edit intervals. Edits are per chat, so these stay well below
# Telegram's limits while still feeling responsive for short files.
DOWNLOAD_STATUS_INTERVAL = 5
UPLOAD_STATUS_INTERVAL = 10


def make_status_updater(status_message, interval=UPLOAD_STATUS_INTERVAL):
    state = {"last": 0.0}

    async def update(text):
        now = time.time()
        if now - state["last"] < interval:
            return
        state["last"] = now
        await update_status_message(status_message, text)

    async def force(text):
        state["last"] = time.time()
        await update_status_message(status_message, text)

    update.force = force
    return update


class UploadSpeedMeter:
    """Live upload rate for the part currently being sent.

    Telegram's progress callback reports cumulative bytes for one part only, so
    the meter resets whenever the byte count goes backwards (a new split part).
    The rate is measured over a short sliding window to smooth part-level
    jitter, and it deliberately ignores splitting, thumbnail and lock wait.
    """

    def __init__(self, window=5.0):
        self.window = window
        self.start = None
        self.last = 0
        self.samples = deque()

    def update(self, current, now=None):
        now = time.monotonic() if now is None else now

        if self.start is None or current < self.last:
            self.start = now
            self.samples.clear()

        self.last = current
        self.samples.append((now, current))
        while len(self.samples) > 2 and now - self.samples[0][0] > self.window:
            self.samples.popleft()

        # Wait for a second sample so the first status edit carries a real rate.
        if len(self.samples) < 2:
            return None, 0

        first_time, first_bytes = self.samples[0]
        window = now - first_time
        speed = (current - first_bytes) / window if window > 0 else 0
        return speed, int(now - self.start)


def build_caption(name, user_id, first_name, extra=None):
    head = f"✨ {escape(str(name))}\n"
    if extra:
        head += f"{escape(str(extra))}\n"
    return (
        head
        + f"👤 ʟᴇᴇᴄʜᴇᴅ ʙʏ : <a href='tg://user?id={user_id}'>{first_name}</a>\n"
        + f"📥 ᴜsᴇʀ ʟɪɴᴋ: tg://user?id={user_id}\n\n"
        + "[ᴘᴏᴡᴇʀᴇᴅ ʙʏ ᴊᴇᴛ-ᴍɪʀʀᴏʀ ❤️🚀](https://t.me/JetMirror)"
    )


async def fetch_custom_thumb(client, user_id):
    custom_thumb_id = get_user_setting(user_id, "thumbnail_file_id")
    if not custom_thumb_id:
        return None
    try:
        os.makedirs("downloads", exist_ok=True)
        return await client.download_media(
            custom_thumb_id,
            file_name=f"downloads/{user_id}_thumb_custom.jpg",
        )
    except Exception as e:
        logger.warning(f"Could not download custom thumbnail: {e}")
        return None


def add_aria2_download(url, out_dir=None, out_name=None):
    """Queue one download in aria2 and return its download object."""
    options = dict(DOWNLOAD_ARIA2_OPTIONS)
    if out_dir:
        options["dir"] = os.path.abspath(out_dir)
    if out_name:
        options["out"] = out_name
    return aria2.add_uris([url], options=options)


async def wait_for_aria2(download, url="", poll_interval=5, stuck_timeout=120,
                         task=None):
    """Wait for a queued aria2 download without blocking other downloads."""
    stuck_start = None
    while True:
        if task is not None:
            task.check()
        try:
            download.update()
        except Exception as e:
            if task is not None and task.cancelled:
                raise TaskCancelled from e
            logger.error(f"aria2 status check failed for {url}: {e}")
            return False
        if download.is_complete:
            return True

        status = str(getattr(download, "status", "")).lower()
        if status in ("error", "removed") or getattr(download, "has_failed", False):
            logger.error(
                f"aria2 reported failure for {url}: {getattr(download, 'error_message', '')}"
            )
            return False

        # Only flag a stall while aria2 is actually transferring this item;
        # queued (waiting) downloads legitimately report zero bytes.
        if (
            status == "active"
            and download.progress == 0
            and download.completed_length == 0
        ):
            if stuck_start is None:
                stuck_start = time.time()
            elif time.time() - stuck_start > stuck_timeout:
                logger.info(f"Download stuck at 0% for over {stuck_timeout}s, cancelling: {url}")
                try:
                    aria2.remove([download])
                except Exception:
                    pass
                return False
        else:
            stuck_start = None

        await asyncio.sleep(poll_interval)


def resolve_download_path(download, workdir):
    if not getattr(download, "files", None):
        return None
    path = download.files[0].path
    if not os.path.isabs(path):
        path = os.path.abspath(path)
    if not os.path.exists(path):
        fallback = os.path.join(os.path.abspath(workdir), os.path.basename(path))
        if os.path.exists(fallback):
            path = fallback
    return path if os.path.exists(path) else None


async def download_with_aria2(url, status_message, user_id, first_name,
                              out_dir=None, out_name=None, label=None,
                              task=None):
    try:
        download = add_aria2_download(url, out_dir=out_dir, out_name=out_name)
    except Exception as e:
        logger.error(f"aria2 could not add download: {e}")
        return None
    if task is not None:
        task.register_download(download)

    start_time = datetime.now()
    stuck_start_time = None
    cancelled = False
    display_name = escape(str(label or download.name))

    while not download.is_complete:
        if task is not None:
            task.check()
        try:
            download.update()
        except Exception as e:
            if task is not None and task.cancelled:
                raise TaskCancelled from e
            raise
        if download.is_complete:
            break
        progress = download.progress
        elapsed_time = datetime.now() - start_time
        elapsed_minutes, elapsed_seconds = divmod(elapsed_time.seconds, 60)

        status = str(getattr(download, "status", "")).lower()
        if status in ("error", "removed") or getattr(download, "has_failed", False):
            logger.error(
                f"aria2 reported failure for {url}: {getattr(download, 'error_message', '')}"
            )
            return None

        if (
            status == "active"
            and progress == 0
            and download.completed_length == 0
        ):
            # Only an *active* aria2 transfer can be genuinely stalled.
            # Anything beyond max-concurrent-downloads (8) waits in the queue
            # and legitimately reports zero bytes, so do not cancel it.
            if stuck_start_time is None:
                stuck_start_time = time.time()
            elif time.time() - stuck_start_time > 120:
                logger.info(f"Download stuck at 0% for over 120s, cancelling: {url}")
                try:
                    aria2.remove([download])
                except Exception:
                    pass
                cancelled = True
                break
        else:
            stuck_start_time = None

        if status == "waiting":
            status_text = (
                f"┏ ғɪʟᴇɴᴀᴍᴇ: {display_name}\n"
                f"┠ sᴛᴀᴛᴜs: ⏳ Queued — waiting for a free aria2 slot\n"
                f"┠ ᴇɴɢɪɴᴇ: <b><u>Aria2c v1.37.0</u></b>\n"
                f"┖ ᴜsᴇʀ: <a href='tg://user?id={user_id}'>{first_name}</a> | ɪᴅ: {user_id}\n"
            )
        elif download.total_length:
            status_text = (
                f"┏ ғɪʟᴇɴᴀᴍᴇ: {display_name}\n"
                f"┠ [{'★' * int(progress / 10)}{'☆' * (10 - int(progress / 10))}] {progress:.2f}%\n"
                f"┠ ᴘʀᴏᴄᴇssᴇᴅ: {format_size(download.completed_length)} ᴏғ {format_size(download.total_length)}\n"
                f"┠ sᴛᴀᴛᴜs: 📥 Downloading\n"
                f"┠ ᴇɴɢɪɴᴇ: <b><u>Aria2c v1.37.0</u></b>\n"
                f"┠ sᴘᴇᴇᴅ: {format_size(download.download_speed)}/s\n"
                f"┠ ᴇᴛᴀ: {download.eta} | ᴇʟᴀᴘsᴇᴅ: {elapsed_minutes}m {elapsed_seconds}s\n"
                f"┖ ᴜsᴇʀ: <a href='tg://user?id={user_id}'>{first_name}</a> | ɪᴅ: {user_id}\n"
            )
        else:
            # aria2 has not fetched the file size yet; show activity instead of
            # a misleading "0 B of 0 B" bar on the very first update.
            status_text = (
                f"┏ ғɪʟᴇɴᴀᴍᴇ: {display_name}\n"
                f"┠ sᴛᴀᴛᴜs: 📥 Starting download…\n"
                f"┠ ᴇɴɢɪɴᴇ: <b><u>Aria2c v1.37.0</u></b>\n"
                f"┖ ᴜsᴇʀ: <a href='tg://user?id={user_id}'>{first_name}</a> | ɪᴅ: {user_id}\n"
            )
        await update_status_message(status_message, status_text)
        await asyncio.sleep(DOWNLOAD_STATUS_INTERVAL)

    if cancelled:
        return None
    if getattr(download, "has_failed", False):
        logger.error(
            f"aria2 reported failure for {url}: {getattr(download, 'error_message', '')}"
        )
        return None
    if not download.files:
        return None
    return download


def build_video_kwargs(caption, duration, width, height, thumb, progress_func):
    kwargs = dict(caption=caption, progress=progress_func)
    if duration:
        kwargs["duration"] = duration
    if width and height:
        kwargs["width"] = width
        kwargs["height"] = height
    if thumb:
        kwargs["thumb"] = thumb
    return kwargs


async def _run_ffprobe(args):
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffprobe failed: {stderr.decode(errors='replace')[-500:]}"
        )
    return stdout.decode(errors="replace")


async def _probe_media_timing(input_path):
    text = await _run_ffprobe([
        "-v", "error", "-show_entries", "format=duration,start_time",
        "-of", "default=noprint_wrappers=1", input_path,
    ])
    values = {}
    for line in text.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    try:
        duration = float(values.get("duration") or 0)
        start_time = float(values.get("start_time") or 0)
    except ValueError as e:
        raise RuntimeError("Could not read the video timing") from e
    return duration, start_time


async def _probe_video_keyframes(input_path):
    """Return (timestamp, cumulative_bytes) for the main video's keyframes."""
    stream_text = await _run_ffprobe([
        "-v", "error", "-show_entries", "stream=index,codec_type",
        "-of", "csv=p=0", input_path,
    ])
    video_indexes = set()
    for line in stream_text.splitlines():
        parts = line.split(",")
        if len(parts) < 2 or parts[1].strip() != "video":
            continue
        try:
            video_indexes.add(int(parts[0]))
        except ValueError:
            continue
    if not video_indexes:
        return []

    packet_text = await _run_ffprobe([
        "-v", "error",
        "-show_entries", "packet=stream_index,pts_time,size,flags",
        "-of", "csv=p=0", input_path,
    ])
    cumulative = 0
    counts = {}
    keyframes = {}
    for line in packet_text.splitlines():
        parts = line.split(",")
        if len(parts) < 4:
            continue
        try:
            stream_index = int(parts[0])
            size = int(parts[2])
        except ValueError:
            continue
        cumulative += max(0, size)
        if stream_index not in video_indexes:
            continue
        counts[stream_index] = counts.get(stream_index, 0) + 1
        if "K" not in parts[3]:
            continue
        try:
            pts = float(parts[1])
        except ValueError:
            continue
        keyframes.setdefault(stream_index, []).append((pts, cumulative))
    if not counts:
        return []
    main_index = max(counts, key=counts.get)
    return keyframes.get(main_index, [])


def _plan_size_boundaries(keyframes, target_bytes, start_time, end_time):
    """Pick keyframe timestamps so each byte-sized segment stays under target."""
    if len(keyframes) < 2:
        return None
    boundaries = []
    segment_start_bytes = 0
    segment_start_time = start_time
    index = 0
    total = len(keyframes)

    while index < total:
        while (
            index < total
            and keyframes[index][0] <= segment_start_time + 0.001
        ):
            index += 1
        if index >= total:
            break

        end = index
        while (
            end + 1 < total
            and keyframes[end + 1][1] - segment_start_bytes <= target_bytes
        ):
            end += 1
        if keyframes[end][1] - segment_start_bytes > target_bytes:
            # A single keyframe interval is larger than the target; stream
            # copy cannot split it safely by size.
            return None
        if end + 1 >= total:
            break

        boundary = keyframes[end][0]
        if boundary <= segment_start_time + 0.001:
            return None
        if boundary >= end_time - 0.5:
            break
        boundaries.append(boundary)
        segment_start_time = boundary
        segment_start_bytes = keyframes[end][1]
        index = end + 1

    return boundaries


async def _run_segment_split(input_path, output_prefix, boundaries, ext):
    output_pattern = f"{output_prefix}.%03d{ext}"
    file_pattern = glob.escape(output_prefix) + ".*" + ext
    for path in glob.glob(file_pattern):
        try:
            os.remove(path)
        except Exception:
            pass

    times = ",".join(f"{value:.6f}" for value in boundaries)
    proc = await asyncio.create_subprocess_exec(
        "xtra", "-y", "-loglevel", "error", "-i", input_path,
        "-map", "0", "-c", "copy",
        "-f", "segment", "-segment_times", times,
        "-reset_timestamps", "1", "-segment_start_number", "1",
        output_pattern,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        for path in glob.glob(file_pattern):
            try:
                os.remove(path)
            except Exception:
                pass
        raise RuntimeError(
            "ffmpeg size split failed: "
            f"{stderr.decode(errors='replace')[-500:]}"
        )

    files = sorted(glob.glob(file_pattern))
    if not files:
        raise RuntimeError("ffmpeg produced no split parts")
    return files


async def _split_video_by_size(input_path, output_prefix, split_size,
                               update_status):
    await update_status.force("📊 Analyzing video for size-based split…")
    duration, start_time = await _probe_media_timing(input_path)
    if duration <= 0:
        return None
    keyframes = await _probe_video_keyframes(input_path)
    if len(keyframes) < 2:
        return None

    original_ext = os.path.splitext(input_path)[1].lower() or ".mp4"
    margin = min(16 * 1024 * 1024, max(1, split_size // 50))
    target = max(1, split_size - margin)

    for attempt in range(3):
        boundaries = _plan_size_boundaries(
            keyframes, target, start_time, start_time + duration
        )
        if not boundaries:
            return None
        await update_status.force(
            f"✂️ Splitting {os.path.basename(input_path)} by size\n"
            f"{len(boundaries) + 1} parts"
        )
        files = await _run_segment_split(
            input_path, output_prefix, boundaries, original_ext
        )
        sizes = [os.path.getsize(path) for path in files]
        if all(size <= split_size for size in sizes):
            logger.info(
                f"Size-based split produced {len(files)} parts: "
                f"{', '.join(format_size(size) for size in sizes)}"
            )
            return files
        logger.warning(
            f"Size split attempt {attempt + 1} produced oversized parts "
            f"({', '.join(format_size(size) for size in sizes)}); "
            f"retrying with a smaller target"
        )
        for path in files:
            try:
                os.remove(path)
            except Exception:
                pass
        target = max(1, int(target * 0.95))

    return None


async def _split_video_by_duration(input_path, output_prefix, split_size,
                                   status_message, update_status,
                                   max_attempts=6):
    """Fallback: split by equal duration, then retry if a part is too large."""
    original_ext = os.path.splitext(input_path)[1].lower() or ".mp4"
    # Remove leftovers from a failed size-based attempt before reusing the
    # same output prefix.
    file_pattern = glob.escape(output_prefix) + ".*" + original_ext
    for path in glob.glob(file_pattern):
        try:
            os.remove(path)
        except Exception:
            pass
    duration, _ = await _probe_media_timing(input_path)
    if duration <= 0:
        raise RuntimeError("Video duration is zero")

    file_size = os.path.getsize(input_path)
    if file_size <= split_size:
        return [input_path]

    parts = max(2, math.ceil(file_size / split_size))
    last_sizes = []
    for attempt in range(max_attempts):
        duration_per_part = duration / parts
        attempt_files = []
        try:
            for i in range(parts):
                await update_status.force(
                    f"✂️ Splitting {os.path.basename(input_path)}\n"
                    f"Part {i + 1}/{parts}"
                )
                output_path = f"{output_prefix}.{i + 1:03d}{original_ext}"
                # Track the path before running ffmpeg so a partial file from
                # a failed split is cleaned up too.
                attempt_files.append(output_path)
                cmd = [
                    "xtra", "-y", "-loglevel", "error",
                    "-ss", str(i * duration_per_part),
                    "-i", input_path, "-t", str(duration_per_part),
                    "-c", "copy", "-map", "0",
                    "-avoid_negative_ts", "make_zero",
                    output_path,
                ]
                split_proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.PIPE,
                )
                _, split_err = await split_proc.communicate()
                if split_proc.returncode != 0:
                    raise RuntimeError(
                        "ffmpeg split failed: "
                        f"{split_err.decode(errors='replace')[-500:]}"
                    )
                if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
                    raise RuntimeError(
                        f"ffmpeg produced no output for part {i + 1}"
                    )

            sizes = [os.path.getsize(path) for path in attempt_files]
            if all(size <= split_size for size in sizes):
                return attempt_files
            last_sizes = sizes
            logger.warning(
                f"Duration split attempt {attempt + 1} produced oversized "
                f"parts ({', '.join(format_size(size) for size in sizes)}); "
                f"retrying with {parts + 1} parts"
            )
        except Exception:
            for path in attempt_files:
                try:
                    os.remove(path)
                except Exception:
                    pass
            raise

        for path in attempt_files:
            try:
                os.remove(path)
            except Exception:
                pass
        parts += 1

    raise RuntimeError(
        f"Could not split the video under {format_size(split_size)} "
        f"(last sizes: {', '.join(format_size(size) for size in last_sizes)})"
    )


async def split_video_with_ffmpeg(input_path, output_prefix, split_size,
                                  status_message, update_status):
    """Split a video into stream-copied parts no larger than split_size.

    The primary splitter uses packet sizes and keyframe timestamps, so the
    parts are limited by bytes rather than by duration.  If the file cannot
    be scanned or has an unusually long keyframe interval, fall back to the
    duration-based splitter which validates the real output sizes.
    """
    if os.path.getsize(input_path) <= split_size:
        return [input_path]
    try:
        parts = await _split_video_by_size(
            input_path, output_prefix, split_size, update_status
        )
        if parts:
            return parts
        logger.warning(
            "Size-based video split unavailable; using duration fallback"
        )
    except Exception as e:
        logger.warning(
            f"Size-based video split failed: {e}; using duration fallback"
        )
    return await _split_video_by_duration(
        input_path, output_prefix, split_size, status_message, update_status
    )


def split_raw_file(path, part_size, chunk_size=8 * 1024 * 1024):
    base, ext = os.path.splitext(path)
    parts = []
    out = None
    written = 0
    try:
        with open(path, "rb") as src:
            while True:
                chunk = src.read(chunk_size)
                if not chunk:
                    break
                if out is None or written >= part_size:
                    if out:
                        out.close()
                    part_path = f"{base}.part{len(parts) + 1:03d}{ext}"
                    out = open(part_path, "wb")
                    parts.append(part_path)
                    written = 0
                out.write(chunk)
                written += len(chunk)
    finally:
        if out:
            out.close()
    return parts


async def upload_local_file(client, message, user_id, file_path, display_name,
                            caption, status_message, custom_thumb_path=None,
                            notify=True, task=None):
    update_status = make_status_updater(status_message)
    speed_meter = UploadSpeedMeter()
    display_name = escape(str(display_name))
    file_size = os.path.getsize(file_path)
    user_msgs = []
    pm_msgs = []
    dump_msgs = []
    delivered_to_custom = False
    dest_copy_failed = False
    custom_dest = get_user_setting(user_id, "leech_destination")
    first_name = message.from_user.first_name or "User"

    async def upload_progress(current, total):
        if task is not None:
            task.check_upload()
        speed, elapsed_seconds = speed_meter.update(current)
        if speed is None:
            return

        progress = (current / total) * 100 if total else 0
        elapsed_minutes, elapsed_seconds = divmod(elapsed_seconds, 60)
        await update_status(
            f"┏ ғɪʟᴇɴᴀᴍᴇ: {display_name}\n"
            f"┠ [{'★' * int(progress / 10)}{'☆' * (10 - int(progress / 10))}] {progress:.2f}%\n"
            f"┠ ᴘʀᴏᴄᴇssᴇᴅ: {format_size(current)} ᴏғ {format_size(total)}\n"
            f"┠ sᴛᴀᴛᴜs: 📤 Uploading to Telegram\n"
            f"┠ ᴇɴɢɪɴᴇ: <b><u>PyroFork v2.2.11</u></b>\n"
            f"┠ sᴘᴇᴇᴅ: {format_size(speed)}/s\n"
            f"┠ ᴇʟᴀᴘsᴇᴅ: {elapsed_minutes}m {elapsed_seconds}s\n"
            f"┖ ᴜsᴇʀ: <a href='tg://user?id={user_id}'>{first_name}</a> | ɪᴅ: {user_id}\n"
        )

    async def copy_to_user(sent):
        """Copy the uploaded message to the user, spoiling the media only.

        The dump copy is never spoilered, and ``has_spoiler`` affects the
        media itself while the caption stays visible.  ``get_messages`` is
        what ``copy_message`` already did internally, so this adds no round
        trip; it also gives the bot a file id it can re-send when the upload
        was made by the user session.
        """
        source = await client.get_messages(DUMP_CHAT_ID, sent.id)
        return await copy_cached_media(
            client, message.chat.id, source,
            has_spoiler=message.chat.type == ChatType.PRIVATE,
            description=f"copying {display_name} to the user chat",
        )

    async def deliver(sent):
        nonlocal delivered_to_custom, dest_copy_failed
        if custom_dest:
            try:
                msg = await telegram_call_with_flood_retry(
                    lambda: client.copy_message(int(custom_dest), DUMP_CHAT_ID, sent.id),
                    f"copying {display_name} to the custom destination",
                    paced=True,
                )
                delivered_to_custom = True
                return msg
            except Exception as e:
                logger.error(f"Could not copy to custom destination {custom_dest}: {e}")
                msg = await copy_to_user(sent)
                dest_copy_failed = True
                return msg
        return await copy_to_user(sent)

    async def deliver_and_track(sent):
        """Upload id for GET NOW plus the PM copy for the 10-minute timer."""
        if sent is None:
            if task is not None and task.cancelled:
                raise TaskCancelled
            raise RuntimeError("Telegram returned no message for the upload")
        dump_msgs.append(sent.id)
        msg = await deliver(sent)
        if msg:
            user_msgs.append(msg)
            if not delivered_to_custom:
                pm_msgs.append(msg)
        return msg

    async def run_send(operation, description):
        try:
            return await telegram_call_with_flood_retry(
                operation, description, paced=True
            )
        except StopTransmission as e:
            raise TaskCancelled from e

    async def send_video_file(path, part_caption):
        duration, width, height = await get_video_metadata(path)
        thumb = custom_thumb_path or await generate_thumbnail(path, duration)
        kwargs = build_video_kwargs(part_caption, duration, width, height, thumb, upload_progress)
        if USER_SESSION_STRING:
            return await run_send(
                lambda: user.send_video(DUMP_CHAT_ID, path, **kwargs),
                f"uploading video {display_name}",
            )
        return await run_send(
            lambda: client.send_video(DUMP_CHAT_ID, path, **kwargs),
            f"uploading video {display_name}",
        )

    async def send_document_file(path, part_caption):
        kwargs = dict(caption=part_caption, progress=upload_progress)
        if custom_thumb_path:
            kwargs["thumb"] = custom_thumb_path
        if USER_SESSION_STRING:
            return await run_send(
                lambda: user.send_document(DUMP_CHAT_ID, path, **kwargs),
                f"uploading document {display_name}",
            )
        return await run_send(
            lambda: client.send_document(DUMP_CHAT_ID, path, **kwargs),
            f"uploading document {display_name}",
        )

    async def send_photo_file(path, part_caption):
        # Pyrogram's send_photo only wraps str/BytesIO into InputMediaPhoto.
        # A pathlib.Path is treated as an InputMedia object and crashes on
        # `.write`, which made every image fall back to a document upload.
        path = str(path)
        kwargs = dict(caption=part_caption, progress=upload_progress)
        try:
            if USER_SESSION_STRING:
                return await run_send(
                    lambda: user.send_photo(DUMP_CHAT_ID, path, **kwargs),
                    f"uploading photo {display_name}",
                )
            return await run_send(
                lambda: client.send_photo(DUMP_CHAT_ID, path, **kwargs),
                f"uploading photo {display_name}",
            )
        except TaskCancelled:
            raise
        except Exception as e:
            logger.warning(f"Could not send {path} as photo, falling back to document: {e}")
            return await send_document_file(path, part_caption)

    if task is not None:
        task.check()

    if is_video_file(file_path) and file_size > SPLIT_SIZE:
        await update_status.force(f"✂️ Splitting {display_name} ({format_size(file_size)})")
        split_files = await split_video_with_ffmpeg(
            file_path, os.path.splitext(file_path)[0], SPLIT_SIZE,
            status_message, update_status,
        )
        try:
            for i, part in enumerate(split_files):
                if task is not None:
                    task.check()
                part_caption = f"{caption}\n\nPart {i + 1}/{len(split_files)}"
                await update_status.force(
                    f"📤 Uploading part {i + 1}/{len(split_files)}\n{os.path.basename(part)}"
                )
                sent = await send_video_file(part, part_caption)
                await deliver_and_track(sent)
                try:
                    os.remove(part)
                except Exception:
                    pass
        finally:
            for part in split_files:
                if part == file_path:
                    continue
                try:
                    os.remove(part)
                except Exception:
                    pass
    elif is_video_file(file_path):
        await update_status.force(f"📤 Uploading {display_name}\nSize: {format_size(file_size)}")
        sent = await send_video_file(file_path, caption)
        await deliver_and_track(sent)
    elif is_image_file(file_path) and file_size <= PHOTO_MAX_SIZE:
        await update_status.force(f"🖼️ Uploading {display_name}\nSize: {format_size(file_size)}")
        sent = await send_photo_file(file_path, caption)
        await deliver_and_track(sent)
    else:
        if file_size > SPLIT_SIZE:
            parts = split_raw_file(file_path, SPLIT_SIZE)
            try:
                for i, part in enumerate(parts):
                    if task is not None:
                        task.check()
                    part_caption = f"{caption}\n\nPart {i + 1}/{len(parts)}"
                    await update_status.force(
                        f"📤 Uploading part {i + 1}/{len(parts)}\n{os.path.basename(part)}"
                    )
                    sent = await send_document_file(part, part_caption)
                    await deliver_and_track(sent)
            finally:
                for part in parts:
                    try:
                        os.remove(part)
                    except Exception:
                        pass
        else:
            await update_status.force(f"📤 Uploading {display_name}\nSize: {format_size(file_size)}")
            sent = await send_document_file(file_path, caption)
            await deliver_and_track(sent)

    if notify:
        if delivered_to_custom:
            dest_title = str(custom_dest)
            try:
                dest_chat = await client.get_chat(int(custom_dest))
                dest_title = dest_chat.title or dest_title
            except Exception as e:
                logger.warning(f"Could not load destination chat title: {e}")
            delivered = await telegram_call_with_flood_retry(
                lambda: client.send_message(
                    message.chat.id,
                    t(user_id, "dest_delivered", title=dest_title),
                ),
                "sending the destination confirmation",
            )
            asyncio.create_task(delayed_delete(delivered, 600))
            if dest_copy_failed:
                await telegram_call_with_flood_retry(
                    lambda: client.send_message(message.chat.id, t(user_id, "dest_send_failed")),
                    "sending the destination failure note",
                )
        else:
            for msg in user_msgs:
                asyncio.create_task(delayed_delete(msg, 600))
            warn = await telegram_call_with_flood_retry(
                lambda: client.send_message(message.chat.id, t(user_id, "file_deleted_warning")),
                "sending the auto-delete notice",
            )
            asyncio.create_task(delayed_delete(warn, 600))

    if os.path.exists(file_path):
        try:
            os.remove(file_path)
        except Exception:
            pass

    return {
        "user_msgs": user_msgs,
        "pm_msgs": pm_msgs,
        "dump_msgs": dump_msgs,
        "delivered_to_custom": delivered_to_custom,
        "dest_copy_failed": dest_copy_failed,
    }


async def process_single_url(client, message, user_id, download_url,
                             status_message, display_name=None,
                             caption_extra=None, custom_thumb_path=None,
                             own_thumb=True, notify=True,
                             out_dir=None, out_name=None, task=None):
    first_name = message.from_user.first_name or "User"
    download = await download_with_aria2(
        download_url, status_message, user_id, first_name,
        out_dir=out_dir, out_name=out_name, label=display_name, task=task
    )
    if download is None:
        return {
            "ok": False,
            "user_msgs": [],
            "delivered_to_custom": False,
            "dest_copy_failed": False,
        }
    if not download.files:
        logger.error(f"aria2 returned no files for {download_url}")
        return {
            "ok": False,
            "user_msgs": [],
            "delivered_to_custom": False,
            "dest_copy_failed": False,
        }

    file_path = download.files[0].path
    name = display_name or download.name
    caption = build_caption(name, user_id, first_name, caption_extra)

    thumb_path = custom_thumb_path
    if own_thumb and not thumb_path:
        thumb_path = await fetch_custom_thumb(client, user_id)

    try:
        result = await upload_local_file(
            client, message, user_id, file_path, name, caption,
            status_message, custom_thumb_path=thumb_path, notify=notify,
            task=task,
        )
    except TaskCancelled:
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception:
                pass
        raise
    finally:
        if own_thumb and thumb_path and os.path.exists(thumb_path):
            try:
                os.remove(thumb_path)
            except Exception:
                pass
        # Remove the downloaded file even when splitting or uploading failed,
        # so a failed job cannot leave multi-gigabyte files behind.
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception:
                pass

    result["ok"] = True
    return result


def _split_folder_files(info):
    downloadable = []
    skipped = 0
    for f in info.get("files") or []:
        if f.get("downloadable") and f.get("download_link"):
            downloadable.append(f)
        else:
            skipped += 1
    return downloadable, skipped


async def _finish_folder_notifications(client, message, user_id, user_msgs,
                                        delivered_to_custom, dest_copy_failed):
    custom_dest = get_user_setting(user_id, "leech_destination")
    if delivered_to_custom:
        dest_title = str(custom_dest)
        try:
            dest_chat = await client.get_chat(int(custom_dest))
            dest_title = dest_chat.title or dest_title
        except Exception as e:
            logger.warning(f"Could not load destination chat title: {e}")
        delivered = await telegram_call_with_flood_retry(
            lambda: client.send_message(
                message.chat.id, t(user_id, "dest_delivered", title=dest_title)
            ),
            "sending the destination confirmation",
        )
        asyncio.create_task(delayed_delete(delivered, 600))
        if dest_copy_failed:
            await telegram_call_with_flood_retry(
                lambda: client.send_message(message.chat.id, t(user_id, "dest_send_failed")),
                "sending the destination failure note",
            )
    elif user_msgs:
        for msg in user_msgs:
            asyncio.create_task(delayed_delete(msg, 600))
        warn = await telegram_call_with_flood_retry(
            lambda: client.send_message(message.chat.id, t(user_id, "file_deleted_warning")),
            "sending the auto-delete notice",
        )
        asyncio.create_task(delayed_delete(warn, 600))


async def process_folder_single(client, message, user_id, info, status_message,
                                task=None, skipped_extra=0):
    files, skipped = _split_folder_files(info)
    skipped += skipped_extra
    if not files:
        await message.reply_text(t(user_id, "folder_empty"))
        return {"sent": 0, "failed": 0, "delivered": False,
                "user_msgs": [], "pm_msgs": [], "dump_msgs": []}

    total = len(files)
    first_name = message.from_user.first_name or "User"
    stamp = int(time.time())
    workdir = os.path.abspath(os.path.join("downloads", f"folder_{user_id}_{stamp}"))
    os.makedirs(workdir, exist_ok=True)
    thumb_path = await fetch_custom_thumb(client, user_id)
    sent = failed = 0
    user_msgs = []
    pm_msgs = []
    dump_msgs = []
    delivered = False
    dest_failed = False
    used_paths = set()
    tasks = []

    async def wait_entry(entry):
        ok = await wait_for_aria2(entry["download"], entry["rel"], task=task)
        return ok, entry

    try:
        # Queue every file at once so aria2 downloads them in parallel.
        for i, f in enumerate(files, 1):
            rel = unique_relative_path(used_paths, f.get("filename"), i)
            rel_caption = rel if len(rel) <= 200 else rel[:197] + "..."
            base_name = safe_relative_parts(rel, fallback=f"file_{i}")[-1]
            out_name = truncate_filename(f"folder_{user_id}_{stamp}_{i:04d}_{base_name}")
            try:
                download = add_aria2_download(
                    f"{DOWNLOAD_API}{f['download_link']}",
                    out_dir=workdir,
                    out_name=out_name,
                )
                if task is not None:
                    task.register_download(download)
            except TaskCancelled:
                raise
            except Exception as e:
                logger.exception(f"Could not queue folder file {i}/{total}: {e}")
                failed += 1
                continue
            entry = {
                "index": i,
                "rel": rel,
                "caption": rel_caption,
                "download": download,
            }
            tasks.append(asyncio.create_task(wait_entry(entry)))

        if not tasks:
            await message.reply_text(t(user_id, "download_failed"))
            return {"sent": 0, "failed": failed, "delivered": False}

        await update_status_message(
            status_message,
            f"📥 Downloading {len(tasks)} files in parallel",
        )

        # Upload each file as soon as its own download finishes.
        done = 0
        for future in asyncio.as_completed(tasks):
            try:
                ok, entry = await future
            except TaskCancelled:
                raise
            except Exception as e:
                logger.exception(f"Folder download task failed: {e}")
                failed += 1
                continue
            done += 1
            if not ok:
                failed += 1
                continue

            if task is not None:
                task.check()
            path = resolve_download_path(entry["download"], workdir)
            if not path:
                logger.error(f"Downloaded file missing on disk: {entry['rel']}")
                failed += 1
                continue

            caption = build_caption(
                entry["caption"], user_id, first_name,
                f"📁 {entry['index']}/{total} • {entry['caption']}",
            )
            try:
                result = await upload_local_file(
                    client, message, user_id, path, entry["caption"], caption,
                    status_message, custom_thumb_path=thumb_path, notify=False,
                    task=task,
                )
            except TaskCancelled:
                raise
            except Exception as e:
                logger.exception(f"Folder upload failed for {entry['rel']}: {e}")
                failed += 1
                continue

            sent += 1
            user_msgs.extend(result.get("user_msgs") or [])
            pm_msgs.extend(result.get("pm_msgs") or [])
            dump_msgs.extend(result.get("dump_msgs") or [])
            delivered = delivered or result.get("delivered_to_custom", False)
            dest_failed = dest_failed or result.get("dest_copy_failed", False)
            await update_status_message(
                status_message,
                f"📥 Downloaded {done}/{len(tasks)} • 📤 Sent {sent}",
            )
    finally:
        for pending_task in tasks:
            if not pending_task.done():
                pending_task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if thumb_path and os.path.exists(thumb_path):
            try:
                os.remove(thumb_path)
            except Exception:
                pass
        shutil.rmtree(workdir, ignore_errors=True)

    await _finish_folder_notifications(
        client, message, user_id, user_msgs, delivered, dest_failed
    )
    summary = await telegram_call_with_flood_retry(
        lambda: client.send_message(
            message.chat.id,
            t(user_id, "folder_done", sent=sent, skipped=skipped, failed=failed),
        ),
        "sending the folder summary",
    )
    asyncio.create_task(delayed_delete(summary, 600))
    return {
        "sent": sent,
        "failed": failed,
        "delivered": delivered or bool(user_msgs),
        "user_msgs": user_msgs,
        "pm_msgs": pm_msgs,
        "dump_msgs": dump_msgs,
    }


def _zip_part_sort_key(path):
    name = os.path.basename(path)
    match = re.search(r"\.z(\d+)$", name)
    if match:
        return (0, int(match.group(1)))
    match = re.search(r"\.zip\.(\d+)$", name)
    if match:
        return (0, int(match.group(1)))
    return (1, 0)


def _create_single_zip(archive_path, items):
    with zipfile.ZipFile(
        archive_path, "w", zipfile.ZIP_STORED, allowZip64=True
    ) as archive:
        for path, rel in items:
            if os.path.exists(path):
                archive.write(path, rel)
    return [archive_path]


def create_folder_archive(workdir, archive_base, items, split_size):
    """Create a zip archive (splitting into volumes when needed).

    Uses the ``zip`` binary when available, then ``7z``/``7za``, and finally
    Python's stdlib ``zipfile`` so the bot never fails just because the image
    lacks the zip package. Runs in a worker thread.
    """
    existing = [(p, rel) for p, rel in items if os.path.exists(p)]
    if not existing:
        return []

    total_bytes = sum(os.path.getsize(p) for p, _ in existing)
    margin = min(50 * 1024 * 1024, max(0, split_size // 10))
    part_bytes = max(1, split_size - margin)
    part_mb = max(1, part_bytes // (1024 * 1024))
    archive_path = archive_base + ".zip"
    needs_split = total_bytes > part_bytes

    zip_bin = shutil.which("zip")
    seven_zip = shutil.which("7z") or shutil.which("7za")

    def run(cmd):
        subprocess.run(
            cmd, cwd=workdir, check=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

    if zip_bin:
        cmd = [zip_bin, "-r", "-q"]
        if needs_split:
            cmd += ["-s", f"{part_mb}m"]
        cmd += [archive_path, "."]
        run(cmd)
    elif seven_zip:
        cmd = [seven_zip, "a", "-tzip"]
        if needs_split:
            cmd += [f"-v{part_mb}m"]
        cmd += [archive_path, "."]
        run(cmd)
    elif not needs_split:
        return _create_single_zip(archive_path, existing)
    else:
        # No zip tool at all: send independent archives that each fit the
        # upload limit. A single file larger than the limit still cannot fit.
        groups = []
        current = []
        current_size = 0
        for item in existing:
            size = os.path.getsize(item[0])
            if current and current_size + size > part_bytes:
                groups.append(current)
                current = []
                current_size = 0
            current.append(item)
            current_size += size
        if current:
            groups.append(current)
        paths = []
        for index, group in enumerate(groups, 1):
            path = f"{archive_base}_part{index}.zip"
            _create_single_zip(path, group)
            paths.append(path)
        return paths

    parts = [
        p for p in glob.glob(archive_base + ".*")
        if os.path.isfile(p) and re.search(r"\.zip(\.\d+)?$|\.z\d+$", p)
    ]
    return sorted(parts, key=_zip_part_sort_key)


async def process_folder_zip(client, message, user_id, info, status_message,
                             task=None, skipped_extra=0):
    files, skipped = _split_folder_files(info)
    skipped += skipped_extra
    if not files:
        await message.reply_text(t(user_id, "folder_empty"))
        return

    total = len(files)
    first_name = message.from_user.first_name or "User"
    stamp = int(time.time())
    workdir = os.path.abspath(os.path.join("downloads", f"folder_{user_id}_{stamp}"))
    os.makedirs(workdir, exist_ok=True)

    folder_name = info.get("filename") or "folder"
    safe_name = re.sub(r"[^\w\-. ]+", "_", folder_name).strip(" .") or "folder"
    safe_name = truncate_filename(safe_name, limit=100)
    archive_base = os.path.join(os.path.abspath("downloads"), f"{safe_name}_{user_id}_{stamp}")
    archive_path = archive_base + ".zip"
    downloaded = []
    total_bytes = 0
    failed = 0
    used_paths = set()
    parts = []
    user_msgs = []
    pm_msgs = []
    dump_msgs = []
    delivered = False
    dest_failed = False
    tasks = []

    async def wait_entry(entry):
        ok = await wait_for_aria2(entry["download"], entry["rel"], task=task)
        return ok, entry

    try:
        # Queue every file at once so aria2 downloads them in parallel.
        for i, f in enumerate(files, 1):
            rel = unique_relative_path(used_paths, f.get("filename"), i)
            rel = os.path.normpath(rel)
            rel_caption = rel if len(rel) <= 200 else rel[:197] + "..."
            flat_name = truncate_filename(f"{i:04d}_{os.path.basename(rel)}")
            try:
                download = add_aria2_download(
                    f"{DOWNLOAD_API}{f['download_link']}",
                    out_dir=workdir,
                    out_name=flat_name,
                )
                if task is not None:
                    task.register_download(download)
            except TaskCancelled:
                raise
            except Exception as e:
                logger.exception(f"Could not queue folder file {i}/{total}: {e}")
                failed += 1
                continue
            entry = {"rel": rel, "download": download}
            tasks.append(asyncio.create_task(wait_entry(entry)))

        if not tasks:
            await message.reply_text(t(user_id, "download_failed"))
            return {"sent": 0, "failed": failed, "delivered": False}

        await update_status_message(
            status_message,
            f"📥 Downloading {len(tasks)} files in parallel",
        )

        done = 0
        for future in asyncio.as_completed(tasks):
            try:
                ok, entry = await future
            except TaskCancelled:
                raise
            except Exception as e:
                logger.exception(f"Folder download task failed: {e}")
                failed += 1
                continue
            done += 1
            if not ok:
                failed += 1
                continue

            if task is not None:
                task.check()
            src = resolve_download_path(entry["download"], workdir)
            if not src:
                logger.error(f"Downloaded file missing on disk: {entry['rel']}")
                failed += 1
                continue

            target = os.path.join(workdir, entry["rel"])
            os.makedirs(os.path.dirname(target), exist_ok=True)
            try:
                try:
                    os.replace(src, target)
                except Exception:
                    shutil.move(src, target)
            except Exception as e:
                logger.exception(f"Could not store folder file {entry['rel']}: {e}")
                failed += 1
                continue
            downloaded.append((target, entry["rel"]))
            total_bytes += os.path.getsize(target)
            await update_status_message(
                status_message,
                f"📥 Downloaded {done}/{len(tasks)}",
            )

        if not downloaded:
            await message.reply_text(t(user_id, "folder_empty"))
            return {"sent": 0, "failed": failed, "delivered": False}

        if task is not None:
            task.check()
        await update_status_message(
            status_message,
            f"🗜️ Creating archive\n{len(downloaded)} files • {format_size(total_bytes)}",
        )
        try:
            parts = await asyncio.to_thread(
                create_folder_archive,
                workdir, archive_base, downloaded, SPLIT_SIZE,
            )
        except Exception as e:
            logger.exception(f"Could not create folder archive: {e}")
            await message.reply_text(t(user_id, "download_failed"))
            return {"sent": 0, "failed": failed, "delivered": False}
        if not parts:
            await message.reply_text(t(user_id, "download_failed"))
            return {"sent": 0, "failed": failed, "delivered": False}

        caption_extra = f"🗜️ {len(downloaded)} files • {format_size(total_bytes)}"
        caption = build_caption(safe_name + ".zip", user_id, first_name, caption_extra)
        thumb_path = await fetch_custom_thumb(client, user_id)
        try:
            for i, part in enumerate(parts, 1):
                if task is not None:
                    task.check()
                part_caption = caption
                if len(parts) > 1:
                    part_caption = f"{caption}\n\nPart {i}/{len(parts)}"
                await update_status_message(
                    status_message,
                    f"📤 Uploading archive {i}/{len(parts)}\n{os.path.basename(part)}",
                )
                result = await upload_local_file(
                    client, message, user_id, part,
                    os.path.basename(part), part_caption, status_message,
                    custom_thumb_path=thumb_path, notify=False, task=task,
                )
                user_msgs.extend(result.get("user_msgs") or [])
                pm_msgs.extend(result.get("pm_msgs") or [])
                dump_msgs.extend(result.get("dump_msgs") or [])
                delivered = delivered or result.get("delivered_to_custom", False)
                dest_failed = dest_failed or result.get("dest_copy_failed", False)
        finally:
            if thumb_path and os.path.exists(thumb_path):
                try:
                    os.remove(thumb_path)
                except Exception:
                    pass

        await _finish_folder_notifications(
            client, message, user_id, user_msgs, delivered, dest_failed
        )
        summary = await telegram_call_with_flood_retry(
            lambda: client.send_message(
                message.chat.id,
                t(user_id, "folder_done", sent=len(downloaded), skipped=skipped, failed=failed),
            ),
            "sending the folder summary",
        )
        asyncio.create_task(delayed_delete(summary, 600))
        return {
            "sent": len(user_msgs),
            "failed": failed,
            "delivered": delivered or bool(user_msgs),
            "user_msgs": user_msgs,
            "pm_msgs": pm_msgs,
            "dump_msgs": dump_msgs,
        }
    finally:
        for pending_task in tasks:
            if not pending_task.done():
                pending_task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        shutil.rmtree(workdir, ignore_errors=True)
        for part in parts:
            try:
                os.remove(part)
            except Exception:
                pass
        try:
            os.remove(archive_path)
        except Exception:
            pass


@app.on_callback_query(filters.regex(r"^getnow:"))
async def get_now_callback(client, callback_query):
    """Re-send the last delivery from the dump after its PM copy expired."""
    user_id = callback_query.from_user.id
    token = callback_query.data.split(":", 1)[1]

    if deliveries_col is None:
        await callback_query.answer(t(user_id, "get_now_unavailable"), show_alert=True)
        return

    try:
        doc = deliveries_col.find_one({"_id": token})
    except Exception as e:
        logger.warning(f"GET NOW lookup failed: {e}")
        doc = None

    if (
        not doc
        or doc.get("user_id") != user_id
        or not doc.get("active")
        or doc.get("state") not in ("prompted", "deleted")
    ):
        await callback_query.answer(t(user_id, "get_now_unavailable"), show_alert=True)
        return

    dump_msgs = doc.get("dump_msgs") or []
    if not dump_msgs:
        await callback_query.answer(t(user_id, "get_now_unavailable"), show_alert=True)
        return

    if user_id in getnow_inflight:
        await callback_query.answer(t(user_id, "get_now_sending"))
        return

    getnow_inflight.add(user_id)
    try:
        await callback_query.answer(t(user_id, "get_now_sending"))

        prompt_id = doc.get("prompt_msg_id")
        if prompt_id:
            try:
                await client.delete_messages(user_id, prompt_id)
            except Exception:
                pass

        status = None
        try:
            status = await client.send_message(user_id, t(user_id, "get_now_sending"))
        except Exception as e:
            logger.warning(f"Could not send GET NOW status: {e}")

        pm_msgs = []
        total = len(dump_msgs)
        for i, entry in enumerate(dump_msgs, 1):
            try:
                source = await client.get_messages(entry["chat_id"], entry["message_id"])
                if not source or getattr(source, "empty", False):
                    continue
                copied = await copy_cached_media(
                    client, user_id, source, has_spoiler=True,
                    description=f"re-sending GET NOW media {i}/{total}",
                )
                if copied:
                    pm_msgs.append(copied)
            except Exception as e:
                logger.warning(
                    f"GET NOW resend {i}/{total} failed for {user_id}: {e}"
                )
            if status:
                try:
                    await status.edit_text(
                        t(user_id, "get_now_progress", current=i, total=total),
                        parse_mode=None,
                    )
                except Exception:
                    pass

        if status:
            try:
                await status.delete()
            except Exception:
                pass

        if not pm_msgs:
            deliveries_col.update_one(
                {"_id": token},
                {"$set": {"active": False, "state": "deleted"}},
            )
            await client.send_message(user_id, t(user_id, "get_now_unavailable"))
            return

        sent_count = len(pm_msgs)
        validity_key = (
            "get_now_validity" if sent_count == 1 else "get_now_validity_folder"
        )
        try:
            notice = await telegram_call_with_flood_retry(
                lambda: client.send_message(
                    user_id, t(user_id, validity_key), parse_mode=None
                ),
                "sending the GET NOW validity notice",
            )
            if notice:
                # Track the notice with the media so the sweeper deletes it too.
                pm_msgs.append(notice)
        except Exception as e:
            logger.warning(
                f"Could not send GET NOW validity notice to {user_id}: {e}"
            )

        now = datetime.now(timezone.utc)
        deliveries_col.update_one({"_id": token}, {"$set": {
            "pm_msgs": _delivery_msg_refs(pm_msgs),
            "delete_at": now + timedelta(minutes=GETNOW_TTL_MINUTES),
            "ttl_minutes": GETNOW_TTL_MINUTES,
            "state": "scheduled",
            "prompt_msg_id": None,
            "created_at": now,
        }})
        logger.info(
            f"GET NOW re-sent {sent_count}/{total} file(s) to {user_id}; "
            f"auto-delete in {GETNOW_TTL_MINUTES} min"
        )
    finally:
        getnow_inflight.discard(user_id)


async def start_folder_download(client, callback_query, session, files):
    """Start a folder job for all files or only the selected ones."""
    uid = session["user_id"]
    token = session["task"].token

    if not files:
        await callback_query.answer(
            t(uid, "folder_no_selection"), show_alert=True
        )
        return

    # Remove the menu from the pending list so a second press cannot start
    # the same folder twice.
    folder_sessions.pop(token, None)

    task = session["task"]
    message = session["link_message"]
    status_message = session["message"]
    info = session["info"]
    mode = session["mode"]
    url = session["url"]
    first_name = session["first_name"]
    skipped = session.get("skipped", 0)
    log_message = session.get("log_message")

    privileged = uid == OWNER_ID or premium_state(uid)["active"]
    reserved_day = None
    if not privileged:
        if len(files) > FREE_FOLDER_MAX_FILES:
            folder_sessions[token] = session
            await callback_query.answer()
            await client.send_message(
                callback_query.message.chat.id,
                t(
                    uid, "folder_limit_selected",
                    count=len(files), max=FREE_FOLDER_MAX_FILES,
                ),
                reply_markup=build_upgrade_keyboard(),
                parse_mode=None,
            )
            return
        reserved, reserved_day, _reserved_used = reserve_daily_usage(
            uid, "folder", FREE_DAILY_FOLDERS
        )
        if reserved is None:
            folder_sessions[token] = session
            await callback_query.answer(
                t(uid, "mongo_missing"), show_alert=True
            )
            return
        if not reserved:
            folder_sessions[token] = session
            await callback_query.answer(
                t(uid, "folder_daily_limit"), show_alert=True
            )
            return

    await callback_query.answer(
        t(uid, "folder_starting", count=len(files))
    )
    try:
        await status_message.edit_text(
            t(uid, "folder_starting", count=len(files)),
            reply_markup=build_cancel_keyboard(token),
            parse_mode=None,
        )
    except Exception:
        pass

    selected_info = dict(info)
    selected_info["files"] = list(files)

    folder_result = None
    try:
        if mode == "zip":
            folder_result = await process_folder_zip(
                client, message, uid, selected_info, status_message,
                task=task, skipped_extra=skipped,
            )
        else:
            folder_result = await process_folder_single(
                client, message, uid, selected_info, status_message,
                task=task, skipped_extra=skipped,
            )
    except TaskCancelled:
        logger.info(f"Folder task cancelled by user {uid}")
        if reserved_day:
            refund_daily_usage(uid, "folder", reserved_day)
        release_task(task, status_message)
        try:
            await status_message.delete()
            await message.delete()
        except Exception:
            pass
        await client.send_message(
            message.chat.id, t(uid, "folder_cancelled")
        )
        await send_link_log(
            client, uid, first_name, url, True,
            folder_size_text(selected_info), False,
            filename=info.get("filename"),
            log_message=log_message,
        )
        return
    except Exception as e:
        logger.exception(f"Folder processing failed: {e}")
        if reserved_day:
            refund_daily_usage(uid, "folder", reserved_day)
        await message.reply_text(t(uid, "download_failed"))
    else:
        if reserved_day and not (folder_result or {}).get("delivered"):
            refund_daily_usage(uid, "folder", reserved_day)
        if folder_result and folder_result.get("pm_msgs"):
            await record_delivery(
                client, uid, url, True,
                folder_result.get("pm_msgs") or [],
                folder_result.get("dump_msgs") or [],
            )
    finally:
        release_task(task, status_message)

    folder_done = bool(
        folder_result
        and folder_result.get("sent")
        and not folder_result.get("failed")
    )
    await send_link_log(
        client, uid, first_name, url, True,
        folder_size_text(selected_info), folder_done,
        (folder_result or {}).get("dump_msgs") or [],
        filename=info.get("filename"),
        log_message=log_message,
    )
    try:
        await status_message.delete()
        await message.delete()
    except Exception:
        pass


@app.on_message(filters.text)
async def handle_message(client: Client, message: Message):
    if message.text.startswith('/'):
        return
    if not message.from_user:
        return

    user_id = message.from_user.id

    pending = pending_inputs.get(user_id)
    if pending:
        if time.time() > pending.get("expires", 0):
            pending_inputs.pop(user_id, None)
        elif pending.get("type") == "dest":
            await handle_pending_input(client, message, pending)
            return

    if user_id == OWNER_ID:
        pass
    else:
        is_member = await is_user_member(client, user_id)
        if not is_member:
            join_button = InlineKeyboardButton(
                "ᴊᴏɪɴ ❤️🚀",
                url="https://t.me/jetmirror",
                style=ButtonStyle.PRIMARY
            )
            reply_markup = InlineKeyboardMarkup([[join_button]])
            await message.reply_text(
                t(user_id, "must_join"), reply_markup=reply_markup
            )
            return

    url = None
    for word in message.text.split():
        if is_valid_url(word):
            url = word
            break

    if not url:
        await message.reply_text(t(user_id, "invalid_link"))
        return

    # A new link supersedes any folder menu still waiting for a choice.
    await close_pending_folder_sessions(client, user_id)

    # Report the link immediately, before the API call, so the links log shows
    # "In progress" as soon as the user submits it. This same message is edited
    # with the final result (and the dump button) later.
    link_log_message = await send_link_log_start(
        client, user_id, message.from_user.first_name, url
    )

    task = TaskControl(user_id)
    status_message = await message.reply_text(
        t(user_id, "sending_media"),
        reply_markup=build_cancel_keyboard(task.token),
    )
    register_task(task, status_message)

    try:
        info = await asyncio.to_thread(fetch_link_info, url)
    except Exception as e:
        logger.error(f"Link preflight crashed: {e}")
        info = {"status": "error", "message": str(e)}

    if info.get("status") != "success":
        try:
            await status_message.delete()
        except Exception:
            pass
        release_task(task, status_message)
        raw_reason = str(info.get("message") or "")
        logger.warning(f"Link preflight failed for {url}: {raw_reason}")
        # Never surface raw transport errors (curl/libcurl text, stack traces)
        # to users; map them to a friendly retry message.
        lower = raw_reason.lower()
        if (
            "getaddrinfo" in lower
            or "curl:" in lower
            or "failed to perform" in lower
            or "timed out" in lower
            or "timeout" in lower
            or "connection" in lower
            or "traceback" in lower
        ):
            reason = t(user_id, "api_busy")
        elif raw_reason and len(raw_reason) <= 300 and "\n" not in raw_reason:
            reason = raw_reason
        else:
            reason = t(user_id, "download_failed")
        await message.reply_text(reason[:3500], parse_mode=None)
        # Log the link even though the API never returned usable metadata.
        await send_link_log(
            client, user_id, message.from_user.first_name, url,
            None, "Unknown", False,
            log_message=link_log_message,
        )
        return

    if task.cancelled:
        release_task(task, status_message)
        try:
            await status_message.delete()
            await message.delete()
        except Exception:
            pass
        await client.send_message(message.chat.id, "❌ Task cancelled.")
        await send_link_log(
            client, user_id, message.from_user.first_name, url,
            info.get("isdir") if isinstance(info.get("isdir"), bool) else None,
            folder_size_text(info) if info.get("isdir") else info.get("size") or "Unknown",
            False,
            filename=info.get("filename"),
            log_message=link_log_message,
        )
        return

    # A new valid link supersedes the previous GET NOW prompt.
    await deactivate_previous_deliveries(client, user_id)

    if info.get("isdir") is True:
        downloadable, skipped = _split_folder_files(info)
        if not downloadable:
            try:
                await status_message.delete()
                await message.delete()
            except Exception:
                pass
            release_task(task, status_message)
            await client.send_message(
                message.chat.id,
                t(user_id, "folder_empty"),
                parse_mode=None,
            )
            await send_link_log(
                client, user_id, message.from_user.first_name, url,
                True, folder_size_text(info), False,
                filename=info.get("filename"),
                log_message=link_log_message,
            )
            return

        mode = get_user_setting(user_id, "folder_mode", DEFAULT_FOLDER_MODE)
        folder_sessions[task.token] = {
            "user_id": user_id,
            "url": url,
            "first_name": message.from_user.first_name or "User",
            "info": info,
            "files": downloadable,
            "selected": set(),
            "page": 0,
            "mode": mode,
            "skipped": skipped,
            "task": task,
            "message": status_message,
            "link_message": message,
            "log_message": link_log_message,
            "chat_id": message.chat.id,
            "last_activity": time.time(),
        }
        try:
            await status_message.edit_text(
                folder_menu_text(user_id, folder_sessions[task.token]),
                reply_markup=build_folder_menu_keyboard(task.token, user_id),
                parse_mode=None,
            )
        except Exception as e:
            logger.warning(f"Could not show folder menu: {e}")
            await close_folder_session(task.token, client=client)
            return
        if task.cancelled:
            await close_folder_session(task.token, client=client, notify=True)
        return
    else:
        privileged = user_id == OWNER_ID or premium_state(user_id)["active"]
        reserved_day = None
        reserved_used = None
        if not privileged:
            reserved, reserved_day, reserved_used = reserve_daily_usage(
                user_id, "terabox", FREE_DAILY_TERABOX
            )
            if reserved is None:
                try:
                    await status_message.delete()
                except Exception:
                    pass
                release_task(task, status_message)
                await message.reply_text(t(user_id, "mongo_missing"))
                await send_link_log(
                    client, user_id, message.from_user.first_name, url,
                    False, info.get("size") or "Unknown", False,
                    filename=info.get("filename"),
                    log_message=link_log_message,
                )
                return
            if not reserved:
                try:
                    await status_message.delete()
                    await message.delete()
                except Exception:
                    pass
                release_task(task, status_message)
                await send_daily_limit(client, message, user_id, "terabox")
                await send_link_log(
                    client, user_id, message.from_user.first_name, url,
                    False, info.get("size") or "Unknown", False,
                    filename=info.get("filename"),
                    log_message=link_log_message,
                )
                return

        try:
            result = await process_single_url(
                client, message, user_id,
                f"{DOWNLOAD_API}/download?url={urllib.parse.quote(url, safe='')}",
                status_message,
                display_name=info.get("filename") or None,
                task=task,
            )
        except TaskCancelled:
            logger.info(f"Single-file task cancelled by user {user_id}")
            if reserved_day:
                refund_daily_usage(user_id, "terabox", reserved_day)
            release_task(task, status_message)
            try:
                await status_message.delete()
                await message.delete()
            except Exception:
                pass
            await client.send_message(message.chat.id, "❌ Task cancelled.")
            await send_link_log(
                client, user_id, message.from_user.first_name, url,
                False, info.get("size") or "Unknown", False,
                filename=info.get("filename"),
                log_message=link_log_message,
            )
            return
        except Exception as e:
            logger.exception(f"Single-file processing failed: {e}")
            result = {"ok": False}
        finally:
            release_task(task, status_message)
        if not result.get("ok"):
            if reserved_day:
                refund_daily_usage(user_id, "terabox", reserved_day)
            await message.reply_text(t(user_id, "download_failed"))
        else:
            if reserved_day:
                await send_quota_note(
                    client, message, user_id, "terabox", reserved_used
                )
            if result.get("pm_msgs"):
                await record_delivery(
                    client, user_id, url, False,
                    result.get("pm_msgs") or [],
                    result.get("dump_msgs") or [],
                )
        single_done = bool(result.get("ok") and result.get("user_msgs"))
        await send_link_log(
            client, user_id, message.from_user.first_name, url, False,
            info.get("size") or "Unknown", single_done,
            result.get("dump_msgs") or [],
            filename=info.get("filename"),
            log_message=link_log_message,
        )

    release_task(task, status_message)
    try:
        await status_message.delete()
        await message.delete()
    except Exception as e:
        logger.error(f"Cleanup error: {e}")

MINIAPP_THUMBS_DIR = os.environ.get("MINIAPP_THUMBS_DIR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "miniapp_data", "thumbs"
)
MINIAPP_BOT_USERNAME = (os.environ.get("BOT_USERNAME") or "jetterabot").lstrip("@")
MINIAPP_URL = (
    os.environ.get("MINIAPP_URL") or "https://links.jet-mirror.in/?v=2"
).rstrip("/")
MINIAPP_ACCESS_KEY = (os.environ.get("MINIAPP_ACCESS_KEY") or "").strip()
MINIAPP_REQUIRE_TELEGRAM = (
    os.environ.get("MINIAPP_REQUIRE_TELEGRAM") or "1"
).strip().lower() in {"1", "true", "yes"}
MINIAPP_COOKIE_SECURE = (
    os.environ.get("MINIAPP_COOKIE_SECURE") or "0"
).strip().lower() in {"1", "true", "yes"}
MINIAPP_IST = timezone(timedelta(hours=5, minutes=30))
_miniapp_total_cache = {"value": 0, "at": 0.0}


def _miniapp_filter():
    return {
        "active": True,
        "status": {"$in": ["ok", "new"]},
        "random_key": {"$exists": True},
    }


def _miniapp_total(coll):
    now = time.time()
    if now - _miniapp_total_cache["at"] > 120:
        try:
            _miniapp_total_cache["value"] = coll.count_documents(_miniapp_filter())
            _miniapp_total_cache["at"] = now
        except Exception as e:
            logger.warning(f"Mini app count failed: {e}")
    return _miniapp_total_cache["value"]


def _miniapp_sample_docs(limit):
    """Random batch for the single-page feed.

    Links that already have a thumbnail are preferred so the page stays
    presentable while the thumbnail worker is still filling the queue; the
    remainder is filled from the rest of the active links.
    """
    coll = db["channel_links"]
    base = _miniapp_filter()
    docs = list(coll.aggregate([
        {"$match": {**base, "thumb_file": {"$ne": None}}},
        {"$sample": {"size": limit}},
    ]))
    seen = {doc["_id"] for doc in docs}
    missing = limit - len(docs)
    if missing > 0:
        match = dict(base)
        if seen:
            match["_id"] = {"$nin": list(seen)}
        docs.extend(coll.aggregate([
            {"$match": match},
            {"$sample": {"size": missing}},
        ]))
    return docs


def _miniapp_item(doc):
    title = (doc.get("display_title") or doc.get("title") or "Terabox link").strip()
    size = doc.get("size")
    size_bytes = int(doc.get("size_bytes") or 0)
    if doc.get("isdir"):
        size_text = "Folder"
    elif size and str(size).strip().lower() != "directory":
        size_text = str(size)
    elif size_bytes >= 1024 ** 3:
        size_text = f"{size_bytes / (1024 ** 3):.2f} GB"
    elif size_bytes:
        size_text = f"{size_bytes / (1024 ** 2):.1f} MB"
    else:
        size_text = ""
    date = doc.get("message_date") or doc.get("first_message_date")
    if isinstance(date, datetime) and date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)
    date_text = (
        date.astimezone(MINIAPP_IST).strftime("%d %b %Y")
        if isinstance(date, datetime) else ""
    )
    host = (doc.get("host") or "").strip()
    return {
        "token": str(doc.get("_id")),
        "url": doc.get("url"),
        "title": title,
        "host": host,
        "size": size_text,
        "date": date_text,
        "files": int(doc.get("file_count") or 1),
        "thumb": doc.get("thumb_file"),
    }


def _validate_telegram_init_data(init_data):
    """Validate Telegram WebApp initData against the bot token.

    Returns the Telegram user dict on success, otherwise None.
    """
    if not init_data or not BOT_TOKEN:
        return None
    try:
        pairs = urllib.parse.parse_qs(init_data, keep_blank_values=True)
        received = (pairs.pop("hash", None) or [""])[0]
        if not received:
            return None
        data_check = "\n".join(
            f"{key}={values[0]}" for key, values in sorted(pairs.items())
        )
        secret = hmac.new(
            b"WebAppData", BOT_TOKEN.encode("utf-8"), hashlib.sha256
        ).digest()
        computed = hmac.new(
            secret, data_check.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(computed, received):
            return None
        auth_date = int((pairs.get("auth_date", ["0"]) or ["0"])[0])
        if auth_date <= 0 or time.time() - auth_date > 86400:
            return None
        user = json.loads((pairs.get("user", ["null"]) or ["null"])[0])
        if not isinstance(user, dict) or not user.get("id"):
            return None
        return user
    except Exception:
        return None


def _issue_miniapp_token(user_id):
    """Short-lived bearer token for the mini app (no cookie dependency)."""
    expires = int(time.time()) + 86400
    payload = f"v1.{int(user_id)}.{expires}"
    secret = str(flask_app.secret_key).encode("utf-8")
    signature = hmac.new(
        secret, payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return f"{payload}.{signature}"


def _verify_miniapp_token(token):
    try:
        version, user_id, expires, signature = str(token or "").split(".", 3)
        if version != "v1":
            return None
        expires = int(expires)
        if expires < time.time():
            return None
        secret = str(flask_app.secret_key).encode("utf-8")
        expected = hmac.new(
            secret,
            f"v1.{user_id}.{expires}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            return None
        return int(user_id)
    except Exception:
        return None


def _miniapp_authorized():
    """True when this request may use the mini app (feed, API, thumbnails)."""
    if MINIAPP_REQUIRE_TELEGRAM:
        if session.get("tg_ok"):
            return True
        token = (
            request.headers.get("X-Mini-App-Token")
            or request.args.get("t")
            or ""
        )
        return _verify_miniapp_token(token.strip()) is not None
    if not MINIAPP_ACCESS_KEY:
        return True
    if session.get("miniapp_ok"):
        return True
    supplied = ""
    if request.method == "POST":
        supplied = (request.form.get("key") or "").strip()
    if not supplied:
        supplied = (request.args.get("key") or "").strip()
    if supplied and secrets.compare_digest(supplied, MINIAPP_ACCESS_KEY):
        session.permanent = True
        session["miniapp_ok"] = True
        return True
    return False


def _miniapp_locked(error=False):
    return (
        render_template("lock.html", error=error, bot_username=MINIAPP_BOT_USERNAME),
        401,
    )


flask_app = Flask(__name__)
_secret_material = MINIAPP_ACCESS_KEY or BOT_TOKEN
flask_app.secret_key = os.environ.get("MINIAPP_SECRET_KEY") or (
    hashlib.sha256(("miniapp:" + _secret_material).encode("utf-8")).hexdigest()
    if _secret_material else secrets.token_hex(32)
)
flask_app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=MINIAPP_COOKIE_SECURE,
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    TEMPLATES_AUTO_RELOAD=True,
)
if MINIAPP_REQUIRE_TELEGRAM:
    if not BOT_TOKEN:
        logger.warning(
            "MINIAPP_REQUIRE_TELEGRAM is on but BOT_TOKEN is missing; "
            "the mini app cannot authenticate Telegram users"
        )
    else:
        logger.info("Mini app access: Telegram WebApp users only")
elif not MINIAPP_ACCESS_KEY:
    logger.warning(
        "MINIAPP_ACCESS_KEY is not set; /links, /api/links and /thumbs are public"
    )


@flask_app.route('/api/auth', methods=['POST'])
def links_auth():
    if not MINIAPP_REQUIRE_TELEGRAM:
        return jsonify({"ok": True, "mode": "open"})
    payload = request.get_json(silent=True) or {}
    init_data = payload.get("init_data") or ""
    if not isinstance(init_data, str) or not init_data or len(init_data) > 8192:
        return jsonify({"ok": False, "error": "missing_telegram_auth"}), 401
    user = _validate_telegram_init_data(init_data)
    if not user:
        return jsonify({"ok": False, "error": "invalid_telegram_auth"}), 401
    session.permanent = True
    session["tg_ok"] = True
    session["tg_user_id"] = user.get("id")
    session["tg_name"] = user.get("first_name") or user.get("username") or ""
    return jsonify({
        "ok": True,
        "token": _issue_miniapp_token(user.get("id")),
        "user": {
            "id": user.get("id"),
            "first_name": user.get("first_name"),
            "username": user.get("username"),
        },
    })

@flask_app.route('/')
def home():
    return links_page()


@flask_app.route('/status')
def status_page():
    return render_template("index.html")


@flask_app.route('/links')
def links_page():
    # In access-key mode the page itself is gated; the Telegram mode keeps the
    # shell public and lets /api/auth upgrade the session from WebApp initData.
    if (
        not MINIAPP_REQUIRE_TELEGRAM
        and MINIAPP_ACCESS_KEY
        and not session.get("miniapp_ok")
    ):
        supplied = (request.args.get("key") or "").strip()
        if supplied and secrets.compare_digest(supplied, MINIAPP_ACCESS_KEY):
            session.permanent = True
            session["miniapp_ok"] = True
            return redirect(url_for("links_page"))
        return _miniapp_locked()
    # The page shell is public; data and thumbnails require a Telegram session.
    response = make_response(
        render_template("links.html", bot_username=MINIAPP_BOT_USERNAME)
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@flask_app.route('/unlock', methods=['POST'])
def unlock():
    if _miniapp_authorized():
        return redirect(url_for("links_page"))
    return _miniapp_locked(error=True)


@flask_app.route('/api/links')
def links_api():
    if not _miniapp_authorized():
        return jsonify({"error": "unauthorized"}), 401
    if db is None:
        return jsonify({"items": [], "next": None, "total": 0}), 503

    try:
        limit = int(request.args.get("limit", 24))
    except (TypeError, ValueError):
        limit = 24
    limit = max(1, min(limit, 60))

    def as_float(name, fallback):
        try:
            value = float(request.args.get(name, ""))
            return value if 0.0 <= value <= 1.0 else fallback
        except (TypeError, ValueError):
            return fallback

    start = as_float("start", random.random())
    wrapped = request.args.get("wrapped") == "1"
    after = as_float("after", 0.0 if wrapped else start)

    query = _miniapp_filter()
    if wrapped:
        query["random_key"] = {"$gt": after, "$lte": start}
    else:
        query["random_key"] = {"$gt": after}

    projection = {
        "url": 1, "title": 1, "display_title": 1, "host": 1, "size": 1,
        "size_bytes": 1, "isdir": 1, "file_count": 1, "message_date": 1,
        "first_message_date": 1, "thumb_file": 1, "random_key": 1,
    }
    try:
        docs = list(
            db["channel_links"]
            .find(query, projection)
            .sort([("random_key", 1), ("_id", 1)])
            .limit(limit + 1)
        )
    except Exception as e:
        logger.warning(f"Mini app query failed: {e}")
        return jsonify({"items": [], "next": None, "total": 0}), 500

    more = len(docs) > limit
    docs = docs[:limit]
    items = [_miniapp_item(doc) for doc in docs]

    next_token = None
    if more and docs:
        next_token = {"after": docs[-1].get("random_key"), "wrapped": wrapped}
    elif not wrapped and docs:
        next_token = {"after": 0.0, "wrapped": True}

    return jsonify({
        "items": items,
        "next": next_token,
        "total": _miniapp_total(db["channel_links"]),
    })


@flask_app.route('/api/page')
def links_page_api():
    """A single random page of links for the 30-minute auto-refreshing feed."""
    if not _miniapp_authorized():
        return jsonify({"error": "unauthorized"}), 401
    if db is None:
        return jsonify({"items": [], "total": 0}), 503

    try:
        limit = int(request.args.get("limit", 20))
    except (TypeError, ValueError):
        limit = 20
    limit = max(1, min(limit, 20))

    try:
        docs = _miniapp_sample_docs(limit)
    except Exception as e:
        logger.warning(f"Mini app page query failed: {e}")
        return jsonify({"items": [], "total": 0}), 500

    return jsonify({
        "items": [_miniapp_item(doc) for doc in docs],
        "total": _miniapp_total(db["channel_links"]),
        "refreshed_at": datetime.now(timezone.utc).isoformat(),
    })


@flask_app.route('/api/feed')
def links_feed_api():
    """Cursor-paginated random feed (20 per page) with next/previous.

    Phase "thumb" pages only links that already have a thumbnail; once those
    are exhausted the cursor switches to phase "rest" for links without one.
    """
    if not _miniapp_authorized():
        return jsonify({"error": "unauthorized"}), 401
    if db is None:
        return jsonify({"items": [], "next": None, "total": 0}), 503

    try:
        limit = int(request.args.get("limit", 20))
    except (TypeError, ValueError):
        limit = 20
    limit = max(1, min(limit, 20))

    def as_float(name, fallback):
        try:
            value = float(request.args.get(name, ""))
            return value if 0.0 <= value <= 1.0 else fallback
        except (TypeError, ValueError):
            return fallback

    start = as_float("start", random.random())
    after = as_float("after", start)
    wrapped = request.args.get("wrapped") == "1"
    phase = request.args.get("phase") or "thumb"
    if phase not in ("thumb", "rest"):
        phase = "thumb"

    projection = {
        "url": 1, "title": 1, "display_title": 1, "host": 1, "size": 1,
        "size_bytes": 1, "isdir": 1, "file_count": 1, "message_date": 1,
        "first_message_date": 1, "thumb_file": 1, "random_key": 1,
    }
    coll = db["channel_links"]

    base = _miniapp_filter()
    base["thumb_file"] = {"$ne": None} if phase == "thumb" else None

    def fetch(use_wrapped, cursor):
        query = dict(base)
        if use_wrapped:
            query["random_key"] = {"$gt": cursor, "$lte": start}
        else:
            query["random_key"] = {"$gt": cursor}
        return list(
            coll.find(query, projection)
            .sort([("random_key", 1), ("_id", 1)])
            .limit(limit + 1)
        )

    try:
        docs = fetch(wrapped, after)
        if phase == "thumb" and not wrapped and not docs:
            # start was almost 1.0; continue from the bottom of the ring.
            wrapped = True
            docs = fetch(True, 0.0)
        if phase == "thumb" and not docs:
            # No previews processed yet: fall back to the full collection so the
            # first page is not empty while the thumbnail worker is pending.
            phase = "rest"
            wrapped = False
            after = 0.0
            base["thumb_file"] = None
            docs = fetch(False, after)
    except Exception as e:
        logger.warning(f"Mini app feed query failed: {e}")
        return jsonify({"items": [], "next": None, "total": 0}), 500

    more = len(docs) > limit
    docs = docs[:limit]
    items = [_miniapp_item(doc) for doc in docs]

    next_token = None
    if more and docs:
        next_token = {
            "after": docs[-1].get("random_key"),
            "wrapped": wrapped,
            "phase": phase,
        }
    elif phase == "thumb" and not wrapped and docs:
        next_token = {"after": 0.0, "wrapped": True, "phase": "thumb"}
    elif phase == "thumb":
        # Thumbnail pages are exhausted; continue with links that have none.
        has_rest = coll.find_one(
            {**_miniapp_filter(), "thumb_file": None}, {"_id": 1}
        ) is not None
        if has_rest:
            next_token = {"after": 0.0, "wrapped": False, "phase": "rest"}

    return jsonify({
        "items": items,
        "next": next_token,
        "total": _miniapp_total(coll),
    })


@flask_app.route('/thumbs/<path:filename>')
def links_thumb(filename):
    if not _miniapp_authorized():
        return "", 403
    response = send_from_directory(
        MINIAPP_THUMBS_DIR, filename, max_age=31536000, conditional=True
    )
    response.headers["Cache-Control"] = "private, max-age=31536000"
    return response


def run_flask():
    port = int(os.environ.get("PORT", 5000))
    try:
        from waitress import serve
        logging.getLogger("waitress").setLevel(logging.WARNING)
        logger.info(f"Status page listening on http://0.0.0.0:{port} (waitress)")
        serve(flask_app, host="0.0.0.0", port=port, _quiet=True)
    except ImportError:
        logger.warning("waitress is not installed; using Flask's dev server")
        flask_app.run(host="0.0.0.0", port=port)

def keep_alive():
    Thread(target=run_flask).start()

async def start_user_client():
    if user:
        await user.start()
        logger.info("User client started.")

def run_user():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(start_user_client())

async def start_indexing():
    if USER_SESSION_INDEXING:
        global user_index
        user_index = Client("jetidx", api_id=API_ID, api_hash=API_HASH, session_string=USER_SESSION_INDEXING)
        await user_index.start()
        logger.info("Indexing user client started.")

        if videos_col is not None:
            if videos_col.estimated_document_count() == 0:
                asyncio.create_task(index_all_videos())
            else:
                asyncio.create_task(index_new_videos())
            asyncio.create_task(periodic_reindex())

OWNER_MENU_LABEL = "𝗢𝘄𝗻𝗲𝗿 𝗢𝗻𝗹𝘆"


def _telegram_api(method, payload):
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
            json=payload,
            timeout=20,
        )
        data = resp.json()
        if not data.get("ok"):
            logger.warning(f"{method} failed: {data.get('description')}")
        return data
    except Exception as e:
        logger.warning(f"{method} request failed: {e}")
        return None


def setup_command_menu():
    """Publish the command menu: full list in PM, /user_info in audit chat."""
    user_info_command = {
        "command": "user_info",
        "description": f"{OWNER_MENU_LABEL} — Show all premium users",
    }
    private_commands = [
        {"command": "start", "description": "Start the Bot"},
        {"command": "links", "description": "Open the Terabox Library"},
        {"command": "ping", "description": "Ping the bot and check latency"},
        {"command": "user_settings", "description": "User Specific Settings"},
        {"command": "random", "description": "Get Random Media from Dump Channel"},
        {"command": "search", "description": "Search a Video in Dump Channel"},
        {"command": "dump", "description": "Get Full Permanent Access to Dump Channel"},
        {"command": "subscribe", "description": "Monthly plan — ₹59 for 30 days"},
        {"command": "plans", "description": "View all plans and prices"},
        {"command": "mystatus", "description": "Check your plan and daily limits"},
        {"command": "cancel", "description": "Cancel a pending input"},
        {"command": "refresh", "description": f"{OWNER_MENU_LABEL} — Refresh the video index"},
        user_info_command,
        {"command": "add", "description": f"{OWNER_MENU_LABEL} — Add/renew a 30-day subscription"},
        {"command": "adddump", "description": f"{OWNER_MENU_LABEL} — Grant permanent dump access"},
        {"command": "remove", "description": f"{OWNER_MENU_LABEL} — Remove a user's premium access"},
        {"command": "list", "description": f"{OWNER_MENU_LABEL} — List premium users"},
        {"command": "access", "description": f"{OWNER_MENU_LABEL} — Toggle bot access (maintenance mode)"},
        {"command": "broadcast", "description": f"{OWNER_MENU_LABEL} — Send a message to users"},
    ]
    _telegram_api("setMyCommands", {"commands": private_commands})
    _telegram_api(
        "setMyCommands",
        {"commands": [], "scope": {"type": "all_group_chats"}},
    )
    if PREMIUM_INFO_ID is not None:
        _telegram_api(
            "setMyCommands",
            {
                "commands": [user_info_command],
                "scope": {"type": "chat", "chat_id": PREMIUM_INFO_ID},
            },
        )
    _telegram_api(
        "setChatMenuButton",
        {
            "menu_button": {
                "type": "web_app",
                "text": "📚 Library",
                "web_app": {"url": MINIAPP_URL},
            }
        },
    )


async def run_bot():
    load_bot_access()
    logger.info(
        f"Bot access is {'ON' if BOT_ACCESS_ENABLED else 'OFF'} (maintenance mode)"
    )
    await app.start()
    logger.info("Bot client started!")
    setup_command_menu()
    asyncio.create_task(premium_expiry_monitor())
    asyncio.create_task(delivery_sweeper())
    asyncio.create_task(folder_session_sweeper())
    asyncio.create_task(broadcast_session_sweeper())
    await idle()
    await app.stop()


if __name__ == "__main__":
    keep_alive()

    if user:
        logger.info("Starting user client...")
        Thread(target=run_user).start()

    loop = asyncio.get_event_loop()
    loop.run_until_complete(start_indexing())

    loop.run_until_complete(run_bot())
