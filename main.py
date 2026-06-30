import asyncio
import os
import threading
from flask import Flask
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder
from aiogram.types import FSInputFile
import yt_dlp

# --- 1. ВЕБ-СЕРВЕР 24/7 ---
app = Flask('')
@app.route('/')
def home():
    return "Бот работает 24/7!"
def run_flask():
    app.run(host='0.0.0.0', port=8080)
def keep_alive():
    threading.Thread(target=run_flask, daemon=True).start()

# --- 2. НАСТРОЙКИ И ОЧЕРЕДЬ ---
TOKEN = os.environ.get("BOT_TOKEN")
bot = Bot(token=TOKEN)
dp = Dispatcher()

# Словари для памяти (чтобы не перегружать сервер БД)
user_langs = {}       # Языки пользователей
download_queue = asyncio.Queue()  # Очередь загрузок
active_links = {}     # Временное хранилище ссылок для кнопок

MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 МБ

# --- 3. ЛОГИКА ОЧЕРЕДИ (Чтобы сервер не упал) ---
async def queue_worker():
    while True:
        task = await download_queue.get()
        call, url, format_type = task
        
        try:
            await call.message.edit_text("⏳ Скачиваю... Вы первый в очереди!")
            
            # Настройки для yt-dlp
            if format_type == 'mp3':
                ydl_opts = {
                    'format': 'bestaudio/best',
                    'outtmpl': f'%(id)s.mp3',
                    'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '192'}],
                    'quiet': True,
                    'max_filesize': MAX_FILE_SIZE
                }
                filename_ext = 'mp3'
            elif format_type == 'poster':
                ydl_opts = {'writethumbnail': True, 'skip_download': True, 'outtmpl': f'%(id)s', 'quiet': True}
                filename_ext = 'jpg' # Условно, yt-dlp скачает оригинал
            else:
                # Видео (стараемся брать лучшее до 50мб)
                ydl_opts = {
                    'format': f'bestvideo[height<={format_type}][ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
                    'outtmpl': f'%(id)s.mp4',
                    'quiet': True,
                    'max_filesize': MAX_FILE_SIZE
                }
                filename_ext = 'mp4'

            # Запускаем загрузку в отдельном потоке, чтобы не вешать бота
            def download_file():
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(url, download=True)
                    return info['id']

            file_id = await asyncio.to_thread(download_file)
            
            # Ищем скачанный файл (yt-dlp может добавить расширение сам)
            downloaded_file = None
            for file in os.listdir():
                if file.startswith(file_id) and file != "main.py":
                    downloaded_file = file
                    break
            
            if downloaded_file:
                file_size = os.path.getsize(downloaded_file)
                if file_size > MAX_FILE_SIZE:
                    await call.message.edit_text("⚠️ Видео весит больше 50 МБ.\nПока бот не может обходить этот лимит Телеграма, но надеюсь, что скоро мы это исправим 🚀")
                else:
                    await call.message.edit_text("📤 Отправляю в чат...")
                    video_file = FSInputFile(downloaded_file)
                    
                    if format_type == 'mp3':
                        await call.message.answer_audio(audio=video_file)
                    elif format_type == 'poster' or downloaded_file.endswith(('.jpg', '.webp', '.png')):
                        await call.message.answer_photo(photo=video_file)
                    else:
                        await call.message.answer_video(video=video_file)
                        
                    await call.message.delete()
                
                # Удаляем файл с сервера после отправки
                os.remove(downloaded_file)
            else:
                await call.message.edit_text("❌ Ошибка при скачивании файла.")

        except Exception as e:
            if "File is larger than max-filesize" in str(e):
                await call.message.edit_text("⚠️ Видео весит больше 50 МБ.\nПока бот не может обходить этот лимит Телеграма, но надеюсь, что скоро мы это исправим 🚀")
            else:
                await call.message.edit_text("❌ Произошла ошибка. Возможно, платформа ограничила доступ.")
        
        download_queue.task_done()

# --- 4. МЕНЮ И ЛОГИКА ---
@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    builder = InlineKeyboardBuilder()
    builder.button(text="🇷🇺 Русский", callback_data="lang_ru")
    builder.button(text="🇺🇸 English", callback_data="lang_en")
    await message.answer("Выберите язык / Choose your language:", reply_markup=builder.as_markup())

@dp.callback_query(F.data.startswith("lang_"))
async def set_lang(call: types.CallbackQuery):
    lang = call.data.split("_")[1]
    user_langs[call.from_user.id] = lang
    
    if lang == "ru":
        text = ("👋 Привет! Отправь мне ссылку на видео.\n\n"
                "📌 <b>Поддерживаем:</b> VK Video, RuTube, YouTube, TikTok, Telegram, Shorts, Reels и многие другие.\n\n"
                "Жду ссылку!")
    else:
        text = ("👋 Hello! Send me a video link.\n\n"
                "📌 <b>Supported:</b> YouTube, TikTok, Instagram (Reels), X (Twitter), Reddit, Shorts and many more.\n\n"
                "Waiting for your link!")
        
    await call.message.edit_text(text, parse_mode="HTML")

@dp.message(F.text.regexp(r'http[s]?://(?:[a-zA-Z]|[0-9]|[$-_@.&+]|[!*\\(\\),]|(?:%[0-9a-fA-F][0-9a-fA-F]))+'))
async def handle_link(message: types.Message):
    lang = user_langs.get(message.from_user.id, "ru")
    msg = await message.answer("⏳ Анализирую..." if lang == "ru" else "⏳ Analyzing...")
    
    try:
        def get_info():
            with yt_dlp.YoutubeDL({'quiet': True}) as ydl:
                return ydl.extract_info(message.text, download=False)
                
        info = await asyncio.to_thread(get_info)
        
        # Получаем данные
        title = info.get('title', 'Без названия')
        duration = info.get('duration', 0)
        mins, secs = divmod(duration, 60)
        thumbnail = info.get('thumbnail')
        
        # Пытаемся найти примерный вес
        filesize = info.get('filesize') or info.get('filesize_approx') or 0
        mb_size = round(filesize / 1024 / 1024, 1) if filesize else "? "
        
        # Текст меню
        text = (f"🎬 <b>{title[:40]}...</b>\n\n"
                f"⏱ <b>Длительность:</b> {mins:02d}:{secs:02d}\n"
                f"📦 <b>Размер (исходник):</b> {mb_size} МБ\n\n"
                f"Выберите формат:")
        
        # Сохраняем ссылку во временный словарь для кнопок
        link_id = str(message.message_id)
        active_links[link_id] = message.text

        # Кнопки
        builder = InlineKeyboardBuilder()
        builder.row(
            types.InlineKeyboardButton(text="🎥 Скачать (360p)", callback_data=f"dl_{link_id}_360"),
            types.InlineKeyboardButton(text="🎥 Скачать (720p)", callback_data=f"dl_{link_id}_720")
        )
        builder.row(
            types.InlineKeyboardButton(text="🎵 MP3", callback_data=f"dl_{link_id}_mp3"),
            types.InlineKeyboardButton(text="🖼 Постер", callback_data=f"dl_{link_id}_poster")
        )

        if thumbnail:
            await message.answer_photo(photo=thumbnail, caption=text, parse_mode="HTML", reply_markup=builder.as_markup())
            await msg.delete()
        else:
            await msg.edit_text(text, parse_mode="HTML", reply_markup=builder.as_markup())

    except Exception as e:
        await msg.edit_text("❌ Ошибка / Error. Проверьте ссылку.")

@dp.callback_query(F.data.startswith("dl_"))
async def process_download(call: types.CallbackQuery):
    parts = call.data.split("_")
    link_id = parts[1]
    format_type = parts[2]
    
    url = active_links.get(link_id)
    if not url:
        await call.answer("❌ Ссылка устарела. Отправьте заново.", show_alert=True)
        return

    q_size = download_queue.qsize()
    await call.message.edit_text(f"⏳ Добавлено в очередь! Перед вами: {q_size} чел.")
    
    # Кладем задачу в очередь
    await download_queue.put((call, url, format_type))

# --- 5. ЗАПУСК БОТА ---
async def main():
    keep_alive() 
    # Запускаем работника очереди в фоне
    asyncio.create_task(queue_worker()) 
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
