#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KOTIM Bot v1.0.0
Многофункциональный Telegram бот с модерацией, магазином и системой прав
Запускается через Wakic Bootloader
"""

import os
import sys
import json
import sqlite3
import asyncio
import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Dict, List, Tuple, Union

# === Telegram ===
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    BotCommand, ChatPermissions, LabeledPrice, Message,
    ChatMemberUpdated, ChatMember
)
from telegram.ext import (
    Application, ApplicationBuilder,
    CommandHandler, CallbackQueryHandler,
    MessageHandler, ChatMemberHandler,
    filters, ContextTypes, CallbackContext
)
from telegram.constants import ParseMode, ChatMemberStatus
from telegram.error import TelegramError, Forbidden

# === Настройки ===
BOT_NAME = "KOTIM"
BOT_VERSION = "1.0.0"

# Получаем конфигурацию из переменных окружения (установлены Wakic)
BOT_TOKEN = os.environ.get('BOT_TOKEN', '')
BOT_USERNAME = os.environ.get('BOT_USERNAME', '@KotimBot')
BOT_OWNERS = json.loads(os.environ.get('BOT_OWNERS', '[]'))
CONFIG_PATH = os.environ.get('CONFIG_PATH', os.path.expanduser('~/.config/wakic'))

# Пути к базам данных
DB_PATH = Path(CONFIG_PATH) / "kotim"
DB_PATH.mkdir(parents=True, exist_ok=True)

# === Логирование ===
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(DB_PATH / 'kotim.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# ============================================================
# СИСТЕМА ПРАВ
# ============================================================
class PermissionLevel:
    """Уровни прав доступа"""
    DEFAULT = 0       # Обычный пользователь
    JUNIOR_MODER = 1  # Мл. модератор
    SENIOR_MODER = 2  # Гл. модератор
    JUNIOR_ADMIN = 3  # Мл. администратор
    SENIOR_ADMIN = 4  # Гл. администратор
    CREATOR = 5       # Создатель

    NAMES = {
        0: "👤 Пользователь",
        1: "🔹 Мл. Модератор",
        2: "🔶 Гл. Модератор",
        3: "🔸 Мл. Администратор",
        4: "🔰 Гл. Администратор",
        5: "👑 Создатель",
    }

    EMOJI = {
        0: "👤",
        1: "🔹",
        2: "🔶",
        3: "🔸",
        4: "🔰",
        5: "👑",
    }


# ============================================================
# БАЗА ДАННЫХ
# ============================================================
class Database:
    """Управление всеми базами данных KOTIM"""
    
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        
        self.banned_db = DB_PATH / "kotim-banned.db"
        self.warns_db = DB_PATH / "kotim-warns.db"
        self.mutes_db = DB_PATH / "kotim-mutes.db"
        self.users_db = DB_PATH / "kotim-users.db"
        self.ids_db = DB_PATH / "kotim-ids.db"
        self.shop_db = DB_PATH / "kotim-shop.db"
        self.rules_db = DB_PATH / "kotim-rules.db"
        self.staff_db = DB_PATH / "kotim-staff.db"
        
        self.init_all()
        self._initialized = True
    
    def get_conn(self, db_path: Path) -> sqlite3.Connection:
        """Получение соединения с БД"""
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        return conn
    
    def init_all(self):
        """Инициализация всех баз данных"""
        
        # Бан-лист
        with self.get_conn(self.banned_db) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS bans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    username TEXT,
                    group_id INTEGER NOT NULL,
                    banned_by INTEGER,
                    reason TEXT DEFAULT '',
                    time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    status TEXT DEFAULT 'banned'
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_bans_user ON bans(user_id, status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_bans_group ON bans(group_id, status)")
        
        # Варны
        with self.get_conn(self.warns_db) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS warns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    group_id INTEGER NOT NULL,
                    warned_by INTEGER,
                    reason TEXT DEFAULT '',
                    time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_warns_user_group ON warns(user_id, group_id)")
        
        # Муты
        with self.get_conn(self.mutes_db) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS mutes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    group_id INTEGER NOT NULL,
                    muted_by INTEGER,
                    reason TEXT DEFAULT '',
                    until TIMESTAMP,
                    time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    active INTEGER DEFAULT 1
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_mutes_active ON mutes(user_id, group_id, active)")
        
        # Пользователи
        with self.get_conn(self.users_db) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    miau_coins INTEGER DEFAULT 0,
                    total_messages INTEGER DEFAULT 0
                )
            """)
            
            conn.execute("""
                CREATE TABLE IF NOT EXISTS group_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    group_id INTEGER NOT NULL,
                    count INTEGER DEFAULT 0,
                    first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(user_id, group_id)
                )
            """)
        
        # Владельцы бота
        with self.get_conn(self.ids_db) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS owners (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT,
                    share REAL DEFAULT 100.0,
                    added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            # Добавляем владельцев из конфига
            for owner_id in BOT_OWNERS:
                conn.execute(
                    "INSERT OR IGNORE INTO owners (user_id, share) VALUES (?, 100.0)",
                    (owner_id,)
                )
        
        # Персонал (админы групп)
        with self.get_conn(self.staff_db) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS staff (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    group_id INTEGER NOT NULL,
                    level INTEGER DEFAULT 0,
                    promoted_by INTEGER,
                    promoted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(user_id, group_id)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_staff_group ON staff(group_id)")
        
        # Магазин
        with self.get_conn(self.shop_db) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS purchases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    item TEXT NOT NULL,
                    price INTEGER NOT NULL,
                    currency TEXT DEFAULT 'stars',
                    time TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            
            conn.execute("""
                CREATE TABLE IF NOT EXISTS shop_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    description TEXT,
                    price_stars INTEGER DEFAULT 0,
                    price_coins INTEGER DEFAULT 0,
                    item_type TEXT NOT NULL,
                    active INTEGER DEFAULT 1
                )
            """)
            
            # Товары по умолчанию
            default_items = [
                ("🔓 Размут", "Снятие мута в группе", 50, 500, "unmute"),
                ("🔓 Разбан", "Снятие бана во всех группах", 100, 1000, "unban"),
                ("⚠ Снятие варнов", "Удаление всех предупреждений", 30, 300, "unwarn"),
                ("🛡 Анти-спам защита", "Защита от спама на 24 часа", 200, 2000, "antispam"),
                ("💎 100 Мяу-коинов", "Внутренняя валюта", 10, 0, "coins_100"),
                ("💎 500 Мяу-коинов", "Внутренняя валюта", 40, 0, "coins_500"),
                ("💎 1000 Мяу-коинов", "Внутренняя валюта", 70, 0, "coins_1000"),
            ]
            for item in default_items:
                conn.execute(
                    "INSERT OR IGNORE INTO shop_items (name, description, price_stars, price_coins, item_type) VALUES (?, ?, ?, ?, ?)",
                    item
                )
        
        # Правила групп
        with self.get_conn(self.rules_db) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS rules (
                    group_id INTEGER PRIMARY KEY,
                    text TEXT NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_by INTEGER
                )
            """)
            
            conn.execute("""
                CREATE TABLE IF NOT EXISTS greetings (
                    group_id INTEGER PRIMARY KEY,
                    text TEXT,
                    enabled INTEGER DEFAULT 0,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
    
    # ==================== БАНЫ ====================
    def ban_user(self, user_id: int, username: str, group_id: int, 
                 banned_by: int, reason: str = "") -> bool:
        try:
            with self.get_conn(self.banned_db) as conn:
                # Проверяем, не забанен ли уже
                cursor = conn.execute(
                    "SELECT id FROM bans WHERE user_id=? AND group_id=? AND status='banned'",
                    (user_id, group_id)
                )
                if cursor.fetchone():
                    return False  # Уже забанен
                
                conn.execute(
                    "INSERT INTO bans (user_id, username, group_id, banned_by, reason) VALUES (?, ?, ?, ?, ?)",
                    (user_id, username, group_id, banned_by, reason)
                )
                return True
        except Exception as e:
            logger.error(f"Ban error: {e}")
            return False
    
    def unban_user(self, user_id: int, group_id: int = None) -> bool:
        try:
            with self.get_conn(self.banned_db) as conn:
                if group_id:
                    conn.execute(
                        "UPDATE bans SET status='unbanned' WHERE user_id=? AND group_id=? AND status='banned'",
                        (user_id, group_id)
                    )
                else:
                    conn.execute(
                        "UPDATE bans SET status='unbanned' WHERE user_id=? AND status='banned'",
                        (user_id,)
                    )
                return True
        except Exception as e:
            logger.error(f"Unban error: {e}")
            return False
    
    def is_banned(self, user_id: int, group_id: int = None) -> Tuple[bool, Optional[Dict]]:
        with self.get_conn(self.banned_db) as conn:
            if group_id:
                cursor = conn.execute(
                    "SELECT * FROM bans WHERE user_id=? AND group_id=? AND status='banned'",
                    (user_id, group_id)
                )
            else:
                cursor = conn.execute(
                    "SELECT * FROM bans WHERE user_id=? AND status='banned'",
                    (user_id,)
                )
            row = cursor.fetchone()
            if row:
                return True, dict(row)
            return False, None
    
    def get_user_bans(self, user_id: int) -> List[Dict]:
        with self.get_conn(self.banned_db) as conn:
            cursor = conn.execute(
                "SELECT * FROM bans WHERE user_id=? AND status='banned' ORDER BY time DESC",
                (user_id,)
            )
            return [dict(row) for row in cursor.fetchall()]
    
    # ==================== ВАРНЫ ====================
    def add_warn(self, user_id: int, group_id: int, warned_by: int, reason: str = "") -> int:
        with self.get_conn(self.warns_db) as conn:
            conn.execute(
                "INSERT INTO warns (user_id, group_id, warned_by, reason) VALUES (?, ?, ?, ?)",
                (user_id, group_id, warned_by, reason)
            )
            # Возвращаем общее количество варнов
            cursor = conn.execute(
                "SELECT COUNT(*) FROM warns WHERE user_id=? AND group_id=?",
                (user_id, group_id)
            )
            return cursor.fetchone()[0]
    
    def remove_warns(self, user_id: int, group_id: int) -> bool:
        with self.get_conn(self.warns_db) as conn:
            conn.execute(
                "DELETE FROM warns WHERE user_id=? AND group_id=?",
                (user_id, group_id)
            )
            return True
    
    def get_warns_count(self, user_id: int, group_id: int) -> int:
        with self.get_conn(self.warns_db) as conn:
            cursor = conn.execute(
                "SELECT COUNT(*) FROM warns WHERE user_id=? AND group_id=?",
                (user_id, group_id)
            )
            return cursor.fetchone()[0]
    
    def get_warns_list(self, user_id: int, group_id: int) -> List[Dict]:
        with self.get_conn(self.warns_db) as conn:
            cursor = conn.execute(
                "SELECT * FROM warns WHERE user_id=? AND group_id=? ORDER BY time DESC",
                (user_id, group_id)
            )
            return [dict(row) for row in cursor.fetchall()]
    
    # ==================== МУТЫ ====================
    def mute_user(self, user_id: int, group_id: int, muted_by: int, 
                  duration_minutes: int = 30, reason: str = "") -> Tuple[bool, datetime]:
        until = datetime.now() + timedelta(minutes=duration_minutes)
        with self.get_conn(self.mutes_db) as conn:
            conn.execute(
                "INSERT INTO mutes (user_id, group_id, muted_by, reason, until) VALUES (?, ?, ?, ?, ?)",
                (user_id, group_id, muted_by, reason, until)
            )
            return True, until
    
    def unmute_user(self, user_id: int, group_id: int) -> bool:
        with self.get_conn(self.mutes_db) as conn:
            conn.execute(
                "UPDATE mutes SET active=0 WHERE user_id=? AND group_id=? AND active=1",
                (user_id, group_id)
            )
            return True
    
    def is_muted(self, user_id: int, group_id: int) -> Tuple[bool, Optional[Dict]]:
        with self.get_conn(self.mutes_db) as conn:
            cursor = conn.execute(
                "SELECT * FROM mutes WHERE user_id=? AND group_id=? AND active=1 AND (until IS NULL OR until > ?)",
                (user_id, group_id, datetime.now())
            )
            row = cursor.fetchone()
            if row:
                return True, dict(row)
            return False, None
    
    # ==================== ПОЛЬЗОВАТЕЛИ ====================
    def register_user(self, user_id: int, username: str = "", first_name: str = ""):
        with self.get_conn(self.users_db) as conn:
            conn.execute("""
                INSERT INTO users (user_id, username, first_name, last_seen) 
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id) DO UPDATE SET 
                    username=COALESCE(?, username),
                    first_name=COALESCE(?, first_name),
                    last_seen=CURRENT_TIMESTAMP
            """, (user_id, username, first_name, username, first_name))
    
    def get_user(self, user_id: int) -> Optional[Dict]:
        with self.get_conn(self.users_db) as conn:
            cursor = conn.execute("SELECT * FROM users WHERE user_id=?", (user_id,))
            row = cursor.fetchone()
            return dict(row) if row else None
    
    def get_first_seen_formatted(self, user_id: int) -> str:
        user = self.get_user(user_id)
        if not user:
            return "Неизвестно"
        
        first_seen = datetime.fromisoformat(user['first_seen'])
        now = datetime.now()
        delta = now - first_seen
        
        months = delta.days // 30
        days = delta.days % 30
        hours = delta.seconds // 3600
        minutes = (delta.seconds % 3600) // 60
        
        parts = []
        if months > 0:
            parts.append(f"{months} мес.")
        if days > 0:
            parts.append(f"{days} дн.")
        parts.append(f"в {hours:02d}:{minutes:02d}")
        
        return " ".join(parts) if parts else "только что"
    
    def add_group_message(self, user_id: int, group_id: int):
        with self.get_conn(self.users_db) as conn:
            conn.execute("""
                INSERT INTO group_messages (user_id, group_id, count) 
                VALUES (?, ?, 1)
                ON CONFLICT(user_id, group_id) DO UPDATE SET count=count+1
            """, (user_id, group_id))
    
    def get_group_stats(self, user_id: int, group_id: int) -> Dict:
        with self.get_conn(self.users_db) as conn:
            cursor = conn.execute(
                "SELECT * FROM group_messages WHERE user_id=? AND group_id=?",
                (user_id, group_id)
            )
            row = cursor.fetchone()
            if row:
                data = dict(row)
                first_seen = datetime.fromisoformat(data['first_seen'])
                now = datetime.now()
                delta = now - first_seen
                
                months = delta.days // 30
                days = delta.days % 30
                
                data['time_ago'] = f"{months} мес. {days} дн." if months > 0 else f"{days} дн."
                return data
            return {"count": 0, "first_seen": "неизвестно", "time_ago": "0 дн."}
    
    # ==================== ПЕРСОНАЛ (ПРАВА) ====================
    def get_staff_level(self, user_id: int, group_id: int) -> int:
        """Получение уровня прав пользователя в группе"""
        # Создатель всегда 5
        if user_id in BOT_OWNERS:
            return PermissionLevel.CREATOR
        
        with self.get_conn(self.staff_db) as conn:
            cursor = conn.execute(
                "SELECT level FROM staff WHERE user_id=? AND group_id=?",
                (user_id, group_id)
            )
            row = cursor.fetchone()
            return row['level'] if row else PermissionLevel.DEFAULT
    
    def set_staff_level(self, user_id: int, group_id: int, level: int, promoted_by: int) -> bool:
        if level < 0 or level > 5:
            return False
        
        with self.get_conn(self.staff_db) as conn:
            if level == 0:
                conn.execute(
                    "DELETE FROM staff WHERE user_id=? AND group_id=?",
                    (user_id, group_id)
                )
            else:
                conn.execute("""
                    INSERT INTO staff (user_id, group_id, level, promoted_by, promoted_at) 
                    VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(user_id, group_id) DO UPDATE SET 
                        level=?, promoted_by=?, promoted_at=CURRENT_TIMESTAMP
                """, (user_id, group_id, level, promoted_by, level, promoted_by))
            return True
    
    def get_all_staff(self, group_id: int) -> List[Dict]:
        with self.get_conn(self.staff_db) as conn:
            cursor = conn.execute(
                "SELECT * FROM staff WHERE group_id=? AND level > 0 ORDER BY level DESC",
                (group_id,)
            )
            return [dict(row) for row in cursor.fetchall()]
    
    # ==================== МАГАЗИН ====================
    def get_shop_items(self) -> List[Dict]:
        with self.get_conn(self.shop_db) as conn:
            cursor = conn.execute("SELECT * FROM shop_items WHERE active=1")
            return [dict(row) for row in cursor.fetchall()]
    
    def get_shop_item(self, item_id: int) -> Optional[Dict]:
        with self.get_conn(self.shop_db) as conn:
            cursor = conn.execute("SELECT * FROM shop_items WHERE id=?", (item_id,))
            row = cursor.fetchone()
            return dict(row) if row else None
    
    def buy_item(self, user_id: int, item_id: int, currency: str = "stars") -> Tuple[bool, str]:
        item = self.get_shop_item(item_id)
        if not item:
            return False, "Товар не найден"
        
        price = item['price_stars'] if currency == "stars" else item['price_coins']
        
        if currency == "coins":
            # Проверяем мяу-коины
            current_coins = self.get_miau_coins(user_id)
            if current_coins < price:
                return False, f"Недостаточно мяу-коинов! Нужно {price}, у вас {current_coins}"
            
            if not self.spend_miau_coins(user_id, price):
                return False, "Ошибка списания коинов"
        else:
            # Звёзды обрабатываются через Telegram Payments
            pass
        
        # Записываем покупку
        with self.get_conn(self.shop_db) as conn:
            conn.execute(
                "INSERT INTO purchases (user_id, item, price, currency) VALUES (?, ?, ?, ?)",
                (user_id, item['name'], price, currency)
            )
        
        return True, f"✅ Куплено: {item['name']}"
    
    def get_miau_coins(self, user_id: int) -> int:
        with self.get_conn(self.users_db) as conn:
            cursor = conn.execute("SELECT miau_coins FROM users WHERE user_id=?", (user_id,))
            row = cursor.fetchone()
            return row['miau_coins'] if row else 0
    
    def add_miau_coins(self, user_id: int, amount: int):
        with self.get_conn(self.users_db) as conn:
            conn.execute(
                "UPDATE users SET miau_coins=miau_coins+? WHERE user_id=?",
                (amount, user_id)
            )
    
    def spend_miau_coins(self, user_id: int, amount: int) -> bool:
        with self.get_conn(self.users_db) as conn:
            cursor = conn.execute("SELECT miau_coins FROM users WHERE user_id=?", (user_id,))
            row = cursor.fetchone()
            if row and row['miau_coins'] >= amount:
                conn.execute(
                    "UPDATE users SET miau_coins=miau_coins-? WHERE user_id=?",
                    (amount, user_id)
                )
                return True
            return False
    
    # ==================== ВЛАДЕЛЬЦЫ ====================
    def get_owners(self) -> List[Dict]:
        with self.get_conn(self.ids_db) as conn:
            cursor = conn.execute("SELECT * FROM owners")
            return [dict(row) for row in cursor.fetchall()]
    
    def distribute_stars(self, amount: int):
        """Распределение звёзд между владельцами"""
        owners = self.get_owners()
        if not owners:
            return
        
        # 10% комиссия
        after_commission = int(amount * 0.9)
        
        total_share = sum(o['share'] for o in owners)
        if total_share == 0:
            return
        
        for owner in owners:
            owner_cut = int(after_commission * (owner['share'] / total_share))
            # Конвертация в мяу-коины (1 звезда = 10 коинов)
            self.add_miau_coins(owner['user_id'], owner_cut * 10)
    
    # ==================== ПРАВИЛА ====================
    def set_rules(self, group_id: int, text: str, updated_by: int):
        with self.get_conn(self.rules_db) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO rules (group_id, text, updated_by, updated_at) 
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            """, (group_id, text, updated_by))
    
    def get_rules(self, group_id: int) -> Optional[str]:
        with self.get_conn(self.rules_db) as conn:
            cursor = conn.execute("SELECT text FROM rules WHERE group_id=?", (group_id,))
            row = cursor.fetchone()
            return row['text'] if row else None
    
    def set_greeting(self, group_id: int, text: str, enabled: bool = True):
        with self.get_conn(self.rules_db) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO greetings (group_id, text, enabled, updated_at) 
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            """, (group_id, text, 1 if enabled else 0))
    
    def get_greeting(self, group_id: int) -> Optional[str]:
        with self.get_conn(self.rules_db) as conn:
            cursor = conn.execute(
                "SELECT text FROM greetings WHERE group_id=? AND enabled=1",
                (group_id,)
            )
            row = cursor.fetchone()
            return row['text'] if row else None


# ============================================================
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# ============================================================
db = Database()

def get_user_mention(user) -> str:
    """Получение упоминания пользователя"""
    if user.username:
        return f"@{user.username}"
    else:
        return f'<a href="tg://user?id={user.id}">{user.first_name or "Пользователь"}</a>'

def get_user_display(user) -> str:
    """Получение отображаемого имени"""
    if user.username:
        return f"@{user.username}"
    elif user.first_name:
        return user.first_name
    else:
        return f"ID:{user.id}"

def require_permission(min_level: int):
    """Декоратор для проверки прав"""
    def decorator(func):
        async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
            if not update.effective_chat or update.effective_chat.type == "private":
                return await func(update, context, *args, **kwargs)
            
            user_id = update.effective_user.id
            chat_id = update.effective_chat.id
            user_level = db.get_staff_level(user_id, chat_id)
            
            if user_level < min_level:
                await update.message.reply_text(
                    f"🚫 Недостаточно прав!\n"
                    f"Требуется: {PermissionLevel.NAMES[min_level]}\n"
                    f"Ваш уровень: {PermissionLevel.NAMES[user_level]}"
                )
                return
            
            return await func(update, context, *args, **kwargs)
        return wrapper
    return decorator

def is_admin_check(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Проверка, является ли пользователь админом чата (Telegram)"""
    try:
        chat_id = update.effective_chat.id
        user_id = update.effective_user.id
        member = context.bot.get_chat_member(chat_id, user_id)
        return member.status in [
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.OWNER
        ]
    except:
        return False


# ============================================================
# ОБРАБОТЧИКИ КОМАНД
# ============================================================

# === СТАРТ (ЛС) ===
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Приветственное сообщение в ЛС"""
    user = update.effective_user
    db.register_user(user.id, user.username, user.first_name)
    
    first_seen = db.get_first_seen_formatted(user.id)
    
    keyboard = [
        [InlineKeyboardButton("🛒 Магазин", callback_data="shop_main")],
        [InlineKeyboardButton("👤 Мой профиль", callback_data="profile")],
        [
            InlineKeyboardButton("💎 Поддержать", callback_data="donate_menu"),
            InlineKeyboardButton("📋 Инфо", callback_data="info")
        ],
    ]
    
    await update.message.reply_text(
        f"🐱 *Привет, {get_user_display(user)}!*\n\n"
        f"🕐 *Первое появление:* {first_seen}\n\n"
        f"Я — KOTIM, многофункциональный бот для управления группами.\n"
        f"Выбери действие:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


# === КТО Я (группа) ===
async def whoami_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Статистика пользователя в группе"""
    if update.effective_chat.type == "private":
        await update.message.reply_text("Эта команда работает только в группах!")
        return
    
    user = update.effective_user
    chat_id = update.effective_chat.id
    
    db.register_user(user.id, user.username, user.first_name)
    stats = db.get_group_stats(user.id, chat_id)
    first_seen_global = db.get_first_seen_formatted(user.id)
    coins = db.get_miau_coins(user.id)
    level = db.get_staff_level(user.id, chat_id)
    warns = db.get_warns_count(user.id, chat_id)
    
    text = (
        f"🐱 *Твоя статистика в этом чате:*\n\n"
        f"👤 *Имя:* {get_user_display(user)}\n"
        f"🆔 *ID:* `{user.id}`\n"
        f"⭐ *Уровень:* {PermissionLevel.NAMES[level]}\n"
        f"💬 *Сообщений:* {stats['count']}\n"
        f"🕐 *В чате с:* {stats['time_ago']} назад\n"
        f"🌍 *В боте с:* {first_seen_global}\n"
        f"⚠ *Варнов:* {warns}/3\n"
        f"💎 *Мяу-коинов:* {coins} 🐱"
    )
    
    await update.message.reply_text(
        text,
        parse_mode=ParseMode.MARKDOWN
    )


# === /STAFF ===
async def staff_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Список персонала группы"""
    if update.effective_chat.type == "private":
        await update.message.reply_text("Эта команда работает только в группах!")
        return
    
    chat_id = update.effective_chat.id
    staff_list = db.get_all_staff(chat_id)
    
    if not staff_list:
        await update.message.reply_text("📋 В этой группе нет назначенного персонала.")
        return
    
    # Группируем по уровням
    levels = {}
    for staff in staff_list:
        lvl = staff['level']
        if lvl not in levels:
            levels[lvl] = []
        levels[lvl].append(staff)
    
    text = "👑 *Персонал группы:*\n\n"
    for lvl in range(5, 0, -1):
        if lvl in levels:
            text += f"{PermissionLevel.EMOJI[lvl]} *{PermissionLevel.NAMES[lvl]}:*\n"
            for staff in levels[lvl]:
                text += f"  • `{staff['user_id']}`\n"
            text += "\n"
    
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


# === СНЯТЬ ===
@require_permission(PermissionLevel.SENIOR_ADMIN)
async def remove_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Снятие прав (сброс до 0)"""
    if not update.message.reply_to_message:
        await update.message.reply_text("❌ Ответь на сообщение пользователя, которого нужно снять!")
        return
    
    target = update.message.reply_to_message.from_user
    chat_id = update.effective_chat.id
    
    if target.id in BOT_OWNERS:
        await update.message.reply_text("🚫 Нельзя снять создателя бота!")
        return
    
    db.set_staff_level(target.id, chat_id, 0, update.effective_user.id)
    
    await update.message.reply_text(
        f"✅ С пользователя {get_user_mention(target)} сняты все права.\n"
        f"Уровень: {PermissionLevel.NAMES[0]}",
        parse_mode=ParseMode.HTML
    )


# === ПОВЫСИТЬ ===
@require_permission(PermissionLevel.SENIOR_ADMIN)
async def promote_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Повышение пользователя"""
    if not update.message.reply_to_message:
        await update.message.reply_text(
            "❌ Использование: ответь на сообщение и напиши:\n"
            "`повысить [1-5]`\n\n"
            "Уровни:\n"
            "1 — Мл. Модератор\n"
            "2 — Гл. Модератор\n"
            "3 — Мл. Администратор\n"
            "4 — Гл. Администратор\n"
            "5 — Создатель",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    target = update.message.reply_to_message.from_user
    chat_id = update.effective_chat.id
    
    # Получаем уровень из текста
    args = update.message.text.split()
    if len(args) < 2:
        await update.message.reply_text("❌ Укажи уровень (1-5)!")
        return
    
    try:
        new_level = int(args[1])
    except ValueError:
        await update.message.reply_text("❌ Уровень должен быть числом от 1 до 5!")
        return
    
    if new_level < 1 or new_level > 5:
        await update.message.reply_text("❌ Уровень должен быть от 1 до 5!")
        return
    
    # Проверяем, не выше ли повышающий
    promoter_level = db.get_staff_level(update.effective_user.id, chat_id)
    if new_level >= promoter_level and update.effective_user.id not in BOT_OWNERS:
        await update.message.reply_text("🚫 Нельзя повысить до своего уровня или выше!")
        return
    
    db.set_staff_level(target.id, chat_id, new_level, update.effective_user.id)
    
    await update.message.reply_text(
        f"✅ {get_user_mention(target)} повышен до:\n"
        f"{PermissionLevel.NAMES[new_level]}",
        parse_mode=ParseMode.HTML
    )


# === БАН ===
@require_permission(PermissionLevel.JUNIOR_MODER)
async def ban_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Бан пользователя"""
    if not update.message.reply_to_message:
        await update.message.reply_text("❌ Ответь на сообщение нарушителя!")
        return
    
    target = update.message.reply_to_message.from_user
    chat_id = update.effective_chat.id
    
    if target.id in BOT_OWNERS:
        await update.message.reply_text("🚫 Нельзя забанить создателя бота!")
        return
    
    # Проверяем права цели
    target_level = db.get_staff_level(target.id, chat_id)
    user_level = db.get_staff_level(update.effective_user.id, chat_id)
    
    if target_level >= user_level and update.effective_user.id not in BOT_OWNERS:
        await update.message.reply_text("🚫 Нельзя забанить равного или выше по рангу!")
        return
    
    reason = ' '.join(update.message.text.split()[1:]) if len(update.message.text.split()) > 1 else "Нарушение правил"
    
    try:
        await context.bot.ban_chat_member(chat_id, target.id)
        db.ban_user(target.id, target.username or "", chat_id, update.effective_user.id, reason)
        
        await update.message.reply_text(
            f"🚫 {get_user_mention(target)} *забанен*\n"
            f"📝 Причина: {reason}",
            parse_mode=ParseMode.MARKDOWN
        )
    except Forbidden:
        await update.message.reply_text("❌ У бота недостаточно прав для бана!")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")


# === МУТ ===
@require_permission(PermissionLevel.JUNIOR_MODER)
async def mute_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Мут пользователя"""
    if not update.message.reply_to_message:
        await update.message.reply_text(
            "❌ Ответь на сообщение и укажи время:\n"
            "`мут 30` — на 30 минут\n"
            "`мут 1ч` — на 1 час\n"
            "`мут 1д` — на 1 день",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    target = update.message.reply_to_message.from_user
    chat_id = update.effective_chat.id
    
    # Парсим время
    args = update.message.text.split()
    duration = 30  # по умолчанию 30 минут
    
    if len(args) >= 2:
        time_str = args[1].lower()
        if time_str.endswith('ч'):
            duration = int(time_str[:-1]) * 60
        elif time_str.endswith('д'):
            duration = int(time_str[:-1]) * 1440
        elif time_str.endswith('м'):
            duration = int(time_str[:-1])
        elif time_str.isdigit():
            duration = int(time_str)
    
    reason = ' '.join(args[2:]) if len(args) > 2 else "Нарушение правил"
    
    try:
        until = datetime.now() + timedelta(minutes=duration)
        await context.bot.restrict_chat_member(
            chat_id, target.id,
            permissions=ChatPermissions(can_send_messages=False),
            until_date=until
        )
        
        db.mute_user(target.id, chat_id, update.effective_user.id, duration, reason)
        
        await update.message.reply_text(
            f"🔇 {get_user_mention(target)} *замучен*\n"
            f"⏰ Длительность: {duration} мин.\n"
            f"📝 Причина: {reason}\n"
            f"🕐 До: {until.strftime('%H:%M %d.%m.%Y')}",
            parse_mode=ParseMode.MARKDOWN
        )
    except Forbidden:
        await update.message.reply_text("❌ У бота недостаточно прав!")
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")


# === РАЗМУТ ===
@require_permission(PermissionLevel.JUNIOR_MODER)
async def unmute_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Размут пользователя"""
    if not update.message.reply_to_message:
        await update.message.reply_text("❌ Ответь на сообщение пользователя для размута!")
        return
    
    target = update.message.reply_to_message.from_user
    chat_id = update.effective_chat.id
    
    try:
        await context.bot.restrict_chat_member(
            chat_id, target.id,
            permissions=ChatPermissions(
                can_send_messages=True,
                can_send_media_messages=True,
                can_send_other_messages=True,
                can_add_web_page_previews=True
            )
        )
        
        db.unmute_user(target.id, chat_id)
        
        await update.message.reply_text(
            f"🔊 {get_user_mention(target)} *размучен*",
            parse_mode=ParseMode.MARKDOWN
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")


# === КИК ===
@require_permission(PermissionLevel.JUNIOR_MODER)
async def kick_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Кик пользователя"""
    if not update.message.reply_to_message:
        await update.message.reply_text("❌ Ответь на сообщение пользователя для кика!")
        return
    
    target = update.message.reply_to_message.from_user
    chat_id = update.effective_chat.id
    
    try:
        await context.bot.ban_chat_member(chat_id, target.id)
        await context.bot.unban_chat_member(chat_id, target.id)  # Разбаниваем сразу
        
        await update.message.reply_text(
            f"👢 {get_user_mention(target)} *кикнут из чата*",
            parse_mode=ParseMode.MARKDOWN
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {str(e)}")


# === ВАРН ===
@require_permission(PermissionLevel.JUNIOR_MODER)
async def warn_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Предупреждение"""
    if not update.message.reply_to_message:
        await update.message.reply_text("❌ Ответь на сообщение нарушителя!")
        return
    
    target = update.message.reply_to_message.from_user
    chat_id = update.effective_chat.id
    reason = ' '.join(update.message.text.split()[1:]) if len(update.message.text.split()) > 1 else "Нарушение"
    
    count = db.add_warn(target.id, chat_id, update.effective_user.id, reason)
    
    if count >= 3:
        # Автоматический бан
        try:
            await context.bot.ban_chat_member(chat_id, target.id)
            db.ban_user(target.id, target.username or "", chat_id, update.effective_user.id, "3/3 варнов")
            db.remove_warns(target.id, chat_id)
            
            await update.message.reply_text(
                f"⚠ {get_user_mention(target)} получил 3/3 варнов и был *автоматически забанен*!\n"
                f"📝 Причина: {reason}",
                parse_mode=ParseMode.MARKDOWN
            )
        except Exception as e:
            await update.message.reply_text(f"⚠ Варн {count}/3. Ошибка автобана: {str(e)}")
    else:
        await update.message.reply_text(
            f"⚠ {get_user_mention(target)} получил предупреждение *({count}/3)*\n"
            f"📝 Причина: {reason}",
            parse_mode=ParseMode.MARKDOWN
        )


# === ПРАВИЛА ===
@require_permission(PermissionLevel.JUNIOR_ADMIN)
async def add_rules_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Добавление/изменение правил"""
    if update.effective_chat.type == "private":
        await update.message.reply_text("Эта команда только для групп!")
        return
    
    chat_id = update.effective_chat.id
    text = ' '.join(update.message.text.split()[1:])
    
    if not text:
        await update.message.reply_text(
            "❌ Использование: `+правила [текст правил]`\n"
            "Поддерживается HTML и Markdown.",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    db.set_rules(chat_id, text, update.effective_user.id)
    await update.message.reply_text("✅ Правила обновлены!")


async def rules_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Просмотр правил"""
    if update.effective_chat.type == "private":
        await update.message.reply_text("Эта команда только для групп!")
        return
    
    chat_id = update.effective_chat.id
    rules = db.get_rules(chat_id)
    
    if not rules:
        await update.message.reply_text(
            "❌ Правила не установлены!\n"
            "Администратор может добавить их командой `+правила`",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    await update.message.reply_text(
        f"📋 *Правила группы:*\n\n{rules}",
        parse_mode=ParseMode.MARKDOWN
    )


# === ПРИВЕТСТВИЕ ===
@require_permission(PermissionLevel.JUNIOR_ADMIN)
async def set_greeting_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Установка приветствия"""
    if update.effective_chat.type == "private":
        await update.message.reply_text("Эта команда только для групп!")
        return
    
    chat_id = update.effective_chat.id
    text = ' '.join(update.message.text.split()[1:])
    
    if not text:
        await update.message.reply_text(
            "❌ Использование: `+приветствие [текст]`\n\n"
            "Переменные:\n"
            "`{username}` — имя пользователя\n"
            "`{mention}` — упоминание\n"
            "`{chat}` — название чата\n"
            "`{dt}` — дата первого появления",
            parse_mode=ParseMode.MARKDOWN
        )
        return
    
    db.set_greeting(chat_id, text, True)
    await update.message.reply_text("✅ Приветствие установлено!")


# ============================================================
# ОБРАБОТЧИКИ ВХОДА В ГРУППУ
# ============================================================
async def on_user_join(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка входа нового участника"""
    chat = update.effective_chat
    
    for member in update.message.new_chat_members:
        if member.is_bot:
            continue
        
        db.register_user(member.id, member.username, member.first_name)
        
        # Проверяем приветствие
        greeting = db.get_greeting(chat.id)
        if greeting:
            text = greeting.replace("{username}", get_user_display(member))
            text = text.replace("{mention}", get_user_mention(member))
            text = text.replace("{chat}", chat.title or "чат")
            text = text.replace("{dt}", db.get_first_seen_formatted(member.id))
            
            await update.message.reply_text(text, parse_mode=ParseMode.HTML)


# ============================================================
# ОБРАБОТЧИК СООБЩЕНИЙ В ГРУППЕ
# ============================================================
async def on_group_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Отслеживание сообщений в группе"""
    if not update.message or not update.message.from_user:
        return
    
    user = update.message.from_user
    chat_id = update.effective_chat.id
    
    db.register_user(user.id, user.username, user.first_name)
    db.add_group_message(user.id, chat_id)


# ============================================================
# CALLBACK ОБРАБОТЧИКИ (КНОПКИ)
# ============================================================

# === ГЛАВНОЕ МЕНЮ (ЛС) ===
async def main_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Возврат в главное меню"""
    query = update.callback_query
    await query.answer()
    
    user = update.effective_user
    first_seen = db.get_first_seen_formatted(user.id)
    
    keyboard = [
        [InlineKeyboardButton("🛒 Магазин", callback_data="shop_main")],
        [InlineKeyboardButton("👤 Мой профиль", callback_data="profile")],
        [
            InlineKeyboardButton("💎 Поддержать", callback_data="donate_menu"),
            InlineKeyboardButton("📋 Инфо", callback_data="info")
        ],
    ]
    
    await query.edit_message_text(
        f"🐱 *Привет, {get_user_display(user)}!*\n\n"
        f"🕐 *Первое появление:* {first_seen}\n\n"
        f"Выбери действие:",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


# === ПРОФИЛЬ ===
async def profile_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Просмотр профиля"""
    query = update.callback_query
    await query.answer()
    
    user = update.effective_user
    db.register_user(user.id, user.username, user.first_name)
    
    user_data = db.get_user(user.id)
    coins = db.get_miau_coins(user.id)
    first_seen = db.get_first_seen_formatted(user.id)
    
    text = (
        f"👤 *Профиль*\n\n"
        f"🆔 ID: `{user.id}`\n"
        f"👤 Имя: {get_user_display(user)}\n"
        f"🕐 В боте с: {first_seen}\n"
        f"💬 Всего сообщений: {user_data['total_messages'] if user_data else 0}\n"
        f"💎 Мяу-коинов: {coins} 🐱\n"
    )
    
    # Проверяем баны
    is_banned, ban_info = db.is_banned(user.id)
    if is_banned:
        text += f"\n⚠ *Статус:* Забанен в группе `{ban_info['group_id']}`\n"
    
    keyboard = [
        [InlineKeyboardButton("💎 Купить мяу-коины", callback_data="shop_coins")],
        [InlineKeyboardButton("« Назад", callback_data="main_menu")],
    ]
    
    await query.edit_message_text(
        text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


# === МАГАЗИН ===
async def shop_main_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Главная страница магазина"""
    query = update.callback_query
    await query.answer()
    
    user_id = update.effective_user.id
    
    # Проверяем баны
    is_banned, bans = db.is_banned(user_id)
    banned_groups = db.get_user_bans(user_id)
    
    text = "🛒 *Магазин KOTIM*\n\n"
    
    if banned_groups:
        text += "⚠ *У вас есть активные баны:*\n"
        for ban in banned_groups[:3]:
            text += f"• Группа `{ban['group_id']}` — {ban['reason'] or 'без причины'}\n"
        text += "\n"
    
    text += "Выберите товар:\n"
    
    items = db.get_shop_items()
    keyboard = []
    
    for item in items:
        if item['item_type'] == 'coins_100' or item['item_type'] == 'coins_500' or item['item_type'] == 'coins_1000':
            continue  # Коинам отдельная кнопка
        
        price_text = ""
        if item['price_stars'] > 0:
            price_text += f"⭐{item['price_stars']}"
        if item['price_coins'] > 0:
            if price_text:
                price_text += " / "
            price_text += f"🐱{item['price_coins']}"
        
        keyboard.append([
            InlineKeyboardButton(
                f"{item['name']} — {price_text}",
                callback_data=f"shop_buy_{item['id']}"
            )
        ])
    
    keyboard.append([InlineKeyboardButton("💎 Купить мяу-коины", callback_data="shop_coins")])
    
    if banned_groups:
        keyboard.append([InlineKeyboardButton("🔓 Разбанить меня", callback_data="shop_unban_me")])
    
    keyboard.append([InlineKeyboardButton("« Назад", callback_data="main_menu")])
    
    await query.edit_message_text(
        text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


# === ПОКУПКА МЯУ-КОИНОВ ===
async def shop_coins_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Меню покупки коинов"""
    query = update.callback_query
    await query.answer()
    
    keyboard = [
        [InlineKeyboardButton("💎 100 коинов — ⭐10", callback_data="shop_buy_coins_100")],
        [InlineKeyboardButton("💎 500 коинов — ⭐40", callback_data="shop_buy_coins_500")],
        [InlineKeyboardButton("💎 1000 коинов — ⭐70", callback_data="shop_buy_coins_1000")],
        [InlineKeyboardButton("« Назад в магазин", callback_data="shop_main")],
    ]
    
    await query.edit_message_text(
        "💎 *Покупка Мяу-коинов*\n\n"
        "Мяу-коины — внутренняя валюта KOTIM.\n"
        "Используются для покупки разбанов, размутов и защиты.\n\n"
        "Оплата через Telegram Stars ⭐",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


# === ОБРАБОТЧИК ПОКУПКИ ===
async def shop_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка покупки товара"""
    query = update.callback_query
    data = query.data
    
    await query.answer()
    
    user_id = update.effective_user.id
    
    if data.startswith("shop_buy_coins_"):
        amount = int(data.split("_")[-1])
        
        # Отправляем инвойс на звёзды
        prices = {
            100: 10,
            500: 40,
            1000: 70,
        }
        
        try:
            await context.bot.send_invoice(
                chat_id=user_id,
                title="Мяу-коины KOTIM",
                description=f"Покупка {amount} Мяу-коинов",
                payload=f"coins_{amount}",
                provider_token="",  # Для звёзд не нужен
                currency="XTR",
                prices=[LabeledPrice(f"{amount} коинов", prices[amount])],
            )
            await query.edit_message_text(
                f"💎 Счёт на {amount} Мяу-коинов отправлен!\n"
                "Оплати через Telegram Stars.",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("« Назад", callback_data="shop_coins")
                ]])
            )
        except Exception as e:
            await query.edit_message_text(
                f"❌ Ошибка создания счёта: {str(e)}",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("« Назад", callback_data="shop_coins")
                ]])
            )
    
    elif data.startswith("shop_buy_"):
        item_id = int(data.split("_")[-1])
        item = db.get_shop_item(item_id)
        
        if not item:
            await query.edit_message_text(
                "❌ Товар не найден!",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("« Назад", callback_data="shop_main")
                ]])
            )
            return
        
        # Пробуем купить за коины
        if item['price_coins'] > 0:
            success, message = db.buy_item(user_id, item_id, "coins")
            
            if success:
                # Применяем эффект
                if item['item_type'] == 'unmute':
                    # Размут во всех группах
                    pass
                elif item['item_type'] == 'unban':
                    db.unban_user(user_id)
                elif item['item_type'] == 'unwarn':
                    pass  # Нужна группа
                elif item['item_type'] == 'antispam':
                    pass  # Антиспам защита
                
                await query.edit_message_text(
                    f"✅ {message}\n\n"
                    f"Осталось коинов: {db.get_miau_coins(user_id)} 🐱",
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton("« В магазин", callback_data="shop_main")
                    ]])
                )
            else:
                await query.edit_message_text(
                    f"❌ {message}\n\n"
                    f"Ваши коины: {db.get_miau_coins(user_id)} 🐱",
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton("💎 Купить коины", callback_data="shop_coins"),
                        InlineKeyboardButton("« Назад", callback_data="shop_main")
                    ]])
                )
    
    elif data == "shop_unban_me":
        user_bans = db.get_user_bans(user_id)
        
        if not user_bans:
            await query.edit_message_text(
                "✅ У вас нет активных банов!",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("« Назад", callback_data="shop_main")
                ]])
            )
            return
        
        # Цена разбана
        unban_price = 1000  # в коинах
        current_coins = db.get_miau_coins(user_id)
        
        if current_coins >= unban_price:
            if db.spend_miau_coins(user_id, unban_price):
                db.unban_user(user_id)
                await query.edit_message_text(
                    "✅ Вы разбанены во всех группах!\n"
                    f"Потрачено: {unban_price} 🐱",
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton("« В магазин", callback_data="shop_main")
                    ]])
                )
            else:
                await query.edit_message_text(
                    "❌ Ошибка списания коинов.",
                    reply_markup=InlineKeyboardMarkup([[
                        InlineKeyboardButton("« Назад", callback_data="shop_main")
                    ]])
                )
        else:
            await query.edit_message_text(
                f"❌ Недостаточно коинов!\n"
                f"Нужно: {unban_price} 🐱\n"
                f"У вас: {current_coins} 🐱",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton("💎 Купить коины", callback_data="shop_coins")],
                    [InlineKeyboardButton("« Назад", callback_data="shop_main")]
                ])
            )


# === ПОДДЕРЖКА ===
async def donate_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Меню поддержки"""
    query = update.callback_query
    await query.answer()
    
    keyboard = [
        [InlineKeyboardButton("⭐ 5 звёзд", callback_data="donate_5")],
        [InlineKeyboardButton("⭐ 10 звёзд", callback_data="donate_10")],
        [InlineKeyboardButton("⭐ 25 звёзд", callback_data="donate_25")],
        [InlineKeyboardButton("⭐ 50 звёзд", callback_data="donate_50")],
        [InlineKeyboardButton("⭐ 100 звёзд", callback_data="donate_100")],
        [InlineKeyboardButton("« Назад", callback_data="main_menu")],
    ]
    
    await query.edit_message_text(
        "💎 *Поддержать разработку KOTIM*\n\n"
        "Выбери сумму поддержки в Telegram Stars.\n"
        "Все средства идут на развитие бота и поддержку серверов.\n\n"
        "Спасибо за твою поддержку! 🐱❤️",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def donate_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка доната"""
    query = update.callback_query
    data = query.data
    
    amount = int(data.split("_")[1])
    
    await query.answer()
    
    try:
        await context.bot.send_invoice(
            chat_id=update.effective_user.id,
            title="Поддержка KOTIM",
            description=f"Донат на развитие бота",
            payload=f"donate_{amount}",
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(f"Поддержка {amount}⭐", amount)],
        )
        
        await query.edit_message_text(
            f"💎 Спасибо за поддержку в {amount}⭐!\n"
            "Счёт отправлен в чат.",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("« Назад", callback_data="donate_menu")
            ]])
        )
    except Exception as e:
        await query.edit_message_text(
            f"❌ Ошибка: {str(e)}",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("« Назад", callback_data="donate_menu")
            ]])
        )


# === ИНФО ===
async def info_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Информация о боте"""
    query = update.callback_query
    await query.answer()
    
    owners = db.get_owners()
    owners_text = ""
    for owner in owners:
        owners_text += f"• `{owner['user_id']}` — {owner['share']}%\n"
    
    text = (
        f"🐱 *KOTIM Bot v{BOT_VERSION}*\n\n"
        f"Многофункциональный бот для управления группами.\n\n"
        f"*Возможности:*\n"
        f"• Модерация (бан, мут, кик, варн)\n"
        f"• Система прав (5 уровней)\n"
        f"• Магазин с Мяу-коинами\n"
        f"• Приветствия и правила\n"
        f"• Статистика пользователей\n\n"
        f"*Владельцы:*\n{owners_text}\n"
        f"*Запущен через:* Wakic Bootloader\n"
        f"*Базы данных:* {DB_PATH}"
    )
    
    await query.edit_message_text(
        text,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("« Назад", callback_data="main_menu")
        ]])
    )


# ============================================================
# ОБРАБОТЧИК ПЛАТЕЖЕЙ
# ============================================================
async def pre_checkout_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Подтверждение платежа"""
    query = update.pre_checkout_query
    
    # Всегда подтверждаем
    await query.answer(ok=True)


async def successful_payment_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Успешный платёж"""
    payment = update.message.successful_payment
    user_id = update.effective_user.id
    payload = payment.invoice_payload
    
    if payload.startswith("coins_"):
        amount = int(payload.split("_")[1])
        db.add_miau_coins(user_id, amount)
        
        await update.message.reply_text(
            f"✅ Куплено {amount} Мяу-коинов!\n"
            f"Баланс: {db.get_miau_coins(user_id)} 🐱"
        )
    
    elif payload.startswith("donate_"):
        amount = int(payload.split("_")[1])
        db.distribute_stars(amount)
        
        await update.message.reply_text(
            f"❤️ Спасибо за поддержку в {amount}⭐!\n"
            "Средства распределены между владельцами бота."
        )
    
    elif payload == "unban_payload":
        db.unban_user(user_id)
        await update.message.reply_text("✅ Вы разбанены во всех группах!")
    
    elif payload == "unmute_payload":
        await update.message.reply_text("✅ Размут применён!")
    
    db.add_purchase(user_id, payload, payment.total_amount, "stars")


# ============================================================
# ОБРАБОТЧИК ОШИБОК
# ============================================================
async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка ошибок"""
    logger.error(f"Ошибка: {context.error}")
    
    error_messages = {
        "ERR#001": "Неверный токен бота",
        "ERR#002": "Нет подключения к интернету",
        "ERR#003": "Ошибка базы данных",
        "ERR#005": "Telegram API недоступен",
    }
    
    if update and update.effective_message:
        try:
            await update.effective_message.reply_text(
                f"❌ Произошла ошибка!\n"
                f"Код: {str(context.error)[:50]}"
            )
        except:
            pass


# ============================================================
# ПЛАНИРОВЩИК (размут по таймеру)
# ============================================================
async def check_expired_mutes(context: CallbackContext):
    """Проверка истёкших мутов"""
    try:
        conn = db.get_conn(db.mutes_db)
        cursor = conn.execute(
            "SELECT * FROM mutes WHERE active=1 AND until IS NOT NULL AND until <= ?",
            (datetime.now(),)
        )
        expired = cursor.fetchall()
        conn.close()
        
        for mute in expired:
            try:
                await context.bot.restrict_chat_member(
                    mute['group_id'], mute['user_id'],
                    permissions=ChatPermissions(
                        can_send_messages=True,
                        can_send_media_messages=True,
                        can_send_other_messages=True,
                        can_add_web_page_previews=True
                    )
                )
                db.unmute_user(mute['user_id'], mute['group_id'])
                logger.info(f"Размучен: {mute['user_id']} в {mute['group_id']}")
            except Exception as e:
                logger.error(f"Ошибка размута: {e}")
    except Exception as e:
        logger.error(f"Ошибка проверки мутов: {e}")


# ============================================================
# ЗАПУСК БОТА
# ============================================================
def main():
    """Точка входа"""
    if not BOT_TOKEN:
        print("[ERR#001] Не указан токен бота!")
        print("Установите переменную окружения BOT_TOKEN")
        sys.exit(1)
    
    print(f"🐱 Запуск {BOT_NAME} v{BOT_VERSION}")
    print(f"📁 Базы данных: {DB_PATH}")
    print(f"👑 Владельцы: {BOT_OWNERS}")
    
    # Создаём приложение
    application = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .build()
    )
    
    # === РЕГИСТРАЦИЯ КОМАНД ===
    
    # Основные команды
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("staff", staff_command))
    application.add_handler(CommandHandler("whoami", whoami_command))
    application.add_handler(CommandHandler("ктоя", whoami_command))
    
    # Модерация
    application.add_handler(CommandHandler("ban", ban_command))
    application.add_handler(CommandHandler("mute", mute_command))
    application.add_handler(CommandHandler("unmute", unmute_command))
    application.add_handler(CommandHandler("kick", kick_command))
    application.add_handler(CommandHandler("warn", warn_command))
    application.add_handler(CommandHandler("варн", warn_command))
    
    # Права
    application.add_handler(CommandHandler("снять", remove_command))
    application.add_handler(CommandHandler("повысить", promote_command))
    
    # Правила
    application.add_handler(CommandHandler("rules", rules_command))
    application.add_handler(CommandHandler("правила", rules_command))
    application.add_handler(CommandHandler("add_rules", add_rules_command))
    application.add_handler(CommandHandler("+правила", add_rules_command))
    application.add_handler(CommandHandler("set_greeting", set_greeting_command))
    application.add_handler(CommandHandler("+приветствие", set_greeting_command))
    
    # === CALLBACK HANDLERS ===
    application.add_handler(CallbackQueryHandler(main_menu_callback, pattern="^main_menu$"))
    application.add_handler(CallbackQueryHandler(profile_callback, pattern="^profile$"))
    application.add_handler(CallbackQueryHandler(shop_main_callback, pattern="^shop_main$"))
    application.add_handler(CallbackQueryHandler(shop_coins_callback, pattern="^shop_coins$"))
    application.add_handler(CallbackQueryHandler(shop_buy_callback, pattern="^shop_buy_"))
    application.add_handler(CallbackQueryHandler(donate_menu_callback, pattern="^donate_menu$"))
    application.add_handler(CallbackQueryHandler(donate_callback, pattern="^donate_"))
    application.add_handler(CallbackQueryHandler(info_callback, pattern="^info$"))
    
    # === ПЛАТЕЖИ ===
    application.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment_callback))
    application.add_handler(CommandHandler("pre_checkout", pre_checkout_callback))
    
    # === ВХОД В ГРУППУ ===
    application.add_handler(
        MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, on_user_join)
    )
    
    # === СООБЩЕНИЯ В ГРУППЕ ===
    application.add_handler(
        MessageHandler(filters.TEXT & filters.ChatType.GROUPS, on_group_message)
    )
    
    # === ПЕРИОДИЧЕСКИЕ ЗАДАЧИ ===
    application.job_queue.run_repeating(check_expired_mutes, interval=60, first=10)
    
    # === ОБРАБОТКА ОШИБОК ===
    application.add_error_handler(error_handler)
    
    # === УСТАНОВКА КОМАНД В МЕНЮ ===
    commands = [
        BotCommand("start", "🏠 Главное меню"),
        BotCommand("staff", "👑 Список персонала"),
        BotCommand("whoami", "📊 Моя статистика"),
        BotCommand("rules", "📋 Правила группы"),
    ]
    
    async def set_bot_commands():
        await application.bot.set_my_commands(commands)
    
    application.job_queue.run_once(lambda _: set_bot_commands(), 0)
    
    print(f"✅ {BOT_NAME} готов к работе!")
    
    # Запускаем бота
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
