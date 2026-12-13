from datetime import datetime, timezone
from sqlalchemy import (
    BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text,
    UniqueConstraint, select
)
from sqlalchemy.ext.asyncio import (
    AsyncSession, async_sessionmaker, create_async_engine
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    full_name: Mapped[str] = mapped_column(String(128))
    cash: Mapped[int] = mapped_column(Integer, default=5000)
    bank: Mapped[int] = mapped_column(Integer, default=0)
    xp: Mapped[int] = mapped_column(Integer, default=0)
    level: Mapped[int] = mapped_column(Integer, default=1)
    total_earned: Mapped[int] = mapped_column(Integer, default=0)
    total_spent: Mapped[int] = mapped_column(Integer, default=0)
    jobs_done: Mapped[int] = mapped_column(Integer, default=0)
    registered_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_daily: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_work: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    inventory: Mapped[list["Inventory"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    businesses: Mapped[list["OwnedBusiness"]] = relationship(back_populates="user", cascade="all, delete-orphan")

class Inventory(Base):
    __tablename__ = "inventory"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    item_key: Mapped[str] = mapped_column(String(40))
    item_name: Mapped[str] = mapped_column(String(100))
    purchase_price: Mapped[int] = mapped_column(Integer)
    purchased_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    user: Mapped[User] = relationship(back_populates="inventory")

class OwnedBusiness(Base):
    __tablename__ = "owned_businesses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    business_key: Mapped[str] = mapped_column(String(40))
    business_name: Mapped[str] = mapped_column(String(100))
    purchase_price: Mapped[int] = mapped_column(Integer)
    hourly_income: Mapped[int] = mapped_column(Integer)
    last_collected: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    user: Mapped[User] = relationship(back_populates="businesses")

class Transaction(Base):
    __tablename__ = "transactions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class QuestProgress(Base):
    __tablename__ = "quest_progress"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    quest_key: Mapped[str] = mapped_column(String(40))
    progress: Mapped[int] = mapped_column(Integer, default=0)
    claimed: Mapped[bool] = mapped_column(Boolean, default=False)
    day_key: Mapped[str] = mapped_column(String(10))
    __table_args__ = (UniqueConstraint("user_id", "quest_key", "day_key"),)

class Database:
    def __init__(self, url: str):
        self.engine = create_async_engine(url, echo=False)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    async def init(self):
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def close(self):
        await self.engine.dispose()

async def get_user(session: AsyncSession, telegram_id: int) -> User | None:
    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    return result.scalar_one_or_none()

async def ensure_user(session: AsyncSession, tg_user) -> User:
    user = await get_user(session, tg_user.id)
    if user is None:
        user = User(
            telegram_id=tg_user.id,
            username=tg_user.username,
            full_name=(tg_user.full_name or "Игрок")[:128],
        )
        session.add(user)
        await session.flush()
        session.add(Transaction(
            user_id=user.id, amount=5000, kind="start",
            description="Стартовый капитал"
        ))
        await session.commit()
        await session.refresh(user)
    else:
        user.username = tg_user.username
        user.full_name = (tg_user.full_name or "Игрок")[:128]
    return user
