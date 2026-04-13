import asyncio
import logging
import random
import re
from datetime import datetime, timedelta
from typing import Dict, Any

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Message, CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import (
    Column, Integer, BigInteger, String, DateTime, func,
    create_engine, ForeignKey
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session, relationship

# ================== НАСТРОЙКИ ==================
TOKEN = "7991920232:AAEKMDzj0s4L8U81pNK4EVpeEazn0UoJYv0"
START_BALANCE = 2500
BONUS_AMOUNT = 2500
BONUS_COOLDOWN_HOURS = 5
DB_PATH = "bot_full.db"

# ================== БАЗА ДАННЫХ ==================
Base = declarative_base()
engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)
SessionLocal = sessionmaker(bind=engine)

class User(Base):
    __tablename__ = "users"
    id = Column(BigInteger, primary_key=True)
    username = Column(String, nullable=True)
    full_name = Column(String, default="")
    balance = Column(Integer, default=START_BALANCE)
    total_wins = Column(Integer, default=0)
    total_losses = Column(Integer, default=0)
    total_bets = Column(Integer, default=0)
    last_bonus = Column(DateTime, nullable=True)
    last_polite_bonus = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=func.now())
    last_activity = Column(DateTime, default=func.now(), onupdate=func.now())
    partner_id = Column(BigInteger, ForeignKey("users.id"), nullable=True)
    partner = relationship("User", remote_side=[id], uselist=False, backref="partner_of")
    milk_amount = Column(Integer, default=0)
    milk_cooldown = Column(DateTime, nullable=True)
    milk_cd_minutes = Column(Integer, default=5)
    milk_mult_amount = Column(Integer, default=1)
    milk_mult_price = Column(Integer, default=1)
    streak_partner_id = Column(BigInteger, ForeignKey("users.id"), nullable=True)
    streak_start = Column(DateTime, nullable=True)
    streak_days = Column(Integer, default=0)
    streak_last_activity = Column(DateTime, nullable=True)
    nuneta_total = Column(Integer, default=0)
    nuneta_count = Column(Integer, default=0)
    nuneta_last = Column(DateTime, nullable=True)
    nunit_last = Column(DateTime, nullable=True)

class Bet(Base):
    __tablename__ = "bets"
    id = Column(Integer, primary_key=True)
    user_id = Column(BigInteger, ForeignKey("users.id"))
    game_type = Column(String, default="pole")
    bet_amount = Column(Integer)
    win_amount = Column(Integer, default=0)
    created_at = Column(DateTime, default=func.now())
    user = relationship("User", backref="bets")

class Pet(Base):
    __tablename__ = "pets"
    id = Column(Integer, primary_key=True)
    owner_id = Column(BigInteger, ForeignKey("users.id"), unique=True)
    name = Column(String, nullable=False)
    rarity = Column(String, default="Обычный")
    born_at = Column(DateTime, default=func.now())
    last_care = Column(DateTime, default=func.now())
    last_care_date = Column(DateTime, default=func.now())
    care_streak = Column(Integer, default=0)
    death_time = Column(DateTime, default=lambda: datetime.now() + timedelta(hours=48))

class RelationshipStats(Base):
    __tablename__ = "relationship_stats"
    id = Column(Integer, primary_key=True)
    user_id = Column(BigInteger, ForeignKey("users.id"))
    partner_id = Column(BigInteger, ForeignKey("users.id"))
    together_since = Column(DateTime, default=func.now())
    slaps = Column(Integer, default=0)
    kisses = Column(Integer, default=0)
    hugs = Column(Integer, default=0)
    blowjobs = Column(Integer, default=0)
    tea_invites = Column(Integer, default=0)
    flowers = Column(Integer, default=0)
    handjobs = Column(Integer, default=0)
    smooches = Column(Integer, default=0)
    cafe_visits = Column(Integer, default=0)
    traditions = Column(Integer, default=0)
    movies = Column(Integer, default=0)
    last_interaction = Column(DateTime, default=func.now())

Base.metadata.create_all(bind=engine)

# ================== ПЛАНИРОВЩИК ==================
scheduler = AsyncIOScheduler()

# ================== ХРАНИЛИЩЕ И БОТ ==================
storage = MemoryStorage()
bot = Bot(token=TOKEN, parse_mode="HTML")
dp = Dispatcher(storage=storage)

field_games: Dict[int, Dict[str, Any]] = {}

# ================== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ==================
def get_user(session: Session, user_id: int) -> User:
    user = session.query(User).get(user_id)
    if not user:
        user = User(id=user_id)
        session.add(user)
        session.commit()
        session.refresh(user)
    return user

def format_timedelta(td: timedelta) -> str:
    total = int(td.total_seconds())
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h} ч {m} мин"
    elif m > 0:
        return f"{m} мин {s} сек"
    return f"{s} сек"

def progress_bar(pct: float, length: int = 20) -> str:
    filled = int(round(pct / 100 * length))
    return "[" + "█" * filled + "░" * (length - filled) + f"] {pct:.0f}%"

# ================== MIDDLEWARE ==================
@dp.message.middleware()
async def ignore_old(message: Message, handler):
    if message.date < datetime.now() - timedelta(seconds=10):
        return
    return await handler(message)

# ================== КЛАВИАТУРЫ ==================
def main_menu_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="🎲 Поле", callback_data="menu_pole")
    kb.button(text="👛 Кошелек", callback_data="menu_wallet")
    kb.button(text="🎁 Бонус", callback_data="menu_bonus")
    kb.button(text="📦 Профиль", callback_data="menu_profile")
    kb.button(text="🏆 Топ", callback_data="menu_top")
    kb.adjust(2, 2, 1)
    return kb.as_markup()

def wallet_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="🎁 Забрать бонус", callback_data="claim_bonus")
    return kb.as_markup()

def field_keyboard(game_state: dict):
    kb = InlineKeyboardBuilder()
    for i in range(30):
        cell = game_state.get("board", [])[i] if i < len(game_state.get("board", [])) else "📦"
        kb.button(text=cell, callback_data=f"field_{i}")
    if not game_state.get("started", False):
        kb.button(text="❌ Отменить игру", callback_data="field_cancel")
    else:
        kb.button(text="💎 Забрать выигрыш", callback_data="field_claim")
    kb.adjust(5, 5, 5, 5, 5, 5, 1)
    return kb.as_markup()

# ================== ОСНОВНЫЕ КОМАНДЫ ==================
@dp.message(Command("start"))
async def cmd_start(message: Message, session: Session):
    user = get_user(session, message.from_user.id)
    user.full_name = message.from_user.full_name
    user.username = message.from_user.username
    session.commit()
    text = (
        f"🌟 Добро пожаловать, {user.full_name}\n\n"
        f"🎲 Поле — ставка\n👛 Кошелек / К — баланс\n🎁 Бонус — +2500 (5ч)\n"
        f"📦 Профиль — статистика\n🏆 Топ — рейтинг\n💞 .отн — отношения\n"
        f"🐾 Родить пета — питомец\n🥛 Молоко — ферма\n🔥 Огонёк — стрик"
    )
    await message.answer(text, reply_markup=main_menu_kb())

@dp.message(F.text.lower().in_({"кошелек", "к"}))
async def wallet_cmd(message: Message, session: Session):
    user = get_user(session, message.from_user.id)
    text = f"👛 {user.full_name} ваш баланс 👛\n\n📦 Тонн: {user.balance}\n\n🔐 Бонус можно получить нажав на 👇"
    await message.answer(text, reply_markup=wallet_kb())

@dp.callback_query(F.data == "claim_bonus")
async def claim_bonus_cb(call: CallbackQuery, session: Session):
    user = get_user(session, call.from_user.id)
    now = datetime.now()
    if user.last_bonus and (now - user.last_bonus) < timedelta(hours=BONUS_COOLDOWN_HOURS):
        remain = timedelta(hours=BONUS_COOLDOWN_HOURS) - (now - user.last_bonus)
        await call.answer(f"Бонус через {format_timedelta(remain)}", show_alert=True)
        return
    user.balance += BONUS_AMOUNT
    user.last_bonus = now
    session.commit()
    await call.message.edit_text(
        f"🎁 {user.full_name} забрал бонус\n\n🔐 +{BONUS_AMOUNT} тонн\n📦 Баланс: {user.balance}",
        reply_markup=None
    )

@dp.message(Command("profile"))
@dp.message(F.text.lower() == "профиль")
async def profile_cmd(message: Message, session: Session):
    user = get_user(session, message.from_user.id)
    text = (
        f"📦 {user.full_name}\n\n"
        f"🏆 Побед: {user.total_wins}\n💔 Поражений: {user.total_losses}\n"
        f"🎲 Всего игр: {user.total_bets}\n💰 Баланс: {user.balance} TONN"
    )
    await message.answer(text)

@dp.message(Command("top"))
@dp.message(F.text.lower().in_({"топ", "т"}))
async def top_cmd(message: Message, session: Session):
    top_users = session.query(User).order_by(User.balance.desc()).limit(10).all()
    lines = [f"{i+1}. {u.full_name} — {u.balance} TONN" for i, u in enumerate(top_users)]
    await message.answer("🏆 Топ игроков\n\n" + "\n".join(lines))

@dp.message(F.reply_to_message, F.text.regexp(r"(?i)^т\s+(\d+)$"))
async def transfer_tonn(message: Message, session: Session):
    amount = int(re.search(r"^т\s+(\d+)$", message.text, re.I).group(1))
    actor = message.from_user
    target = message.reply_to_message.from_user
    if actor.id == target.id:
        await message.reply("🤡👈 сам себе?")
        return
    actor_db = get_user(session, actor.id)
    target_db = get_user(session, target.id)
    if amount <= 0:
        await message.reply("🤡👈 переводи больше!")
        return
    if actor_db.balance < amount:
        await message.reply(f"💀 {actor_db.full_name} нет столько ☠️")
        return
    actor_db.balance -= amount
    target_db.balance += amount
    session.commit()
    await message.reply(
        f"💎 {actor_db.full_name} 👈перевел👉 {target_db.full_name}\n"
        f"📦 Баланс {actor_db.full_name}: {actor_db.balance}\n"
        f"📦 Баланс {target_db.full_name}: {target_db.balance}"
    )

# ================== ИГРА "ПОЛЕ" ==================
class FieldGame(StatesGroup):
    playing = State()

def generate_board(bombs: int = 10):
    board = ["📦"] * 30
    for i in random.sample(range(30), bombs):
        board[i] = "🤡"
    return board

@dp.message(F.text.regexp(r"(?i)^поле\s+(\d+)$"))
async def field_start(message: Message, session: Session, state: FSMContext):
    bet = int(re.search(r"^поле\s+(\d+)$", message.text, re.I).group(1))
    user = get_user(session, message.from_user.id)
    if bet <= 0:
        await message.reply("🤡👈 ставь больше!")
        return
    if bet > user.balance:
        await message.reply(f"💀 {user.full_name} больше балика ☠️")
        return
    user.balance -= bet
    session.commit()
    board = generate_board()
    game = {
        "bet": bet, "board": board.copy(), "opened": [], "started": False,
        "finished": False, "user_id": user.id, "mult": 1.0, "gems": 0
    }
    field_games[user.id] = game
    await message.answer(
        f"🌾 {user.full_name} начал Поле\nСтавка: {bet} тонн",
        reply_markup=field_keyboard(game)
    )
    await state.set_state(FieldGame.playing)

@dp.callback_query(F.data.startswith("field_"))
async def field_cb(call: CallbackQuery, session: Session, state: FSMContext):
    user = get_user(session, call.from_user.id)
    game = field_games.get(user.id)
    if not game:
        return await call.answer("Игра не найдена")
    if game["finished"]:
        return await call.answer("Игра завершена")
    data = call.data
    if data == "field_cancel":
        user.balance += game["bet"]
        session.commit()
        del field_games[user.id]
        await call.message.edit_text("❌ Отменено", reply_markup=None)
        await state.clear()
        return
    if data == "field_claim":
        if not game["started"]:
            return await call.answer("Сделайте ход")
        win = int(game["bet"] * game["mult"])
        user.balance += win
        user.total_wins += 1
        user.total_bets += 1
        session.add(Bet(user_id=user.id, game_type="pole", bet_amount=game["bet"], win_amount=win))
        session.commit()
        text = f"🌾 {user.full_name} завершил\n💎 Алмазов: {game['gems']}\n🔥 Выигрыш: {win}\n📦 Баланс: {user.balance}"
        await call.message.edit_text(text, reply_markup=None)
        del field_games[user.id]
        await state.clear()
        return
    idx = int(data.split("_")[1])
    if idx in game["opened"]:
        return await call.answer("Сюда уже нажимали")
    board = game["board"]
    if board[idx] == "🤡":
        game["finished"] = True
        user.total_losses += 1
        user.total_bets += 1
        session.add(Bet(user_id=user.id, game_type="pole", bet_amount=game["bet"], win_amount=0))
        session.commit()
        for i, c in enumerate(board):
            if c == "🤡":
                board[i] = "🤡"
            elif c == "📦":
                board[i] = "💎"
        await call.message.edit_text(
            f"🌾 {user.full_name} попал на бомбу\n😢 Проигрыш: {game['bet']}\n📦 Баланс: {user.balance}",
            reply_markup=field_keyboard(game)
        )
        del field_games[user.id]
        await state.clear()
        return
    game["started"] = True
    game["opened"].append(idx)
    game["gems"] += 1
    game["mult"] += 0.5
    board[idx] = "💎"
    try:
        await call.message.edit_reply_markup(reply_markup=field_keyboard(game))
    except:
        pass
    await call.answer(f"Алмаз! x{game['mult']:.1f}")

# ================== ПИТОМЕЦ ==================
PET_NAMES = ["Бобик", "Чиберк", "Декстер", "Морган", "Ширан", "Дилдабек", "Горган"]
RARITIES = ["Обычный", "Необычный", "Редкий", "Эпический", "Мифический", "Легендарный"]

@dp.message(F.text.lower() == "родить пета")
async def pet_born(message: Message, session: Session):
    user = get_user(session, message.from_user.id)
    if session.query(Pet).filter_by(owner_id=user.id).first():
        return await message.reply("🤡👈 Уже есть питомец!")
    name = random.choice(PET_NAMES)
    rarity = random.choices(RARITIES, weights=[50,25,15,6,3,1])[0]
    pet = Pet(owner_id=user.id, name=name, rarity=rarity)
    session.add(pet)
    session.commit()
    await message.reply(
        f"💀 Вы родили {name} ({rarity})!\n"
        f"Команды: Покормить, Погулять, Поиграть, Поспать, Погладить"
    )

async def care_pet(message: Message, session: Session, action: str):
    user = get_user(session, message.from_user.id)
    pet = session.query(Pet).filter_by(owner_id=user.id).first()
    if not pet:
        return await message.reply("Нет питомца. Напиши «Родить пета»")
    now = datetime.now()
    if pet.last_care and (now - pet.last_care) < timedelta(hours=1):
        return await message.reply(f"⏳ Подожди {format_timedelta(timedelta(hours=1) - (now - pet.last_care))}")
    if pet.last_care_date.date() != now.date():
        pet.care_streak += 1
        pet.last_care_date = now
    else:
        pet.care_streak = 1
    if pet.care_streak >= 7:
        idx = RARITIES.index(pet.rarity)
        if idx < len(RARITIES) - 1:
            pet.rarity = RARITIES[idx+1]
        pet.death_time = now + timedelta(hours=72)
        pet.care_streak = 0
        await message.reply(f"🌟 Питомец вырос до {pet.rarity}! Время до смерти увеличено!")
    pet.last_care = now
    pet.death_time = now + timedelta(hours=48)
    session.commit()
    actions = {"покормить": "👩‍🍼 покормили", "погулять": "🦮 погуляли", "поиграть": "🎾 поиграли", "поспать": "😴 поспали", "погладить": "✋ погладили"}
    await message.reply(f"{actions[action]}. Время продлено!")

for cmd in ["покормить питомца", "погулять с питомцем", "поиграть с питомцем", "поспать с питомцем", "погладить питомца"]:
    @dp.message(F.text.lower() == cmd)
    async def pet_care_wrapper(message: Message, session: Session):
        await care_pet(message, session, message.text.lower().split()[0])

# ================== МОЛОКО ==================
@dp.message(F.text.lower() == "молоко")
async def milk_get(message: Message, session: Session):
    user = get_user(session, message.from_user.id)
    now = datetime.now()
    cd = timedelta(minutes=user.milk_cd_minutes)
    if user.milk_cooldown and (now - user.milk_cooldown) < cd:
        return await message.reply(f"🌬️ Жди {format_timedelta(cd - (now - user.milk_cooldown))}")
    amount = random.randint(10, 50) * user.milk_mult_amount
    user.milk_amount += amount
    user.milk_cooldown = now
    session.commit()
    await message.reply(f"🥛 +{amount} молока. Всего: {user.milk_amount}")

@dp.message(F.text.lower().startswith("продать"))
async def milk_sell(message: Message, session: Session):
    user = get_user(session, message.from_user.id)
    parts = message.text.split()
    if len(parts) < 2:
        return await message.reply("Укажи количество или «все»")
    qty = user.milk_amount if parts[1].lower() == "все" else (int(parts[1]) if parts[1].isdigit() else 0)
    if qty <= 0 or qty > user.milk_amount:
        return await message.reply("Неверное количество")
    price = qty * user.milk_mult_price
    user.milk_amount -= qty
    user.balance += price
    session.commit()
    await message.reply(f"🥛 Продано {qty} молока за {price} TONN")

@dp.message(F.text.lower() == "милк шоп")
async def milk_shop(message: Message, session: Session):
    user = get_user(session, message.from_user.id)
    kb = InlineKeyboardBuilder()
    kb.button(text="⏳ Кулдаун -1 мин", callback_data="milk_cd")
    kb.button(text="🥛 X2 добыча", callback_data="milk_x2")
    kb.button(text="💰 X2 цена", callback_data="milk_price")
    await message.answer(f"🥛 Магазин. Молока: {user.milk_amount}", reply_markup=kb.as_markup())

@dp.callback_query(F.data.startswith("milk_"))
async def milk_shop_cb(call: CallbackQuery, session: Session):
    user = get_user(session, call.from_user.id)
    data = call.data
    if data == "milk_cd" and user.milk_cd_minutes > 1:
        cost = 500
        if user.milk_amount >= cost:
            user.milk_amount -= cost
            user.milk_cd_minutes -= 1
            session.commit()
            await call.answer("Кулдаун уменьшен!")
    elif data == "milk_x2":
        cost = 1000
        if user.milk_amount >= cost:
            user.milk_amount -= cost
            user.milk_mult_amount *= 2
            session.commit()
            await call.answer("Добыча x2!")
    elif data == "milk_price":
        cost = 1500
        if user.milk_amount >= cost:
            user.milk_amount -= cost
            user.milk_mult_price *= 2
            session.commit()
            await call.answer("Цена x2!")
    await call.message.edit_reply_markup(reply_markup=None)

# ================== ОГОНЁК ==================
@dp.message(F.reply_to_message, F.text.lower() == "серийчик")
async def streak_invite(message: Message, session: Session):
    a = get_user(session, message.from_user.id)
    t = get_user(session, message.reply_to_message.from_user.id)
    if a.id == t.id or a.streak_partner_id or t.streak_partner_id:
        return await message.reply("🤡 Нельзя")
    now = datetime.now()
    a.streak_partner_id = t.id
    t.streak_partner_id = a.id
    a.streak_start = t.streak_start = now
    a.streak_days = t.streak_days = 1
    a.streak_last_activity = t.streak_last_activity = now
    session.commit()
    await message.reply(f"😯 {t.full_name}, {a.full_name} пригласил развивать огонёк!")

@dp.message(F.text.lower() == "огонек")
async def streak_status(message: Message, session: Session):
    u = get_user(session, message.from_user.id)
    if not u.streak_partner_id:
        return await message.reply("💔 Нет огонька")
    p = session.query(User).get(u.streak_partner_id)
    now = datetime.now()
    left = timedelta(hours=24) - (now - (u.streak_last_activity or u.streak_start))
    if left.total_seconds() <= 0:
        u.streak_partner_id = p.streak_partner_id = None
        session.commit()
        return await message.reply(f"💔 Огонёк с {p.full_name} потух")
    pct = (left.total_seconds() / 86400) * 100
    await message.reply(
        f"🔥 {u.full_name} + {p.full_name}\n📈 {u.streak_days} дн.\n⏳ {format_timedelta(left)}\n{progress_bar(pct)}"
    )

# ================== ОП ОП НУНЕТА ==================
@dp.message(F.text.lower() == "оп оп нунета")
async def op_op_nuneta(message: Message, session: Session):
    u = get_user(session, message.from_user.id)
    now = datetime.now()
    if u.nuneta_last and (now - u.nuneta_last) < timedelta(minutes=5):
        return await message.reply(f"⏳ Жди {format_timedelta(timedelta(minutes=5) - (now - u.nuneta_last))}")
    add = random.randint(10, 100)
    u.nuneta_total += add
    u.nuneta_count += 1
    u.nuneta_last = now
    session.commit()
    await message.reply(f"🤰 Залито: {add}\n📊 Всего: {u.nuneta_total}\n🔄 Раз: {u.nuneta_count}")

# ================== НУНИТ ==================
NUNIT_ITEMS = [
    ("🟢 Нунет", "Обычный"), ("🔵 Минетный нунет", "Необычный"),
    ("🟣 Глотальный нунет", "Редкий"), ("🟣 😷 Фимоз нунет", "Редкий"),
    ("🟡 Оп оп нунет", "Эпический"), ("🔴 Гок гок нунет", "Мифический"),
    ("🟠 Картелина нунетина", "Легендарный")
]
NUNIT_WEIGHTS = [50, 25, 10, 5, 5, 3, 2]

@dp.message(F.text.lower() == "нунит")
async def nunit_search(message: Message, session: Session):
    u = get_user(session, message.from_user.id)
    now = datetime.now()
    if u.nunit_last and (now - u.nunit_last) < timedelta(minutes=5):
        return await message.reply(f"⏳ Жди {format_timedelta(timedelta(minutes=5) - (now - u.nunit_last))}")
    item, rarity = random.choices(NUNIT_ITEMS, weights=NUNIT_WEIGHTS)[0]
    u.nunit_last = now
    session.commit()
    await message.reply(f"🔎 {u.full_name} нашёл!\n{item}\n✨ {rarity}")

# ================== ОТНОШЕНИЯ .отн ==================
@dp.message(F.text.startswith(".отн"))
async def relation_handler(message: Message, session: Session):
    parts = message.text.split()
    u = get_user(session, message.from_user.id)
    if len(parts) == 1:
        if not u.partner_id:
            return await message.reply(f"💔 {u.full_name} нет пары")
        p = session.query(User).get(u.partner_id)
        s = session.query(RelationshipStats).filter_by(user_id=u.id, partner_id=p.id).first()
        if not s:
            s = RelationshipStats(user_id=u.id, partner_id=p.id)
            session.add(s); session.commit()
        await message.reply(
            f"♥ {u.full_name} + {p.full_name}\n⏳ {(datetime.now() - s.together_since).days} дн.\n"
            f"👏 {s.slaps} 👩‍❤️‍💋‍👨 {s.kisses} 🫂 {s.hugs} 💦 {s.blowjobs} ☕ {s.tea_invites}"
        )
    elif parts[1] == "чмок" and u.partner_id:
        p = session.query(User).get(u.partner_id)
        await message.reply(f"♥ {u.full_name} чмокнулся с {p.full_name}")
    elif parts[1] == "поцеловать" and u.partner_id:
        p = session.query(User).get(u.partner_id)
        await message.reply(f"👩‍❤️‍💋‍👨 {u.full_name} поцеловал {p.full_name}")
    elif parts[1] == "обнять" and u.partner_id:
        p = session.query(User).get(u.partner_id)
        await message.reply(f"🫂 {u.full_name} обнял {p.full_name}")

# ================== РП КОМАНДЫ ==================
RP_TEXT = {
    "я гей": "💩 я знал!!", "пиу": "Кимпинтяу", "срать": "Насрать", "спать": "Насрать",
    "пока": "Звезда", "чай": lambda u: f"☕ {u.full_name} выпил чайка", "да": "Пизда",
    "пр": "Пр", "67": "Сикс с дидом", "1488": "Аааа пасхалко 🥵\nВключайте винтиляторы 🌬️",
    "бот": "На месте и готов к работе ❗",
    "добре": lambda: f"Здравствуйте {random.choice(['Влад А4','Серега','Пидорас','Глент','Кобяков','Кобяков на пх','Беременный глент','Сеога'])} 👋",
    "совет": lambda: random.choice(["Сфоткай маму в душе", "Выпрыгни из окна", "Испеки торт", "Сделай чай 🧊", "Включи газ", "Портал в роблокс", "Нет совета хз"])
}
@dp.message(F.text.lower().in_(RP_TEXT.keys()))
async def rp_text_handler(message: Message, session: Session):
    k = message.text.lower()
    v = RP_TEXT[k]
    u = get_user(session, message.from_user.id)
    txt = v(u) if k == "чай" else (v() if callable(v) else v)
    await message.reply(txt)

@dp.message(F.text.lower().contains("снесу"))
async def rp_snesu(message: Message):
    await message.reply("Тот кто сносит воздухан 🌬️🤡")

@dp.message(F.reply_to_message, F.text.lower().in_({
    "поцеловать", "обнять", "дроч", "выебать", "испугать", "изнасиловать",
    "пригласить на чай", "шлёпнуть", "минет", "поддержать", "айди"
}))
async def rp_reply_handler(message: Message, session: Session):
    cmd = message.text.lower()
    a = message.from_user
    t = message.reply_to_message.from_user
    if a.id == t.id:
        return await message.reply("🤡👈 сам себе?")
    au = get_user(session, a.id)
    tu = get_user(session, t.id)
    responses = {
        "поцеловать": f"😘 {au.full_name} поцеловал {tu.full_name}",
        "обнять": f"🫂 {au.full_name} обнял {tu.full_name}",
        "дроч": f"💦 {au.full_name} подрочил на {tu.full_name}",
        "выебать": f"🤰 {au.full_name} выеб@л {tu.full_name}",
        "испугать": f"😨 {au.full_name} испугал {tu.full_name}",
        "изнасиловать": f"👉👌 {au.full_name} изнасиловал {tu.full_name}",
        "пригласить на чай": f"☕ {au.full_name} пригласил {tu.full_name} на чай",
        "шлёпнуть": f"🫲 {au.full_name} шлёпнул {tu.full_name}",
        "минет": f"💦 {au.full_name} сделал минет {tu.full_name}",
        "поддержать": random.choice([f"{tu.full_name} 👈 не сдавайся!", f"{tu.full_name} 👈 ты сможешь!"]),
        "айди": f"👥 Айди {tu.full_name}: {t.id}"
    }
    await message.reply(responses[cmd])

# ================== АВТОРАССЫЛКИ ==================
async def ads():
    logging.info("ADS: тут реклама чата/прокси/менеджера")

# ================== ЗАПУСК ==================
async def main():
    logging.basicConfig(level=logging.INFO)
    scheduler.add_job(ads, "interval", hours=5)
    scheduler.start()
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())