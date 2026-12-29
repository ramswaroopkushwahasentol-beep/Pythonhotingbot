import asyncio
import os
import sys
import logging
import subprocess
import sqlite3
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.exceptions import TelegramBadRequest
from aiohttp import web
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

TOKEN = os.getenv('BOT_TOKEN')
OWNER_ID_STR = os.getenv('OWNER_ID')
ADMIN_ID_STR = os.getenv('ADMIN_ID')

if not TOKEN:
    raise ValueError("BOT_TOKEN is required.")
if not OWNER_ID_STR or not ADMIN_ID_STR:
    raise ValueError("OWNER_ID and ADMIN_ID are required.")

OWNER_ID = int(OWNER_ID_STR)
ADMIN_ID = int(ADMIN_ID_STR)

# ==== लिंक ====
YOUR_USERNAME = '@RdxServicehub'
UPDATE_CHANNEL = 'https://t.me/TECHHUBSTORE1'
YOUTUBE_CHANNEL = 'https://www.youtube.com/@TECHHUBMASTER-k9g'

# ==== फोर्स जॉइन चैनल लिस्ट ====
FORCE_CHANNELS = [
    {"name": "TECHHUBSTORE1", "url": "https://t.me/TECHHUBSTORE1", "id": -1006056819507},
    {"name": "Hot viral💋🥵", "url": "https://t.me/hotviralbe", "id": -1002664456609},
    {"name": "😊𝐅𝐨𝐫𝐜𝐞𝐝 𝐇𝐨𝐭 𝐕𝐢𝐝𝐞𝐨𝐬😊", "url": "https://t.me/+S8zcYhsp4zYwYjE1", "id": -1002680968306},
    {"name": "freemoneyearingtrck", "url": "https://t.me/freemoneyearingtrck", "id": -1004326251542},
]

BASE_DIR = Path(__file__).parent.absolute()
UPLOAD_BOTS_DIR = BASE_DIR / 'upload_bots'
IROTECH_DIR = BASE_DIR / 'inf'
DATABASE_PATH = IROTECH_DIR / 'bot_data.db'

UPLOAD_BOTS_DIR.mkdir(parents=True, exist_ok=True)
IROTECH_DIR.mkdir(exist_ok=True)

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())
BOT_START_TIME = datetime.now()

user_files = {}
active_users = set()
admin_ids = {ADMIN_ID, OWNER_ID}
banned_users = set()
bot_stats = {'total_uploads': 0, 'total_downloads': 0, 'total_runs': 0}
TRIAL_HOURS = 4

# ================= DATABASE =================

def init_db():
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS subscriptions (user_id INTEGER PRIMARY KEY, expiry TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS trials (user_id INTEGER PRIMARY KEY, trial_start TEXT, used INTEGER DEFAULT 1)''')
    c.execute('''CREATE TABLE IF NOT EXISTS user_files (user_id INTEGER, file_name TEXT, file_type TEXT, upload_date TEXT, PRIMARY KEY (user_id, file_name))''')
    c.execute('''CREATE TABLE IF NOT EXISTS active_users (user_id INTEGER PRIMARY KEY, join_date TEXT, last_active TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS admins (user_id INTEGER PRIMARY KEY)''')
    c.execute('''CREATE TABLE IF NOT EXISTS banned_users (user_id INTEGER PRIMARY KEY, banned_date TEXT, reason TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS bot_stats (stat_name TEXT PRIMARY KEY, stat_value INTEGER)''')
    c.execute('INSERT OR IGNORE INTO admins (user_id) VALUES (?)', (OWNER_ID,))
    if ADMIN_ID != OWNER_ID:
        c.execute('INSERT OR IGNORE INTO admins (user_id) VALUES (?)', (ADMIN_ID,))
    for stat in ['total_uploads', 'total_downloads', 'total_runs']:
        c.execute('INSERT OR IGNORE INTO bot_stats (stat_name, stat_value) VALUES (?, 0)', (stat,))
    conn.commit()
    conn.close()

def load_data():
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute('SELECT user_id, file_name, file_type FROM user_files')
    for user_id, file_name, file_type in c.fetchall():
        user_files.setdefault(user_id, []).append((file_name, file_type))
    c.execute('SELECT user_id FROM active_users')
    active_users.update(user_id for (user_id,) in c.fetchall())
    c.execute('SELECT user_id FROM admins')
    admin_ids.update(user_id for (user_id,) in c.fetchall())
    c.execute('SELECT user_id FROM banned_users')
    banned_users.update(user_id for (user_id,) in c.fetchall())
    c.execute('SELECT stat_name, stat_value FROM bot_stats')
    for stat_name, stat_value in c.fetchall():
        bot_stats[stat_name] = stat_value
    conn.close()

init_db()
load_data()

# ================= FORCE JOIN CHECK =================

async def is_user_joined_all(user_id: int) -> bool:
    """चेक करता है कि यूजर सभी चैनल में जॉइन है या नहीं"""
    if user_id in admin_ids:
        return True
    for ch in FORCE_CHANNELS:
        try:
            member = await bot.get_chat_member(ch["id"], user_id)
            if member.status not in ("member", "administrator", "creator"):
                return False
        except TelegramBadRequest as e:
            logger.error(f"Force join check error for {ch['id']}: {e}")
            return False
        except Exception as e:
            logger.error(f"Force join error: {e}")
            return False
    return True

def get_force_join_keyboard():
    buttons = []
    for ch in FORCE_CHANNELS:
        buttons.append([InlineKeyboardButton(text="Join Now", url=ch["url"])])
    buttons.append([InlineKeyboardButton(text="✅ I Have Joined - Check", callback_data="check_force_join")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

FORCE_JOIN_TEXT = """╔══════════════════════════════════╗
   🚀 <b>WELCOME TO @PythonHost24x7bot</b> 🚀
   ⚡ <b>Join All Telegram Channels & Host Your Bot Fast!</b> ⚡
╚══════════════════════════════════╝

👋 <b>स्वागत है!</b>

बॉट का उपयोग करने से पहले कृपया नीचे दिए गए सभी चैनल्स को <b>Join Now</b> बटन से जॉइन करें।

जॉइन करने के बाद <b>✅ I Have Joined - Check</b> पर क्लिक करें।"""

# ================= ACCESS CONTROL =================

def get_access_status(user_id):
    now = datetime.now()
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()

    c.execute('SELECT expiry FROM subscriptions WHERE user_id = ?', (user_id,))
    row = c.fetchone()
    if row:
        try:
            expiry = datetime.fromisoformat(row[0])
            if expiry > now:
                rem = expiry - now
                conn.close()
                return True, f"💎 Premium active! बाकी समय: {rem.days} दिन {rem.seconds//3600} घंटे"
        except Exception:
            pass

    c.execute('SELECT trial_start FROM trials WHERE user_id = ?', (user_id,))
    row = c.fetchone()
    if row:
        try:
            trial_start = datetime.fromisoformat(row[0])
            trial_end = trial_start + timedelta(hours=TRIAL_HOURS)
            if now < trial_end:
                rem = trial_end - now
                conn.close()
                return True, f"🆓 Free Trial active! बाकी समय: {rem.seconds//3600} घंटे {rem.seconds//60 % 60} मिनट"
            else:
                conn.close()
                return False, "⏰ आपका 4 घंटे का फ्री ट्रायल खत्म हो गया है। प्रीमियम खरीदें।"
        except Exception:
            pass

    conn.close()
    return False, "🆓 आपका 4 घंटे का फ्री ट्रायल उपलब्ध है। 'Start Free Trial' दबाएं।"

def start_trial_db(user_id):
    now = datetime.now().isoformat()
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute('INSERT OR REPLACE INTO trials (user_id, trial_start, used) VALUES (?, ?, 1)', (user_id, now))
    conn.commit()
    conn.close()

def activate_premium(user_id, days):
    expiry = (datetime.now() + timedelta(days=days)).isoformat()
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute('INSERT OR REPLACE INTO subscriptions (user_id, expiry) VALUES (?, ?)', (user_id, expiry))
    conn.commit()
    conn.close()

# ================= KEYBOARDS =================

def get_main_keyboard(user_id):
    buttons = [
        [InlineKeyboardButton(text="📢 Updates Channel", url=UPDATE_CHANNEL)],
        [InlineKeyboardButton(text="📤 Upload File", callback_data="upload_file"),
         InlineKeyboardButton(text="📁 My Files", callback_data="check_files")],
        [InlineKeyboardButton(text="🔍 Search Files", callback_data="search_files"),
         InlineKeyboardButton(text="⚡ Bot Speed", callback_data="bot_speed")],
        [InlineKeyboardButton(text="📊 My Stats", callback_data="statistics"),
         InlineKeyboardButton(text="💎 Premium / Trial", callback_data="plans")],
        [InlineKeyboardButton(text="💬 Contact Owner", url=f"https://t.me/{YOUR_USERNAME.replace('@', '')}")]
    ]
    if user_id in admin_ids:
        buttons.insert(4, [InlineKeyboardButton(text="👑 Admin Panel", callback_data="admin_panel")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def get_admin_panel_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏱️ Bot Uptime", callback_data="admin_bot_uptime")],
        [InlineKeyboardButton(text="👥 Total Users", callback_data="admin_total_users_simple")],
        [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
    ])

def build_welcome_text(user_id: int, full_name: str) -> str:
    has, status = get_access_status(user_id)
    return f"""╔══════════════════════════════════╗
    🚀 <b>WELCOME TO @PythonHost24x7bot</b> 🚀
    ⚡ <i>Fast Bot Hosting & Script Runner</i>
╚══════════════════════════════════╝

👋 <b>Welcome, {full_name}!</b>

🆔 <b>Your ID:</b> <code>{user_id}</code>
📦 <b>Upload Limit:</b> Unlimited ♾️
📌 <b>Status:</b> {status}

━━━━━━━━━━━━━━━━━━━━
<b>🔥 AVAILABLE FEATURES</b>
📤 <b>Upload Files</b> — Python, JS, ZIP
📁 <b>Manage Files</b> — View, delete, organize
🔍 <b>Search Files</b> — Find by name/type
▶️ <b>Run Scripts</b> — Execute Python/Node.js
📊 <b>View Stats</b> — Usage &amp; storage

━━━━━━━━━━━━━━━━━━━━
📢 <b>Updates:</b> {UPDATE_CHANNEL}
🎥 <b>YouTube:</b> {YOUTUBE_CHANNEL}

⚡ <b>Owner:</b> {YOUR_USERNAME}
🔒 <b>Version:</b> 2.0"""

# ================= HANDLERS =================

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_id = message.from_user.id
    if user_id in banned_users:
        await message.answer("🚫 <b>You are banned from using this bot!</b>", parse_mode="HTML")
        return

    # Force Join Check
    if not await is_user_joined_all(user_id):
        await message.answer(FORCE_JOIN_TEXT, reply_markup=get_force_join_keyboard(), parse_mode="HTML")
        return

    active_users.add(user_id)
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    now = datetime.now().isoformat()
    c.execute('INSERT OR IGNORE INTO active_users (user_id, join_date, last_active) VALUES (?, ?, ?)', (user_id, now, now))
    c.execute('UPDATE active_users SET last_active = ? WHERE user_id = ?', (now, user_id))
    conn.commit()
    conn.close()
    await message.answer(build_welcome_text(user_id, message.from_user.full_name), reply_markup=get_main_keyboard(user_id), parse_mode="HTML")

@dp.callback_query(F.data == "check_force_join")
async def callback_check_force_join(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    if await is_user_joined_all(user_id):
        active_users.add(user_id)
        await callback.message.edit_text(build_welcome_text(user_id, callback.from_user.full_name), reply_markup=get_main_keyboard(user_id), parse_mode="HTML")
        await callback.answer("✅ सभी चैनल जॉइन हो गए! स्वागत है।", show_alert=True)
    else:
        await callback.answer("❌ आपने अभी तक सभी चैनल जॉइन नहीं किए हैं। कृपया सभी Join Now बटन दबाकर जॉइन करें।", show_alert=True)

@dp.callback_query(F.data == "back_to_main")
async def callback_back_to_main(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    if not await is_user_joined_all(user_id):
        await callback.message.edit_text(FORCE_JOIN_TEXT, reply_markup=get_force_join_keyboard(), parse_mode="HTML")
        await callback.answer()
        return
    await callback.message.edit_text(build_welcome_text(user_id, callback.from_user.full_name), reply_markup=get_main_keyboard(user_id), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "plans")
async def callback_plans(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    if not await is_user_joined_all(user_id):
        await callback.answer("❌ पहले सभी चैनल जॉइन करें!", show_alert=True)
        return
    has, status = get_access_status(user_id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🆓 Start 4 Hour Free Trial", callback_data="start_trial")],
        [InlineKeyboardButton(text="₹10 - 1 Day Premium", callback_data="buy_1")],
        [InlineKeyboardButton(text="₹40 - 7 Days Premium", callback_data="buy_7")],
        [InlineKeyboardButton(text="₹100 - 30 Days Premium", callback_data="buy_30")],
        [InlineKeyboardButton(text="💬 Message Owner", url=f"https://t.me/{YOUR_USERNAME.replace('@', '')}")],
        [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
    ])
    await callback.message.edit_text(
        f"💎 <b>PREMIUM & TRIAL</b>\n\n📌 <b>Current Status:</b> {status}\n\n"
        "नया यूजर 4 घंटे का फ्री ट्रायल ले सकता है।\n"
        "ट्रायल खत्म होने पर प्रीमियम खरीदें:\n"
        "• ₹10 — 1 दिन\n• ₹40 — 7 दिन\n• ₹100 — 1 महीना\n\n"
        f"पेमेंट के लिए ओनर {YOUR_USERNAME} को मैसेज करें।",
        reply_markup=kb, parse_mode="HTML"
    )
    await callback.answer()

@dp.callback_query(F.data == "start_trial")
async def callback_start_trial(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    if not await is_user_joined_all(user_id):
        await callback.answer("❌ पहले सभी चैनल जॉइन करें!", show_alert=True)
        return
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute('SELECT trial_start FROM trials WHERE user_id = ?', (user_id,))
    row = c.fetchone()
    conn.close()
    if row:
        await callback.answer("❌ आप पहले ही ट्रायल ले चुके हैं!", show_alert=True)
        return
    start_trial_db(user_id)
    await callback.message.edit_text(
        "✅ <b>आपका 4 घंटे का फ्री ट्रायल शुरू हो गया!</b>\n\nअब आप बॉट की सभी सुविधाओं का इस्तेमाल कर सकते हैं।",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]]),
        parse_mode="HTML"
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("buy_"))
async def callback_buy(callback: types.CallbackQuery):
    if not await is_user_joined_all(callback.from_user.id):
        await callback.answer("❌ पहले सभी चैनल जॉइन करें!", show_alert=True)
        return
    days = int(callback.data.split("_")[1])
    price = {1: 10, 7: 40, 30: 100}.get(days, 0)
    await callback.message.edit_text(
        f"💳 <b>प्रीमियम प्लान</b>\n\n⏳ अवधि: {days} दिन\n💰 कीमत: ₹{price}\n\n"
        f"पेमेंट करने के लिए ओनर {YOUR_USERNAME} को मैसेज करें और स्क्रीनशॉट भेजें।\n"
        f"वेरिफाई होते ही आपका प्रीमियम एक्टिव हो जाएगा।",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💬 Message Owner", url=f"https://t.me/{YOUR_USERNAME.replace('@', '')}")],
            [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
        ]), parse_mode="HTML"
    )
    await callback.answer()

@dp.message(Command("activate"))
async def cmd_activate(message: types.Message):
    if message.from_user.id != OWNER_ID:
        await message.answer("❌ सिर्फ ओनर ही यह कमांड चला सकता है।")
        return
    args = message.text.split()
    if len(args) != 3:
        await message.answer("उपयोग: /activate <user_id> <days>")
        return
    try:
        uid = int(args[1])
        days = int(args[2])
    except ValueError:
        await message.answer("❌ सही user_id और days डालें।")
        return
    activate_premium(uid, days)
    await message.answer(f"✅ User {uid} को {days} दिन का प्रीमियम एक्टिव कर दिया गया।")

@dp.callback_query(F.data == "upload_file")
async def callback_upload_file(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    if not await is_user_joined_all(user_id):
        await callback.answer("❌ पहले सभी चैनल जॉइन करें!", show_alert=True)
        return
    has, status = get_access_status(user_id)
    if not has:
        await callback.message.edit_text(f"❌ <b>एक्सेस नहीं है</b>\n\n{status}\n\nप्रीमियम या ट्रायल लें।",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="💎 Premium / Trial", callback_data="plans")],
                [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
            ]), parse_mode="HTML")
        await callback.answer()
        return
    await callback.message.edit_text(
        "📤 <b>UPLOAD FILES</b>\n\nSend your .py, .js or .zip file to the bot.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]]),
        parse_mode="HTML"
    )
    await callback.answer()

@dp.callback_query(F.data == "check_files")
async def callback_check_files(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    if not await is_user_joined_all(user_id):
        await callback.answer("❌ पहले सभी चैनल जॉइन करें!", show_alert=True)
        return
    files = user_files.get(user_id, [])
    if not files:
        await callback.message.edit_text("📁 <b>MY FILES</b>\n\nNo files found!",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📤 Upload File", callback_data="upload_file")],
                [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
            ]), parse_mode="HTML")
    else:
        text = f"📁 <b>MY FILES ({len(files)})</b>\n\n"
        buttons = []
        for i, (file_name, file_type) in enumerate(files, 1):
            text += f"{i}. <code>{file_name}</code>\n"
            buttons.append([InlineKeyboardButton(text=f"▶️ Run {file_name}", callback_data=f"run_script:{file_name}")])
            buttons.append([InlineKeyboardButton(text="🗑️ Delete", callback_data=f"delete_file:{file_name}")])
        buttons.append([InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")])
        await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "search_files")
async def callback_search_files(callback: types.CallbackQuery):
    await callback.message.edit_text("🔍 <b>SEARCH FILES</b>\n\nUse <code>/search filename</code> to search.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📁 View All Files", callback_data="check_files")],
            [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
        ]), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "bot_speed")
async def callback_bot_speed(callback: types.CallbackQuery):
    uptime = datetime.now() - BOT_START_TIME
    await callback.message.edit_text(f"⚡ <b>BOT SPEED</b>\n\n⏱️ Uptime: {uptime}\n✅ Status: Online",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]]),
        parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "statistics")
async def callback_statistics(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    files = user_files.get(user_id, [])
    await callback.message.edit_text(
        f"📊 <b>MY STATS</b>\n\n📁 Files: {len(files)}\n📤 Uploads: {bot_stats.get('total_uploads', 0)}\n▶️ Runs: {bot_stats.get('total_runs', 0)}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]]),
        parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "admin_panel")
async def callback_admin_panel(callback: types.CallbackQuery):
    if callback.from_user.id not in admin_ids:
        await callback.answer("❌ Access denied!", show_alert=True)
        return
    await callback.message.edit_text("👑 <b>ADMIN PANEL</b>", reply_markup=get_admin_panel_keyboard(), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "admin_bot_uptime")
async def callback_admin_uptime(callback: types.CallbackQuery):
    uptime = datetime.now() - BOT_START_TIME
    await callback.answer(f"Uptime: {uptime}", show_alert=True)

@dp.callback_query(F.data == "admin_total_users_simple")
async def callback_admin_users(callback: types.CallbackQuery):
    await callback.answer(f"Total Users: {len(active_users)}", show_alert=True)

@dp.message(F.document)
async def handle_document(message: types.Message):
    user_id = message.from_user.id
    if not await is_user_joined_all(user_id):
        await message.answer("❌ पहले सभी चैनल जॉइन करें! /start दबाएं।", parse_mode="HTML")
        return
    has, status = get_access_status(user_id)
    if not has:
        await message.answer(f"❌ <b>एक्सेस नहीं है</b>\n\n{status}\n\n/start दबाकर प्रीमियम/ट्रायल लें।", parse_mode="HTML")
        return
    document = message.document
    file_name = document.file_name
    ext = file_name.split('.')[-1].lower()
    if ext not in ('py', 'js', 'zip'):
        await message.answer("❌ Only .py, .js or .zip files are allowed!")
        return
    user_dir = UPLOAD_BOTS_DIR / str(user_id)
    user_dir.mkdir(exist_ok=True)
    file_path = user_dir / file_name
    await bot.download(document, destination=file_path)
    user_files.setdefault(user_id, []).append((file_name, ext))
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute('INSERT OR IGNORE INTO user_files (user_id, file_name, file_type, upload_date) VALUES (?, ?, ?, ?)',
              (user_id, file_name, ext, datetime.now().isoformat()))
    conn.commit()
    conn.close()
    bot_stats['total_uploads'] = bot_stats.get('total_uploads', 0) + 1
    await message.answer(f"✅ File uploaded: <code>{file_name}</code>", parse_mode="HTML")

@dp.callback_query(F.data.startswith("run_script:"))
async def callback_run_script(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    if not await is_user_joined_all(user_id):
        await callback.answer("❌ पहले सभी चैनल जॉइन करें!", show_alert=True)
        return
    has, status = get_access_status(user_id)
    if not has:
        await callback.answer(f"❌ {status}", show_alert=True)
        return
    file_name = callback.data.split(":", 1)[1]
    file_path = UPLOAD_BOTS_DIR / str(user_id) / file_name
    if not file_path.exists():
        await callback.answer("❌ File not found!", show_alert=True)
        return
    await callback.message.answer(f"🚀 Running <code>{file_name}</code>...", parse_mode="HTML")
    try:
        subprocess.Popen([sys.executable, str(file_path)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        bot_stats['total_runs'] = bot_stats.get('total_runs', 0) + 1
        await callback.answer("Started!")
    except Exception as e:
        await callback.answer(f"Error: {e}", show_alert=True)

@dp.callback_query(F.data.startswith("delete_file:"))
async def callback_delete_file(callback: types.CallbackQuery):
    file_name = callback.data.split(":", 1)[1]
    user_id = callback.from_user.id
    file_path = UPLOAD_BOTS_DIR / str(user_id) / file_name
    if file_path.exists():
        file_path.unlink()
    user_files[user_id] = [(n, t) for n, t in user_files.get(user_id, []) if n != file_name]
    conn = sqlite3.connect(DATABASE_PATH)
    c = conn.cursor()
    c.execute('DELETE FROM user_files WHERE user_id = ? AND file_name = ?', (user_id, file_name))
    conn.commit()
    conn.close()
    await callback.answer("🗑️ Deleted!")
    await callback_check_files(callback)

# ================= WEB SERVER FOR RENDER =================

async def health_check(request):
    return web.Response(text="OK")

async def start_web_server():
    app = web.Application()
    app.router.add_get('/health', health_check)
    app.router.add_get('/', health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv('PORT', 8080))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    logger.info(f"Web server started on port {port}")

async def main():
    await start_web_server()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
