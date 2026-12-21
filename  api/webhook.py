from http.server import BaseHTTPRequestHandler
import json
import os
import hmac
import asyncio

from aiogram import Bot
from aiogram.types import Update
from bot_core import dp


class handler(BaseHTTPRequestHandler):

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot ishlayapti")

    def do_POST(self):
        secret = os.getenv("WEBHOOK_SECRET", "")
        received = self.headers.get(
            "X-Telegram-Bot-Api-Secret-Token", ""
        )

        if not secret or not hmac.compare_digest(secret, received):
            self.send_response(403)
            self.end_headers()
            return

        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length))

            async def run():
                bot = Bot(os.environ["BOT_TOKEN"])
                try:
                    update = Update.model_validate(
                        data, context={"bot": bot}
                    )
                    await dp.feed_update(bot, update)
                finally:
                    await bot.session.close()

            asyncio.run(run())

            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

        except Exception:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"ERROR")