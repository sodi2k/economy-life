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
WORK_COOLDOWN = 5 * 60
DAILY_COOLDOWN = 24 * 60 * 60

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
    allowed = {"cash", "bank", "xp", "level", "last_work", "last_daily", "username", "first_name", "game_name"}
    if not set(fields).issubset(allowed):
        raise ValueError("Invalid player field")
    keys = list(fields)
    sql = ", ".join(f"{key}=%s" for key in keys)
    values = [fields[k] for k in keys] + [user_id]
    with connect() as con:
        con.execute(f"UPDATE players SET {sql} WHERE user_id=%s", values)


def keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👤 Профиль", callback_data="profile"),
         InlineKeyboardButton(text="💼 Работа", callback_data="work")],
        [InlineKeyboardButton(text="✏️ Изменить игровое имя", callback_data="rename")],
        [InlineKeyboardButton(text="🎁 Ежедневная награда", callback_data="daily")],
        [InlineKeyboardButton(text="🏦 Банк", callback_data="bank"),
         InlineKeyboardButton(text="🏢 Бизнес", callback_data="business")],
        [InlineKeyboardButton(text="ℹ️ Помощь", callback_data="help")]
    ])


def profile_text(p):
    display_name = html.escape(p.get("game_name") or p["first_name"] or "Игрок")
    return (
        f"👤 <b>{display_name}</b>\n\n"
        f"💵 Наличные: <b>${p['cash']:,}</b>\n"
        f"🏦 В банке: <b>${p['bank']:,}</b>\n"
        f"⭐ Уровень: <b>{p['level']}</b> (опыт: {p['xp']})\n"
        f"💰 Общий капитал: <b>${p['cash'] + p['bank']:,}</b>"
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


@router.callback_query(F.data == "profile")
async def profile(call: CallbackQuery):
    p = get_player(call.from_user)
    await call.message.edit_text(profile_text(p), reply_markup=keyboard())
    await call.answer()


@router.callback_query(F.data == "work")
async def work(call: CallbackQuery):
    p = get_player(call.from_user)
    now = int(time.time())
    wait = WORK_COOLDOWN - (now - p["last_work"])
    if wait > 0:
        await call.answer(f"Подожди ещё {wait // 60} мин. {wait % 60} сек.", show_alert=True)
        return
    reward = 350
    xp = p["xp"] + 25
    level = max(1, xp // 250 + 1)
    update_player(call.from_user.id, cash=p["cash"] + reward, xp=xp, level=level, last_work=now)
    p = get_player(call.from_user)
    await call.message.edit_text(
        f"💼 <b>Рабочая смена завершена!</b>\nТы заработал <b>${reward}</b> и получил 25 XP.\n\n{profile_text(p)}",
        reply_markup=keyboard()
    )
    await call.answer("Деньги зачислены!")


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
    p = get_player(call.from_user)
    await call.message.edit_text(f"🎁 Ежедневная награда: <b>+${reward}</b>\n\n{profile_text(p)}", reply_markup=keyboard())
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
    await call.message.edit_text(profile_text(get_player(call.from_user)), reply_markup=keyboard())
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
    await call.message.edit_text(
        "🏪 Ты купил киоск! Он приносит $100 в час.\n\n" + profile_text(get_player(call.from_user)),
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
    await call.message.edit_text(
        f"💸 Ты забрал <b>${reward}</b> дохода!\n\n" + profile_text(get_player(call.from_user)),
        reply_markup=keyboard()
    )
    await call.answer("Доход получен!")


@router.callback_query(F.data == "help")
async def help_cb(call: CallbackQuery):
    await call.message.edit_text(
        "ℹ️ <b>Как играть</b>\n"
        "• Работа приносит $350 раз в 5 минут.\n"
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
