
import asyncio
import logging
import os
import re
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart, CommandObject
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)

# =========================
# SOZLAMALAR
# =========================

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_IDS = [
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
]

BOT_USERNAME = "UzbekTarjimaFilmbot"
DB_PATH = os.getenv("DB_PATH", "movies.db")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN topilmadi!")

logging.basicConfig(level=logging.INFO)

bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)

dp = Dispatcher(storage=MemoryStorage())


# =========================
# BAZA
# =========================

def db_connect():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    conn = db_connect()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS movies (
            code TEXT PRIMARY KEY,
            file_id TEXT NOT NULL,
            media_type TEXT NOT NULL,
            title TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS collections (
            code TEXT PRIMARY KEY,
            title TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS collection_buttons (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            collection_code TEXT NOT NULL,
            button_name TEXT NOT NULL,
            movie_code TEXT NOT NULL,
            FOREIGN KEY(collection_code)
                REFERENCES collections(code)
                ON DELETE CASCADE
        )
    """)

    conn.commit()
    conn.close()


def is_admin(user_id):
    return user_id in ADMIN_IDS


def save_movie(code, file_id, media_type, title=""):
    conn = db_connect()
    conn.execute("""
        INSERT OR REPLACE INTO movies
        (code, file_id, media_type, title)
        VALUES (?, ?, ?, ?)
    """, (code, file_id, media_type, title))
    conn.commit()
    conn.close()


def get_movie(code):
    conn = db_connect()
    row = conn.execute("""
        SELECT file_id, media_type, title
        FROM movies WHERE code = ?
    """, (code,)).fetchone()
    conn.close()
    return row


def save_collection(code, title, buttons):
    conn = db_connect()
    cur = conn.cursor()

    cur.execute(
        "INSERT OR REPLACE INTO collections (code, title) VALUES (?, ?)",
        (code, title)
    )

    cur.execute(
        "DELETE FROM collection_buttons WHERE collection_code = ?",
        (code,)
    )

    for name, movie_code in buttons:
        cur.execute("""
            INSERT INTO collection_buttons
            (collection_code, button_name, movie_code)
            VALUES (?, ?, ?)
        """, (code, name, movie_code))

    conn.commit()
    conn.close()


def get_collection(code):
    conn = db_connect()

    collection = conn.execute("""
        SELECT title FROM collections WHERE code = ?
    """, (code,)).fetchone()

    buttons = conn.execute("""
        SELECT button_name, movie_code
        FROM collection_buttons
        WHERE collection_code = ?
        ORDER BY id
    """, (code,)).fetchall()

    conn.close()

    if not collection:
        return None

    return collection[0], buttons


# =========================
# KINO VA TO'PLAM PARSER
# =========================

def parse_collection_post(text):
    if not text:
        return None

    lines = text.strip().splitlines()
    if not lines:
        return None

    match = re.match(
        r"^Birlashma(\d+)\((.+)\)$",
        lines[0].strip(),
        re.IGNORECASE
    )

    if not match:
        return None

    collection_code = match.group(1).strip()
    title = match.group(2).strip()

    buttons = []

    for line in lines[1:]:
        item = re.match(
            r"^\s*(\d+)\s*\.\s*https?://t\.me/[^?\s]+\?start=([A-Za-z0-9_-]+)\s*$",
            line
        )

        if item:
            button_name = item.group(1)
            movie_code = item.group(2)
            buttons.append((button_name, movie_code))

    if not buttons:
        return None

    return collection_code, title, buttons


# =========================
# KINO YUBORISH
# =========================

def movie_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text="kinolar",
                url=f"https://t.me/{BOT_USERNAME}"
            )
        ]]
    )


async def send_movie_to_chat(chat_id, code):
    movie = get_movie(code)

    if not movie:
        await bot.send_message(
            chat_id,
            f"❌ <b>{code}</b> kodli kino topilmadi."
        )
        return False

    file_id, media_type, title = movie
    caption = title or f"Kino kodi: {code}"

    if media_type == "video":
        await bot.send_video(
            chat_id=chat_id,
            video=file_id,
            caption=caption,
            reply_markup=movie_keyboard(),
            protect_content=True
        )

    elif media_type == "document":
        await bot.send_document(
            chat_id=chat_id,
            document=file_id,
            caption=caption,
            reply_markup=movie_keyboard(),
            protect_content=True
        )

    else:
        await bot.send_message(
            chat_id,
            "❌ Ushbu kino formati qo‘llab-quvvatlanmaydi."
        )
        return False

    return True


async def deliver_movie(message: Message, code: str):
    await send_movie_to_chat(message.chat.id, code)


# =========================
# TO'PLAM YUBORISH
# =========================

async def send_collection(message: Message, code: str):
    data = get_collection(code)

    if not data:
        return False

    title, buttons = data

    if not buttons:
        await message.answer("To‘plamda tugmalar mavjud emas.")
        return True

    keyboard_rows = []

    for i in range(0, len(buttons), 4):
        row = []

        for button_name, movie_code in buttons[i:i + 4]:
            row.append(
                InlineKeyboardButton(
                    text=button_name,
                    callback_data=f"movie:{movie_code}"
                )
            )

        keyboard_rows.append(row)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=keyboard_rows
    )

    await message.answer(
        f"🎬 <b>{title}</b>",
        reply_markup=keyboard,
        protect_content=True
    )

    return True


# =========================
# START VA KOD QABUL QILISH
# =========================

@dp.message(CommandStart())
async def start_handler(
    message: Message,
    command: CommandObject
):
    code = (command.args or "").strip()

    if not code:
        await message.answer(
            "Assalomu alaykum!\n\n"
            "Kino yoki to‘plam kodini yuboring."
        )
        return

    if await send_collection(message, code):
        return

    await deliver_movie(message, code)


@dp.message(F.text & ~F.text.startswith("/"))
async def code_handler(message: Message):
    code = message.text.strip()

    if await send_collection(message, code):
        return

    await deliver_movie(message, code)


# =========================
# TO'PLAM TUGMASI BOSILGANDA
# =========================

@dp.callback_query(F.data.startswith("movie:"))
async def collection_movie_callback(callback: CallbackQuery):
    movie_code = callback.data.split(":", 1)[1]

    await callback.answer()
    await send_movie_to_chat(
        callback.message.chat.id,
        movie_code
    )

# =========================
# KANALDAN TO'PLAM SAQLASH
# =========================

@dp.channel_post(F.text)
async def channel_collection_handler(message: Message):
    parsed = parse_collection_post(message.text)

    if not parsed:
        return

    code, title, buttons = parsed

    save_collection(code, title, buttons)

    logging.info(
        "To'plam saqlandi: %s | %s | %s ta tugma",
        code, title, len(buttons)
    )


# =========================
# KANALDAN KINO SAQLASH
# =========================

def parse_movie_caption(caption):
    if not caption:
        return None

    lines = caption.strip().splitlines()
    first_line = lines[0].strip()

    match = re.match(r"^(\d+)\s+(.+)$", first_line)

    if not match:
        return None

    return match.group(1), match.group(2).strip()


@dp.channel_post(F.video | F.document)
async def channel_movie_handler(message: Message):
    parsed = parse_movie_caption(message.caption)

    if not parsed:
        return

    code, title = parsed

    if message.video:
        save_movie(
            code,
            message.video.file_id,
            "video",
            title
        )

    elif message.document:
        save_movie(
            code,
            message.document.file_id,
            "document",
            title
        )

    logging.info("Kino saqlandi: %s - %s", code, title)


# =========================
# ADMINDAN KINO QABUL QILISH
# =========================

@dp.message(F.video | F.document)
async def admin_movie_handler(message: Message):
    if not message.from_user or not is_admin(message.from_user.id):
        return

    parsed = parse_movie_caption(message.caption)

    if not parsed:
        await message.answer(
            "Kino izohini quyidagicha yozing:\n"
            "<code>0001 Joker</code>"
        )
        return

    code, title = parsed

    if message.video:
        save_movie(
            code,
            message.video.file_id,
            "video",
            title
        )
    else:
        save_movie(
            code,
            message.document.file_id,
            "document",
            title
        )

    await message.answer(
        f"✅ Kino saqlandi!\n"
        f"Kod: <code>{code}</code>\n"
        f"Nomi: {title}"
    )


# =========================
# /MYID
# =========================

@dp.message(Command("myid"))
async def myid_handler(message: Message):
    await message.answer(
        f"Sizning ID raqamingiz:\n"
        f"<code>{message.from_user.id}</code>"
    )


# =========================
# /LIST
# =========================

@dp.message(Command("list"))
async def list_handler(message: Message):
    if not message.from_user or not is_admin(message.from_user.id):
        return

    conn = db_connect()

    movies = conn.execute("""
        SELECT code, title FROM movies ORDER BY code
    """).fetchall()

    collections = conn.execute("""
        SELECT code, title FROM collections ORDER BY code
    """).fetchall()

    conn.close()

    result = ["<b>🎬 KINOLAR</b>"]

    if movies:
        for code, title in movies:
            result.append(
                f"<code>{code}</code> — {title or 'Nomsiz'}"
            )
    else:
        result.append("Kinolar mavjud emas.")

    result.append("\n<b>📚 TO'PLAMLAR</b>")

    if collections:
        for code, title in collections:
            result.append(
                f"<code>{code}</code> — {title}"
            )
    else:
        result.append("To‘plamlar mavjud emas.")

    text = "\n".join(result)

    for i in range(0, len(text), 4000):
        await message.answer(text[i:i + 4000])


# =========================
# /DEL
# =========================

@dp.message(Command("del"))
async def delete_handler(
    message: Message,
    command: CommandObject
):
    if not message.from_user or not is_admin(message.from_user.id):
        return

    code = (command.args or "").strip()

    if not code:
        await message.answer(
            "O‘chirish uchun kod yuboring:\n"
            "<code>/del 0001</code>"
        )
        return

    conn = db_connect()

    movie_result = conn.execute(
        "DELETE FROM movies WHERE code = ?",
        (code,)
    )

    collection_result = conn.execute(
        "DELETE FROM collections WHERE code = ?",
        (code,)
    )

    conn.execute(
        "DELETE FROM collection_buttons WHERE collection_code = ?",
        (code,)
    )

    conn.commit()
    conn.close()

    if movie_result.rowcount or collection_result.rowcount:
        await message.answer(
            f"✅ <code>{code}</code> o‘chirildi."
        )
    else:
        await message.answer("Bunday kod topilmadi.")


# =========================
# BUTTON YARATISH FSM
# =========================

class ButtonCreator(StatesGroup):
    message_text = State()
    button_name = State()
    button_url = State()


@dp.message(Command("button"))
async def button_start(message: Message, state: FSMContext):
    if not message.from_user or not is_admin(message.from_user.id):
        return

    await state.clear()
    await state.set_state(ButtonCreator.message_text)

    await message.answer(
        "Yuboriladigan xabar matnini kiriting:"
    )


@dp.message(
    ButtonCreator.message_text,
    F.text & ~F.text.startswith("/")
)
async def button_get_text(message: Message, state: FSMContext):
    await state.update_data(
        message_text=message.text,
        buttons=[]
    )

    await state.set_state(ButtonCreator.button_name)

    await message.answer(
        "Birinchi tugma nomini yuboring.\n"
        "Tugatish uchun /done yozing."
    )


@dp.message(
    ButtonCreator.button_name,
    F.text & ~F.text.startswith("/")
)
async def button_get_name(message: Message, state: FSMContext):
    data = await state.get_data()
    buttons = data.get("buttons", [])

    if len(buttons) >= 100:
        await message.answer(
            "100 ta tugma chegarasiga yetdingiz. /done yozing."
        )
        return

    await state.update_data(
        current_button_name=message.text.strip()
    )

    await state.set_state(ButtonCreator.button_url)

    await message.answer(
        "Endi shu tugmaning URL havolasini yuboring:"
    )


@dp.message(
    ButtonCreator.button_url,
    F.text & ~F.text.startswith("/")
)
async def button_get_url(message: Message, state: FSMContext):
    url = message.text.strip()

    if not re.match(r"^https?://\S+$", url):
        await message.answer(
            "URL noto‘g‘ri. https:// bilan boshlanadigan havola yuboring."
        )
        return

    data = await state.get_data()
    buttons = data.get("buttons", [])

    name = data.get("current_button_name", "Tugma")

    buttons.append({
        "name": name,
        "url": url
    })

    await state.update_data(buttons=buttons)

    await state.set_state(ButtonCreator.button_name)

    await message.answer(
        f"✅ {name} tugmasi qo‘shildi.\n"
        f"Jami: {len(buttons)} ta.\n\n"
        "Yana tugma nomini yuboring yoki /done yozing."
    )


@dp.message(Command("done"))
async def button_done(message: Message, state: FSMContext):
    if not message.from_user or not is_admin(message.from_user.id):
        return

    current_state = await state.get_state()

    if current_state != ButtonCreator.button_name.state:
        await message.answer(
            "Avval /button orqali jarayonni boshlang "
            "va tugma URL manzilini kiriting."
        )
        return

    data = await state.get_data()

    text = data.get("message_text", "")
    buttons = data.get("buttons", [])

    if not buttons:
        await message.answer("Kamida bitta tugma qo‘shing.")
        return

    keyboard_rows = []

    for i in range(0, len(buttons), 4):
        row = []

        for item in buttons[i:i + 4]:
            row.append(
                InlineKeyboardButton(
                    text=item["name"],
                    url=item["url"]
                )
            )

        keyboard_rows.append(row)

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=keyboard_rows
    )

    await message.answer(
        text,
        reply_markup=keyboard,
        protect_content=True
    )

    await state.clear()


@dp.message(Command("cancel"))
async def button_cancel(message: Message, state: FSMContext):
    if not message.from_user or not is_admin(message.from_user.id):
        return

    await state.clear()
    await message.answer("Jarayon bekor qilindi.")


# =========================
# BOTNI ISHGA TUSHIRISH
# =========================

async def main():
    init_db()

    logging.info("Bot ishga tushmoqda...")

    await dp.start_polling(
        bot,
        allowed_updates=dp.resolve_used_update_types()
    )


if __name__ == "__main__":
    asyncio.run(main())
