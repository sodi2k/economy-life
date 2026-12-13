from datetime import datetime
from aiogram import Router, F
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery
from sqlalchemy import select, func
from ..db import ensure_user, get_user, Inventory, OwnedBusiness, Transaction
from ..keyboards.menus import main_menu, back_menu, work_menu, shop_menu, business_menu
from ..services.game import (
    work, daily, buy_item, buy_business, collect_business_income,
    QUESTS, get_quests, claim_quest
)

router = Router()

def money(value: int) -> str:
    return f"${value:,}".replace(",", " ")

async def show(call: CallbackQuery, text: str, markup=None):
    await call.message.edit_text(text, reply_markup=markup)
    await call.answer()

@router.message(CommandStart())
async def start(message: Message, session):
    async with session() as db:
        user = await ensure_user(db, message.from_user)
        await db.commit()
        text = (
            f"🌆 <b>Добро пожаловать в Economy Life, {user.full_name}!</b>\n\n"
            "Твоя экономическая история начинается здесь. Работай, копи деньги, "
            "покупай имущество и развивай собственный бизнес.\n\n"
            f"💵 Стартовый капитал: <b>{money(user.cash)}</b>"
        )
    await message.answer(text, reply_markup=main_menu())

@router.message(Command("menu"))
async def menu_command(message: Message):
    await message.answer("🏙 <b>Главное меню Economy Life</b>", reply_markup=main_menu())

@router.callback_query(F.data == "home")
async def home(call: CallbackQuery):
    await show(call, "🏙 <b>Главное меню Economy Life</b>", main_menu())

@router.callback_query(F.data == "profile")
async def profile(call: CallbackQuery, session):
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        await collect_business_income(db, user)
        assets = await db.scalar(select(func.coalesce(func.sum(Inventory.purchase_price), 0)).where(Inventory.user_id == user.id))
        biz_value = await db.scalar(select(func.coalesce(func.sum(OwnedBusiness.purchase_price), 0)).where(OwnedBusiness.user_id == user.id))
        await db.commit()
        net = user.cash + user.bank + assets + biz_value
        text = (
            f"👤 <b>{user.full_name}</b>\n"
            f"⭐ Уровень: <b>{user.level}</b> · XP: <b>{user.xp}</b>\n\n"
            f"💵 Наличные: <b>{money(user.cash)}</b>\n"
            f"🏦 Банк: <b>{money(user.bank)}</b>\n"
            f"🏠 Активы: <b>{money(assets + biz_value)}</b>\n"
            f"💎 Общий капитал: <b>{money(net)}</b>\n\n"
            f"📅 В игре с: {user.registered_at:%d.%m.%Y}"
        )
    await show(call, text, back_menu())

@router.callback_query(F.data == "work_menu")
async def work_page(call: CallbackQuery):
    await show(call, "💼 <b>Выберите профессию</b>\nРабочее действие доступно раз в 5 минут.", work_menu())

@router.callback_query(F.data.startswith("work:"))
async def do_work(call: CallbackQuery, session):
    key = call.data.split(":", 1)[1]
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        ok, result = await work(db, user, key)
        if ok:
            from ..services.game import quest_increment
            await quest_increment(db, user, "jobs_done", 1)
        await db.commit()
        balance = user.cash
    await show(call, f"{'✅' if ok else '⏳'} {result}\n\n💵 Наличные: <b>{money(balance)}</b>", work_menu())

@router.callback_query(F.data == "daily")
async def daily_page(call: CallbackQuery, session):
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        ok, result = await daily(db, user)
        await db.commit()
    await show(call, f"{'🎁' if ok else '⏳'} {result}", back_menu())

@router.callback_query(F.data == "shop")
async def shop_page(call: CallbackQuery):
    await show(call, "🛒 <b>Магазин имущества</b>\nВыберите товар для покупки.", shop_menu())

@router.callback_query(F.data.startswith("buy:"))
async def buy(call: CallbackQuery, session):
    key = call.data.split(":", 1)[1]
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        ok, result = await buy_item(db, user, key)
        await db.commit()
        balance = user.cash
    await show(call, f"{'✅' if ok else '❌'} {result}\n\n💵 Наличные: <b>{money(balance)}</b>", shop_menu())

@router.callback_query(F.data == "inventory")
async def inventory(call: CallbackQuery, session):
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        result = await db.execute(select(Inventory).where(Inventory.user_id == user.id).order_by(Inventory.purchased_at.desc()))
        items = result.scalars().all()
        text = "🎒 <b>Ваше имущество</b>\n\n" + ("\n".join(f"• {x.item_name} — {money(x.purchase_price)}" for x in items) if items else "Пока нет покупок.")
    await show(call, text, back_menu())

@router.callback_query(F.data == "business")
async def business_page(call: CallbackQuery):
    await show(call, "🏢 <b>Бизнес-центр</b>\nПокупайте предприятия и получайте доход на банковский счёт. Доход можно забрать с ограничением до 24 часов накопления.", business_menu())

@router.callback_query(F.data.startswith("buybiz:"))
async def buybiz(call: CallbackQuery, session):
    key = call.data.split(":", 1)[1]
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        ok, result = await buy_business(db, user, key)
        await db.commit()
    await show(call, f"{'✅' if ok else '❌'} {result}", business_menu())

@router.callback_query(F.data == "collect")
async def collect(call: CallbackQuery, session):
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        total = await collect_business_income(db, user)
        await db.commit()
    text = f"💵 На банковский счёт начислено {money(total)}." if total else "Пока нет накопленного дохода. Один час владения бизнесом приносит доход."
    await show(call, text, business_menu())

@router.callback_query(F.data == "bank")
async def bank_page(call: CallbackQuery, session):
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        text = f"🏦 <b>Банк</b>\n\n💵 Наличные: {money(user.cash)}\n🏦 На счёте: {money(user.bank)}\n\nВыберите операцию."
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Положить $500", callback_data="bank:deposit")],
        [InlineKeyboardButton(text="➖ Снять $500", callback_data="bank:withdraw")],
        [InlineKeyboardButton(text="📜 История операций", callback_data="history")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="home")]
    ])
    await show(call, text, markup)

@router.callback_query(F.data.startswith("bank:"))
async def bank_operation(call: CallbackQuery, session):
    op = call.data.split(":", 1)[1]
    amount = 500
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        if op == "deposit" and user.cash >= amount:
            user.cash -= amount; user.bank += amount; message = f"Внесено {money(amount)}."
            db.add(Transaction(user_id=user.id, amount=-amount, kind="deposit", description="Пополнение банка"))
            db.add(Transaction(user_id=user.id, amount=amount, kind="deposit", description="Пополнение банка"))
        elif op == "withdraw" and user.bank >= amount:
            user.bank -= amount; user.cash += amount; message = f"Снято {money(amount)}."
            db.add(Transaction(user_id=user.id, amount=-amount, kind="withdraw", description="Снятие из банка"))
            db.add(Transaction(user_id=user.id, amount=amount, kind="withdraw", description="Снятие из банка"))
        else:
            message = "Недостаточно средств на соответствующем счёте."
        await db.commit()
        text = f"🏦 <b>{message}</b>\n\nНаличные: {money(user.cash)}\nНа счёте: {money(user.bank)}"
    await show(call, text, back_menu())

@router.callback_query(F.data == "history")
async def history(call: CallbackQuery, session):
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        result = await db.execute(select(Transaction).where(Transaction.user_id == user.id).order_by(Transaction.created_at.desc()).limit(10))
        rows = result.scalars().all()
        text = "📜 <b>Последние операции</b>\n\n" + ("\n".join(f"{r.created_at:%d.%m %H:%M} · {r.description}: {money(r.amount)}" for r in rows) if rows else "Операций пока нет.")
    await show(call, text, back_menu())

@router.callback_query(F.data == "quests")
async def quests_page(call: CallbackQuery, session):
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        day, rows = await get_quests(db, user)
        from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
        buttons = []
        lines = ["🎯 <b>Ежедневные задания</b>"]
        for key, (title, event, target, reward, xp) in QUESTS.items():
            row = rows.get(key)
            progress = row.progress if row else 0
            claimed = row.claimed if row else False
            lines.append(f"\n• {title}: {min(progress,target)}/{target}\n  Награда: {money(reward)} + {xp} XP")
            if progress >= target and not claimed:
                buttons.append([InlineKeyboardButton(text=f"🎁 Забрать: {title}", callback_data=f"claim:{key}")])
            elif claimed:
                lines.append("  ✅ Получено")
        buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="home")])
        markup = InlineKeyboardMarkup(inline_keyboard=buttons)
    await show(call, "\n".join(lines), markup)

@router.callback_query(F.data.startswith("claim:"))
async def claim(call: CallbackQuery, session):
    key = call.data.split(":", 1)[1]
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        ok, result = await claim_quest(db, user, key)
        await db.commit()
    await show(call, f"{'🎁' if ok else 'ℹ️'} {result}", back_menu())

@router.callback_query(F.data == "stats")
async def stats(call: CallbackQuery, session):
    async with session() as db:
        user = await get_user(db, call.from_user.id)
        if not user:
            await call.answer("Сначала нажмите /start", show_alert=True); return
        text = (
            "📊 <b>Статистика</b>\n\n"
            f"💰 Всего заработано: {money(user.total_earned)}\n"
            f"🛍 Всего потрачено: {money(user.total_spent)}\n"
            f"💼 Рабочих смен: {user.jobs_done}\n"
            f"⭐ Опыт: {user.xp}\n"
            f"🏆 Уровень: {user.level}"
        )
    await show(call, text, back_menu())

@router.callback_query(F.data == "help")
async def help_page(call: CallbackQuery):
    await show(call, "ℹ️ <b>Как играть</b>\n\nРаботайте, чтобы зарабатывать деньги. Получайте ежедневную награду, покупайте имущество и предприятия. Бизнес приносит доход на банковский счёт. Все суммы указаны в виртуальных долларах.", back_menu())
