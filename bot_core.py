import os
import re
import logging
import psycopg

from psycopg.rows import dict_row
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message

dp = Dispatcher()

ADMIN_IDS = {
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
}

DATABASE_URL = os.getenv("DATABASE_URL", "")


def db(query, params=(), fetch=False):
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL kiritilmagan")

    with psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row
    ) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchall() if fetch else None


def init_db():
    db("""
        CREATE TABLE IF NOT EXISTS movies (
            code TEXT PRIMARY KEY,
            file_id TEXT NOT NULL,
            media_type TEXT NOT NULL,
            title TEXT
        )
    """)


def save_movie(message: Message):
    caption = (message.caption or "").strip()
    if not caption:
        return None

    parts = caption.split(maxsplit=1)
    code = parts[0]

    if not re.fullmatch(r"\d+", code):
        return None

    title = parts[1].strip() if len(parts) > 1 else ""

    if message.video:
        file_id = message.video.file_id
        media_type = "video"
    elif message.document:
        file_id = message.document.file_id
        media_type = "document"
    else:
        return None

    db("""
        INSERT INTO movies (code, file_id, media_type, title)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (code) DO UPDATE SET
        file_id = EXCLUDED.file_id,
        media_type = EXCLUDED.media_type,
        title = EXCLUDED.title
    """, (code, file_id, media_type, title))

    return code


async def deliver_movie(message: Message, code: str):
    rows = db(
        "SELECT * FROM movies WHERE code = %s",
        (code.strip(),),
        fetch=True
    )

    if not rows:
        await message.answer("Bu kod bo‘yicha kino topilmadi.")
        return

    movie = rows[0]
    title = (movie["title"] or "").strip()[:1024] or None

    if movie["media_type"] == "video":
        await message.answer_video(
            video=movie["file_id"],
            caption=title,
            parse_mode=None
        )
    else:
        await message.answer_document(
            document=movie["file_id"],
            caption=title,
            parse_mode=None
        )


def is_admin(message):
    return bool(
        message.from_user
        and message.from_user.id in ADMIN_IDS
    )


@dp.message(CommandStart())
async def start_handler(message: Message, command: CommandObject):
    if command.args:
        await deliver_movie(message, command.args)
    else:
        await message.answer(
            "Assalomu alaykum! Kino kodini yuboring. Masalan: 0001"
        )


@dp.channel_post(F.video | F.document)
async def channel_handler(message: Message):
    code = save_movie(message)
    if code:
        logging.info("Kino saqlandi: %s", code)


@dp.message(F.video | F.document)
async def admin_upload(message: Message):
    if not is_admin(message):
        return

    code = save_movie(message)
    if code:
        await message.answer(f"Kino saqlandi: {code}")
    else:
        await message.answer("Caption: 0001 Joker shaklida bo‘lsin.")


@dp.message(Command("rename"))
async def rename_handler(message: Message, command: CommandObject):
    if not is_admin(message):
        return

    if not command.args:
        await message.answer("Ishlatish: /rename 0001 Joker")
        return

    parts = command.args.split(maxsplit=1)
    if len(parts) != 2 or not parts[0].isdigit():
        await message.answer("Format: /rename 0001 Joker")
        return

    code, title = parts
    db(
        "UPDATE movies SET title = %s WHERE code = %s",
        (title.strip(), code)
    )
    await message.answer(f"{code} nomi yangilandi: {title}")


@dp.message(Command("myid"))
async def myid(message: Message):
    if message.from_user:
        await message.answer(f"Telegram ID: {message.from_user.id}")


@dp.message(Command("list"))
async def list_movies(message: Message):
    if not is_admin(message):
        return

    rows = db(
        "SELECT code, title FROM movies ORDER BY code",
        fetch=True
    )

    if not rows:
        await message.answer("Bazaga kino qo‘shilmagan.")
        return

    text = "\n".join(
        f'{r["code"]} — {r["title"] or "Nomsiz"}'
        for r in rows
    )
    await message.answer(text[:4000])


@dp.message(Command("del"))
async def delete_movie(message: Message, command: CommandObject):
    if not is_admin(message):
        return

    if not command.args:
        await message.answer("Ishlatish: /del 0001")
        return

    db(
        "DELETE FROM movies WHERE code = %s",
        (command.args.strip(),)
    )
    await message.answer("Kino o‘chirildi.")


@dp.message(F.text & ~F.text.startswith("/"))
async def code_handler(message: Message):
    await deliver_movie(message, message.text)


init_db()