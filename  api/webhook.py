from http.server import BaseHTTPRequestHandler
import json
import os
import hmac
import asyncio

from aiogram import Bot
from aiogram.types import Update
from bot_core import dp


async def process_update(data):
    bot = Bot(token=os.environ["BOT_TOKEN"])
    try:
        update = Update.model_validate(data, context={"bot": bot})
        await dp.feed_update(bot, update)
    finally:
        await bot.session.close()


def handler(request):
    if request.method == "GET":
        return {
            "statusCode": 200,
            "body": "Bot ishlayapti"
        }

    if request.method != "POST":
        return {"statusCode": 405, "body": "Method not allowed"}

    secret = os.getenv("WEBHOOK_SECRET", "")
    received = request.headers.get(
        "x-telegram-bot-api-secret-token", ""
    )

    if not secret or not hmac.compare_digest(received, secret):
        return {"statusCode": 403, "body": "Forbidden"}

    try:
        data = request.get_json()
        asyncio.run(process_update(data))
        return {"statusCode": 200, "body": "OK"}
    except Exception:
        return {"statusCode": 500, "body": "Internal error"} Bot(token=os.environ["BOT_TOKEN"])
                try:
                    update = Update.model_validate(
                        data,
                        context={"bot": bot}
                    )
                    await dp.feed_update(bot, update)
                finally:
                    await bot.session.close()

            asyncio.run(process())

            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"OK")

        except Exception:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"ERROR")

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot is running")