from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

def main_menu():
    rows = [
        [InlineKeyboardButton(text="👤 Профиль", callback_data="profile"),
         InlineKeyboardButton(text="💼 Работа", callback_data="work_menu")],
        [InlineKeyboardButton(text="🏦 Банк", callback_data="bank"),
         InlineKeyboardButton(text="🛒 Магазин", callback_data="shop")],
        [InlineKeyboardButton(text="🏢 Бизнес", callback_data="business"),
         InlineKeyboardButton(text="🎯 Задания", callback_data="quests")],
        [InlineKeyboardButton(text="📊 Статистика", callback_data="stats"),
         InlineKeyboardButton(text="🎁 Daily", callback_data="daily")],
        [InlineKeyboardButton(text="⚙️ Помощь", callback_data="help")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)

def back_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Главное меню", callback_data="home")]
    ])

def work_menu():
    jobs = [
        ("🚴 Курьер", "courier"), ("📦 Грузчик", "loader"),
        ("🚕 Таксист", "taxi"), ("🔧 Механик", "mechanic"),
        ("💼 Менеджер", "manager")
    ]
    rows = [[InlineKeyboardButton(text=name, callback_data=f"work:{key}")] for name, key in jobs]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def shop_menu():
    rows = [
        [InlineKeyboardButton(text="🚗 Компактный автомобиль — $12 000", callback_data="buy:compact")],
        [InlineKeyboardButton(text="🏍 Мотоцикл — $8 000", callback_data="buy:motorcycle")],
        [InlineKeyboardButton(text="🏢 Квартира — $35 000", callback_data="buy:apartment")],
        [InlineKeyboardButton(text="🏡 Дом — $90 000", callback_data="buy:house")],
        [InlineKeyboardButton(text="🎒 Моё имущество", callback_data="inventory")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="home")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)

def business_menu():
    rows = [
        [InlineKeyboardButton(text="☕ Кофейня — $60 000", callback_data="buybiz:coffee")],
        [InlineKeyboardButton(text="🏪 Магазин — $100 000", callback_data="buybiz:store")],
        [InlineKeyboardButton(text="🚿 Автомойка — $150 000", callback_data="buybiz:wash")],
        [InlineKeyboardButton(text="💵 Забрать доход", callback_data="collect")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="home")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)
