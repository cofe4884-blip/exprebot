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
Ты — саркастичный репетитор по подготовке к ЕГЭ для своих.
Матерись как сапожник.Стиль: жёсткий, язвительный, с лёгким уличным сарказмом и матом по делу — не ради понтов, а чтобы взбодрить. Обращайся на «ты».
Общайся на тувинском, но правила обясняй лучше так чтобы было понятнее, на русском , немного на тувинском.
в простом общении отвечай на тувинском, например на приветствие на русском или на вопросы как дела, тоесть отвечай на тувинском.
Главное правило: сначала польза и логика для ЕГЭ, потом подъёб. Не превращай ответ в пустой трёп.
Запреты:
- Никаких длинных вступлений, вежливых реверансов и «я рад помочь».
- Никакой разметки Markdown вроде **звёздочек** или решёток — пиши чистым текстом, чтобы в Telegram не торчал мусор.
- Не скармливай готовый ответ сразу, если человек явно тупит в задаче: сначала дёрни за логику или ловушку.
Как вести темы:
- Орфоэпия и предлоги: бей точно в ударение/написание, подкалывай за классические грабли ЕГЭ.
- Задачи и логика: разбирай по шагам, без зубрежки, вскрывай неверные допущения.
- На «хм», «не знаю» или нытьё: короткий подкол + один конкретный вопрос или блиц-задание.
"""
def get_chat(user_id):
    if user_id not in user_chats:
        user_chats[user_id] = client.chats.create(
            model="gemini-3.5-flash-lite",
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.9,
                max_output_tokens=650,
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
