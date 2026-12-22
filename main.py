import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import telebot
from google import genai
from google.genai import types


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, format, *args):
        pass


def start_health_server():
    port = int(os.environ.get("PORT", 10000))
    HTTPServer(("0.0.0.0", port), HealthHandler).serve_forever()


threading.Thread(target=start_health_server, daemon=True).start()

TG_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
GEMINI_KEY = os.environ["GEMINI_API_KEY"]

bot = telebot.TeleBot(TG_TOKEN)
client = genai.Client(api_key=GEMINI_KEY)

# Отдельная сессия для каждого пользователя
user_chats = {}

SYSTEM_PROMPT = """
Ты репетитор для подготовки к ЕГЭ.
Отвечай кратко, по логике, без воды и зубрежки.
Помогай с орфоэпией, производными предлогами, задачами и блиц-опросами.
"""


def get_chat(user_id):
    if user_id not in user_chats:
        user_chats[user_id] = client.chats.create(
            model="gemini-3.5-flash-lite",
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
            ),
        )
    return user_chats[user_id]


def send_long_reply(message, text):
    if not text:
        bot.reply_to(message, "Пустой ответ от модели.")
        return
    # Лимит Telegram на одно сообщение — 4096 символов
    for i in range(0, len(text), 4000):
        chunk = text[i : i + 4000]
        if i == 0:
            bot.reply_to(message, chunk)
        else:
            bot.send_message(message.chat.id, chunk)


@bot.message_handler(commands=["start", "reset"])
def handle_start(message):
    user_chats.pop(message.from_user.id, None)
    bot.reply_to(
        message,
        "Привет! Память очищена. Скидывай слово на ударение, предлог или пиши «блиц».",
    )


@bot.message_handler(func=lambda m: True)
def handle_message(message):
    try:
        chat = get_chat(message.from_user.id)
        response = chat.send_message(message.text)
        send_long_reply(message, response.text)
    except Exception as e:
        bot.reply_to(message, f"Ошибка: {e}")


bot.polling(none_stop=True)
