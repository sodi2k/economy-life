import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()

@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_ids: set[int]
    database_url: str

def load_config() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token or token == "PASTE_YOUR_TELEGRAM_BOT_TOKEN_HERE":
        raise RuntimeError("Укажите BOT_TOKEN в файле .env")
    raw_admins = os.getenv("ADMIN_IDS", "")
    admins = {int(x.strip()) for x in raw_admins.split(",") if x.strip().isdigit()}
    return Config(
        bot_token=token,
        admin_ids=admins,
        database_url=os.getenv(
            "DATABASE_URL", "sqlite+aiosqlite:///./data/economy_life.db"
        ),
    )
