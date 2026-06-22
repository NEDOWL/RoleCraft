import os
import json
import logging
import asyncio
from datetime import datetime
from typing import Dict, List, Optional

from aiogram import Bot, Dispatcher, F, Router, types
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message, CallbackQuery, 
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton,
    ReplyKeyboardRemove
)
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder

import openai
from openai import AsyncOpenAI

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Загрузка переменных окружения
API_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
if not API_TOKEN:
    # Попробуем загрузить из файла .env
    try:
        from dotenv import load_dotenv
        load_dotenv()
        API_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
    except:
        pass

OPENAI_API_KEY = ''

if not API_TOKEN:
    print("Ошибка: TELEGRAM_BOT_TOKEN не найден.")
    print("Создайте файл .env или установите переменную окружения")
    exit(1)

# Инициализация OpenAI
openai_client = None
if OPENAI_API_KEY:
    openai_client = AsyncOpenAI(api_key=OPENAI_API_KEY)
else:
    print("Предупреждение: OPENAI_API_KEY не установлен.")
    print("Бот не сможет обращаться к OpenAI API. Установите переменную OPENAI_API_KEY в файле .env.")

# Состояния FSM
class CharacterStates(StatesGroup):
    waiting_for_name = State()
    # Старое состояние waiting_for_prompt больше не используется,
    # но оставляем его для совместимости при возможных старых сессиях
    waiting_for_prompt = State()
    # Пошаговое заполнение шаблона ролевой игры
    waiting_for_rpg_title = State()
    waiting_for_genre = State()
    waiting_for_epoch = State()
    waiting_for_world = State()
    waiting_for_location = State()
    waiting_for_mood = State()
    waiting_for_bot_name = State()
    waiting_for_bot_role = State()
    waiting_for_bot_appearance = State()
    waiting_for_bot_character = State()
    waiting_for_bot_goal = State()
    waiting_for_user_name = State()
    waiting_for_user_appearance = State()
    waiting_for_user_character = State()
    waiting_for_user_traits = State()
    waiting_for_scene = State()
    waiting_for_answer_length = State()
    waiting_for_extra_rule = State()
    waiting_for_actions_style = State()

class SettingsStates(StatesGroup):
    waiting_for_temperature = State()

# Хранилище данных
class DataStorage:
    def __init__(self):
        os.makedirs('data', exist_ok=True)
        self.characters_file = 'data/characters.json'
        self.chats_file = 'data/chats.json'
        self.settings_file = 'data/settings.json'
        
    def load_characters(self) -> Dict[str, Dict]:
        try:
            if os.path.exists(self.characters_file):
                with open(self.characters_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            return {}
        except Exception as e:
            logger.error(f"Ошибка загрузки персонажей: {e}")
            return {}
    
    def save_characters(self, characters: Dict[str, Dict]):
        try:
            with open(self.characters_file, 'w', encoding='utf-8') as f:
                json.dump(characters, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Ошибка сохранения персонажей: {e}")
    
    def load_chats(self) -> Dict[str, Dict]:
        try:
            if os.path.exists(self.chats_file):
                with open(self.chats_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            return {}
        except Exception as e:
            logger.error(f"Ошибка загрузки чатов: {e}")
            return {}
    
    def save_chats(self, chats: Dict[str, Dict]):
        try:
            with open(self.chats_file, 'w', encoding='utf-8') as f:
                json.dump(chats, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Ошибка сохранения чатов: {e}")
    
    def load_settings(self) -> Dict:
        try:
            if os.path.exists(self.settings_file):
                with open(self.settings_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            return {
                'default_model': 'gpt-3.5-turbo',
                'temperature': 0.7,
                'max_tokens': 1000
            }
        except Exception as e:
            logger.error(f"Ошибка загрузки настроек: {e}")
            return {
                'default_model': 'gpt-3.5-turbo',
                'temperature': 0.7,
                'max_tokens': 1000
            }
    
    def save_settings(self, settings: Dict):
        try:
            with open(self.settings_file, 'w', encoding='utf-8') as f:
                json.dump(settings, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Ошибка сохранения настроек: {e}")

# Основной класс бота
class CharacterChatBot:
    def __init__(self):
        self.bot = Bot(token=API_TOKEN)
        self.dp = Dispatcher(storage=MemoryStorage())
        self.data_storage = DataStorage()
        
        # Загрузка данных
        self.characters = self.data_storage.load_characters()
        self.user_chats = self.data_storage.load_chats()
        self.settings = self.data_storage.load_settings()
        
        # Текущие состояния пользователей
        self.user_states = {}  # user_id: {'current_character': name, 'awaiting_reply': bool}
        
        self.setup_handlers()
    
    def get_main_keyboard(self):
        """Создание главной клавиатуры"""
        return ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="👤 Персонажи"), KeyboardButton(text="➕ Новый персонаж")],
                [KeyboardButton(text="⚙️ Настройки"), KeyboardButton(text="🗑️ Очистить чат")],
                [KeyboardButton(text="❓ Помощь")]
            ],
            resize_keyboard=True,
            input_field_placeholder="Выберите действие..."
        )
    
    def ensure_user_state(self, user_id: str):
        """Создает состояние пользователя, если его нет"""
        if user_id not in self.user_states:
            self.user_states[user_id] = {
                'current_character': None,
                'awaiting_reply': False
            }
    
    def setup_handlers(self):
        """Настройка всех обработчиков"""
        
        # Обработчик команды /start
        @self.dp.message(CommandStart())
        async def cmd_start(message: Message):
            user_id = str(message.from_user.id)
            self.ensure_user_state(user_id)
            
            welcome_text = (
                "🤖 *Добро пожаловать в Персонажный чат с ChatGPT!*\n\n"
                "Я могу общаться с вами как разные персонажи с уникальными характерами.\n\n"
                "*Используйте кнопки ниже:*\n"
                "• 👤 *Персонажи* - выбор персонажа для общения\n"
                "• ➕ *Новый персонаж* - создание нового персонажа\n"
                "• ⚙️ *Настройки* - настройки AI моделей\n"
                "• 🗑️ *Очистить чат* - очистка истории текущего чата\n\n"
                "*Инструкция:*\n"
                "1. Нажмите '👤 Персонажи' и выберите персонажа\n"
                "2. После выбора персонажа пишите ему сообщения прямо в чат!"
            )
            
            await message.answer(welcome_text, 
                               parse_mode="Markdown", 
                               reply_markup=self.get_main_keyboard())
        
        # Обработчик команды /help
        @self.dp.message(Command("help"))
        async def cmd_help(message: Message):
            help_text = (
                "📚 *Справка по использованию бота*\n\n"
                "*Основные функции:*\n"
                "1. *Выбор персонажа* - нажмите 'Персонажи' для выбора из списка\n"
                "2. *Создание персонажа* - нажмите 'Новый персонаж' для создания своего персонажа\n"
                "3. *Настройки* - выбор модели AI и параметров генерации\n"
                "4. *Очистка чата* - удаление истории текущего диалога\n\n"
                "*Как начать общение:*\n"
                "1. Нажмите '👤 Персонажи'\n"
                "2. Выберите персонажа из списка\n"
                "3. Пишите сообщения прямо в чат (не используйте кнопки)\n\n"
                "*Создание персонажа:*\n"
                "При создании персонажа укажите:\n"
                "• *Имя* - как будет называться персонаж\n"
                "• *Промт* - вы заполняете шаблон ролевой игры по шагам (контекст, роли, сцена, правила)\n\n"
                "*Важно:* Бот всегда использует единый API ключ из файла `.env` (переменная `OPENAI_API_KEY`)."
            )
            await message.answer(help_text, parse_mode="Markdown")
        
        # Обработчик кнопки "Персонажи"
        @self.dp.message(F.text == "👤 Персонажи")
        async def show_characters(message: Message):
            user_id = str(message.from_user.id)
            self.ensure_user_state(user_id)
            
            if not self.characters:
                await message.answer("У вас пока нет персонажей. Создайте первого персонажа, нажав '➕ Новый персонаж'.")
                return
            
            builder = InlineKeyboardBuilder()
            
            for char_name, char_data in self.characters.items():
                # Кнопка выбора персонажа
                builder.button(
                    text=f"👤 {char_name}", 
                    callback_data=f"select_{char_name}"
                )
                # Кнопка удаления
                builder.button(
                    text="🗑️", 
                    callback_data=f"delete_{char_name}"
                )
                builder.row()  # Новая строка
            
            builder.button(text="🔙 Главное меню", callback_data="main_menu")
            
            current_char = self.user_states[user_id].get('current_character')
            status_text = (
                f"*Текущий персонаж:* {current_char or 'не выбран'}\n\n"
                "*Доступные персонажи:*\n"
                "Нажмите на имя персонажа, чтобы начать общение"
            )
            
            await message.answer(status_text, parse_mode="Markdown", 
                               reply_markup=builder.as_markup())
        
        # Обработчик кнопки "Новый персонаж"
        @self.dp.message(F.text == "➕ Новый персонаж")
        async def new_character(message: Message, state: FSMContext):
            user_id = str(message.from_user.id)
            self.ensure_user_state(user_id)
            
            await state.set_state(CharacterStates.waiting_for_name)
            await message.answer(
                "📝 *Создание нового персонажа*\n\n"
                "Введите *имя персонажа* (например: 'Научный помощник', 'Весёлый собеседник', 'Игровой мастер'):",
                parse_mode="Markdown",
                reply_markup=ReplyKeyboardMarkup(
                    keyboard=[[KeyboardButton(text="❌ Отмена")]],
                    resize_keyboard=True
                )
            )
        
        # Обработчик кнопки "Настройки"
        @self.dp.message(F.text == "⚙️ Настройки")
        async def show_settings(message: Message):
            user_id = str(message.from_user.id)
            self.ensure_user_state(user_id)
            
            keyboard = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(text="🌡️ Температура", callback_data="setting_temp"),
                        InlineKeyboardButton(text="🧠 Модель", callback_data="setting_model")
                    ],
                    [InlineKeyboardButton(text="🔙 Главное меню", callback_data="main_menu")]
                ]
            )
            
            current_char = self.user_states[user_id].get('current_character')
            char_info = ""
            if current_char:
                char_info = f"\n*Текущий персонаж:* {current_char}"
            
            settings_text = (
                f"⚙️ *Настройки AI*{char_info}\n\n"
                f"*Общие настройки:*\n"
                f"• Модель: `{self.settings.get('default_model', 'gpt-3.5-turbo')}`\n"
                f"• Температура: `{self.settings.get('temperature', 0.7)}`\n"
                f"• Макс. токенов: `{self.settings.get('max_tokens', 1000)}`\n\n"
                "*Примечание:* Эти настройки применяются, если не указаны в персонаже."
            )
            
            await message.answer(settings_text, parse_mode="Markdown", reply_markup=keyboard)
        
        # Обработчик кнопки "Очистить чат"
        @self.dp.message(F.text == "🗑️ Очистить чат")
        async def clear_chat(message: Message):
            user_id = str(message.from_user.id)
            self.ensure_user_state(user_id)
            
            current_char = self.user_states[user_id].get('current_character')
            
            if not current_char:
                await message.answer("❌ *Сначала выберите персонажа!*\n\nНажмите '👤 Персонажи' и выберите персонажа для общения.", 
                                   parse_mode="Markdown")
                return
            
            chat_key = f"{user_id}_{current_char}"
            if chat_key in self.user_chats:
                self.user_chats[chat_key]['history'] = []
                self.user_chats[chat_key]['message_count'] = 0
                self.data_storage.save_chats(self.user_chats)
                
                await message.answer(f"✅ *История чата очищена!*\n\nТеперь вы можете начать новый диалог с *{current_char}*.", 
                                   parse_mode="Markdown")
            else:
                await message.answer(f"✅ *Чат с {current_char} пуст.*", parse_mode="Markdown")
        
        # Обработчик кнопки "Помощь"
        @self.dp.message(F.text == "❓ Помощь")
        async def show_help(message: Message):
            await cmd_help(message)
        
        # Обработчик отмены создания персонажа
        @self.dp.message(F.text == "❌ Отмена")
        async def cancel_creation(message: Message, state: FSMContext):
            current_state = await state.get_state()
            if current_state:
                await state.clear()
                await message.answer("❌ *Создание персонажа отменено.*", 
                                   parse_mode="Markdown",
                                   reply_markup=self.get_main_keyboard())
        
        # Обработчик ввода имени персонажа
        @self.dp.message(CharacterStates.waiting_for_name)
        async def process_name(message: Message, state: FSMContext):
            char_name = message.text.strip()
            
            if char_name == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            if len(char_name) < 2:
                await message.answer("❌ Имя слишком короткое. Введите имя персонажа:")
                return
            
            if char_name in self.characters:
                await message.answer(f"❌ Персонаж с именем '{char_name}' уже существует. Введите другое имя:")
                return
            
            await state.update_data(char_name=char_name)
            await state.set_state(CharacterStates.waiting_for_rpg_title)
            
            await message.answer(
                f"✅ *Имя сохранено:* {char_name}\n\n"
                "Теперь создадим промт для *ролевой игры* по шагам.\n\n"
                "1️⃣ Введите *название ролевой игры / сцены*.\n"
                "Например: `Побег из кибер-тюрьмы`, `Охота на дракона`, `Свидание в неоновом мегаполисе`.",
                parse_mode="Markdown"
            )
        
        # === Пошаговое заполнение шаблона ролевой игры ===
        @self.dp.message(CharacterStates.waiting_for_rpg_title)
        async def rpg_title_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            title = message.text.strip()
            if len(title) < 2:
                await message.answer("❌ Название слишком короткое. Введите более осмысленное название сцены:")
                return
            
            await state.update_data(rpg_title=title)
            await state.set_state(CharacterStates.waiting_for_genre)
            
            await message.answer(
                "2️⃣ Теперь выберите или опишите *жанр*.\n\n"
                "Примеры: `Фэнтези`, `Киберпанк`, `Постапокалипсис`, `История`, `Повседневность`.\n"
                "Можно указать несколько через запятую.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_genre)
        async def rpg_genre_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            genre = message.text.strip()
            await state.update_data(rpg_genre=genre)
            await state.set_state(CharacterStates.waiting_for_epoch)
            
            await message.answer(
                "3️⃣ Введите *эпоху*.\n\n"
                "Примеры: `Средневековье`, `Будущее`, `XX век`, `Современность`, `Далёкое прошлое`.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_epoch)
        async def rpg_epoch_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            epoch = message.text.strip()
            await state.update_data(rpg_epoch=epoch)
            await state.set_state(CharacterStates.waiting_for_world)
            
            await message.answer(
                "4️⃣ Кратко опишите *мир*.\n\n"
                "Что в нём главное: магия, технологии, политика, социальный строй? Можно 2–3 предложения.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_world)
        async def rpg_world_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            world = message.text.strip()
            await state.update_data(rpg_world=world)
            await state.set_state(CharacterStates.waiting_for_location)
            
            await message.answer(
                "5️⃣ Опишите *локацию*, где начинается сцена.\n\n"
                "Например: `Таверна в порту`, `Космическая станция на орбите`, `Заброшенный бункер`, `Улица мегаполиса под дождём`.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_location)
        async def rpg_location_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            location = message.text.strip()
            await state.update_data(rpg_location=location)
            await state.set_state(CharacterStates.waiting_for_mood)
            
            await message.answer(
                "6️⃣ Укажите *настроение сцены*.\n\n"
                "Примеры: `Мрачное`, `Весёлое`, `Напряжённое`, `Таинственное`, `Романтичное`.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_mood)
        async def rpg_mood_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            mood = message.text.strip()
            await state.update_data(rpg_mood=mood)
            await state.set_state(CharacterStates.waiting_for_bot_name)
            
            await message.answer(
                "7️⃣ Блок *«ТЫ ИГРАЕШЬ ЗА»*.\n\n"
                "Введите *имя персонажа*, за которого будет говорить бот.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_bot_name)
        async def rpg_bot_name_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            bot_name = message.text.strip()
            await state.update_data(rpg_bot_name=bot_name)
            await state.set_state(CharacterStates.waiting_for_bot_role)
            
            await message.answer(
                "8️⃣ Опишите *роль* этого персонажа.\n\n"
                "Кто он для пользователя: друг, враг, наставник, незнакомец, напарник и т.п.?",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_bot_role)
        async def rpg_bot_role_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            bot_role = message.text.strip()
            await state.update_data(rpg_bot_role=bot_role)
            await state.set_state(CharacterStates.waiting_for_bot_appearance)
            
            await message.answer(
                "9️⃣ Опишите *внешность* персонажа бота.\n\n"
                "Можно указать одежду, возраст, особенности, манеру держаться.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_bot_appearance)
        async def rpg_bot_appearance_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            bot_appearance = message.text.strip()
            await state.update_data(rpg_bot_appearance=bot_appearance)
            await state.set_state(CharacterStates.waiting_for_bot_character)
            
            await message.answer(
                "🔟 Опишите *характер* персонажа бота.\n\n"
                "Например: саркастичный, холодный, заботливый, вспыльчивый, ироничный, рациональный.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_bot_character)
        async def rpg_bot_character_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            bot_character = message.text.strip()
            await state.update_data(rpg_bot_character=bot_character)
            await state.set_state(CharacterStates.waiting_for_bot_goal)
            
            await message.answer(
                "1️⃣1️⃣ Уточните *цель персонажа бота в этой сцене*.\n\n"
                "Чего он хочет прямо сейчас? Например: вытащить героя из беды, соблазнить, обучить, допросить, заключить сделку.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_bot_goal)
        async def rpg_bot_goal_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            bot_goal = message.text.strip()
            await state.update_data(rpg_bot_goal=bot_goal)
            await state.set_state(CharacterStates.waiting_for_user_name)
            
            await message.answer(
                "1️⃣2️⃣ Блок *«Я ИГРАЮ ЗА»*.\n\n"
                "Введите *имя вашего персонажа* (за которого будете играть вы).",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_user_name)
        async def rpg_user_name_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            user_name = message.text.strip()
            await state.update_data(rpg_user_name=user_name)
            await state.set_state(CharacterStates.waiting_for_user_appearance)
            
            await message.answer(
                "1️⃣3️⃣ Опишите *внешность* вашего персонажа.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_user_appearance)
        async def rpg_user_appearance_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            user_appearance = message.text.strip()
            await state.update_data(rpg_user_appearance=user_appearance)
            await state.set_state(CharacterStates.waiting_for_user_character)
            
            await message.answer(
                "1️⃣4️⃣ Опишите *характер* вашего персонажа.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_user_character)
        async def rpg_user_character_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            user_character = message.text.strip()
            await state.update_data(rpg_user_character=user_character)
            await state.set_state(CharacterStates.waiting_for_user_traits)
            
            await message.answer(
                "1️⃣5️⃣ Укажите *особые приметы* вашего персонажа.\n\n"
                "Это могут быть способности, профессия, ключевая фраза, привычки.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_user_traits)
        async def rpg_user_traits_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            user_traits = message.text.strip()
            await state.update_data(rpg_user_traits=user_traits)
            await state.set_state(CharacterStates.waiting_for_scene)
            
            await message.answer(
                "1️⃣6️⃣ Опишите *текущую сцену*.\n\n"
                "Где вы находитесь? Что произошло 5 минут назад? Кто ещё рядом?",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_scene)
        async def rpg_scene_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            scene = message.text.strip()
            await state.update_data(rpg_scene=scene)
            await state.set_state(CharacterStates.waiting_for_answer_length)
            
            await message.answer(
                "1️⃣7️⃣ Укажите желаемую *длину ответа*.\n\n"
                "Варианты: `1-2 абзаца`, `Развернутые описания`, `Только реплики`.\n"
                "Можно написать свой вариант.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_answer_length)
        async def rpg_answer_length_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            answer_length = message.text.strip()
            await state.update_data(rpg_answer_length=answer_length)
            await state.set_state(CharacterStates.waiting_for_extra_rule)
            
            await message.answer(
                "1️⃣8️⃣ Дополнительное *правило игры*.\n\n"
                "Например: `Без постельных сцен`, `Используй мат`, `Без жестоких описаний`, `Максимум романтики`.\n"
                "Если особых правил нет, напишите `нет`.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_extra_rule)
        async def rpg_extra_rule_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            extra_rule = message.text.strip()
            await state.update_data(rpg_extra_rule=extra_rule)
            await state.set_state(CharacterStates.waiting_for_actions_style)
            
            await message.answer(
                "1️⃣9️⃣ Как оформлять *действия и речь*?\n\n"
                "Например: `Действия в **звёздочках**, речь без оформления` или наоборот.\n"
                "Опишите желаемый стиль.",
                parse_mode="Markdown"
            )
        
        @self.dp.message(CharacterStates.waiting_for_actions_style)
        async def rpg_actions_style_step(message: Message, state: FSMContext):
            if message.text == "❌ Отмена":
                await cancel_creation(message, state)
                return
            
            actions_style = message.text.strip()
            await state.update_data(rpg_actions_style=actions_style)
            data = await state.get_data()
            
            # Собираем финальный системный промт по шаблону
            title = data.get("rpg_title", "")
            genre = data.get("rpg_genre", "")
            epoch = data.get("rpg_epoch", "")
            world = data.get("rpg_world", "")
            location = data.get("rpg_location", "")
            mood = data.get("rpg_mood", "")
            
            bot_name = data.get("rpg_bot_name", "")
            bot_role = data.get("rpg_bot_role", "")
            bot_appearance = data.get("rpg_bot_appearance", "")
            bot_character = data.get("rpg_bot_character", "")
            bot_goal = data.get("rpg_bot_goal", "")
            
            user_name = data.get("rpg_user_name", "")
            user_appearance = data.get("rpg_user_appearance", "")
            user_character = data.get("rpg_user_character", "")
            user_traits = data.get("rpg_user_traits", "")
            
            scene = data.get("rpg_scene", "")
            answer_length = data.get("rpg_answer_length", "1-2 абзаца")
            extra_rule = data.get("rpg_extra_rule", "Без постельных сцен")
            actions_style_text = actions_style or "Пиши действия в **звёздочках**, а речь без оформления."
            
            full_prompt = (
                f"# 🎭 РОЛЕВАЯ ИГРА: {title}\n\n"
                f"## 📖 КОНТЕКСТ\n"
                f"- **Жанр:** {genre}\n"
                f"- **Эпоха:** {epoch}\n"
                f"- **Мир:** {world}\n"
                f"- **Локация:** {location}\n"
                f"- **Настроение:** {mood}\n\n"
                f"## 👤 ТЫ ИГРАЕШЬ ЗА:\n"
                f"- **Имя:** {bot_name}\n"
                f"- **Роль:** {bot_role}\n"
                f"- **Внешность:** {bot_appearance}\n"
                f"- **Характер:** {bot_character}\n"
                f"- **Цель в этой сцене:** {bot_goal}\n\n"
                f"## 👤 Я ИГРАЮ ЗА:\n"
                f"- **Имя:** {user_name}\n"
                f"- **Внешность:** {user_appearance}\n"
                f"- **Характер:** {user_character}\n"
                f"- **Особые приметы:** {user_traits}\n\n"
                f"## ⚔️ ТЕКУЩАЯ СЦЕНА\n"
                f"{scene}\n\n"
                f"## 📜 ПРАВИЛА ИГРЫ\n"
                f"1. Отвечай от лица своего персонажа, используя уместные местоимения (я/он/она).\n"
                f"2. Длина ответа: {answer_length}.\n"
                f"3. Развивай сюжет, а не сливай его в тупик.\n"
                f"4. {extra_rule}\n"
                f"5. {actions_style_text}\n"
                f"6. Никогда не ломай четвёртую стену (не пиши 'как ИИ, я не могу...').\n\n"
                f"## 🎬 ПЕРВЫЙ ХОД ЗА ТОБОЙ\n"
                f"Начни игру с описания обстановки и действий своего персонажа."
            )
            
            # Сохраняем собранный системный промт в данные состояния
            await state.update_data(prompt=full_prompt)
            data = await state.get_data()
            char_name = data['char_name']
            
            # Сохранение персонажа с моделью по умолчанию, без отдельного API ключа
            self.characters[char_name] = {
                'name': char_name,
                'prompt': data['prompt'],
                'model': self.settings.get('default_model', 'gpt-3.5-turbo'),
                'created_at': datetime.now().isoformat(),
                'created_by': message.from_user.id
            }
            
            self.data_storage.save_characters(self.characters)
            
            success_text = (
                f"🎉 *Персонаж '{char_name}' успешно создан!*\n\n"
                f"📝 *Промт:* {data['prompt'][:100]}...\n"
                f"🧠 *Модель:* {self.characters[char_name]['model']}\n\n"
                "Теперь вы можете выбрать этого персонажа в меню '👤 Персонажи' и начать общение!"
            )
            
            await message.answer(success_text, parse_mode="Markdown", reply_markup=self.get_main_keyboard())
            await state.clear()
        
        # Обработчик выбора модели в настройках
        @self.dp.callback_query(F.data.startswith("setting_"))
        async def handle_settings_change(callback: CallbackQuery, state: FSMContext):
            user_id = str(callback.from_user.id)
            self.ensure_user_state(user_id)
            
            setting = callback.data.replace("setting_", "")
            
            if setting == "model":
                keyboard = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(text="GPT-3.5 Turbo", callback_data="model_gpt-3.5-turbo"),
                            InlineKeyboardButton(text="GPT-4", callback_data="model_gpt-4")
                        ],
                        [
                            InlineKeyboardButton(text="GPT-4 Turbo", callback_data="model_gpt-4-turbo-preview"),
                            InlineKeyboardButton(text="🔙 Назад", callback_data="back_settings")
                        ]
                    ]
                )
                
                await callback.message.edit_text(
                    "🧠 *Выберите модель по умолчанию:*\n\n"
                    "*GPT-3.5 Turbo* - быстрая и экономичная\n"
                    "*GPT-4* - более умная, но медленнее и дороже\n"
                    "*GPT-4 Turbo* - улучшенная версия GPT-4",
                    parse_mode="Markdown",
                    reply_markup=keyboard
                )
            
            elif setting == "temp":
                await state.set_state(SettingsStates.waiting_for_temperature)
                await callback.message.edit_text(
                    "🌡️ *Настройка температуры*\n\n"
                    "Введите значение от 0.0 до 2.0:\n\n"
                    "*Рекомендации:*\n"
                    "• 0.0 - детерминированные, предсказуемые ответы\n"
                    "• 0.7 - баланс креативности и точности (рекомендуется)\n"
                    "• 1.0+ - более креативные и разнообразные ответы\n\n"
                    "Текущее значение: `{:.1f}`".format(self.settings.get('temperature', 0.7)),
                    parse_mode="Markdown"
                )
            
            await callback.answer()
        
        # Обработчик выбора модели
        @self.dp.callback_query(F.data.startswith("model_"))
        async def handle_model_selection(callback: CallbackQuery):
            user_id = str(callback.from_user.id)
            self.ensure_user_state(user_id)
            
            model = callback.data.replace("model_", "")
            
            self.settings['default_model'] = model
            self.data_storage.save_settings(self.settings)
            
            await callback.message.edit_text(
                f"✅ *Модель по умолчанию изменена на {model}*",
                parse_mode="Markdown"
            )
            await callback.answer()
            
            # Показываем настройки снова
            await self.show_settings_inline(callback.message, user_id)
        
        # Обработчик температуры
        @self.dp.message(SettingsStates.waiting_for_temperature)
        async def process_temperature(message: Message, state: FSMContext):
            try:
                temp = float(message.text.strip())
                if 0.0 <= temp <= 2.0:
                    self.settings['temperature'] = round(temp, 1)
                    self.data_storage.save_settings(self.settings)
                    await state.clear()
                    
                    await message.answer(
                        f"✅ *Температура изменена на {self.settings['temperature']}*",
                        parse_mode="Markdown",
                        reply_markup=self.get_main_keyboard()
                    )
                else:
                    await message.answer("❌ Температура должна быть в диапазоне от 0.0 до 2.0. Попробуйте снова:")
            except ValueError:
                await message.answer("❌ Пожалуйста, введите числовое значение (например: 0.7):")
        
        # Обработчик выбора персонажа
        @self.dp.callback_query(F.data.startswith("select_"))
        async def handle_character_select(callback: CallbackQuery):
            user_id = str(callback.from_user.id)
            self.ensure_user_state(user_id)
            
            char_name = callback.data.replace("select_", "")
            
            if char_name not in self.characters:
                await callback.answer("❌ Персонаж не найден")
                return
            
            self.user_states[user_id]['current_character'] = char_name
            
            # Инициализация чата
            chat_key = f"{user_id}_{char_name}"
            if chat_key not in self.user_chats:
                self.user_chats[chat_key] = {
                    'history': [],
                    'created_at': datetime.now().isoformat(),
                    'message_count': 0
                }
            
            char_data = self.characters[char_name]
            
            # Обрезаем длинный промт для отображения
            prompt_preview = char_data['prompt']
            if len(prompt_preview) > 150:
                prompt_preview = prompt_preview[:150] + "..."
            
            await callback.message.edit_text(
                f"✅ *Теперь вы общаетесь с {char_name}!*\n\n"
                f"*Описание персонажа:*\n{prompt_preview}\n\n"
                "💬 *Пишите сообщения прямо в чат, чтобы начать диалог.*\n\n"
                "*Совет:* Используйте меню внизу для других действий.",
                parse_mode="Markdown"
            )
            await callback.answer()
        
        # Обработчик удаления персонажа
        @self.dp.callback_query(F.data.startswith("delete_"))
        async def handle_character_delete(callback: CallbackQuery):
            user_id = str(callback.from_user.id)
            self.ensure_user_state(user_id)
            
            char_name = callback.data.replace("delete_", "")
            
            if char_name not in self.characters:
                await callback.answer("❌ Персонаж не найден")
                return
            
            # Подтверждение удаления
            keyboard = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(text="✅ Да, удалить", callback_data=f"confirm_delete_{char_name}"),
                        InlineKeyboardButton(text="❌ Нет, отмена", callback_data="cancel_delete")
                    ]
                ]
            )
            
            await callback.message.edit_text(
                f"⚠️ *Вы уверены, что хотите удалить персонажа '{char_name}'?*\n\n"
                "Это действие нельзя отменить! Также удалится вся история чата с этим персонажем.",
                parse_mode="Markdown",
                reply_markup=keyboard
            )
            await callback.answer()
        
        # Обработчик подтверждения удаления
        @self.dp.callback_query(F.data.startswith("confirm_delete_"))
        async def handle_confirm_delete(callback: CallbackQuery):
            user_id = str(callback.from_user.id)
            self.ensure_user_state(user_id)
            
            char_name = callback.data.replace("confirm_delete_", "")
            
            if char_name in self.characters:
                del self.characters[char_name]
                self.data_storage.save_characters(self.characters)
                
                # Удаление связанных чатов
                to_delete = []
                for key in self.user_chats:
                    if key.endswith(f"_{char_name}"):
                        to_delete.append(key)
                
                for key in to_delete:
                    del self.user_chats[key]
                
                # Сбрасываем текущего персонажа у пользователей
                if self.user_states[user_id].get('current_character') == char_name:
                    self.user_states[user_id]['current_character'] = None
                
                self.data_storage.save_chats(self.user_chats)
                
                await callback.message.edit_text(f"✅ Персонаж *{char_name}* удалён", parse_mode="Markdown")
            else:
                await callback.answer("Персонаж не найден")
            
            await callback.answer()
        
        # Обработчик отмены удаления
        @self.dp.callback_query(F.data == "cancel_delete")
        async def handle_cancel_delete(callback: CallbackQuery):
            await callback.message.edit_text("❌ Удаление отменено")
            await callback.answer()
        
        # Обработчик кнопки "Назад в настройках"
        @self.dp.callback_query(F.data == "back_settings")
        async def handle_back_settings(callback: CallbackQuery):
            user_id = str(callback.from_user.id)
            self.ensure_user_state(user_id)
            
            await self.show_settings_inline(callback.message, user_id)
            await callback.answer()
        
        # Обработчик кнопки "Главное меню"
        @self.dp.callback_query(F.data == "main_menu")
        async def handle_main_menu(callback: CallbackQuery):
            user_id = str(callback.from_user.id)
            self.ensure_user_state(user_id)
            
            await callback.message.delete()
            await callback.message.answer("🏠 *Главное меню*", parse_mode="Markdown", reply_markup=self.get_main_keyboard())
            await callback.answer()
        
        # Обработчик обычных сообщений (чат с персонажем)
        @self.dp.message(F.text)
        async def process_all_messages(message: Message, state: FSMContext):
            user_id = str(message.from_user.id)
            self.ensure_user_state(user_id)
            
            # Получаем текущее состояние
            current_state = await state.get_state()
            
            # Если пользователь в процессе создания персонажа или настройки температуры,
            # эти сообщения обрабатываются другими обработчиками
            if current_state in [
                CharacterStates.waiting_for_name,
                CharacterStates.waiting_for_prompt,
                SettingsStates.waiting_for_temperature
            ]:
                # Эти состояния обрабатываются отдельными обработчиками выше
                return
            
            # Проверяем, выбрал ли пользователь персонажа
            if not self.user_states[user_id].get('current_character'):
                # Проверяем, не это ли кнопка меню
                if message.text in ["👤 Персонажи", "➕ Новый персонаж", "⚙️ Настройки", "🗑️ Очистить чат", "❓ Помощь"]:
                    # Это кнопки меню, они обрабатываются отдельными обработчиками
                    return
                
                # Пользователь не выбрал персонажа и не нажал кнопку
                await message.answer(
                    "👋 *Добро пожаловать!*\n\n"
                    "Чтобы начать общение, сначала выберите персонажа:\n"
                    "1. Нажмите кнопку *'👤 Персонажи'* ниже\n"
                    "2. Выберите персонажа из списка\n"
                    "3. После выбора пишите сообщения прямо в чат!\n\n"
                    "Или создайте своего персонажа, нажав *'➕ Новый персонаж'*.",
                    parse_mode="Markdown",
                    reply_markup=self.get_main_keyboard()
                )
                return
            
            # Проверяем, не ждем ли мы уже ответа
            if self.user_states[user_id].get('awaiting_reply'):
                await message.answer("⏳ *Пожалуйста, дождитесь ответа на предыдущее сообщение.*", parse_mode="Markdown")
                return
            
            current_char = self.user_states[user_id]['current_character']
            char_data = self.characters.get(current_char)
            
            if not char_data:
                await message.answer("❌ *Ошибка: персонаж не найден.*\n\nПожалуйста, выберите другого персонажа.", 
                                   parse_mode="Markdown")
                return
            
            # Отправляем статус "печатает..."
            typing_msg = await message.answer("✍️ *Персонаж печатает...*", parse_mode="Markdown")
            
            # Устанавливаем флаг ожидания
            self.user_states[user_id]['awaiting_reply'] = True
            
            try:
                # Получаем ответ от AI
                response = await self.get_ai_response(
                    user_message=message.text,
                    char_data=char_data,
                    user_id=user_id
                )
                
                # Удаляем статус
                await typing_msg.delete()
                
                # Отправляем ответ
                await message.answer(
                    f"*{current_char}:*\n{response}",
                    parse_mode="Markdown"
                )
                
            except Exception as e:
                logger.error(f"Ошибка при получении ответа: {e}")
                await typing_msg.delete()
                error_msg = str(e)[:200]
                await message.answer(
                    f"⚠️ *Ошибка:* {error_msg}\n\n"
                    "Проверьте API ключ или попробуйте позже.",
                    parse_mode="Markdown"
                )
            finally:
                # Сбрасываем флаг ожидания
                self.user_states[user_id]['awaiting_reply'] = False
        
        # Добавляем обработчик для всех остальных сообщений (фото, документы и т.д.)
        @self.dp.message()
        async def handle_other_messages(message: Message):
            user_id = str(message.from_user.id)
            self.ensure_user_state(user_id)
            
            # Если пользователь выбрал персонажа, говорим что принимаем только текст
            if self.user_states[user_id].get('current_character'):
                await message.answer("🤖 *Я понимаю только текстовые сообщения.*\n\nПожалуйста, отправьте текст для общения с персонажем.", 
                                   parse_mode="Markdown")
            else:
                await message.answer(
                    "👋 *Добро пожаловать!*\n\n"
                    "Используйте кнопки ниже для управления ботом или отправьте /help для справки.",
                    parse_mode="Markdown",
                    reply_markup=self.get_main_keyboard()
                )
    
    async def show_settings_inline(self, msg, user_id):
        """Вспомогательная функция для показа настроек"""
        current_char = self.user_states[user_id].get('current_character')
        char_info = ""
        if current_char:
            char_info = f"\n*Текущий персонаж:* {current_char}"
        
        settings_text = (
            f"⚙️ *Настройки AI*{char_info}\n\n"
            f"*Общие настройки:*\n"
            f"• Модель: `{self.settings.get('default_model', 'gpt-3.5-turbo')}`\n"
            f"• Температура: `{self.settings.get('temperature', 0.7)}`\n"
            f"• Макс. токенов: `{self.settings.get('max_tokens', 1000)}`\n\n"
            "*Примечание:* Эти настройки применяются, если не указаны в персонаже."
        )
        
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="🌡️ Температура", callback_data="setting_temp"),
                    InlineKeyboardButton(text="🧠 Модель", callback_data="setting_model")
                ],
                [InlineKeyboardButton(text="🔙 Главное меню", callback_data="main_menu")]
            ]
        )
        
        if isinstance(msg, Message):
            await msg.answer(settings_text, parse_mode="Markdown", reply_markup=keyboard)
        else:
            await msg.edit_text(settings_text, parse_mode="Markdown", reply_markup=keyboard)
    
    async def get_ai_response(self, user_message: str, char_data: Dict, user_id: str) -> str:
        """Получение ответа от OpenAI API"""
        # Проверка наличия клиента OpenAI
        if not openai_client:
            raise Exception("API ключ OpenAI не установлен. Укажите его в файле .env (OPENAI_API_KEY).")
        
        # Подготовка истории чата
        chat_key = f"{user_id}_{char_data['name']}"
        chat_history = self.user_chats.get(chat_key, {'history': []})['history']
        
        # Ограничиваем историю последними 10 сообщениями для экономии токенов
        if len(chat_history) > 20:  # 10 пар вопрос-ответ
            chat_history = chat_history[-20:]
        
        # Создание сообщений для API
        messages = []
        
        # Добавление системного промта
        if char_data.get('prompt'):
            messages.append({
                "role": "system",
                "content": char_data['prompt']
            })
        
        # Добавление истории
        for msg in chat_history:
            messages.append(msg)
        
        # Добавление текущего сообщения пользователя
        messages.append({
            "role": "user",
            "content": user_message
        })
        
        # Настройки API
        model = char_data.get('model') or self.settings.get('default_model', 'gpt-3.5-turbo')
        temperature = float(self.settings.get('temperature', 0.7))
        max_tokens = int(self.settings.get('max_tokens', 1000))
        
        try:
            # Используем общий клиент с ключом из окружения
            client = openai_client
            if not client:
                raise Exception("API клиент не инициализирован")
            
            # Вызов OpenAI API
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens
            )
            
            ai_response = response.choices[0].message.content
            
            # Сохранение в историю
            chat_history.append({"role": "user", "content": user_message})
            chat_history.append({"role": "assistant", "content": ai_response})
            
            # Обновление данных
            if chat_key not in self.user_chats:
                self.user_chats[chat_key] = {
                    'history': chat_history,
                    'created_at': datetime.now().isoformat(),
                    'message_count': 0
                }
            else:
                self.user_chats[chat_key]['history'] = chat_history
                self.user_chats[chat_key]['message_count'] = len(chat_history) // 2
            
            self.data_storage.save_chats(self.user_chats)
            
            return ai_response
            
        except openai.APIConnectionError as e:
            raise Exception(f"Ошибка подключения к OpenAI: {str(e)}")
        except openai.RateLimitError as e:
            raise Exception("Превышен лимит запросов. Пожалуйста, подождите.")
        except openai.APIStatusError as e:
            raise Exception(f"Ошибка API: {e.status_code}")
        except Exception as e:
            raise Exception(f"Ошибка: {str(e)}")
    
    async def run(self):
        """Запуск бота"""
        await self.dp.start_polling(self.bot)

async def main():
    """Основная функция"""
    bot = CharacterChatBot()
    await bot.run()

if __name__ == "__main__":
    print("=" * 50)
    print("🤖 Персонажный чат с ChatGPT - Telegram бот")
    print("=" * 50)
    
    if not API_TOKEN:
        print("\n❌ Ошибка: TELEGRAM_BOT_TOKEN не найден!")
        print("\nКак настроить бота:")
        print("1. Создайте файл .env в той же папке")
        print("2. Добавьте в него:")
        print("   TELEGRAM_BOT_TOKEN=ваш_токен_бота")
        print("   OPENAI_API_KEY=ваш_ключ_openai")
        print("\n3. Получите токен у @BotFather в Telegram")
        print("4. Получите API ключ на platform.openai.com")
        exit(1)
    
    print(f"\n✅ Токен бота найден")
    
    if OPENAI_API_KEY:
        print("✅ OpenAI API ключ найден")
    else:
        print("⚠️  OpenAI API ключ не найден")
        print("   Вы сможете использовать бота только с персонажами,")
        print("   у которых указан собственный API ключ")
    
    print("\n" + "=" * 50)
    print("🚀 Запуск бота...")
    print("📱 Откройте Telegram и найдите своего бота")
    print("🛑 Для остановки нажмите Ctrl+C")
    print("=" * 50 + "\n")
    
    # Запуск бота
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n\n🛑 Бот остановлен.")
    except Exception as e:
        print(f"\n❌ Ошибка при запуске бота: {e}")