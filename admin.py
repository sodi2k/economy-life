from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from sqlalchemy import select, func
from ..db import User, Transaction, get_user

router = Router()

@router.message(Command("admin"))
async def admin(message: Message, config):
    if message.from_user.id not in config.admin_ids:
        await message.answer("⛔ Доступ запрещён.")
        return
    await message.answer(
        "🛠 <b>Панель администратора</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📊 Общая статистика", callback_data="admin:stats")],
            [InlineKeyboardButton(text="👥 Последние игроки", callback_data="admin:users")]
        ])
    )

@router.callback_query(F.data.startswith("admin:"))
async def admin_action(call: CallbackQuery, session, config):
    if call.from_user.id not in config.admin_ids:
        await call.answer("Доступ запрещён", show_alert=True)
        return
    async with session() as db:
        if call.data == "admin:stats":
            count = await db.scalar(select(func.count(User.id)))
            cash = await db.scalar(select(func.coalesce(func.sum(User.cash + User.bank), 0)))
            text = f"📊 <b>Экономика сервера</b>\nИгроков: {count}\nДенег у игроков: ${cash:,}".replace(",", " ")
        else:
            result = await db.execute(select(User).order_by(User.registered_at.desc()).limit(10))
            users = result.scalars().all()
            text = "👥 <b>Последние игроки</b>\n\n" + ("\n".join(f"{u.full_name} · ID {u.telegram_id} · ${u.cash + u.bank:,}".replace(",", " ") for u in users) if users else "Игроков пока нет.")
    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="admin:home")]
    ]))
    await call.answer()
