# database/db.py
import aiosqlite
import os
from config import config

async def init_db():
    # 🔥 إصلاح مشكلة Railway: إنشاء مجلد قاعدة البيانات إذا لم يكن موجوداً
    db_dir = os.path.dirname(config.DB_PATH)
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)

    async with aiosqlite.connect(config.DB_PATH) as db:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                points INTEGER DEFAULT 0,
                first_deploy INTEGER DEFAULT 0,
                custom_image TEXT,
                invited_by INTEGER,
                is_banned INTEGER DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS channels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_username TEXT UNIQUE,
                points INTEGER DEFAULT 3
            );
        """)
        await db.commit()

async def register_user(user_id, username, invited_by=None):
    async with aiosqlite.connect(config.DB_PATH) as db:
        async with db.execute("SELECT user_id FROM users WHERE user_id=?", (user_id,)) as cursor:
            if not await cursor.fetchone():
                await db.execute("INSERT INTO users (user_id, username, invited_by) VALUES (?, ?, ?)", (user_id, username, invited_by))
                if invited_by:
                    # إعطاء 3 نقاط للداعي
                    await db.execute("UPDATE users SET points = points + 3 WHERE user_id = ?", (invited_by,))
                await db.commit()

async def get_user(user_id):
    async with aiosqlite.connect(config.DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)) as cursor:
            return await cursor.fetchone()

async def set_first_deploy_done(user_id):
    async with aiosqlite.connect(config.DB_PATH) as db:
        await db.execute("UPDATE users SET first_deploy = 1 WHERE user_id=?", (user_id,))
        await db.commit()

async def deduct_points(user_id, points):
    async with aiosqlite.connect(config.DB_PATH) as db:
        await db.execute("UPDATE users SET points = points - ? WHERE user_id=?", (points, user_id))
        await db.commit()

async def add_points(user_id, points):
    async with aiosqlite.connect(config.DB_PATH) as db:
        await db.execute("UPDATE users SET points = points + ? WHERE user_id=?", (points, user_id))
        await db.commit()

async def set_custom_image(user_id, image):
    async with aiosqlite.connect(config.DB_PATH) as db:
        await db.execute("UPDATE users SET custom_image = ? WHERE user_id=?", (image, user_id))
        await db.commit()

async def add_channel(channel_username, points=3):
    async with aiosqlite.connect(config.DB_PATH) as db:
        try:
            await db.execute("INSERT INTO channels (channel_username, points) VALUES (?, ?)", (channel_username, points))
            await db.commit()
            return True
        except aiosqlite.IntegrityError:
            return False

async def get_channels():
    async with aiosqlite.connect(config.DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM channels") as cursor:
            return await cursor.fetchall()

async def get_all_users():
    async with aiosqlite.connect(config.DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT user_id FROM users") as cursor:
            return await cursor.fetchall()
