
import asyncio
import logging
import os
import re
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message,
    InlineKeyboardButton,
    InlineKeyboardMarkup
)


# ==================================
# SOZLAMALAR
# ==================================

TOKEN = os.getenv("BOT_TOKEN", "").strip()

ADMIN_IDS = {
    int(value.strip())
    for value in os.getenv("ADMIN_IDS", "").split(",")
    if value.strip().isdigit()
}

DB_PATH = os.getenv("DB_PATH", "movies.db")

BOT_USERNAME = "UzbekTarjimaFilmbot"

dp = Dispatcher(storage=MemoryStorage())


# ==================================
# BUTTON YARATISH HOLATLARI
# ==================================

class ButtonCreator(StatesGroup):
    message_text = State()
    button_name = State()
    button_url = State()


# ==================================
# DATABASE
# ==================================

def db_execute(query, params=(), fetch=False):
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row

    try:
        cursor = connection.execute(query, params)
        result = cursor.fetchall() if fetch else None
        connection.commit()
        return result
    finally:
        connection.close()


def init_db():
    db_execute("""
        CREATE TABLE IF NOT EXISTS movies (
            code TEXT PRIMARY KEY,
            file_id TEXT NOT NULL,
            media_type TEXT NOT NULL,
            title TEXT
        )
    """)


# ==================================
# ADMIN TEKSHIRISH
# ==================================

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

    db_execute(
        """
        INSERT INTO movies (code, file_id, media_type, title)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(code) DO UPDATE SET
            file_id=excluded.file_id,
            media_type=excluded.media_type,
            title=excluded.title
        """,
        (code, file_id, media_type, title)
    )

    return code


# ==================================
# KINO YUBORISH
# ==================================

async def deliver_movie(message: Message, code: str):
    rows = db_execute(
        """
        SELECT file_id, media_type, title
        FROM movies
        WHERE code = ?
        """,
        (code.strip(),),
        fetch=True
    )

    if not rows:
        await message.answer(
            "Bu kod bo‘yicha kino topilmadi."
        )
        return

    movie = rows[0]

    caption = (
        (movie["title"] or "").strip()[:1024] or None
    )

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="kinolar",
                    url=f"https://t.me/{BOT_USERNAME}?start"
                )
            ]
        ]
    )

    if movie["media_type"] == "video":
        await message.answer_video(
            video=movie["file_id"],
            caption=caption,
            reply_markup=keyboard,
            protect_content=True
        )
    else:
        await message.answer_document(
            document=movie["file_id"],
            caption=caption,
            reply_markup=keyboard,
            protect_content=True
        )


# ==================================
# KANAL POSTIDAN TUGMA YARATISH
# ==================================

def parse_channel_button_post(text):
    """
    Format:

    Birlashma0005(Temir odam)

    1.https://t.me/UzbekTarjimaFilmbot?start=0002
    2.https://t.me/UzbekTarjimaFilmbot?start=0003
    """

    lines = text.strip().splitlines()

    if not lines:
        return None

    header = lines[0].strip()

    match = re.fullmatch(
        r"Birlashma\d+\((.+)\)",
        header,
        re.IGNORECASE
    )

    if not match:
        return None

    title = match.group(1).strip()
    buttons = []

    for line in lines[1:]:
        line = line.strip()

        if not line:
            continue

        item = re.match(
            r"^\d+\s*[.)]\s*(https?://\S+)$",
            line,
            re.IGNORECASE
        )

        if not item:
            continue

        url = item.group(1).rstrip(".,)")

        if not re.match(r"^https://t\.me/", url, re.IGNORECASE):
            continue

        buttons.append({
            "name": str(len(buttons) + 1),
            "url": url
        })

        if len(buttons) >= 100:
            break

    if not buttons:
        return None

    return title, buttons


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

    return InlineKeyboardMarkup(
        inline_keyboard=rows
    )


@dp.channel_post(F.text)
async def channel_button_post_handler(message: Message):
    parsed = parse_channel_button_post(message.text or "")

    if not parsed:
        return

    title, buttons = parsed
    keyboard = make_inline_keyboard(buttons)

    await message.answer(
        title,
        reply_markup=keyboard
    )

    logging.info(
        "Kanal tugmalari yaratildi: %s, %s ta",
        title,
        len(buttons)
    )


# ==================================
# ADMIN UCHUN /button
# ==================================

@dp.message(Command("button"))
async def button_start(
    message: Message,
    state: FSMContext
):
    if not is_admin(message):
        return

    await state.clear()
    await state.update_data(buttons=[])
    await state.set_state(ButtonCreator.message_text)

    await message.answer(
        "YANGI XABAR YARATISH\n\n"
        "Xabar matnini yuboring:"
    )


# XABAR MATNI
@dp.message(ButtonCreator.message_text, F.text)
async def button_message_text(
    message: Message,
    state: FSMContext
):
    if message.text.startswith("/"):
        await message.answer(
            "Xabar matnini kiriting yoki /cancel yozing."
        )
        return

    await state.update_data(
        message_text=message.text.strip()
    )

    await state.set_state(ButtonCreator.button_name)

    await message.answer(
        "1-tugma nomini kiriting:"
    )


# TUGMA NOMI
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


# TUGMA HAVOLASI
@dp.message(
    ButtonCreator.button_url,
    F.text & ~F.text.startswith("/")
)
async def button_url(
    message: Message,
    state: FSMContext
):
    url = message.text.strip()

    if not re.match(r"^https?://\S+$", url, re.IGNORECASE):
        await message.answer(
            "Havola noto‘g‘ri.\n"
            "https:// bilan boshlanadigan havola yuboring."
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

    if count >= 100:
        await send_created_button(message, state)
        return

    await state.set_state(ButtonCreator.button_name)

    await message.answer(
        f"SAQLANDI: {count} ta tugma.\n\n"
        "Yana tugma qo‘shish uchun nomini yozing.\n"
        "Tugatish uchun /done yozing."
    )

# ==================================
# TUGMALARNI JOYLASHTIRISH
# ==================================

async def send_created_button(
    message: Message,
    state: FSMContext
):
    data = await state.get_data()

    text = data.get("message_text", "")
    buttons = data.get("buttons", [])

    if not buttons:
        await message.answer(
            "Avval kamida bitta tugma qo‘shing."
        )
        return

    keyboard = make_inline_keyboard(buttons)

    await message.answer(
        text,
        reply_markup=keyboard
    )

    await message.answer(
        f"Xabar yuborildi!\n"
        f"Tugmalar soni: {len(buttons)} ta."
    )

    await state.clear()


# ==================================
# YAKUNLASH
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
            "Tugma yaratish jarayoni boshlanmagan."
        )
        return

    await send_created_button(message, state)


# ==================================
# BEKOR QILISH
# ==================================

@dp.message(Command("cancel"))
async def cancel_button(
    message: Message,
    state: FSMContext
):
    if not is_admin(message):
        return

    await state.clear()

    await message.answer(
        "Xabar yaratish bekor qilindi."
    )


# ==================================
# ASOSIY BOT BUYRUQLARI
# ==================================

@dp.message(CommandStart())
async def start_handler(
    message: Message,
    command: CommandObject
):
    if command.args:
        await deliver_movie(message, command.args)
    else:
        await message.answer(
            "Assalomu alaykum!\n"
            "Kino kodini yuboring. Masalan: 0001"
        )


@dp.message(Command("myid"))
async def my_id_handler(message: Message):
    if message.from_user:
        await message.answer(
            f"Telegram ID: {message.from_user.id}"
        )


# ==================================
# ADMIN BOTGA VIDEO YUBORSA
# ==================================

@dp.message(F.video | F.document)
async def admin_upload_handler(message: Message):
    if not is_admin(message):
        return

    code = save_movie_post(message)

    if code:
        await message.answer(
            f"Kino saqlandi. Kod: {code}"
        )
    else:
        await message.answer(
            "Video izohiga kod va nom yozing.\n"
            "Misol: 0001 Joker"
        )


# ==================================
# KANALDAN KINOLARNI SAQLASH
# ==================================

@dp.channel_post(F.video | F.document)
async def channel_post_handler(message: Message):
    code = save_movie_post(message)

    if code:
        logging.info(
            "Kanal videosi saqlandi: %s",
            code
        )
    else:
        logging.warning(
            "Kanal posti saqlanmadi."
        )


# ==================================
# KINOLAR RO‘YXATI
# ==================================

@dp.message(Command("list"))
async def list_handler(message: Message):
    if not is_admin(message):
        return

    rows = db_execute(
        "SELECT code, title FROM movies ORDER BY code",
        fetch=True
    )

    if not rows:
        await message.answer(
            "Bazaga hali kino qo‘shilmagan."
        )
        return

    result = "\n".join(
        f'{row["code"]} — {row["title"] or "Nomsiz"}'
        for row in rows
    )

    await message.answer(result[:4000])


# ==================================
# KINO O‘CHIRISH
# ==================================

@dp.message(Command("del"))
async def delete_handler(
    message: Message,
    command: CommandObject
):
    if not is_admin(message):
        return

    if not command.args:
        await message.answer(
            "Ishlatish: /del 0001"
        )
        return

    db_execute(
        "DELETE FROM movies WHERE code = ?",
        (command.args.strip(),)
    )

    await message.answer("Kino o‘chirildi.")


# ==================================
# FOYDALANUVCHI KOD YUBORSA
# ==================================

@dp.message(F.text & ~F.text.startswith("/"))
async def code_handler(message: Message):
    await deliver_movie(message, message.text)


# ==================================
# BOTNI ISHGA TUSHIRISH
# ==================================

async def main():
    if not TOKEN:
        raise RuntimeError(
            "Railway Variables ichida BOT_TOKEN kiritilmagan."
        )

    logging.basicConfig(level=logging.INFO)

    init_db()

    bot = Bot(TOKEN)

    try:
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types()
        )
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
