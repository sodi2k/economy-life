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
ADMIN_USER_ID = os.getenv("ADMIN_USER_ID", "").strip()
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
    {"id":"kiosk_owner","category":"🏢 Бизнес","title":"Первое дело","description":"Создать собственную компанию","metric":"company_owned","target":1,"cash":1000,"xp":25},
    {"id":"business_10k","category":"🏢 Бизнес","title":"Доходное предприятие","description":"Получить $10 000 дохода от бизнеса","metric":"business_income","target":10000,"cash":5000,"xp":100},
]


# Business empire: one company per player, one specialization, many branches.
INDUSTRIES = {
    "food": {"title": "🍽 Общественное питание", "branches": [
        ("coffee", "Кофейня", 10000, 250, 70, 250),
        ("restaurant", "Ресторан", 50000, 1000, 350, 400),
        ("foodcourt", "Ресторанный комплекс", 250000, 4500, 1800, 700),
        ("foodchain", "Ресторанная сеть", 1000000, 15000, 7000, 1200),
    ]},
    "retail": {"title": "🛒 Торговля", "branches": [
        ("kiosk", "Киоск", 8000, 180, 50, 250),
        ("shop", "Магазин", 40000, 700, 250, 400),
        ("supermarket", "Супермаркет", 200000, 3000, 1200, 700),
        ("mall", "Торговый центр", 1000000, 12000, 5500, 1200),
    ]},
    "auto": {"title": "🚗 Автомобильный бизнес", "branches": [
        ("carwash", "Автомойка", 12000, 220, 80, 250),
        ("autoservice", "Автосервис", 55000, 1000, 400, 400),
        ("dealership", "Автосалон", 300000, 5000, 2500, 700),
        ("autocenter", "Автоцентр", 1200000, 18000, 9000, 1200),
    ]},
    "hotel": {"title": "🏨 Гостиничный бизнес", "branches": [
        ("motel", "Мини-отель", 25000, 400, 180, 250),
        ("hotel", "Гостиница", 120000, 1800, 850, 400),
        ("resort", "Курортный комплекс", 600000, 8500, 4500, 700),
        ("hotelchain", "Гостиничная сеть", 2000000, 30000, 17000, 1200),
    ]},
    "industry": {"title": "🏭 Производство", "branches": [
        ("workshop", "Мастерская", 30000, 500, 250, 250),
        ("factory", "Фабрика", 150000, 2500, 1300, 400),
        ("plant", "Завод", 750000, 12000, 7000, 700),
        ("industrial", "Промышленный комплекс", 3000000, 45000, 28000, 1200),
    ]},
    "build": {"title": "🏗 Строительство", "branches": [
        ("crew", "Строительная бригада", 20000, 350, 150, 250),
        ("contractor", "Подрядная компания", 100000, 1700, 850, 400),
        ("developer", "Застройщик", 500000, 8000, 4000, 700),
        ("buildgroup", "Строительная группа", 2000000, 30000, 18000, 1200),
    ]},
    "it": {"title": "💻 IT-индустрия", "branches": [
        ("studio", "IT-студия", 15000, 300, 100, 250),
        ("software", "IT-компания", 80000, 1500, 500, 400),
        ("platform", "Технологическая платформа", 400000, 7000, 2500, 700),
        ("techcorp", "Технологическая корпорация", 2000000, 25000, 9000, 1200),
    ]},
    "logistics": {"title": "🚚 Логистика", "branches": [
        ("depot", "Курьерское депо", 15000, 280, 120, 250),
        ("warehouse", "Складской комплекс", 75000, 1400, 600, 400),
        ("logcenter", "Логистический центр", 350000, 6000, 2800, 700),
        ("lognetwork", "Логистическая сеть", 1500000, 22000, 11000, 1200),
    ]},
}
COMPANY_LEVELS = [
    {"name": "Частное предприятие", "min": 0, "slots": 1},
    {"name": "Компания", "min": 250, "slots": 3},
    {"name": "Холдинг", "min": 1050, "slots": 8},
    {"name": "Корпорация", "min": 4550, "slots": 20},
]
# Prestige titles are separate from company development levels: changing these
# thresholds must not alter branch slots or specialization-change prices.
PRESTIGE_TITLES = [
    {"name": "Начинающая компания", "min": 0},
    {"name": "Известная компания", "min": 500},
    {"name": "Уважаемая компания", "min": 1500},
    {"name": "Крупный бизнес", "min": 3500},
    {"name": "Национальная компания", "min": 7500},
    {"name": "Национальный холдинг", "min": 15000},
    {"name": "Международная корпорация", "min": 30000},
    {"name": "Мировая корпорация", "min": 50000},
    {"name": "Экономическая империя", "min": 100000},
]
COMPANY_CREATION_COST = 50000
SPECIALIZATION_CHANGE_COSTS = [50000, 250000, 1250000, 5000000]


# Player property: real estate, vehicles, water/air transport and luxury collectibles.
PROPERTY_CATEGORIES = {
    "homes": {"title": "🏠 Недвижимость", "items": [
        {"id":"small_flat","name":"Маленькая квартира","price":25000,"prestige":50,"rent":100,"upkeep":30,"bonus":"Личное жильё"},
        {"id":"standard_flat","name":"Стандартная квартира","price":75000,"prestige":120,"rent":250,"upkeep":70,"bonus":"Доступ к бытовым заданиям"},
        {"id":"large_flat","name":"Большая квартира","price":150000,"prestige":220,"rent":500,"upkeep":140,"bonus":"Комфортное жильё"},
        {"id":"country_house","name":"Загородный дом","price":350000,"prestige":400,"rent":1000,"upkeep":300,"bonus":"Загородные задания"},
        {"id":"penthouse","name":"Пентхаус","price":750000,"prestige":800,"rent":2500,"upkeep":750,"bonus":"VIP-статус"},
        {"id":"mansion","name":"Особняк","price":2000000,"prestige":1500,"rent":6000,"upkeep":1800,"bonus":"Доступ к элитным мероприятиям"},
        {"id":"palace","name":"Дворец","price":10000000,"prestige":7500,"rent":25000,"upkeep":7500,"bonus":"Статус владельца дворца"},
    ]},
    "cars": {"title": "🚘 Автомобили", "items": [
        {"id":"city_car","name":"Городской автомобиль","price":18000,"prestige":35,"rent":0,"upkeep":20,"bonus":"Личный транспорт"},
        {"id":"business_car","name":"Автомобиль бизнес-класса","price":85000,"prestige":150,"rent":0,"upkeep":90,"bonus":"Комфортные поездки"},
        {"id":"sports_car","name":"Спорткар","price":350000,"prestige":500,"rent":0,"upkeep":350,"bonus":"Автомобильные мероприятия"},
        {"id":"supercar","name":"Суперкар","price":1500000,"prestige":1200,"rent":0,"upkeep":1200,"bonus":"VIP-автомобильные события"},
        {"id":"hypercar","name":"Гиперкар","price":5000000,"prestige":3000,"rent":0,"upkeep":4000,"bonus":"Эксклюзивная автоколлекция"},
    ]},
    "transport": {"title": "🛥 Яхты и авиация", "items": [
        {"id":"motorboat","name":"Катер","price":500000,"prestige":600,"rent":0,"upkeep":600,"bonus":"Водные мероприятия"},
        {"id":"yacht","name":"Частная яхта","price":5000000,"prestige":3000,"rent":0,"upkeep":6000,"bonus":"Морские VIP-мероприятия"},
        {"id":"helicopter","name":"Вертолёт","price":12000000,"prestige":5000,"rent":0,"upkeep":12000,"bonus":"Воздушные мероприятия"},
        {"id":"private_jet","name":"Частный самолёт","price":50000000,"prestige":10000,"rent":0,"upkeep":50000,"bonus":"Международные события"},
    ]},
    "luxury": {"title": "💎 Предметы роскоши", "items": [
        {"id":"lux_watch","name":"Премиальные часы","price":120000,"prestige":250,"rent":0,"upkeep":0,"bonus":"Коллекционный предмет"},
        {"id":"diamond_set","name":"Бриллиантовый набор","price":750000,"prestige":900,"rent":0,"upkeep":0,"bonus":"Ювелирная коллекция"},
        {"id":"art_collection","name":"Коллекция искусства","price":2500000,"prestige":1800,"rent":0,"upkeep":0,"bonus":"Доступ к арт-аукционам"},
        {"id":"royal_crown","name":"Королевская корона","price":0,"prestige":5000,"rent":0,"upkeep":0,"bonus":"Уникальный коллекционный титул","exclusive":True},
        {"id":"golden_car","name":"Золотой гиперкар","price":0,"prestige":6500,"rent":0,"upkeep":0,"bonus":"Эксклюзивный автомобильный статус","exclusive":True},
        {"id":"island_villa","name":"Частная островная вилла","price":0,"prestige":8000,"rent":12000,"upkeep":3500,"bonus":"Частный остров и VIP-мероприятия","exclusive":True},
    ]},
}
PROPERTY_ITEMS = {item["id"]: item for category in PROPERTY_CATEGORIES.values() for item in category["items"]}
AUCTION_ITEM_IDS = ["royal_crown", "golden_car", "island_villa"]
AUCTION_DURATION = 24 * 60 * 60


def property_keyboard():
    rows = [[InlineKeyboardButton(text=data["title"], callback_data=f"estate_cat:{key}")]
            for key, data in PROPERTY_CATEGORIES.items()]
    rows.extend([
        [InlineKeyboardButton(text="🏆 Моя коллекция", callback_data="estate_collection")],
        [InlineKeyboardButton(text="💵 Собрать аренду и оплатить содержание", callback_data="estate_collect")],
        [InlineKeyboardButton(text="🔨 Аукцион редких предметов", callback_data="estate_auction")],
        [InlineKeyboardButton(text="⬅️ Главное меню", callback_data="home")],
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def get_owned_properties(user_id):
    with connect() as con:
        return con.execute("SELECT * FROM player_properties WHERE user_id=%s ORDER BY purchased_at", (user_id,)).fetchall()


def property_collection_text(user_id):
    rows = get_owned_properties(user_id)
    total_value = sum(r.get("purchase_price", 0) for r in rows)
    prestige = sum(PROPERTY_ITEMS.get(r["item_id"], {}).get("prestige", 0) for r in rows)
    hourly_rent = sum(PROPERTY_ITEMS.get(r["item_id"], {}).get("rent", 0) for r in rows)
    hourly_upkeep = sum(PROPERTY_ITEMS.get(r["item_id"], {}).get("upkeep", 0) for r in rows)
    lines = ["🏆 <b>МОЯ КОЛЛЕКЦИЯ</b>", f"Объектов: <b>{len(rows)}</b>", f"Оценочная стоимость: <b>${total_value:,}</b>",
             f"Престиж от имущества: <b>{prestige:,}</b>", f"Аренда: <b>${hourly_rent:,}/час</b>",
             f"Содержание: <b>${hourly_upkeep:,}/час</b>", "━━━━━━━━━━━━━━"]
    if not rows:
        lines.append("Коллекция пока пуста. Загляни в магазин имущества.")
    else:
        for row in rows:
            item = PROPERTY_ITEMS.get(row["item_id"], {})
            lines.append(f"• {item.get('name', row['item_id'])} — ⭐ {item.get('prestige',0):,} престижа")
            if row.get("maintenance_debt", 0):
                lines.append(f"  ⚠️ Долг за содержание: ${row['maintenance_debt']:,}; бонусы временно неактивны")
            else:
                lines.append(f"  🎁 {item.get('bonus','Особый статус')}")
    return "\n".join(lines)


def refresh_property_auctions():
    now = int(time.time())
    with connect() as con:
        expired = con.execute("SELECT * FROM property_auctions WHERE status='active' AND ends_at<=%s FOR UPDATE", (now,)).fetchall()
        for auction in expired:
            if auction["highest_bidder"]:
                item = PROPERTY_ITEMS[auction["item_id"]]
                con.execute("INSERT INTO player_properties(user_id,item_id,purchased_at,purchase_price,last_collect) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(user_id,item_id) DO NOTHING",
                            (auction["highest_bidder"], auction["item_id"], now, auction["highest_bid"], now))
                con.execute("UPDATE property_auctions SET status='sold' WHERE id=%s", (auction["id"],))
            else:
                con.execute("UPDATE property_auctions SET status='expired' WHERE id=%s", (auction["id"],))
        active = con.execute("SELECT COUNT(*) AS n FROM property_auctions WHERE status='active' AND ends_at>%s", (now,)).fetchone()["n"]
        if active == 0:
            for item_id in AUCTION_ITEM_IDS:
                item = PROPERTY_ITEMS[item_id]
                start_bid = max(100000, item["prestige"] * 500)
                con.execute("INSERT INTO property_auctions(item_id,start_bid,highest_bid,created_at,ends_at,status) VALUES(%s,%s,%s,%s,%s,'active')",
                            (item_id, start_bid, 0, now, now + AUCTION_DURATION))


def auction_text_and_keyboard():
    refresh_property_auctions()
    now = int(time.time())
    with connect() as con:
        rows = con.execute("SELECT * FROM property_auctions WHERE status='active' AND ends_at>%s ORDER BY ends_at", (now,)).fetchall()
    lines = ["🔨 <b>АУКЦИОН РЕДКИХ ПРЕДМЕТОВ</b>", "Ставка списывается сразу. Если тебя перебьют, деньги вернутся на баланс.", ""]
    buttons = []
    for row in rows:
        item = PROPERTY_ITEMS[row["item_id"]]
        current = row["highest_bid"] or row["start_bid"]
        remaining = max(0, row["ends_at"] - now)
        lines.append(f"💎 <b>{item['name']}</b>\nТекущая ставка: <b>${current:,}</b>\nДо конца: {remaining//3600} ч. {(remaining%3600)//60} мин.")
        buttons.append([InlineKeyboardButton(text=f"Сделать ставку: {item['name']}", callback_data=f"estate_bid:{row['id']}")])
    if not rows:
        lines.append("Сейчас активных лотов нет. Загляни позже.")
    buttons.append([InlineKeyboardButton(text="⬅️ К имуществу", callback_data="estate")])
    return "\n\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)

def company_level(prestige):
    level = 0
    for i, item in enumerate(COMPANY_LEVELS):
        if prestige >= item["min"]:
            level = i
    return level

def prestige_title(prestige):
    current = PRESTIGE_TITLES[0]
    next_title = None
    for item in PRESTIGE_TITLES:
        if prestige >= item["min"]:
            current = item
        else:
            next_title = item
            break
    return current, next_title

def get_company(user_id):
    with connect() as con:
        return con.execute("SELECT * FROM player_companies WHERE user_id=%s", (user_id,)).fetchone()

def company_dashboard(user_id):
    company = get_company(user_id)
    if not company:
        return None
    level = company_level(company["prestige"])
    with connect() as con:
        branches = con.execute("SELECT * FROM company_branches WHERE user_id=%s ORDER BY id", (user_id,)).fetchall()
    capital = company["total_invested"] + company["total_revenue"] - company["total_expenses"]
    net_total = company["total_revenue"] - company["total_expenses"]
    industry = INDUSTRIES.get(company["industry"], {}).get("title", "Неизвестная отрасль")
    current_title, next_title = prestige_title(company["prestige"])
    lines = [
        f"🏢 <b>{html.escape(company['name'])}</b>",
        f"{COMPANY_LEVELS[level]['name']} · {industry}",
        "━━━━━━━━━━━━━━",
        f"⭐ Престиж: <b>{company['prestige']:,}</b>",
        f"🏅 Титул: <b>{current_title['name']}</b>",
        f"🎖 Репутация: <b>{company['reputation']}/100</b>",
        f"🏬 Филиалы: <b>{len(branches)}/{COMPANY_LEVELS[level]['slots']}</b>",
        f"💎 Капитализация: <b>${max(0, capital):,}</b>",
        f"📈 Чистый результат: <b>${net_total:,}</b>",
        f"💵 Выручка за всё время: <b>${company['total_revenue']:,}</b>",
        f"💸 Расходы за всё время: <b>${company['total_expenses']:,}</b>",
        "━━━━━━━━━━━━━━",
        "<b>Филиалы:</b>"
    ]
    if branches:
        for b in branches:
            net = b["hourly_revenue"] - b["hourly_expense"]
            lines.append(f"• {html.escape(b['branch_name'])} — ${net:,}/час чистыми")
    else:
        lines.append("Пока нет филиалов.")
    if next_title:
        lines.append(f"\n🏆 До титула «{next_title['name']}»: {next_title['min'] - company['prestige']:,} престижа")
    else:
        lines.append("\n👑 Достигнут высший титул престижа!")
    next_level = next((x for x in COMPANY_LEVELS if company["prestige"] < x["min"]), None)
    if next_level:
        lines.append(f"🎯 До уровня развития «{next_level['name']}»: {next_level['min'] - company['prestige']:,} престижа")
    return "\n".join(lines), branches, company, level

def company_keyboard(user_id):
    company = get_company(user_id)
    if not company:
        rows = [[InlineKeyboardButton(text="🏭 Создать компанию", callback_data="biz_create")],
                [InlineKeyboardButton(text="⬅️ В меню", callback_data="home")]]
        return InlineKeyboardMarkup(inline_keyboard=rows)
    rows = [
        [InlineKeyboardButton(text="🏬 Открыть филиал", callback_data="biz_branches")],
        [InlineKeyboardButton(text="💸 Собрать прибыль", callback_data="biz_collect")],
        [InlineKeyboardButton(text="✏️ Название компании", callback_data="biz_rename")],
        [InlineKeyboardButton(text="🔄 Сменить специализацию", callback_data="biz_change")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="home")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)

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

class CompanySetup(StatesGroup):
    waiting_for_company_name = State()
    waiting_for_new_company_name = State()

class AdminSetup(StatesGroup):
    waiting_for_cash_amount = State()

class AuctionSetup(StatesGroup):
    waiting_for_bid = State()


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
        CREATE TABLE IF NOT EXISTS admin_transactions (
            id BIGSERIAL PRIMARY KEY,
            admin_id BIGINT NOT NULL,
            target_user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            amount BIGINT NOT NULL CHECK (amount > 0),
            created_at BIGINT NOT NULL
        )""")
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
        con.execute("""
        CREATE TABLE IF NOT EXISTS player_companies (
            user_id BIGINT PRIMARY KEY REFERENCES players(user_id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            industry TEXT NOT NULL,
            created_at BIGINT NOT NULL,
            prestige BIGINT NOT NULL DEFAULT 0,
            reputation INTEGER NOT NULL DEFAULT 100,
            total_revenue BIGINT NOT NULL DEFAULT 0,
            total_expenses BIGINT NOT NULL DEFAULT 0,
            total_invested BIGINT NOT NULL DEFAULT 0,
            specialization_changes INTEGER NOT NULL DEFAULT 0
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS company_branches (
            id BIGSERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL REFERENCES player_companies(user_id) ON DELETE CASCADE,
            branch_type TEXT NOT NULL,
            branch_name TEXT NOT NULL,
            purchase_cost BIGINT NOT NULL,
            hourly_revenue BIGINT NOT NULL,
            hourly_expense BIGINT NOT NULL,
            last_collect BIGINT NOT NULL,
            created_at BIGINT NOT NULL
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS player_properties (
            id BIGSERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            item_id TEXT NOT NULL,
            purchased_at BIGINT NOT NULL,
            purchase_price BIGINT NOT NULL DEFAULT 0,
            last_collect BIGINT NOT NULL,
            maintenance_debt BIGINT NOT NULL DEFAULT 0,
            UNIQUE(user_id, item_id)
        )""")
        con.execute("ALTER TABLE player_properties ADD COLUMN IF NOT EXISTS purchase_price BIGINT NOT NULL DEFAULT 0")
        con.execute("""
        CREATE TABLE IF NOT EXISTS property_auctions (
            id BIGSERIAL PRIMARY KEY,
            item_id TEXT NOT NULL,
            start_bid BIGINT NOT NULL,
            highest_bid BIGINT NOT NULL DEFAULT 0,
            highest_bidder BIGINT REFERENCES players(user_id) ON DELETE SET NULL,
            created_at BIGINT NOT NULL,
            ends_at BIGINT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active'
        )""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_property_auctions_active ON property_auctions(status, ends_at)")
        # Migrate existing kiosk owners into a retail company without deleting their legacy record.
        con.execute("""
            INSERT INTO player_companies(user_id,name,industry,created_at,prestige,total_invested)
            SELECT b.user_id,'Моя компания','retail',b.bought_at,250,3000
            FROM businesses b
            WHERE b.business_id='kiosk'
            ON CONFLICT(user_id) DO NOTHING
        """)
        con.execute("""
            INSERT INTO company_branches(user_id,branch_type,branch_name,purchase_cost,hourly_revenue,hourly_expense,last_collect,created_at)
            SELECT b.user_id,'kiosk','Киоск',3000,100,0,b.last_collect,b.bought_at
            FROM businesses b
            WHERE b.business_id='kiosk'
              AND EXISTS (SELECT 1 FROM player_companies c WHERE c.user_id=b.user_id AND c.industry='retail')
              AND NOT EXISTS (SELECT 1 FROM company_branches cb WHERE cb.user_id=b.user_id AND cb.branch_type='kiosk')
        """)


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
        kiosk = con.execute("SELECT 1 FROM company_branches WHERE user_id=%s AND branch_type='kiosk' UNION SELECT 1 FROM businesses WHERE user_id=%s AND business_id='kiosk' LIMIT 1", (user_id, user_id)).fetchone()
        company_exists = con.execute("SELECT 1 FROM player_companies WHERE user_id=%s", (user_id,)).fetchone()
    stats = {row["stat_key"]: row["stat_value"] for row in rows}
    return {
        "work_shifts": p.get("work_shifts", 0),
        "work_earnings": p.get("work_earnings", 0),
        "xp": p.get("xp", 0),
        "capital": p.get("cash", 0) + p.get("bank", 0),
        "bank_deposited": stats.get("bank_deposited", 0),
        "daily_claims": stats.get("daily_claims", 0),
        "kiosk_owned": 1 if kiosk else 0,
        "company_owned": 1 if company_exists else 0,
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
        [InlineKeyboardButton(text="🏡 Имущество и престиж", callback_data="estate")],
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
    owned_assets = get_owned_properties(p["user_id"])
    asset_value = sum(row.get("purchase_price", 0) for row in owned_assets)
    asset_prestige = sum(PROPERTY_ITEMS.get(row["item_id"], {}).get("prestige", 0) for row in owned_assets)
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
        f"💰 Общий капитал: <b>${p['cash'] + p['bank']:,}</b>\n"
        f"🏡 Стоимость имущества: <b>${asset_value:,}</b>\n"
        f"⭐ Престиж имущества: <b>{asset_prestige:,}</b>\n\n"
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


def is_admin(user_id):
    return bool(ADMIN_USER_ID) and str(user_id) == ADMIN_USER_ID


def admin_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💵 Выдать деньги себе", callback_data="admin:cash")],
        [InlineKeyboardButton(text="👛 Мой баланс", callback_data="admin:balance")],
        [InlineKeyboardButton(text="📊 Статистика игроков", callback_data="admin:stats")],
        [InlineKeyboardButton(text="📜 История выдач", callback_data="admin:history")],
        [InlineKeyboardButton(text="⬅️ Главное меню", callback_data="home")],
    ])


@router.message(Command("myid"))
async def show_my_telegram_id(message: Message):
    await message.answer(
        f"Твой Telegram ID: <code>{message.from_user.id}</code>\n"
        "Это числовой идентификатор аккаунта. Не публикуй его вместе с токеном бота или паролями."
    )


@router.message(Command("admin"), F.chat.type == "private")
async def open_admin_panel(message: Message, state):
    if not is_admin(message.from_user.id):
        await message.answer("⛔ Доступ запрещён.")
        return
    await state.clear()
    await message.answer("🔐 <b>Панель администратора Economy Life</b>\nВыбери действие:", reply_markup=admin_keyboard())


@router.callback_query(F.data.startswith("admin:"))
async def admin_actions(call: CallbackQuery, state):
    if not is_admin(call.from_user.id) or call.message.chat.type != "private":
        await call.answer("⛔ Доступ запрещён.", show_alert=True)
        return
    action = call.data.split(":", 1)[1]
    if action == "cash":
        await state.set_state(AdminSetup.waiting_for_cash_amount)
        await call.message.answer("💵 Введи сумму, которую нужно добавить на твой наличный баланс.\nДопустимо: целое число от $1 до $1 000 000 000.\nДля отмены отправь /cancel.")
    elif action == "balance":
        p = get_player(call.from_user)
        await call.message.answer(f"👛 <b>Твой баланс</b>\nНаличные: <b>${p['cash']:,}</b>\nВ банке: <b>${p['bank']:,}</b>\nВсего: <b>${p['cash'] + p['bank']:,}</b>", reply_markup=admin_keyboard())
    elif action == "stats":
        with connect() as con:
            row = con.execute("SELECT COUNT(*) AS players, COALESCE(SUM(cash),0) AS cash, COALESCE(SUM(bank),0) AS bank FROM players").fetchone()
        await call.message.answer(f"📊 <b>Статистика Economy Life</b>\nИгроков: <b>{row['players']:,}</b>\nНаличные у игроков: <b>${row['cash']:,}</b>\nДеньги в банках: <b>${row['bank']:,}</b>", reply_markup=admin_keyboard())
    elif action == "history":
        with connect() as con:
            rows = con.execute("SELECT amount, created_at FROM admin_transactions WHERE admin_id=%s ORDER BY id DESC LIMIT 10", (call.from_user.id,)).fetchall()
        if rows:
            lines = [f"• ${r['amount']:,} — {datetime.fromtimestamp(r['created_at']).strftime('%d.%m.%Y %H:%M')}" for r in rows]
            body = "\n".join(lines)
        else:
            body = "Операций пока нет."
        await call.message.answer("📜 <b>Последние выдачи денег</b>\n" + body, reply_markup=admin_keyboard())
    await call.answer()


@router.message(AdminSetup.waiting_for_cash_amount)
async def admin_add_cash(message: Message, state):
    if not is_admin(message.from_user.id) or message.chat.type != "private":
        await state.clear()
        await message.answer("⛔ Доступ запрещён.")
        return
    raw = (message.text or "").strip().replace(" ", "").replace(",", "")
    if not raw.isdigit() or not 1 <= int(raw) <= 1_000_000_000:
        await message.answer("Введи целое число от 1 до 1 000 000 000 или /cancel для отмены.")
        return
    amount = int(raw)
    now = int(time.time())
    # Lock the player row and record the grant in the same PostgreSQL transaction.
    with connect() as con:
        player = con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE", (message.from_user.id,)).fetchone()
        if player is None:
            get_player(message.from_user)
            player = con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE", (message.from_user.id,)).fetchone()
        con.execute("UPDATE players SET cash=cash+%s WHERE user_id=%s", (amount, message.from_user.id))
        con.execute("INSERT INTO admin_transactions(admin_id,target_user_id,amount,created_at) VALUES(%s,%s,%s,%s)", (message.from_user.id, message.from_user.id, amount, now))
        new_balance = player['cash'] + amount
    await state.clear()
    await message.answer(f"✅ Деньги добавлены.\nНачислено: <b>${amount:,}</b>\nНовый наличный баланс: <b>${new_balance:,}</b>", reply_markup=admin_keyboard())


@router.message(Command("cancel"), AdminSetup.waiting_for_cash_amount)
async def cancel_admin_action(message: Message, state):
    await state.clear()
    if is_admin(message.from_user.id):
        await message.answer("Операция отменена.", reply_markup=admin_keyboard())
    else:
        await message.answer("Операция отменена.")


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
    dashboard = company_dashboard(call.from_user.id)
    if not dashboard:
        await call.message.edit_text(
            "🏢 <b>Предпринимательство Economy Life</b>\n\n"
            "Создай собственную компанию, выбери отрасль и построй бизнес-империю.\n"
            "У каждого игрока может быть только одна компания.",
            reply_markup=company_keyboard(call.from_user.id)
        )
    else:
        text, _, _, _ = dashboard
        await call.message.edit_text(text, reply_markup=company_keyboard(call.from_user.id))
    await call.answer()


@router.callback_query(F.data == "biz_create")
async def biz_create(call: CallbackQuery):
    if get_company(call.from_user.id):
        await call.answer("У тебя уже есть компания.", show_alert=True)
        return
    player = get_player(call.from_user)
    if player["cash"] < COMPANY_CREATION_COST:
        await call.answer(f"Для создания компании нужно $50 000. Сейчас у тебя ${player['cash']:,}.", show_alert=True)
        return
    rows = [[InlineKeyboardButton(text=data["title"], callback_data=f"biz_ind:{key}")]
            for key, data in INDUSTRIES.items()]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="business")])
    await call.message.edit_text(
        "🏢 <b>Создание собственной компании</b>\n\n"
        "Владение компанией — привилегия опытных предпринимателей.\n"
        "💵 Стоимость регистрации: <b>$50 000</b>\n"
        f"👛 Твой наличный баланс: <b>${player['cash']:,}</b>\n\n"
        "Сумма будет списана после подтверждения названия и отрасли.\n"
        "Выбери специализацию компании:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("biz_ind:"))
async def biz_choose_industry(call: CallbackQuery, state):
    industry = call.data.split(":", 1)[1]
    if industry not in INDUSTRIES:
        await call.answer("Отрасль не найдена.", show_alert=True)
        return
    if get_company(call.from_user.id):
        await call.answer("Компания уже создана.", show_alert=True)
        return
    await state.update_data(company_industry=industry)
    await state.set_state(CompanySetup.waiting_for_company_name)
    await call.message.answer("✏️ Придумай название компании (от 3 до 32 символов).")
    await call.answer()


@router.message(CompanySetup.waiting_for_company_name)
async def biz_save_company(message: Message, state):
    name = (message.text or "").strip()
    if not 3 <= len(name) <= 32 or any(ord(ch) < 32 for ch in name):
        await message.answer("Название должно содержать от 3 до 32 символов. Попробуй ещё раз.")
        return
    data = await state.get_data()
    industry = data.get("company_industry")
    if industry not in INDUSTRIES:
        await state.clear()
        await message.answer("Выбор отрасли потерялся. Открой раздел бизнеса и попробуй снова.", reply_markup=keyboard())
        return
    now = int(time.time())
    created = False
    with connect() as con:
        # Lock the player's row so the registration fee cannot be bypassed by
        # repeated callbacks/messages or concurrent requests.
        player = con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE", (message.from_user.id,)).fetchone()
        existing = con.execute("SELECT 1 FROM player_companies WHERE user_id=%s", (message.from_user.id,)).fetchone()
        if existing:
            await state.clear()
            await message.answer("У тебя уже есть компания.", reply_markup=company_keyboard(message.from_user.id))
            return
        if not player or player["cash"] < COMPANY_CREATION_COST:
            balance = player["cash"] if player else 0
            await state.clear()
            await message.answer(
                f"❌ Для регистрации компании нужно <b>$50 000</b>.\n"
                f"Твой наличный баланс: <b>${balance:,}</b>.\n\n"
                "Накопи необходимый капитал и попробуй снова.",
                reply_markup=company_keyboard(message.from_user.id))
            return
        con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s", (COMPANY_CREATION_COST, message.from_user.id))
        con.execute("INSERT INTO player_companies(user_id,name,industry,created_at) VALUES(%s,%s,%s,%s)", (message.from_user.id, name, industry, now))
        created = True
    await state.clear()
    if not created:
        return
    unlocked = check_achievements(message.from_user.id)
    dashboard = company_dashboard(message.from_user.id)
    await message.answer(
        "🎉 <b>Компания зарегистрирована!</b>\n"
        "Списано за регистрацию: <b>$50 000</b>.\n"
        "Первая ступень — частное предприятие. Теперь можно открыть первый филиал.\n\n"
        + dashboard[0] + achievement_notice(unlocked),
        reply_markup=company_keyboard(message.from_user.id))


@router.callback_query(F.data == "biz_branches")
async def biz_branches(call: CallbackQuery):
    company = get_company(call.from_user.id)
    if not company:
        await call.answer("Сначала создай компанию.", show_alert=True)
        return
    industry = INDUSTRIES[company["industry"]]
    level = company_level(company["prestige"])
    with connect() as con:
        count = con.execute("SELECT COUNT(*) AS n FROM company_branches WHERE user_id=%s", (call.from_user.id,)).fetchone()["n"]
    rows = []
    for i, (code, title, cost, revenue, expense, prestige_gain) in enumerate(industry["branches"]):
        required_level = i
        if i > level:
            label = f"🔒 {title} — уровень {COMPANY_LEVELS[i]['name']}"
            callback = f"biz_locked:{i}"
        elif count >= COMPANY_LEVELS[level]["slots"]:
            label = f"⛔ {title} — лимит филиалов"
            callback = "biz_slots"
        else:
            label = f"{title} — ${cost:,}"
            callback = f"biz_buy:{code}"
        rows.append([InlineKeyboardButton(text=label, callback_data=callback)])
    rows.append([InlineKeyboardButton(text="⬅️ К компании", callback_data="business")])
    await call.message.edit_text(
        f"🏬 <b>Открытие филиала</b>\nОтрасль: {industry['title']}\nУровень: {COMPANY_LEVELS[level]['name']}\nФилиалов: {count}/{COMPANY_LEVELS[level]['slots']}\n\nДоход и расходы указаны за час. Выбери доступный филиал:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )
    await call.answer()


@router.callback_query(F.data.startswith("biz_locked:"))
async def biz_locked(call: CallbackQuery):
    level = int(call.data.split(":", 1)[1])
    await call.answer(f"Нужен уровень «{COMPANY_LEVELS[level]['name']}». Развивай компанию и набирай престиж.", show_alert=True)


@router.callback_query(F.data == "biz_slots")
async def biz_slots(call: CallbackQuery):
    await call.answer("Лимит филиалов достигнут. Повышай уровень компании.", show_alert=True)


@router.callback_query(F.data.startswith("biz_buy:"))
async def biz_buy(call: CallbackQuery):
    code = call.data.split(":", 1)[1]
    company = get_company(call.from_user.id)
    if not company:
        await call.answer("Сначала создай компанию.", show_alert=True)
        return
    item = next((x for x in INDUSTRIES[company["industry"]]["branches"] if x[0] == code), None)
    if not item:
        await call.answer("Этот филиал не относится к специализации компании.", show_alert=True)
        return
    _, title, cost, revenue, expense, prestige_gain = item
    level = company_level(company["prestige"])
    item_level = INDUSTRIES[company["industry"]]["branches"].index(item)
    with connect() as con:
        count = con.execute("SELECT COUNT(*) AS n FROM company_branches WHERE user_id=%s", (call.from_user.id,)).fetchone()["n"]
        player = con.execute("SELECT cash FROM players WHERE user_id=%s", (call.from_user.id,)).fetchone()
        if item_level > level:
            await call.answer("Этот филиал пока закрыт по уровню компании.", show_alert=True)
            return
        if count >= COMPANY_LEVELS[level]["slots"]:
            await call.answer("Достигнут лимит филиалов.", show_alert=True)
            return
        if player["cash"] < cost:
            await call.answer(f"Не хватает ${cost - player['cash']:,} наличными.", show_alert=True)
            return
        now = int(time.time())
        con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s", (cost, call.from_user.id))
        con.execute("INSERT INTO company_branches(user_id,branch_type,branch_name,purchase_cost,hourly_revenue,hourly_expense,last_collect,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)", (call.from_user.id, code, title, cost, revenue, expense, now, now))
        con.execute("UPDATE player_companies SET total_invested=total_invested+%s, prestige=prestige+%s, reputation=LEAST(100,reputation+1) WHERE user_id=%s", (cost, prestige_gain, call.from_user.id))
    dashboard = company_dashboard(call.from_user.id)
    await call.message.edit_text(f"✅ <b>Филиал открыт: {title}</b>\nСтоимость: ${cost:,}\nВыручка: ${revenue:,}/час\nРасходы: ${expense:,}/час\nЧистый доход: ${revenue-expense:,}/час\n\n" + dashboard[0], reply_markup=company_keyboard(call.from_user.id))
    await call.answer("Филиал успешно открыт!")


@router.callback_query(F.data == "biz_collect")
async def biz_collect(call: CallbackQuery):
    now = int(time.time())
    with connect() as con:
        branches = con.execute("SELECT * FROM company_branches WHERE user_id=%s ORDER BY id", (call.from_user.id,)).fetchall()
        if not branches:
            await call.answer("У компании пока нет филиалов.", show_alert=True)
            return
        total_revenue = total_expenses = 0
        for branch in branches:
            hours = min(max(0, now - branch["last_collect"]), 24 * 3600) // 3600
            if hours <= 0:
                continue
            total_revenue += hours * branch["hourly_revenue"]
            total_expenses += hours * branch["hourly_expense"]
            con.execute("UPDATE company_branches SET last_collect=%s WHERE id=%s", (now, branch["id"]))
        profit = total_revenue - total_expenses
        if total_revenue == 0:
            await call.answer("Доход пока не накопился. Загляни позже.", show_alert=True)
            return
        con.execute("UPDATE player_companies SET total_revenue=total_revenue+%s,total_expenses=total_expenses+%s,prestige=prestige+%s,reputation=LEAST(100,reputation+%s) WHERE user_id=%s", (total_revenue, total_expenses, max(0, profit // 1000), max(0, profit // 10000), call.from_user.id))
        if profit > 0:
            con.execute("UPDATE players SET cash=cash+%s WHERE user_id=%s", (profit, call.from_user.id))
    if profit > 0:
        add_stat(call.from_user.id, "business_income", profit)
        unlocked = check_achievements(call.from_user.id)
    else:
        unlocked = []
    dashboard = company_dashboard(call.from_user.id)
    result = f"💸 <b>Финансовый отчёт</b>\nВыручка: ${total_revenue:,}\nРасходы: ${total_expenses:,}\nЧистая прибыль: <b>${profit:,}</b>"
    if profit > 0:
        result += "\nПрибыль зачислена на твой баланс."
    else:
        result += "\nВ этот период расходы превысили выручку. Убыток учтён в статистике компании."
    await call.message.edit_text(result + "\n\n" + dashboard[0] + achievement_notice(unlocked), reply_markup=company_keyboard(call.from_user.id))
    await call.answer("Финансовый отчёт готов.")


@router.callback_query(F.data == "biz_rename")
async def biz_rename(call: CallbackQuery, state):
    if not get_company(call.from_user.id):
        await call.answer("Сначала создай компанию.", show_alert=True)
        return
    await state.set_state(CompanySetup.waiting_for_new_company_name)
    await call.message.answer("✏️ Отправь новое название компании (от 3 до 32 символов).")
    await call.answer()


@router.message(CompanySetup.waiting_for_new_company_name)
async def biz_save_new_name(message: Message, state):
    name = (message.text or "").strip()
    if not 3 <= len(name) <= 32 or any(ord(ch) < 32 for ch in name):
        await message.answer("Название должно содержать от 3 до 32 символов. Попробуй ещё раз.")
        return
    with connect() as con:
        con.execute("UPDATE player_companies SET name=%s WHERE user_id=%s", (name, message.from_user.id))
    await state.clear()
    dashboard = company_dashboard(message.from_user.id)
    await message.answer("✅ Название компании обновлено.\n\n" + dashboard[0], reply_markup=company_keyboard(message.from_user.id))


@router.callback_query(F.data == "biz_change")
async def biz_change(call: CallbackQuery):
    company = get_company(call.from_user.id)
    if not company:
        await call.answer("Сначала создай компанию.", show_alert=True)
        return
    level = company_level(company["prestige"])
    cost = SPECIALIZATION_CHANGE_COSTS[level]
    rows = [[InlineKeyboardButton(text=data["title"], callback_data=f"biz_change_to:{key}")]
            for key, data in INDUSTRIES.items() if key != company["industry"]]
    rows.append([InlineKeyboardButton(text="⬅️ К компании", callback_data="business")])
    await call.message.edit_text(
        f"🔄 <b>Смена специализации</b>\nТекущая отрасль: {INDUSTRIES[company['industry']]['title']}\nСтоимость: <b>${cost:,}</b>\nПотеря репутации: <b>20%</b>\n\nСтарые филиалы будут закрыты. Капитализация и финансовая история компании сохранятся. Выбери новую отрасль:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
    )
    await call.answer()


@router.callback_query(F.data.startswith("biz_change_to:"))
async def biz_change_to(call: CallbackQuery):
    new_industry = call.data.split(":", 1)[1]
    company = get_company(call.from_user.id)
    if not company or new_industry not in INDUSTRIES or new_industry == company["industry"]:
        await call.answer("Невозможно сменить специализацию.", show_alert=True)
        return
    level = company_level(company["prestige"])
    cost = SPECIALIZATION_CHANGE_COSTS[level]
    p = get_player(call.from_user)
    if p["cash"] < cost:
        await call.answer(f"Не хватает ${cost - p['cash']:,} наличными.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Подтвердить смену", callback_data=f"biz_confirm:{new_industry}")],
        [InlineKeyboardButton(text="⬅️ Отмена", callback_data="biz_change")]
    ])
    await call.message.edit_text(
        f"⚠️ <b>Подтверждение реорганизации</b>\nНовая отрасль: {INDUSTRIES[new_industry]['title']}\nСтоимость: <b>${cost:,}</b>\nРепутация: {company['reputation']} → {int(company['reputation'] * 0.8)}\n\nВсе действующие филиалы будут закрыты. Капитализация, престиж и финансовая история останутся.",
        reply_markup=kb
    )
    await call.answer()


@router.callback_query(F.data.startswith("biz_confirm:"))
async def biz_confirm_change(call: CallbackQuery):
    new_industry = call.data.split(":", 1)[1]
    company = get_company(call.from_user.id)
    if not company or new_industry not in INDUSTRIES or new_industry == company["industry"]:
        await call.answer("Невозможно выполнить смену специализации.", show_alert=True)
        return
    level = company_level(company["prestige"])
    cost = SPECIALIZATION_CHANGE_COSTS[level]
    with connect() as con:
        player = con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE", (call.from_user.id,)).fetchone()
        if not player or player["cash"] < cost:
            await call.answer(f"Не хватает ${cost - (player['cash'] if player else 0):,} наличными.", show_alert=True)
            return
        con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s", (cost, call.from_user.id))
        con.execute("DELETE FROM company_branches WHERE user_id=%s", (call.from_user.id,))
        con.execute("UPDATE player_companies SET industry=%s,reputation=GREATEST(0,FLOOR(reputation*0.8)::int),specialization_changes=specialization_changes+1 WHERE user_id=%s", (new_industry, call.from_user.id))
    dashboard = company_dashboard(call.from_user.id)
    await call.message.edit_text("✅ <b>Специализация успешно изменена!</b>\nВсе старые филиалы закрыты, история и капитализация сохранены.\n\n" + dashboard[0], reply_markup=company_keyboard(call.from_user.id))
    await call.answer("Реорганизация завершена.")



@router.callback_query(F.data == "estate")
async def estate_home(call: CallbackQuery):
    rows = get_owned_properties(call.from_user.id)
    gross_rent = sum(PROPERTY_ITEMS.get(r["item_id"], {}).get("rent", 0) for r in rows)
    upkeep = sum(PROPERTY_ITEMS.get(r["item_id"], {}).get("upkeep", 0) for r in rows)
    await call.message.edit_text(
        "🏡 <b>ИМУЩЕСТВО ECONOMY LIFE</b>\n\n"
        "Покупай недвижимость, транспорт и предметы роскоши. Владение приносит престиж и открывает тематические возможности.\n\n"
        f"Объектов: <b>{len(rows)}</b>\nАренда: <b>${gross_rent:,}/час</b>\nСодержание: <b>${upkeep:,}/час</b>",
        reply_markup=property_keyboard())
    await call.answer()


@router.callback_query(F.data.startswith("estate_cat:"))
async def estate_category(call: CallbackQuery):
    category_id = call.data.split(":", 1)[1]
    category = PROPERTY_CATEGORIES.get(category_id)
    if not category:
        await call.answer("Категория не найдена.", show_alert=True)
        return
    with connect() as con:
        owned_rows = con.execute("SELECT item_id FROM player_properties WHERE user_id=%s", (call.from_user.id,)).fetchall()
    owned = {r["item_id"] for r in owned_rows}
    lines = [f"<b>{category['title']}</b>", ""]
    buttons = []
    for item in category["items"]:
        if item.get("exclusive"):
            lines.append(f"🔒 <b>{item['name']}</b> — только через аукцион")
            continue
        status = "✅ Уже в коллекции" if item["id"] in owned else f"💵 ${item['price']:,}"
        lines.append(f"<b>{item['name']}</b>\n{status} · ⭐ {item['prestige']:,} престижа")
        if item["rent"]:
            lines.append(f"Аренда ${item['rent']:,}/ч · содержание ${item['upkeep']:,}/ч")
        elif item["upkeep"]:
            lines.append(f"Содержание ${item['upkeep']:,}/ч")
        lines.append(f"🎁 {item['bonus']}")
        if item["id"] not in owned:
            buttons.append([InlineKeyboardButton(text=f"Купить за ${item['price']:,}: {item['name']}", callback_data=f"estate_buy:{item['id']}")])
        lines.append("")
    buttons.append([InlineKeyboardButton(text="⬅️ К имуществу", callback_data="estate")])
    await call.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await call.answer()


@router.callback_query(F.data.startswith("estate_buy:"))
async def estate_buy(call: CallbackQuery):
    item_id = call.data.split(":", 1)[1]
    item = PROPERTY_ITEMS.get(item_id)
    if not item or item.get("exclusive"):
        await call.answer("Этот предмет доступен только на аукционе.", show_alert=True)
        return
    now = int(time.time())
    with connect() as con:
        player = con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE", (call.from_user.id,)).fetchone()
        if con.execute("SELECT 1 FROM player_properties WHERE user_id=%s AND item_id=%s", (call.from_user.id, item_id)).fetchone():
            await call.answer("Этот предмет уже есть в твоей коллекции.", show_alert=True)
            return
        if not player or player["cash"] < item["price"]:
            await call.answer(f"Не хватает ${item['price'] - (player['cash'] if player else 0):,}.", show_alert=True)
            return
        con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s", (item["price"], call.from_user.id))
        con.execute("INSERT INTO player_properties(user_id,item_id,purchased_at,purchase_price,last_collect) VALUES(%s,%s,%s,%s,%s)", (call.from_user.id, item_id, now, item["price"], now))
    p = get_player(call.from_user)
    await call.message.edit_text(
        f"✅ <b>Покупка совершена!</b>\n{item['name']}\nСтоимость: ${item['price']:,}\nПрестиж: +{item['prestige']:,}\nВозможность: {item['bonus']}\nНаличные: ${p['cash']:,}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏡 К имуществу", callback_data="estate")]]))
    await call.answer("Предмет добавлен в коллекцию.")


@router.callback_query(F.data == "estate_collection")
async def estate_collection(call: CallbackQuery):
    rows = get_owned_properties(call.from_user.id)
    buttons = []
    for row in rows:
        item = PROPERTY_ITEMS.get(row["item_id"], {})
        if item:
            buttons.append([InlineKeyboardButton(text=f"Продать: {item['name']} (70%)", callback_data=f"estate_sell:{item['id']}")])
    buttons.append([InlineKeyboardButton(text="⬅️ К имуществу", callback_data="estate")])
    await call.message.edit_text(property_collection_text(call.from_user.id), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await call.answer()


@router.callback_query(F.data.startswith("estate_sell:"))
async def estate_sell(call: CallbackQuery):
    item_id = call.data.split(":", 1)[1]
    item = PROPERTY_ITEMS.get(item_id)
    if not item:
        await call.answer("Предмет не найден.", show_alert=True)
        return
    with connect() as con:
        owned = con.execute("SELECT id,purchase_price FROM player_properties WHERE user_id=%s AND item_id=%s FOR UPDATE", (call.from_user.id, item_id)).fetchone()
        if not owned:
            await call.answer("Предмет уже отсутствует в коллекции.", show_alert=True)
            return
        refund = owned["purchase_price"] * 70 // 100
        con.execute("DELETE FROM player_properties WHERE id=%s", (owned["id"],))
        con.execute("UPDATE players SET cash=cash+%s WHERE user_id=%s", (refund, call.from_user.id))
    await call.message.edit_text(f"Продан предмет: <b>{item['name']}</b>\nВозвращено: <b>${refund:,}</b>\nНачисляемый им престиж больше не учитывается.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏆 Моя коллекция", callback_data="estate_collection")]]))
    await call.answer("Продажа завершена.")


@router.callback_query(F.data == "estate_collect")
async def estate_collect(call: CallbackQuery):
    now = int(time.time())
    gross_total = upkeep_total = hours_total = 0
    with connect() as con:
        rows = con.execute("SELECT * FROM player_properties WHERE user_id=%s ORDER BY id FOR UPDATE", (call.from_user.id,)).fetchall()
        if not rows:
            await call.answer("У тебя пока нет имущества.", show_alert=True)
            return
        for row in rows:
            item = PROPERTY_ITEMS.get(row["item_id"], {})
            hours = min(max(0, now - row["last_collect"]), 24 * 3600) // 3600
            if hours <= 0:
                continue
            gross = item.get("rent", 0) * hours
            upkeep = item.get("upkeep", 0) * hours
            gross_total += gross
            upkeep_total += upkeep
            hours_total = max(hours_total, hours)
            debt = row["maintenance_debt"] + upkeep
            net = gross - debt
            if net >= 0:
                con.execute("UPDATE player_properties SET last_collect=%s,maintenance_debt=0 WHERE id=%s", (now, row["id"]))
                if net:
                    con.execute("UPDATE players SET cash=cash+%s WHERE user_id=%s", (net, call.from_user.id))
            else:
                player = con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE", (call.from_user.id,)).fetchone()
                paid = min(player["cash"], -net)
                con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s", (paid, call.from_user.id))
                con.execute("UPDATE player_properties SET last_collect=%s,maintenance_debt=%s WHERE id=%s", (now, -net-paid, row["id"]))
    p = get_player(call.from_user)
    await call.message.edit_text(
        "💵 <b>Отчёт по имуществу</b>\n"
        f"Арендная выручка: ${gross_total:,}\nСодержание: ${upkeep_total:,}\n"
        f"Период: до {hours_total} ч.\nТекущие наличные: <b>${p['cash']:,}</b>\n\n"
        "Если расходы превышают доход, остаток становится долгом по содержанию. Пока долг не погашен, бонусы объекта приостановлены.",
        reply_markup=property_keyboard())
    await call.answer("Расчёт имущества выполнен.")


@router.callback_query(F.data == "estate_auction")
async def estate_auction(call: CallbackQuery):
    text, kb = auction_text_and_keyboard()
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("estate_bid:"))
async def estate_bid_start(call: CallbackQuery, state):
    try:
        auction_id = int(call.data.split(":", 1)[1])
    except ValueError:
        await call.answer("Некорректный лот.", show_alert=True)
        return
    refresh_property_auctions()
    with connect() as con:
        auction = con.execute("SELECT * FROM property_auctions WHERE id=%s AND status='active'", (auction_id,)).fetchone()
    if not auction or auction["ends_at"] <= int(time.time()):
        await call.answer("Аукцион уже завершён.", show_alert=True)
        return
    if con_has_property(call.from_user.id, auction["item_id"]):
        await call.answer("У тебя уже есть этот предмет.", show_alert=True)
        return
    minimum = max(auction["start_bid"], auction["highest_bid"] + max(1000, auction["start_bid"] // 20))
    await state.update_data(auction_id=auction_id, minimum_bid=minimum)
    await state.set_state(AuctionSetup.waiting_for_bid)
    await call.message.answer(f"Введи ставку целым числом. Минимальная ставка: <b>${minimum:,}</b>.\nСумма спишется сразу; при перебивании ставки деньги вернутся. Для отмены — /cancel.")
    await call.answer()


def con_has_property(user_id, item_id):
    with connect() as con:
        return con.execute("SELECT 1 FROM player_properties WHERE user_id=%s AND item_id=%s", (user_id, item_id)).fetchone() is not None


@router.message(AuctionSetup.waiting_for_bid)
async def estate_bid_submit(message: Message, state):
    if not (message.text or "").strip().isdigit():
        await message.answer("Отправь ставку целым числом или /cancel для отмены.")
        return
    amount = int(message.text.strip())
    data = await state.get_data()
    auction_id = data.get("auction_id")
    now = int(time.time())
    with connect() as con:
        auction = con.execute("SELECT * FROM property_auctions WHERE id=%s FOR UPDATE", (auction_id,)).fetchone()
        if not auction or auction["status"] != "active" or auction["ends_at"] <= now:
            await state.clear()
            await message.answer("Аукцион уже завершён.")
            return
        minimum = max(auction["start_bid"], auction["highest_bid"] + max(1000, auction["start_bid"] // 20))
        if amount < minimum:
            await message.answer(f"Ставка должна быть не меньше ${minimum:,}.")
            return
        if auction["highest_bidder"] == message.from_user.id:
            await message.answer("Ты уже лидер торгов. Дождись завершения или повышения чужой ставки.")
            return
        player = con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE", (message.from_user.id,)).fetchone()
        if not player or player["cash"] < amount:
            await message.answer(f"Недостаточно наличных. Нужно ${amount:,}.")
            return
        if con.execute("SELECT 1 FROM player_properties WHERE user_id=%s AND item_id=%s", (message.from_user.id, auction["item_id"])).fetchone():
            await state.clear()
            await message.answer("Этот предмет уже есть в твоей коллекции.")
            return
        con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s", (amount, message.from_user.id))
        if auction["highest_bidder"]:
            con.execute("UPDATE players SET cash=cash+%s WHERE user_id=%s", (auction["highest_bid"], auction["highest_bidder"]))
        con.execute("UPDATE property_auctions SET highest_bid=%s,highest_bidder=%s WHERE id=%s", (amount, message.from_user.id, auction_id))
        item_name = PROPERTY_ITEMS[auction["item_id"]]["name"]
    await state.clear()
    await message.answer(f"🔨 Твоя ставка принята: <b>${amount:,}</b> за предмет «{item_name}». Если тебя перебьют, сумма вернётся на баланс. Результат — после окончания торгов.", reply_markup=property_keyboard())


@router.message(Command("cancel"), AuctionSetup.waiting_for_bid)
async def cancel_auction_bid(message: Message, state):
    await state.clear()
    await message.answer("Ввод ставки отменён. Если ставка уже была сделана, она остаётся активной до перебивания или завершения аукциона.", reply_markup=property_keyboard())


@router.callback_query(F.data == "help")
async def help_cb(call: CallbackQuery):
    await call.message.edit_text(
        "ℹ️ <b>Как играть</b>\n"
        "• Работа приносит деньги и опыт. Перерыв зависит от категории: 3, 5, 15 или 30 минут.\n"
        "• Новые профессии открываются за накопленный опыт.\n"
        "• Ежедневная награда — $750 раз в 24 часа.\n"
        "• Деньги можно хранить в банке.\n"
        "• Создай одну компанию и выбери одну из 8 отраслей.\n"
        "• Открывай филиалы, собирай чистую прибыль и повышай престиж компании.\n"
        "• Уровни компании: частное предприятие, компания, холдинг и корпорация.\n"
        "• Сменить специализацию можно за $50 000–$5 000 000 с потерей 20% репутации.\n"
        "• Покупай недвижимость, транспорт и предметы роскоши, собирай престиж и открывай тематические возможности.\n"
        "• Недвижимость приносит аренду; имущество требует содержания. Редкие предметы можно выиграть на аукционе.\n"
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
    log.info("Database initialized: PostgreSQL (career, achievements, companies enabled)")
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
