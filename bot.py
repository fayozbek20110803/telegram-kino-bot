import asyncio
import html
import logging
import os
import re
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, InlineQuery, InlineQueryResultArticle,
    InlineQueryResultCachedDocument, InlineQueryResultCachedPhoto,
    InlineQueryResultCachedVideo, InlineQueryResultsButton, InputTextMessageContent, KeyboardButton,
    Message, ReplyKeyboardMarkup, ReplyKeyboardRemove,
)

# ========== SOZLAMALAR ==========
TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()}
DB_PATH = os.getenv("DB_PATH", "movies.db")
BOT_USERNAME = "UzbekTarjimaFilmbot"

FILM1 = "uzbektarjimafilmlarbot_1"  # kod va tugmalar orqali kino
FILM2 = "uzbektarjimafilmlarbot_2"  # faqat inline qidiruv
FILM4 = "uzbektarjimafilmlarbot_4"  # hamma foydalanuvchiga xabar

ADMIN_URL = "https://t.me/x_fayozbek_m"
SITE_URL = "https://uzbektarjimafilimlar.vercel.app/"
SHARE_TEXT = """🎬 UzbekTarjimaFilmbot — O‘zbek tilidagi kinolar olamiga xush kelibsiz! 🍿

Sevimli filmlaringizni topish va tomosha qilish endi yanada oson! 🤩

🎥 Bot imkoniyatlari:

🔍 Kino nomi yoki maxsus kodi orqali qidirish.

🎞️ Turli janrdagi filmlar va multfilmlarni topish.

📚 Kino to‘plamlaridan foydalanish.

⚡ Maxsus kod orqali kerakli kinoni tezda olish.

🍿 Sevimli filmlaringizni bir joyda topish.

📲 Botdan foydalanish juda oddiy:

1. Botga kiring.
2. Kino kodini yoki nomini yuboring.
3. Kerakli filmni toping.
4. Maroqli tomosha qiling! 🎉

💛 UzbekTarjimaFilmbot — kinolar bir joyda, zavq esa cheksiz!

🎬 Yaxshi tomosha tilaymiz! 🍿"""

BACK = "⬅️ Orqaga"
HOME = "🔝 Asosiy menyu"

dp = Dispatcher(storage=MemoryStorage())


class Edit(StatesGroup):
    menu = State()    # tugma tahrirlash rejimi
    name = State()    # yangi tugma nomi
    code = State()    # yangi tugma kodi
    delete = State()  # o'chiriladigan tugma


# ========== BAZA ==========
def db(query, params=()):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(query, params).fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


def init_db():
    db("""CREATE TABLE IF NOT EXISTS films (
        source INTEGER, code TEXT, file_id TEXT NOT NULL,
        media_type TEXT NOT NULL, title TEXT, PRIMARY KEY (source, code))""")
    if "links" not in [c["name"] for c in db("PRAGMA table_info(films)")]:
        db("ALTER TABLE films ADD COLUMN links TEXT")
    db("CREATE TABLE IF NOT EXISTS collections (code TEXT PRIMARY KEY, title TEXT NOT NULL)")
    db("""CREATE TABLE IF NOT EXISTS collection_buttons (
        id INTEGER PRIMARY KEY AUTOINCREMENT, collection_code TEXT NOT NULL,
        button_name TEXT NOT NULL, movie_code TEXT NOT NULL)""")
    db("""CREATE TABLE IF NOT EXISTS menu (
        id INTEGER PRIMARY KEY AUTOINCREMENT, parent INTEGER NOT NULL,
        name TEXT NOT NULL, code TEXT)""")
    db("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY, folder INTEGER NOT NULL DEFAULT 0)")


async def remember_user(handler, event, data):
    user = data.get("event_from_user")
    chat = data.get("event_chat")
    if user and chat and chat.type == "private":
        db("INSERT OR IGNORE INTO users (id) VALUES (?)", (user.id,))
    return await handler(event, data)


dp.message.outer_middleware(remember_user)
dp.callback_query.outer_middleware(remember_user)


def is_admin(message: Message):
    return bool(message.from_user and message.from_user.id in ADMIN_IDS)


def from_channel(message: Message, username: str):
    return (message.chat.username or "").lower() == username


# ========== KINO SAQLASH ==========
def parse_caption(caption):
    """'0001 Joker', 'Joker' + '0001', 'Kod: 0001', 'Joker 0001' yoki faqat '0001'."""
    lines = [x.strip() for x in (caption or "").splitlines() if x.strip()]
    patterns = (
        r"\bkod(?:i)?\b\W*(\d+)",     # Kod: 0001
        r"^\W*(\d+)\W*$",              # alohida qatorda 0001
        r"^(\d+)(?=[\s.,):|\-]+)",      # 0001 Joker
        r"(?<=\s)#?(0\d+)\W*$",         # Joker 0001
    )
    for pattern in patterns:
        for i, line in enumerate(lines):
            found = re.search(pattern, line, re.IGNORECASE)
            if found:
                rest = (line[:found.start()] + line[found.end():]).strip(" .,):|-#")
                title = " ".join(x for x in lines[:i] + [rest] + lines[i + 1:] if x)
                return found.group(1), title
    return None, None


LINK_LINE = re.compile(r"^\s*(\d+)\s*[.)\-]\s*(https?://\S+)\s*$", re.IGNORECASE)


def split_links(caption):
    """'1.https://...' qatorlarini izohdan ajratib oladi."""
    text, links = [], []
    for line in (caption or "").splitlines():
        found = LINK_LINE.match(line)
        if found:
            links.append(found.groups())
        else:
            text.append(line)
    return "\n".join(text), links[:96]


def save_movie(message: Message, source: int):
    text, links = split_links(message.caption)
    code, title = parse_caption(text)
    if message.photo:
        file_id, media_type = message.photo[-1].file_id, "photo"
    elif message.video:
        file_id, media_type = message.video.file_id, "video"
    elif message.document:
        file_id, media_type = message.document.file_id, "document"
    else:
        return None
    if not code:
        return None
    db("INSERT OR REPLACE INTO films (source, code, file_id, media_type, title, links) "
       "VALUES (?, ?, ?, ?, ?, ?)",
       (source, code, file_id, media_type, title, "\n".join(f"{n} {u}" for n, u in links)))
    return code


# ========== KINO YUBORISH ==========
def movie_keyboard(movie):
    keys = [InlineKeyboardButton(text=name, url=url) for name, url in
            (line.split(" ", 1) for line in (movie["links"] or "").splitlines())]
    rows = [keys[i:i + 4] for i in range(0, len(keys), 4)]
    ref = movie["code"] if movie["source"] == 1 else f"f2_{movie['code']}"
    rows.append([InlineKeyboardButton(text="📤 Do‘stlarga ulashish",
                                      switch_inline_query=f"share:{ref}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def deliver_movie(bot: Bot, chat_id: int, code: str, source: int = 1):
    rows = db("SELECT * FROM films WHERE source=? AND code=?", (source, code))
    if not rows:
        await bot.send_message(chat_id, "❌ Bu kod bo‘yicha kino topilmadi.")
        return
    movie = rows[0]
    send = {"photo": bot.send_photo, "video": bot.send_video,
            "document": bot.send_document}[movie["media_type"]]
    await send(chat_id, movie["file_id"], caption=(movie["title"] or "")[:900],
               reply_markup=movie_keyboard(movie), protect_content=True)


# ========== TO'PLAMLAR ==========
def parse_collection(text):
    lines = (text or "").strip().splitlines()
    head = lines and re.fullmatch(r"Birlashma(\d+)(.+)", lines[0].strip(), re.IGNORECASE)
    if not head:
        return None
    buttons = []
    for line in lines[1:]:
        item = re.match(r"^\s*(\d+)\s*[.)]\s*https?://t\.me/[^?\s]+\?start=(\d+)\s*$", line, re.IGNORECASE)
        if item:
            buttons.append(item.groups())
    return (head.group(1), head.group(2).strip(), buttons[:100]) if buttons else None


async def send_collection(message: Message, code: str):
    found = db("SELECT title FROM collections WHERE code=?", (code,))
    if not found:
        return False
    items = db("SELECT button_name, movie_code FROM collection_buttons WHERE collection_code=? ORDER BY id", (code,))
    keys = [InlineKeyboardButton(text=i["button_name"], callback_data=f"movie:{i['movie_code']}") for i in items]
    await message.answer(
        f"🎬 <b>{html.escape(found[0]['title'])}</b>", parse_mode="HTML", protect_content=True,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[keys[i:i + 4] for i in range(0, len(keys), 4)]))
    return True


@dp.callback_query(F.data.startswith("movie:"))
async def collection_callback(callback: CallbackQuery):
    await callback.answer()
    await deliver_movie(callback.bot, callback.from_user.id, callback.data.split(":", 1)[1])


# ========== KANALLAR ==========
last_posts = []  # /holat uchun oxirgi kanal xabarlari


@dp.edited_channel_post()
@dp.channel_post()
async def channel_handler(message: Message):
    code = parse_caption(message.caption)[0]
    last_posts.append(f"@{message.chat.username} | {message.content_type} | kod: {code}")
    del last_posts[:-5]
    logging.info("Kanal xabari: %s", last_posts[-1])

    if from_channel(message, FILM1):
        parsed = parse_collection(message.text)
        if parsed:
            code, title, buttons = parsed
            db("INSERT OR REPLACE INTO collections VALUES (?, ?)", (code, title))
            db("DELETE FROM collection_buttons WHERE collection_code=?", (code,))
            for name, movie_code in buttons:
                db("INSERT INTO collection_buttons (collection_code, button_name, movie_code) VALUES (?, ?, ?)",
                   (code, name, movie_code))
        else:
            save_movie(message, 1)
    elif from_channel(message, FILM2):
        save_movie(message, 2)
    elif from_channel(message, FILM4) and not message.edit_date:
        await broadcast(message)


async def broadcast(message: Message):
    for user in db("SELECT id FROM users"):
        for _ in range(3):
            try:
                await message.bot.copy_message(user["id"], message.chat.id, message.message_id)
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after)
            except TelegramForbiddenError:
                db("DELETE FROM users WHERE id=?", (user["id"],))
                break
            except Exception as e:
                logging.warning("Yuborilmadi %s: %s", user["id"], e)
                break
        await asyncio.sleep(0.05)


# ========== PASTKI MENYU ==========
def get_folder(user_id):
    rows = db("SELECT folder FROM users WHERE id=?", (user_id,))
    return rows[0]["folder"] if rows else 0


def set_folder(user_id, folder):
    db("UPDATE users SET folder=? WHERE id=?", (folder, user_id))


def children(folder):
    return db("SELECT * FROM menu WHERE parent=? ORDER BY id", (folder,))


def menu_keyboard(folder):
    keys = [KeyboardButton(text=x["name"]) for x in children(folder)]
    rows = [keys[i:i + 2] for i in range(0, len(keys), 2)]
    if folder:
        rows.append([KeyboardButton(text=BACK), KeyboardButton(text=HOME)])
    if not rows:
        return ReplyKeyboardRemove()
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


async def show_menu(message: Message, folder: int, text: str):
    set_folder(message.from_user.id, folder)
    await message.answer(text, reply_markup=menu_keyboard(folder))


def delete_button(button_id):
    for child in children(button_id):
        delete_button(child["id"])
    db("DELETE FROM menu WHERE id=?", (button_id,))


# ========== /start ==========
@dp.message(CommandStart())
async def start_handler(message: Message, command: CommandObject, state: FSMContext):
    await state.clear()
    arg = (command.args or "").strip()
    if arg.startswith("f2_"):
        await deliver_movie(message.bot, message.chat.id, arg[3:], source=2)
        return
    if arg.isdigit():
        if not await send_collection(message, arg):
            await deliver_movie(message.bot, message.chat.id, arg)
        return
    start_keys = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔢 Kino kodi", callback_data="kod"),
         InlineKeyboardButton(text="👤 Admin", url=ADMIN_URL)],
        [InlineKeyboardButton(text="🎬 Kinolar", url=SITE_URL)],
    ])
    await message.answer(
        "Assalomu alaykum! 👋\n"
        "Marvel, DC, klassik kinolar va multfilmlar o‘zbek tilida 🎬\n"
        "Kino kodini yuboring yoki tugmalardan foydalaning 👇",
        reply_markup=start_keys)
    set_folder(message.from_user.id, 0)
    if children(0):
        await message.answer("📂 Menyu", reply_markup=menu_keyboard(0))


@dp.callback_query(F.data == "kod")
async def ask_code(callback: CallbackQuery):
    await callback.answer()
    await callback.bot.send_message(callback.from_user.id, "🔢 Kino yoki to‘plam kodini yuboring 🎬👇")


# ========== ADMIN: TUGMALAR ==========
def cmd(name):
    return Command(name, ignore_case=True)


@dp.message(cmd("holat"), F.func(is_admin))
async def status(message: Message):
    bot = message.bot
    me = await bot.get_me()
    lines = [f"Bot: @{me.username}",
             f"Inline: {'yoqilgan' if me.supports_inline_queries else 'O‘CHIQ (/setinline)'}"]
    for name in (FILM1, FILM2, FILM4):
        try:
            chat = await bot.get_chat(f"@{name}")
            member = await bot.get_chat_member(chat.id, me.id)
            lines.append(f"@{name}: {member.status.value}")
        except Exception as e:
            lines.append(f"@{name}: XATO - {e}")
    for source in (1, 2):
        count = db("SELECT COUNT(*) AS n FROM films WHERE source=?", (source,))[0]["n"]
        lines.append(f"Film {source} bazada: {count} ta")
    lines.append("Oxirgi kanal xabarlari:")
    lines += last_posts or ["hali kelmagan"]
    await message.answer("\n".join(lines))


@dp.message(cmd("tugma"), F.func(is_admin))
async def tugma_start(message: Message, state: FSMContext):
    await state.set_state(Edit.menu)
    await show_menu(message, get_folder(message.from_user.id),
                    "🛠 Tahrirlash rejimi.\n/button - tugma qo‘shish\n/delete - o‘chirish\n"
                    "/cancel - bekor qilish\n/done - yakunlash\n\n"
                    "Ichiga tugma qo‘shish uchun avval o‘sha tugmani bosing.")


@dp.message(cmd("button"), F.func(is_admin))
async def add_start(message: Message, state: FSMContext):
    await state.set_state(Edit.name)
    await message.answer("✏️ Tugma nomini yuboring:")


@dp.message(cmd("delete"), F.func(is_admin))
async def delete_start(message: Message, state: FSMContext):
    folder = get_folder(message.from_user.id)
    if not children(folder):
        await message.answer("Bu bo‘limda o‘chiriladigan tugma yo‘q.")
        return
    await state.set_state(Edit.delete)
    await show_menu(message, folder, "🗑 O‘chiriladigan tugmani bosing (ichidagilari ham o‘chadi):")


@dp.message(cmd("cancel"), StateFilter(Edit), F.func(is_admin))
async def cancel(message: Message, state: FSMContext):
    await state.set_state(Edit.menu)
    await show_menu(message, get_folder(message.from_user.id), "↩️ Bekor qilindi.")


@dp.message(cmd("done"), StateFilter(Edit), F.func(is_admin))
async def done(message: Message, state: FSMContext):
    await state.clear()
    await show_menu(message, 0, "✅ Tugmalar saqlandi.")


@dp.message(Edit.name, F.text & ~F.text.startswith("/"))
async def add_name(message: Message, state: FSMContext):
    name = message.text.strip()
    folder = get_folder(message.from_user.id)
    if name in (BACK, HOME) or any(x["name"] == name for x in children(folder)):
        await message.answer("Bu nom band. Boshqa nom yuboring.")
        return
    await state.update_data(name=name, folder=folder)
    await state.set_state(Edit.code)
    await message.answer("🔢 Kino kodini yuboring (masalan 0001).\nFaqat ichki tugmalar bo‘lsa: -")


@dp.message(Edit.code, F.text & ~F.text.startswith("/"))
async def add_code(message: Message, state: FSMContext):
    code = message.text.strip()
    if code != "-" and not code.isdigit():
        await message.answer("Faqat raqamli kod yoki - yuboring.")
        return
    data = await state.get_data()
    db("INSERT INTO menu (parent, name, code) VALUES (?, ?, ?)",
       (data["folder"], data["name"], None if code == "-" else code))
    await state.set_state(Edit.menu)
    await show_menu(message, data["folder"], "✅ Tugma qo‘shildi. Yana: /button, tugatish: /done")


# ========== MATN: TUGMALAR VA KODLAR ==========
@dp.message(F.text & ~F.text.startswith("/"))
async def text_handler(message: Message, state: FSMContext):
    text = message.text.strip()
    user_id = message.from_user.id
    folder = get_folder(user_id)
    mode = await state.get_state()

    if text == HOME:
        await show_menu(message, 0, HOME)
        return
    if text == BACK:
        rows = db("SELECT parent FROM menu WHERE id=?", (folder,))
        await show_menu(message, rows[0]["parent"] if rows else 0, BACK)
        return

    button = next((x for x in children(folder) if x["name"] == text), None)
    if button:
        if mode == Edit.delete.state:
            delete_button(button["id"])
            await state.set_state(Edit.menu)
            await show_menu(message, folder, "🗑 O‘chirildi.")
        elif mode == Edit.menu.state:
            await show_menu(message, button["id"], f"📂 {text}")
        else:
            if children(button["id"]):
                await show_menu(message, button["id"], f"📂 {text}")
            if button["code"]:
                await deliver_movie(message.bot, message.chat.id, button["code"])
        return

    if text.isdigit() and not await send_collection(message, text):
        await deliver_movie(message.bot, message.chat.id, text)


# ========== ADMIN YUKLASHI (Film 1 ga) ==========
@dp.message(StateFilter(None), F.photo | F.video | F.document, F.func(is_admin))
async def admin_upload(message: Message):
    code = save_movie(message, 1)
    await message.answer(f"✅ Kino saqlandi. Kod: {code}" if code else
                         "Izohga kino nomi va kodini yozing:\nTemir odam\n0005")


# ========== INLINE QIDIRUV (faqat Film 2) ==========
@dp.inline_query()
async def inline_search(query: InlineQuery):
    text = query.query.strip()
    share = re.fullmatch(r"share:((?:f2_)?\d+)", text)
    if share:
        link = f"https://t.me/{BOT_USERNAME}?start={share.group(1)}"
        await query.answer([InlineQueryResultArticle(
            id="share", title="📤 Kinoni ulashish", description="Yuborish uchun bosing",
            input_message_content=InputTextMessageContent(message_text=SHARE_TEXT),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="🎬 Kinoni ko‘rish", url=link)]]))],
            cache_time=1, is_personal=True)
        return
    if not text:
        await query.answer([], cache_time=1, is_personal=True,
                           button=InlineQueryResultsButton(text="Kino nomini yozing", start_parameter="menu"))
        return
    rows = db("SELECT * FROM films WHERE source=2 AND (title LIKE ? OR code LIKE ?) ORDER BY title LIMIT 30",
              (f"%{text}%", f"%{text}%"))
    results = []
    for m in rows:
        title = (m["title"] or f"Kino {m['code']}")[:256]
        common = dict(id=f"f2_{m['code']}"[:64], caption=title, reply_markup=movie_keyboard(m))
        if m["media_type"] == "photo":
            results.append(InlineQueryResultCachedPhoto(photo_file_id=m["file_id"], title=title, **common))
        elif m["media_type"] == "video":
            results.append(InlineQueryResultCachedVideo(video_file_id=m["file_id"], title=title, **common))
        else:
            results.append(InlineQueryResultCachedDocument(document_file_id=m["file_id"], title=title, **common))
    await query.answer(results, cache_time=1, is_personal=True)


# ========== ISHGA TUSHIRISH ==========
async def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN Variables ichida kiritilmagan.")
    logging.basicConfig(level=logging.INFO)
    init_db()
    bot = Bot(TOKEN)
    try:
        await bot.delete_webhook()  # webhook qolgan bo'lsa, polling ishlamaydi
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
