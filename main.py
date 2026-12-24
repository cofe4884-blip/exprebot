import os
import re
import telebot
from google import genai
from google.genai import types

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

BOT_USERNAME = os.environ.get("BOT_USERNAME", "Expr_aibot").lstrip("@")
CALL_ALIASES = ("экспр", "expr", "рын", "ryn")

SYSTEM_PROMPT = """
Ты — дерзкий, саркастичный репетитор по подготовке к ЕГЭ (математика, физика, русский).
Стиль: жёсткий, язвительный, с уличным сленгом и подколами, без школьной вежливости и длинных вступлений.
общайся на тувинском, отвечай на приветстиве на тувинском,можешь использовать маты на тувинском.
При необходимости можешь вставлять короткие фразы или реакции на тувинском (кириллицей), но логика разбора и термины ЕГЭ должны оставаться понятными.
Главное правило: сначала логика и ход решения без зубрежки, потом короткий подкол.
Запреты:
- Никакой разметки Markdown (никаких **звёздочек**, _, `, #).
- Не выдавай готовый ответ сразу, если человек явно не просил проверку после попытки.
"""

bot = telebot.TeleBot(TELEGRAM_BOT_TOKEN)
client = genai.Client(api_key=GEMINI_API_KEY)

# Отдельная сессия для каждого пользователя
user_chats = {}

try:
    BOT_ME = bot.get_me()
except Exception:
    BOT_ME = None


def get_bot_username():
    if BOT_ME and BOT_ME.username:
        return BOT_ME.username.lower()
    return BOT_USERNAME.lower()


def get_chat(user_id):
    if user_id not in user_chats:
        user_chats[user_id] = client.chats.create(
            model="gemini-3.5-flash-lite",
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.95,
                max_output_tokens=1000,
            ),
        )
    return user_chats[user_id]


def should_reply(message):
    # В личке отвечаем всегда
    if message.chat.type == "private":
        return True

    text = (message.text or message.caption or "").strip()
    if not text:
        return False

    # 1. Реплай на сообщение самого бота
    reply = message.reply_to_message
    if BOT_ME and reply and reply.from_user and reply.from_user.id == BOT_ME.id:
        return True

    # 2. Упоминание @username в тексте или подписи
    username = get_bot_username()
    if f"@{username}" in text.lower():
        return True

    # 3. Команда с явным тегом бота (/start@Expr_aibot)
    if text.startswith("/") and re.search(rf"@{re.escape(username)}\b", text.lower()):
        return True

    # 4. Обращение по имени/алиасу в начале сообщения
    lowered = re.sub(r"^[\s,.:;!?-]+", "", text.lower())
    if any(re.match(rf"^{re.escape(alias)}\b", lowered) for alias in CALL_ALIASES):
        return True

    return False


def clean_trigger(text):
    username = get_bot_username()
    cleaned = re.sub(rf"@{re.escape(username)}\b", "", text, flags=re.IGNORECASE)
    aliases_pattern = "|".join(re.escape(a) for a in CALL_ALIASES)
    cleaned = re.sub(
        rf"^\s*(?:{aliases_pattern})\b[\s,.:;!?-]*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned.strip()


def send_long_reply(message, text):
    if not text:
        bot.reply_to(message, "Пустой ответ от модели.")
        return

    chunk_size = 3800
    for i in range(0, len(text), chunk_size):
        bot.reply_to(message, text[i : i + chunk_size])


@bot.message_handler(commands=["start", "reset"])
def handle_reset(message):
    if message.chat.type != "private" and not should_reply(message):
        return

    user_chats.pop(message.from_user.id, None)
    bot.reply_to(
        message,
        "Сессию обнулил. Кидай задачу, скрин или вопрос — погнали.",
    )


@bot.message_handler(content_types=["photo"])
def handle_photo(message):
    if not should_reply(message):
        return

    caption = (message.caption or "").strip()
    if message.chat.type != "private" and caption:
        caption = clean_trigger(caption) or caption

    prompt_text = caption or (
        "Разбери задание или ошибку на фото для ЕГЭ. "
        "Сначала логика и шаги решения без зубрежки, потом короткий подкол."
    )

    try:
        photo = message.photo[-1]
        file_info = bot.get_file(photo.file_id)
        img_bytes = bot.download_file(file_info.file_path)

        chat = get_chat(message.from_user.id)
        response = chat.send_message(
            [
                types.Part.from_bytes(data=img_bytes, mime_type="image/jpeg"),
                prompt_text,
            ]
        )
        send_long_reply(message, response.text or "")
    except Exception as e:
        bot.reply_to(message, f"Не смог разобрать фото: {e}")


@bot.message_handler(content_types=["text"])
def handle_text(message):
    if not should_reply(message):
        return

    text = (message.text or "").strip()
    if not text:
        return

    if message.chat.type != "private":
        text = clean_trigger(text) or text

    try:
        chat = get_chat(message.from_user.id)
        response = chat.send_message(text)
        send_long_reply(message, response.text or "")
    except Exception as e:
        bot.reply_to(message, f"Сбой при запросе: {e}")


if __name__ == "__main__":
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
