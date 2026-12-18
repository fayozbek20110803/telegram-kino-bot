"""Kino boti: foydalanuvchi kod yozadi, bot kinoni yuboradi.

Admin kino qo'shadi: botga videoni (yoki faylni) yuboradi, izohiga (caption) kod yozadi.
Misol izoh:  1290 Temir odam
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
ADMINS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip()}
DB_PATH = os.getenv("DB_PATH", "movies.db")

dp = Dispatcher()


# ---------- baza ----------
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


# ---------- kino yuborish ----------
async def send_movie(message: Message, code: str):
    code = code.strip()
    rows = run("SELECT * FROM movies WHERE code = ?", (code,), fetch=True)
    if not rows:
        await message.answer("Kino topilmadi. Kodni tekshirib, qayta yuboring.")
        return
    m = rows[0]
    caption = m["title"] or None
    if m["kind"] == "video":
        await message.answer_video(m["file_id"], caption=caption)
    else:
        await message.answer_document(m["file_id"], caption=caption)


# ---------- foydalanuvchi ----------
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


# ---------- admin ----------
def is_admin(message: Message) -> bool:
    return message.from_user is not None and message.from_user.id in ADMINS


@dp.message(F.video | F.document)
async def admin_add(message: Message):
    if not is_admin(message):
        return
    parts = (message.caption or "").strip().split(maxsplit=1)
    if not parts:
        await message.answer(
            "Izohga kodni yozib qayta yuboring. Masalan: 1290 Temir odam"
        )
        return
    code = parts[0]
    title = parts[1] if len(parts) > 1 else None
    if message.video:
        file_id, kind = message.video.file_id, "video"
    else:
        file_id, kind = message.document.file_id, "document"
    run(
        "INSERT INTO movies(code, file_id, kind, title) VALUES(?,?,?,?) "
        "ON CONFLICT(code) DO UPDATE SET file_id=excluded.file_id, "
        "kind=excluded.kind, title=excluded.title",
        (code, file_id, kind, title),
    )
    await message.answer(f"Saqlandi. Kod: {code}")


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
        await message.answer("Foydalanish: /del 1290")
        return
    run("DELETE FROM movies WHERE code = ?", (command.args.strip(),))
    await message.answer("O'chirildi.")


# ---------- oddiy xabar = kod ----------
@dp.message(F.text & ~F.text.startswith("/"))
async def by_code(message: Message):
    await send_movie(message, message.text)


async def main():
    if not TOKEN:
        raise SystemExit("BOT_TOKEN topilmadi. .env faylga yozing.")
    logging.basicConfig(level=logging.INFO)
    init_db()
    bot = Bot(TOKEN)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
