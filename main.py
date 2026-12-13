import os
import time
import logging
import html
from contextlib import closing
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, Request, HTTPException
from aiogram import Bot, Dispatcher, Router, F
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, Update

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("economy-life")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBHOOK_BASE_URL = os.getenv("WEBHOOK_BASE_URL", "").strip().rstrip("/")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

START_BALANCE = 5000
DAILY_COOLDOWN = 24 * 60 * 60

JOB_TIERS = {
    "starter": {"title": "🟢 Начальный уровень", "cooldown": 3 * 60, "jobs": {
        "courier": {"title": "📦 Курьер", "reward": 250, "xp": 5, "required_xp": 0},
        "cleaner": {"title": "🧹 Уборщик", "reward": 280, "xp": 10, "required_xp": 100},
        "loader": {"title": "🏗️ Грузчик", "reward": 350, "xp": 15, "required_xp": 250},
        "seller": {"title": "🛒 Продавец", "reward": 400, "xp": 20, "required_xp": 450},
    }},
    "middle": {"title": "🔵 Средний уровень", "cooldown": 5 * 60, "jobs": {
        "driver": {"title": "🚕 Водитель", "reward": 600, "xp": 25, "required_xp": 700},
        "mechanic": {"title": "🔧 Механик", "reward": 700, "xp": 30, "required_xp": 1100},
        "chef": {"title": "👨‍🍳 Повар", "reward": 800, "xp": 35, "required_xp": 1600},
        "programmer": {"title": "💻 Программист", "reward": 1000, "xp": 40, "required_xp": 2200},
    }},
    "premium": {"title": "🟣 Премиум", "cooldown": 15 * 60, "jobs": {
        "banker": {"title": "🏦 Банкир", "reward": 1500, "xp": 50, "required_xp": 3000},
        "judge": {"title": "⚖️ Судья", "reward": 1800, "xp": 55, "required_xp": 4000},
        "director": {"title": "🏢 Директор компании", "reward": 2000, "xp": 60, "required_xp": 5200},
        "minister": {"title": "💼 Министр", "reward": 2500, "xp": 65, "required_xp": 6600},
    }},
    "elite": {"title": "👑 Элитный уровень", "cooldown": 30 * 60, "jobs": {
        "president": {"title": "🏛️ Президент", "reward": 5000, "xp": 80, "required_xp": 8400},
        "emperor": {"title": "👑 Император", "reward": 8000, "xp": 90, "required_xp": 10800},
        "world_leader": {"title": "🌍 Глава мира", "reward": 15000, "xp": 100, "required_xp": 14000},
    }},
}
TIER_LAST_WORK_COLUMNS = {"starter": "last_work_starter", "middle": "last_work_middle", "premium": "last_work_premium", "elite": "last_work_elite"}

ACHIEVEMENTS = [
    # Работа — 7
    {"id":"first_shift","category":"💼 Работа","title":"Первый шаг","description":"Отработать 1 смену","metric":"work_shifts","target":1,"cash":250,"xp":10},
    {"id":"shifts_10","category":"💼 Работа","title":"Вошёл в ритм","description":"Отработать 10 смен","metric":"work_shifts","target":10,"cash":750,"xp":25},
    {"id":"shifts_50","category":"💼 Работа","title":"Опытный работник","description":"Отработать 50 смен","metric":"work_shifts","target":50,"cash":2500,"xp":75},
    {"id":"shifts_100","category":"💼 Работа","title":"Мастер своего дела","description":"Отработать 100 смен","metric":"work_shifts","target":100,"cash":5000,"xp":150},
    {"id":"work_10k","category":"💼 Работа","title":"Первая зарплатная цель","description":"Заработать на работе $10 000","metric":"work_earnings","target":10000,"cash":1000,"xp":30},
    {"id":"work_100k","category":"💼 Работа","title":"Профессионал","description":"Заработать на работе $100 000","metric":"work_earnings","target":100000,"cash":5000,"xp":100},
    {"id":"work_500k","category":"💼 Работа","title":"Карьерная легенда","description":"Заработать на работе $500 000","metric":"work_earnings","target":500000,"cash":15000,"xp":250},
    # Опыт — 4
    {"id":"xp_100","category":"⭐ Развитие","title":"Новичок","description":"Набрать 100 XP","metric":"xp","target":100,"cash":500,"xp":10},
    {"id":"xp_1000","category":"⭐ Развитие","title":"На верном пути","description":"Набрать 1 000 XP","metric":"xp","target":1000,"cash":1500,"xp":35},
    {"id":"xp_5000","category":"⭐ Развитие","title":"Ветеран","description":"Набрать 5 000 XP","metric":"xp","target":5000,"cash":5000,"xp":100},
    {"id":"xp_14000","category":"⭐ Развитие","title":"Вершина карьеры","description":"Набрать 14 000 XP","metric":"xp","target":14000,"cash":20000,"xp":300},
    # Финансы — 8
    {"id":"capital_10k","category":"💰 Финансы","title":"Первый капитал","description":"Иметь $10 000 общего капитала","metric":"capital","target":10000,"cash":500,"xp":10},
    {"id":"capital_50k","category":"💰 Финансы","title":"Крепкий фундамент","description":"Иметь $50 000 общего капитала","metric":"capital","target":50000,"cash":1500,"xp":30},
    {"id":"capital_100k","category":"💰 Финансы","title":"Состоятельный игрок","description":"Иметь $100 000 общего капитала","metric":"capital","target":100000,"cash":4000,"xp":75},
    {"id":"capital_500k","category":"💰 Финансы","title":"Большой капитал","description":"Иметь $500 000 общего капитала","metric":"capital","target":500000,"cash":12000,"xp":175},
    {"id":"capital_1m","category":"💰 Финансы","title":"Миллионер","description":"Иметь $1 000 000 общего капитала","metric":"capital","target":1000000,"cash":30000,"xp":350},
    {"id":"deposit_5k","category":"💰 Финансы","title":"Первый вклад","description":"Внести в банк суммарно $5 000","metric":"bank_deposited","target":5000,"cash":750,"xp":20},
    {"id":"deposit_50k","category":"💰 Финансы","title":"Надёжный вкладчик","description":"Внести в банк суммарно $50 000","metric":"bank_deposited","target":50000,"cash":3000,"xp":60},
    {"id":"deposit_250k","category":"💰 Финансы","title":"Банковский стратег","description":"Внести в банк суммарно $250 000","metric":"bank_deposited","target":250000,"cash":10000,"xp":150},
    # Ежедневные награды — 3
    {"id":"daily_1","category":"🎁 Активность","title":"Первый бонус","description":"Получить 1 ежедневную награду","metric":"daily_claims","target":1,"cash":250,"xp":10},
    {"id":"daily_7","category":"🎁 Активность","title":"Постоянство","description":"Получить 7 ежедневных наград","metric":"daily_claims","target":7,"cash":1500,"xp":35},
    {"id":"daily_30","category":"🎁 Активность","title":"Всегда на связи","description":"Получить 30 ежедневных наград","metric":"daily_claims","target":30,"cash":5000,"xp":100},
    # Бизнес — 2
    {"id":"kiosk_owner","category":"🏢 Бизнес","title":"Первое дело","description":"Купить свой первый киоск","metric":"kiosk_owned","target":1,"cash":1000,"xp":25},
    {"id":"business_10k","category":"🏢 Бизнес","title":"Доходное предприятие","description":"Получить $10 000 дохода от бизнеса","metric":"business_income","target":10000,"cash":5000,"xp":100},
]

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is missing. Add it in Render Environment Variables.")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is missing. Add your Neon PostgreSQL connection string in Render.")

# psycopg accepts postgresql:// URLs. Normalize the common postgres:// prefix.
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]

bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
class NameSetup(StatesGroup):
    waiting_for_name = State()


dp = Dispatcher(storage=MemoryStorage())
router = Router()
dp.include_router(router)
app = FastAPI(title="Economy Life Telegram Bot")


def connect():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row, connect_timeout=15)


def init_db():
    with connect() as con:
        con.execute("""
        CREATE TABLE IF NOT EXISTS players (
            user_id BIGINT PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            cash BIGINT NOT NULL DEFAULT 5000,
            bank BIGINT NOT NULL DEFAULT 0,
            xp BIGINT NOT NULL DEFAULT 0,
            level INTEGER NOT NULL DEFAULT 1,
            last_work BIGINT NOT NULL DEFAULT 0,
            last_daily BIGINT NOT NULL DEFAULT 0,
            created_at BIGINT NOT NULL
        )""")
        # Safe schema migration: adds a nullable game name to existing player records.
        con.execute("ALTER TABLE players ADD COLUMN IF NOT EXISTS game_name TEXT")
        # Separate cooldown clocks by career tier; preserve all existing player data.
        for column in TIER_LAST_WORK_COLUMNS.values():
            con.execute(f"ALTER TABLE players ADD COLUMN IF NOT EXISTS {column} BIGINT NOT NULL DEFAULT 0")
        con.execute("ALTER TABLE players ADD COLUMN IF NOT EXISTS work_shifts BIGINT NOT NULL DEFAULT 0")
        con.execute("ALTER TABLE players ADD COLUMN IF NOT EXISTS work_earnings BIGINT NOT NULL DEFAULT 0")
        con.execute("ALTER TABLE players ADD COLUMN IF NOT EXISTS current_job TEXT")
        con.execute("""
        CREATE TABLE IF NOT EXISTS player_stats (
            user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            stat_key TEXT NOT NULL,
            stat_value BIGINT NOT NULL DEFAULT 0,
            PRIMARY KEY (user_id, stat_key)
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS player_achievements (
            user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            achievement_id TEXT NOT NULL,
            unlocked_at BIGINT NOT NULL,
            PRIMARY KEY (user_id, achievement_id)
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS businesses (
            user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            business_id TEXT NOT NULL,
            bought_at BIGINT NOT NULL,
            last_collect BIGINT NOT NULL,
            PRIMARY KEY (user_id, business_id)
        )""")


def get_player(user):
    with connect() as con:
        row = con.execute("SELECT * FROM players WHERE user_id=%s", (user.id,)).fetchone()
        if row is None:
            now = int(time.time())
            con.execute(
                """INSERT INTO players(user_id, username, first_name, created_at)
                   VALUES(%s, %s, %s, %s) ON CONFLICT (user_id) DO NOTHING""",
                (user.id, user.username or "", user.first_name or "Игрок", now)
            )
            row = con.execute("SELECT * FROM players WHERE user_id=%s", (user.id,)).fetchone()
        return dict(row)


def update_player(user_id, **fields):
    if not fields:
        return
    allowed = {"cash", "bank", "xp", "level", "last_work", "last_daily", "username", "first_name", "game_name", "last_work_starter", "last_work_middle", "last_work_premium", "last_work_elite",
               "work_shifts", "work_earnings", "current_job"}
    if not set(fields).issubset(allowed):
        raise ValueError("Invalid player field")
    keys = list(fields)
    sql = ", ".join(f"{key}=%s" for key in keys)
    values = [fields[k] for k in keys] + [user_id]
    with connect() as con:
        con.execute(f"UPDATE players SET {sql} WHERE user_id=%s", values)



def add_stat(user_id, stat_key, amount=1):
    with connect() as con:
        con.execute(
            """INSERT INTO player_stats(user_id, stat_key, stat_value) VALUES(%s,%s,%s)
               ON CONFLICT(user_id, stat_key) DO UPDATE
               SET stat_value=player_stats.stat_value + EXCLUDED.stat_value""",
            (user_id, stat_key, amount)
        )


def achievement_metrics(user_id, player=None):
    p = player or get_player(type("UserRef", (), {"id": user_id})())
    with connect() as con:
        rows = con.execute("SELECT stat_key, stat_value FROM player_stats WHERE user_id=%s", (user_id,)).fetchall()
        kiosk = con.execute("SELECT 1 FROM businesses WHERE user_id=%s AND business_id='kiosk'", (user_id,)).fetchone()
    stats = {row["stat_key"]: row["stat_value"] for row in rows}
    return {
        "work_shifts": p.get("work_shifts", 0),
        "work_earnings": p.get("work_earnings", 0),
        "xp": p.get("xp", 0),
        "capital": p.get("cash", 0) + p.get("bank", 0),
        "bank_deposited": stats.get("bank_deposited", 0),
        "daily_claims": stats.get("daily_claims", 0),
        "kiosk_owned": 1 if kiosk else 0,
        "business_income": stats.get("business_income", 0),
    }


def check_achievements(user_id):
    p = get_player(type("UserRef", (), {"id": user_id})())
    metrics = achievement_metrics(user_id, p)
    unlocked = []
    total_cash = total_xp = 0
    now = int(time.time())
    with connect() as con:
        for item in ACHIEVEMENTS:
            if metrics.get(item["metric"], 0) < item["target"]:
                continue
            inserted = con.execute(
                """INSERT INTO player_achievements(user_id, achievement_id, unlocked_at)
                   VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING achievement_id""",
                (user_id, item["id"], now)
            ).fetchone()
            if inserted:
                unlocked.append(item)
                total_cash += item["cash"]
                total_xp += item["xp"]
        if total_cash or total_xp:
            new_cash = p["cash"] + total_cash
            new_xp = p["xp"] + total_xp
            con.execute(
                "UPDATE players SET cash=%s, xp=%s, level=%s WHERE user_id=%s",
                (new_cash, new_xp, max(1, new_xp // 250 + 1), user_id)
            )
    return unlocked


def achievement_notice(unlocked):
    if not unlocked:
        return ""
    lines = ["\n\n🏆 <b>Новое достижение!</b>"]
    for item in unlocked:
        lines.append(f"\n🎖️ <b>{item['title']}</b> — награда ${item['cash']:,} и {item['xp']} XP")
    return "".join(lines)


def achievement_categories():
    return list(dict.fromkeys(item["category"] for item in ACHIEVEMENTS))


def achievements_text(user_id, category_index=0):
    p = get_player(type("UserRef", (), {"id": user_id})())
    metrics = achievement_metrics(user_id, p)
    with connect() as con:
        rows = con.execute("SELECT achievement_id FROM player_achievements WHERE user_id=%s", (user_id,)).fetchall()
    claimed = {row["achievement_id"] for row in rows}
    categories = achievement_categories()
    category_index = max(0, min(category_index, len(categories) - 1))
    category = categories[category_index]
    completed = sum(1 for item in ACHIEVEMENTS if item["id"] in claimed)
    category_items = [item for item in ACHIEVEMENTS if item["category"] == category]
    category_done = sum(1 for item in category_items if item["id"] in claimed)
    lines = [
        "🏆 <b>ДОСТИЖЕНИЯ ECONOMY LIFE</b>",
        f"Всего открыто: <b>{completed}/{len(ACHIEVEMENTS)}</b>",
        "━━━━━━━━━━━━━━",
        f"<b>{category}</b>  <i>{category_done}/{len(category_items)} открыто</i>",
        ""
    ]
    for item in category_items:
        done = item["id"] in claimed
        value = metrics.get(item["metric"], 0)
        progress = min(value, item["target"])
        status = "✅" if done else "🔒"
        lines.append(
            f"{status} <b>{item['title']}</b>\n"
            f"{item['description']}\n"
            f"Прогресс: <b>{progress:,} / {item['target']:,}</b>\n"
            f"Награда: <b>${item['cash']:,}</b> + <b>{item['xp']} XP</b>"
        )
    lines.append(f"\n<i>Категория {category_index + 1} из {len(categories)}</i>")
    return "\n\n".join(lines)


def achievements_keyboard(category_index=0):
    categories = achievement_categories()
    rows = []
    for i in range(0, len(categories), 2):
        row = [InlineKeyboardButton(
            text=("• " if j == category_index else "") + categories[j],
            callback_data=f"achcat:{j}"
        ) for j in range(i, min(i + 2, len(categories)))]
        rows.append(row)
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👤 Профиль", callback_data="profile"),
         InlineKeyboardButton(text="💼 Работа", callback_data="work")],
        [InlineKeyboardButton(text="✏️ Изменить игровое имя", callback_data="rename")],
        [InlineKeyboardButton(text="🎁 Ежедневная награда", callback_data="daily")],
        [InlineKeyboardButton(text="🏦 Банк", callback_data="bank"),
         InlineKeyboardButton(text="🏢 Бизнес", callback_data="business")],
        [InlineKeyboardButton(text="🏆 Достижения", callback_data="achievements")],
        [InlineKeyboardButton(text="ℹ️ Помощь", callback_data="help")]
    ])


def career_next_job(xp):
    jobs = []
    for tier in JOB_TIERS.values():
        jobs.extend(tier["jobs"].values())
    jobs.sort(key=lambda job: job["required_xp"])
    for job in jobs:
        if xp < job["required_xp"]:
            return job
    return None


def career_job_title(job_id):
    for tier in JOB_TIERS.values():
        for key, job in tier["jobs"].items():
            if key == job_id:
                return job["title"]
    return None


def profile_text(p):
    display_name = html.escape(p.get("game_name") or p["first_name"] or "Игрок")
    current_job = career_job_title(p.get("current_job")) or "Пока не выбрана"
    next_job = career_next_job(p["xp"])
    if next_job:
        remaining = max(0, next_job["required_xp"] - p["xp"])
        progress_text = (
            f"🎯 Следующая должность: <b>{next_job['title']}</b>\n"
            f"📈 До открытия: <b>{p['xp']:,} / {next_job['required_xp']:,} XP</b> "
            f"(осталось {remaining:,} XP)"
        )
    else:
        progress_text = "🏆 Все профессии открыты! Ты достиг вершины карьеры."
    return (
        f"👤 <b>{display_name}</b>\n\n"
        f"💵 Наличные: <b>${p['cash']:,}</b>\n"
        f"🏦 В банке: <b>${p['bank']:,}</b>\n"
        f"⭐ Уровень: <b>{p['level']}</b> (опыт: {p['xp']:,} XP)\n"
        f"💰 Общий капитал: <b>${p['cash'] + p['bank']:,}</b>\n\n"
        f"💼 <b>Карьера</b>\n"
        f"Текущая должность: <b>{current_job}</b>\n"
        f"🧾 Отработано смен: <b>{p.get('work_shifts', 0):,}</b>\n"
        f"💸 Заработано на работе: <b>${p.get('work_earnings', 0):,}</b>\n"
        f"{progress_text}"
    )


@router.message(CommandStart())
async def start(message: Message, state):
    p = get_player(message.from_user)
    if not p.get("game_name"):
        await state.set_state(NameSetup.waiting_for_name)
        await message.answer(
            "🏙️ <b>Добро пожаловать в Economy Life!</b>\n\n"
            "Сначала придумай игровое имя. Именно его будут видеть другие игроки и игра.\n"
            "Отправь имя одним сообщением (от 2 до 24 символов)."
        )
        return
    await message.answer(
        f"🏙️ <b>С возвращением, {html.escape(p['game_name'])}!</b>\n"
        "Построй свою виртуальную финансовую империю.\n\n"
        f"Твой капитал: <b>${p['cash']:,}</b>",
        reply_markup=keyboard()
    )


@router.message(NameSetup.waiting_for_name)
async def save_game_name(message: Message, state):
    name = (message.text or "").strip()
    if not 2 <= len(name) <= 24 or any(ord(ch) < 32 for ch in name):
        await message.answer("Имя должно содержать от 2 до 24 символов. Попробуй ещё раз.")
        return
    update_player(message.from_user.id, game_name=name)
    await state.clear()
    p = get_player(message.from_user)
    await message.answer(
        f"✅ Твоё игровое имя: <b>{html.escape(name)}</b>\n\n"
        f"Стартовый капитал: <b>${p['cash']:,}</b>",
        reply_markup=keyboard()
    )


@router.callback_query(F.data == "rename")
async def rename(call: CallbackQuery, state):
    await state.set_state(NameSetup.waiting_for_name)
    await call.message.answer("✏️ Отправь новое игровое имя (от 2 до 24 символов).")
    await call.answer()


@router.message(Command("cancel"), NameSetup.waiting_for_name)
async def cancel_name_change(message: Message, state):
    await state.clear()
    await message.answer("Изменение имени отменено.", reply_markup=keyboard())


@router.message(Command("menu"))
async def menu(message: Message):
    get_player(message.from_user)
    await message.answer("🏙️ <b>Главное меню Economy Life</b>", reply_markup=keyboard())


@router.callback_query(F.data == "achievements")
async def show_achievements(call: CallbackQuery):
    # Check once more so achievements earned before opening the screen are credited.
    unlocked = check_achievements(call.from_user.id)
    text = achievements_text(call.from_user.id, 0) + achievement_notice(unlocked)
    await call.message.edit_text(text, reply_markup=achievements_keyboard(0))
    await call.answer()


@router.callback_query(F.data.startswith("achcat:"))
async def show_achievement_category(call: CallbackQuery):
    try:
        category_index = int(call.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await call.answer("Не удалось открыть категорию", show_alert=True)
        return
    categories = achievement_categories()
    if category_index < 0 or category_index >= len(categories):
        await call.answer("Категория не найдена", show_alert=True)
        return
    await call.message.edit_text(
        achievements_text(call.from_user.id, category_index),
        reply_markup=achievements_keyboard(category_index)
    )
    await call.answer()


@router.callback_query(F.data == "profile")
async def profile(call: CallbackQuery):
    p = get_player(call.from_user)
    await call.message.edit_text(profile_text(p), reply_markup=keyboard())
    await call.answer()


@router.callback_query(F.data == "work")
async def work(call: CallbackQuery):
    p = get_player(call.from_user)
    rows = []
    for tier_id, tier in JOB_TIERS.items():
        first_job = next(iter(tier["jobs"].values()))
        tier_open = p["xp"] >= first_job["required_xp"]
        status = "✅ Доступен" if tier_open else f"🔒 с {first_job['required_xp']:,} XP"
        rows.append([InlineKeyboardButton(text=f"{tier['title']} — {status}", callback_data=f"jobs_tier:{tier_id}")])
    rows.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="home")])
    await call.message.edit_text(f"💼 <b>Центр занятости</b>\nТвой опыт: <b>{p['xp']:,} XP</b>\nВыбери категорию. Для каждой работы требуется отдельный порог опыта.", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data == "jobs_locked")
async def jobs_locked(call: CallbackQuery):
    await call.answer("Пока недостаточно опыта для этой категории.", show_alert=True)


@router.callback_query(F.data.startswith("jobs_tier:"))
async def show_job_tier(call: CallbackQuery):
    tier_id = call.data.split(":", 1)[1]
    tier = JOB_TIERS.get(tier_id)
    if tier is None:
        await call.answer("Категория не найдена.", show_alert=True)
        return
    p = get_player(call.from_user)
    rows = []
    for job_id, job in tier["jobs"].items():
        if p["xp"] >= job["required_xp"]:
            label = f"{job['title']} — ${job['reward']:,} (+{job['xp']} XP)"
            callback = f"job:{tier_id}:{job_id}"
        else:
            label = f"🔒 {job['title']} — нужно {job['required_xp']:,} XP"
            callback = f"job_locked:{job['required_xp']}"
        rows.append([InlineKeyboardButton(text=label, callback_data=callback)])
    rows.append([InlineKeyboardButton(text="⬅️ К категориям", callback_data="work")])
    await call.message.edit_text(f"<b>{tier['title']}</b>\nТвой опыт: <b>{p['xp']:,} XP</b>\nПерерыв между сменами: <b>{tier['cooldown'] // 60} мин.</b>\nВыбери доступную профессию:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("job_locked:"))
async def job_locked(call: CallbackQuery):
    required = int(call.data.split(":", 1)[1])
    p = get_player(call.from_user)
    await call.answer(f"Нужно ещё {max(0, required - p['xp']):,} XP для этой работы.", show_alert=True)


@router.callback_query(F.data.startswith("job:"))
async def take_job(call: CallbackQuery):
    parts = call.data.split(":")
    if len(parts) != 3:
        await call.answer("Некорректная профессия.", show_alert=True)
        return
    tier_id, job_id = parts[1], parts[2]
    tier = JOB_TIERS.get(tier_id)
    job = tier["jobs"].get(job_id) if tier else None
    if job is None:
        await call.answer("Эта профессия не найдена.", show_alert=True)
        return
    p = get_player(call.from_user)
    if p["xp"] < job["required_xp"]:
        await call.answer(f"Нужно ещё {job['required_xp'] - p['xp']:,} XP для этой работы.", show_alert=True)
        return
    now = int(time.time())
    last_work_column = TIER_LAST_WORK_COLUMNS[tier_id]
    wait = tier["cooldown"] - (now - p[last_work_column])
    if wait > 0:
        await call.answer(f"До следующей смены этой категории: {wait // 60} мин. {wait % 60} сек.", show_alert=True)
        return
    reward, gained_xp = job["reward"], job["xp"]
    xp = p["xp"] + gained_xp
    level = max(1, xp // 250 + 1)
    update_player(
        call.from_user.id,
        cash=p["cash"] + reward,
        xp=xp,
        level=level,
        last_work=now,
        work_shifts=p.get("work_shifts", 0) + 1,
        work_earnings=p.get("work_earnings", 0) + reward,
        current_job=job_id,
        **{last_work_column: now}
    )
    p = get_player(call.from_user)
    unlocked = check_achievements(call.from_user.id)
    p = get_player(call.from_user)
    await call.message.edit_text(f"{job['title']}\n✅ Смена завершена!\nЗаработок: <b>${reward:,}</b>\nПолучено опыта: <b>+{gained_xp} XP</b>\nОбщий опыт: <b>{p['xp']:,} XP</b>\n\n{profile_text(p)}{achievement_notice(unlocked)}", reply_markup=keyboard())
    await call.answer("Зарплата зачислена!")


@router.callback_query(F.data == "daily")
async def daily(call: CallbackQuery):
    p = get_player(call.from_user)
    now = int(time.time())
    wait = DAILY_COOLDOWN - (now - p["last_daily"])
    if wait > 0:
        await call.answer(f"Награда уже получена. Осталось {wait // 3600} ч. {(wait % 3600) // 60} мин.", show_alert=True)
        return
    reward = 750
    update_player(call.from_user.id, cash=p["cash"] + reward, last_daily=now)
    add_stat(call.from_user.id, "daily_claims", 1)
    unlocked = check_achievements(call.from_user.id)
    p = get_player(call.from_user)
    await call.message.edit_text(f"🎁 Ежедневная награда: <b>+${reward}</b>\n\n{profile_text(p)}{achievement_notice(unlocked)}", reply_markup=keyboard())
    await call.answer("Награда получена!")


@router.callback_query(F.data == "bank")
async def bank(call: CallbackQuery):
    p = get_player(call.from_user)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Положить $500", callback_data="deposit"),
         InlineKeyboardButton(text="➖ Снять $500", callback_data="withdraw")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="home")]
    ])
    await call.message.edit_text(
        f"🏦 <b>Банк</b>\nНаличные: ${p['cash']:,}\nНа счёте: ${p['bank']:,}\n\nОперации по $500.",
        reply_markup=kb
    )
    await call.answer()


@router.callback_query(F.data == "deposit")
async def deposit(call: CallbackQuery):
    p = get_player(call.from_user)
    if p["cash"] < 500:
        await call.answer("Недостаточно наличных.", show_alert=True)
        return
    update_player(call.from_user.id, cash=p["cash"] - 500, bank=p["bank"] + 500)
    add_stat(call.from_user.id, "bank_deposited", 500)
    unlocked = check_achievements(call.from_user.id)
    await call.message.edit_text(profile_text(get_player(call.from_user)) + achievement_notice(unlocked), reply_markup=keyboard())
    await call.answer("$500 внесено в банк.")


@router.callback_query(F.data == "withdraw")
async def withdraw(call: CallbackQuery):
    p = get_player(call.from_user)
    if p["bank"] < 500:
        await call.answer("На банковском счёте недостаточно средств.", show_alert=True)
        return
    update_player(call.from_user.id, cash=p["cash"] + 500, bank=p["bank"] - 500)
    await call.message.edit_text(profile_text(get_player(call.from_user)), reply_markup=keyboard())
    await call.answer("$500 снято.")


@router.callback_query(F.data == "business")
async def business(call: CallbackQuery):
    p = get_player(call.from_user)
    with connect() as con:
        owned = con.execute("SELECT COUNT(*) AS n FROM businesses WHERE user_id=%s", (call.from_user.id,)).fetchone()["n"]
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏪 Купить киоск — $3 000", callback_data="buy_kiosk")],
        [InlineKeyboardButton(text="💸 Забрать доход", callback_data="collect")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="home")]
    ])
    await call.message.edit_text(
        f"🏢 <b>Бизнес</b>\nКиоск стоит $3 000 и приносит $100 в час (максимум за 24 часа).\n"
        f"Твоих предприятий: {owned}\nНаличные: ${p['cash']:,}",
        reply_markup=kb
    )
    await call.answer()


@router.callback_query(F.data == "buy_kiosk")
async def buy_kiosk(call: CallbackQuery):
    p = get_player(call.from_user)
    if p["cash"] < 3000:
        await call.answer("Нужно $3 000 наличными.", show_alert=True)
        return
    with connect() as con:
        exists = con.execute(
            "SELECT 1 FROM businesses WHERE user_id=%s AND business_id='kiosk'",
            (call.from_user.id,)
        ).fetchone()
        if exists:
            await call.answer("У тебя уже есть киоск.", show_alert=True)
            return
        now = int(time.time())
        con.execute(
            "INSERT INTO businesses(user_id,business_id,bought_at,last_collect) VALUES(%s,%s,%s,%s)",
            (call.from_user.id, "kiosk", now, now)
        )
        con.execute("UPDATE players SET cash=cash-3000 WHERE user_id=%s", (call.from_user.id,))
    unlocked = check_achievements(call.from_user.id)
    await call.message.edit_text(
        "🏪 Ты купил киоск! Он приносит $100 в час.\n\n" + profile_text(get_player(call.from_user)) + achievement_notice(unlocked),
        reply_markup=keyboard()
    )
    await call.answer("Покупка успешна!")


@router.callback_query(F.data == "collect")
async def collect(call: CallbackQuery):
    now = int(time.time())
    with connect() as con:
        row = con.execute(
            "SELECT * FROM businesses WHERE user_id=%s AND business_id='kiosk'",
            (call.from_user.id,)
        ).fetchone()
        if not row:
            await call.answer("Сначала купи киоск.", show_alert=True)
            return
        elapsed = min(now - row["last_collect"], 24 * 3600)
        reward = (elapsed // 3600) * 100
        if reward <= 0:
            await call.answer("Доход пока не накопился. Загляни позже.", show_alert=True)
            return
        con.execute(
            "UPDATE businesses SET last_collect=%s WHERE user_id=%s AND business_id='kiosk'",
            (now, call.from_user.id)
        )
        con.execute("UPDATE players SET cash=cash+%s WHERE user_id=%s", (reward, call.from_user.id))
    add_stat(call.from_user.id, "business_income", reward)
    unlocked = check_achievements(call.from_user.id)
    await call.message.edit_text(
        f"💸 Ты забрал <b>${reward}</b> дохода!\n\n" + profile_text(get_player(call.from_user)) + achievement_notice(unlocked),
        reply_markup=keyboard()
    )
    await call.answer("Доход получен!")


@router.callback_query(F.data == "help")
async def help_cb(call: CallbackQuery):
    await call.message.edit_text(
        "ℹ️ <b>Как играть</b>\n"
        "• Работа приносит деньги и опыт. Перерыв зависит от категории: 3, 5, 15 или 30 минут.\n"
        "• Новые профессии открываются за накопленный опыт.\n"
        "• Ежедневная награда — $750 раз в 24 часа.\n"
        "• Деньги можно хранить в банке.\n"
        "• Киоск стоит $3 000 и приносит $100 в час.\n"
        "• Это игровая валюта, она не имеет реальной денежной стоимости.",
        reply_markup=keyboard()
    )
    await call.answer()


@router.callback_query(F.data == "home")
async def home(call: CallbackQuery):
    await call.message.edit_text("🏙️ <b>Главное меню Economy Life</b>", reply_markup=keyboard())
    await call.answer()


@app.get("/")
async def health():
    return {"status": "ok", "service": "Economy Life", "database": "postgresql"}


@app.post("/telegram/webhook")
async def telegram_webhook(request: Request):
    if WEBHOOK_SECRET:
        supplied = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if supplied != WEBHOOK_SECRET:
            raise HTTPException(status_code=403, detail="Invalid webhook secret")
    try:
        payload = await request.json()
        update = Update.model_validate(payload, context={"bot": bot})
        await dp.feed_update(bot, update)
    except Exception:
        log.exception("Failed to process Telegram update")
        raise HTTPException(status_code=400, detail="Invalid update")
    return {"ok": True}


@app.on_event("startup")
async def startup():
    init_db()
    log.info("Database initialized: PostgreSQL (game names enabled)")
    if WEBHOOK_BASE_URL:
        webhook_url = f"{WEBHOOK_BASE_URL}/telegram/webhook"
        await bot.set_webhook(webhook_url, secret_token=WEBHOOK_SECRET or None, drop_pending_updates=True)
        log.info("Webhook configured: %s", webhook_url)
    else:
        log.warning("WEBHOOK_BASE_URL is not set; add it in Render Environment Variables.")


@app.on_event("shutdown")
async def shutdown():
    # Keep the Telegram webhook configured across Render restarts.
    await bot.session.close()
