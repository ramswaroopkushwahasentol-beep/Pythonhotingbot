import asyncio
import os
import sys
import logging
import subprocess
import re
import importlib.util
import psutil
import sqlite3
import hashlib
import json
import zipfile
from datetime import datetime, timedelta
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from aiogram.fsm.storage.memory import MemoryStorage
from aiohttp import web
import aiohttp
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

TOKEN = os.getenv('BOT_TOKEN')
OWNER_ID_STR = os.getenv('OWNER_ID')
ADMIN_ID_STR = os.getenv('ADMIN_ID')
YOUR_USERNAME = os.getenv('YOUR_USERNAME')
UPDATE_CHANNEL = os.getenv('UPDATE_CHANNEL')

if not TOKEN:
    logger.error("BOT_TOKEN not found in environment variables!")
    raise ValueError("BOT_TOKEN is required. Please set it in .env file or environment variables.")

if not OWNER_ID_STR or not ADMIN_ID_STR:
    logger.error("OWNER_ID or ADMIN_ID not found in environment variables!")
    raise ValueError("OWNER_ID and ADMIN_ID are required. Please set them in .env file.")

try:
    OWNER_ID = int(OWNER_ID_STR)
    ADMIN_ID = int(ADMIN_ID_STR)
except ValueError:
    logger.error("OWNER_ID or ADMIN_ID must be valid integers!")
    raise

YOUR_USERNAME = '@RdxServicehub'
UPDATE_CHANNEL = 'https://t.me/freemoneyearingtrck'
YOUTUBE_CHANNEL = 'https://youtube.com/@geniushacker29'
CHANNEL_USERNAME = '@' + UPDATE_CHANNEL.rstrip('/').split('/')[-1]

BASE_DIR = Path(__file__).parent.absolute()
UPLOAD_BOTS_DIR = BASE_DIR / 'upload_bots'
IROTECH_DIR = BASE_DIR / 'inf'
DATABASE_PATH = IROTECH_DIR / 'bot_data.db'

FREE_USER_LIMIT = float('inf')
SUBSCRIBED_USER_LIMIT = float('inf')
ADMIN_LIMIT = 999
OWNER_LIMIT = float('inf')

UPLOAD_BOTS_DIR.mkdir(parents=True, exist_ok=True)
IROTECH_DIR.mkdir(exist_ok=True)

bot = Bot(token=TOKEN)
dp = Dispatcher(storage=MemoryStorage())
BOT_START_TIME = datetime.now()

bot_scripts = {}
user_subscriptions = {}
user_files = {}
user_favorites = {}
banned_users = set()
active_users = set()
admin_ids = {ADMIN_ID, OWNER_ID}
bot_locked = False
bot_stats = {'total_uploads': 0, 'total_downloads': 0, 'total_runs': 0}

# ================= DATABASE =================

def migrate_db():
    logger.info("Running database migrations...")
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        c.execute("PRAGMA table_info(user_files)")
        columns = [row[1] for row in c.fetchall()]
        if 'upload_date' not in columns:
            c.execute('ALTER TABLE user_files ADD COLUMN upload_date TEXT')
        c.execute("PRAGMA table_info(active_users)")
        columns = [row[1] for row in c.fetchall()]
        if 'join_date' not in columns:
            c.execute('ALTER TABLE active_users ADD COLUMN join_date TEXT')
        if 'last_active' not in columns:
            c.execute('ALTER TABLE active_users ADD COLUMN last_active TEXT')
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Database migration error: {e}", exc_info=True)

def init_db():
    logger.info(f"Initializing database at: {DATABASE_PATH}")
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS subscriptions (user_id INTEGER PRIMARY KEY, expiry TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS user_files (user_id INTEGER, file_name TEXT, file_type TEXT, upload_date TEXT, PRIMARY KEY (user_id, file_name))''')
        c.execute('''CREATE TABLE IF NOT EXISTS active_users (user_id INTEGER PRIMARY KEY, join_date TEXT, last_active TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS admins (user_id INTEGER PRIMARY KEY)''')
        c.execute('''CREATE TABLE IF NOT EXISTS banned_users (user_id INTEGER PRIMARY KEY, banned_date TEXT, reason TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS favorites (user_id INTEGER, file_name TEXT, PRIMARY KEY (user_id, file_name))''')
        c.execute('''CREATE TABLE IF NOT EXISTS bot_stats (stat_name TEXT PRIMARY KEY, stat_value INTEGER)''')
        c.execute('INSERT OR IGNORE INTO admins (user_id) VALUES (?)', (OWNER_ID,))
        if ADMIN_ID != OWNER_ID:
            c.execute('INSERT OR IGNORE INTO admins (user_id) VALUES (?)', (ADMIN_ID,))
        for stat in ['total_uploads', 'total_downloads', 'total_runs']:
            c.execute('INSERT OR IGNORE INTO bot_stats (stat_name, stat_value) VALUES (?, 0)', (stat,))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Database initialization error: {e}", exc_info=True)

def load_data():
    logger.info("Loading data from database...")
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        c.execute('SELECT user_id, expiry FROM subscriptions')
        for user_id, expiry in c.fetchall():
            try:
                user_subscriptions[user_id] = {'expiry': datetime.fromisoformat(expiry)}
            except ValueError:
                pass
        c.execute('SELECT user_id, file_name, file_type FROM user_files')
        for user_id, file_name, file_type in c.fetchall():
            user_files.setdefault(user_id, []).append((file_name, file_type))
        c.execute('SELECT user_id FROM active_users')
        active_users.update(user_id for (user_id,) in c.fetchall())
        c.execute('SELECT user_id FROM admins')
        admin_ids.update(user_id for (user_id,) in c.fetchall())
        c.execute('SELECT user_id FROM banned_users')
        banned_users.update(user_id for (user_id,) in c.fetchall())
        c.execute('SELECT user_id, file_name FROM favorites')
        for user_id, file_name in c.fetchall():
            user_favorites.setdefault(user_id, []).append(file_name)
        c.execute('SELECT stat_name, stat_value FROM bot_stats')
        for stat_name, stat_value in c.fetchall():
            bot_stats[stat_name] = stat_value
        conn.close()
    except Exception as e:
        logger.error(f"Error loading data: {e}", exc_info=True)

init_db()
migrate_db()
load_data()

# ================= DEPENDENCY INSTALLER =================

IMPORT_TO_PIP = {
    'telebot': 'pyTelegramBotAPI',
    'telegram': 'python-telegram-bot',
    'pyrogram': 'pyrogram',
    'tgcrypto': 'TgCrypto',
    'PIL': 'Pillow',
    'cv2': 'opencv-python-headless',
    'bs4': 'beautifulsoup4',
    'yaml': 'PyYAML',
    'dotenv': 'python-dotenv',
    'Crypto': 'pycryptodome',
    'Cryptodome': 'pycryptodomex',
    'jwt': 'PyJWT',
    'dateutil': 'python-dateutil',
    'discord': 'discord.py',
    'yt_dlp': 'yt-dlp',
    'youtube_dl': 'youtube-dl',
    'sklearn': 'scikit-learn',
    'websocket': 'websocket-client',
    'serial': 'pyserial',
}

STDLIB_MODULES = set(sys.stdlib_module_names) if hasattr(sys, 'stdlib_module_names') else set()

def extract_imports(file_path):
    modules = set()
    try:
        content = Path(file_path).read_text(errors='ignore')
        for match in re.finditer(r'^\s*(?:import|from)\s+([a-zA-Z0-9_\.]+)', content, re.MULTILINE):
            modules.add(match.group(1).split('.')[0])
    except Exception as e:
        logger.error(f"Import extraction error: {e}")
    return modules

def install_missing_dependencies(file_path, timeout=90):
    modules = extract_imports(file_path)
    installed, failed = [], []
    for mod in modules:
        if mod in STDLIB_MODULES or mod in ('__future__',):
            continue
        if importlib.util.find_spec(mod) is not None:
            continue
        pip_name = IMPORT_TO_PIP.get(mod, mod)
        try:
            result = subprocess.run(
                [sys.executable, '-m', 'pip', 'install', pip_name, '--break-system-packages', '--quiet'],
                capture_output=True, text=True, timeout=timeout
            )
            if result.returncode == 0:
                installed.append(pip_name)
            else:
                failed.append(pip_name)
        except Exception as e:
            logger.error(f"pip install error for {pip_name}: {e}")
            failed.append(pip_name)
    return installed, failed

# ================= KEYBOARDS =================

def get_main_keyboard(user_id):
    if user_id in admin_ids:
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📢 Updates", url=UPDATE_CHANNEL)],
            [InlineKeyboardButton(text="📤 Upload File", callback_data="upload_file"),
             InlineKeyboardButton(text="📁 My Files", callback_data="check_files")],
            [InlineKeyboardButton(text="🔍 Search Files", callback_data="search_files"),
             InlineKeyboardButton(text="⚡ Bot Speed", callback_data="bot_speed")],
            [InlineKeyboardButton(text="📊 My Stats", callback_data="statistics"),
             InlineKeyboardButton(text="👑 Admin Panel", callback_data="admin_panel")],
            [InlineKeyboardButton(text="💬 Contact", url=f"https://t.me/{YOUR_USERNAME.replace('@', '')}")]
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📢 Updates Channel", url=UPDATE_CHANNEL)],
        [InlineKeyboardButton(text="📤 Upload File", callback_data="upload_file"),
         InlineKeyboardButton(text="📁 My Files", callback_data="check_files")],
        [InlineKeyboardButton(text="🔍 Search Files", callback_data="search_files"),
         InlineKeyboardButton(text="⚡ Bot Speed", callback_data="bot_speed")],
        [InlineKeyboardButton(text="📊 My Stats", callback_data="statistics")],
        [InlineKeyboardButton(text="💬 Contact Owner", url=f"https://t.me/{YOUR_USERNAME.replace('@', '')}")]
    ])

def get_admin_panel_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏱️ Bot Uptime", callback_data="admin_bot_uptime")],
        [InlineKeyboardButton(text="👥 Total Users", callback_data="admin_total_users_simple")],
        [InlineKeyboardButton(text="📝 Logs", callback_data="admin_view_logs")],
        [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
    ])

def build_welcome_text(user_id: int, full_name: str) -> str:
    return f"""╔═══════════════════════╗
    🚀 <b>GENIUS HOSTBOT</b> 🚀
    ⚡ <i>Script Runner Bot</i>
╚═══════════════════════╝

👋 <b>Welcome, {full_name}!</b>

🆔 <b>Your ID:</b> <code>{user_id}</code>
📦 <b>Upload Limit:</b> Unlimited ♾️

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

⚡ <b>Developed by</b> Aditya
🔒 <b>Version:</b> 2.0"""

# ================= HANDLERS =================

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_id = message.from_user.id
    if user_id in banned_users:
        await message.answer("🚫 <b>You are banned from using this bot!</b>", parse_mode="HTML")
        return
    active_users.add(user_id)
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        now = datetime.now().isoformat()
        c.execute('INSERT OR IGNORE INTO active_users (user_id, join_date, last_active) VALUES (?, ?, ?)', (user_id, now, now))
        c.execute('UPDATE active_users SET last_active = ? WHERE user_id = ?', (now, user_id))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Error saving active user: {e}")
    await message.answer(build_welcome_text(user_id, message.from_user.full_name), reply_markup=get_main_keyboard(user_id), parse_mode="HTML")

@dp.callback_query(F.data == "back_to_main")
async def callback_back_to_main(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    welcome_text = f"🏠 <b>MAIN MENU</b>\n\n👤 <b>User:</b> {callback.from_user.full_name}\n🆔 <b>ID:</b> <code>{user_id}</code>"
    await callback.message.edit_text(welcome_text, reply_markup=get_main_keyboard(user_id), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "upload_file")
async def callback_upload_file(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "📤 <b>UPLOAD FILES</b>\n\nSend your .py, .js or .zip file to the bot.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]]),
        parse_mode="HTML"
    )
    await callback.answer()

@dp.callback_query(F.data == "check_files")
async def callback_check_files(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    files = user_files.get(user_id, [])
    if not files:
        await callback.message.edit_text(
            "📁 <b>MY FILES</b>\n\nNo files found!",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📤 Upload File", callback_data="upload_file")],
                [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
            ]), parse_mode="HTML"
        )
    else:
        text = f"📁 <b>MY FILES ({len(files)})</b>\n\n"
        buttons = []
        for i, (file_name, file_type) in enumerate(files, 1):
            text += f"{i}. <code>{file_name}</code>\n"
            buttons.append([InlineKeyboardButton(text=f"▶️ Run {file_name}", callback_data=f"run_script:{file_name}")])
            buttons.append([InlineKeyboardButton(text="ℹ️ Info", callback_data=f"file_info:{file_name}"),
                            InlineKeyboardButton(text="🗑️ Delete", callback_data=f"delete_file:{file_name}")])
        buttons.append([InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")])
        await callback.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="HTML")
    await callback.answer()

@dp.callback_query(F.data == "search_files")
async def callback_search_files(callback: types.CallbackQuery):
    await callback.message.edit_text(
        "🔍 <b>SEARCH FILES</b>\n\nUse <code>/search filename</code> to search.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📁 View All Files", callback_data="check_files")],
            [InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]
        ]), parse_mode="HTML"
    )
    await callback.answer()

@dp.callback_query(F.data == "bot_speed")
async def callback_bot_speed(callback: types.CallbackQuery):
    now = datetime.now()
    uptime = now - BOT_START_TIME
    await callback.message.edit_text(
        f"⚡ <b>BOT SPEED</b>\n\n⏱️ Uptime: {uptime}\n✅ Status: Online",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]]),
        parse_mode="HTML"
    )
    await callback.answer()

@dp.callback_query(F.data == "statistics")
async def callback_statistics(callback: types.CallbackQuery):
    user_id = callback.from_user.id
    files = user_files.get(user_id, [])
    await callback.message.edit_text(
        f"📊 <b>MY STATS</b>\n\n📁 Files: {len(files)}\n📤 Uploads: {bot_stats.get('total_uploads', 0)}\n▶️ Runs: {bot_stats.get('total_runs', 0)}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 Main Menu", callback_data="back_to_main")]]),
        parse_mode="HTML"
    )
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

@dp.callback_query(F.data == "admin_view_logs")
async def callback_admin_logs(callback: types.CallbackQuery):
    await callback.answer("Logs feature coming soon!", show_alert=True)

@dp.message(F.document)
async def handle_document(message: types.Message):
    user_id = message.from_user.id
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
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        c.execute('INSERT OR IGNORE INTO user_files (user_id, file_name, file_type, upload_date) VALUES (?, ?, ?, ?)',
                  (user_id, file_name, ext, datetime.now().isoformat()))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"DB error: {e}")
    bot_stats['total_uploads'] = bot_stats.get('total_uploads', 0) + 1
    await message.answer(f"✅ File uploaded: <code>{file_name}</code>", parse_mode="HTML")

@dp.callback_query(F.data.startswith("run_script:"))
async def callback_run_script(callback: types.CallbackQuery):
    file_name = callback.data.split(":", 1)[1]
    user_id = callback.from_user.id
    file_path = UPLOAD_BOTS_DIR / str(user_id) / file_name
    if not file_path.exists():
        await callback.answer("❌ File not found!", show_alert=True)
        return
    installed, failed = install_missing_dependencies(file_path)
    await callback.message.answer(f"🚀 Running <code>{file_name}</code>...\nInstalled: {installed}", parse_mode="HTML")
    try:
        process = subprocess.Popen([sys.executable, str(file_path)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        bot_scripts[f"{user_id}:{file_name}"] = process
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
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        c = conn.cursor()
        c.execute('DELETE FROM user_files WHERE user_id = ? AND file_name = ?', (user_id, file_name))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"DB error: {e}")
    await callback.answer("🗑️ Deleted!")
    await callback_check_files(callback)

@dp.callback_query(F.data.startswith("file_info:"))
async def callback_file_info(callback: types.CallbackQuery):
    file_name = callback.data.split(":", 1)[1]
    user_id = callback.from_user.id
    file_path = UPLOAD_BOTS_DIR / str(user_id) / file_name
    if file_path.exists():
        size = file_path.stat().st_size
        await callback.answer(f"📄 {file_name}\nSize: {size} bytes", show_alert=True)
    else:
        await callback.answer("❌ File not found!", show_alert=True)

@dp.callback_query(F.data.startswith("toggle_fav:"))
async def callback_toggle_fav(callback: types.CallbackQuery):
    file_name = callback.data.split(":", 1)[1]
    user_id = callback.from_user.id
    favs = user_favorites.setdefault(user_id, [])
    if file_name in favs:
        favs.remove(file_name)
    else:
        favs.append(file_name)
    await callback.answer("⭐ Updated!")

@dp.message(Command("search"))
async def cmd_search(message: types.Message):
    query = message.text.replace("/search", "").strip().lower()
    user_id = message.from_user.id
    files = [f for f in user_files.get(user_id, []) if query in f[0].lower()]
    if not files:
        await message.answer("🔍 No files found.")
    else:
        await message.answer("🔍 Found:\n" + "\n".join(f"• {n}" for n, _ in files))

# ================= WEB SERVER + MAIN =================

async def start_web_server():
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="Bot is live!"))
    app.router.add_get("/health", lambda r: web.Response(text="OK"))
    port = int(os.environ.get("PORT", 10000))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info(f"Web server started on port {port}")

async def main():
    await start_web_server()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
