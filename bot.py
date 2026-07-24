import asyncio
import logging
import time
import random
import html
import aiosqlite
from aiogram import Bot, Dispatcher, F, Router
from aiogram.types import Message, CallbackQuery, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardMarkup, InlineKeyboardButton, TelegramObject
from aiogram.filters import Command, StateFilter, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from typing import Callable, Dict, Any, Awaitable

# --- НАСТРОЙКИ ---
BOT_TOKEN = "8943473900:AAHP8h7kvtWuniy_neA_o-xCEfOiYj9Z9lM"
ADMIN_USERNAMES = ["diffysh1", "kvizzon"] # ID админов без @, в нижнем регистре
DB_NAME = "rftl_bet.db"

# Каналы для обязательной подписки
CHANNELS = [
    {"username": "@bil_betrftl", "url": "https://t.me/bil_betrftl", "name": "BIL BET RFTL"},
    {"username": "@flashscorerftl", "url": "https://t.me/flashscorerftl", "name": "Flashscore RFTL"}
]

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()

# --- FSM (Состояния) ---
class AdminState(StatesGroup):
    waiting_for_match_data = State()
    waiting_for_delete_match = State()
    waiting_for_calc_match = State()
    waiting_for_task_data = State()
    waiting_for_interactive_data = State()
    waiting_for_finish_inter = State() 
    waiting_for_give_coins_target = State()
    waiting_for_give_coins_amount = State()
    waiting_for_promocode_data = State()

class BetState(StatesGroup):
    waiting_for_amount = State()

class TransferState(StatesGroup):
    waiting_for_recipient = State()
    waiting_for_amount = State()

class PromoState(StatesGroup):
    waiting_for_promo = State()

# --- БАЗА ДАННЫХ ---
async def init_db():
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute('''CREATE TABLE IF NOT EXISTS users (
                            user_id INTEGER PRIMARY KEY, 
                            username TEXT, 
                            balance INTEGER DEFAULT 1000,
                            last_bonus REAL DEFAULT 0)''')
        await db.execute('''CREATE TABLE IF NOT EXISTS matches (
                            id INTEGER PRIMARY KEY AUTOINCREMENT, 
                            match_name TEXT, 
                            odds_1 REAL, odds_x REAL, odds_2 REAL, 
                            status TEXT DEFAULT 'active',
                            result TEXT DEFAULT NULL)''')
        await db.execute('''CREATE TABLE IF NOT EXISTS bets (
                            id INTEGER PRIMARY KEY AUTOINCREMENT, 
                            user_id INTEGER, match_id INTEGER, 
                            choice TEXT, amount INTEGER, 
                            odds REAL DEFAULT 1.0,
                            status TEXT DEFAULT 'pending')''')
        await db.execute('''CREATE TABLE IF NOT EXISTS tasks (
                            id INTEGER PRIMARY KEY AUTOINCREMENT, 
                            description TEXT, reward INTEGER)''')
        
        await db.execute('''CREATE TABLE IF NOT EXISTS interactives (
                            id INTEGER PRIMARY KEY AUTOINCREMENT, 
                            description TEXT,
                            options TEXT,
                            reward INTEGER DEFAULT 0,
                            status TEXT DEFAULT 'active')''')
                            
        await db.execute('''CREATE TABLE IF NOT EXISTS inter_votes (
                            id INTEGER PRIMARY KEY AUTOINCREMENT, 
                            interactive_id INTEGER,
                            user_id INTEGER,
                            choice TEXT)''')
                            
        await db.execute('''CREATE TABLE IF NOT EXISTS promocodes (
                            code TEXT PRIMARY KEY,
                            reward INTEGER,
                            uses_left INTEGER)''')
        await db.execute('''CREATE TABLE IF NOT EXISTS used_promocodes (
                            user_id INTEGER,
                            code TEXT,
                            PRIMARY KEY (user_id, code))''')
        
        try: await db.execute("ALTER TABLE users ADD COLUMN last_bonus REAL DEFAULT 0")
        except: pass
        try: await db.execute("ALTER TABLE matches ADD COLUMN result TEXT DEFAULT NULL")
        except: pass
        try: await db.execute("ALTER TABLE bets ADD COLUMN odds REAL DEFAULT 1.0")
        except: pass
        try: await db.execute("ALTER TABLE bets ADD COLUMN status TEXT DEFAULT 'pending'")
        except: pass
        try: await db.execute("ALTER TABLE interactives ADD COLUMN options TEXT")
        except: pass
        try: await db.execute("ALTER TABLE interactives ADD COLUMN reward INTEGER DEFAULT 0")
        except: pass
        try: await db.execute("ALTER TABLE interactives ADD COLUMN status TEXT DEFAULT 'active'")
        except: pass
        await db.commit()

# --- КЛАВИАТУРЫ ---
def get_main_kb(is_admin_user=False):
    kb = [
        [KeyboardButton(text="⚽️ Линия матчей"), KeyboardButton(text="👤 Профиль")],
        [KeyboardButton(text="📝 Мои ставки"), KeyboardButton(text="🏆 Топ 10")],
        [KeyboardButton(text="🤝 Рефералка"), KeyboardButton(text="💸 Перевод")],
        [KeyboardButton(text="🎁 Бонус"), KeyboardButton(text="🎟 Промокод")],
        [KeyboardButton(text="📋 Задания"), KeyboardButton(text="🏆 Интерактив")]
    ]
    if is_admin_user:
        kb.append([KeyboardButton(text="⚙️ Админ-панель")])
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def get_admin_kb():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="➕ Добавить матч"), KeyboardButton(text="✅ Рассчитать матч")],
            [KeyboardButton(text="❌ Удалить матч"), KeyboardButton(text="💰 Выдать монеты")],
            [KeyboardButton(text="➕ Добавить задание"), KeyboardButton(text="➕ Интерактив")],
            [KeyboardButton(text="✅ Завершить интерактив"), KeyboardButton(text="🎟 Добавить промокод")],
            [KeyboardButton(text="🔙 Выйти из админки")]
        ], resize_keyboard=True
    )

def get_sub_kb():
    kb = []
    for ch in CHANNELS:
        kb.append([InlineKeyboardButton(text=f"Подписаться на {ch['name']}", url=ch['url'])])
    kb.append([InlineKeyboardButton(text="✅ Проверить подписку", callback_data="check_sub")])
    return InlineKeyboardMarkup(inline_keyboard=kb)

# --- ПРОВЕРКА НА АДМИНА ---
def is_admin(username: str):
    if not username: return False
    return username.lower() in ADMIN_USERNAMES

# --- MIDDLEWARE ДЛЯ ПРОВЕРКИ ПОДПИСКИ ---
class SubMiddleware(BaseMiddleware):
    async def __call__(self, handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]], event: TelegramObject, data: Dict[str, Any]) -> Any:
        user = data.get('event_from_user')
        if not user: return await handler(event, data)

        if isinstance(event, Message) and event.text and event.text.startswith('/start'):
            return await handler(event, data)
        if isinstance(event, CallbackQuery) and event.data == "check_sub":
            return await handler(event, data)

        bot_instance: Bot = data['bot']
        is_subbed = True
        
        for ch in CHANNELS:
            try:
                member = await bot_instance.get_chat_member(chat_id=ch["username"], user_id=user.id)
                if member.status in ['left', 'kicked', 'banned']:
                    is_subbed = False
                    break
            except Exception:
                is_subbed = False
                break

        if not is_subbed:
            text = "❗ **Обязательная подписка**\n\nДля использования бота, получения бонусов и ставок, подпишитесь на наши каналы:"
            if isinstance(event, Message):
                await event.answer(text, reply_markup=get_sub_kb(), parse_mode="Markdown")
            elif isinstance(event, CallbackQuery):
                if event.message:
                    await event.message.answer(text, reply_markup=get_sub_kb(), parse_mode="Markdown")
                await event.answer()
            return

        return await handler(event, data)

router.message.middleware(SubMiddleware())
router.callback_query.middleware(SubMiddleware())
dp.include_router(router)

# ==========================================
#               БЛОК ПОЛЬЗОВАТЕЛЯ
# ==========================================

@router.message(CommandStart())
async def cmd_start(message: Message):
    user_id = message.from_user.id
    username = message.from_user.username
    
    args = message.text.split()
    referrer_id = None
    if len(args) > 1 and args[1].isdigit():
        referrer_id = int(args[1])

    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,)) as cursor:
            user_exists = await cursor.fetchone()

        if not user_exists:
            start_balance = 1000
            if referrer_id and referrer_id != user_id:
                start_balance += 200
                await db.execute("UPDATE users SET balance = balance + 500 WHERE user_id = ?", (referrer_id,))
                try: await bot.send_message(referrer_id, f"🎉 По твоей ссылке зарегистрировался новый игрок! Ты получил 500 коинов.")
                except: pass
            
            await db.execute("INSERT INTO users (user_id, username, balance) VALUES (?, ?, ?)", 
                             (user_id, username, start_balance))
            await db.commit()
    
    await message.answer(
        "👋 Добро пожаловать в **BIL RFTL BET**!\n\nДелай ставки на матчи, выполняй задания и зови друзей!\n\n❗ **Важно:** перед началом работы подпишись на каналы ниже:",
        reply_markup=get_sub_kb(), parse_mode="Markdown"
    )

@router.callback_query(F.data == "check_sub")
async def process_check_sub(callback: CallbackQuery, bot: Bot):
    is_subbed = True
    for ch in CHANNELS:
        try:
            member = await bot.get_chat_member(chat_id=ch["username"], user_id=callback.from_user.id)
            if member.status in ['left', 'kicked', 'banned']:
                is_subbed = False
                break
        except:
            is_subbed = False
            break

    if is_subbed:
        if callback.message:
            await callback.message.delete()
            await callback.message.answer(
                "✅ Спасибо за подписку! Доступ к функционалу открыт.", 
                reply_markup=get_main_kb(is_admin(callback.from_user.username))
            )
    else:
        await callback.answer("❌ Вы не подписались на все каналы!", show_alert=True)

@router.message(F.text == "👤 Профиль")
async def profile_handler(message: Message):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT balance FROM users WHERE user_id = ?", (message.from_user.id,)) as cursor:
            user = await cursor.fetchone()
            balance = user[0] if user else 0
    await message.answer(f"👤 Твой профиль:\nID: `{message.from_user.id}`\n💰 Баланс: **{balance} RFTL-коинов**", parse_mode="Markdown")

@router.message(F.text == "🎁 Бонус")
async def bonus_handler(message: Message):
    user_id = message.from_user.id
    current_time = time.time()
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT last_bonus, balance FROM users WHERE user_id = ?", (user_id,)) as cursor:
            user = await cursor.fetchone()
            if not user: return await message.answer("Сначала напиши /start")
            
            last_bonus, _ = user
            if current_time - last_bonus < 3600:
                left_minutes = int((3600 - (current_time - last_bonus)) // 60)
                return await message.answer(f"⏳ Следующий бонус можно получить через {left_minutes} мин.")
            
            bonus_amount = random.randint(100, 500)
            await db.execute("UPDATE users SET balance = balance + ?, last_bonus = ? WHERE user_id = ?", 
                             (bonus_amount, current_time, user_id))
            await db.commit()
    await message.answer(f"🎁 Ты получил бонус: **{bonus_amount} коинов**!\nСледующий бонус через час.", parse_mode="Markdown")

@router.message(F.text == "🤝 Рефералка")
async def referral_handler(message: Message):
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start={message.from_user.id}"
    await message.answer(f"🤝 **Реферальная программа**\n\nПриглашай друзей!\nТебе: `+500 коинов`\nДругу: `+200 коинов`\n\nТвоя ссылка:\n`{ref_link}`", parse_mode="Markdown")

@router.message(F.text == "🏆 Топ 10")
async def top_10_handler(message: Message):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT username, user_id, balance FROM users ORDER BY balance DESC LIMIT 10") as cursor:
            top_users = await cursor.fetchall()
    text = "🏆 <b>Топ 10 богатейших игроков:</b>\n\n"
    for i, (uname, uid, bal) in enumerate(top_users, 1):
        # Экранируем никнеймы, чтобы спецсимволы (<, >) не ломали HTML
        safe_uname = html.escape(uname) if uname else f"ID: {uid}"
        display_name = f"@{safe_uname}" if uname else safe_uname
        text += f"{i}. {display_name} — {bal} 💰\n"
    await message.answer(text, parse_mode="HTML")

@router.message(F.text == "📝 Мои ставки")
async def my_bets_handler(message: Message):
    async with aiosqlite.connect(DB_NAME) as db:
        query = """SELECT m.match_name, b.choice, b.amount, b.odds, b.status 
                   FROM bets b JOIN matches m ON b.match_id = m.id 
                   WHERE b.user_id = ? ORDER BY b.id DESC LIMIT 10"""
        async with db.execute(query, (message.from_user.id,)) as cursor:
            bets = await cursor.fetchall()
    if not bets: return await message.answer("Ты еще не делал ставок.")
    text = "📝 **Твои последние ставки:**\n\n"
    for match_name, choice, amount, odds, status in bets:
        if status == 'pending': stat_icon = "⏳ Ожидает"
        elif status == 'won': stat_icon = f"✅ Выигрыш: {int(amount * odds)}"
        else: stat_icon = "❌ Проигрыш"
        text += f"🏟 **{match_name}** | Исход: {choice} ({odds})\nПоставлено: {amount} 💰 | Статус: {stat_icon}\n\n"
    await message.answer(text, parse_mode="Markdown")

# --- ПЕРЕВОДЫ КОИНОВ ---
@router.message(F.text == "💸 Перевод")
async def transfer_start(message: Message, state: FSMContext):
    await state.set_state(TransferState.waiting_for_recipient)
    await message.answer("Введите ID или Username (@username) игрока для перевода:")

@router.message(TransferState.waiting_for_recipient)
async def transfer_recipient(message: Message, state: FSMContext):
    target = message.text.replace("@", "").strip()
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT user_id, username FROM users WHERE user_id = ? OR username = ?", (target if target.isdigit() else 0, target))
        user = await cursor.fetchone()
        if not user:
            await state.clear()
            return await message.answer("❌ Игрок не найден.")
        if user[0] == message.from_user.id:
            await state.clear()
            return await message.answer("❌ Нельзя переводить себе.")
        await state.update_data(target_id=user[0])
        await state.set_state(TransferState.waiting_for_amount)
        await message.answer("Игрок найден! Введите сумму перевода:")

@router.message(TransferState.waiting_for_amount)
async def transfer_amount(message: Message, state: FSMContext):
    if not message.text.isdigit() or int(message.text) <= 0: return await message.answer("❌ Сумма должна быть положительным числом.")
    amount = int(message.text)
    data = await state.get_data()
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT balance FROM users WHERE user_id = ?", (message.from_user.id,)) as cursor:
            user_row = await cursor.fetchone()
            if not user_row:
                await state.clear()
                return await message.answer("❌ Ошибка профиля.")
            sender_bal = user_row[0]
            
        if sender_bal < amount:
            await state.clear()
            return await message.answer("❌ Недостаточно средств.")
        await db.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (amount, message.from_user.id))
        await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, data['target_id']))
        await db.commit()
    await state.clear()
    await message.answer(f"✅ Успешно переведено **{amount} коинов**.", parse_mode="Markdown")
    try: await bot.send_message(data['target_id'], f"💸 Вам поступил перевод **{amount} коинов**!", parse_mode="Markdown")
    except: pass

# --- ПРОМОКОДЫ ---
@router.message(F.text == "🎟 Промокод")
async def promo_start(message: Message, state: FSMContext):
    await state.set_state(PromoState.waiting_for_promo)
    await message.answer("Введите промокод:")

@router.message(PromoState.waiting_for_promo)
async def process_promo(message: Message, state: FSMContext):
    code = message.text.strip()
    user_id = message.from_user.id
    
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT reward, uses_left FROM promocodes WHERE code = ?", (code,)) as cursor:
            promo = await cursor.fetchone()
            
        if not promo or promo[1] <= 0:
            await state.clear()
            return await message.answer("❌ Промокод не существует или закончился.")
            
        reward, uses_left = promo[0], promo[1]
        
        async with db.execute("SELECT 1 FROM used_promocodes WHERE user_id = ? AND code = ?", (user_id, code)) as cursor:
            if await cursor.fetchone():
                await state.clear()
                return await message.answer("❌ Вы уже активировали этот промокод.")
                
        await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (reward, user_id))
        await db.execute("UPDATE promocodes SET uses_left = uses_left - 1 WHERE code = ?", (code,))
        await db.execute("INSERT INTO used_promocodes (user_id, code) VALUES (?, ?)", (user_id, code))
        await db.commit()
        
    await state.clear()
    await message.answer(f"✅ Промокод успешно активирован! Вы получили **{reward} коинов**.", parse_mode="Markdown")

# --- СТАВКИ ---
@router.message(F.text == "⚽️ Линия матчей")
async def matches_handler(message: Message):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT id, match_name, odds_1, odds_x, odds_2 FROM matches WHERE status = 'active'") as cursor:
            matches = await cursor.fetchall()
    if not matches: return await message.answer("Пока нет активных матчей.")
    
    # Бот выведет все активные матчи по очереди (неважно, 2 их или 15)
    for match in matches:
        match_id, name, o1, ox, o2 = match
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"П1 ({o1})", callback_data=f"bet_{match_id}_П1"),
             InlineKeyboardButton(text=f"Х ({ox})", callback_data=f"bet_{match_id}_Х"),
             InlineKeyboardButton(text=f"П2 ({o2})", callback_data=f"bet_{match_id}_П2")]
        ])
        await message.answer(f"🏟 **{name}**", reply_markup=kb, parse_mode="Markdown")

@router.callback_query(F.data.startswith("bet_"))
async def process_bet_click(callback: CallbackQuery, state: FSMContext):
    if not callback.message: return
    _, match_id, choice = callback.data.split("_")
    user_id = callback.from_user.id
    
    # Проверка на то, ставил ли юзер уже на этот матч
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT 1 FROM bets WHERE user_id = ? AND match_id = ?", (user_id, int(match_id))) as cursor:
            if await cursor.fetchone():
                return await callback.answer("❌ Вы уже делали ставку на этот матч! Разрешена только 1 ставка на 1 матч.", show_alert=True)
                
    await state.update_data(match_id=match_id, choice=choice)
    await state.set_state(BetState.waiting_for_amount)
    await callback.message.answer(f"Выбран исход: **{choice}**.\nВведите сумму ставки:", parse_mode="Markdown")
    await callback.answer()

@router.message(BetState.waiting_for_amount)
async def process_bet_amount(message: Message, state: FSMContext):
    if not message.text.isdigit() or int(message.text) <= 0: return await message.answer("❌ Сумма должна быть положительным числом.")
    amount = int(message.text)
    data = await state.get_data()
    match_id, choice = data['match_id'], data['choice']
    
    async with aiosqlite.connect(DB_NAME) as db:
        # Двойная проверка на наличие ставки (от случайного дублирования)
        async with db.execute("SELECT 1 FROM bets WHERE user_id = ? AND match_id = ?", (message.from_user.id, int(match_id))) as cursor:
            if await cursor.fetchone():
                await state.clear()
                return await message.answer("❌ Вы уже делали ставку на этот матч! Разрешена только 1 ставка на 1 матч.")
                
        async with db.execute("SELECT status, odds_1, odds_x, odds_2 FROM matches WHERE id = ?", (match_id,)) as cursor:
            match_data = await cursor.fetchone()
        if not match_data or match_data[0] != 'active':
            await state.clear()
            return await message.answer("❌ Матч недоступен.")
            
        odds = match_data[1] if choice == 'П1' else match_data[2] if choice == 'Х' else match_data[3]
        async with db.execute("SELECT balance FROM users WHERE user_id = ?", (message.from_user.id,)) as cursor:
            balance_row = await cursor.fetchone()
            if not balance_row:
                await state.clear()
                return await message.answer("❌ Ошибка профиля.")
            balance = balance_row[0]
            
        if balance < amount:
            await state.clear()
            return await message.answer(f"❌ Недостаточно средств! Баланс: {balance}")
            
        await db.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (amount, message.from_user.id))
        await db.execute("INSERT INTO bets (user_id, match_id, choice, amount, odds) VALUES (?, ?, ?, ?, ?)", (message.from_user.id, match_id, choice, amount, odds))
        await db.commit()
    await state.clear()
    await message.answer(f"✅ Ставка **{amount}** коинов на **{choice}** (кэф {odds}) принята!", parse_mode="Markdown")

# --- ЗАДАНИЯ И ИНТЕРАКТИВ ПОЛЬЗОВАТЕЛЯ ---
@router.message(F.text == "📋 Задания")
async def tasks_handler(message: Message):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT description, reward FROM tasks") as cursor:
            tasks = await cursor.fetchall()
    if not tasks: return await message.answer("Пока нет заданий.")
    text = "📋 **Доступные задания:**\n\n"
    for desc, rew in tasks: text += f"🔸 {desc} (Награда: {rew} 💰)\n"
    await message.answer(text, parse_mode="Markdown")

@router.message(F.text == "🏆 Интерактив")
async def interactive_handler(message: Message):
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT id, description, options, reward FROM interactives WHERE status = 'active'") as cursor:
            interactives = await cursor.fetchall()
            
    if not interactives: return await message.answer("Пока нет активных интерактивов.")
    
    for i_id, desc, options_str, reward in interactives:
        if not options_str: continue 
        options = [o.strip() for o in options_str.split(',')]
        
        kb_buttons = [[InlineKeyboardButton(text=opt, callback_data=f"ivote_{i_id}_{i}")] for i, opt in enumerate(options)]
        kb = InlineKeyboardMarkup(inline_keyboard=kb_buttons)
        
        await message.answer(f"🏆 **{desc}**\n💰 Приз за верный выбор: **{reward} коинов**\n👇 Сделайте ваш выбор:", reply_markup=kb, parse_mode="Markdown")

@router.callback_query(F.data.startswith("ivote_"))
async def process_inter_vote(callback: CallbackQuery):
    _, i_id, opt_idx = callback.data.split("_")
    i_id, opt_idx = int(i_id), int(opt_idx)
    user_id = callback.from_user.id
    
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT options, status FROM interactives WHERE id = ?", (i_id,)) as cursor:
            inter = await cursor.fetchone()
            
        if not inter or inter[1] != 'active':
            return await callback.answer("❌ Интерактив уже недоступен или завершен.", show_alert=True)
            
        async with db.execute("SELECT 1 FROM inter_votes WHERE interactive_id = ? AND user_id = ?", (i_id, user_id)) as cursor:
            if await cursor.fetchone():
                return await callback.answer("❌ Вы уже сделали свой выбор в этом интерактиве!", show_alert=True)
                
        options = [o.strip() for o in inter[0].split(',')]
        if opt_idx >= len(options): return await callback.answer("Ошибка вариантов.", show_alert=True)
        
        choice = options[opt_idx]
        await db.execute("INSERT INTO inter_votes (interactive_id, user_id, choice) VALUES (?, ?, ?)", (i_id, user_id, choice))
        await db.commit()
        
    await callback.answer(f"✅ Ваш выбор «{choice}» принят!", show_alert=True)

# ==========================================
#               БЛОК АДМИНА
# ==========================================

@router.message(F.text.in_(["⚙️ Админ-панель", "/admin"]))
async def cmd_admin(message: Message):
    if not is_admin(message.from_user.username): return
    await message.answer("🔐 Панель управления.", reply_markup=get_admin_kb())

@router.message(F.text == "🔙 Выйти из админки")
async def exit_admin(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Выход выполнен.", reply_markup=get_main_kb(is_admin(message.from_user.username)))

# --- ДОБАВЛЕНИЕ И ЗАВЕРШЕНИЕ ИНТЕРАКТИВА ---
@router.message(F.text == "➕ Интерактив")
async def admin_add_inter_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.username): return
    await state.set_state(AdminState.waiting_for_interactive_data)
    await message.answer(
        "Введите данные интерактива в формате:\n`Описание | Вариант 1, Вариант 2, Вариант 3 | Приз`\n\n"
        "Пример:\n`Кто забьет первым? | Реал, Челси, Никто | 500`", 
        parse_mode="Markdown", reply_markup=get_admin_kb()
    )

@router.message(AdminState.waiting_for_interactive_data)
async def process_add_inter(message: Message, state: FSMContext):
    try:
        parts = message.text.split("|")
        desc = parts[0].strip()
        options = parts[1].strip()
        reward = int(parts[2].strip())
        
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("INSERT INTO interactives (description, options, reward) VALUES (?, ?, ?)", (desc, options, reward))
            await db.commit()
        await state.clear()
        await message.answer(f"✅ Интерактив успешно добавлен!\nВопрос: {desc}\nВарианты: {options}\nПриз: {reward} 💰", reply_markup=get_admin_kb())
    except Exception:
        await message.answer("❌ Ошибка формата. Попробуй еще раз точно по шаблону.", reply_markup=get_admin_kb())

@router.message(F.text == "✅ Завершить интерактив")
async def admin_finish_inter_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.username): return
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT id, description, options FROM interactives WHERE status = 'active'") as cursor:
            inters = await cursor.fetchall()
            
    if not inters:
        return await message.answer("Нет активных интерактивов для завершения.", reply_markup=get_admin_kb())
        
    text = "Отправьте **ID** интерактива для завершения и определения победителя:\n\n"
    for i_id, desc, opts in inters:
        text += f"ID: `{i_id}` | {desc}\n"
        
    await state.set_state(AdminState.waiting_for_finish_inter)
    await message.answer(text, parse_mode="Markdown", reply_markup=get_admin_kb())

@router.message(AdminState.waiting_for_finish_inter)
async def admin_finish_inter_process(message: Message, state: FSMContext):
    if not message.text.isdigit(): return await message.answer("❌ Отправьте число (ID интерактива).")
    i_id = int(message.text)
    
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT description, options, reward FROM interactives WHERE id = ? AND status = 'active'", (i_id,)) as cursor:
            inter = await cursor.fetchone()
            
    if not inter: return await message.answer("❌ Интерактив не найден или уже завершен.", reply_markup=get_admin_kb())
    
    desc, options_str, reward = inter
    options = [o.strip() for o in options_str.split(',')]
    
    kb_buttons = [[InlineKeyboardButton(text=f"Победил: {opt}", callback_data=f"iwin_{i_id}_{i}")] for i, opt in enumerate(options)]
    kb = InlineKeyboardMarkup(inline_keyboard=kb_buttons)
    
    await state.clear()
    await message.answer(f"Завершение интерактива: **{desc}**\nПриз: {reward} 💰\n\n**Какой вариант оказался верным?**", reply_markup=kb, parse_mode="Markdown")

@router.callback_query(F.data.startswith("iwin_"))
async def process_inter_winner(callback: CallbackQuery):
    if not is_admin(callback.from_user.username): return
    _, i_id, opt_idx = callback.data.split("_")
    i_id, opt_idx = int(i_id), int(opt_idx)
    
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT description, options, reward FROM interactives WHERE id = ?", (i_id,)) as cursor:
            inter = await cursor.fetchone()
            
        if not inter: return await callback.answer("Ошибка, интерактив не найден.", show_alert=True)
        
        desc, options_str, reward = inter
        options = [o.strip() for o in options_str.split(',')]
        winner_choice = options[opt_idx]
        
        await db.execute("UPDATE interactives SET status = 'finished' WHERE id = ?", (i_id,))
        
        async with db.execute("SELECT user_id FROM inter_votes WHERE interactive_id = ? AND choice = ?", (i_id, winner_choice)) as cursor:
            winners = await cursor.fetchall()
            
        winners_count = 0
        for (u_id,) in winners:
            await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (reward, u_id))
            winners_count += 1
            try: await bot.send_message(u_id, f"🎉 **Интерактив завершен!**\nВопрос: {desc}\nВерный ответ: **{winner_choice}**\n\nВы угадали и получаете **{reward} коинов**!", parse_mode="Markdown")
            except: pass
            
        async with db.execute("SELECT user_id FROM inter_votes WHERE interactive_id = ? AND choice != ?", (i_id, winner_choice)) as cursor:
            losers = await cursor.fetchall()
            
        for (u_id,) in losers:
            try: await bot.send_message(u_id, f"❌ **Интерактив завершен**\nВопрос: {desc}\nВерный ответ: **{winner_choice}**\n\nУвы, ваш вариант не сыграл.", parse_mode="Markdown")
            except: pass
            
        await db.commit()
        
    await callback.message.edit_text(f"✅ Интерактив успешно завершен!\nПобедивший вариант: **{winner_choice}**\nКоличество угадавших: {winners_count} (выплачено {winners_count * reward} 💰)", parse_mode="Markdown")
    await callback.message.answer("Возврат в меню админа:", reply_markup=get_admin_kb())

# --- ДОБАВЛЕНИЕ ПРОМОКОДА ---
@router.message(F.text == "🎟 Добавить промокод")
async def admin_add_promo_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.username): return
    await state.set_state(AdminState.waiting_for_promocode_data)
    await message.answer("Введите данные промокода в формате:\n`КОД | НАГРАДА | КОЛИЧЕСТВО АКТИВАЦИЙ`\n\nПример: `FREE500 | 500 | 100`\n*(Даст 500 монет первым 100 людям)*", parse_mode="Markdown", reply_markup=get_admin_kb())

@router.message(AdminState.waiting_for_promocode_data)
async def admin_add_promo_process(message: Message, state: FSMContext):
    try:
        parts = message.text.split("|")
        code = parts[0].strip()
        reward = int(parts[1].strip())
        uses = int(parts[2].strip())
        
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("INSERT OR REPLACE INTO promocodes (code, reward, uses_left) VALUES (?, ?, ?)", (code, reward, uses))
            await db.commit()
            
        await state.clear()
        await message.answer(f"✅ Промокод **{code}** успешно добавлен!\nНаграда: {reward} 💰\nЛимит: {uses} чел.", parse_mode="Markdown", reply_markup=get_admin_kb())
    except Exception:
        await message.answer("❌ Ошибка формата. Попробуй еще раз.", reply_markup=get_admin_kb())

# --- РАСЧЕТ МАТЧА ---
@router.message(F.text == "✅ Рассчитать матч")
async def admin_calc_match_start(message: Message, state: FSMContext):
    if not is_admin(message.from_user.username): return
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT id, match_name FROM matches WHERE status = 'active'") as cursor:
            matches = await cursor.fetchall()
    if not matches: return await message.answer("Нет активных матчей для расчета.", reply_markup=get_admin_kb())
    text = "Отправьте ID матча:\n\n"
    for m_id, name in matches: text += f"ID: `{m_id}` | {name}\n"
    await state.set_state(AdminState.waiting_for_calc_match)
    await message.answer(text, parse_mode="Markdown", reply_markup=get_admin_kb())

@router.message(AdminState.waiting_for_calc_match)
async def process_calc_match_id(message: Message, state: FSMContext):
    if not message.text.isdigit(): return await message.answer("❌ ID должен быть числом.")
    match_id = int(message.text)
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT match_name FROM matches WHERE id = ? AND status = 'active'", (match_id,)) as cursor:
            match_data = await cursor.fetchone()
    if not match_data: return await message.answer("❌ Матч не найден или уже завершен.", reply_markup=get_admin_kb())
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Победила Команда 1 (П1)", callback_data=f"finish_{match_id}_П1")],
        [InlineKeyboardButton(text="Ничья (Х)", callback_data=f"finish_{match_id}_Х")],
        [InlineKeyboardButton(text="Победила Команда 2 (П2)", callback_data=f"finish_{match_id}_П2")]
    ])
    await state.clear()
    await message.answer(f"Матч: **{match_data[0]}**\nВыберите исход:", reply_markup=kb, parse_mode="Markdown")

@router.callback_query(F.data.startswith("finish_"))
async def process_finish_match_result(callback: CallbackQuery):
    if not is_admin(callback.from_user.username): return
    if not callback.message: return
    _, match_id, result = callback.data.split("_")
    match_id = int(match_id)
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE matches SET status = 'finished', result = ? WHERE id = ?", (result, match_id))
        
        async with db.execute("SELECT match_name FROM matches WHERE id = ?", (match_id,)) as cursor:
            match_row = await cursor.fetchone()
            if not match_row:
                await callback.answer("Матч не найден в базе данных.", show_alert=True)
                return
            match_name = match_row[0]
            
        async with db.execute("SELECT id, user_id, choice, amount, odds FROM bets WHERE match_id = ? AND status = 'pending'", (match_id,)) as cursor:
            bets = await cursor.fetchall()
            
        winners_count, total_paid = 0, 0
        for bet_id, user_id, choice, amount, odds in bets:
            if choice == result:
                win_amount = int(amount * odds)
                await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (win_amount, user_id))
                await db.execute("UPDATE bets SET status = 'won' WHERE id = ?", (bet_id,))
                winners_count += 1
                total_paid += win_amount
                try: await bot.send_message(user_id, f"🎉 Твоя ставка на **{match_name}** сыграла! Ты выиграл **{win_amount} коинов**!", parse_mode="Markdown")
                except: pass
            else:
                await db.execute("UPDATE bets SET status = 'lost' WHERE id = ?", (bet_id,))
                try: await bot.send_message(user_id, f"❌ Увы, ставка на **{match_name}** не зашла. Итог матча: {result}.", parse_mode="Markdown")
                except: pass
        await db.commit()
    await callback.message.edit_text(f"✅ Матч **{match_name}** рассчитан. Результат: {result}.\nПобедителей: {winners_count} (выплачено {total_paid} 💰)", parse_mode="Markdown")
    await callback.message.answer("Возврат в меню админа:", reply_markup=get_admin_kb())

# --- ПРОЧИЕ АДМИН-ФУНКЦИИ ---
@router.message(F.text == "💰 Выдать монеты")
async def admin_give_coins(message: Message, state: FSMContext):
    if not is_admin(message.from_user.username): return
    await state.set_state(AdminState.waiting_for_give_coins_target)
    await message.answer("Введите ID или Username (@username) игрока:", reply_markup=get_admin_kb())

@router.message(AdminState.waiting_for_give_coins_target)
async def process_give_coins_target(message: Message, state: FSMContext):
    target = message.text.replace("@", "").strip()
    async with aiosqlite.connect(DB_NAME) as db:
        cursor = await db.execute("SELECT user_id FROM users WHERE user_id = ? OR username = ?", (target if target.isdigit() else 0, target))
        user = await cursor.fetchone()
        if not user:
            await state.clear()
            return await message.answer("❌ Игрок не найден.", reply_markup=get_admin_kb())
        await state.update_data(target_id=user[0])
        await state.set_state(AdminState.waiting_for_give_coins_amount)
        await message.answer("Введите сумму коинов:")

@router.message(AdminState.waiting_for_give_coins_amount)
async def process_give_coins_amount(message: Message, state: FSMContext):
    try: amount = int(message.text)
    except: return await message.answer("❌ Введите число!", reply_markup=get_admin_kb())
    data = await state.get_data()
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, data['target_id']))
        await db.commit()
    await state.clear()
    await message.answer(f"✅ Баланс успешно изменен.", reply_markup=get_admin_kb())

@router.message(F.text == "➕ Добавить матч")
async def admin_add_match(message: Message, state: FSMContext):
    if not is_admin(message.from_user.username): return
    await state.set_state(AdminState.waiting_for_match_data)
    await message.answer("Формат:\n`Челси - Арсенал | 2.1 3.2 2.8`", parse_mode="Markdown", reply_markup=get_admin_kb())

@router.message(AdminState.waiting_for_match_data)
async def process_add_match(message: Message, state: FSMContext):
    try:
        parts = message.text.split("|")
        name = parts[0].strip()
        o1, ox, o2 = map(float, parts[1].strip().split())
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("INSERT INTO matches (match_name, odds_1, odds_x, odds_2) VALUES (?, ?, ?, ?)", (name, o1, ox, o2))
            await db.commit()
        await state.clear()
        await message.answer(f"✅ Матч **{name}** добавлен!", parse_mode="Markdown", reply_markup=get_admin_kb())
    except: await message.answer("❌ Ошибка формата.", reply_markup=get_admin_kb())

@router.message(F.text == "❌ Удалить матч")
async def admin_delete_match(message: Message, state: FSMContext):
    if not is_admin(message.from_user.username): return
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute("SELECT id, match_name FROM matches WHERE status = 'active'") as cursor:
            matches = await cursor.fetchall()
    if not matches: return await message.answer("Нет активных матчей.", reply_markup=get_admin_kb())
    text = "Введите ID матча для отмены:\n"
    for m_id, name in matches: text += f"ID: {m_id} | {name}\n"
    await state.set_state(AdminState.waiting_for_delete_match)
    await message.answer(text, reply_markup=get_admin_kb())

@router.message(AdminState.waiting_for_delete_match)
async def process_delete_match(message: Message, state: FSMContext):
    if not message.text.isdigit(): return await message.answer("Нужно число.", reply_markup=get_admin_kb())
    match_id = int(message.text)
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute("UPDATE matches SET status = 'cancelled' WHERE id = ?", (match_id,))
        await db.commit()
    await state.clear()
    await message.answer("✅ Матч отменен и убран из линии.", reply_markup=get_admin_kb())

@router.message(F.text == "➕ Добавить задание")
async def admin_add_task(message: Message, state: FSMContext):
    if not is_admin(message.from_user.username): return
    await state.set_state(AdminState.waiting_for_task_data)
    await message.answer("Формат:\n`Описание | Награда`", parse_mode="Markdown", reply_markup=get_admin_kb())

@router.message(AdminState.waiting_for_task_data)
async def process_add_task(message: Message, state: FSMContext):
    try:
        desc, rew = message.text.split("|")
        async with aiosqlite.connect(DB_NAME) as db:
            await db.execute("INSERT INTO tasks (description, reward) VALUES (?, ?)", (desc.strip(), int(rew.strip())))
            await db.commit()
        await state.clear()
        await message.answer("✅ Задание добавлено!", reply_markup=get_admin_kb())
    except: await message.answer("❌ Ошибка.", reply_markup=get_admin_kb())

# --- ЗАПУСК БОТА ---
async def main():
    logging.basicConfig(level=logging.INFO)
    await init_db()
    print("Бот запущен! Все баги пофикшены.")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
