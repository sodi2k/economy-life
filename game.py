from datetime import datetime, timedelta
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from ..db import User, Transaction, OwnedBusiness, QuestProgress

JOBS = {
    "courier": ("Курьер", 450, 650),
    "loader": ("Грузчик", 550, 750),
    "taxi": ("Таксист", 650, 900),
    "mechanic": ("Механик", 800, 1050),
    "manager": ("Менеджер", 900, 1200),
}
ITEMS = {
    "compact": ("Компактный автомобиль", 12000),
    "motorcycle": ("Мотоцикл", 8000),
    "apartment": ("Квартира", 35000),
    "house": ("Дом", 90000),
}
BUSINESSES = {
    "coffee": ("Кофейня", 60000, 450),
    "store": ("Магазин", 100000, 750),
    "wash": ("Автомойка", 150000, 1050),
}
QUESTS = {
    "work3": ("Выполнить 3 рабочих задания", "jobs_done", 3, 500, 25),
    "earn2000": ("Заработать $2 000", "earned_today", 2000, 700, 30),
    "visitshop": ("Совершить покупку в магазине", "shop", 1, 350, 15),
}

def level_for_xp(xp: int) -> int:
    level = 1
    thresholds = [0, 100, 250, 500, 900, 1400, 2100, 3000, 4200, 5700]
    for i, threshold in enumerate(thresholds, start=1):
        if xp >= threshold:
            level = i
    if xp >= thresholds[-1]:
        level += (xp - thresholds[-1]) // 1800
    return level

async def log_tx(session: AsyncSession, user: User, amount: int, kind: str, desc: str):
    session.add(Transaction(user_id=user.id, amount=amount, kind=kind, description=desc[:255]))

async def add_xp(user: User, amount: int):
    user.xp += amount
    user.level = level_for_xp(user.xp)

async def work(session: AsyncSession, user: User, job_key: str):
    if job_key not in JOBS:
        return False, "Неизвестная профессия."
    now = datetime.utcnow()
    if user.last_work and now - user.last_work < timedelta(minutes=5):
        left = timedelta(minutes=5) - (now - user.last_work)
        seconds = max(1, int(left.total_seconds()))
        return False, f"Следующая смена будет доступна через {seconds // 60} мин. {seconds % 60} сек."
    name, low, high = JOBS[job_key]
    import random
    reward = random.randint(low, high)
    user.cash += reward
    user.total_earned += reward
    user.jobs_done += 1
    user.last_work = now
    await add_xp(user, 10)
    await log_tx(session, user, reward, "work", f"Работа: {name}")
    await quest_increment(session, user, "earned_today", reward)
    return True, f"Вы отработали смену: {name}. Получено ${reward:,} и 10 XP.".replace(",", " ")

async def daily(session: AsyncSession, user: User):
    now = datetime.utcnow()
    if user.last_daily and now - user.last_daily < timedelta(hours=24):
        left = timedelta(hours=24) - (now - user.last_daily)
        hours = int(left.total_seconds() // 3600)
        minutes = int((left.total_seconds() % 3600) // 60)
        return False, f"Награда уже получена. Возвращайтесь через {hours} ч. {minutes} мин."
    reward = 1000
    user.cash += reward
    user.total_earned += reward
    user.last_daily = now
    await add_xp(user, 15)
    await log_tx(session, user, reward, "daily", "Ежедневная награда")
    await quest_increment(session, user, "earned_today", reward)
    return True, f"Ежедневная награда: ${reward:,} и 15 XP.".replace(",", " ")

async def buy_item(session: AsyncSession, user: User, key: str):
    if key not in ITEMS:
        return False, "Такого товара нет."
    name, price = ITEMS[key]
    if user.cash < price:
        return False, f"Недостаточно наличных. Нужно ${price:,}.".replace(",", " ")
    user.cash -= price
    user.total_spent += price
    from ..db import Inventory
    session.add(Inventory(user_id=user.id, item_key=key, item_name=name, purchase_price=price))
    await add_xp(user, 20)
    await log_tx(session, user, -price, "purchase", f"Покупка: {name}")
    await quest_increment(session, user, "shop", 1)
    return True, f"Вы приобрели: {name} за ${price:,}.".replace(",", " ")

async def buy_business(session: AsyncSession, user: User, key: str):
    if key not in BUSINESSES:
        return False, "Такого бизнеса нет."
    name, price, income = BUSINESSES[key]
    if user.cash < price:
        return False, f"Недостаточно наличных. Нужно ${price:,}.".replace(",", " ")
    user.cash -= price
    user.total_spent += price
    session.add(OwnedBusiness(
        user_id=user.id, business_key=key, business_name=name,
        purchase_price=price, hourly_income=income
    ))
    await add_xp(user, 50)
    await log_tx(session, user, -price, "business", f"Покупка бизнеса: {name}")
    return True, f"Вы купили бизнес «{name}» за ${price:,}. Доход: ${income:,}/час.".replace(",", " ")

async def collect_business_income(session: AsyncSession, user: User):
    result = await session.execute(select(OwnedBusiness).where(OwnedBusiness.user_id == user.id))
    businesses = result.scalars().all()
    now = datetime.utcnow()
    total = 0
    for business in businesses:
        elapsed = max(0, int((now - business.last_collected).total_seconds() // 3600))
        hours = min(elapsed, 24)
        if hours:
            earned = hours * business.hourly_income
            total += earned
            business.last_collected = now
    if total:
        user.bank += total
        user.total_earned += total
        await log_tx(session, user, total, "business_income", "Доход от бизнеса")
    return total

async def quest_increment(session: AsyncSession, user: User, event: str, amount: int):
    day = datetime.utcnow().strftime("%Y-%m-%d")
    for key, (_, target_event, _, _, _) in QUESTS.items():
        if target_event == event:
            result = await session.execute(select(QuestProgress).where(
                QuestProgress.user_id == user.id,
                QuestProgress.quest_key == key,
                QuestProgress.day_key == day
            ))
            row = result.scalar_one_or_none()
            if row is None:
                row = QuestProgress(user_id=user.id, quest_key=key, day_key=day, progress=0)
                session.add(row)
                await session.flush()
            if not row.claimed:
                row.progress += amount

async def get_quests(session: AsyncSession, user: User):
    day = datetime.utcnow().strftime("%Y-%m-%d")
    result = await session.execute(select(QuestProgress).where(
        QuestProgress.user_id == user.id, QuestProgress.day_key == day
    ))
    rows = {r.quest_key: r for r in result.scalars().all()}
    return day, rows

async def claim_quest(session: AsyncSession, user: User, key: str):
    if key not in QUESTS:
        return False, "Задание не найдено."
    day, rows = await get_quests(session, user)
    title, event, target, reward, xp = QUESTS[key]
    row = rows.get(key)
    if row is None or row.progress < target:
        return False, "Задание ещё не выполнено."
    if row.claimed:
        return False, "Награда уже получена."
    row.claimed = True
    user.cash += reward
    user.total_earned += reward
    await add_xp(user, xp)
    await log_tx(session, user, reward, "quest", f"Награда: {title}")
    return True, f"Задание выполнено! Получено ${reward} и {xp} XP."
