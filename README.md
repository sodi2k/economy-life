# Economy Life — Render Webhook Edition

Telegram-бот экономический симулятор на Python, aiogram 3, FastAPI и SQLite.

## Возможности
- Регистрация и стартовый капитал $5 000
- Профиль, наличные и банковский счёт
- Работа: $350 раз в 5 минут
- Ежедневная награда: $750 раз в 24 часа
- Киоск за $3 000 с пассивным доходом $100/час
- Опыт и уровни
- Telegram inline-кнопки
- HTTP health-check и webhook для Render Web Service

## Настройка Render
Создайте Web Service из этого репозитория.

- Runtime: Python 3
- Build Command: `pip install -r requirements.txt`
- Start Command: `uvicorn main:app --host 0.0.0.0 --port $PORT`

Добавьте Environment Variables:
- `BOT_TOKEN` — токен от @BotFather (секретный)
- `WEBHOOK_BASE_URL` — полный URL вашего Render-сервиса, например `https://economy-life.onrender.com`
- `WEBHOOK_SECRET` — необязательная случайная строка из латинских букв и цифр
- `DB_PATH` — необязательный путь к SQLite, по умолчанию `data/economy_life.db`

После первого Deploy скопируйте URL сервиса Render и добавьте его в `WEBHOOK_BASE_URL`, затем выполните Manual Deploy.

## Важно о бесплатном тарифе
Бесплатный Render Web Service может засыпать после периода бездействия. Первое обращение после сна может разбудить сервис с задержкой. Локальная SQLite-база на бесплатной файловой системе не гарантирует сохранность данных при пересоздании/перезапуске сервиса. Для постоянного хранения прогресса нужна внешняя база данных или постоянный диск, если тариф это поддерживает.

## Безопасность
Не добавляйте токен Telegram в GitHub. Храните его только в Render Environment Variables. Если токен случайно попал в публичный репозиторий, отзовите его через @BotFather и создайте новый.
