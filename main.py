import asyncio
import os
from threading import Thread
from flask import Flask
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command

# --- 1. Настраиваем веб-сервер для работы 24/7 ---
app = Flask('')

@app.route('/')
def home():
    return "Бот работает 24/7!"

def run_flask():
    app.run(host='0.0.0.0', port=8080)

def keep_alive():
    t = Thread(target=run_flask)
    t.start()

# --- 2. Настраиваем самого бота ---
# Бот берет токен из тех "Секретов", которые ты создал на Шаге 2
TOKEN = os.environ.get("BOT_TOKEN") 
bot = Bot(token=TOKEN)
dp = Dispatcher()

# Бот реагирует на команду /start
@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await message.answer("Привет! Я живой и готов к работе!")

# --- 3. Главная команда запуска ---
async def main():
    keep_alive() # Запускаем защиту от сна
    await dp.start_polling(bot) # Запускаем бота

if __name__ == "__main__":
    asyncio.run(main())
