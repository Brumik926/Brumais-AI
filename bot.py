import os
import requests
from core.memory import load_history, save_exchange, clear_history
from core.facts import remember, get_facts, forget
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

load_dotenv("config/.env")

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GEMINI_KEY = os.getenv("GEMINI_API_KEY")
OWNER_ID = os.getenv("OWNER_ID")

MODEL = "gemini-3.5-flash-lite"
API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"



def ask_gemini(user_id, message):
    conversation = load_history(user_id, 10)

    prompt = (
        "Si Brumais AI, osobný inteligentný asistent. "
        "Komunikuj prirodzene po slovensky. "
        "Buď užitočný, presný a priateľský. "
        "Nedávaj najavo, že máš prístup k telefónu, "
        "ak taký prístup v skutočnosti nemáš.\n\n"
    )

    for role, content in conversation:
        prompt += f"{role}: {content}\n"

    prompt += f"Používateľ: {message}"

    response = requests.post(
        API_URL,
        headers={
            "x-goog-api-key": GEMINI_KEY,
            "Content-Type": "application/json",
        },
        json={
            "model": MODEL,
            "input": prompt,
        },
        timeout=120,
    )

    response.raise_for_status()
    data = response.json()

    answer = ""
    for step in data.get("steps", []):
        if step.get("type") == "model_output":
            for item in step.get("content", []):
                if item.get("type") == "text":
                    answer += item.get("text", "")

    if not answer:
        raise RuntimeError("Gemini nevrátil textovú odpoveď.")

    save_exchange(user_id, message, answer)

    return answer


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.effective_user.id) != OWNER_ID:
        return

    await update.message.reply_text(
        "Ahoj! Som Brumais AI. 🤖\n"
        "Som pripojený na cloudovú Gemini AI.\n\n"
        "Napíš mi správu a môžeme začať."
    )


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.effective_user.id) != OWNER_ID:
        return

    clear_history(update.effective_user.id)
    await update.message.reply_text("Konverzácia bola vymazaná. 🧹")

async def remember_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.effective_user.id) != OWNER_ID:
        return

    fact = " ".join(context.args).strip()

    if not fact:
        await update.message.reply_text(
            "Použitie: /remember sem napíš informáciu"
        )
        return

    remember(update.effective_user.id, fact)
    await update.message.reply_text("Zapamätal som si to. 🧠")


async def facts_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.effective_user.id) != OWNER_ID:
        return

    facts = get_facts(update.effective_user.id)

    if not facts:
        await update.message.reply_text("Zatiaľ nemám uložené žiadne fakty.")
        return

    text = "🧠 Moja osobná pamäť:\n\n"
    for fact_id, fact in facts:
        text += f"{fact_id}. {fact}\n"

    await update.message.reply_text(text)


async def forget_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if str(update.effective_user.id) != OWNER_ID:
        return

    fact = " ".join(context.args).strip()

    if not fact:
        await update.message.reply_text(
            "Použitie: /forget sem napíš presnú uloženú informáciu"
        )
        return

    if forget(update.effective_user.id, fact):
        await update.message.reply_text("Informáciu som vymazal. 🧹")
    else:
        await update.message.reply_text("Takúto presnú informáciu v pamäti nemám.")

async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if str(user_id) != OWNER_ID:
        return

    message = update.message.text.strip()

    if not message:
        return

    await update.message.chat.send_action("typing")

    try:
        answer = await __import__("asyncio").to_thread(
            ask_gemini, user_id, message
        )

        for i in range(0, len(answer), 4000):
            await update.message.reply_text(answer[i:i + 4000])

    except requests.exceptions.HTTPError as error:
        print("Gemini HTTP chyba:", error.response.text[:1000])
        await update.message.reply_text(
            "Gemini API vrátilo chybu. Skontrolujeme nastavenie kľúča alebo modelu."
        )

    except Exception as error:
        print("Chyba:", repr(error))
        await update.message.reply_text(
            "Pri komunikácii s AI nastala chyba. Pozrieme sa na ňu."
        )


def main():
    if not TOKEN or not GEMINI_KEY or not OWNER_ID:
        raise RuntimeError("Chýbajú údaje v config/.env")
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CommandHandler("remember", remember_command))
    app.add_handler(CommandHandler("facts", facts_command))
    app.add_handler(CommandHandler("forget", forget_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))

    print("BRUMAIS AI SA SPÚŠŤA...")
    app.run_polling()


if __name__ == "__main__":
    main()
