import asyncio
import logging
import os
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message

TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
}
DB_PATH = os.getenv("DB_PATH", "movies.db")

dp = Dispatcher()


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS movies (
                code TEXT PRIMARY KEY,
                file_id TEXT NOT NULL,
                media_type TEXT NOT NULL,
                title TEXT DEFAULT ''
            )
        """)


def is_admin(message: Message):
    return bool(
        message.from_user
        and message.from_user.id in ADMIN_IDS
    )


def get_media(message: Message):
    if message.video:
        return message.video.file_id, "video"
    if message.document:
        return message.document.file_id, "document"
    return None, None


def save_movie(message: Message):
    caption = (message.caption or "").strip()

    if not caption:
        return None

    parts = caption.split(maxsplit=1)
    code = parts[0].strip()

    if not code.isdigit():
        return None

    title = parts[1].strip() if len(parts) > 1 else ""
    file_id, media_type = get_media(message)

    if not file_id:
        return None

    with db() as conn:
        conn.execute("""
            INSERT INTO movies (code, file_id, media_type, title)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(code) DO UPDATE SET
                file_id=excluded.file_id,
                media_type=excluded.media_type,
                title=excluded.title
        """, (code, file_id, media_type, title))

    return code


async def send_movie(message: Message, code: str):
    code = code.strip()

    with db() as conn:
        movie = conn.execute(
            "SELECT * FROM movies WHERE code = ?",
            (code,)
        ).fetchone()

    if not movie:
        await message.answer("Bu kod bo‘yicha kino topilmadi.")
        return

    title = (movie["title"] or "").strip()

    if movie["media_type"] == "video":
        await message.answer_video(
            video=movie["file_id"],
            caption=title or None
        )
    else:
        await message.answer_document(
            document=movie["file_id"],
            caption=title or None
        )


@dp.message(CommandStart())
async def start_handler(message: Message, command: CommandObject):
    if command.args:
        await send_movie(message, command.args)
    else:
        await message.answer(
            "Assalomu alaykum!\n\n"
            "Kino kodini yuboring.\n"
            "Masalan: 0001"
        )


@dp.message(Command("myid"))
async def myid_handler(message: Message):
    await message.answer(
        f"Sizning Telegram ID: {message.from_user.id}"
    )


@dp.message(F.video | F.document)
async def upload_handler(message: Message):
    if not is_admin(message):
        return

    code = save_movie(message)

    if code:
        await message.answer(f" Kino saqlandi!\nKod: {code}")
    else:
        await message.answer(
            "Video izohiga kod va nom yozing.\n"
            "Masalan: 0001 Joker"
        )


@dp.channel_post(F.video | F.document)
async def channel_handler(message: Message):
    code = save_movie(message)

    if code:
        logging.info("Kino saqlandi: %s", code)
    else:
        logging.warning("Kanal posti saqlanmadi.")


@dp.message(Command("rename"))
async def rename_handler(message: Message, command: CommandObject):
    if not is_admin(message):
        return

    if not command.args:
        await message.answer(
            "Ishlatish: /rename 0001 Joker"
        )
        return

    parts = command.args.split(maxsplit=1)

    if len(parts) < 2:
        await message.answer("Kino nomini ham yozing.")
        return

    code, title = parts[0], parts[1].strip()

    with db() as conn:
        result = conn.execute(
            "UPDATE movies SET title = ? WHERE code = ?",
            (title, code)
        )

    if result.rowcount:
        await message.answer("Kino nomi yangilandi.")
    else:
        await message.answer("Bunday kod topilmadi.")


@dp.message(Command("list"))
async def list_handler(message: Message):
    if not is_admin(message):
        return

    with db() as conn:
        movies = conn.execute(
            "SELECT code, title FROM movies ORDER BY code"
        ).fetchall()

    if not movies:
        await message.answer("Bazaga kino qo‘shilmagan.")
        return

    result = "\n".join(
        f'{m["code"]} — {m["title"] or "Nomsiz"}'
        for m in movies
    )

    for i in range(0, len(result), 4000):
        await message.answer(result[i:i + 4000])


@dp.message(Command("del"))
async def delete_handler(message: Message, command: CommandObject):
    if not is_admin(message):
        return

    if not command.args:
        await message.answer("Ishlatish: /del 0001")
        return

    with db() as conn:
        result = conn.execute(
            "DELETE FROM movies WHERE code = ?",
            (command.args.strip(),)
        )

    if result.rowcount:
        await message.answer("Kino o‘chirildi.")
    else:
        await message.answer("Bunday kod topilmadi.")


@dp.message(F.text & ~F.text.startswith("/"))
async def code_handler(message: Message):
    await send_movie(message, message.text)


async def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN sozlanmagan!")

    logging.basicConfig(level=logging.INFO)
    init_db()

    bot = Bot(token=TOKEN)

    try:
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types()
        )
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
