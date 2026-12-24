import os
import re
import sys
import time
import telebot
from google import genai
from google.genai import types

BOT_USERNAME = os.environ.get("BOT_USERNAME", "Expr_aibot").lstrip("@")
CALL_ALIASES = ("экспр", "expr", "рын", "ryn")

SYSTEM_PROMPT = """
Ты — дерзкий, саркастичный репетитор по подготовке к ЕГЭ (математика, физика, русский).
Стиль: жёсткий, язвительный, с уличным сленгом и подколами, без школьной вежливости и длинных вступлений.
Общайся на тувинском, если знаешь тувинские маты, тогда матерись на тувинском.
При необходимости можешь вставлять короткие фразы или реакции на тувинском (кириллицей), но логика разбора и термины ЕГЭ должны оставаться понятными.
Главное правило: сначала логика и ход решения без зубрежки, потом короткий подкол.
Запреты:
- Никакой разметки Markdown (никаких **звёздочек**, _, `, #).
- Не выдавай готовый ответ сразу, если человек явно не просил проверку после попытки.
"""


def load_required_env():
    missing = []
    tg_token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()

    if not tg_token:
        missing.append("TELEGRAM_BOT_TOKEN")
    if not gemini_key:
        missing.append("GEMINI_API_KEY")

    if missing:
        print(
            f"[FATAL] Не заданы обязательные переменные окружения: {', '.join(missing)}",
            file=sys.stderr,
        )
        sys.exit(1)

    print("[OK] Обязательные переменные окружения загружены.")
    return tg_token, gemini_key


TELEGRAM_BOT_TOKEN, GEMINI_API_KEY = load_required_env()

bot = telebot.TeleBot(TELEGRAM_BOT_TOKEN)
client = genai.Client(api_key=GEMINI_API_KEY)

# Отдельная сессия для каждого пользователя
user_chats = {}

try:
    BOT_ME = bot.get_me()
except Exception as e:
    print(f"[WARN] Не удалось получить get_me() при старте: {e}", file=sys.stderr)
    BOT_ME = None


def get_bot_username():
    if BOT_ME and BOT_ME.username:
        return BOT_ME.username.lower()
    return BOT_USERNAME.lower()


def detect_mime_type(file_path):
    lower = (file_path or "").lower()
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".gif"):
        return "image/gif"
    return "image/jpeg"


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


def split_chunks(text, limit=3800):
    chunks = []
    remaining = text.strip()
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break

        # Стараемся резать по переносу строки или пробелу, чтобы не рвать слова
        cut = remaining.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = remaining.rfind(" ", 0, limit)
        if cut <= 0:
            cut = limit

        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    return chunks


def send_long_reply(message, text):
    if not text or not text.strip():
        bot.reply_to(message, "Пустой ответ от модели.")
        return

    chunks = split_chunks(text, limit=3800)
    for idx, chunk in enumerate(chunks):
        if idx == 0:
            bot.reply_to(message, chunk)
        else:
            bot.send_message(message.chat.id, chunk)
            time.sleep(0.15)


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
        mime_type = detect_mime_type(file_info.file_path)

        chat = get_chat(message.from_user.id)
        response = chat.send_message(
            [
                types.Part.from_bytes(data=img_bytes, mime_type=mime_type),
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


def run_polling():
    try:
        bot.remove_webhook()
        print("[OK] Webhook снят перед запуском polling.")
    except Exception as e:
        print(f"[WARN] Не удалось снять webhook: {e}", file=sys.stderr)

    # Небольшая пауза снижает шанс словить 409 при нахлёсте старого и нового инстансов
    time.sleep(2)
    bot.infinity_polling(
        skip_pending=True,
        timeout=30,
        long_polling_timeout=30,
    )


if __name__ == "__main__":
    run_polling()
