import asyncio
import logging
import os
import re
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)


# ==================================
# SOZLAMALAR
# ==================================

TOKEN = os.getenv("BOT_TOKEN", "").strip()

ADMIN_IDS = {
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
}

DB_PATH = os.getenv("DB_PATH", "movies.db")
BOT_USERNAME = "UzbekTarjimaFilmbot"

dp = Dispatcher(storage=MemoryStorage())


# ==================================
# HOLATLAR
# ==================================

class ButtonCreator(StatesGroup):
    content = State()
    button_name = State()
    button_url = State()


# ==================================
# DATABASE
# ==================================

def db_execute(query, params=(), fetch=False):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    try:
        cursor = conn.execute(query, params)
        result = cursor.fetchall() if fetch else None
        conn.commit()
        return result
    finally:
        conn.close()


def init_db():
    db_execute("""
        CREATE TABLE IF NOT EXISTS movies (
            code TEXT PRIMARY KEY,
            file_id TEXT NOT NULL,
            media_type TEXT NOT NULL,
            title TEXT
        )
    """)

    db_execute("""
        CREATE TABLE IF NOT EXISTS collections (
            code TEXT PRIMARY KEY,
            title TEXT NOT NULL
        )
    """)

    db_execute("""
        CREATE TABLE IF NOT EXISTS collection_buttons (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            collection_code TEXT NOT NULL,
            button_name TEXT NOT NULL,
            movie_code TEXT NOT NULL
        )
    """)


def is_admin(message: Message):
    return bool(
        message.from_user
        and message.from_user.id in ADMIN_IDS
    )


# ==================================
# KINO SAQLASH
# ==================================

def extract_media(message: Message):
    if message.video:
        return message.video.file_id, "video"

    if message.document:
        return message.document.file_id, "document"

    return None, None


def save_movie_post(message: Message):
    caption = (message.caption or "").strip()

    if not caption:
        return None

    parts = caption.split(maxsplit=1)

    code = parts[0].strip()
    title = parts[1].strip() if len(parts) > 1 else ""

    if not re.fullmatch(r"\d+", code):
        return None

    file_id, media_type = extract_media(message)

    if not file_id:
        return None

    db_execute("""
        INSERT INTO movies (code, file_id, media_type, title)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(code) DO UPDATE SET
            file_id=excluded.file_id,
            media_type=excluded.media_type,
            title=excluded.title
    """, (code, file_id, media_type, title))

    return code


# ==================================
# KINO YUBORISH
# ==================================

def movie_keyboard(code: str):
    return InlineKeyboardMarkup(
        inline_keyboard=[[
            InlineKeyboardButton(
                text="🎬 Kinoni olish",
                url=f"https://t.me/{BOT_USERNAME}?start={code}"
            )
        ]]
    )


async def deliver_movie(message: Message, code: str):
    rows = db_execute("""
        SELECT file_id, media_type, title
        FROM movies
        WHERE code = ?
    """, (code.strip(),), fetch=True)

    if not rows:
        await message.answer(
            "Bu kod bo‘yicha kino topilmadi."
        )
        return

    movie = rows[0]
    caption = (movie["title"] or "").strip()[:1024] or None

    if movie["media_type"] == "video":
        await message.answer_video(
            video=movie["file_id"],
            caption=caption,
            reply_markup=movie_keyboard(code),
            protect_content=True
        )

    else:
        await message.answer_document(
            document=movie["file_id"],
            caption=caption,
            reply_markup=movie_keyboard(code),
            protect_content=True
        )


# ==================================
# TO‘PLAMNI SAQLASH
# ==================================

def parse_collection(text):
    lines = (text or "").strip().splitlines()

    if not lines:
        return None

    match = re.fullmatch(
        r"Birlashma(\d+)\((.+)\)",
        lines[0].strip(),
        re.IGNORECASE
    )

    if not match:
        return None

    collection_code = match.group(1)
    title = match.group(2).strip()
    buttons = []

    for line in lines[1:]:
        item = re.match(
            r"^\s*(\d+)\s*[.)]\s*"
            r"https?://t\.me/[^?\s]+\?start=(\d+)\s*$",
            line.strip(),
            re.IGNORECASE
        )

        if item:
            buttons.append((
                item.group(1),
                item.group(2)
            ))

        if len(buttons) >= 100:
            break

    if not buttons:
        return None

    return collection_code, title, buttons


def save_collection(code, title, buttons):
    db_execute("""
        INSERT INTO collections (code, title)
        VALUES (?, ?)
        ON CONFLICT(code) DO UPDATE SET
            title=excluded.title
    """, (code, title))

    db_execute(
        "DELETE FROM collection_buttons WHERE collection_code=?",
        (code,)
    )

    for name, movie_code in buttons:
        db_execute("""
            INSERT INTO collection_buttons
            (collection_code, button_name, movie_code)
            VALUES (?, ?, ?)
        """, (code, name, movie_code))


def get_collection(code):
    collection = db_execute("""
        SELECT title
        FROM collections
        WHERE code=?
    """, (code,), fetch=True)

    if not collection:
        return None

    buttons = db_execute("""
        SELECT button_name, movie_code
        FROM collection_buttons
        WHERE collection_code=?
        ORDER BY id
    """, (code,), fetch=True)

    return collection[0]["title"], buttons


async def send_collection(message: Message, code: str):
    data = get_collection(code)

    if not data:
        return False

    title, buttons = data
    rows = []

    for i in range(0, len(buttons), 4):
        row = []

        for item in buttons[i:i + 4]:
            row.append(
                InlineKeyboardButton(
                    text=item["button_name"],
                    callback_data=f"movie:{item['movie_code']}"
                )
            )

        rows.append(row)

    await message.answer(
        f"🎬 <b>{title}</b>",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=rows
        ),
        protect_content=True
    )

    return True


@dp.callback_query(F.data.startswith("movie:"))
async def collection_movie_callback(callback: CallbackQuery):
    code = callback.data.split(":", 1)[1]

    await callback.answer()

    rows = db_execute("""
        SELECT file_id, media_type, title
        FROM movies
        WHERE code=?
    """, (code,), fetch=True)

    if not rows:
        await callback.message.answer(
            f"{code} kodi bo‘yicha kino topilmadi."
        )
        return

    movie = rows[0]
    caption = (movie["title"] or "").strip()[:1024] or None

    if movie["media_type"] == "video":
        await callback.message.answer_video(
            video=movie["file_id"],
            caption=caption,
            reply_markup=movie_keyboard(code),
            protect_content=True
        )

    else:
        await callback.message.answer_document(
            document=movie["file_id"],
            caption=caption,
            reply_markup=movie_keyboard(code),
            protect_content=True
        )


# ==================================
# KANALDAN TO‘PLAM QABUL QILISH
# ==================================

@dp.channel_post(F.text)
async def channel_collection_handler(message: Message):
    parsed = parse_collection(message.text or "")

    if not parsed:
        return

    code, title, buttons = parsed
    save_collection(code, title, buttons)

    logging.info(
        "To‘plam saqlandi: %s - %s",
        code,
        title
    )


# ==================================
# KANALDAN KINO SAQLASH
# ==================================

@dp.channel_post(F.video | F.document)
async def channel_movie_handler(message: Message):
    code = save_movie_post(message)

    if code:
        logging.info("Kino saqlandi: %s", code)


# ==================================
# /BUTTON — XABAR YARATISH
# ==================================

@dp.message(Command("button"))
async def button_start(
    message: Message,
    state: FSMContext
):
    if not is_admin(message):
        return

    await state.clear()
    await state.set_state(ButtonCreator.content)

    await message.answer(
        "Xabarni yuboring.\n\n"
        "Matn, rasm, video, ovozli xabar yoki hujjat "
        "yuborishingiz mumkin."
    )


# ==================================
# XABAR MATN, RASM, VIDEO, OVOZ
# ==================================

@dp.message(
    ButtonCreator.content,
    ~F.text.startswith("/")
)
async def button_content(
    message: Message,
    state: FSMContext
):
    await state.update_data(
        content_chat_id=message.chat.id,
        content_message_id=message.message_id,
        buttons=[]
    )

    await state.set_state(ButtonCreator.button_name)

    await message.answer(
        "✅ Xabar qabul qilindi.\n\n"
        "Endi birinchi tugma nomini yuboring."
    )


# ==================================
# TUGMA NOMI
# ==================================

@dp.message(
    ButtonCreator.button_name,
    F.text & ~F.text.startswith("/")
)
async def button_name(
    message: Message,
    state: FSMContext
):
    data = await state.get_data()
    buttons = data.get("buttons", [])

    if len(buttons) >= 100:
        await message.answer(
            "100 ta tugma limiti tugadi. /done yozing."
        )
        return

    name = message.text.strip()

    if not name:
        await message.answer("Tugma nomini kiriting.")
        return

    await state.update_data(
        current_button_name=name
    )

    await state.set_state(ButtonCreator.button_url)

    await message.answer(
        "Tugma havolasini yuboring:\n\n"
        "Masalan:\n"
        "https://t.me/UzbekTarjimaFilmbot?start=0002"
    )


# ==================================
# TUGMA HAVOLASI
# ==================================

@dp.message(
    ButtonCreator.button_url,
    F.text & ~F.text.startswith("/")
)
async def button_url(
    message: Message,
    state: FSMContext
):
    url = message.text.strip()

    if not re.fullmatch(r"https?://\S+", url, re.IGNORECASE):
        await message.answer(
            "Havola noto‘g‘ri. https:// bilan boshlansin."
        )
        return

    data = await state.get_data()
    buttons = data.get("buttons", [])

    buttons.append({
        "name": data["current_button_name"],
        "url": url
    })

    await state.update_data(buttons=buttons)

    count = len(buttons)

    await message.answer(
        f"SAQLANDI: {count} ta tugma.\n\n"
        "Yana tugma qo‘shish uchun nomini yozing.\n"
        "Tugatish uchun /done yozing."
    )

    if count >= 100:
        await send_created_button(message, state)
        return

    await state.set_state(ButtonCreator.button_name)


# ==================================
# TUGMALARNI JOYLASHTIRISH
# ==================================

def make_inline_keyboard(buttons):
    rows = []

    for i in range(0, len(buttons), 4):
        row = []

        for item in buttons[i:i + 4]:
            row.append(
                InlineKeyboardButton(
                    text=item["name"],
                    url=item["url"]
                )
            )

        rows.append(row)

    return InlineKeyboardMarkup(inline_keyboard=rows)


# ==================================
# YARATILGAN XABARNI YUBORISH
# ==================================

async def send_created_button(
    message: Message,
    state: FSMContext
):
    data = await state.get_data()

    buttons = data.get("buttons", [])

    if not buttons:
        await message.answer(
            "Avval kamida bitta tugma qo‘shing."
        )
        return

    keyboard = make_inline_keyboard(buttons)

    await message.bot.copy_message(
        chat_id=message.chat.id,
        from_chat_id=data["content_chat_id"],
        message_id=data["content_message_id"],
        reply_markup=keyboard,
        protect_content=True
    )

    await message.answer(
        f"✅ Xabar yuborildi!\n"
        f"Tugmalar soni: {len(buttons)} ta."
    )

    await state.clear()


# ==================================
# /DONE
# ==================================

@dp.message(Command("done"))
async def button_done(
    message: Message,
    state: FSMContext
):
    if not is_admin(message):
        return

    current_state = await state.get_state()

    if current_state == ButtonCreator.button_url.state:
        await message.answer(
            "Avval joriy tugmaning havolasini yuboring."
        )
        return

    if current_state != ButtonCreator.button_name.state:
        await message.answer(
            "Avval /button orqali xabar yaratishni boshlang."
        )
        return

    await send_created_button(message, state)
# ==================================
# /START — HAVOLA ORQALI KIRISH
# ==================================

@dp.message(CommandStart())
async def start_handler(
    message: Message,
    command: CommandObject
):
    code = (command.args or "").strip()

    if not code:
        await message.answer(
            "Assalomu alaykum!\n"
            "Kino yoki to‘plam kodini yuboring."
        )
        return

    if not re.fullmatch(r"\d+", code):
        await message.answer(
            "Kod faqat raqamlardan iborat bo‘lishi kerak."
        )
        return

    if await send_collection(message, code):
        return

    await deliver_movie(message, code)


# ==================================
# FOYDALANUVCHI KOD YUBORSA
# ==================================

@dp.message(F.text & ~F.text.startswith("/"))
async def code_handler(message: Message):
    code = message.text.strip()

    if not re.fullmatch(r"\d+", code):
        await message.answer(
            "Iltimos, kino yoki to‘plamning raqamli kodini yuboring."
        )
        return

    if await send_collection(message, code):
        return

    await deliver_movie(message, code)


# ==================================
# ADMINDAN KINO SAQLASH
# ==================================

@dp.message(F.video | F.document)
async def admin_upload_handler(message: Message):
    if not is_admin(message):
        return

    code = save_movie_post(message)

    if code:
        await message.answer(
            f"✅ Kino saqlandi. Kod: {code}"
        )
    else:
        await message.answer(
            "Video yoki hujjat izohiga kod va nom yozing.\n"
            "Masalan: <code>0001 Joker</code>"
        )


# ==================================
# BOTNI ISHGA TUSHIRISH
# ==================================

async def main():
    if not TOKEN:
        raise RuntimeError(
            "BOT_TOKEN Railway Variables ichida kiritilmagan."
        )

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s"
    )

    init_db()

    bot = Bot(
        token=TOKEN,
        default=DefaultBotProperties(
            parse_mode=ParseMode.HTML
        )
    )

    try:
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types()
        )
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())

# ==================================
# /CANCEL
# ==================================

@dp.message(Command("cancel"))
async def cancel_button(
    message: Message,
    state: FSMContext
):
    if not is_admin(message):
        return

    await state.clear()
    await message.answer("Xabar yaratish bekor qilindi.")