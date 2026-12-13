import os
import asyncio
import time
import logging
import html
import random
from decimal import Decimal, InvalidOperation, ROUND_DOWN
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
        public = ipo_public_row(con,user_id)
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
    if public:
        lines.insert(3,f"📈 Публичная компания · бюджет ${public['treasury']:,}")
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
        [InlineKeyboardButton(text="📈 Подготовка к IPO", callback_data="ipo_status")],
        [InlineKeyboardButton(text="🏬 Открыть филиал", callback_data="biz_branches")],
        [InlineKeyboardButton(text="💸 Собрать прибыль", callback_data="biz_collect")],
        [InlineKeyboardButton(text="✏️ Название компании", callback_data="biz_rename")],
        [InlineKeyboardButton(text="🔄 Сменить специализацию", callback_data="biz_change")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="home")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)

BANK_INVESTMENT_PRODUCTS = {
    "bonds": {"title": "Государственные облигации", "days": 7, "rate": 3, "min_xp": 0},
    "fund": {"title": "Инвестиционный фонд", "days": 14, "rate": 8, "min_xp": 700},
    "venture": {"title": "Венчурный проект", "days": 30, "rate": 20, "min_xp": 3000},
}
BANK_LOAN_PRODUCTS = {
    "small": {"title": "Стартовый кредит", "principal": 10000, "total": 11000, "days": 7, "min_xp": 0},
    "medium": {"title": "Персональный кредит", "principal": 50000, "total": 57500, "days": 14, "min_xp": 700},
    "large": {"title": "Крупный кредит", "principal": 100000, "total": 120000, "days": 21, "min_xp": 3000},
}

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

class BankInvestmentSetup(StatesGroup):
    waiting_for_amount = State()

class BankRepaymentSetup(StatesGroup):
    waiting_for_amount = State()

class CryptoAmountSetup(StatesGroup):
    waiting_for_amount = State()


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
        # Banking expansion: active loans, fixed-term investments and audit history.
        con.execute("""
        CREATE TABLE IF NOT EXISTS bank_loans (
            id BIGSERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            principal BIGINT NOT NULL CHECK (principal > 0),
            total_due BIGINT NOT NULL CHECK (total_due >= principal),
            paid BIGINT NOT NULL DEFAULT 0,
            issued_at BIGINT NOT NULL,
            due_at BIGINT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            late_fee BIGINT NOT NULL DEFAULT 0
        )""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_bank_loans_user_status ON bank_loans(user_id,status)")
        con.execute("""
        CREATE TABLE IF NOT EXISTS bank_investments (
            id BIGSERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            product_id TEXT NOT NULL,
            principal BIGINT NOT NULL CHECK (principal > 0),
            payout BIGINT NOT NULL CHECK (payout >= principal),
            created_at BIGINT NOT NULL,
            matures_at BIGINT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active'
        )""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_bank_investments_user_status ON bank_investments(user_id,status,matures_at)")
        # Virtual cryptocurrency wallets and mining rigs.
        con.execute("""
        CREATE TABLE IF NOT EXISTS crypto_wallets (
            user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            coin_id TEXT NOT NULL,
            amount NUMERIC(24,8) NOT NULL DEFAULT 0 CHECK (amount >= 0),
            PRIMARY KEY(user_id, coin_id)
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS crypto_miners (
            user_id BIGINT PRIMARY KEY REFERENCES players(user_id) ON DELETE CASCADE,
            coin_id TEXT NOT NULL DEFAULT 'btc',
            level INTEGER NOT NULL DEFAULT 1,
            last_claim BIGINT NOT NULL DEFAULT 0
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS crypto_rigs (
            user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            rig_id TEXT NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
            PRIMARY KEY(user_id, rig_id)
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS crypto_transactions (
            id BIGSERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            coin_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            amount NUMERIC(24,8) NOT NULL,
            usd_value BIGINT NOT NULL,
            created_at BIGINT NOT NULL
        )""")
        con.execute("""
        CREATE TABLE IF NOT EXISTS bank_transactions (
            id BIGSERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            amount BIGINT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_at BIGINT NOT NULL
        )""")

        exchange_init_db(con)
        ipo_init_db(con)
        gov_init(con)
        solvency_init(con)
        report_init(con)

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
        [InlineKeyboardButton(text="💳 Кредиты", callback_data="bank_loans"),
         InlineKeyboardButton(text="📈 Инвестиции", callback_data="bank_invest")],
        [InlineKeyboardButton(text="📋 Мои обязательства", callback_data="bank_overview")],
        [InlineKeyboardButton(text="₿ Криптовалюты и майнинг", callback_data="crypto")],
        [InlineKeyboardButton(text="📊 Фондовая биржа", callback_data="exchange")],
        [InlineKeyboardButton(text="📜 История операций", callback_data="bank_history")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="home")]
    ])
    await call.message.edit_text(
        f"🏦 <b>Economy Life Bank</b>\nНаличные: ${p['cash']:,}\nНа счёте: ${p['bank']:,}\n\n"
        "Здесь можно брать игровые кредиты и вкладывать свободные средства в срочные инвестиционные продукты.\n"
        "Все ставки и доходность — внутриигровые и фиксированные.",
        reply_markup=kb
    )
    await call.answer()


def bank_main_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Кредиты", callback_data="bank_loans"),
         InlineKeyboardButton(text="📈 Инвестиции", callback_data="bank_invest")],
        [InlineKeyboardButton(text="📋 Мои обязательства", callback_data="bank_overview")],
        [InlineKeyboardButton(text="₿ Криптовалюты и майнинг", callback_data="crypto")],
        [InlineKeyboardButton(text="📊 Фондовая биржа", callback_data="exchange")],
        [InlineKeyboardButton(text="📜 История операций", callback_data="bank_history")],
        [InlineKeyboardButton(text="⬅️ В банк", callback_data="bank")]
    ])


# All crypto assets below are fictional in-game currencies with fixed game prices.
CRYPTO_COINS = {
    "btc": {"name": "Bitcoim", "ticker": "BTCM", "price": 42000, "mine_hour": Decimal("0.00002000")},
    "eth": {"name": "Etherevm", "ticker": "ETHV", "price": 2200, "mine_hour": Decimal("0.00040000")},
    "sol": {"name": "Solanax", "ticker": "SOLX", "price": 95, "mine_hour": Decimal("0.00900000")},
    "doge": {"name": "DogeCoinz", "ticker": "DOGZ", "price": 0.15, "mine_hour": Decimal("5.00000000")},
    "xrp": {"name": "Ripplix", "ticker": "RIPX", "price": 0.60, "mine_hour": Decimal("1.20000000")},
    "ltc": {"name": "Litecoim", "ticker": "LTCM", "price": 72, "mine_hour": Decimal("0.01500000")},
}

# Mining devices: power is a multiplier of the selected coin's base hourly yield.
CRYPTO_RIGS = {
    "starter": {"name": "HomeHash Mini", "price": 10000, "power": Decimal("1.0"), "description": "Тихий домашний аппарат"},
    "basic": {"name": "HashBox S1", "price": 25000, "power": Decimal("1.5"), "description": "Начальный ASIC"},
    "standard": {"name": "BitForge M3", "price": 75000, "power": Decimal("5"), "description": "Производительная установка"},
    "pro": {"name": "Cryptex X7", "price": 200000, "power": Decimal("15"), "description": "Профессиональный майнер"},
    "industrial": {"name": "MegaHash R12", "price": 650000, "power": Decimal("50"), "description": "Промышленная мощность"},
    "quantum": {"name": "QuantumCore Z", "price": 2000000, "power": Decimal("180"), "description": "Элитный майнинг-комплекс"},
}

def crypto_rig_power(con, user_id):
    rows = con.execute("SELECT rig_id, quantity FROM crypto_rigs WHERE user_id=%s", (user_id,)).fetchall()
    return sum((CRYPTO_RIGS.get(r["rig_id"], {}).get("power", Decimal("0")) * int(r["quantity"]) for r in rows), Decimal("0"))

def crypto_price(coin_id):
    return Decimal(str(CRYPTO_COINS[coin_id]["price"]))


def crypto_settle_pending(con, user_id, miner, now):
    """Settle mining accrued under the old settings before changing equipment/settings."""
    elapsed = min(max(0, now - int(miner["last_claim"])), 86400)
    coin_id = miner["coin_id"]
    power = crypto_rig_power(con, user_id)
    reward = (CRYPTO_COINS[coin_id]["mine_hour"] * Decimal(int(miner["level"]))
              * power * Decimal(elapsed) / Decimal(3600))
    if reward > 0:
        con.execute(
            "INSERT INTO crypto_wallets(user_id,coin_id,amount) VALUES(%s,%s,%s) "
            "ON CONFLICT(user_id,coin_id) DO UPDATE SET amount=crypto_wallets.amount+EXCLUDED.amount",
            (user_id, coin_id, reward),
        )
        con.execute(
            "INSERT INTO crypto_transactions(user_id,coin_id,kind,amount,usd_value,created_at) VALUES(%s,%s,'mining',%s,%s,%s)",
            (user_id, coin_id, reward, int(reward * crypto_price(coin_id)), now),
        )
    con.execute("UPDATE crypto_miners SET last_claim=%s WHERE user_id=%s", (now, user_id))
    return reward, coin_id

def crypto_main_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛒 Купить", callback_data="crypto_trade:buy"), InlineKeyboardButton(text="💵 Продать", callback_data="crypto_trade:sell")],
        [InlineKeyboardButton(text="⛏️ Майнинг", callback_data="crypto_mining")],
        [InlineKeyboardButton(text="👛 Мой криптокошелёк", callback_data="crypto_wallet")],
        [InlineKeyboardButton(text="⬅️ В банк", callback_data="bank")]
    ])

@router.callback_query(F.data == "crypto")
async def crypto_home(call: CallbackQuery):
    p = get_player(call.from_user)
    lines = ["₿ <b>Economy Life Crypto</b>", f"Наличные: ${p['cash']:,} | Банк: ${p['bank']:,}", "", "<b>Игровой рынок</b>"]
    for c in CRYPTO_COINS.values():
        lines.append(f"• {c['name']} ({c['ticker']}) — ${c['price']:,.2f}")
    lines.append("\nКурсы фиксированы правилами игры. Это виртуальные активы, не реальные криптовалюты.")
    await call.message.edit_text("\n".join(lines), reply_markup=crypto_main_keyboard())
    await call.answer()

@router.callback_query(F.data.startswith("crypto_trade:"))
async def crypto_trade_start(call: CallbackQuery, state):
    action = call.data.split(":",1)[1]
    if action not in ("buy", "sell"):
        await call.answer("Операция недоступна.", show_alert=True); return
    rows = [[InlineKeyboardButton(text=f"{c['name']} ({c['ticker']})", callback_data=f"crypto_coin:{action}:{key}")] for key,c in CRYPTO_COINS.items()]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="crypto")])
    await call.message.edit_text("Выбери игровую монету:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()

@router.callback_query(F.data.startswith("crypto_coin:"))
async def crypto_coin_choose(call: CallbackQuery, state):
    _, action, coin_id = call.data.split(":")
    if coin_id not in CRYPTO_COINS or action not in ("buy", "sell"):
        await call.answer("Монета не найдена.", show_alert=True); return
    await state.set_state(CryptoAmountSetup.waiting_for_amount)
    await state.update_data(crypto_action=action, crypto_coin=coin_id)
    coin=CRYPTO_COINS[coin_id]
    await call.message.answer(f"{ 'Покупка' if action=='buy' else 'Продажа' }: {coin['name']} ({coin['ticker']})\nИгровая цена: ${coin['price']:,.2f} за 1 монету.\nВведи количество монет (можно дробное, до 8 знаков). Для отмены — /cancel.")
    await call.answer()

@router.message(CryptoAmountSetup.waiting_for_amount)
async def crypto_trade_amount(message: Message, state):
    raw=(message.text or "").strip().replace(" ","").replace(",",".")
    try:
        amount=Decimal(raw)
        if not amount.is_finite() or amount <= 0 or amount > Decimal("1000000000000") or amount.as_tuple().exponent < -8:
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        await message.answer("Введи положительное количество монет, максимум 8 знаков после запятой, или /cancel."); return
    data=await state.get_data(); action=data.get("crypto_action"); coin_id=data.get("crypto_coin")
    if action not in ("buy","sell") or coin_id not in CRYPTO_COINS:
        await state.clear(); await message.answer("Операция устарела. Открой криптораздел заново."); return
    price=crypto_price(coin_id); value=int((amount*price).to_integral_value(rounding=ROUND_DOWN))
    if value < 1:
        await message.answer("Сумма операции должна быть не меньше $1."); return
    now=int(time.time()); coin=CRYPTO_COINS[coin_id]
    with connect() as con:
        player=con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE",(message.from_user.id,)).fetchone()
        wallet=con.execute("SELECT amount FROM crypto_wallets WHERE user_id=%s AND coin_id=%s FOR UPDATE",(message.from_user.id,coin_id)).fetchone()
        held=Decimal(wallet["amount"]) if wallet else Decimal("0")
        if action=="buy":
            if not player or player["cash"] < value:
                await message.answer(f"Недостаточно наличных. Нужно ${value:,}."); return
            con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s",(value,message.from_user.id))
            con.execute("INSERT INTO crypto_wallets(user_id,coin_id,amount) VALUES(%s,%s,%s) ON CONFLICT(user_id,coin_id) DO UPDATE SET amount=crypto_wallets.amount+EXCLUDED.amount",(message.from_user.id,coin_id,amount))
            kind="buy"
        else:
            if held < amount:
                await message.answer(f"Недостаточно монет. В кошельке: {held:.8f} {coin['ticker']}."); return
            con.execute("UPDATE crypto_wallets SET amount=amount-%s WHERE user_id=%s AND coin_id=%s",(amount,message.from_user.id,coin_id))
            con.execute("UPDATE players SET cash=cash+%s WHERE user_id=%s",(value,message.from_user.id))
            kind="sell"
        con.execute("INSERT INTO crypto_transactions(user_id,coin_id,kind,amount,usd_value,created_at) VALUES(%s,%s,%s,%s,%s,%s)",(message.from_user.id,coin_id,kind,amount,value,now))
    await state.clear()
    await message.answer(f"{'✅ Куплено' if action=='buy' else '✅ Продано'}: {amount:.8f} {coin['ticker']}\nСумма: ${value:,}.",reply_markup=crypto_main_keyboard())

@router.callback_query(F.data == "crypto_wallet")
async def crypto_wallet(call: CallbackQuery):
    with connect() as con:
        rows=con.execute("SELECT coin_id,amount FROM crypto_wallets WHERE user_id=%s ORDER BY coin_id",(call.from_user.id,)).fetchall()
    lines=["👛 <b>Мой криптокошелёк</b>"]; total=Decimal("0")
    for row in rows:
        coin=CRYPTO_COINS.get(row["coin_id"])
        if not coin: continue
        amount=Decimal(row["amount"]); worth=int(amount*crypto_price(row["coin_id"]))
        total+=amount*crypto_price(row["coin_id"])
        lines.append(f"• {coin['name']}: {amount:.8f} {coin['ticker']} ≈ ${worth:,}")
    if not rows: lines.append("Пока нет криптовалют. Купи монеты или добудь их на майнинге.")
    lines.append(f"\nОбщая игровая стоимость: ≈ ${int(total):,}")
    await call.message.edit_text("\n".join(lines),reply_markup=crypto_main_keyboard()); await call.answer()

@router.callback_query(F.data == "crypto_mining")
async def crypto_mining(call: CallbackQuery, acknowledge=True):
    if acknowledge:
        await call.answer()
    now=int(time.time())
    with connect() as con:
        miner=con.execute("SELECT * FROM crypto_miners WHERE user_id=%s",(call.from_user.id,)).fetchone()
        if not miner:
            con.execute("INSERT INTO crypto_miners(user_id,coin_id,level,last_claim) VALUES(%s,'btc',1,%s)",(call.from_user.id,now))
            miner={"coin_id":"btc","level":1,"last_claim":now}
        power=crypto_rig_power(con,call.from_user.id)
    coin=CRYPTO_COINS[miner["coin_id"]]; left=max(0,now-miner["last_claim"]); accrued=min(left,86400)
    speed=coin["mine_hour"]*Decimal(miner["level"])*power
    reward=speed*Decimal(accrued)/Decimal(3600)
    cost=15000*int(miner["level"])
    rows=[[InlineKeyboardButton(text=f"Добывать: {c['name']}",callback_data=f"crypto_minecoin:{key}")] for key,c in CRYPTO_COINS.items()]
    rows += [[InlineKeyboardButton(text="🖥️ Магазин майнеров",callback_data="crypto_rig_shop")],
             [InlineKeyboardButton(text="⛏️ Забрать добытое",callback_data="crypto_mine_claim")],
             [InlineKeyboardButton(text=f"⚙️ Улучшить ферму — ${cost:,}",callback_data="crypto_mine_upgrade")],
             [InlineKeyboardButton(text="⬅️ Назад",callback_data="crypto")]]
    text=(f"⛏️ <b>Майнинг-ферма</b>\nМонета: {coin['name']} ({coin['ticker']})\nУровень фермы: {miner['level']}\n"
          f"Мощность оборудования: x{power:.1f}\nСкорость: {speed:.8f} {coin['ticker']}/час\nНакоплено к сбору: {reward:.8f} {coin['ticker']}\n"
          f"Учёт времени ограничен 24 часами за один сбор. Мощность устройств суммируется.")
    await call.message.edit_text(text,reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

@router.callback_query(F.data == "crypto_rig_shop")
async def crypto_rig_shop(call: CallbackQuery):
    with connect() as con:
        miner=con.execute("SELECT * FROM crypto_miners WHERE user_id=%s",(call.from_user.id,)).fetchone()
        rows_owned=con.execute("SELECT rig_id,quantity FROM crypto_rigs WHERE user_id=%s",(call.from_user.id,)).fetchall()
        power=crypto_rig_power(con,call.from_user.id)
    owned={r["rig_id"]:int(r["quantity"]) for r in rows_owned}
    lines=["🖥️ <b>Магазин майнингового оборудования</b>",f"Текущая мощность: x{power:.1f}","", "Каждый аппарат добавляет мощность к общей скорости добычи:"]
    buttons=[]
    for key,rig in CRYPTO_RIGS.items():
        lines.append(f"\n<b>{rig['name']}</b> — ${rig['price']:,}\nМощность: x{rig['power']} | У тебя: {owned.get(key,0)} шт.\n{rig['description']}")
        buttons.append([InlineKeyboardButton(text=f"Купить {rig['name']} — ${rig['price']:,}",callback_data=f"crypto_rig_buy:{key}")])
    buttons.append([InlineKeyboardButton(text="⬅️ К майнингу",callback_data="crypto_mining")])
    await call.message.edit_text("\n".join(lines),reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)); await call.answer()

@router.callback_query(F.data.startswith("crypto_rig_buy:"))
async def crypto_rig_buy(call: CallbackQuery):
    rig_id=call.data.split(":",1)[1]
    if rig_id not in CRYPTO_RIGS:
        await call.answer("Аппарат не найден.",show_alert=True); return
    now=int(time.time()); rig=CRYPTO_RIGS[rig_id]; cost=rig["price"]
    with connect() as con:
        miner=con.execute("SELECT * FROM crypto_miners WHERE user_id=%s FOR UPDATE",(call.from_user.id,)).fetchone()
        player=con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE",(call.from_user.id,)).fetchone()
        if not miner:
            await call.answer("Сначала открой майнинг.",show_alert=True); return
        if not player or int(player["cash"])<cost:
            await call.answer(f"Недостаточно наличных. Нужно ${cost:,}.",show_alert=True); return
        # Auto-collect under the old rig power, then apply the newly purchased rig.
        crypto_settle_pending(con, call.from_user.id, miner, now)
        con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s",(cost,call.from_user.id))
        con.execute("INSERT INTO crypto_rigs(user_id,rig_id,quantity) VALUES(%s,%s,1) ON CONFLICT(user_id,rig_id) DO UPDATE SET quantity=crypto_rigs.quantity+1",(call.from_user.id,rig_id))
    await call.answer(f"Куплен {rig['name']}!")
    await crypto_rig_shop(call)

@router.callback_query(F.data.startswith("crypto_minecoin:"))
async def crypto_mine_coin(call: CallbackQuery):
    coin_id=call.data.split(":",1)[1]
    if coin_id not in CRYPTO_COINS: await call.answer("Монета не найдена.",show_alert=True); return
    now=int(time.time())
    with connect() as con:
        current=con.execute("SELECT * FROM crypto_miners WHERE user_id=%s FOR UPDATE",(call.from_user.id,)).fetchone()
        if current:
            crypto_settle_pending(con, call.from_user.id, current, now)
        con.execute("INSERT INTO crypto_miners(user_id,coin_id,level,last_claim) VALUES(%s,%s,1,%s) ON CONFLICT(user_id) DO UPDATE SET coin_id=EXCLUDED.coin_id,last_claim=EXCLUDED.last_claim",(call.from_user.id,coin_id,now))
    await crypto_mining(call)

@router.callback_query(F.data == "crypto_mine_claim")
async def crypto_mine_claim(call: CallbackQuery):
    now=int(time.time())
    with connect() as con:
        miner=con.execute("SELECT * FROM crypto_miners WHERE user_id=%s FOR UPDATE",(call.from_user.id,)).fetchone()
        if not miner:
            con.execute("INSERT INTO crypto_miners(user_id,coin_id,level,last_claim) VALUES(%s,'btc',1,%s)",(call.from_user.id,now)); await call.answer("Ферма запущена. Начни добычу!",show_alert=True); return
        elapsed=min(max(0,now-miner['last_claim']),86400)
        coin_id=miner['coin_id']; power=crypto_rig_power(con,call.from_user.id); reward=CRYPTO_COINS[coin_id]['mine_hour']*Decimal(miner['level'])*power*Decimal(elapsed)/Decimal(3600)
        if reward <= 0:
            await call.answer("Пока нечего собирать. Подожди немного.",show_alert=True); return
        con.execute("INSERT INTO crypto_wallets(user_id,coin_id,amount) VALUES(%s,%s,%s) ON CONFLICT(user_id,coin_id) DO UPDATE SET amount=crypto_wallets.amount+EXCLUDED.amount",(call.from_user.id,coin_id,reward))
        con.execute("UPDATE crypto_miners SET last_claim=%s WHERE user_id=%s",(now,call.from_user.id))
        con.execute("INSERT INTO crypto_transactions(user_id,coin_id,kind,amount,usd_value,created_at) VALUES(%s,%s,'mining',%s,%s,%s)",(call.from_user.id,coin_id,reward,int(reward*crypto_price(coin_id)),now))
    await call.answer(f"Добыто {reward:.8f} {CRYPTO_COINS[coin_id]['ticker']}!")
    await crypto_mining(call, acknowledge=False)

@router.callback_query(F.data == "crypto_mine_upgrade")
async def crypto_mine_upgrade(call: CallbackQuery):
    with connect() as con:
        player=con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE",(call.from_user.id,)).fetchone()
        miner=con.execute("SELECT * FROM crypto_miners WHERE user_id=%s FOR UPDATE",(call.from_user.id,)).fetchone()
        if not miner:
            await call.answer("Сначала открой майнинг.",show_alert=True); return
        cost=15000*int(miner['level'])
        if miner['level']>=10:
            await call.answer("Ферма уже максимального 10 уровня.",show_alert=True); return
        if not player or player['cash']<cost:
            await call.answer(f"Нужно ${cost:,} наличными.",show_alert=True); return
        # Auto-collect using the previous level before increasing it.
        crypto_settle_pending(con, call.from_user.id, miner, int(time.time()))
        con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s",(cost,call.from_user.id))
        con.execute("UPDATE crypto_miners SET level=level+1 WHERE user_id=%s",(call.from_user.id,))
    await call.answer(f"Ферма улучшена до {miner['level']+1} уровня!")
    await crypto_mining(call, acknowledge=False)

@router.callback_query(F.data == "bank_loans")
async def bank_loans(call: CallbackQuery):
    p = get_player(call.from_user)
    with connect() as con:
        active = con.execute("SELECT * FROM bank_loans WHERE user_id=%s AND status='active' ORDER BY id DESC LIMIT 1", (call.from_user.id,)).fetchone()
    if active:
        remaining = max(0, active["total_due"] + active["late_fee"] - active["paid"])
        text = ("💳 <b>Твой активный кредит</b>\n"
                f"Получено: ${active['principal']:,}\nК погашению: ${remaining:,}\n"
                f"Срок: {datetime.fromtimestamp(active['due_at']).strftime('%d.%m.%Y %H:%M')}\n")
        if int(time.time()) > active["due_at"]:
            text += "⚠️ Срок прошёл. Начисляется игровая пеня 1% в день, максимум 20% от суммы кредита.\n"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💸 Погасить кредит", callback_data="bank_repay")],
            [InlineKeyboardButton(text="⬅️ В банк", callback_data="bank")]
        ])
        await call.message.edit_text(text, reply_markup=kb)
        await call.answer()
        return
    lines = ["💳 <b>Кредитный отдел</b>", f"Твой опыт: {p['xp']:,} XP", "\nДоступные предложения:"]
    rows = []
    for key, item in BANK_LOAN_PRODUCTS.items():
        if p["xp"] < item["min_xp"]:
            lines.append(f"🔒 {item['title']} — доступно с {item['min_xp']:,} XP")
            continue
        lines.append(f"• {item['title']}: ${item['principal']:,} → вернуть ${item['total']:,} за {item['days']} дн.")
        rows.append([InlineKeyboardButton(text=f"Оформить: ${item['principal']:,}", callback_data=f"bank_loan:{key}")])
    lines.append("\nМожно иметь только один непогашенный кредит. Досрочное погашение разрешено.")
    rows.append([InlineKeyboardButton(text="⬅️ В банк", callback_data="bank")])
    await call.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("bank_loan:"))
async def bank_issue_loan(call: CallbackQuery):
    key = call.data.split(":", 1)[1]
    item = BANK_LOAN_PRODUCTS.get(key)
    if not item:
        await call.answer("Предложение не найдено.", show_alert=True)
        return
    p = get_player(call.from_user)
    if p["xp"] < item["min_xp"]:
        await call.answer("Пока недостаточно опыта для этого кредита.", show_alert=True)
        return
    now = int(time.time())
    with connect() as con:
        con.execute("SELECT user_id FROM players WHERE user_id=%s FOR UPDATE", (call.from_user.id,))
        active = con.execute("SELECT id FROM bank_loans WHERE user_id=%s AND status='active'", (call.from_user.id,)).fetchone()
        if active:
            await call.answer("Сначала погаси предыдущий кредит.", show_alert=True)
            return
        con.execute("UPDATE players SET cash=cash+%s WHERE user_id=%s", (item["principal"], call.from_user.id))
        con.execute("INSERT INTO bank_loans(user_id,principal,total_due,issued_at,due_at) VALUES(%s,%s,%s,%s,%s)",
                    (call.from_user.id, item["principal"], item["total"], now, now + item["days"] * 86400))
        con.execute("INSERT INTO bank_transactions(user_id,kind,amount,note,created_at) VALUES(%s,'loan_issued',%s,%s,%s)",
                    (call.from_user.id, item["principal"], item["title"], now))
    p = get_player(call.from_user)
    await call.message.edit_text(f"✅ <b>Кредит оформлен</b>\nЗачислено: ${item['principal']:,}\nК возврату: ${item['total']:,}\nСрок: {item['days']} дней.\nНаличные: ${p['cash']:,}", reply_markup=bank_main_keyboard())
    await call.answer("Кредит зачислен.")


@router.callback_query(F.data == "bank_invest")
async def bank_invest(call: CallbackQuery):
    p = get_player(call.from_user)
    lines = ["📈 <b>Инвестиционный отдел</b>", f"Доступно на банковском счёте: ${p['bank']:,}", "", "Выбери продукт:"]
    rows = []
    for key, item in BANK_INVESTMENT_PRODUCTS.items():
        locked = p["xp"] < item["min_xp"]
        status = f"🔒 нужно {item['min_xp']:,} XP" if locked else f"+{item['rate']}% за {item['days']} дн."
        lines.append(f"• <b>{item['title']}</b> — {status}")
        if not locked:
            rows.append([InlineKeyboardButton(text=item["title"], callback_data=f"bank_invest:{key}")])
    lines.append("\nМинимальная сумма — $1 000. Досрочное закрытие не предусмотрено. Доходность фиксирована правилами игры и не связана с реальными рынками.")
    rows.append([InlineKeyboardButton(text="📋 Мои инвестиции", callback_data="bank_my_invest")])
    rows.append([InlineKeyboardButton(text="⬅️ В банк", callback_data="bank")])
    await call.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("bank_invest:"))
async def bank_invest_choose(call: CallbackQuery, state):
    key = call.data.split(":", 1)[1]
    item = BANK_INVESTMENT_PRODUCTS.get(key)
    p = get_player(call.from_user)
    if not item or p["xp"] < item["min_xp"]:
        await call.answer("Этот продукт пока недоступен.", show_alert=True)
        return
    await state.set_state(BankInvestmentSetup.waiting_for_amount)
    await state.update_data(investment_product=key)
    await call.message.answer(f"Введи сумму инвестиции в долларах (от $1 000 до ${p['bank']:,}).\nПродукт: {item['title']}\nДля отмены отправь /cancel.")
    await call.answer()


@router.message(BankInvestmentSetup.waiting_for_amount)
async def bank_invest_amount(message: Message, state):
    raw = (message.text or "").strip().replace(" ", "").replace(",", "").replace("$", "")
    if not raw.isdigit() or int(raw) < 1000:
        await message.answer("Введи целую сумму не меньше $1 000 или /cancel.")
        return
    amount = int(raw)
    data = await state.get_data()
    key = data.get("investment_product")
    item = BANK_INVESTMENT_PRODUCTS.get(key)
    if not item:
        await state.clear()
        await message.answer("Инвестиционный продукт не найден. Открой банк заново.")
        return
    now = int(time.time())
    payout = amount + amount * item["rate"] // 100
    with connect() as con:
        player = con.execute("SELECT bank,xp FROM players WHERE user_id=%s FOR UPDATE", (message.from_user.id,)).fetchone()
        if not player or player["bank"] < amount or player["xp"] < item["min_xp"]:
            await message.answer("Недостаточно денег на банковском счёте или продукт стал недоступен.")
            return
        con.execute("UPDATE players SET bank=bank-%s WHERE user_id=%s", (amount, message.from_user.id))
        con.execute("INSERT INTO bank_investments(user_id,product_id,principal,payout,created_at,matures_at) VALUES(%s,%s,%s,%s,%s,%s)",
                    (message.from_user.id, key, amount, payout, now, now + item["days"] * 86400))
        con.execute("INSERT INTO bank_transactions(user_id,kind,amount,note,created_at) VALUES(%s,'investment_open',%s,%s,%s)",
                    (message.from_user.id, amount, item["title"], now))
    await state.clear()
    await message.answer(f"📈 <b>Инвестиция оформлена</b>\nПродукт: {item['title']}\nВложено: ${amount:,}\nВыплата при завершении: ${payout:,}\nСрок: {item['days']} дней.", reply_markup=bank_main_keyboard())


@router.callback_query(F.data == "bank_my_invest")
async def bank_my_invest(call: CallbackQuery):
    now = int(time.time())
    with connect() as con:
        rows = con.execute("SELECT * FROM bank_investments WHERE user_id=%s AND status='active' ORDER BY matures_at", (call.from_user.id,)).fetchall()
    if not rows:
        text = "📈 Активных инвестиций пока нет."
    else:
        lines = ["📈 <b>Твои инвестиции</b>"]
        for row in rows:
            product = BANK_INVESTMENT_PRODUCTS.get(row["product_id"], {"title": row["product_id"]})
            left = max(0, row["matures_at"] - now)
            lines.append(f"• {product['title']}\n  Вложено: ${row['principal']:,}; выплата: ${row['payout']:,}\n  Осталось: {left // 86400} дн. {(left % 86400) // 3600} ч.")
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="💵 Забрать созревшие выплаты", callback_data="bank_invest_claim")], [InlineKeyboardButton(text="⬅️ Назад", callback_data="bank_invest")]])
    await call.message.edit_text("\n".join(lines), reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "bank_invest_claim")
async def bank_invest_claim(call: CallbackQuery):
    now = int(time.time())
    total = 0
    with connect() as con:
        rows = con.execute("SELECT * FROM bank_investments WHERE user_id=%s AND status='active' AND matures_at<=%s FOR UPDATE", (call.from_user.id, now)).fetchall()
        for row in rows:
            changed = con.execute("UPDATE bank_investments SET status='paid' WHERE id=%s AND status='active' RETURNING id", (row['id'],)).fetchone()
            if changed:
                total += row['payout']
        if total:
            con.execute("UPDATE players SET bank=bank+%s WHERE user_id=%s", (total, call.from_user.id))
            con.execute("INSERT INTO bank_transactions(user_id,kind,amount,note,created_at) VALUES(%s,'investment_payout',%s,%s,%s)",
                        (call.from_user.id, total, f"Выплаты по инвестициям: {len(rows)}", now))
    await call.message.edit_text(f"✅ Выплачено на банковский счёт: <b>${total:,}</b>" if total else "Пока нет инвестиций, срок которых завершился.", reply_markup=bank_main_keyboard())
    await call.answer()


@router.callback_query(F.data == "bank_history")
async def bank_history(call: CallbackQuery):
    with connect() as con:
        rows = con.execute("SELECT kind,amount,note,created_at FROM bank_transactions WHERE user_id=%s ORDER BY id DESC LIMIT 15", (call.from_user.id,)).fetchall()
    if not rows:
        text = "📜 Банковских операций пока нет."
    else:
        labels = {"deposit": "Пополнение счёта", "withdraw": "Снятие со счёта", "loan_issued": "Выдан кредит", "loan_repayment": "Погашение кредита", "investment_open": "Открыта инвестиция", "investment_payout": "Выплата инвестиции"}
        lines = ["📜 <b>Последние банковские операции</b>"]
        for row in rows:
            when = datetime.fromtimestamp(row["created_at"]).strftime("%d.%m.%Y %H:%M")
            lines.append(f"• {labels.get(row['kind'], row['kind'])}: ${row['amount']:,} — {html.escape(row['note'])} ({when})")
        text = "\n".join(lines)
    await call.message.edit_text(text, reply_markup=bank_main_keyboard())
    await call.answer()


@router.callback_query(F.data == "bank_overview")
async def bank_overview(call: CallbackQuery):
    now = int(time.time())
    with connect() as con:
        loan = con.execute("SELECT * FROM bank_loans WHERE user_id=%s AND status='active' ORDER BY id DESC LIMIT 1", (call.from_user.id,)).fetchone()
        investments = con.execute("SELECT COUNT(*) AS n, COALESCE(SUM(principal),0) AS principal FROM bank_investments WHERE user_id=%s AND status='active'", (call.from_user.id,)).fetchone()
    lines = ["📋 <b>Финансовая сводка</b>"]
    if loan:
        overdue_days = max(0, (now - loan['due_at']) // 86400)
        fee = min(loan['principal'] // 5, loan['late_fee'] + (loan['total_due'] - loan['paid']) * overdue_days // 100)
        due = max(0, loan['total_due'] + fee - loan['paid'])
        lines.append(f"Кредит: ${due:,} к погашению; срок {datetime.fromtimestamp(loan['due_at']).strftime('%d.%m.%Y')}")
    else:
        lines.append("Кредитов нет.")
    lines.append(f"Активных инвестиций: {investments['n']}; вложено: ${investments['principal']:,}")
    await call.message.edit_text("\n".join(lines), reply_markup=bank_main_keyboard())
    await call.answer()


@router.callback_query(F.data == "bank_repay")
async def bank_repay_start(call: CallbackQuery, state):
    await state.set_state(BankRepaymentSetup.waiting_for_amount)
    await call.message.answer("Введи сумму погашения кредита. Можно погасить часть или весь долг. Для отмены — /cancel.")
    await call.answer()


@router.message(BankRepaymentSetup.waiting_for_amount)
async def bank_repay_amount(message: Message, state):
    raw = (message.text or "").strip().replace(" ", "").replace(",", "").replace("$", "")
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("Введи положительную целую сумму или /cancel.")
        return
    amount = int(raw)
    now = int(time.time())
    with connect() as con:
        player = con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE", (message.from_user.id,)).fetchone()
        loan = con.execute("SELECT * FROM bank_loans WHERE user_id=%s AND status='active' ORDER BY id DESC LIMIT 1 FOR UPDATE", (message.from_user.id,)).fetchone()
        if not player or not loan:
            await state.clear()
            await message.answer("Активный кредит не найден.")
            return
        overdue_days = max(0, (now - loan['due_at']) // 86400)
        late_fee = min(loan['principal'] // 5, (loan['total_due'] - loan['paid']) * overdue_days // 100)
        remaining = max(0, loan['total_due'] + late_fee - loan['paid'])
        if player['cash'] < amount:
            await message.answer(f"Недостаточно наличных. Доступно: ${player['cash']:,}.")
            return
        if amount > remaining:
            await message.answer(f"Сумма превышает остаток долга ${remaining:,}. Введи меньшую сумму.")
            return
        new_paid = loan['paid'] + amount
        status = 'paid' if new_paid >= loan['total_due'] + late_fee else 'active'
        con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s", (amount, message.from_user.id))
        con.execute("UPDATE bank_loans SET paid=%s,late_fee=%s,status=%s WHERE id=%s", (new_paid, late_fee, status, loan['id']))
        con.execute("INSERT INTO bank_transactions(user_id,kind,amount,note,created_at) VALUES(%s,'loan_repayment',%s,%s,%s)",
                    (message.from_user.id, amount, 'Погашение кредита', now))
    await state.clear()
    await message.answer(f"✅ Внесено в погашение: ${amount:,}.\n" + ("Кредит полностью погашен!" if status == 'paid' else f"Остаток долга: ${remaining-amount:,}."), reply_markup=bank_main_keyboard())


@router.message(Command("cancel"), BankInvestmentSetup.waiting_for_amount)
@router.message(Command("cancel"), BankRepaymentSetup.waiting_for_amount)
@router.message(Command("cancel"), CryptoAmountSetup.waiting_for_amount)
async def cancel_bank_operation(message: Message, state):
    await state.clear()
    await message.answer("Банковская операция отменена.", reply_markup=bank_main_keyboard())


@router.callback_query(F.data == "deposit")
async def deposit(call: CallbackQuery):
    p = get_player(call.from_user)
    if p["cash"] < 500:
        await call.answer("Недостаточно наличных.", show_alert=True)
        return
    update_player(call.from_user.id, cash=p["cash"] - 500, bank=p["bank"] + 500)
    with connect() as con:
        con.execute("INSERT INTO bank_transactions(user_id,kind,amount,note,created_at) VALUES(%s,'deposit',%s,%s,%s)", (call.from_user.id, 500, "Пополнение банковского счёта", int(time.time())))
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
    with connect() as con:
        con.execute("INSERT INTO bank_transactions(user_id,kind,amount,note,created_at) VALUES(%s,'withdraw',%s,%s,%s)", (call.from_user.id, 500, "Снятие с банковского счёта", int(time.time())))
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
        ipo_record(con, call.from_user.id, int(time.time()))
        if ipo_public_row(con,call.from_user.id):
            await call.answer('Публичная компания: прибыль начисляется автоматически; развитие через корпоративный бюджет появится в следующем этапе.',show_alert=True); return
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
        ipo_record(con, call.from_user.id, int(time.time()))
        if ipo_public_row(con,call.from_user.id):
            await call.answer('Публичная компания: прибыль начисляется автоматически; развитие через корпоративный бюджет появится в следующем этапе.',show_alert=True); return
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
        con.execute("SELECT pg_advisory_xact_lock(%s)",(message.from_user.id,))
        if ipo_public_row(con,message.from_user.id):
            await state.clear()
            await message.answer("Переименование публичной компании пока недоступно.")
            return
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
        ipo_record(con, call.from_user.id, int(time.time()))
        if ipo_public_row(con,call.from_user.id):
            await call.answer('Публичная компания: прибыль начисляется автоматически; развитие через корпоративный бюджет появится в следующем этапе.',show_alert=True); return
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
        "• Фондовая биржа в банке: акции мировых корпораций, их цена зависит от прибыли.\n"
        "• Это игровая валюта, она не имеет реальной денежной стоимости.",
        reply_markup=keyboard()
    )
    await call.answer()


# ===== Фондовая биржа и мировые корпорации (этап 1) =====
EXCHANGE_FEE_RATE = 0.01
EXCHANGE_DAILY_LIMIT = 0.10
EXCHANGE_CAP_MULTIPLIER = 12
EXCHANGE_PROFIT_WINDOW = 14 * 24 * 3600
EXCHANGE_DAY = 24 * 3600
EXCHANGE_EVENT_INTERVAL = 6 * 3600
EXCHANGE_SHARES = 1_000_000
EXCHANGE_MIN_PRICE = 0.01
EXCHANGE_TRADE_SIZES = (1, 10, 100)

# Fictional corporations. "capital" is the starting market capitalization.
# Hourly profit is derived so that 12 x 14-day profit equals the starting capitalization.
WORLD_CORPORATIONS = [
    {"id": "northwea", "name": "Нортвеа Энерджи", "industry": "Энергетика", "capital": 40_000_000},
    {"id": "astra", "name": "Астра Фарма", "industry": "Фармацевтика", "capital": 25_000_000},
    {"id": "cyber", "name": "Кибертек", "industry": "Технологии", "capital": 100_000_000},
    {"id": "glo", "name": "Гло-Логистик", "industry": "Логистика", "capital": 35_000_000},
    {"id": "agro", "name": "Агро-Вектор", "industry": "Сельское хозяйство", "capital": 12_000_000},
    {"id": "meridian", "name": "Меридиан Финанс", "industry": "Финансы", "capital": 80_000_000},
    {"id": "titan", "name": "Титан Индастриз", "industry": "Промышленность", "capital": 50_000_000},
    {"id": "lumen", "name": "Лумен Медиа", "industry": "Медиа и развлечения", "capital": 5_000_000},
]
EXCHANGE_CORP_IDS = {c["id"] for c in WORLD_CORPORATIONS}

EXCHANGE_EVENT_TEMPLATES = [
    {"title": "Крупный государственный контракт", "kind": "positive", "scale": "medium", "revenue": 1.15, "expense": 1.00},
    {"title": "Выход на новые рынки", "kind": "positive", "scale": "minor", "revenue": 1.05, "expense": 1.00},
    {"title": "Технологический прорыв", "kind": "positive", "scale": "major", "revenue": 1.30, "expense": 1.05},
    {"title": "Снижение спроса", "kind": "negative", "scale": "minor", "revenue": 0.95, "expense": 1.00},
    {"title": "Судебный иск", "kind": "negative", "scale": "medium", "revenue": 0.90, "expense": 1.10},
    {"title": "Финансовый кризис", "kind": "crisis", "scale": "major", "revenue": 0.65, "expense": 1.15},
]
EXCHANGE_EVENT_DURATION = {"minor": 6 * 3600, "medium": 24 * 3600, "major": 72 * 3600}
EXCHANGE_EVENT_ICON = {"positive": "🟢", "negative": "🟠", "crisis": "🔴"}


def exchange_init_db(con):
    con.execute("""
        CREATE TABLE IF NOT EXISTS world_corporations (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            industry TEXT NOT NULL,
            shares_total BIGINT NOT NULL,
            shares_available BIGINT NOT NULL,
            cash BIGINT NOT NULL DEFAULT 0,
            revenue_hour BIGINT NOT NULL,
            expense_hour BIGINT NOT NULL,
            last_price NUMERIC(18,4) NOT NULL,
            day_open_price NUMERIC(18,4) NOT NULL,
            day_open_at BIGINT NOT NULL,
            last_update BIGINT NOT NULL
        )""")
    con.execute("""
        CREATE TABLE IF NOT EXISTS corp_profit_log (
            id BIGSERIAL PRIMARY KEY,
            corp_id TEXT NOT NULL REFERENCES world_corporations(id) ON DELETE CASCADE,
            period_end BIGINT NOT NULL,
            profit BIGINT NOT NULL
        )""")
    con.execute("CREATE INDEX IF NOT EXISTS corp_profit_log_idx ON corp_profit_log(corp_id, period_end)")
    con.execute("""
        CREATE TABLE IF NOT EXISTS corp_events (
            id BIGSERIAL PRIMARY KEY,
            corp_id TEXT NOT NULL REFERENCES world_corporations(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            kind TEXT NOT NULL,
            scale TEXT NOT NULL,
            revenue_mult NUMERIC(8,4) NOT NULL,
            expense_mult NUMERIC(8,4) NOT NULL,
            starts_at BIGINT NOT NULL,
            ends_at BIGINT NOT NULL
        )""")
    con.execute("CREATE TABLE IF NOT EXISTS exchange_meta (key TEXT PRIMARY KEY, value BIGINT NOT NULL)")
    con.execute("""
        CREATE TABLE IF NOT EXISTS stock_holdings (
            user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            corp_id TEXT NOT NULL REFERENCES world_corporations(id) ON DELETE CASCADE,
            shares BIGINT NOT NULL DEFAULT 0 CHECK (shares >= 0),
            total_cost BIGINT NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id, corp_id)
        )""")
    con.execute("""
        CREATE TABLE IF NOT EXISTS stock_trades (
            id BIGSERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
            corp_id TEXT NOT NULL REFERENCES world_corporations(id) ON DELETE CASCADE,
            side TEXT NOT NULL,
            shares BIGINT NOT NULL,
            price NUMERIC(18,4) NOT NULL,
            fee BIGINT NOT NULL,
            total BIGINT NOT NULL,
            created_at BIGINT NOT NULL
        )""")

    now = int(time.time())
    for c in WORLD_CORPORATIONS:
        profit_hour = c["capital"] / EXCHANGE_CAP_MULTIPLIER / (EXCHANGE_PROFIT_WINDOW / 3600)
        expense_hour = round(profit_hour * 1.5)
        revenue_hour = round(profit_hour) + expense_hour
        price = c["capital"] / EXCHANGE_SHARES
        created = con.execute("""
            INSERT INTO world_corporations(id,name,industry,shares_total,shares_available,cash,
                revenue_hour,expense_hour,last_price,day_open_price,day_open_at,last_update)
            VALUES(%s,%s,%s,%s,%s,0,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (id) DO NOTHING RETURNING id""",
            (c["id"], c["name"], c["industry"], EXCHANGE_SHARES, EXCHANGE_SHARES,
             revenue_hour, expense_hour, price, price, now, now)).fetchone()
        if created:
            # Seed the 14-day profit window so the starting capitalization matches the design.
            con.execute("INSERT INTO corp_profit_log(corp_id,period_end,profit) VALUES(%s,%s,%s)",
                        (c["id"], now, round(c["capital"] / EXCHANGE_CAP_MULTIPLIER)))
    con.execute("INSERT INTO exchange_meta(key,value) VALUES('next_event_at',%s) ON CONFLICT (key) DO NOTHING",
                (now + EXCHANGE_EVENT_INTERVAL,))


    con.execute("""CREATE TABLE IF NOT EXISTS stock_lots (
        id BIGSERIAL PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
        corp_id TEXT NOT NULL REFERENCES world_corporations(id), shares BIGINT NOT NULL CHECK(shares>0),
        acquired_at BIGINT NOT NULL)""")
    con.execute("CREATE INDEX IF NOT EXISTS stock_lots_lookup ON stock_lots(user_id,corp_id,acquired_at,id)")
    con.execute("""CREATE TABLE IF NOT EXISTS dividend_profit (
        corp_id TEXT NOT NULL REFERENCES world_corporations(id), day_end BIGINT NOT NULL,
        profit BIGINT NOT NULL, PRIMARY KEY(corp_id,day_end))""")
    con.execute("""CREATE TABLE IF NOT EXISTS dividend_payments (
        user_id BIGINT NOT NULL REFERENCES players(user_id) ON DELETE CASCADE,
        corp_id TEXT NOT NULL REFERENCES world_corporations(id), day_end BIGINT NOT NULL,
        shares BIGINT NOT NULL, gross BIGINT NOT NULL, tax BIGINT NOT NULL, net BIGINT NOT NULL,
        notified BOOLEAN NOT NULL DEFAULT FALSE, PRIMARY KEY(user_id,corp_id,day_end))""")
    if con.execute("INSERT INTO exchange_meta(key,value) VALUES('dividend_start',%s) ON CONFLICT DO NOTHING RETURNING key", (now,)).fetchone():
        # Reconstruct remaining FIFO lots from historical buys, preserving holdings.
        for h in con.execute("SELECT * FROM stock_holdings WHERE shares>0").fetchall():
            remaining = h['shares']
            for t in con.execute("SELECT shares,created_at FROM stock_trades WHERE user_id=%s AND corp_id=%s AND side='buy' ORDER BY id DESC", (h['user_id'],h['corp_id'])).fetchall():
                take = min(remaining,t['shares'])
                if take:
                    con.execute("INSERT INTO stock_lots(user_id,corp_id,shares,acquired_at) VALUES(%s,%s,%s,%s)",(h['user_id'],h['corp_id'],take,t['created_at']))
                    remaining -= take
                if not remaining: break
            if remaining:
                con.execute("INSERT INTO stock_lots(user_id,corp_id,shares,acquired_at) VALUES(%s,%s,%s,%s)",(h['user_id'],h['corp_id'],remaining,now))
        con.execute("INSERT INTO exchange_meta(key,value) VALUES('dividend_next',%s)",(dividend_boundary(now),))


def dividend_boundary(ts):
    return ((ts + 10800)//86400 + 1)*86400 - 10800


def dividend_pay(con, boundary):
    for c in con.execute("SELECT * FROM world_corporations ORDER BY id").fetchall():
        r = con.execute("SELECT profit FROM dividend_profit WHERE corp_id=%s AND day_end=%s",(c['id'],boundary)).fetchone()
        pool = max(0, r['profit'] if r else 0)*30//100
        if not pool: continue
        for h in con.execute("SELECT user_id,SUM(shares) AS shares FROM stock_lots WHERE corp_id=%s AND acquired_at<=%s GROUP BY user_id ORDER BY user_id",(c['id'],boundary-86400)).fetchall():
            gross = pool*int(h['shares'])//c['shares_total']
            if not gross: continue
            tax = gross*5//100
            net = gross-tax
            if con.execute("INSERT INTO dividend_payments(user_id,corp_id,day_end,shares,gross,tax,net) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING user_id",(h['user_id'],c['id'],boundary,h['shares'],gross,tax,net)).fetchone():
                con.execute("UPDATE players SET bank=bank+%s WHERE user_id=%s",(net,h['user_id']))
                con.execute("UPDATE world_corporations SET cash=cash-%s WHERE id=%s",(gross,c['id']))
    con.execute("DELETE FROM dividend_profit WHERE day_end<=%s",(boundary,))


def exchange_settle_all(con, now):
    # Serialize settlement and trades; use current clock after obtaining lock.
    con.execute("SELECT pg_advisory_xact_lock(68102431)")
    now = max(now, int(time.time()))
    row = con.execute("SELECT value FROM exchange_meta WHERE key='dividend_next' FOR UPDATE").fetchone()
    boundary = row['value']
    while boundary <= now:
        exchange_accrue(con,boundary)
        dividend_pay(con,boundary)
        boundary += 86400
        con.execute("UPDATE exchange_meta SET value=%s WHERE key='dividend_next'",(boundary,))
    exchange_accrue(con,now)


def exchange_maybe_new_event(con, now):
    row = con.execute("SELECT value FROM exchange_meta WHERE key='next_event_at' FOR UPDATE").fetchone()
    if row is None or now < row["value"]:
        return
    corp = random.choice(WORLD_CORPORATIONS)
    tpl = random.choice(EXCHANGE_EVENT_TEMPLATES)
    con.execute("""
        INSERT INTO corp_events(corp_id,title,kind,scale,revenue_mult,expense_mult,starts_at,ends_at)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
        (corp["id"], tpl["title"], tpl["kind"], tpl["scale"], tpl["revenue"], tpl["expense"],
         now, now + EXCHANGE_EVENT_DURATION[tpl["scale"]]))
    con.execute("UPDATE exchange_meta SET value=%s WHERE key='next_event_at'", (now + EXCHANGE_EVENT_INTERVAL,))


def exchange_accrue(con, now):
    """Accrue corporate profit up to `now`, update quotes and maybe generate an event."""
    corps = con.execute("SELECT * FROM world_corporations ORDER BY id FOR UPDATE").fetchall()
    start = con.execute("SELECT value FROM exchange_meta WHERE key='dividend_start'").fetchone()['value']
    for corp in corps:
        cid = corp['id']
        last = corp['last_update']
        if now <= last: continue
        events = con.execute("SELECT * FROM corp_events WHERE corp_id=%s AND ends_at>%s AND starts_at<%s",(cid,last,now)).fetchall()
        def profit_between(lo, hi):
            if hi <= lo: return 0
            cuts = sorted({lo,hi} | {t for ev in events for t in (ev['starts_at'],ev['ends_at']) if lo<t<hi})
            total = 0
            for a,b in zip(cuts,cuts[1:]):
                rm,em=1.0,1.0
                for ev in events:
                    if ev['starts_at']<=a<ev['ends_at']:
                        rm*=float(ev['revenue_mult']); em*=float(ev['expense_mult'])
                total += (corp['revenue_hour']*rm-corp['expense_hour']*em)*(b-a)/3600
            return round(total)
        profit = profit_between(last,now)
        con.execute("INSERT INTO corp_profit_log(corp_id,period_end,profit) VALUES(%s,%s,%s)",(cid,now,profit))
        if now>max(last,start):
            day_end = dividend_boundary(now-1)
            con.execute("INSERT INTO dividend_profit(corp_id,day_end,profit) VALUES(%s,%s,%s) ON CONFLICT(corp_id,day_end) DO UPDATE SET profit=dividend_profit.profit+EXCLUDED.profit",(cid,day_end,profit_between(max(last,start),now)))
        con.execute("DELETE FROM corp_profit_log WHERE corp_id=%s AND period_end<=%s",
                    (cid, now - EXCHANGE_PROFIT_WINDOW))
        profit14 = con.execute("SELECT COALESCE(SUM(profit),0) AS total FROM corp_profit_log WHERE corp_id=%s",
                               (cid,)).fetchone()["total"]

        # Capitalization = 12 x 14-day net profit; price = capitalization / shares.
        raw_price = max(EXCHANGE_CAP_MULTIPLIER * float(profit14) / corp["shares_total"], EXCHANGE_MIN_PRICE)

        day_open = float(corp["day_open_price"])
        day_open_at = corp["day_open_at"]
        if now - day_open_at >= EXCHANGE_DAY:
            day_open = float(corp["last_price"])
            day_open_at = now
        price = min(max(raw_price, day_open * (1 - EXCHANGE_DAILY_LIMIT)), day_open * (1 + EXCHANGE_DAILY_LIMIT))
        price = max(price, EXCHANGE_MIN_PRICE)

        con.execute("""
            UPDATE world_corporations
            SET cash=cash+%s, last_price=%s, day_open_price=%s, day_open_at=%s, last_update=%s
            WHERE id=%s""",
            (profit, round(price, 4), round(day_open, 4), day_open_at, now, cid))

    exchange_maybe_new_event(con, now)


def exchange_quote(corp):
    price = float(corp["last_price"])
    open_price = float(corp["day_open_price"])
    change = (price / open_price - 1) * 100 if open_price > 0 else 0.0
    return price, change


def exchange_arrow(change):
    return "▲" if change >= 0 else "▼"


class ExchangeAmountSetup(StatesGroup):
    waiting_for_amount = State()


def exchange_total_cost(qty, price):
    cost = int(round(price * qty))
    return cost + int(round(cost * EXCHANGE_FEE_RATE))


def exchange_max_affordable(cash, price, available):
    qty = min(int(available), int(cash / (price * (1 + EXCHANGE_FEE_RATE))) + 1)
    while qty > 0 and exchange_total_cost(qty, price) > cash:
        qty -= 1
    return max(qty, 0)


def exchange_trade(user_id, corp_id, side, qty):
    if corp_id not in EXCHANGE_CORP_IDS or (qty != "all" and (not isinstance(qty, int) or qty < 1)):
        return False, "Неизвестная компания или объём."
    now = int(time.time())
    with connect() as con:
        exchange_settle_all(con, now)
        now = int(time.time())
        corp = con.execute("SELECT * FROM world_corporations WHERE id=%s", (corp_id,)).fetchone()
        player = con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE", (user_id,)).fetchone()
        if player is None:
            return False, "Сначала откройте игру через /start."
        holding = con.execute(
            "SELECT shares,total_cost FROM stock_holdings WHERE user_id=%s AND corp_id=%s FOR UPDATE",
            (user_id, corp_id)).fetchone()

        price = float(corp["last_price"])
        if side == "buy" and corp["shares_available"] < 1:
            return False, "Все акции этой компании выкуплены. Купить их пока нельзя."
        if qty == "all":
            if side == "buy":
                qty = exchange_max_affordable(player["cash"], price, corp["shares_available"])
                if qty < 1:
                    return False, "Недостаточно наличных даже на одну акцию."
            else:
                qty = holding["shares"] if holding else 0
                if qty < 1:
                    return False, "У вас нет акций для продажи."
        cost = int(round(price * qty))
        fee = int(round(cost * EXCHANGE_FEE_RATE))

        if side == "buy":
            total = cost + fee
            if corp["shares_available"] < qty:
                return False, f"В свободном обращении сейчас только {corp['shares_available']:,} акций."
            if player["cash"] < total:
                return False, f"Недостаточно наличных. Нужно ${total:,}."
            con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s", (total, user_id))
            con.execute("UPDATE world_corporations SET shares_available=shares_available-%s WHERE id=%s",
                        (qty, corp_id))
            con.execute("""
                INSERT INTO stock_holdings(user_id,corp_id,shares,total_cost) VALUES(%s,%s,%s,%s)
                ON CONFLICT (user_id,corp_id) DO UPDATE SET
                    shares=stock_holdings.shares+EXCLUDED.shares,
                    total_cost=stock_holdings.total_cost+EXCLUDED.total_cost""",
                (user_id, corp_id, qty, cost))
            con.execute("INSERT INTO stock_lots(user_id,corp_id,shares,acquired_at) VALUES(%s,%s,%s,%s)",(user_id,corp_id,qty,now))
            message = f"Куплено {qty} акций за ${total:,} (комиссия ${fee:,})."
        else:
            if holding is None or holding["shares"] < qty:
                return False, "Недостаточно акций для продажи."
            total = cost - fee
            cost_basis = int(round(holding["total_cost"] * qty / holding["shares"]))
            con.execute("UPDATE players SET cash=cash+%s WHERE user_id=%s", (total, user_id))
            con.execute("UPDATE world_corporations SET shares_available=shares_available+%s WHERE id=%s",
                        (qty, corp_id))
            if holding["shares"] == qty:
                con.execute("DELETE FROM stock_holdings WHERE user_id=%s AND corp_id=%s", (user_id, corp_id))
            else:
                con.execute("""UPDATE stock_holdings SET shares=shares-%s, total_cost=total_cost-%s
                               WHERE user_id=%s AND corp_id=%s""", (qty, cost_basis, user_id, corp_id))
            remaining = qty
            for lot in con.execute("SELECT * FROM stock_lots WHERE user_id=%s AND corp_id=%s ORDER BY acquired_at,id FOR UPDATE",(user_id,corp_id)).fetchall():
                take = min(remaining,lot["shares"])
                if take == lot["shares"]:
                    con.execute("DELETE FROM stock_lots WHERE id=%s",(lot["id"],))
                else:
                    con.execute("UPDATE stock_lots SET shares=shares-%s WHERE id=%s",(take,lot["id"]))
                remaining -= take
                if not remaining: break
            if remaining: raise RuntimeError("Stock lot mismatch")
            message = f"Продано {qty} акций, получено ${total:,} (комиссия ${fee:,})."

        con.execute("""
            INSERT INTO stock_trades(user_id,corp_id,side,shares,price,fee,total,created_at)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
            (user_id, corp_id, side, qty, round(price, 4), fee, total, now))
    return True, message


def exchange_home_view(con):
    corps = con.execute("SELECT * FROM world_corporations ORDER BY name").fetchall()
    lines = [
        "📊 <b>Фондовая биржа Economy Life</b>",
        "Котировки мировых корпораций. Цена зависит от их прибыли за 14 дней и игровых событий.",
        "",
    ]
    buttons = []
    for c in corps:
        price, change = exchange_quote(c)
        lines.append(f"{c['name']}: <b>${price:,.2f}</b> {exchange_arrow(change)} {change:+.2f}%")
        buttons.append([InlineKeyboardButton(text=f"{c['name']} · ${price:,.2f}", callback_data=f"exch_corp:{c['id']}")])
    buttons.append([
        InlineKeyboardButton(text="💼 Мой портфель", callback_data="exch_portfolio"),
        InlineKeyboardButton(text="🧾 История сделок", callback_data="exch_history"),
    ])
    buttons.append([InlineKeyboardButton(text="🏢 Компании игроков", callback_data="ipo_market")])
    buttons.append([InlineKeyboardButton(text="💰 Дивиденды", callback_data="exch_dividends")])
    buttons.append([InlineKeyboardButton(text="⬅️ В банк", callback_data="bank")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


def exchange_corp_view(con, user_id, corp_id):
    now = int(time.time())
    corp = con.execute("SELECT * FROM world_corporations WHERE id=%s", (corp_id,)).fetchone()
    if corp is None:
        return None
    price, change = exchange_quote(corp)
    holding = con.execute("SELECT shares FROM stock_holdings WHERE user_id=%s AND corp_id=%s",
                          (user_id, corp_id)).fetchone()
    my_shares = holding["shares"] if holding else 0
    events = con.execute(
        "SELECT * FROM corp_events WHERE corp_id=%s AND ends_at>%s ORDER BY starts_at DESC",
        (corp_id, now)).fetchall()
    profit_hour = corp["revenue_hour"] - corp["expense_hour"]
    capitalization = price * corp["shares_total"]

    lines = [
        f"🏢 <b>{corp['name']}</b>",
        f"Отрасль: {corp['industry']}",
        "",
        f"Котировка: <b>${price:,.2f}</b> {exchange_arrow(change)} {change:+.2f}% за день",
        f"Капитализация: ${capitalization:,.0f}",
        f"Акций в свободном обращении: {corp['shares_available']:,} из {corp['shares_total']:,}",
        f"Базовая прибыль: ${profit_hour:,} в час",
        f"Денежные резервы: ${corp['cash']:,}",
        f"Ваш пакет: {my_shares:,} акций",
    ]
    if events:
        lines += ["", "<b>Активные события:</b>"]
        for ev in events:
            hours_left = max(1, (ev["ends_at"] - now + 3599) // 3600)
            icon = EXCHANGE_EVENT_ICON.get(ev["kind"], "•")
            lines.append(f"{icon} {ev['title']}, ещё {hours_left} ч.")
    else:
        lines += ["", "Активных событий нет."]
    if corp["shares_available"] < 1:
        lines += ["", "🚫 <b>Все акции выкуплены.</b> Покупка недоступна, можно только продать свой пакет."]
    lines += ["", "Комиссия 1% при покупке и продаже."]

    buy_row = [InlineKeyboardButton(text=f"Купить {q}", callback_data=f"exch_buy:{corp_id}:{q}") for q in EXCHANGE_TRADE_SIZES]
    buy_row.append(InlineKeyboardButton(text="✏️ Своё", callback_data=f"exch_custom:buy:{corp_id}"))
    sell_row = [InlineKeyboardButton(text=f"Продать {q}", callback_data=f"exch_sell:{corp_id}:{q}") for q in EXCHANGE_TRADE_SIZES]
    sell_row.append(InlineKeyboardButton(text="✏️ Своё", callback_data=f"exch_custom:sell:{corp_id}"))
    if corp["shares_available"] < 1:
        kb_rows = [sell_row]
    else:
        kb_rows = [[InlineKeyboardButton(text="💰 Купить на все деньги", callback_data=f"exch_buy:{corp_id}:all")], buy_row, sell_row]
    kb = InlineKeyboardMarkup(inline_keyboard=[
        *kb_rows,
        [InlineKeyboardButton(text="⬅️ К котировкам", callback_data="exchange")],
    ])
    return "\n".join(lines), kb


async def exchange_safe_edit(call, text, kb):
    try:
        await call.message.edit_text(text, reply_markup=kb)
    except Exception as exc:
        log.info("Exchange message not updated: %s", exc)


@router.callback_query(F.data == "exchange")
async def exchange_home(call: CallbackQuery):
    get_player(call.from_user)
    with connect() as con:
        exchange_settle_all(con, int(time.time()))
        text, kb = exchange_home_view(con)
    await exchange_safe_edit(call, text, kb)
    await call.answer()


@router.callback_query(F.data.startswith("exch_corp:"))
async def exchange_corp(call: CallbackQuery):
    corp_id = call.data.split(":", 1)[1]
    get_player(call.from_user)
    with connect() as con:
        exchange_settle_all(con, int(time.time()))
        view = exchange_corp_view(con, call.from_user.id, corp_id)
    if view is None:
        await call.answer("Компания не найдена.", show_alert=True)
        return
    await exchange_safe_edit(call, *view)
    await call.answer()


async def exchange_trade_handler(call: CallbackQuery, side: str):
    try:
        _, corp_id, qty_text = call.data.split(":")
        qty = "all" if qty_text == "all" else int(qty_text)
    except ValueError:
        await call.answer("Неверный запрос.", show_alert=True)
        return
    get_player(call.from_user)
    ok, message = exchange_trade(call.from_user.id, corp_id, side, qty)
    with connect() as con:
        view = exchange_corp_view(con, call.from_user.id, corp_id)
    if view is not None:
        await exchange_safe_edit(call, *view)
    await call.answer(message, show_alert=not ok)


@router.callback_query(F.data.startswith("exch_buy:"))
async def exchange_buy(call: CallbackQuery):
    await exchange_trade_handler(call, "buy")


@router.callback_query(F.data.startswith("exch_sell:"))
async def exchange_sell(call: CallbackQuery):
    await exchange_trade_handler(call, "sell")


@router.callback_query(F.data == "exch_portfolio")
async def exchange_portfolio(call: CallbackQuery):
    get_player(call.from_user)
    with connect() as con:
        exchange_settle_all(con, int(time.time()))
        rows = con.execute("""
            SELECT h.shares, h.total_cost, c.name, c.last_price
            FROM stock_holdings h JOIN world_corporations c ON c.id=h.corp_id
            WHERE h.user_id=%s ORDER BY c.name""", (call.from_user.id,)).fetchall()
    lines = ["💼 <b>Инвестиционный портфель</b>", ""]
    if not rows:
        lines.append("Акций пока нет. Откройте котировки на бирже и купите пакет.")
    total_value = total_cost = 0
    for r in rows:
        value = int(round(float(r["last_price"]) * r["shares"]))
        pnl = value - r["total_cost"]
        avg = r["total_cost"] / r["shares"]
        total_value += value
        total_cost += r["total_cost"]
        lines.append(f"{r['name']}: {r['shares']:,} шт., средняя ${avg:,.2f}, стоимость ${value:,}, результат ${pnl:+,}")
    if rows:
        lines += ["", f"Итого: ${total_value:,} (вложено ${total_cost:,}, результат ${total_value - total_cost:+,})"]
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ К котировкам", callback_data="exchange")]])
    await exchange_safe_edit(call, "\n".join(lines), kb)
    await call.answer()


@router.callback_query(F.data == "exch_dividends")
async def exchange_dividends(call: CallbackQuery):
    get_player(call.from_user)
    with connect() as con:
        rows = con.execute("SELECT d.*,c.name FROM dividend_payments d JOIN world_corporations c ON c.id=d.corp_id WHERE user_id=%s ORDER BY day_end DESC,corp_id LIMIT 10",(call.from_user.id,)).fetchall()
    lines = ["💰 <b>Дивиденды</b>", "30% прибыли · налог 5% · владение от 24 ч · выплаты 00:00 МСК", "Последние 10 выплат:"]
    for r in rows:
        day = datetime.fromtimestamp(r['day_end']+10800,tz=timezone.utc).strftime('%d.%m.%Y')
        lines.append(f"{day} · {r['name']} · {r['shares']:,} акций: ${r['gross']:,}, налог ${r['tax']:,}, на счёт ${r['net']:,}")
    if not rows: lines.append("Выплат пока нет.")
    await exchange_safe_edit(call,"\n".join(lines),InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ К котировкам",callback_data="exchange")]]))
    await call.answer()


@router.callback_query(F.data == "exch_history")
async def exchange_history(call: CallbackQuery):
    get_player(call.from_user)
    with connect() as con:
        rows = con.execute("""
            SELECT t.side, t.shares, t.price, t.fee, t.created_at, c.name
            FROM stock_trades t JOIN world_corporations c ON c.id=t.corp_id
            WHERE t.user_id=%s ORDER BY t.id DESC LIMIT 10""", (call.from_user.id,)).fetchall()
    lines = ["🧾 <b>История сделок</b> (время UTC)", ""]
    if not rows:
        lines.append("Сделок пока не было.")
    for r in rows:
        when = datetime.fromtimestamp(r["created_at"], tz=timezone.utc).strftime("%d.%m %H:%M")
        side = "Покупка" if r["side"] == "buy" else "Продажа"
        lines.append(f"{when} · {side} {r['name']}: {r['shares']:,} шт. по ${float(r['price']):,.2f}, комиссия ${r['fee']:,}")
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ К котировкам", callback_data="exchange")]])
    await exchange_safe_edit(call, "\n".join(lines), kb)
    await call.answer()


@router.callback_query(F.data.startswith("exch_custom:"))
async def exchange_custom_start(call: CallbackQuery, state):
    try:
        _, side, corp_id = call.data.split(":")
    except ValueError:
        await call.answer("Неверный запрос.", show_alert=True)
        return
    if side not in ("buy", "sell") or corp_id not in EXCHANGE_CORP_IDS:
        await call.answer("Операция недоступна.", show_alert=True)
        return
    get_player(call.from_user)
    await state.set_state(ExchangeAmountSetup.waiting_for_amount)
    await state.update_data(exch_side=side, exch_corp=corp_id)
    word = "купить" if side == "buy" else "продать"
    await call.message.answer(f"Введи количество акций, которое хочешь {word}, целым числом, например: 250.\nОтмена: /cancel")
    await call.answer()


@router.message(Command("cancel"), ExchangeAmountSetup.waiting_for_amount)
async def exchange_custom_cancel(message: Message, state):
    await state.clear()
    await message.answer("Ввод количества отменён.")


@router.message(ExchangeAmountSetup.waiting_for_amount)
async def exchange_custom_amount(message: Message, state):
    raw = (message.text or "").strip().replace(" ", "").replace(",", "")
    if not raw.isdigit() or not (1 <= int(raw) <= 1_000_000_000):
        await message.answer("Введи целое положительное количество акций или /cancel.")
        return
    data = await state.get_data()
    side, corp_id = data.get("exch_side"), data.get("exch_corp")
    await state.clear()
    if side not in ("buy", "sell") or corp_id not in EXCHANGE_CORP_IDS:
        await message.answer("Операция устарела. Откройте биржу заново.")
        return
    ok, result = exchange_trade(message.from_user.id, corp_id, side, int(raw))
    with connect() as con:
        view = exchange_corp_view(con, message.from_user.id, corp_id)
    text, kb = view
    await message.answer(("✅ " if ok else "⚠️ ") + result + "\n\n" + text, reply_markup=kb)


@router.callback_query(F.data == "home")
async def home(call: CallbackQuery):
    await call.message.edit_text("🏙️ <b>Главное меню Economy Life</b>", reply_markup=keyboard())
    await call.answer()


# ===== Фоновый расчёт биржи =====
EXCHANGE_TICK_SECONDS = 60



# IPO stage 1: prospective operating history and eligibility. No shares issued yet.
def ipo_init_db(con):
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_observation (
        user_id BIGINT PRIMARY KEY REFERENCES player_companies(user_id),
        started_at BIGINT NOT NULL, last_at BIGINT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_daily (
        user_id BIGINT NOT NULL REFERENCES player_companies(user_id), day_end BIGINT NOT NULL,
        revenue_seconds NUMERIC NOT NULL DEFAULT 0, expense_seconds NUMERIC NOT NULL DEFAULT 0,
        observed_seconds BIGINT NOT NULL DEFAULT 0, PRIMARY KEY(user_id,day_end))""")

    con.execute("""CREATE TABLE IF NOT EXISTS ipo_public (
        user_id BIGINT PRIMARY KEY REFERENCES player_companies(user_id),
        listed_at BIGINT NOT NULL, price_cents BIGINT NOT NULL CHECK(price_cents>0),
        issued BIGINT NOT NULL DEFAULT 1000000, available BIGINT NOT NULL DEFAULT 300000,
        treasury BIGINT NOT NULL DEFAULT 0, CHECK(available>=0 AND available<=issued))""")
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_holdings (
        company_id BIGINT REFERENCES ipo_public(user_id), user_id BIGINT REFERENCES players(user_id),
        quantity BIGINT NOT NULL CHECK(quantity>=0), PRIMARY KEY(company_id,user_id))""")
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_primary_trades (
        id BIGSERIAL PRIMARY KEY, company_id BIGINT REFERENCES ipo_public(user_id),
        user_id BIGINT REFERENCES players(user_id), quantity BIGINT NOT NULL,
        amount BIGINT NOT NULL, created_at BIGINT NOT NULL)""")

    con.execute("""CREATE TABLE IF NOT EXISTS ipo_lots (
        id BIGSERIAL PRIMARY KEY, company_id BIGINT NOT NULL, user_id BIGINT NOT NULL,
        quantity BIGINT NOT NULL CHECK(quantity>=0), cost BIGINT NOT NULL, acquired_at BIGINT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_orders (
        company_id BIGINT NOT NULL, user_id BIGINT NOT NULL, quantity BIGINT NOT NULL CHECK(quantity>0),
        created_at BIGINT NOT NULL, PRIMARY KEY(company_id,user_id))""")
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_secondary (
        id BIGSERIAL PRIMARY KEY, company_id BIGINT NOT NULL, seller BIGINT NOT NULL, buyer BIGINT NOT NULL,
        quantity BIGINT NOT NULL, amount BIGINT NOT NULL, tax BIGINT NOT NULL, created_at BIGINT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_stage3_meta (company_id BIGINT PRIMARY KEY, next_day BIGINT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_dividends (company_id BIGINT, user_id BIGINT, day_end BIGINT,
        gross BIGINT NOT NULL, tax BIGINT NOT NULL, PRIMARY KEY(company_id,user_id,day_end))""")
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_quotes (
        company_id BIGINT PRIMARY KEY REFERENCES ipo_public(user_id), last_at BIGINT NOT NULL,
        day_end BIGINT NOT NULL, open_cents BIGINT NOT NULL, profit NUMERIC NOT NULL,
        assets NUMERIC NOT NULL, prestige BIGINT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_quote_history (
        company_id BIGINT NOT NULL, quoted_at BIGINT NOT NULL, price_cents BIGINT NOT NULL,
        PRIMARY KEY(company_id,quoted_at))""")
    for c in con.execute("SELECT * FROM ipo_public ORDER BY user_id").fetchall():
        ipo_stage3_seed(con,c,int(time.time()))


def ipo_stage3_seed(con,c,now):
    cid=c['user_id']
    if not con.execute("INSERT INTO ipo_stage3_meta VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING company_id",(cid,dividend_boundary(now))).fetchone(): return
    for h in con.execute("SELECT * FROM ipo_holdings WHERE company_id=%s",(cid,)).fetchall():
        uid=h['user_id']; remaining=h['quantity']
        if uid==cid:
            q=min(remaining,700000); remaining-=q
            if q: con.execute("INSERT INTO ipo_lots(company_id,user_id,quantity,cost,acquired_at) VALUES(%s,%s,%s,0,%s)",(cid,uid,q,c['listed_at']))
        for t in con.execute("SELECT * FROM ipo_primary_trades WHERE company_id=%s AND user_id=%s ORDER BY id",(cid,uid)).fetchall():
            q=min(remaining,t['quantity']); remaining-=q
            if q: con.execute("INSERT INTO ipo_lots(company_id,user_id,quantity,cost,acquired_at) VALUES(%s,%s,%s,%s,%s)",(cid,uid,q,t['amount']*q//t['quantity'],t['created_at']))
        if remaining: con.execute("INSERT INTO ipo_lots(company_id,user_id,quantity,cost,acquired_at) VALUES(%s,%s,%s,0,%s)",(cid,uid,remaining,now))


def ipo_stage3_pay(con,c,now):
    cid=c['user_id']; ipo_stage3_seed(con,c,now)
    if solvency_closed(con,cid): return
    day=con.execute("SELECT next_day FROM ipo_stage3_meta WHERE company_id=%s FOR UPDATE",(cid,)).fetchone()['next_day']
    while day<=now:
        d=con.execute("SELECT * FROM ipo_daily WHERE user_id=%s AND day_end=%s",(cid,day)).fetchone()
        pool=min(max(0,c['treasury']),max(0,int((d['revenue_seconds']-d['expense_seconds'])/3600))*30//100) if d and day-86400>=c['listed_at'] else 0
        if loss_streak(con,cid,day)>=7 or c['treasury']<0: pool=0
        for h in con.execute("SELECT user_id,SUM(quantity) AS q FROM ipo_lots WHERE company_id=%s AND acquired_at<=%s AND quantity>0 GROUP BY user_id ORDER BY user_id",(cid,day-86400)).fetchall():
            gross=pool*int(h['q'])//c['issued']; tax=gross*5//100
            if gross:
                con.execute("INSERT INTO ipo_dividends VALUES(%s,%s,%s,%s,%s)",(cid,h['user_id'],day,gross,tax))
                con.execute("UPDATE players SET bank=bank+%s WHERE user_id=%s",(gross-tax,h['user_id']))
                con.execute("UPDATE ipo_public SET treasury=treasury-%s WHERE user_id=%s",(gross,cid)); c['treasury']-=gross
        day+=86400
        con.execute("UPDATE ipo_stage3_meta SET next_day=%s WHERE company_id=%s",(day,cid))


def ipo_public_row(con, uid):
    return con.execute("SELECT * FROM ipo_public WHERE user_id=%s",(uid,)).fetchone()


def ipo_collect_public(con, uid, now):
    # Caller holds the company advisory lock.
    if not ipo_public_row(con,uid) or solvency_closed(con,uid): return
    r=e=0
    for b in con.execute("SELECT * FROM company_branches WHERE user_id=%s FOR UPDATE",(uid,)).fetchall():
        hours=max(0,now-b['last_collect'])//3600
        if hours:
            r+=hours*b['hourly_revenue']; e+=hours*b['hourly_expense']
            con.execute("UPDATE company_branches SET last_collect=last_collect+%s WHERE id=%s",(hours*3600,b['id']))
    if r or e:
        con.execute("UPDATE ipo_public SET treasury=treasury+%s WHERE user_id=%s",(r-e,uid))
        con.execute("UPDATE player_companies SET total_revenue=total_revenue+%s,total_expenses=total_expenses+%s,prestige=prestige+%s WHERE user_id=%s",(r,e,max(0,(r-e)//1000),uid))


def ipo_record(con, uid, now):
    con.execute("SELECT pg_advisory_xact_lock(%s)", (uid,))
    if not con.execute("SELECT 1 FROM player_companies WHERE user_id=%s",(uid,)).fetchone():
        return
    con.execute("INSERT INTO ipo_observation VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",(uid,now,now))
    row=con.execute("SELECT * FROM ipo_observation WHERE user_id=%s FOR UPDATE",(uid,)).fetchone()
    last=row['last_at']
    rates=con.execute("SELECT COALESCE(SUM(hourly_revenue),0) AS r, COALESCE(SUM(hourly_expense),0) AS e FROM company_branches WHERE user_id=%s",(uid,)).fetchone()
    while last<now:
        boundary=dividend_boundary(last)
        stop=min(now,boundary)
        duration=stop-last
        if duration<=0: raise RuntimeError('Invalid IPO day boundary')
        con.execute("""INSERT INTO ipo_daily VALUES(%s,%s,%s,%s,%s)
            ON CONFLICT(user_id,day_end) DO UPDATE SET
            revenue_seconds=ipo_daily.revenue_seconds+EXCLUDED.revenue_seconds,
            expense_seconds=ipo_daily.expense_seconds+EXCLUDED.expense_seconds,
            observed_seconds=ipo_daily.observed_seconds+EXCLUDED.observed_seconds""",
            (uid,boundary,rates['r']*duration,rates['e']*duration,duration))
        last=stop
    con.execute("UPDATE ipo_observation SET last_at=GREATEST(last_at,%s) WHERE user_id=%s",(now,uid))


def ipo_assessment(con, uid, now):
    ipo_record(con,uid,now)
    c=con.execute("SELECT * FROM player_companies WHERE user_id=%s",(uid,)).fetchone()
    if not c: return None
    end=dividend_boundary(now)-86400
    days=con.execute("SELECT * FROM ipo_daily WHERE user_id=%s AND day_end>%s AND day_end<=%s ORDER BY day_end",(uid,end-7*86400,end)).fetchall()
    profits=[int((d['revenue_seconds']-d['expense_seconds'])/3600) for d in days if d['observed_seconds']==86400]
    avg=sum(profits)//7
    assets=int(con.execute("SELECT COALESCE(SUM(purchase_cost),0) AS n FROM company_branches WHERE user_id=%s",(uid,)).fetchone()['n'])
    # Provisional dollar-denominated valuation components; not a market quote.
    valuation=max(0,(40*max(0,avg)*365+30*assets+20*c['prestige']*1000+10*assets*c['reputation']//100)//100)
    cash=con.execute("SELECT cash FROM players WHERE user_id=%s",(uid,)).fetchone()['cash']
    checks=[(now-c['created_at']>=14*86400,'Возраст компании: 14 дней'),(c['prestige']>=7500,'Престиж: 7 500'),(valuation>=5000000,'Оценка: $5 000 000'),(len(profits)==7 and all(x>0 for x in profits),'7 полных прибыльных дней'),(cash>=250000,'Средства на IPO: $250 000')]
    return valuation,assets,avg,len(profits),checks


@router.callback_query(F.data == 'ipo_status')
async def ipo_status(call: CallbackQuery):
    with connect() as con:
        result=ipo_assessment(con,call.from_user.id,int(time.time()))
    if result is None:
        await call.answer('Сначала создай компанию.',show_alert=True); return
    valuation,assets,avg,count,checks=result
    lines=['📈 <b>Подготовка к IPO</b>',f'Предварительная оценка: ${valuation:,}',f'Активы: ${assets:,}',f'Средняя операционная прибыль: ${avg:,}/день',f'Полных дней наблюдения: {count}/7','']
    lines.extend(('✅ ' if ok else '❌ ')+label for ok,label in checks)
    with connect() as con:
        public=ipo_public_row(con,call.from_user.id)
    if public:
        lines=['📈 <b>Публичная компания</b>',f"Корпоративный бюджет: ${public['treasury']:,}",f"Цена размещения: ${public['price_cents']/100:.2f}",f"Доступно акций: {public['available']:,}"]
    rows=[[InlineKeyboardButton(text='⬅️ К компании',callback_data='business')]]
    if not public and all(ok for ok,_ in checks):
        rows.insert(0,[InlineKeyboardButton(text='Подтвердить IPO ($250 000)',callback_data='ipo_launch')])
    await call.message.edit_text('\n'.join(lines),reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data == 'ipo_launch')
async def ipo_launch(call: CallbackQuery):
    uid=call.from_user.id; now=int(time.time())
    with connect() as con:
        con.execute("SELECT pg_advisory_xact_lock(%s)",(uid,))
        if ipo_public_row(con,uid):
            await call.answer('Компания уже публичная.',show_alert=True); return
        con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE",(uid,))
        result=ipo_assessment(con,uid,now)
        if not result or not all(ok for ok,_ in result[4]):
            await call.answer('Требования IPO не выполнены.',show_alert=True); return
        price=max(1,(result[0]*100+500000)//1000000)
        con.execute("UPDATE players SET cash=cash-250000 WHERE user_id=%s",(uid,))
        con.execute("INSERT INTO ipo_public(user_id,listed_at,price_cents) VALUES(%s,%s,%s)",(uid,now,price))
        con.execute("INSERT INTO ipo_holdings VALUES(%s,%s,700000)",(uid,uid))
        ipo_stage3_seed(con,ipo_public_row(con,uid),now)
        # Uncollected private income is settled under the old rules before switching.
        r=e=0
        for b in con.execute("SELECT * FROM company_branches WHERE user_id=%s FOR UPDATE",(uid,)).fetchall():
            h=min(86400,max(0,now-b['last_collect']))//3600
            r+=h*b['hourly_revenue']; e+=h*b['hourly_expense']
        con.execute("UPDATE players SET cash=cash+%s WHERE user_id=%s",(max(0,r-e),uid))
        con.execute("UPDATE player_companies SET total_revenue=total_revenue+%s,total_expenses=total_expenses+%s WHERE user_id=%s",(r,e,uid))
        con.execute("UPDATE company_branches SET last_collect=%s WHERE user_id=%s",(now,uid))
    await call.message.edit_text('✅ IPO завершено. Основателю начислено 700 000 акций, 300 000 доступны инвесторам.',reply_markup=company_keyboard(uid))
    await call.answer()


@router.callback_query(F.data == 'ipo_market')
async def ipo_market(call: CallbackQuery):
    with connect() as con:
        companies=con.execute("SELECT p.*,c.name FROM ipo_public p JOIN player_companies c USING(user_id) WHERE NOT EXISTS (SELECT 1 FROM ipo_solvency z WHERE z.company_id=p.user_id AND z.status='bankrupt') ORDER BY p.user_id LIMIT 30").fetchall()
    rows=[[InlineKeyboardButton(text=f"{c['name']} · ${c['price_cents']/100:.2f}",callback_data=f"ipo_view:{c['user_id']}")] for c in companies]
    rows.append([InlineKeyboardButton(text='📊 Рейтинг компаний',callback_data='report_rank')])
    rows.append([InlineKeyboardButton(text='Архив банкротств',callback_data='solv_archive')])
    rows.append([InlineKeyboardButton(text='⬅️ Биржа',callback_data='exchange')])
    await call.message.edit_text('🏢 Компании игроков — фондовая биржа' if companies else 'Публичных компаний пока нет.',reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith('ipo_view:'))
async def ipo_view(call: CallbackQuery):
    uid=int(call.data.split(':')[1])
    with connect() as con:
        c=con.execute("SELECT p.*,c.name,q.open_cents FROM ipo_public p JOIN player_companies c USING(user_id) LEFT JOIN ipo_quotes q ON q.company_id=p.user_id WHERE p.user_id=%s",(uid,)).fetchone()
        h=con.execute("SELECT quantity FROM ipo_holdings WHERE company_id=%s AND user_id=%s",(uid,call.from_user.id)).fetchone()
        spo=con.execute('SELECT * FROM ipo_spo WHERE company_id=%s AND remaining>0 ORDER BY id DESC LIMIT 1',(uid,)).fetchone()
        right=con.execute('SELECT * FROM ipo_spo_rights WHERE spo_id=%s AND user_id=%s',(spo['id'],call.from_user.id)).fetchone() if spo else None
    if not c: await call.answer('Компания не найдена'); return
    with connect() as con:
        if solvency_closed(con,uid): await call.answer('Компания ликвидирована',show_alert=True); return
    limit=c['available'] if not spo or time.time()>=spo['priority_until'] else (right['quota']-right['used'] if right else 0)
    rows=[[InlineKeyboardButton(text=f'Купить {q} акций',callback_data=f'ipo_buy:{uid}:{q}')] for q in (1,10,100,1000,10000) if q<=min(c['available'],limit)]
    rows.extend([[InlineKeyboardButton(text='Продать / снять заявку',callback_data=f'ipo_offer:{uid}')],[InlineKeyboardButton(text='Заявки продавцов',callback_data=f'ipo_orders:{uid}')],[InlineKeyboardButton(text='Мои дивиденды',callback_data=f'ipo_div:{uid}')]])
    rows.append([InlineKeyboardButton(text='📊 Финансовые отчёты',callback_data=f'report_view:{uid}:1')])
    rows.append([InlineKeyboardButton(text='Финансовое состояние',callback_data=f'solv_view:{uid}')])
    rows.append([InlineKeyboardButton(text='🏛 Управление',callback_data=f'gov_view:{uid}')])
    rows.append([InlineKeyboardButton(text='⬅️ Компании',callback_data='ipo_market')])
    await call.message.edit_text(f"🏢 <b>{html.escape(c['name'])}</b>\nЦена: ${c['price_cents']/100:.2f}\nЗа сутки: {(c['price_cents']/ (c['open_cents'] or c['price_cents'])-1)*100:+.2f}%\nКапитализация: ${c['price_cents']*c['issued']/100:,.2f}\nСвободно: {c['available']:,}\nВаши акции: {h['quantity'] if h else 0:,}\nБюджет: ${c['treasury']:,}\nВторичная торговля: заявки игроков.\n"+(f"SPO: цена ${spo['price_cents']/100:.2f}, остаток {spo['remaining']:,}, доступно вам {limit:,}" if spo else ""),reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith('ipo_buy:'))
async def ipo_buy(call: CallbackQuery):
    _,cid,qty=call.data.split(':'); cid=int(cid); qty=int(qty); uid=call.from_user.id
    if qty not in (1,10,100,1000,10000): await call.answer('Недопустимое количество'); return
    with connect() as con:
        con.execute("SELECT pg_advisory_xact_lock(%s)",(cid,))
        c=con.execute("SELECT * FROM ipo_public WHERE user_id=%s FOR UPDATE",(cid,)).fetchone()
        if not c or solvency_closed(con,cid) or c['available']<qty: await call.answer('Недостаточно акций',show_alert=True); return
        ipo_record(con,cid,int(time.time())); ipo_collect_public(con,cid,int(time.time())); ipo_stage3_pay(con,ipo_public_row(con,cid),int(time.time()))
        now=int(time.time())
        spo=con.execute('SELECT * FROM ipo_spo WHERE company_id=%s AND remaining>0 ORDER BY id DESC LIMIT 1 FOR UPDATE',(cid,)).fetchone()
        if spo and now<spo['priority_until']:
            right=con.execute('SELECT * FROM ipo_spo_rights WHERE spo_id=%s AND user_id=%s',(spo['id'],uid)).fetchone()
            if not right or qty>right['quota']-right['used']:
                await call.answer('Период преимущественной покупки: недостаточно доступных прав.',show_alert=True); return
        amount=((spo['price_cents'] if spo else c['price_cents'])*qty+99)//100; fee=(amount+99)//100
        emission_fee=((spo['proceeds']+amount)*2//100-spo['proceeds']*2//100) if spo else 0
        p=con.execute("SELECT cash FROM players WHERE user_id=%s FOR UPDATE",(uid,)).fetchone()
        if not p or p['cash']<amount+fee: await call.answer('Недостаточно наличных',show_alert=True); return
        con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s",(amount+fee,uid))
        con.execute("UPDATE ipo_public SET available=available-%s,treasury=treasury+%s WHERE user_id=%s",(qty,amount-emission_fee,cid))
        if spo:
            con.execute('UPDATE ipo_spo SET remaining=remaining-%s,proceeds=proceeds+%s WHERE id=%s',(qty,amount,spo['id']))
            if now<spo['priority_until']: con.execute('UPDATE ipo_spo_rights SET used=used+%s WHERE spo_id=%s AND user_id=%s',(qty,spo['id'],uid))
        con.execute("INSERT INTO ipo_holdings VALUES(%s,%s,%s) ON CONFLICT(company_id,user_id) DO UPDATE SET quantity=ipo_holdings.quantity+EXCLUDED.quantity",(cid,uid,qty))
        con.execute("INSERT INTO ipo_primary_trades(company_id,user_id,quantity,amount,created_at) VALUES(%s,%s,%s,%s,%s)",(cid,uid,qty,amount,int(time.time())))
        con.execute("INSERT INTO ipo_lots(company_id,user_id,quantity,cost,acquired_at) VALUES(%s,%s,%s,%s,%s)",(cid,uid,qty,amount+fee,int(time.time())))
    await call.message.edit_text(f'✅ Куплено {qty:,} акций за ${amount:,}, комиссия ${fee:,}.',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='К компаниям',callback_data='ipo_market')]]))
    await call.answer()


@router.callback_query(F.data.startswith('ipo_offer:'))
async def ipo_offer(call: CallbackQuery):
    cid=int(call.data.split(':')[1]); uid=call.from_user.id
    with connect() as con:
        h=con.execute("SELECT quantity FROM ipo_holdings WHERE company_id=%s AND user_id=%s",(cid,uid)).fetchone()
    rows=[[InlineKeyboardButton(text=f'Выставить {q:,}',callback_data=f'ipo_set:{cid}:{q}')] for q in (1,10,100,1000,10000,100000) if h and q<=h['quantity']]
    rows.extend([[InlineKeyboardButton(text='Снять заявку',callback_data=f'ipo_set:{cid}:0')],[InlineKeyboardButton(text='Назад',callback_data=f'ipo_view:{cid}')]])
    await call.message.edit_text('Выбери количество. Заявка заменяет предыдущую; цена определяется при покупке.',reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); await call.answer()

@router.callback_query(F.data.startswith('ipo_set:'))
async def ipo_set(call: CallbackQuery):
    _,cid,q=call.data.split(':'); cid=int(cid); q=int(q); uid=call.from_user.id
    if q not in (0,1,10,100,1000,10000,100000): await call.answer('Неверное количество'); return
    with connect() as con:
        con.execute("SELECT pg_advisory_xact_lock(%s)",(cid,))
        h=con.execute("SELECT quantity FROM ipo_holdings WHERE company_id=%s AND user_id=%s",(cid,uid)).fetchone()
        if solvency_closed(con,cid): await call.answer("Компания ликвидирована"); return
        if q and (not h or h['quantity']<q): await call.answer('Недостаточно акций'); return
        con.execute("DELETE FROM ipo_orders WHERE company_id=%s AND user_id=%s",(cid,uid))
        if q: con.execute("INSERT INTO ipo_orders VALUES(%s,%s,%s,%s)",(cid,uid,q,int(time.time())))
    await call.answer('Заявка обновлена'); await call.message.edit_text('Заявка обновлена.',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='Назад',callback_data=f'ipo_view:{cid}')]]))

@router.callback_query(F.data.startswith('ipo_orders:'))
async def ipo_orders(call: CallbackQuery):
    cid=int(call.data.split(':')[1]); uid=call.from_user.id
    with connect() as con:
        c=ipo_public_row(con,cid); orders=con.execute("SELECT * FROM ipo_orders WHERE company_id=%s AND user_id<>%s ORDER BY created_at LIMIT 20",(cid,uid)).fetchall()
    if not c: await call.answer('Нет компании'); return
    rows=[[InlineKeyboardButton(text=f"Купить {o['quantity']:,} · ${c['price_cents']/100:.2f}/шт",callback_data=f"ipo_take:{cid}:{o['user_id']}:{o['quantity']}:{c['price_cents']}")] for o in orders]
    rows.append([InlineKeyboardButton(text='Назад',callback_data=f'ipo_view:{cid}')]); await call.message.edit_text('Заявки: покупка всего пакета.',reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); await call.answer()

@router.callback_query(F.data.startswith('ipo_take:'))
async def ipo_take(call: CallbackQuery):
    _,cid,seller,q,price=call.data.split(':'); cid,seller,q,price=map(int,(cid,seller,q,price)); uid=call.from_user.id; now=int(time.time())
    if uid==seller or q<=0: await call.answer('Недопустимая сделка'); return
    with connect() as con:
        con.execute("SELECT pg_advisory_xact_lock(%s)",(cid,)); c=ipo_public_row(con,cid)
        o=con.execute("SELECT * FROM ipo_orders WHERE company_id=%s AND user_id=%s",(cid,seller)).fetchone()
        if not c or solvency_closed(con,cid) or not o or o['quantity']!=q or c['price_cents']!=price: await call.answer('Заявка изменилась',show_alert=True); return
        ipo_record(con,cid,now); ipo_collect_public(con,cid,now); ipo_stage3_pay(con,ipo_public_row(con,cid),now)
        players=con.execute("SELECT user_id,cash FROM players WHERE user_id IN (%s,%s) ORDER BY user_id FOR UPDATE",(uid,seller)).fetchall(); balances={p['user_id']:p['cash'] for p in players}
        amount=(price*q+99)//100; fee=(amount+99)//100
        if balances.get(uid,0)<amount+fee: await call.answer('Недостаточно наличных'); return
        lots=con.execute("SELECT * FROM ipo_lots WHERE company_id=%s AND user_id=%s AND quantity>0 ORDER BY acquired_at,id FOR UPDATE",(cid,seller)).fetchall()
        if sum(l['quantity'] for l in lots)<q: await call.answer('Недостаточно акций'); return
        left=q; basis=0
        for l in lots:
            n=min(left,l['quantity']); cost=l['cost']*n//l['quantity']; basis+=cost; left-=n
            con.execute("UPDATE ipo_lots SET quantity=quantity-%s,cost=cost-%s WHERE id=%s",(n,cost,l['id']))
            if not left: break
        tax=max(0,amount-fee-basis)*5//100
        con.execute("UPDATE players SET cash=cash-%s WHERE user_id=%s",(amount+fee,uid)); con.execute("UPDATE players SET cash=cash+%s WHERE user_id=%s",(amount-fee-tax,seller))
        con.execute("UPDATE ipo_holdings SET quantity=quantity-%s WHERE company_id=%s AND user_id=%s",(q,cid,seller))
        con.execute("INSERT INTO ipo_holdings VALUES(%s,%s,%s) ON CONFLICT(company_id,user_id) DO UPDATE SET quantity=ipo_holdings.quantity+EXCLUDED.quantity",(cid,uid,q))
        con.execute("INSERT INTO ipo_lots(company_id,user_id,quantity,cost,acquired_at) VALUES(%s,%s,%s,%s,%s)",(cid,uid,q,amount+fee,now))
        con.execute("DELETE FROM ipo_orders WHERE company_id=%s AND user_id=%s",(cid,seller)); con.execute("INSERT INTO ipo_secondary(company_id,seller,buyer,quantity,amount,tax,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s)",(cid,seller,uid,q,amount,tax,now))
    await call.answer('Сделка завершена'); await call.message.edit_text(f'Куплено {q:,} акций. Комиссия ${fee:,}.',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='Назад',callback_data=f'ipo_view:{cid}')]]))

@router.callback_query(F.data.startswith('ipo_div:'))
async def ipo_div(call: CallbackQuery):
    cid=int(call.data.split(':')[1]); uid=call.from_user.id
    with connect() as con:
        rows=con.execute("SELECT * FROM ipo_dividends WHERE company_id=%s AND user_id=%s ORDER BY day_end DESC LIMIT 20",(cid,uid)).fetchall()
    lines=[f"{time.strftime('%d.%m.%Y',time.gmtime(r['day_end']+10800))}: ${r['gross']-r['tax']:,} (налог ${r['tax']:,})" for r in rows]
    await call.message.edit_text('Дивиденды\n'+('\n'.join(lines) or 'Выплат пока нет'),reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='Назад',callback_data=f'ipo_view:{cid}')]])); await call.answer()


def ipo_clamp(x):
    return max(-1.0, min(1.0, float(x)))


def ipo_relative(current, previous):
    return ipo_clamp((current-previous)/max(abs(previous),1))


def ipo_quote_price(price, opening, factors):
    score=sum(w*ipo_clamp(f) for w,f in zip((.35,.25,.15,.15,.10),factors))
    low=max(1,(opening*85+99)//100); high=max(low,opening*115//100)
    return min(high,max(low,round(price*(1+.03*score))))


def ipo_update_quote(con,c,now):
    cid=c['user_id']
    rates=con.execute("SELECT COALESCE(SUM(hourly_revenue-hourly_expense),0) AS profit, COALESCE(SUM(purchase_cost),0) AS assets FROM company_branches WHERE user_id=%s",(cid,)).fetchone()
    prestige=con.execute("SELECT prestige FROM player_companies WHERE user_id=%s",(cid,)).fetchone()['prestige']
    profit,assets=rates['profit'],rates['assets']
    con.execute("INSERT INTO ipo_quotes VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",(cid,now,dividend_boundary(now),c['price_cents'],profit,assets,prestige))
    old=con.execute("SELECT * FROM ipo_quotes WHERE company_id=%s FOR UPDATE",(cid,)).fetchone()
    if now-old['last_at']<3600: return
    # Use completed trades, capped per buyer; outstanding sell orders provide supply.
    start=max(old['last_at'],now-3600)
    demand=con.execute("""SELECT COALESCE(SUM(LEAST(q,%s)),0) AS n FROM (
        SELECT buyer,SUM(quantity) AS q FROM (
        SELECT user_id AS buyer,quantity FROM ipo_primary_trades WHERE company_id=%s AND created_at>=%s AND created_at<%s AND user_id<>%s
        UNION ALL SELECT buyer,quantity FROM ipo_secondary WHERE company_id=%s AND created_at>=%s AND created_at<%s AND buyer<>seller
        ) t GROUP BY buyer) b""",(max(1,c['issued']//1000),cid,start,now,cid,cid,start,now)).fetchone()['n']
    supply=con.execute("SELECT COALESCE(SUM(LEAST(quantity,%s)),0) AS n FROM ipo_orders WHERE company_id=%s",(max(1,c['issued']//1000),cid)).fetchone()['n']
    pressure=ipo_clamp((demand-supply)/max(1,c['issued']//100))
    # Existing world events are a market-wide sentiment proxy, not company cash flows.
    events=con.execute("SELECT revenue_mult,expense_mult FROM corp_events WHERE starts_at<=%s AND ends_at>%s",(now,now)).fetchall()
    sentiment=ipo_clamp(sum(float(e['revenue_mult'])-float(e['expense_mult']) for e in events))
    opening=c['price_cents'] if now>=old['day_end'] else old['open_cents']
    factors=(ipo_relative(profit,old['profit']),pressure,ipo_relative(assets,old['assets']),sentiment,ipo_relative(prestige,old['prestige']))
    price=ipo_quote_price(c['price_cents'],opening,factors)
    con.execute("UPDATE ipo_public SET price_cents=%s WHERE user_id=%s",(price,cid))
    con.execute("UPDATE ipo_quotes SET last_at=%s,day_end=%s,open_cents=%s,profit=%s,assets=%s,prestige=%s WHERE company_id=%s",(now,dividend_boundary(now),opening,profit,assets,prestige,cid))
    con.execute("INSERT INTO ipo_quote_history VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",(cid,now,price))
    con.execute("DELETE FROM ipo_quote_history WHERE company_id=%s AND quoted_at<%s",(cid,now-30*86400))


def exchange_tick_once():
    with connect() as con:
        exchange_settle_all(con, int(time.time()))
        for row in con.execute("SELECT user_id FROM player_companies ORDER BY user_id").fetchall():
            ipo_record(con, row["user_id"], int(time.time()))
            ipo_collect_public(con, row["user_id"], int(time.time()))
            c=ipo_public_row(con,row["user_id"])
            if c and not solvency_closed(con,c['user_id']):
                solvency_tick(con,c,int(time.time()))
                if solvency_closed(con,c['user_id']): continue
                ipo_stage3_pay(con,c,int(time.time()))
                ipo_update_quote(con,c,int(time.time()))
                report_snapshot(con,c['user_id'],int(time.time()))
                for proposal in con.execute("SELECT * FROM ipo_proposals WHERE company_id=%s AND status='open'",(c['user_id'],)).fetchall(): gov_finish(con,proposal,int(time.time()))



def gov_init(con):
    con.execute('CREATE TABLE IF NOT EXISTS ipo_management (company_id BIGINT PRIMARY KEY REFERENCES ipo_public(user_id), director BIGINT REFERENCES players(user_id))')
    con.execute('INSERT INTO ipo_management SELECT user_id,user_id FROM ipo_public ON CONFLICT DO NOTHING')
    con.execute('''CREATE TABLE IF NOT EXISTS ipo_proposals (id BIGSERIAL PRIMARY KEY, company_id BIGINT REFERENCES ipo_public(user_id), author BIGINT NOT NULL, kind TEXT NOT NULL, target BIGINT, issued BIGINT NOT NULL, deadline BIGINT NOT NULL, status TEXT NOT NULL DEFAULT 'open')''')
    con.execute('''CREATE TABLE IF NOT EXISTS ipo_ballots (proposal_id BIGINT REFERENCES ipo_proposals(id), user_id BIGINT NOT NULL, weight BIGINT NOT NULL, choice BOOLEAN, PRIMARY KEY(proposal_id,user_id))''')


    con.execute("""CREATE TABLE IF NOT EXISTS ipo_spo (id BIGSERIAL PRIMARY KEY, proposal_id BIGINT UNIQUE REFERENCES ipo_proposals(id), company_id BIGINT REFERENCES ipo_public(user_id), quantity BIGINT NOT NULL, remaining BIGINT NOT NULL, price_cents BIGINT NOT NULL, opened BIGINT NOT NULL, priority_until BIGINT NOT NULL, proceeds BIGINT NOT NULL DEFAULT 0)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_spo_rights (spo_id BIGINT REFERENCES ipo_spo(id), user_id BIGINT NOT NULL, quota BIGINT NOT NULL, used BIGINT NOT NULL DEFAULT 0, PRIMARY KEY(spo_id,user_id))""")


def spo_execute(con,p,now):
    cid=p['company_id']; c=ipo_public_row(con,cid)
    last=con.execute('SELECT * FROM ipo_spo WHERE company_id=%s ORDER BY id DESC LIMIT 1',(cid,)).fetchone()
    if not c or solvency_closed(con,cid) or now-c['listed_at']<14*86400 or (last and (last['remaining'] or now-last['opened']<14*86400)) or c['available']:
        return False
    q=c['issued']//5
    if q<=0: return False
    ipo_record(con,cid,now); ipo_collect_public(con,cid,now); ipo_stage3_pay(con,ipo_public_row(con,cid),now)
    sid=con.execute('INSERT INTO ipo_spo(proposal_id,company_id,quantity,remaining,price_cents,opened,priority_until) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id',(p['id'],cid,q,q,c['price_cents'],now,now+86400)).fetchone()['id']
    con.execute('INSERT INTO ipo_spo_rights(spo_id,user_id,quota) SELECT %s,user_id,quantity*%s/%s FROM ipo_holdings WHERE company_id=%s AND quantity>0',(sid,q,c['issued'],cid))
    con.execute('UPDATE ipo_public SET issued=issued+%s,available=available+%s WHERE user_id=%s',(q,q,cid))
    return True


def gov_weight(con,cid,uid):
    r=con.execute('SELECT quantity FROM ipo_holdings WHERE company_id=%s AND user_id=%s',(cid,uid)).fetchone()
    return r['quantity'] if r else 0


def gov_finish(con,p,now):
    if p['status']!='open': return
    yes=con.execute('SELECT COALESCE(SUM(weight),0) AS n FROM ipo_ballots WHERE proposal_id=%s AND choice IS TRUE',(p['id'],)).fetchone()['n']
    passed=yes*2>p['issued'] if p['kind'] in ('appoint','dismiss') else yes*4>=p['issued']*3
    if passed or now>=p['deadline']:
        status='approved' if passed else 'rejected'
        if passed and p['kind'] in ('appoint','dismiss'):
            con.execute('UPDATE ipo_management SET director=%s WHERE company_id=%s',(p['target'] if p['kind']=='appoint' else None,p['company_id']))
            status='executed'
        if passed and p['kind']=='spo':
            status='executed' if spo_execute(con,p,now) else 'execution_failed'
        con.execute('UPDATE ipo_proposals SET status=%s WHERE id=%s',(status,p['id']))


GOV_KINDS={'appoint':'Назначение себя руководителем','dismiss':'Увольнение руководителя','meeting':'Созыв собрания','spo':'Дополнительная эмиссия','industry':'Смена специализации','reorg':'Реорганизация','delist':'Уход с биржи','liquidate':'Ликвидация'}

@router.callback_query(F.data.startswith('gov_view:'))
async def gov_view(call: CallbackQuery):
    cid=int(call.data.split(':')[1]); uid=call.from_user.id
    with connect() as con:
        c=ipo_public_row(con,cid)
        if not c: await call.answer('Нет компании'); return
        con.execute('SELECT pg_advisory_xact_lock(%s)',(cid,))
        con.execute('INSERT INTO ipo_management VALUES(%s,%s) ON CONFLICT DO NOTHING',(cid,cid))
        for p in con.execute("SELECT * FROM ipo_proposals WHERE company_id=%s AND status='open'",(cid,)).fetchall(): gov_finish(con,p,int(time.time()))
        m=con.execute('SELECT director FROM ipo_management WHERE company_id=%s',(cid,)).fetchone()
        h=gov_weight(con,cid,uid)
        holders=con.execute('SELECT h.quantity,h.user_id,COALESCE(p.game_name,p.first_name,\'Игрок\') AS name FROM ipo_holdings h JOIN players p USING(user_id) WHERE h.company_id=%s AND h.quantity>0 ORDER BY h.quantity DESC LIMIT 20',(cid,)).fetchall()
        proposals=con.execute('SELECT * FROM ipo_proposals WHERE company_id=%s ORDER BY id DESC LIMIT 15',(cid,)).fetchall()
    lines=[f'🏛 Управление\nРуководитель: {m["director"] or "не назначен"}\nВаш пакет: {h/c["issued"]*100:.2f}%','Акционеры (до 20):']
    lines += [f'{html.escape(r["name"])} · {r["quantity"]/c["issued"]*100:.2f}%' for r in holders]
    rows=[]
    if h*100>=c['issued']*5:
        for k in GOV_KINDS:
            if k=='meeting' and h*10<c['issued']: continue
            rows.append([InlineKeyboardButton(text=GOV_KINDS[k],callback_data=f'gov_new:{cid}:{k}')])
    rows += [[InlineKeyboardButton(text=f'#{p["id"]} {GOV_KINDS[p["kind"]]} · {p["status"]}',callback_data=f'gov_poll:{p["id"]}')] for p in proposals]
    rows.append([InlineKeyboardButton(text='Назад',callback_data=f'ipo_view:{cid}')])
    await call.message.edit_text('\n'.join(lines),reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); await call.answer()

@router.callback_query(F.data.startswith('gov_new:'))
async def gov_new(call: CallbackQuery):
    _,cid,k=call.data.split(':'); cid=int(cid); uid=call.from_user.id; now=int(time.time())
    if k not in GOV_KINDS: await call.answer('Нет решения'); return
    with connect() as con:
        con.execute('SELECT pg_advisory_xact_lock(%s)',(cid,)); c=ipo_public_row(con,cid)
        if not c or solvency_closed(con,cid) or gov_weight(con,cid,uid)*100<c['issued']*(10 if k=='meeting' else 5): await call.answer('Недостаточно акций'); return
        for p in con.execute("SELECT * FROM ipo_proposals WHERE company_id=%s AND status='open'",(cid,)).fetchall(): gov_finish(con,p,now)
        if con.execute("SELECT id FROM ipo_proposals WHERE company_id=%s AND status='open'",(cid,)).fetchone(): await call.answer('Уже есть открытое голосование'); return
        if k=='spo':
            last=con.execute('SELECT * FROM ipo_spo WHERE company_id=%s ORDER BY id DESC LIMIT 1',(cid,)).fetchone()
            if now-c['listed_at']<14*86400 or c['available'] or (last and (last['remaining'] or now-last['opened']<14*86400)):
                await call.answer('SPO пока недоступно: 14 дней и завершение предыдущего размещения.',show_alert=True); return
        pid=con.execute('INSERT INTO ipo_proposals(company_id,author,kind,target,issued,deadline) VALUES(%s,%s,%s,%s,%s,%s) RETURNING id',(cid,uid,k,uid if k=='appoint' else None,c['issued'],now+86400)).fetchone()['id']
        con.execute('INSERT INTO ipo_ballots(proposal_id,user_id,weight) SELECT %s,user_id,quantity FROM ipo_holdings WHERE company_id=%s AND quantity>0',(pid,cid))
    await call.message.edit_text('Голосование открыто на 24 часа. Вес голосов зафиксирован.',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='Голосование',callback_data=f'gov_poll:{pid}')]])); await call.answer()

@router.callback_query(F.data.startswith('gov_poll:'))
async def gov_poll(call: CallbackQuery):
    pid=int(call.data.split(':')[1]); uid=call.from_user.id
    with connect() as con:
        p=con.execute('SELECT * FROM ipo_proposals WHERE id=%s',(pid,)).fetchone()
        if not p: await call.answer('Нет голосования'); return
        con.execute('SELECT pg_advisory_xact_lock(%s)',(p['company_id'],)); p=con.execute('SELECT * FROM ipo_proposals WHERE id=%s',(pid,)).fetchone(); gov_finish(con,p,int(time.time())); p=con.execute('SELECT * FROM ipo_proposals WHERE id=%s',(pid,)).fetchone()
        totals=con.execute('SELECT choice,SUM(weight) AS n FROM ipo_ballots WHERE proposal_id=%s GROUP BY choice',(pid,)).fetchall()
        ballot=con.execute('SELECT * FROM ipo_ballots WHERE proposal_id=%s AND user_id=%s',(pid,uid)).fetchone()
    counts={r['choice']:r['n'] for r in totals}; rows=[]
    if p['status']=='open' and ballot and ballot['choice'] is None: rows.append([InlineKeyboardButton(text='За',callback_data=f'gov_vote:{pid}:1'),InlineKeyboardButton(text='Против',callback_data=f'gov_vote:{pid}:0')])
    rows.append([InlineKeyboardButton(text='Назад',callback_data=f'gov_view:{p["company_id"]}')])
    await call.message.edit_text(f'{GOV_KINDS[p["kind"]]}\nСтатус: {p["status"]}\nЗа: {counts.get(True,0):,}\nПротив: {counts.get(False,0):,}\nВсего выпущено: {p["issued"]:,}\nSPO исполняется автоматически; остальные стратегические решения пока только фиксируются.',reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); await call.answer()

@router.callback_query(F.data.startswith('gov_vote:'))
async def gov_vote(call: CallbackQuery):
    _,pid,v=call.data.split(':'); pid=int(pid); uid=call.from_user.id
    if v not in ('0','1'): await call.answer('Ошибка'); return
    with connect() as con:
        p=con.execute('SELECT * FROM ipo_proposals WHERE id=%s',(pid,)).fetchone()
        if not p: await call.answer('Нет голосования'); return
        con.execute('SELECT pg_advisory_xact_lock(%s)',(p['company_id'],)); p=con.execute('SELECT * FROM ipo_proposals WHERE id=%s',(pid,)).fetchone(); now=int(time.time())
        if p['status']!='open' or now>=p['deadline']: gov_finish(con,p,now); await call.answer('Голосование закрыто'); return
        r=con.execute('UPDATE ipo_ballots SET choice=%s WHERE proposal_id=%s AND user_id=%s AND choice IS NULL RETURNING weight',(v=='1',pid,uid)).fetchone()
        if not r: await call.answer('Нет права голоса или голос уже учтён'); return
        gov_finish(con,p,now)
    await call.answer('Голос учтён'); await call.message.edit_text('Голос учтён.',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='Результаты',callback_data=f'gov_poll:{pid}')]]))


def solvency_init(con):
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_solvency (company_id BIGINT PRIMARY KEY REFERENCES ipo_public(user_id), status TEXT NOT NULL, since BIGINT, closed_at BIGINT, assets BIGINT DEFAULT 0, debt BIGINT DEFAULT 0, distributed BIGINT DEFAULT 0)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_rescue (id BIGSERIAL PRIMARY KEY, company_id BIGINT, user_id BIGINT, amount BIGINT, created_at BIGINT)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_liquidation_payments (company_id BIGINT, user_id BIGINT, amount BIGINT, PRIMARY KEY(company_id,user_id))""")


def solvency_closed(con,cid):
    r=con.execute("SELECT status FROM ipo_solvency WHERE company_id=%s",(cid,)).fetchone()
    return bool(r and r['status']=='bankrupt')


def loss_streak(con,cid,day):
    rows=con.execute("SELECT * FROM ipo_daily WHERE user_id=%s AND day_end<=%s ORDER BY day_end DESC LIMIT 7",(cid,day)).fetchall()
    n=0
    for r in rows:
        if r['day_end']!=day-n*86400 or r['observed_seconds']!=86400 or r['revenue_seconds']>=r['expense_seconds']: break
        n+=1
    return n


def solvency_tick(con,c,now):
    cid=c['user_id']
    if solvency_closed(con,cid): return
    old=con.execute("SELECT * FROM ipo_solvency WHERE company_id=%s FOR UPDATE",(cid,)).fetchone()
    streak=loss_streak(con,cid,dividend_boundary(now)-86400)
    status='crisis' if streak>=7 else 'unstable' if streak>=3 else 'stable'
    since=None
    if c['treasury']<0:
        status='prebankrupt'; since=old['since'] if old and old['status']=='prebankrupt' else now
        if now-since>=72*3600:
            assets=int(con.execute("SELECT COALESCE(SUM(purchase_cost),0) AS n FROM company_branches WHERE user_id=%s",(cid,)).fetchone()['n'])
            debt=-c['treasury']; pool=max(0,assets-debt); paid=0
            for h in con.execute("SELECT * FROM ipo_holdings WHERE company_id=%s AND quantity>0 ORDER BY user_id",(cid,)).fetchall():
                amount=pool*h['quantity']//c['issued']; paid+=amount
                con.execute("INSERT INTO ipo_liquidation_payments VALUES(%s,%s,%s)",(cid,h['user_id'],amount))
                con.execute("UPDATE players SET bank=bank+%s WHERE user_id=%s",(amount,h['user_id']))
            con.execute("DELETE FROM company_branches WHERE user_id=%s",(cid,))
            con.execute("DELETE FROM ipo_orders WHERE company_id=%s",(cid,))
            con.execute("UPDATE ipo_holdings SET quantity=0 WHERE company_id=%s",(cid,))
            con.execute("UPDATE ipo_lots SET quantity=0,cost=0 WHERE company_id=%s",(cid,))
            con.execute("UPDATE ipo_public SET available=0,treasury=0 WHERE user_id=%s",(cid,))
            con.execute("UPDATE ipo_management SET director=NULL WHERE company_id=%s",(cid,))
            con.execute("UPDATE ipo_proposals SET status='cancelled' WHERE company_id=%s AND status='open'",(cid,))
            con.execute("UPDATE ipo_spo SET remaining=0 WHERE company_id=%s",(cid,))
            con.execute("UPDATE ipo_solvency SET status='bankrupt',closed_at=%s,assets=%s,debt=%s,distributed=%s WHERE company_id=%s",(now,assets,debt,paid,cid))
            return
    con.execute("INSERT INTO ipo_solvency(company_id,status,since) VALUES(%s,%s,%s) ON CONFLICT(company_id) DO UPDATE SET status=EXCLUDED.status,since=EXCLUDED.since",(cid,status,since))


@router.callback_query(F.data.startswith('solv_view:'))
async def solv_view(call: CallbackQuery):
    cid=int(call.data.split(':')[1]); uid=call.from_user.id
    with connect() as con:
        c=ipo_public_row(con,cid)
        z=con.execute("SELECT * FROM ipo_solvency WHERE company_id=%s",(cid,)).fetchone()
        h=gov_weight(con,cid,uid)
    if not c: await call.answer('Нет компании'); return
    status=z['status'] if z else 'stable'
    names={'stable':'Стабильное','unstable':'Нестабильное','crisis':'Кризисное','prebankrupt':'Предбанкротное','bankrupt':'Банкротство'}
    rows=[]
    if h and status!='bankrupt':
        rows += [[InlineKeyboardButton(text=f'Внести ${n:,}',callback_data=f'solv_fund:{cid}:{n}')] for n in (10000,100000,1000000)]
    rows.append([InlineKeyboardButton(text='Назад',callback_data='ipo_market')])
    remaining=f"\nОсталось часов: {max(0,(z['since']+72*3600-int(time.time()))/3600):.1f}" if status=='prebankrupt' else ''
    await call.message.edit_text(f"Финансовое состояние: {names[status]}\nБюджет: ${c['treasury']:,}"+remaining,reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); await call.answer()


@router.callback_query(F.data.startswith('solv_fund:'))
async def solv_fund(call: CallbackQuery):
    _,cid,n=call.data.split(':'); cid,n=int(cid),int(n); uid=call.from_user.id
    if n not in (10000,100000,1000000): await call.answer('Ошибка'); return
    with connect() as con:
        con.execute('SELECT pg_advisory_xact_lock(%s)',(cid,))
        c=ipo_public_row(con,cid)
        if not c or solvency_closed(con,cid) or not gov_weight(con,cid,uid): await call.answer('Недоступно'); return
        if not con.execute('UPDATE players SET cash=cash-%s WHERE user_id=%s AND cash>=%s RETURNING user_id',(n,uid,n)).fetchone(): await call.answer('Недостаточно денег'); return
        con.execute('UPDATE ipo_public SET treasury=treasury+%s WHERE user_id=%s',(n,cid))
        con.execute('INSERT INTO ipo_rescue(company_id,user_id,amount,created_at) VALUES(%s,%s,%s,%s)',(cid,uid,n,int(time.time())))
        solvency_tick(con,ipo_public_row(con,cid),int(time.time()))
    await call.answer('Взнос внесён',show_alert=True)


@router.callback_query(F.data=='solv_archive')
async def solv_archive(call: CallbackQuery):
    with connect() as con:
        rows=con.execute("SELECT z.*,c.name FROM ipo_solvency z JOIN player_companies c ON c.user_id=z.company_id WHERE z.status='bankrupt' ORDER BY closed_at DESC LIMIT 15").fetchall()
    lines=['Архив банкротств']+[f"{html.escape(r['name'])}: активы ${r['assets']:,}, долги ${r['debt']:,}, выплаты ${r['distributed']:,}" for r in rows]
    await call.message.edit_text('\n'.join(lines),reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='Назад',callback_data='ipo_market')]])); await call.answer()



def report_init(con):
    con.execute("""CREATE TABLE IF NOT EXISTS ipo_report_snapshots (
        company_id BIGINT NOT NULL REFERENCES ipo_public(user_id), day_end BIGINT NOT NULL,
        captured_at BIGINT NOT NULL, assets BIGINT NOT NULL, treasury BIGINT NOT NULL,
        price_cents BIGINT NOT NULL, issued BIGINT NOT NULL, PRIMARY KEY(company_id,day_end))""")


def report_snapshot(con,cid,now):
    # First observation after midnight; never overwrite or fabricate missed days.
    con.execute("""INSERT INTO ipo_report_snapshots
        SELECT p.user_id,%s,%s,(SELECT COALESCE(SUM(purchase_cost),0) FROM company_branches WHERE user_id=p.user_id),
        p.treasury,p.price_cents,p.issued FROM ipo_public p WHERE p.user_id=%s
        ON CONFLICT DO NOTHING""",(dividend_boundary(now)-86400,now,cid))


def report_period(con,cid,start,end):
    d=con.execute("""SELECT COALESCE(SUM(revenue_seconds),0) AS r,COALESCE(SUM(expense_seconds),0) AS e,
        COALESCE(SUM(observed_seconds),0) AS seconds FROM ipo_daily
        WHERE user_id=%s AND day_end>%s AND day_end<=%s AND observed_seconds=86400""",(cid,start,end)).fetchone()
    v=con.execute("SELECT COALESCE(SUM(gross),0) AS gross FROM ipo_dividends WHERE company_id=%s AND day_end>%s AND day_end<=%s",(cid,start,end)).fetchone()
    return int(d['r']/3600),int(d['e']/3600),int(d['seconds'])//86400,int(v['gross'])


@router.callback_query(F.data.startswith('report_view:'))
async def report_view(call: CallbackQuery):
    _,raw,period=call.data.split(':'); cid=int(raw); days=int(period)
    if days not in (1,7,30): await call.answer('Недоступно'); return
    now=int(time.time()); end=dividend_boundary(now)-86400; start=end-days*86400
    with connect() as con:
        c=con.execute('SELECT p.*,c.name FROM ipo_public p JOIN player_companies c USING(user_id) WHERE p.user_id=%s',(cid,)).fetchone()
        if not c: await call.answer('Компания не найдена'); return
        # Exclude the partial listing day and all private-company history.
        first=dividend_boundary(c['listed_at'])
        r,e,n,d=report_period(con,cid,max(start,first),end)
        pr,pe,pn,pd=report_period(con,cid,max(start-days*86400,first),start)
        snap=con.execute('SELECT * FROM ipo_report_snapshots WHERE company_id=%s AND day_end=%s',(cid,start)).fetchone()
        assets=int(con.execute('SELECT COALESCE(SUM(purchase_cost),0) AS n FROM company_branches WHERE user_id=%s',(cid,)).fetchone()['n'])
        closed=solvency_closed(con,cid)
        cap=0 if closed else c['price_cents']*c['issued']/100
        holders=con.execute("SELECT COUNT(*) AS n FROM ipo_holdings WHERE company_id=%s AND quantity>0",(cid,)).fetchone()['n']
        m=con.execute('SELECT director FROM ipo_management WHERE company_id=%s',(cid,)).fetchone()
        branches=con.execute('SELECT hourly_expense FROM company_branches WHERE user_id=%s ORDER BY id LIMIT 15',(cid,)).fetchall() if (m['director'] if m else cid)==call.from_user.id else None
    lines=[f"📊 <b>{html.escape(c['name'])}</b>",f"Отчёт за {days} сут. (полных дней с данными: {n}/{days})",f"Выручка: ${r:,}",f"Расходы: ${e:,}",f"Операционная прибыль: ${r-e:,}",f"Дивиденды до налога: ${d:,}",f"Активы сейчас (цена приобретения): ${assets:,}",f"Бюджет сейчас: ${c['treasury']:,}",f"Задолженность по бюджету: ${max(0,-c['treasury']):,}",f"Капитализация сейчас: ${cap:,.2f}",f"Акционеров: {holders}"]
    lines.append(f"Выплаты / текущая капитализация: {100*d/cap:.2f}%" if cap else 'Дивидендная доходность: нет данных')
    if n==pn==days: lines.append(f"Изменение прибыли к предыдущему периоду: ${r-e-pr+pe:+,}")
    else: lines.append('Сравнение прибыли: недостаточно полных дней')
    if snap and not closed: lines.append(f"Изменение капитализации с начала периода: ${cap-snap['price_cents']*snap['issued']/100:+,.2f}")
    else: lines.append('История капитализации: недостаточно данных')
    if branches is not None:
        lines.append('Расходы филиалов в час (до 15): '+', '.join(f"${b['hourly_expense']:,}" for b in branches))
    rows=[[InlineKeyboardButton(text=label,callback_data=f'report_view:{cid}:{k}') for label,k in [('Сутки',1),('Неделя',7),('30 дней',30)]],[InlineKeyboardButton(text='Акционеры',callback_data=f'gov_view:{cid}')],[InlineKeyboardButton(text='Назад',callback_data='ipo_market')]]
    await exchange_safe_edit(call,'\n'.join(lines),InlineKeyboardMarkup(inline_keyboard=rows)); await call.answer()


@router.callback_query(F.data=='report_rank')
async def report_rank(call: CallbackQuery):
    with connect() as con:
        rows=con.execute("""SELECT p.user_id,c.name,p.price_cents,p.issued FROM ipo_public p JOIN player_companies c USING(user_id)
        WHERE NOT EXISTS (SELECT 1 FROM ipo_solvency z WHERE z.company_id=p.user_id AND z.status='bankrupt')
        ORDER BY p.price_cents::numeric*p.issued DESC,p.user_id LIMIT 20""").fetchall()
    lines=['🏆 Рейтинг по капитализации']+[f"{i}. {html.escape(r['name'])} — ${r['price_cents']*r['issued']/100:,.2f}" for i,r in enumerate(rows,1)]
    buttons=[[InlineKeyboardButton(text=f"{i}. {r['name'][:40]}",callback_data=f"report_view:{r['user_id']}:7")] for i,r in enumerate(rows,1)]
    buttons.append([InlineKeyboardButton(text='Назад',callback_data='ipo_market')])
    await exchange_safe_edit(call,'\n'.join(lines),InlineKeyboardMarkup(inline_keyboard=buttons)); await call.answer()


async def exchange_background_loop():
    # Runs independently of players: accrues corporate profit, updates quotes and generates events.
    while True:
        try:
            await asyncio.to_thread(exchange_tick_once)
            with connect() as con:
                pending = con.execute("SELECT d.*,c.name FROM dividend_payments d JOIN world_corporations c ON c.id=d.corp_id WHERE NOT notified ORDER BY day_end LIMIT 100").fetchall()
            for r in pending:
                try:
                    await bot.send_message(r['user_id'], f"💰 Дивиденды: {r['name']}\nНа банковский счёт: ${r['net']:,} (налог ${r['tax']:,})")
                except Exception:
                    log.warning("Dividend notification failed for %s",r['user_id'])
                else:
                    with connect() as con:
                        con.execute("UPDATE dividend_payments SET notified=TRUE WHERE user_id=%s AND corp_id=%s AND day_end=%s",(r['user_id'],r['corp_id'],r['day_end']))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Exchange background tick failed")
        await asyncio.sleep(EXCHANGE_TICK_SECONDS)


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
    app.state.exchange_task = asyncio.create_task(exchange_background_loop())
    log.info("Database initialized: PostgreSQL (career, achievements, companies enabled)")
    if WEBHOOK_BASE_URL:
        webhook_url = f"{WEBHOOK_BASE_URL}/telegram/webhook"
        await bot.set_webhook(webhook_url, secret_token=WEBHOOK_SECRET or None, drop_pending_updates=True)
        log.info("Webhook configured: %s", webhook_url)
    else:
        log.warning("WEBHOOK_BASE_URL is not set; add it in Render Environment Variables.")


@app.on_event("shutdown")
async def shutdown():
    task = getattr(app.state, "exchange_task", None)
    if task is not None:
        task.cancel()
    # Keep the Telegram webhook configured across Render restarts.
    await bot.session.close()
