"""Kino boti: foydalanuvchi kod yozadi, bot kinoni yuboradi.

Admin botga video yuborishi yoki kanalga joylashi mumkin.
Caption misoli: 0001 Joker
"""
import asyncio
import logging
import os
import sqlite3

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

TOKEN = os.getenv("BOT_TOKEN", "")
ADMINS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}
DB_PATH = os.getenv("DB_PATH", "movies.db")

dp = Dispatcher()


def run(sql, args=(), fetch=False):
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        cur = con.execute(sql, args)
        rows = cur.fetchall() if fetch else None
        con.commit()
        return rows
    finally:
        con.close()


def init_db():
    run(
        "CREATE TABLE IF NOT EXISTS movies("
        "code TEXT PRIMARY KEY, file_id TEXT NOT NULL, "
        "kind TEXT NOT NULL, title TEXT)"
    )


def save_movie(message: Message):
    """Video/document file_id ni captiondagi kod va nom bilan bazaga yozadi."""
    caption = (message.caption or "").strip()
    if not caption:
        return None

    parts = caption.split(maxsplit=1)
    code = parts[0].strip()
    title = parts[1].strip() if len(parts) > 1 else None

    if message.video:
        file_id, kind = message.video.file_id, "video"
    elif message.document:
        file_id, kind = message.document.file_id, "document"
    else:
        return None

    run(
        "INSERT INTO movies(code, file_id, kind, title) VALUES(?,?,?,?) "
        "ON CONFLICT(code) DO UPDATE SET file_id=excluded.file_id, "
        "kind=excluded.kind, title=excluded.title",
        (code, file_id, kind, title),
    )
    return code


async def send_movie(message: Message, code: str):
    code = code.strip()
    rows = run("SELECT * FROM movies WHERE code = ?", (code,), fetch=True)
    if not rows:
        await message.answer("Kino topilmadi. Kodni tekshirib, qayta yuboring.")
        return

    movie = rows[0]
    caption = movie["title"] or None
    if movie["kind"] == "video":
        await message.answer_video(movie["file_id"], caption=caption)
    else:
        await message.answer_document(movie["file_id"], caption=caption)


@dp.message(CommandStart())
async def start(message: Message, command: CommandObject):
    if command.args:
        await send_movie(message, command.args)
        return
    await message.answer(
        "Salom! Kino kodini yozib yuboring, men kinoni sizga jo'nataman.\n"
        "Kodni saytdan topasiz."
    )


@dp.message(Command("myid"))
async def myid(message: Message):
    await message.answer(f"Sizning ID: {message.from_user.id}")


def is_admin(message: Message) -> bool:
    return message.from_user is not None and message.from_user.id in ADMINS


# Admin botga shaxsiy xabar orqali video yuborsa ham saqlanadi.
@dp.message(F.video | F.document)
async def admin_add(message: Message):
    if not is_admin(message):
        return
    code = save_movie(message)
    if not code:
        await message.answer("Izohga kod va nom yozing. Masalan: 0001 Joker")
        return
    await message.answer(f"Saqlandi. Kod: {code}")


# Kanalga yangi joylangan video/document avtomatik saqlanadi.
@dp.channel_post(F.video | F.document)
async def save_channel_movie(message: Message):
    code = save_movie(message)
    if code:
        logging.info("Kanal videosi saqlandi: %s", code)
    else:
        logging.warning("Kanal postida kodli caption topilmadi: %s", message.chat.id)


@dp.message(Command("list"))
async def list_movies(message: Message):
    if not is_admin(message):
        return
    rows = run("SELECT code, title FROM movies ORDER BY code", fetch=True)
    if not rows:
        await message.answer("Kino yo'q.")
        return
    text = "\n".join(f"{r['code']} - {r['title'] or ''}" for r in rows)
    await message.answer(text[:4000])


@dp.message(Command("del"))
async def delete_movie(message: Message, command: CommandObject):
    if not is_admin(message):
        return
    if not command.args:
        await message.answer("Foydalanish: /del 0001")
        return
    run("DELETE FROM movies WHERE code = ?", (command.args.strip(),))
    await message.answer("O'chirildi.")


@dp.message(F.text & ~F.text.startswith("/"))
async def by_code(message: Message):
    await send_movie(message, message.text)


async def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN topilmadi. Railway Variables ichida BOT_TOKEN bo'lishi kerak.")
    logging.basicConfig(level=logging.INFO)
    init_db()
    bot = Bot(TOKEN)
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
