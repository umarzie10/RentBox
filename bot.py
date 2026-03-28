import asyncio
import contextlib
import json
import logging
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from uuid import uuid4

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatMemberStatus, ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InputMediaPhoto,
    InputMediaVideo,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)
from aiohttp import BasicAuth, ClientSession
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "bot.db"
CARD_NUMBER = "8600 1234 5678 9012"
SITE_URL = "https://ustazone.vercel.app/"
CHANNEL_URL = "https://t.me/rentbox_uz"
CHANNEL_ID = "@rentbox_uz"
ADMIN_PASSWORD = "umar.1020"
ADMIN_PAGE_SIZE = 8
ALLOWED_ADMIN_IDS = {8050903637, 6265790648}

BTN_MENU = "🏠 Menu"
BTN_CREATE_AD = "📣 E'lon berish"
BTN_ORDER = "🛒 Buyurtma berish"
BTN_MY_ADS = "👤 E'lonlarim"
BTN_MY_ORDERS = "📋 Buyurtmalarim"
BTN_SUBSCRIPTION = "💎 Obuna"
BTN_MASTER = "🔧 Usta topish"
BTN_ABOUT = "ℹ️ Bot haqida"
BTN_ADMIN_PANEL = "⚙️ Admin panel"
BTN_ADMIN_DASHBOARD = "📊 Dashboard"
BTN_ADMIN_USERS = "👥 Userlar"
BTN_ADMIN_PRODUCTS = "🔧 Mahsulotlar"
BTN_ADMIN_ORDERS = "📦 Buyurtmalar"
BTN_ADMIN_PAYMENTS = "💳 To'lovlar"
BTN_ADMIN_ANALYTICS = "📈 Analytics"
BTN_ADMIN_SETTINGS = "⚙️ Sozlamalar"
BTN_CANCEL = "❌ Bekor qilish"
BTN_SKIP_MEDIA = "⏭ O'tkazib yuborish"
BTN_FINISH_MEDIA = "✅ Yakunlash"

SUBSCRIPTION_CATALOG = {
    "basic": {
        "name": "Basic",
        "badge": "FREE",
        "monthly_price": 0,
        "yearly_price": 0,
        "monthly_ad_limit": 3,
        "yearly_ad_limit": 3,
        "features": [
            "3 ta e'lon",
            "Standart chat",
            "24 soat ichida tasdiqlash",
        ],
    },
    "pro": {
        "name": "Pro",
        "badge": "PRO",
        "monthly_price": 99000,
        "yearly_price": 999000,
        "monthly_ad_limit": 10,
        "yearly_ad_limit": 20,
        "features": [
            "Instant e'lon tasdiqlash",
            "Featured e'lonlar",
            "Cheksiz chat",
            "Advanced analytics",
            "Priority support",
        ],
    },
    "vip": {
        "name": "VIP",
        "badge": "VIP",
        "monthly_price": 199000,
        "yearly_price": 1999000,
        "monthly_ad_limit": -1,
        "yearly_ad_limit": -1,
        "features": [
            "Cheksiz e'lonlar",
            "VIP tag va highlight e'lonlar",
            "Exclusive promotions",
            "Referral multipliers",
            "Personal account manager",
        ],
    },
}

SUBSCRIPTION_CYCLE_META = {
    "monthly": {"label": "Oylik", "days": 30},
    "yearly": {"label": "Yillik", "days": 365},
}

PAYMENT_PROVIDER_LABELS = {
    "payme": "Payme",
    "click": "Click",
}

DEFAULT_PLAN_DISCOUNTS = {
    ("pro", "monthly"): 15,
    ("pro", "yearly"): 25,
    ("vip", "monthly"): 20,
    ("vip", "yearly"): 30,
}

REFERRAL_DISCOUNT_RULES = {
    "pro": [(3, 15), (1, 5)],
    "vip": [(3, 20), (1, 10)],
}

DISCOUNT_PERCENT_CAP = {
    "pro": 45,
    "vip": 55,
}

SUBSCRIPTION_PRICES = {
    "basic": ("Basic", SUBSCRIPTION_CATALOG["basic"]["monthly_price"]),
    "pro": ("Pro", SUBSCRIPTION_CATALOG["pro"]["monthly_price"]),
    "vip": ("VIP", SUBSCRIPTION_CATALOG["vip"]["monthly_price"]),
}

STICKER_ENV_KEYS = {
    "registration_success": "STICKER_REGISTRATION_SUCCESS",
    "ad_created": "STICKER_AD_CREATED",
    "order_yes": "STICKER_ORDER_YES",
    "order_no": "STICKER_ORDER_NO",
    "payment": "STICKER_PAYMENT",
    "subscription": "STICKER_SUBSCRIPTION",
    "master": "STICKER_MASTER",
    "about": "STICKER_ABOUT",
    "admin": "STICKER_ADMIN",
    "list": "STICKER_LIST",
}

STICKER_FALLBACKS = {
    "registration_success": "🎉",
    "ad_created": "📣",
    "order_yes": "📦",
    "order_no": "❌",
    "payment": "💳",
    "subscription": "💎",
    "master": "🔧",
    "about": "ℹ️",
    "admin": "⚙️",
    "list": "📋",
}


class RegistrationState(StatesGroup):
    waiting_for_phone = State()
    waiting_for_name = State()


class AdState(StatesGroup):
    waiting_for_name = State()
    waiting_for_info = State()
    waiting_for_price = State()
    waiting_for_condition = State()
    waiting_for_owner = State()
    waiting_for_media = State()


class OrderSearchState(StatesGroup):
    waiting_for_query = State()
    browsing_results = State()


class OrderPaymentState(StatesGroup):
    waiting_for_receipt = State()


class SubscriptionState(StatesGroup):
    waiting_for_checkout = State()
    waiting_for_receipt = State()
    waiting_for_promo = State()


class AdminAccessState(StatesGroup):
    waiting_for_password = State()


class AdminSettingsState(StatesGroup):
    waiting_for_value = State()


class AdminSearchState(StatesGroup):
    waiting_for_query = State()


class AdminSubscriptionState(StatesGroup):
    waiting_for_manual_selection = State()


class AdminDiscountState(StatesGroup):
    waiting_for_promo_create = State()
    waiting_for_seasonal_create = State()


@dataclass
class Database:
    path: Path

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def init(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    telegram_id INTEGER PRIMARY KEY,
                    full_name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    username TEXT,
                    is_admin INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS ads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_telegram_id INTEGER NOT NULL,
                    product_name TEXT NOT NULL,
                    product_info TEXT NOT NULL,
                    product_rent TEXT NOT NULL,
                    product_price TEXT NOT NULL,
                    product_condition TEXT NOT NULL,
                    owner_info TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(owner_telegram_id) REFERENCES users(telegram_id)
                );

                CREATE TABLE IF NOT EXISTS favorites (
                    user_telegram_id INTEGER NOT NULL,
                    ad_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(user_telegram_id, ad_id),
                    FOREIGN KEY(user_telegram_id) REFERENCES users(telegram_id),
                    FOREIGN KEY(ad_id) REFERENCES ads(id)
                );

                CREATE TABLE IF NOT EXISTS promo_codes (
                    code TEXT PRIMARY KEY,
                    plan_key TEXT,
                    billing_cycle TEXT,
                    percent_off INTEGER NOT NULL,
                    expires_at TEXT,
                    max_uses INTEGER NOT NULL DEFAULT 1,
                    used_count INTEGER NOT NULL DEFAULT 0,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    description TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS seasonal_discounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    plan_key TEXT,
                    billing_cycle TEXT,
                    percent_off INTEGER NOT NULL,
                    starts_at TEXT,
                    expires_at TEXT,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS referrals (
                    referrer_telegram_id INTEGER NOT NULL,
                    referred_telegram_id INTEGER NOT NULL UNIQUE,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(referrer_telegram_id, referred_telegram_id),
                    FOREIGN KEY(referrer_telegram_id) REFERENCES users(telegram_id),
                    FOREIGN KEY(referred_telegram_id) REFERENCES users(telegram_id)
                );

                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_telegram_id INTEGER NOT NULL,
                    ad_id INTEGER NOT NULL,
                    receipt_file_id TEXT,
                    receipt_note TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(user_telegram_id) REFERENCES users(telegram_id),
                    FOREIGN KEY(ad_id) REFERENCES ads(id)
                );

                CREATE TABLE IF NOT EXISTS subscriptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_telegram_id INTEGER NOT NULL,
                    tariff_key TEXT NOT NULL,
                    tariff_name TEXT NOT NULL,
                    price INTEGER NOT NULL,
                    billing_cycle TEXT NOT NULL DEFAULT 'monthly',
                    provider TEXT,
                    auto_renew INTEGER NOT NULL DEFAULT 0,
                    reference TEXT,
                    receipt_file_id TEXT,
                    receipt_note TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    started_at TEXT,
                    expires_at TEXT,
                    activated_at TEXT,
                    reminder_sent_at TEXT,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    failure_reason TEXT,
                    is_current INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(user_telegram_id) REFERENCES users(telegram_id)
                );

                CREATE TABLE IF NOT EXISTS payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_telegram_id INTEGER NOT NULL,
                    order_id INTEGER,
                    subscription_id INTEGER,
                    amount INTEGER NOT NULL DEFAULT 0,
                    payment_type TEXT NOT NULL,
                    provider TEXT,
                    reference TEXT,
                    provider_payment_id TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    verified_at TEXT,
                    next_check_at TEXT,
                    check_attempts INTEGER NOT NULL DEFAULT 0,
                    failure_reason TEXT,
                    metadata TEXT,
                    receipt_file_id TEXT,
                    receipt_note TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(user_telegram_id) REFERENCES users(telegram_id)
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_id_sequence (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    telegram_id INTEGER NOT NULL UNIQUE
                );
                """
            )
            self._ensure_column(conn, "users", "public_id", "INTEGER")
            self._ensure_column(conn, "users", "tariff", "TEXT NOT NULL DEFAULT 'FREE'")
            self._ensure_column(conn, "users", "role", "TEXT NOT NULL DEFAULT 'USER'")
            self._ensure_column(conn, "users", "is_banned", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "users", "last_seen_at", "TEXT")
            self._ensure_column(conn, "users", "subscription_key", "TEXT NOT NULL DEFAULT 'basic'")
            self._ensure_column(conn, "users", "subscription_status", "TEXT NOT NULL DEFAULT 'inactive'")
            self._ensure_column(conn, "users", "subscription_cycle", "TEXT")
            self._ensure_column(conn, "users", "subscription_started_at", "TEXT")
            self._ensure_column(conn, "users", "subscription_expires_at", "TEXT")
            self._ensure_column(conn, "users", "subscription_auto_renew", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "users", "referral_code", "TEXT")
            self._ensure_column(conn, "users", "referred_by", "INTEGER")
            self._ensure_column(conn, "ads", "status", "TEXT NOT NULL DEFAULT 'ACTIVE'")
            self._ensure_column(conn, "ads", "is_featured", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "ads", "rent_count", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "ads", "deleted_at", "TEXT")
            self._ensure_column(conn, "ads", "currency", "TEXT NOT NULL DEFAULT 'UZS'")
            self._ensure_column(conn, "ads", "media_links", "TEXT")
            self._ensure_column(conn, "ads", "updated_at", "TEXT")
            self._ensure_column(conn, "orders", "owner_telegram_id", "INTEGER")
            self._ensure_column(conn, "orders", "days_count", "INTEGER NOT NULL DEFAULT 1")
            self._ensure_column(conn, "orders", "amount", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "orders", "updated_at", "TEXT")
            self._ensure_column(conn, "subscriptions", "billing_cycle", "TEXT NOT NULL DEFAULT 'monthly'")
            self._ensure_column(conn, "subscriptions", "provider", "TEXT")
            self._ensure_column(conn, "subscriptions", "auto_renew", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "subscriptions", "reference", "TEXT")
            self._ensure_column(conn, "subscriptions", "started_at", "TEXT")
            self._ensure_column(conn, "subscriptions", "expires_at", "TEXT")
            self._ensure_column(conn, "subscriptions", "activated_at", "TEXT")
            self._ensure_column(conn, "subscriptions", "reminder_sent_at", "TEXT")
            self._ensure_column(conn, "subscriptions", "updated_at", "TEXT")
            self._ensure_column(conn, "subscriptions", "failure_reason", "TEXT")
            self._ensure_column(conn, "subscriptions", "is_current", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "payments", "provider", "TEXT")
            self._ensure_column(conn, "payments", "reference", "TEXT")
            self._ensure_column(conn, "payments", "provider_payment_id", "TEXT")
            self._ensure_column(conn, "payments", "verified_at", "TEXT")
            self._ensure_column(conn, "payments", "next_check_at", "TEXT")
            self._ensure_column(conn, "payments", "check_attempts", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "payments", "failure_reason", "TEXT")
            self._ensure_column(conn, "payments", "metadata", "TEXT")
            self._seed_settings(conn)
            self._backfill_public_ids(conn)
            self._backfill_subscription_defaults(conn)
            self._backfill_ads_defaults(conn)
            self._backfill_referral_codes(conn)
            self._ensure_unique_index(conn, "idx_users_public_id_unique", "users", "public_id")
            self._ensure_unique_index(conn, "idx_payments_reference_unique", "payments", "reference")
            self._ensure_unique_index(conn, "idx_subscriptions_reference_unique", "subscriptions", "reference")
            self._ensure_unique_index(conn, "idx_users_referral_code_unique", "users", "referral_code")

    def _ensure_column(self, conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
        existing = {
            row["name"]
            for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def _ensure_unique_index(self, conn: sqlite3.Connection, index_name: str, table: str, column: str) -> None:
        conn.execute(
            f"CREATE UNIQUE INDEX IF NOT EXISTS {index_name} ON {table}({column}) "
            f"WHERE {column} IS NOT NULL"
        )

    def _backfill_subscription_defaults(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            UPDATE users
            SET
                subscription_key = CASE
                    WHEN UPPER(COALESCE(tariff, 'FREE')) = 'VIP' THEN 'vip'
                    WHEN UPPER(COALESCE(tariff, 'FREE')) = 'PRO' THEN 'pro'
                    ELSE COALESCE(subscription_key, 'basic')
                END,
                subscription_status = CASE
                    WHEN UPPER(COALESCE(tariff, 'FREE')) IN ('PRO', 'VIP') AND COALESCE(subscription_status, '') IN ('', 'inactive') THEN 'active'
                    ELSE COALESCE(subscription_status, 'inactive')
                END,
                tariff = CASE
                    WHEN UPPER(COALESCE(tariff, 'FREE')) = 'VIP' THEN 'VIP'
                    WHEN UPPER(COALESCE(tariff, 'FREE')) = 'PRO' THEN 'PRO'
                    ELSE 'FREE'
                END
            """
        )
        conn.execute(
            """
            UPDATE subscriptions
            SET
                billing_cycle = COALESCE(billing_cycle, 'monthly'),
                updated_at = COALESCE(updated_at, created_at),
                auto_renew = COALESCE(auto_renew, 0),
                is_current = COALESCE(is_current, 0)
            """
        )
        conn.execute(
            """
            UPDATE payments
            SET
                check_attempts = COALESCE(check_attempts, 0),
                next_check_at = COALESCE(next_check_at, created_at)
            """
        )

    def _backfill_ads_defaults(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            UPDATE ads
            SET
                status = CASE
                    WHEN UPPER(COALESCE(status, 'ACTIVE')) IN ('INACTIVE', 'DELETED') THEN UPPER(status)
                    ELSE 'ACTIVE'
                END,
                currency = COALESCE(NULLIF(currency, ''), 'UZS'),
                updated_at = COALESCE(updated_at, created_at)
            """
        )

    def _backfill_referral_codes(self, conn: sqlite3.Connection) -> None:
        rows = conn.execute(
            "SELECT telegram_id, public_id FROM users WHERE referral_code IS NULL OR referral_code = ''"
        ).fetchall()
        for row in rows:
            public_id = row["public_id"] or self._allocate_public_id(conn, int(row["telegram_id"]))
            conn.execute(
                "UPDATE users SET referral_code = ? WHERE telegram_id = ?",
                (f"RBX{public_id}", int(row["telegram_id"])),
            )

    def _seed_settings(self, conn: sqlite3.Connection) -> None:
        defaults = {
            "commission_percent": "10",
            "pro_price": "99000",
            "free_limit": "3",
        }
        for key, value in defaults.items():
            conn.execute(
                """
                INSERT INTO settings (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO NOTHING
                """,
                (key, value),
            )

    def _allocate_public_id(self, conn: sqlite3.Connection, telegram_id: int) -> int:
        existing = conn.execute(
            "SELECT seq FROM user_id_sequence WHERE telegram_id = ?",
            (telegram_id,),
        ).fetchone()
        if existing:
            return int(existing["seq"])
        cursor = conn.execute(
            "INSERT INTO user_id_sequence (telegram_id) VALUES (?)",
            (telegram_id,),
        )
        return int(cursor.lastrowid)

    def _backfill_public_ids(self, conn: sqlite3.Connection) -> None:
        users = conn.execute(
            "SELECT telegram_id FROM users WHERE public_id IS NULL ORDER BY created_at ASC, telegram_id ASC"
        ).fetchall()
        for row in users:
            public_id = self._allocate_public_id(conn, int(row["telegram_id"]))
            conn.execute(
                "UPDATE users SET public_id = ? WHERE telegram_id = ?",
                (public_id, int(row["telegram_id"])),
            )

    def upsert_user(
        self,
        telegram_id: int,
        full_name: str,
        phone: str,
        username: Optional[str],
        is_admin: bool,
    ) -> None:
        with self.connect() as conn:
            public_id = self._allocate_public_id(conn, telegram_id)
            referral_code = f"RBX{public_id}"
            conn.execute(
                """
                INSERT INTO users (telegram_id, public_id, full_name, phone, username, is_admin, referral_code)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(telegram_id) DO UPDATE SET
                    public_id = COALESCE(users.public_id, excluded.public_id),
                    full_name = excluded.full_name,
                    phone = excluded.phone,
                    username = excluded.username,
                    referral_code = COALESCE(users.referral_code, excluded.referral_code),
                    is_admin = CASE
                        WHEN users.is_admin = 1 THEN 1
                        ELSE excluded.is_admin
                    END,
                    last_seen_at = CURRENT_TIMESTAMP
                """,
                (telegram_id, public_id, full_name, phone, username, int(is_admin), referral_code),
            )

    def get_user(self, telegram_id: int) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            user = conn.execute(
                "SELECT * FROM users WHERE telegram_id = ?",
                (telegram_id,),
            ).fetchone()
            if user and telegram_id in admin_ids_from_env() and not user["is_admin"]:
                conn.execute(
                    "UPDATE users SET is_admin = 1, role = 'ADMIN' WHERE telegram_id = ?",
                    (telegram_id,),
                )
                user = conn.execute(
                    "SELECT * FROM users WHERE telegram_id = ?",
                    (telegram_id,),
                ).fetchone()
            elif user and telegram_id not in admin_ids_from_env() and user["is_admin"]:
                conn.execute(
                    """
                    UPDATE users
                    SET is_admin = 0, role = CASE WHEN role = 'ADMIN' THEN 'USER' ELSE role END
                    WHERE telegram_id = ?
                    """,
                    (telegram_id,),
                )
                user = conn.execute(
                    "SELECT * FROM users WHERE telegram_id = ?",
                    (telegram_id,),
                ).fetchone()
            return user

    def set_admin(self, telegram_id: int, is_admin: bool = True) -> None:
        if is_admin and telegram_id not in admin_ids_from_env():
            return
        with self.connect() as conn:
            conn.execute(
                "UPDATE users SET is_admin = ?, role = ? WHERE telegram_id = ?",
                (int(is_admin), "ADMIN" if is_admin else "USER", telegram_id),
            )

    def get_public_id(self, telegram_id: int) -> Optional[int]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT public_id FROM users WHERE telegram_id = ?",
                (telegram_id,),
            ).fetchone()
            if not row or row["public_id"] is None:
                return None
            return int(row["public_id"])

    def touch_user(self, telegram_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE users SET last_seen_at = CURRENT_TIMESTAMP WHERE telegram_id = ?",
                (telegram_id,),
            )

    def create_ad(
        self,
        owner_telegram_id: int,
        product_name: str,
        product_info: str,
        product_rent: str,
        product_price: str,
        product_condition: str,
        owner_info: str,
        currency: str = "UZS",
        media_links: Optional[str] = None,
    ) -> int:
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO ads (
                    owner_telegram_id, product_name, product_info, product_rent,
                    product_price, product_condition, owner_info, currency, media_links, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    owner_telegram_id,
                    product_name,
                    product_info,
                    product_rent,
                    product_price,
                    product_condition,
                    owner_info,
                    currency,
                    media_links,
                ),
            )
            return int(cursor.lastrowid)

    def search_ads(self, query: str, page: int = 0, limit: int = 5) -> list[sqlite3.Row]:
        offset = max(page, 0) * limit
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    ads.*,
                    users.full_name,
                    users.username,
                    users.phone
                FROM ads
                JOIN users ON users.telegram_id = ads.owner_telegram_id
                WHERE ads.deleted_at IS NULL
                  AND (
                    lower(ads.product_name) LIKE ?
                    OR lower(ads.product_info) LIKE ?
                    OR CAST(ads.id AS TEXT) LIKE ?
                  )
                ORDER BY ads.is_featured DESC, ads.created_at DESC
                LIMIT ?
                OFFSET ?
                """,
                (f"%{query.lower()}%", f"%{query.lower()}%", f"%{query}%", limit, offset),
            ).fetchall()

    def count_search_ads(self, query: str) -> int:
        with self.connect() as conn:
            return int(
                conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM ads
                    WHERE deleted_at IS NULL
                      AND (
                        lower(product_name) LIKE ?
                        OR lower(product_info) LIKE ?
                        OR CAST(id AS TEXT) LIKE ?
                      )
                    """,
                    (f"%{query.lower()}%", f"%{query.lower()}%", f"%{query}%"),
                ).fetchone()[0]
            )

    def get_ad(self, ad_id: int) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    ads.*,
                    users.full_name,
                    users.phone,
                    users.username,
                    EXISTS(
                        SELECT 1 FROM favorites
                        WHERE favorites.ad_id = ads.id AND favorites.user_telegram_id = users.telegram_id
                    ) AS owner_has_favorite
                FROM ads
                JOIN users ON users.telegram_id = ads.owner_telegram_id
                WHERE ads.id = ?
                """,
                (ad_id,),
            ).fetchone()

    def get_product_details(self, ad_id: int, viewer_id: Optional[int] = None) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    ads.*,
                    users.full_name,
                    users.phone,
                    users.username,
                    CASE
                        WHEN ? IS NULL THEN 0
                        ELSE EXISTS(
                            SELECT 1 FROM favorites
                            WHERE favorites.ad_id = ads.id AND favorites.user_telegram_id = ?
                        )
                    END AS is_favorite
                FROM ads
                JOIN users ON users.telegram_id = ads.owner_telegram_id
                WHERE ads.id = ?
                """,
                (viewer_id, viewer_id, ad_id),
            ).fetchone()

    def get_ads_by_owner(self, telegram_id: int) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT * FROM ads
                WHERE owner_telegram_id = ?
                ORDER BY created_at DESC
                """,
                (telegram_id,),
            ).fetchall()

    def toggle_favorite(self, user_telegram_id: int, ad_id: int) -> bool:
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT 1 FROM favorites WHERE user_telegram_id = ? AND ad_id = ?",
                (user_telegram_id, ad_id),
            ).fetchone()
            if existing:
                conn.execute(
                    "DELETE FROM favorites WHERE user_telegram_id = ? AND ad_id = ?",
                    (user_telegram_id, ad_id),
                )
                return False
            conn.execute(
                "INSERT INTO favorites (user_telegram_id, ad_id) VALUES (?, ?)",
                (user_telegram_id, ad_id),
            )
            return True

    def get_favorite_count(self, ad_id: int) -> int:
        with self.connect() as conn:
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM favorites WHERE ad_id = ?",
                    (ad_id,),
                ).fetchone()[0]
            )

    def create_order(
        self,
        user_telegram_id: int,
        ad_id: int,
        receipt_file_id: Optional[str],
        receipt_note: Optional[str],
        owner_telegram_id: Optional[int] = None,
        amount: int = 0,
    ) -> int:
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO orders (
                    user_telegram_id, ad_id, receipt_file_id, receipt_note,
                    owner_telegram_id, amount, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (user_telegram_id, ad_id, receipt_file_id, receipt_note, owner_telegram_id, amount),
            )
            return int(cursor.lastrowid)

    def get_orders_by_user(self, telegram_id: int) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT orders.*, ads.product_name
                FROM orders
                JOIN ads ON ads.id = orders.ad_id
                WHERE orders.user_telegram_id = ?
                ORDER BY orders.created_at DESC
                """,
                (telegram_id,),
            ).fetchall()

    def user_analytics_summary(self, telegram_id: int) -> sqlite3.Row:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM ads WHERE owner_telegram_id = ? AND deleted_at IS NULL) AS ad_count,
                    (SELECT COUNT(*) FROM ads WHERE owner_telegram_id = ? AND status = 'ACTIVE' AND deleted_at IS NULL) AS active_ad_count,
                    (SELECT COUNT(*) FROM orders WHERE user_telegram_id = ?) AS order_count,
                    (SELECT COUNT(*) FROM favorites WHERE user_telegram_id = ?) AS favorite_count
                """,
                (telegram_id, telegram_id, telegram_id, telegram_id),
            ).fetchone()

    def create_subscription(
        self,
        user_telegram_id: int,
        tariff_key: str,
        tariff_name: str,
        price: int,
        receipt_file_id: Optional[str],
        receipt_note: Optional[str],
        billing_cycle: str = "monthly",
        provider: Optional[str] = None,
        auto_renew: bool = False,
        reference: Optional[str] = None,
    ) -> int:
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO subscriptions (
                    user_telegram_id, tariff_key, tariff_name, price,
                    billing_cycle, provider, auto_renew, reference,
                    receipt_file_id, receipt_note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_telegram_id,
                    tariff_key,
                    tariff_name,
                    price,
                    billing_cycle,
                    provider,
                    int(auto_renew),
                    reference,
                    receipt_file_id,
                    receipt_note,
                ),
            )
            return int(cursor.lastrowid)

    def list_users(self) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT public_id, telegram_id, full_name, phone, username, is_admin, created_at
                FROM users
                ORDER BY created_at DESC
                LIMIT 30
                """
            ).fetchall()

    def list_orders(self) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    orders.id,
                    orders.status,
                    orders.created_at,
                    users.full_name,
                    users.phone,
                    ads.product_name
                FROM orders
                JOIN users ON users.telegram_id = orders.user_telegram_id
                JOIN ads ON ads.id = orders.ad_id
                ORDER BY orders.created_at DESC
                LIMIT 30
                """
            ).fetchall()

    def create_payment(
        self,
        user_telegram_id: int,
        amount: int,
        payment_type: str,
        receipt_file_id: Optional[str],
        receipt_note: Optional[str],
        order_id: Optional[int] = None,
        subscription_id: Optional[int] = None,
        provider: Optional[str] = None,
        reference: Optional[str] = None,
        provider_payment_id: Optional[str] = None,
        metadata: Optional[dict[str, str] | dict[str, int] | dict[str, object]] = None,
    ) -> int:
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO payments (
                    user_telegram_id, order_id, subscription_id, amount,
                    payment_type, provider, reference, provider_payment_id,
                    metadata, next_check_at, receipt_file_id, receipt_note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?, ?)
                """,
                (
                    user_telegram_id,
                    order_id,
                    subscription_id,
                    amount,
                    payment_type,
                    provider,
                    reference,
                    provider_payment_id,
                    json.dumps(metadata, ensure_ascii=False) if metadata else None,
                    receipt_file_id,
                    receipt_note,
                ),
            )
            return int(cursor.lastrowid)

    def get_subscription(self, subscription_id: int) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT subscriptions.*, users.full_name, users.public_id
                FROM subscriptions
                JOIN users ON users.telegram_id = subscriptions.user_telegram_id
                WHERE subscriptions.id = ?
                """,
                (subscription_id,),
            ).fetchone()

    def get_payment(self, payment_id: int) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM payments WHERE id = ?",
                (payment_id,),
            ).fetchone()

    def pending_subscription_payments(self, limit: int = 20) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT *
                FROM payments
                WHERE payment_type = 'SUBSCRIPTION'
                  AND status = 'pending'
                  AND provider IS NOT NULL
                  AND (next_check_at IS NULL OR datetime(next_check_at) <= datetime('now'))
                ORDER BY created_at ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

    def get_payment_by_reference(self, reference: str) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM payments WHERE reference = ?",
                (reference,),
            ).fetchone()

    def has_prior_paid_subscription(self, user_telegram_id: int, exclude_subscription_id: int) -> bool:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*)
                FROM subscriptions
                WHERE user_telegram_id = ?
                  AND id != ?
                  AND tariff_key IN ('pro', 'vip', 'premium')
                  AND status IN ('active', 'expired')
                """,
                (user_telegram_id, exclude_subscription_id),
            ).fetchone()
            return bool(row and int(row[0]) > 0)

    def get_user_subscription_summary(self, telegram_id: int) -> sqlite3.Row:
        with self.connect() as conn:
            return conn.execute(
                """
                WITH latest AS (
                    SELECT *
                    FROM subscriptions
                    WHERE user_telegram_id = ?
                    ORDER BY created_at DESC
                    LIMIT 1
                )
                SELECT
                    users.telegram_id,
                    users.public_id,
                    users.full_name,
                    users.tariff,
                    users.subscription_key,
                    users.subscription_status,
                    users.subscription_cycle,
                    users.subscription_started_at,
                    users.subscription_expires_at,
                    users.subscription_auto_renew,
                    latest.id AS latest_subscription_id,
                    latest.status AS latest_subscription_status,
                    latest.provider AS latest_provider,
                    latest.price AS latest_price,
                    latest.reference AS latest_reference
                FROM users
                LEFT JOIN latest ON 1 = 1
                WHERE users.telegram_id = ?
                """,
                (telegram_id, telegram_id),
            ).fetchone()

    def list_user_subscriptions(self, telegram_id: int, limit: int = 10) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT *
                FROM subscriptions
                WHERE user_telegram_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (telegram_id, limit),
            ).fetchall()

    def update_subscription_auto_renew(self, telegram_id: int, enabled: bool) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE users
                SET subscription_auto_renew = ?
                WHERE telegram_id = ?
                """,
                (int(enabled), telegram_id),
            )
            conn.execute(
                """
                UPDATE subscriptions
                SET auto_renew = ?, updated_at = CURRENT_TIMESTAMP
                WHERE user_telegram_id = ? AND is_current = 1
                """,
                (int(enabled), telegram_id),
            )

    def activate_subscription(self, subscription_id: int, source: str = "system") -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            subscription = conn.execute(
                "SELECT * FROM subscriptions WHERE id = ?",
                (subscription_id,),
            ).fetchone()
            if not subscription:
                return None
            plan_key = (subscription["tariff_key"] or "basic").lower()
            if plan_key == "premium":
                plan_key = "vip"
            now_text = current_timestamp()
            cycle_meta = SUBSCRIPTION_CYCLE_META.get(subscription["billing_cycle"], SUBSCRIPTION_CYCLE_META["monthly"])
            expires_at = add_days(now_text, cycle_meta["days"])
            tariff = tariff_from_plan(plan_key)
            conn.execute(
                "UPDATE subscriptions SET is_current = 0 WHERE user_telegram_id = ?",
                (subscription["user_telegram_id"],),
            )
            conn.execute(
                """
                UPDATE subscriptions
                SET
                    status = 'active',
                    started_at = COALESCE(started_at, ?),
                    expires_at = ?,
                    activated_at = COALESCE(activated_at, ?),
                    updated_at = CURRENT_TIMESTAMP,
                    is_current = 1,
                    failure_reason = NULL
                WHERE id = ?
                """,
                (now_text, expires_at, now_text, subscription_id),
            )
            conn.execute(
                """
                UPDATE users
                SET
                    tariff = ?,
                    subscription_key = ?,
                    subscription_status = 'active',
                    subscription_cycle = ?,
                    subscription_started_at = ?,
                    subscription_expires_at = ?,
                    subscription_auto_renew = ?
                WHERE telegram_id = ?
                """,
                (
                    tariff,
                    plan_key,
                    subscription["billing_cycle"],
                    now_text,
                    expires_at,
                    int(subscription["auto_renew"]),
                    subscription["user_telegram_id"],
                ),
            )
            return conn.execute(
                """
                SELECT subscriptions.*, users.full_name, users.public_id
                FROM subscriptions
                JOIN users ON users.telegram_id = subscriptions.user_telegram_id
                WHERE subscriptions.id = ?
                """,
                (subscription_id,),
            ).fetchone()

    def reject_subscription(self, subscription_id: int, reason: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE subscriptions
                SET status = 'rejected', failure_reason = ?, updated_at = CURRENT_TIMESTAMP, is_current = 0
                WHERE id = ?
                """,
                (reason, subscription_id),
            )

    def activate_basic_subscription(self, telegram_id: int) -> None:
        with self.connect() as conn:
            now_text = current_timestamp()
            conn.execute(
                """
                UPDATE users
                SET
                    tariff = 'FREE',
                    subscription_key = 'basic',
                    subscription_status = 'active',
                    subscription_cycle = 'monthly',
                    subscription_started_at = ?,
                    subscription_expires_at = NULL,
                    subscription_auto_renew = 0
                WHERE telegram_id = ?
                """,
                (now_text, telegram_id),
            )
            conn.execute(
                """
                UPDATE subscriptions
                SET is_current = 0, updated_at = CURRENT_TIMESTAMP
                WHERE user_telegram_id = ?
                """,
                (telegram_id,),
            )

    def expire_due_subscriptions(self) -> list[sqlite3.Row]:
        with self.connect() as conn:
            expired = conn.execute(
                """
                SELECT * FROM subscriptions
                WHERE status = 'active'
                  AND expires_at IS NOT NULL
                  AND datetime(expires_at) <= datetime('now')
                """
            ).fetchall()
            for subscription in expired:
                conn.execute(
                    """
                    UPDATE subscriptions
                    SET status = 'expired', is_current = 0, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (subscription["id"],),
                )
                conn.execute(
                    """
                    UPDATE users
                    SET
                        tariff = 'FREE',
                        subscription_key = 'basic',
                        subscription_status = 'expired',
                        subscription_cycle = NULL,
                        subscription_expires_at = ?,
                        subscription_auto_renew = 0
                    WHERE telegram_id = ?
                    """,
                    (subscription["expires_at"], subscription["user_telegram_id"]),
                )
            return expired

    def subscriptions_for_expiry_alert(self, hours_before: int = 24) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT subscriptions.*, users.full_name, users.telegram_id
                FROM subscriptions
                JOIN users ON users.telegram_id = subscriptions.user_telegram_id
                WHERE subscriptions.status = 'active'
                  AND subscriptions.expires_at IS NOT NULL
                  AND subscriptions.reminder_sent_at IS NULL
                  AND datetime(subscriptions.expires_at) <= datetime('now', ?)
                  AND datetime(subscriptions.expires_at) > datetime('now')
                """,
                (f"+{hours_before} hours",),
            ).fetchall()

    def mark_subscription_reminder_sent(self, subscription_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE subscriptions
                SET reminder_sent_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (subscription_id,),
            )

    def admin_list_subscriptions(
        self,
        filter_key: str = "all",
        page: int = 0,
        limit: int = ADMIN_PAGE_SIZE,
    ) -> list[sqlite3.Row]:
        offset = max(page, 0) * limit
        conditions = []
        params: list[object] = []
        if filter_key in {"pending", "active", "expired", "rejected"}:
            conditions.append("subscriptions.status = ?")
            params.append(filter_key)
        elif filter_key in {"pro", "vip", "basic"}:
            conditions.append("subscriptions.tariff_key = ?")
            params.append(filter_key)
        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        with self.connect() as conn:
            return conn.execute(
                f"""
                SELECT
                    subscriptions.*,
                    users.full_name,
                    users.public_id
                FROM subscriptions
                JOIN users ON users.telegram_id = subscriptions.user_telegram_id
                {where_sql}
                ORDER BY subscriptions.created_at DESC
                LIMIT ?
                OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()

    def count_subscriptions(self, filter_key: str = "all") -> int:
        conditions = []
        params: list[object] = []
        if filter_key in {"pending", "active", "expired", "rejected"}:
            conditions.append("status = ?")
            params.append(filter_key)
        elif filter_key in {"pro", "vip", "basic"}:
            conditions.append("tariff_key = ?")
            params.append(filter_key)
        where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        with self.connect() as conn:
            return int(
                conn.execute(
                    f"SELECT COUNT(*) FROM subscriptions {where_sql}",
                    params,
                ).fetchone()[0]
            )

    def admin_get_subscription(self, subscription_id: int) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    subscriptions.*,
                    users.full_name,
                    users.public_id,
                    users.phone
                FROM subscriptions
                JOIN users ON users.telegram_id = subscriptions.user_telegram_id
                WHERE subscriptions.id = ?
                """,
                (subscription_id,),
            ).fetchone()

    def dashboard_stats(self) -> sqlite3.Row:
        with self.connect() as conn:
            return conn.execute(
                """
                WITH
                user_stats AS (
                    SELECT COUNT(*) AS total_users FROM users
                ),
                order_stats AS (
                    SELECT
                        COUNT(*) AS total_orders,
                        COUNT(CASE WHEN date(created_at) = date('now', 'localtime') THEN 1 END) AS today_orders,
                        COUNT(CASE WHEN status = 'pending' THEN 1 END) AS pending_orders
                    FROM orders
                ),
                payment_stats AS (
                    SELECT
                        COALESCE(SUM(CASE WHEN status = 'approved' THEN amount ELSE 0 END), 0) AS total_revenue,
                        COUNT(CASE WHEN status = 'pending' THEN 1 END) AS pending_payments
                    FROM payments
                )
                SELECT *
                FROM user_stats, order_stats, payment_stats
                """
            ).fetchone()

    def top_active_users(self, limit: int = 5) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    users.telegram_id,
                    users.full_name,
                    users.tariff,
                    users.role,
                    users.last_seen_at,
                    COUNT(orders.id) AS order_count
                FROM users
                LEFT JOIN orders ON orders.user_telegram_id = users.telegram_id
                GROUP BY users.telegram_id
                ORDER BY order_count DESC, users.last_seen_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

    def top_rented_products(self, limit: int = 5) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT id, product_name, rent_count, product_price, status
                FROM ads
                WHERE deleted_at IS NULL
                ORDER BY rent_count DESC, created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

    def admin_list_users(self, page: int = 0, limit: int = ADMIN_PAGE_SIZE) -> list[sqlite3.Row]:
        offset = max(page, 0) * limit
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    users.public_id,
                    users.telegram_id,
                    users.full_name,
                    users.phone,
                    users.username,
                    users.tariff,
                    users.role,
                    users.is_banned,
                    users.last_seen_at,
                    COUNT(orders.id) AS order_count
                FROM users
                LEFT JOIN orders ON orders.user_telegram_id = users.telegram_id
                GROUP BY users.telegram_id
                ORDER BY users.created_at DESC
                LIMIT ?
                OFFSET ?
                """,
                (limit, offset),
            ).fetchall()

    def count_users(self) -> int:
        with self.connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def admin_get_user_profile(self, telegram_id: int) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    users.*,
                    COUNT(DISTINCT orders.id) AS order_count,
                    COUNT(DISTINCT ads.id) AS product_count,
                    COALESCE(SUM(CASE WHEN payments.status = 'approved' THEN payments.amount ELSE 0 END), 0) AS paid_total
                FROM users
                LEFT JOIN orders ON orders.user_telegram_id = users.telegram_id
                LEFT JOIN ads ON ads.owner_telegram_id = users.telegram_id AND ads.deleted_at IS NULL
                LEFT JOIN payments ON payments.user_telegram_id = users.telegram_id
                WHERE users.telegram_id = ?
                GROUP BY users.telegram_id
                """,
                (telegram_id,),
            ).fetchone()

    def admin_update_user_ban(self, telegram_id: int, is_banned: bool) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE users SET is_banned = ? WHERE telegram_id = ?",
                (int(is_banned), telegram_id),
            )

    def admin_update_user_tariff(self, telegram_id: int, tariff: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE users SET tariff = ? WHERE telegram_id = ?",
                (tariff, telegram_id),
            )

    def admin_update_user_role(self, telegram_id: int, role: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE users SET role = ?, is_admin = ? WHERE telegram_id = ?",
                (role, int(role == "ADMIN"), telegram_id),
            )

    def search_admin_users(self, query: str, limit: int = 20) -> list[sqlite3.Row]:
        normalized_query = query.strip()
        query_sql = f"%{normalized_query.lower()}%"
        public_id_query = normalized_query.removeprefix("#")
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    users.public_id,
                    users.telegram_id,
                    users.full_name,
                    users.phone,
                    users.username,
                    users.tariff,
                    users.role,
                    users.is_banned,
                    users.last_seen_at,
                    COUNT(orders.id) AS order_count
                FROM users
                LEFT JOIN orders ON orders.user_telegram_id = users.telegram_id
                WHERE lower(users.full_name) LIKE ?
                   OR lower(COALESCE(users.username, '')) LIKE ?
                   OR CAST(users.public_id AS TEXT) LIKE ?
                   OR CAST(users.telegram_id AS TEXT) LIKE ?
                   OR users.phone LIKE ?
                GROUP BY users.telegram_id
                ORDER BY users.created_at DESC
                LIMIT ?
                """,
                (query_sql, query_sql, f"%{public_id_query}%", f"%{normalized_query}%", f"%{normalized_query}%", limit),
            ).fetchall()

    def admin_list_products(
        self,
        owner_query: str = "",
        status: str = "",
        page: int = 0,
        limit: int = ADMIN_PAGE_SIZE,
    ) -> list[sqlite3.Row]:
        offset = max(page, 0) * limit
        with self.connect() as conn:
            owner_query = f"%{owner_query.lower()}%"
            status_sql = status if status else "%"
            return conn.execute(
                """
                SELECT
                    ads.*,
                    users.full_name AS owner_name
                FROM ads
                JOIN users ON users.telegram_id = ads.owner_telegram_id
                WHERE lower(users.full_name) LIKE ?
                  AND ads.status LIKE ?
                ORDER BY ads.is_featured DESC, ads.created_at DESC
                LIMIT ?
                OFFSET ?
                """,
                (owner_query, status_sql, limit, offset),
            ).fetchall()

    def count_products(self, owner_query: str = "", status: str = "") -> int:
        with self.connect() as conn:
            owner_query = f"%{owner_query.lower()}%"
            status_sql = status if status else "%"
            return int(
                conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM ads
                    JOIN users ON users.telegram_id = ads.owner_telegram_id
                    WHERE lower(users.full_name) LIKE ?
                      AND ads.status LIKE ?
                    """,
                    (owner_query, status_sql),
                ).fetchone()[0]
            )

    def admin_get_product(self, ad_id: int) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT ads.*, users.full_name AS owner_name, users.phone AS owner_phone
                FROM ads
                JOIN users ON users.telegram_id = ads.owner_telegram_id
                WHERE ads.id = ?
                """,
                (ad_id,),
            ).fetchone()

    def search_admin_products(self, query: str, limit: int = 20) -> list[sqlite3.Row]:
        query_sql = f"%{query.lower()}%"
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    ads.*,
                    users.full_name AS owner_name
                FROM ads
                JOIN users ON users.telegram_id = ads.owner_telegram_id
                WHERE lower(ads.product_name) LIKE ?
                   OR lower(users.full_name) LIKE ?
                   OR CAST(ads.id AS TEXT) LIKE ?
                ORDER BY ads.is_featured DESC, ads.created_at DESC
                LIMIT ?
                """,
                (query_sql, query_sql, f"%{query}%", limit),
            ).fetchall()

    def admin_update_product_status(self, ad_id: int, status: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE ads SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (status, ad_id),
            )

    def admin_toggle_featured(self, ad_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE ads SET is_featured = CASE WHEN is_featured = 1 THEN 0 ELSE 1 END, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (ad_id,),
            )

    def admin_soft_delete_product(self, ad_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE ads SET status = 'DELETED', deleted_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                (ad_id,),
            )

    def admin_list_orders(self, status: str = "", page: int = 0, limit: int = ADMIN_PAGE_SIZE) -> list[sqlite3.Row]:
        offset = max(page, 0) * limit
        with self.connect() as conn:
            status_sql = status if status else "%"
            return conn.execute(
                """
                SELECT
                    orders.*,
                    buyer.full_name AS user_name,
                    owner.full_name AS owner_name,
                    ads.product_name
                FROM orders
                JOIN users AS buyer ON buyer.telegram_id = orders.user_telegram_id
                LEFT JOIN users AS owner ON owner.telegram_id = orders.owner_telegram_id
                JOIN ads ON ads.id = orders.ad_id
                WHERE orders.status LIKE ?
                ORDER BY orders.created_at DESC
                LIMIT ?
                OFFSET ?
                """,
                (status_sql, limit, offset),
            ).fetchall()

    def count_orders(self, status: str = "") -> int:
        with self.connect() as conn:
            status_sql = status if status else "%"
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM orders WHERE status LIKE ?",
                    (status_sql,),
                ).fetchone()[0]
            )

    def admin_get_order(self, order_id: int) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    orders.*,
                    buyer.full_name AS user_name,
                    buyer.phone AS user_phone,
                    owner.full_name AS owner_name,
                    owner.phone AS owner_phone,
                    ads.product_name
                FROM orders
                JOIN users AS buyer ON buyer.telegram_id = orders.user_telegram_id
                LEFT JOIN users AS owner ON owner.telegram_id = orders.owner_telegram_id
                JOIN ads ON ads.id = orders.ad_id
                WHERE orders.id = ?
                """,
                (order_id,),
            ).fetchone()

    def search_admin_orders(self, query: str, limit: int = 20) -> list[sqlite3.Row]:
        query_sql = f"%{query.lower()}%"
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    orders.*,
                    buyer.full_name AS user_name,
                    owner.full_name AS owner_name,
                    ads.product_name
                FROM orders
                JOIN users AS buyer ON buyer.telegram_id = orders.user_telegram_id
                LEFT JOIN users AS owner ON owner.telegram_id = orders.owner_telegram_id
                JOIN ads ON ads.id = orders.ad_id
                WHERE CAST(orders.id AS TEXT) LIKE ?
                   OR lower(buyer.full_name) LIKE ?
                   OR lower(COALESCE(owner.full_name, '')) LIKE ?
                   OR lower(ads.product_name) LIKE ?
                ORDER BY orders.created_at DESC
                LIMIT ?
                """,
                (f"%{query}%", query_sql, query_sql, query_sql, limit),
            ).fetchall()

    def admin_update_order_status(self, order_id: int, status: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE orders
                SET status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (status, order_id),
            )
            if status == "confirmed":
                conn.execute(
                    """
                    UPDATE ads
                    SET rent_count = rent_count + 1
                    WHERE id = (SELECT ad_id FROM orders WHERE id = ?)
                    """,
                    (order_id,),
                )

    def admin_list_payments(self, status: str = "", page: int = 0, limit: int = ADMIN_PAGE_SIZE) -> list[sqlite3.Row]:
        offset = max(page, 0) * limit
        with self.connect() as conn:
            status_sql = status if status else "%"
            return conn.execute(
                """
                SELECT
                    payments.*,
                    users.full_name
                FROM payments
                JOIN users ON users.telegram_id = payments.user_telegram_id
                WHERE payments.status LIKE ?
                ORDER BY payments.created_at DESC
                LIMIT ?
                OFFSET ?
                """,
                (status_sql, limit, offset),
            ).fetchall()

    def count_payments(self, status: str = "") -> int:
        with self.connect() as conn:
            status_sql = status if status else "%"
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM payments WHERE status LIKE ?",
                    (status_sql,),
                ).fetchone()[0]
            )

    def admin_get_payment(self, payment_id: int) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    payments.*,
                    users.full_name,
                    users.phone
                FROM payments
                JOIN users ON users.telegram_id = payments.user_telegram_id
                WHERE payments.id = ?
                """,
                (payment_id,),
            ).fetchone()

    def search_admin_payments(self, query: str, limit: int = 20) -> list[sqlite3.Row]:
        query_sql = f"%{query.lower()}%"
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    payments.*,
                    users.full_name
                FROM payments
                JOIN users ON users.telegram_id = payments.user_telegram_id
                WHERE CAST(payments.id AS TEXT) LIKE ?
                   OR lower(users.full_name) LIKE ?
                   OR CAST(payments.amount AS TEXT) LIKE ?
                ORDER BY payments.created_at DESC
                LIMIT ?
                """,
                (f"%{query}%", query_sql, f"%{query}%", limit),
            ).fetchall()

    def admin_update_payment_status(self, payment_id: int, status: str) -> Optional[sqlite3.Row]:
        payment: Optional[sqlite3.Row]
        with self.connect() as conn:
            payment = conn.execute(
                "SELECT * FROM payments WHERE id = ?",
                (payment_id,),
            ).fetchone()
            if not payment:
                return None
            conn.execute(
                """
                UPDATE payments
                SET
                    status = ?,
                    verified_at = CASE WHEN ? = 'approved' THEN CURRENT_TIMESTAMP ELSE verified_at END,
                    failure_reason = CASE WHEN ? = 'rejected' THEN COALESCE(failure_reason, 'Admin rejected') ELSE NULL END
                WHERE id = ?
                """,
                (status, status, status, payment_id),
            )
            if status == "approved" and payment["order_id"]:
                conn.execute(
                    "UPDATE orders SET status = 'confirmed', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (payment["order_id"],),
                )
            if status == "rejected" and payment["order_id"]:
                conn.execute(
                    "UPDATE orders SET status = 'cancelled', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (payment["order_id"],),
                )
        if payment and payment["payment_type"] == "SUBSCRIPTION" and payment["subscription_id"]:
            if status == "approved":
                self.activate_subscription(int(payment["subscription_id"]), source="admin")
            elif status == "rejected":
                self.reject_subscription(int(payment["subscription_id"]), "Admin rejected")
        return self.get_payment(payment_id)

    def analytics_summary(self) -> sqlite3.Row:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status = 'approved' AND date(created_at) = date('now', 'localtime') THEN amount ELSE 0 END), 0) AS daily_revenue,
                    COALESCE(SUM(CASE WHEN status = 'approved' AND date(created_at) >= date('now', '-6 day', 'localtime') THEN amount ELSE 0 END), 0) AS weekly_revenue,
                    COUNT(CASE WHEN date(created_at) >= date('now', '-6 day', 'localtime') THEN 1 END) AS weekly_payments
                FROM payments
                """
            ).fetchone()

    def get_settings(self) -> dict[str, str]:
        with self.connect() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
            return {row["key"]: row["value"] for row in rows}

    def update_setting(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def get_valid_promo_code(self, code: str, plan_key: str, cycle: str) -> Optional[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT *
                FROM promo_codes
                WHERE upper(code) = upper(?)
                  AND is_active = 1
                  AND used_count < max_uses
                  AND (plan_key IS NULL OR lower(plan_key) = lower(?))
                  AND (billing_cycle IS NULL OR lower(billing_cycle) = lower(?))
                  AND (expires_at IS NULL OR datetime(expires_at) > datetime('now'))
                """,
                (code.strip(), plan_key, cycle),
            ).fetchone()

    def list_promo_codes(self, active_only: bool = False, limit: int = 10) -> list[sqlite3.Row]:
        with self.connect() as conn:
            active_sql = 1 if active_only else 0
            return conn.execute(
                """
                SELECT *
                FROM promo_codes
                WHERE (? = 0 OR is_active = 1)
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (active_sql, limit),
            ).fetchall()

    def create_promo_code(
        self,
        code: str,
        plan_key: str,
        cycle: str,
        percent_off: int,
        expires_at: Optional[str],
        max_uses: int,
        description: str,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO promo_codes (code, plan_key, billing_cycle, percent_off, expires_at, max_uses, description)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(code) DO UPDATE SET
                    plan_key = excluded.plan_key,
                    billing_cycle = excluded.billing_cycle,
                    percent_off = excluded.percent_off,
                    expires_at = excluded.expires_at,
                    max_uses = excluded.max_uses,
                    description = excluded.description,
                    is_active = 1
                """,
                (code.upper(), plan_key or None, cycle or None, percent_off, expires_at, max_uses, description),
            )

    def toggle_promo_code(self, code: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE promo_codes SET is_active = CASE WHEN is_active = 1 THEN 0 ELSE 1 END WHERE upper(code) = upper(?)",
                (code,),
            )

    def mark_promo_code_used(self, code: Optional[str]) -> None:
        if not code:
            return
        with self.connect() as conn:
            conn.execute(
                "UPDATE promo_codes SET used_count = used_count + 1 WHERE upper(code) = upper(?)",
                (code,),
            )

    def create_seasonal_discount(
        self,
        title: str,
        plan_key: str,
        cycle: str,
        percent_off: int,
        starts_at: Optional[str],
        expires_at: Optional[str],
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO seasonal_discounts (title, plan_key, billing_cycle, percent_off, starts_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (title, plan_key or None, cycle or None, percent_off, starts_at, expires_at),
            )

    def list_seasonal_discounts(self, active_only: bool = False, limit: int = 10) -> list[sqlite3.Row]:
        with self.connect() as conn:
            if active_only:
                return conn.execute(
                    """
                    SELECT *
                    FROM seasonal_discounts
                    WHERE is_active = 1
                      AND (starts_at IS NULL OR datetime(starts_at) <= datetime('now'))
                      AND (expires_at IS NULL OR datetime(expires_at) > datetime('now'))
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
            return conn.execute(
                "SELECT * FROM seasonal_discounts ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()

    def toggle_seasonal_discount(self, discount_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE seasonal_discounts SET is_active = CASE WHEN is_active = 1 THEN 0 ELSE 1 END WHERE id = ?",
                (discount_id,),
            )

    def get_active_seasonal_discounts(self, plan_key: str, cycle: str) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT *
                FROM seasonal_discounts
                WHERE is_active = 1
                  AND (plan_key IS NULL OR lower(plan_key) = lower(?))
                  AND (billing_cycle IS NULL OR lower(billing_cycle) = lower(?))
                  AND (starts_at IS NULL OR datetime(starts_at) <= datetime('now'))
                  AND (expires_at IS NULL OR datetime(expires_at) > datetime('now'))
                ORDER BY percent_off DESC, created_at DESC
                """,
                (plan_key, cycle),
            ).fetchall()

    def apply_referral_code(self, referral_code: str, referred_telegram_id: int) -> bool:
        with self.connect() as conn:
            owner = conn.execute(
                "SELECT telegram_id FROM users WHERE upper(referral_code) = upper(?)",
                (referral_code.strip(),),
            ).fetchone()
            if not owner:
                return False
            referrer_id = int(owner["telegram_id"])
            if referrer_id == referred_telegram_id:
                return False
            existing = conn.execute(
                "SELECT referred_by FROM users WHERE telegram_id = ?",
                (referred_telegram_id,),
            ).fetchone()
            if existing and existing["referred_by"]:
                return False
            conn.execute(
                "UPDATE users SET referred_by = ? WHERE telegram_id = ?",
                (referrer_id, referred_telegram_id),
            )
            conn.execute(
                """
                INSERT INTO referrals (referrer_telegram_id, referred_telegram_id)
                VALUES (?, ?)
                ON CONFLICT(referred_telegram_id) DO NOTHING
                """,
                (referrer_id, referred_telegram_id),
            )
            return True

    def count_referrals(self, referrer_telegram_id: int) -> int:
        with self.connect() as conn:
            return int(
                conn.execute(
                    "SELECT COUNT(*) FROM referrals WHERE referrer_telegram_id = ?",
                    (referrer_telegram_id,),
                ).fetchone()[0]
            )

    def top_referrers(self, limit: int = 5) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return conn.execute(
                """
                SELECT users.telegram_id, users.full_name, users.public_id, COUNT(referrals.referred_telegram_id) AS referral_count
                FROM users
                JOIN referrals ON referrals.referrer_telegram_id = users.telegram_id
                GROUP BY users.telegram_id
                ORDER BY referral_count DESC, users.created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()


db = Database(DB_PATH)
router = Router()


def admin_ids_from_env() -> set[int]:
    return set(ALLOWED_ADMIN_IDS)


def main_menu_keyboard(user: Optional[sqlite3.Row] = None) -> ReplyKeyboardMarkup | ReplyKeyboardRemove:
    if user and user["is_admin"]:
        return ReplyKeyboardRemove()
    keyboard = [
        [KeyboardButton(text=BTN_CREATE_AD), KeyboardButton(text=BTN_ORDER)],
        [KeyboardButton(text=BTN_MY_ADS), KeyboardButton(text=BTN_MY_ORDERS)],
        [KeyboardButton(text=BTN_SUBSCRIPTION), KeyboardButton(text=BTN_MASTER)],
        [KeyboardButton(text="\U0001F194 Mening ID"), KeyboardButton(text=BTN_ABOUT)],
    ]
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)


def contact_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="Telefon raqam yuborish", request_contact=True)],
            [KeyboardButton(text=BTN_CANCEL)],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def admin_keyboard() -> ReplyKeyboardRemove:
    return ReplyKeyboardRemove()


def cancel_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_CANCEL)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def condition_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🟢 Yangi"), KeyboardButton(text="🟠 O'rtacha")],
            [KeyboardButton(text="🔴 Ishlatilgan")],
            [KeyboardButton(text=BTN_CANCEL)],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def media_upload_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_FINISH_MEDIA), KeyboardButton(text=BTN_SKIP_MEDIA)],
            [KeyboardButton(text=BTN_CANCEL)],
        ],
        resize_keyboard=True,
        one_time_keyboard=False,
    )


def menu_inline_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=BTN_MENU, callback_data="go_menu")]]
    )


def channel_subscription_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Kanalga o'tish", url=CHANNEL_URL)],
            [InlineKeyboardButton(text="✅ Tekshirish", callback_data="check_subscription")],
        ]
    )


def product_search_results_markup(items: list[sqlite3.Row], page: int, total_count: int) -> InlineKeyboardMarkup:
    total_pages = max((total_count - 1) // 5 + 1, 1)
    rows: list[list[InlineKeyboardButton]] = []
    for item in items:
        is_active = (item["status"] or "ACTIVE").upper() == "ACTIVE"
        rows.append(
            [
                InlineKeyboardButton(
                    text=format_product_result_line(item),
                    callback_data=f"search:detail:{item['id']}:{page}" if is_active else f"search:inactive:{item['id']}:{page}",
                )
            ]
        )
    nav_row: list[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Previous", callback_data=f"search:page:{page - 1}"))
    nav_row.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="admin:noop"))
    if page < total_pages - 1:
        nav_row.append(InlineKeyboardButton(text="Next ➡️", callback_data=f"search:page:{page + 1}"))
    if nav_row:
        rows.append(nav_row)
    rows.append([InlineKeyboardButton(text="❌ Bekor qilish", callback_data="search:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def product_details_markup(ad: sqlite3.Row, page: int) -> InlineKeyboardMarkup:
    owner_contact = f"https://t.me/{ad['username']}" if ad["username"] else f"tg://user?id={ad['owner_telegram_id']}"
    favorite_label = "⭐ Favoritesdan olish" if ad["is_favorite"] else "⭐ Add to favorites"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Back to results", callback_data=f"search:back:{page}")],
            [
                InlineKeyboardButton(text="📞 Contact owner", url=owner_contact),
                InlineKeyboardButton(text=favorite_label, callback_data=f"search:fav:{ad['id']}:{page}"),
            ],
            [InlineKeyboardButton(text="✅ Select", callback_data=f"order_yes:{ad['id']}")],
        ]
    )


def format_ad(ad: sqlite3.Row) -> str:
    lines = [
        f"<b>📦 Mahsulot:</b> {ad['product_name']}",
        f"<b>📝 Ma'lumot:</b> {ad['product_info']}",
        f"<b>💰 Narx:</b> {ad['product_price']} {ad['currency'] if 'currency' in ad.keys() else 'UZS'}",
        f"<b>📌 Holati:</b> {ad['product_condition']}",
        f"<b>👤 Egasi:</b> {ad['owner_info']}",
    ]
    if ad["product_rent"] and ad["product_rent"] != "-":
        lines.insert(2, f"<b>⏳ Ijara muddati:</b> {ad['product_rent']}")
    return "\n".join(lines)


def product_status_badge(status: Optional[str]) -> str:
    mapping = {
        "ACTIVE": "🟢 active",
        "INACTIVE": "⚪ inactive",
        "DELETED": "⛔ deleted",
    }
    return mapping.get((status or "").upper(), status or "-")


def parse_media_links(raw_value: Optional[str]) -> list[dict[str, str]]:
    if not raw_value:
        return []
    try:
        parsed = json.loads(raw_value)
        if isinstance(parsed, list):
            normalized: list[dict[str, str]] = []
            for item in parsed:
                if isinstance(item, dict) and item.get("file_id"):
                    normalized.append(
                        {
                            "type": str(item.get("type") or "photo"),
                            "file_id": str(item["file_id"]),
                        }
                    )
                elif str(item).strip():
                    normalized.append({"type": "photo", "file_id": str(item).strip()})
            return normalized
    except Exception:  # noqa: BLE001
        pass
    return [{"type": "photo", "file_id": item.strip()} for item in raw_value.split(",") if item.strip()]


def format_product_result_line(ad: sqlite3.Row) -> str:
    price = f"{ad['product_price']} {ad['currency'] if 'currency' in ad.keys() else 'UZS'}"
    return (
        f"{'✅' if (ad['status'] or 'ACTIVE').upper() == 'ACTIVE' else '⛔'} "
        f"#{ad['id']} {ad['product_name']} • {price} • {product_status_badge(ad['status'])}"
    )


def format_product_details(ad: sqlite3.Row) -> str:
    username = f"@{ad['username']}" if ad["username"] else "username yo'q"
    media_links = parse_media_links(ad["media_links"] if "media_links" in ad.keys() else None)
    media_text = (
        "\n".join(f"• {item['type'].upper()} media tayyor" for item in media_links[:5])
        if media_links
        else "Media mavjud emas"
    )
    return (
        f"📦 <b>{ad['product_name']}</b>\n\n"
        f"📝 Tavsif: {ad['product_info']}\n"
        f"💰 Narx: <b>{ad['product_price']} {ad['currency']}</b>\n"
        f"📌 Status: <b>{product_status_badge(ad['status'])}</b>\n"
        f"👤 Owner: {ad['full_name']} ({username})\n"
        f"📞 Aloqa: {ad['phone'] or '-'}\n"
        f"🖼 Media:\n{media_text}\n"
        f"🕒 Created: <b>{human_dt(ad['created_at'])}</b>\n"
        f"♻️ Updated: <b>{human_dt(ad['updated_at'])}</b>"
    )


def format_created_ad_summary(ad_id: int, data: dict[str, str]) -> str:
    return (
        f"✅ <b>E'lon #{ad_id} muvaffaqiyatli joylashtirildi!</b>\n\n"
        f"📦 <b>Nomi:</b> {data['product_name']}\n"
        f"📝 <b>Ma'lumot:</b> {data['product_info']}\n"
        f"💰 <b>Narx:</b> {data['product_price']}\n"
        f"🏷 <b>Holat:</b> {data['product_condition']}\n"
        f"👤 <b>Egasi:</b> {data['owner_info']}"
    )


def parse_amount(value: str) -> int:
    digits = "".join(ch for ch in value if ch.isdigit())
    return int(digits) if digits else 0


def format_money(amount: int) -> str:
    return f"{amount:,}".replace(",", " ")


def current_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    with contextlib.suppress(ValueError):
        return datetime.fromisoformat(value)
    with contextlib.suppress(ValueError):
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    return None


def add_days(value: str, days: int) -> str:
    base = parse_dt(value) or datetime.now()
    return (base + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")


def plan_display_name(plan_key: str) -> str:
    if plan_key == "premium":
        plan_key = "vip"
    return SUBSCRIPTION_CATALOG.get(plan_key, SUBSCRIPTION_CATALOG["basic"])["name"]


def subscription_amount(plan_key: str, cycle: str) -> int:
    if plan_key not in SUBSCRIPTION_CATALOG:
        return 0
    cycle_key = "yearly_price" if cycle == "yearly" else "monthly_price"
    return int(SUBSCRIPTION_CATALOG[plan_key].get(cycle_key, 0))


def ad_limit_text(limit: int) -> str:
    return "Cheksiz" if limit < 0 else str(limit)


def subscription_status_badge(status: Optional[str]) -> str:
    mapping = {
        "active": "✅ Faol",
        "pending": "⏳ Kutilmoqda",
        "expired": "⌛ Muddati tugagan",
        "rejected": "❌ Rad etilgan",
        "inactive": "⚪ Faol emas",
    }
    return mapping.get(status or "inactive", status or "inactive")


def build_subscription_reference(user_id: int, plan_key: str, cycle: str) -> str:
    return f"RBX-SUB-{user_id}-{plan_key.upper()}-{cycle.upper()}-{uuid4().hex[:10].upper()}"


def payme_provider_token() -> str:
    return os.getenv("PAYME_PROVIDER_TOKEN", "").strip()


def build_payment_url(provider: str, payment: sqlite3.Row, subscription: sqlite3.Row) -> Optional[str]:
    template = ""
    if provider == "click":
        template = os.getenv("CLICK_PAYMENT_URL_TEMPLATE", "").strip()
    elif provider == "payme":
        template = os.getenv("PAYME_PAYMENT_URL_TEMPLATE", "").strip()
    if not template:
        return None
    return template.format(
        payment_id=payment["id"],
        subscription_id=subscription["id"],
        amount=payment["amount"],
        reference=payment["reference"] or "",
        user_id=payment["user_telegram_id"],
        plan_key=subscription["tariff_key"],
        cycle=subscription["billing_cycle"],
    )


def format_subscription_caption(plan_key: str, cycle: str) -> str:
    meta = SUBSCRIPTION_CATALOG[plan_key]
    cycle_meta = SUBSCRIPTION_CYCLE_META[cycle]
    limit_key = "yearly_ad_limit" if cycle == "yearly" else "monthly_ad_limit"
    lines = [
        f"💎 <b>{meta['name']} {cycle_meta['label']}</b>",
        f"💰 Narx: <b>{format_money(subscription_amount(plan_key, cycle))} so'm</b>",
        f"📦 E'lon limiti: <b>{ad_limit_text(int(meta[limit_key]))}</b>",
        "",
        "Afzalliklar:",
    ]
    lines.extend(f"• {feature}" for feature in meta["features"])
    return "\n".join(lines)


def tariff_from_plan(plan_key: str) -> str:
    if plan_key == "premium":
        plan_key = "vip"
    return "FREE" if plan_key == "basic" else plan_key.upper()


def format_public_id(public_id: Optional[int]) -> str:
    return f"#{public_id}" if public_id is not None else "#-"


def is_admin_user(user: Optional[sqlite3.Row]) -> bool:
    return bool(user and user["is_admin"])


def admin_home_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 Dashboard", callback_data="admin:dashboard"),
                InlineKeyboardButton(text="👥 Users", callback_data="admin:users"),
            ],
            [
                InlineKeyboardButton(text="🔧 Products", callback_data="admin:products"),
                InlineKeyboardButton(text="📦 Orders", callback_data="admin:orders"),
            ],
            [
                InlineKeyboardButton(text="💳 Payments", callback_data="admin:payments"),
                InlineKeyboardButton(text="📈 Analytics", callback_data="admin:analytics"),
            ],
            [InlineKeyboardButton(text="⚙️ Settings", callback_data="admin:settings")],
        ]
    )


def admin_back_markup(target: str = "home") -> InlineKeyboardMarkup:
    destination = "admin:home" if target == "home" else f"admin:{target}"
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⬅️ Orqaga", callback_data=destination)]]
    )


def pagination_row(base: str, page: int, total_count: int, filters: str = "") -> list[InlineKeyboardButton]:
    total_pages = max((total_count - 1) // ADMIN_PAGE_SIZE + 1, 1)
    prefix = f"{base}:{filters}" if filters else base
    buttons: list[InlineKeyboardButton] = []
    if page > 0:
        buttons.append(InlineKeyboardButton(text="⬅️", callback_data=f"{prefix}:{page - 1}"))
    buttons.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="admin:noop"))
    if page < total_pages - 1:
        buttons.append(InlineKeyboardButton(text="➡️", callback_data=f"{prefix}:{page + 1}"))
    return buttons


def admin_users_markup(users: list[sqlite3.Row], page: int, total_count: int) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="🔎 Qidirish", callback_data="admin:search:users")]]
    rows += [
        [InlineKeyboardButton(text=f"👤 {format_public_id(user['public_id'])} {user['full_name']} • {user['role']} • {user['tariff']}", callback_data=f"admin:user:{user['telegram_id']}")]
        for user in users
    ]
    rows.append(pagination_row("admin:userspage", page, total_count))
    rows.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_user_actions_markup(user: sqlite3.Row) -> InlineKeyboardMarkup:
    ban_label = "🚫 Unban" if user["is_banned"] else "⛔ Ban"
    tariff_label = "⬇️ FREE" if user["tariff"] == "PRO" else "⬆️ PRO"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=ban_label, callback_data=f"admin:userban:{user['telegram_id']}"),
                InlineKeyboardButton(text=tariff_label, callback_data=f"admin:usertariff:{user['telegram_id']}"),
            ],
            [
                InlineKeyboardButton(text="👤 USER", callback_data=f"admin:userrole:{user['telegram_id']}:USER"),
                InlineKeyboardButton(text="🏪 OWNER", callback_data=f"admin:userrole:{user['telegram_id']}:OWNER"),
                InlineKeyboardButton(text="🛡 ADMIN", callback_data=f"admin:userrole:{user['telegram_id']}:ADMIN"),
            ],
            [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="admin:users")],
        ]
    )


def admin_products_markup(products: list[sqlite3.Row], page: int, total_count: int, status: str) -> InlineKeyboardMarkup:
    filter_row = [
        InlineKeyboardButton(text=("✅ All" if not status else "All"), callback_data="admin:productsfilter:all:0"),
        InlineKeyboardButton(text=("✅ Active" if status == "ACTIVE" else "Active"), callback_data="admin:productsfilter:ACTIVE:0"),
        InlineKeyboardButton(text=("✅ Inactive" if status == "INACTIVE" else "Inactive"), callback_data="admin:productsfilter:INACTIVE:0"),
    ]
    rows = [[InlineKeyboardButton(text="🔎 Owner / Product qidirish", callback_data="admin:search:products")]]
    rows += [
        [InlineKeyboardButton(text=f"🔧 {item['product_name']} • {item['status']} • {item['product_price']}", callback_data=f"admin:product:{item['id']}")]
        for item in products
    ]
    rows.insert(0, filter_row)
    rows.append(pagination_row("admin:productspage", page, total_count, status or "all"))
    rows.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_product_actions_markup(product: sqlite3.Row) -> InlineKeyboardMarkup:
    feature_label = "⭐ Featured Off" if product["is_featured"] else "⭐ Featured On"
    status_label = "🟢 Aktiv qilish" if product["status"] != "ACTIVE" else "⏸ Inactive"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=status_label, callback_data=f"admin:productstatus:{product['id']}"),
                InlineKeyboardButton(text=feature_label, callback_data=f"admin:productfeature:{product['id']}"),
            ],
            [InlineKeyboardButton(text="🗑 O'chirish", callback_data=f"admin:productdelete:{product['id']}")],
            [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="admin:products")],
        ]
    )


def admin_orders_markup(orders: list[sqlite3.Row], page: int, total_count: int, status: str) -> InlineKeyboardMarkup:
    filter_row = [
        InlineKeyboardButton(text=("✅ All" if not status else "All"), callback_data="admin:ordersfilter:all:0"),
        InlineKeyboardButton(text=("✅ Pending" if status == "pending" else "Pending"), callback_data="admin:ordersfilter:pending:0"),
        InlineKeyboardButton(text=("✅ Confirmed" if status == "confirmed" else "Confirmed"), callback_data="admin:ordersfilter:confirmed:0"),
    ]
    rows = [[InlineKeyboardButton(text="🔎 Order qidirish", callback_data="admin:search:orders")]]
    rows += [
        [InlineKeyboardButton(text=f"📦 #{item['id']} {item['product_name']} • {item['status']}", callback_data=f"admin:order:{item['id']}")]
        for item in orders
    ]
    rows.insert(0, filter_row)
    rows.append(pagination_row("admin:orderspage", page, total_count, status or "all"))
    rows.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_order_actions_markup(order: sqlite3.Row) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"admin:orderstatus:{order['id']}:confirmed"),
                InlineKeyboardButton(text="❌ Bekor qilish", callback_data=f"admin:orderstatus:{order['id']}:cancelled"),
            ],
            [InlineKeyboardButton(text="↩️ Refund", callback_data=f"admin:orderstatus:{order['id']}:refunded")],
            [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="admin:orders")],
        ]
    )


def admin_payments_markup(payments: list[sqlite3.Row], page: int, total_count: int, status: str) -> InlineKeyboardMarkup:
    filter_row = [
        InlineKeyboardButton(text=("✅ All" if not status else "All"), callback_data="admin:paymentsfilter:all:0"),
        InlineKeyboardButton(text=("✅ Pending" if status == "pending" else "Pending"), callback_data="admin:paymentsfilter:pending:0"),
        InlineKeyboardButton(text=("✅ Approved" if status == "approved" else "Approved"), callback_data="admin:paymentsfilter:approved:0"),
    ]
    rows = [[InlineKeyboardButton(text="🔎 Payment qidirish", callback_data="admin:search:payments")]]
    rows += [
        [InlineKeyboardButton(text=f"💳 #{item['id']} {item['full_name']} • {item['status']} • {format_money(item['amount'])}", callback_data=f"admin:payment:{item['id']}")]
        for item in payments
    ]
    rows.insert(0, filter_row)
    rows.append(pagination_row("admin:paymentspage", page, total_count, status or "all"))
    rows.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_payment_actions_markup(payment: sqlite3.Row) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"admin:paymentstatus:{payment['id']}:approved"),
                InlineKeyboardButton(text="❌ Rad qilish", callback_data=f"admin:paymentstatus:{payment['id']}:rejected"),
            ],
            [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="admin:payments")],
        ]
    )


def subscription_home_markup(summary: sqlite3.Row) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="📋 Tariflar", callback_data="sub:plans"),
            InlineKeyboardButton(text="🧾 Tarix", callback_data="sub:history"),
        ],
    ]
    if summary["subscription_key"] != "basic":
        renew_label = "🔁 Auto-renew: ON" if summary["subscription_auto_renew"] else "🔁 Auto-renew: OFF"
        rows.append([InlineKeyboardButton(text=renew_label, callback_data="sub:toggle_renew")])
    rows.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="go_menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def subscription_plans_markup(current_plan: str) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for key in ("basic", "pro", "vip"):
        label = plan_display_name(key)
        if key == current_plan:
            label = f"✅ {label}"
        rows.append([InlineKeyboardButton(text=label, callback_data=f"sub:plan:{key}")])
    rows.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="sub:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def subscription_cycle_markup(plan_key: str, auto_renew: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="🗓 Oylik", callback_data=f"sub:cycle:{plan_key}:monthly"),
            InlineKeyboardButton(text="📅 Yillik", callback_data=f"sub:cycle:{plan_key}:yearly"),
        ]
    ]
    if plan_key != "basic":
        renew_label = "🔁 Auto-renew: ON" if auto_renew else "🔁 Auto-renew: OFF"
        rows.append([InlineKeyboardButton(text=renew_label, callback_data=f"sub:renew:{plan_key}:{int(auto_renew)}")])
    rows.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="sub:plans")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def subscription_provider_markup(plan_key: str, cycle: str, auto_renew: bool) -> InlineKeyboardMarkup:
    auto_flag = int(auto_renew)
    rows = [[
        InlineKeyboardButton(text="💳 Payme", callback_data=f"sub:provider:{plan_key}:{cycle}:payme:{auto_flag}"),
        InlineKeyboardButton(text="💠 Click", callback_data=f"sub:provider:{plan_key}:{cycle}:click:{auto_flag}"),
    ]]
    rows.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data=f"sub:plan:{plan_key}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def subscription_payment_markup(payment_id: int, payment_url: Optional[str]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if payment_url:
        rows.append([InlineKeyboardButton(text="💳 To'lovga o'tish", url=payment_url)])
    rows.append([InlineKeyboardButton(text="✅ To'lovni tekshirish", callback_data=f"sub:verify:{payment_id}")])
    rows.append([InlineKeyboardButton(text="⬅️ Obunaga qaytish", callback_data="sub:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def default_admin_contact_url() -> str:
    admin_id = sorted(admin_ids_from_env())[0]
    return f"tg://user?id={admin_id}"


def subscription_success_markup() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📣 Create Listing", callback_data="user:create_listing"),
                InlineKeyboardButton(text="📈 Analytics", callback_data="user:analytics"),
            ]
        ]
    )


def subscription_failure_markup(payment_id: Optional[int] = None) -> InlineKeyboardMarkup:
    retry_callback = f"sub:verify:{payment_id}" if payment_id else "sub:home"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔄 Retry Payment", callback_data=retry_callback),
                InlineKeyboardButton(text="📩 Contact Admin", url=default_admin_contact_url()),
            ]
        ]
    )


def admin_subscription_request_markup(payment: sqlite3.Row) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Approve", callback_data=f"admin:paymentstatus:{payment['id']}:approved"),
                InlineKeyboardButton(text="❌ Reject", callback_data=f"admin:paymentstatus:{payment['id']}:rejected"),
            ],
            [InlineKeyboardButton(text="📩 Contact User", url=f"tg://user?id={payment['user_telegram_id']}")],
        ]
    )


def admin_subscriptions_markup(items: list[sqlite3.Row], page: int, total_count: int, filter_key: str) -> InlineKeyboardMarkup:
    filter_row = [
        InlineKeyboardButton(text=("✅ All" if filter_key == "all" else "All"), callback_data="admin:subsfilter:all:0"),
        InlineKeyboardButton(text=("✅ Pending" if filter_key == "pending" else "Pending"), callback_data="admin:subsfilter:pending:0"),
        InlineKeyboardButton(text=("✅ Active" if filter_key == "active" else "Active"), callback_data="admin:subsfilter:active:0"),
    ]
    plan_row = [
        InlineKeyboardButton(text=("✅ Pro" if filter_key == "pro" else "Pro"), callback_data="admin:subsfilter:pro:0"),
        InlineKeyboardButton(text=("✅ VIP" if filter_key == "vip" else "VIP"), callback_data="admin:subsfilter:vip:0"),
        InlineKeyboardButton(text=("✅ Expired" if filter_key == "expired" else "Expired"), callback_data="admin:subsfilter:expired:0"),
    ]
    rows = [filter_row, plan_row]
    rows += [
        [
            InlineKeyboardButton(
                text=f"💎 #{item['id']} {format_public_id(item['public_id'])} {plan_display_name(item['tariff_key'])} • {item['status']}",
                callback_data=f"admin:sub:{item['id']}",
            )
        ]
        for item in items
    ]
    rows.append(pagination_row("admin:subspage", page, total_count, filter_key))
    rows.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="admin:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_subscription_actions_markup(item: sqlite3.Row) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if item["status"] != "active":
        rows.append([InlineKeyboardButton(text="✅ Aktiv qilish", callback_data=f"admin:substatus:{item['id']}:active")])
    if item["status"] != "expired":
        rows.append([InlineKeyboardButton(text="⌛ Expire", callback_data=f"admin:substatus:{item['id']}:expired")])
    if item["status"] != "rejected":
        rows.append([InlineKeyboardButton(text="❌ Rad qilish", callback_data=f"admin:substatus:{item['id']}:rejected")])
    rows.append([InlineKeyboardButton(text="⬅️ Orqaga", callback_data="admin:subscriptions")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def settings_markup(settings_map: dict[str, str]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"Komissiya: {settings_map.get('commission_percent', '10')}%", callback_data="admin:setting:commission_percent")],
            [InlineKeyboardButton(text=f"PRO narxi: {settings_map.get('pro_price', '99000')}", callback_data="admin:setting:pro_price")],
            [InlineKeyboardButton(text=f"FREE limit: {settings_map.get('free_limit', '3')}", callback_data="admin:setting:free_limit")],
            [InlineKeyboardButton(text="⬅️ Orqaga", callback_data="admin:home")],
        ]
    )


def require_user(message: Message) -> Optional[sqlite3.Row]:
    user = db.get_user(message.from_user.id)
    if user:
        db.touch_user(message.from_user.id)
    return user


def sticker_refs(key: str) -> list[str]:
    env_key = STICKER_ENV_KEYS[key]
    raw_value = os.getenv(env_key, "")
    return [item.strip() for item in raw_value.split(",") if item.strip()]


def resolve_sticker(ref: str) -> str | FSInputFile:
    path = Path(ref)
    if not path.is_absolute():
        path = BASE_DIR / ref
    if path.exists():
        return FSInputFile(path)
    return ref


async def send_visual_feedback(message: Message, key: str) -> None:
    sent = False
    for ref in sticker_refs(key):
        try:
            await message.answer_sticker(resolve_sticker(ref))
            sent = True
        except Exception as exc:  # noqa: BLE001
            logging.warning("Sticker yuborilmadi (%s): %s", key, exc)
    if not sent:
        await message.answer(STICKER_FALLBACKS[key])


async def notify_admins(bot: Bot, text: str) -> None:
    for admin_id in admin_ids_from_env():
        try:
            await bot.send_message(admin_id, text)
        except Exception as exc:  # noqa: BLE001
            logging.warning("Admin notification failed for %s: %s", admin_id, exc)


async def notify_admins_with_markup(bot: Bot, text: str, markup: InlineKeyboardMarkup) -> None:
    for admin_id in admin_ids_from_env():
        try:
            await bot.send_message(admin_id, text, reply_markup=markup)
        except Exception as exc:  # noqa: BLE001
            logging.warning("Admin notification with markup failed for %s: %s", admin_id, exc)


async def poll_external_payment_status(payment: sqlite3.Row) -> tuple[str, Optional[str]]:
    provider = (payment["provider"] or "").lower()
    if not provider:
        return "pending", "Provider ko'rsatilmagan."
    verify_template = os.getenv(f"{provider.upper()}_VERIFY_URL_TEMPLATE", "").strip()
    if not verify_template:
        return "pending", f"{provider.title()} verify URL sozlanmagan."
    verify_url = verify_template.format(
        payment_id=payment["id"],
        reference=payment["reference"] or "",
        amount=payment["amount"],
        user_id=payment["user_telegram_id"],
        provider_payment_id=payment["provider_payment_id"] or "",
    )
    method = os.getenv(f"{provider.upper()}_VERIFY_METHOD", "GET").strip().upper() or "GET"
    username = os.getenv(f"{provider.upper()}_VERIFY_USERNAME", "").strip()
    password = os.getenv(f"{provider.upper()}_VERIFY_PASSWORD", "").strip()
    token = os.getenv(f"{provider.upper()}_VERIFY_TOKEN", "").strip()
    auth = BasicAuth(username, password) if username and password else None
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    approved_statuses = {
        item.strip().lower()
        for item in os.getenv(f"{provider.upper()}_APPROVED_STATUSES", "paid,success,completed,approved").split(",")
        if item.strip()
    }
    pending_statuses = {
        item.strip().lower()
        for item in os.getenv(f"{provider.upper()}_PENDING_STATUSES", "pending,created,waiting,processing").split(",")
        if item.strip()
    }
    async with ClientSession(auth=auth, headers=headers) as session:
        request = session.post if method == "POST" else session.get
        async with request(verify_url) as response:
            if response.status >= 400:
                return "pending", f"HTTP {response.status}"
            with contextlib.suppress(Exception):
                data = await response.json(content_type=None)
                status_value = str(
                    data.get("status")
                    or data.get("state")
                    or data.get("payment_status")
                    or data.get("result", {}).get("state")
                    or ""
                ).lower()
                provider_payment_id = (
                    str(data.get("provider_payment_id") or data.get("transaction_id") or data.get("id") or "").strip()
                )
                if status_value in approved_statuses:
                    return "approved", provider_payment_id or None
                if status_value in pending_statuses or not status_value:
                    return "pending", provider_payment_id or None
                return "rejected", provider_payment_id or status_value
            body = (await response.text()).strip().lower()
            if any(status in body for status in approved_statuses):
                return "approved", None
            if any(status in body for status in pending_statuses):
                return "pending", None
            return "rejected", body[:120]


async def verify_subscription_payment(payment_id: int) -> tuple[str, str]:
    payment = db.get_payment(payment_id)
    if not payment:
        return "error", "To'lov topilmadi."
    if payment["status"] == "approved":
        return "approved", "To'lov allaqachon tasdiqlangan."
    if payment["payment_type"] != "SUBSCRIPTION":
        return "error", "Bu subscription to'lovi emas."
    if payment["provider"] == "payme" and payme_provider_token():
        return "pending", "Payme invoice to'lovi avtomatik tasdiqlanadi. To'lovni yakunlang."
    status, provider_data = await poll_external_payment_status(payment)
    with db.connect() as conn:
        conn.execute(
            """
            UPDATE payments
            SET
                status = ?,
                provider_payment_id = COALESCE(?, provider_payment_id),
                verified_at = CASE WHEN ? = 'approved' THEN CURRENT_TIMESTAMP ELSE verified_at END,
                failure_reason = CASE WHEN ? = 'rejected' THEN COALESCE(?, failure_reason) ELSE failure_reason END,
                check_attempts = COALESCE(check_attempts, 0) + 1,
                next_check_at = datetime('now', '+5 minutes')
            WHERE id = ?
            """,
            (status, provider_data, status, status, provider_data, payment_id),
        )
    if status == "approved" and payment["subscription_id"]:
        db.activate_subscription(int(payment["subscription_id"]), source="provider")
        return "approved", "To'lov tasdiqlandi va subscription faollashtirildi."
    if status == "rejected" and payment["subscription_id"]:
        db.reject_subscription(int(payment["subscription_id"]), provider_data or "Provider rad etdi")
        return "rejected", "To'lov rad etildi."
    return "pending", "To'lov hali pending holatda."


async def process_subscription_background_jobs(bot: Bot) -> None:
    for payment in db.pending_subscription_payments():
        status, text = await verify_subscription_payment(int(payment["id"]))
        if status == "approved":
            try:
                await notify_subscription_status_change(bot, db.get_payment(int(payment["id"])), "approved")
            except Exception as exc:  # noqa: BLE001
                logging.warning("Subscription approval notification failed for %s: %s", payment["user_telegram_id"], exc)
        elif status == "rejected":
            try:
                await notify_subscription_status_change(bot, db.get_payment(int(payment["id"])), "rejected", text)
            except Exception as exc:  # noqa: BLE001
                logging.warning("Subscription rejection notification failed for %s: %s", payment["user_telegram_id"], exc)
    for item in db.subscriptions_for_expiry_alerts():
        try:
            await bot.send_message(
                item["telegram_id"],
                "⏰ Subscription muddati 24 soat ichida tugaydi.\n"
                "Yangilash uchun /subscription ni oching.",
            )
            db.mark_subscription_reminder_sent(int(item["id"]))
        except Exception as exc:  # noqa: BLE001
            logging.warning("Subscription reminder failed for %s: %s", item["telegram_id"], exc)
    for item in db.expire_due_subscriptions():
        try:
            await bot.send_message(
                item["user_telegram_id"],
                subscription_expired_text(),
                reply_markup=subscription_failure_markup(),
            )
        except Exception as exc:  # noqa: BLE001
            logging.warning("Subscription expiry notification failed for %s: %s", item["user_telegram_id"], exc)


async def subscription_worker(bot: Bot) -> None:
    while True:
        try:
            await process_subscription_background_jobs(bot)
        except Exception as exc:  # noqa: BLE001
            logging.warning("Subscription worker cycle failed: %s", exc)
        await asyncio.sleep(300)


async def is_user_subscribed(bot: Bot, user_id: int) -> bool:
    candidates = [CHANNEL_ID, CHANNEL_ID.lstrip("@"), CHANNEL_URL.rsplit("/", maxsplit=1)[-1]]
    last_error: Optional[Exception] = None
    for candidate in dict.fromkeys(candidates):
        try:
            member = await bot.get_chat_member(candidate, user_id)
            status = getattr(member, "status", "")
            status_value = str(status).split(".")[-1].lower()
            return status_value in {"member", "administrator", "creator", "restricted"}
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            continue
    logging.warning(
        "Subscription check failed for %s: %s",
        user_id,
        last_error,
    )
    return False


async def verify_subscription(bot: Bot, user_id: int, retries: int = 2, delay_seconds: float = 1.2) -> bool:
    for attempt in range(retries + 1):
        if await is_user_subscribed(bot, user_id):
            return True
        if attempt < retries:
            await asyncio.sleep(delay_seconds)
    return False


async def prompt_channel_subscription(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "❗ <b>Botdan foydalanish uchun kanalga obuna bo'ling</b>\n\n"
        "1. Pastdagi tugma orqali kanalga kiring\n"
        "2. Kanalga obuna bo'ling\n"
        "3. So'ng <b>Tekshirish</b> tugmasini bosing\n\n"
        "Agar tekshirish ishlamasa, bot kanalda admin ekanini tekshiring.",
        reply_markup=channel_subscription_keyboard(),
    )


async def ensure_channel_subscription(message: Message, state: FSMContext, bot: Bot) -> bool:
    if await verify_subscription(bot, message.from_user.id):
        return True
    await prompt_channel_subscription(message, state)
    return False


async def prompt_registration(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(RegistrationState.waiting_for_phone)
    await message.answer(
        "👋 <b>Assalomu alaykum!</b>\n\n"
        "Botdan foydalanish uchun avval ro'yxatdan o'ting.\n\n"
        "📱 Telefon raqamingizni yuboring:",
        reply_markup=contact_keyboard(),
    )


async def send_menu(target: Message | CallbackQuery, text: str) -> None:
    if isinstance(target, Message):
        user = db.get_user(target.from_user.id)
        await target.answer(text, reply_markup=main_menu_keyboard(user))
        return
    user = db.get_user(target.from_user.id)
    await target.message.answer(text, reply_markup=main_menu_keyboard(user))
    await target.answer()


async def show_search_results(target: Message | CallbackQuery, state: FSMContext, page: int = 0) -> None:
    data = await state.get_data()
    query = (data.get("search_query") or "").strip()
    if not query:
        if isinstance(target, CallbackQuery):
            await target.answer("Qidiruv ma'lumoti topilmadi.", show_alert=True)
        return
    total_count = db.count_search_ads(query)
    max_page = max((total_count - 1) // 5, 0) if total_count else 0
    page = min(max(page, 0), max_page)
    items = db.search_ads(query, page=page, limit=5)
    await state.set_state(OrderSearchState.browsing_results)
    await state.update_data(search_query=query, search_page=page)
    text = (
        f"🔎 <b>Qidiruv natijalari</b>\n\n"
        f"So'rov: <code>{query}</code>\n"
        f"Topildi: <b>{total_count}</b>\n"
        f"Sahifa: <b>{page + 1}</b>\n\n"
        "Mahsulotni tanlang:"
    )
    markup = product_search_results_markup(items, page, total_count)
    if isinstance(target, Message):
        await target.answer(text, reply_markup=markup)
        return
    await edit_or_send(target, text, markup)


async def send_product_media(message: Message, ad: sqlite3.Row) -> None:
    media_links = parse_media_links(ad["media_links"] if "media_links" in ad.keys() else None)
    if not media_links:
        return
    media_group = []
    document_file_id: Optional[str] = None
    for item in media_links[:5]:
        file_id = item.get("file_id")
        media_type = item.get("type", "photo")
        if not file_id:
            continue
        if media_type == "video":
            media_group.append(InputMediaVideo(media=file_id))
        elif media_type == "document":
            document_file_id = document_file_id or file_id
        else:
            media_group.append(InputMediaPhoto(media=file_id))
    if media_group:
        with contextlib.suppress(Exception):
            await message.bot.send_media_group(chat_id=message.chat.id, media=media_group)
    if document_file_id:
        with contextlib.suppress(Exception):
            await message.answer_document(document_file_id)


async def show_product_details(callback: CallbackQuery, state: FSMContext, ad_id: int, page: int) -> None:
    ad = db.get_product_details(ad_id, callback.from_user.id)
    if not ad:
        await callback.answer("Mahsulot topilmadi.", show_alert=True)
        return
    if (ad["status"] or "ACTIVE").upper() != "ACTIVE":
        await callback.answer("Hoziroq mavjud emas.", show_alert=True)
        return
    await state.set_state(OrderSearchState.browsing_results)
    await state.update_data(search_page=page, selected_ad_id=ad_id)
    await send_product_media(callback.message, ad)
    await callback.message.answer(
        format_product_details(ad),
        reply_markup=product_details_markup(ad, page),
    )
    await callback.answer()


async def finalize_ad_creation(message: Message, state: FSMContext, media_items: Optional[list[dict[str, str]]] = None) -> None:
    data = await state.get_data()
    owner_info = data.get("owner_info", "")
    media_payload = json.dumps(media_items or [], ensure_ascii=False) if media_items else None
    ad_id = db.create_ad(
        owner_telegram_id=message.from_user.id,
        product_name=data["product_name"],
        product_info=data["product_info"],
        product_rent="-",
        product_price=data["product_price"],
        product_condition=data["product_condition"],
        owner_info=owner_info,
        media_links=media_payload,
    )
    summary_data = {
        "product_name": data["product_name"],
        "product_info": data["product_info"],
        "product_price": data["product_price"],
        "product_condition": data["product_condition"],
        "owner_info": owner_info,
    }
    await state.clear()
    media_text = f"\n🖼 Media: <b>{len(media_items or [])} ta</b>" if media_items else "\n🖼 Media: <b>qo'shilmagan</b>"
    await message.answer(
        format_created_ad_summary(ad_id, summary_data) + media_text,
        reply_markup=main_menu_keyboard(db.get_user(message.from_user.id)),
    )
    await send_visual_feedback(message, "ad_created")


def require_admin_row(telegram_id: int) -> Optional[sqlite3.Row]:
    if telegram_id not in admin_ids_from_env():
        return None
    user = db.get_user(telegram_id)
    if not is_admin_user(user):
        return None
    return user


async def open_admin_home(target: Message | CallbackQuery) -> None:
    text = (
        "⚙️ <b>Admin Panel</b>\n\n"
        "Inline bo'limlardan keraklisini tanlang."
    )
    if isinstance(target, Message):
        await target.answer(text, reply_markup=admin_home_inline())
        return
    await target.message.edit_text(text, reply_markup=admin_home_inline())
    await target.answer()


async def show_admin_dashboard(target: Message | CallbackQuery) -> None:
    stats = db.dashboard_stats()
    top_users = db.top_active_users(3)
    top_products = db.top_rented_products(3)
    users_text = "\n".join(
        f"• {item['full_name']} ({item['order_count']} buyurtma)"
        for item in top_users
    ) or "• Ma'lumot yo'q"
    products_text = "\n".join(
        f"• {item['product_name']} ({item['rent_count']} marta)"
        for item in top_products
    ) or "• Ma'lumot yo'q"
    text = (
        "📊 <b>Dashboard</b>\n\n"
        f"👥 Jami userlar: <b>{stats['total_users']}</b>\n"
        f"📦 Jami buyurtmalar: <b>{stats['total_orders']}</b>\n"
        f"💰 Umumiy daromad: <b>{stats['total_revenue']}</b>\n"
        f"🗓 Bugungi buyurtmalar: <b>{stats['today_orders']}</b>\n"
        f"⏳ Pending to'lovlar: <b>{stats['pending_payments']}</b>\n\n"
        f"🔥 Eng faol userlar:\n{users_text}\n\n"
        f"🛠 Eng ko'p ijaraga olingan asboblar:\n{products_text}"
    )
    markup = admin_back_markup()
    if isinstance(target, Message):
        await target.answer(text, reply_markup=markup)
        return
    await target.message.edit_text(text, reply_markup=markup)
    await target.answer()


def human_dt(value: Optional[str]) -> str:
    return value or "-"


async def edit_or_send(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
    try:
        await callback.message.edit_text(text, reply_markup=markup)
    except Exception:  # noqa: BLE001
        await callback.message.answer(text, reply_markup=markup)
    await callback.answer()


async def show_admin_users_panel(callback: CallbackQuery, page: int = 0) -> None:
    users = db.admin_list_users(page=page)
    total_count = db.count_users()
    text = (
        "👥 <b>User management</b>\n\n"
        f"Jami userlar: <b>{total_count}</b>\n"
        "RentBox ID bilan userni tanlang:"
    )
    await edit_or_send(callback, text, admin_users_markup(users, page, total_count))


async def show_admin_user_profile(callback: CallbackQuery, telegram_id: int) -> None:
    user = db.admin_get_user_profile(telegram_id)
    if not user:
        await callback.answer("User topilmadi.", show_alert=True)
        return
    ban_text = "Ha" if user["is_banned"] else "Yo'q"
    text = (
        f"👤 <b>{user['full_name']}</b>\n\n"
        f"🏷 RentBox ID: <b>{format_public_id(user['public_id'])}</b>\n"
        f"🆔 Telegram ID: <code>{user['telegram_id']}</code>\n"
        f"📞 Telefon: {user['phone']}\n"
        f"🏷 Tarif: <b>{user['tariff']}</b>\n"
        f"💎 Subscription: <b>{plan_display_name(user['subscription_key'] or 'basic')}</b>\n"
        f"📌 Subscription status: <b>{subscription_status_badge(user['subscription_status'])}</b>\n"
        f"⌛ Expire: <b>{human_dt(user['subscription_expires_at'])}</b>\n"
        f"🛡 Role: <b>{user['role']}</b>\n"
        f"🚫 Ban: <b>{ban_text}</b>\n"
        f"📦 Buyurtmalar: <b>{user['order_count']}</b>\n"
        f"🔧 Mahsulotlar: <b>{user['product_count']}</b>\n"
        f"💰 To'lovlar: <b>{user['paid_total']}</b>\n"
        f"🕒 Oxirgi faollik: <b>{human_dt(user['last_seen_at'])}</b>"
    )
    await edit_or_send(callback, text, admin_user_actions_markup(user))


async def show_admin_products_panel(callback: CallbackQuery, page: int = 0, status: str = "") -> None:
    products = db.admin_list_products(status=status, page=page)
    total_count = db.count_products(status=status)
    text = (
        "🔧 <b>Product management</b>\n\n"
        f"Filter: <b>{status or 'ALL'}</b>\n"
        f"Jami mahsulotlar: <b>{total_count}</b>\n"
        "Mahsulotni tanlang:"
    )
    await edit_or_send(callback, text, admin_products_markup(products, page, total_count, status))


async def show_admin_product_profile(callback: CallbackQuery, ad_id: int) -> None:
    product = db.admin_get_product(ad_id)
    if not product:
        await callback.answer("Mahsulot topilmadi.", show_alert=True)
        return
    text = (
        f"🔧 <b>{product['product_name']}</b>\n\n"
        f"👤 Owner: {product['owner_name']}\n"
        f"💰 Narx: {product['product_price']}\n"
        f"📌 Status: <b>{product['status']}</b>\n"
        f"⭐ Featured: <b>{'ON' if product['is_featured'] else 'OFF'}</b>\n"
        f"📦 Rent count: <b>{product['rent_count']}</b>\n"
        f"🗓 Sana: <b>{product['created_at']}</b>"
    )
    await edit_or_send(callback, text, admin_product_actions_markup(product))


async def show_admin_orders_panel(callback: CallbackQuery, page: int = 0, status: str = "") -> None:
    orders = db.admin_list_orders(status=status, page=page)
    total_count = db.count_orders(status=status)
    text = (
        "📦 <b>Order management</b>\n\n"
        f"Filter: <b>{status or 'ALL'}</b>\n"
        f"Jami buyurtmalar: <b>{total_count}</b>\n"
        "Buyurtmani tanlang:"
    )
    await edit_or_send(callback, text, admin_orders_markup(orders, page, total_count, status))


async def show_admin_order_profile(callback: CallbackQuery, order_id: int) -> None:
    order = db.admin_get_order(order_id)
    if not order:
        await callback.answer("Buyurtma topilmadi.", show_alert=True)
        return
    text = (
        f"📦 <b>Order #{order['id']}</b>\n\n"
        f"👤 User: {order['user_name']}\n"
        f"🏪 Owner: {order['owner_name'] or '-'}\n"
        f"🔧 Asbob: {order['product_name']}\n"
        f"📅 Kun: {order['days_count']}\n"
        f"💰 Amount: {order['amount']}\n"
        f"📌 Status: <b>{order['status']}</b>\n"
        f"🕒 Sana: <b>{order['created_at']}</b>"
    )
    await edit_or_send(callback, text, admin_order_actions_markup(order))


async def show_admin_payments_panel(callback: CallbackQuery, page: int = 0, status: str = "") -> None:
    payments = db.admin_list_payments(status=status, page=page)
    total_count = db.count_payments(status=status)
    text = (
        "💳 <b>Payment management</b>\n\n"
        f"Filter: <b>{status or 'ALL'}</b>\n"
        f"Jami to'lovlar: <b>{total_count}</b>\n"
        "To'lovni tanlang:"
    )
    await edit_or_send(callback, text, admin_payments_markup(payments, page, total_count, status))


async def show_admin_payment_profile(callback: CallbackQuery, payment_id: int) -> None:
    payment = db.admin_get_payment(payment_id)
    if not payment:
        await callback.answer("To'lov topilmadi.", show_alert=True)
        return
    text = (
        f"💳 <b>Payment #{payment['id']}</b>\n\n"
        f"👤 User: {payment['full_name']}\n"
        f"💰 Amount: {payment['amount']}\n"
        f"🧾 Type: <b>{payment['payment_type']}</b>\n"
        f"💠 Provider: <b>{(payment['provider'] or '-').upper()}</b>\n"
        f"📌 Status: <b>{payment['status']}</b>\n"
        f"🕒 Sana: <b>{payment['created_at']}</b>\n"
        f"🧾 Ref: <code>{payment['reference'] or '-'}</code>\n"
        f"📝 Note: {payment['receipt_note'] or '-'}"
    )
    await edit_or_send(callback, text, admin_payment_actions_markup(payment))


async def show_admin_subscriptions_panel(callback: CallbackQuery, page: int = 0, filter_key: str = "all") -> None:
    items = db.admin_list_subscriptions(filter_key=filter_key, page=page)
    total_count = db.count_subscriptions(filter_key=filter_key)
    text = (
        "💎 <b>Subscription management</b>\n\n"
        f"Filter: <b>{filter_key.upper()}</b>\n"
        f"Jami subscriptionlar: <b>{total_count}</b>\n"
        "Subscriptionni tanlang:"
    )
    await edit_or_send(callback, text, admin_subscriptions_markup(items, page, total_count, filter_key))


async def show_admin_subscription_profile(callback: CallbackQuery, subscription_id: int) -> None:
    item = db.admin_get_subscription(subscription_id)
    if not item:
        await callback.answer("Subscription topilmadi.", show_alert=True)
        return
    text = (
        f"💎 <b>Subscription #{item['id']}</b>\n\n"
        f"👤 User: {format_public_id(item['public_id'])} {item['full_name']}\n"
        f"📞 Telefon: {item['phone']}\n"
        f"🏷 Tarif: <b>{plan_display_name(item['tariff_key'])}</b>\n"
        f"🗓 Cycle: <b>{item['billing_cycle']}</b>\n"
        f"💳 Provider: <b>{(item['provider'] or '-').upper()}</b>\n"
        f"💰 Amount: <b>{format_money(int(item['price']))} so'm</b>\n"
        f"📌 Status: <b>{item['status']}</b>\n"
        f"🔁 Auto-renew: <b>{'ON' if item['auto_renew'] else 'OFF'}</b>\n"
        f"🕒 Start: <b>{human_dt(item['started_at'])}</b>\n"
        f"⌛ Expire: <b>{human_dt(item['expires_at'])}</b>\n"
        f"🧾 Ref: <code>{item['reference'] or '-'}</code>\n"
        f"📝 Note: {item['receipt_note'] or '-'}"
    )
    await edit_or_send(callback, text, admin_subscription_actions_markup(item))


async def show_admin_analytics_panel(callback: CallbackQuery) -> None:
    analytics = db.analytics_summary()
    top_users = db.top_active_users(5)
    top_products = db.top_rented_products(5)
    users_text = "\n".join(f"• {user['full_name']} - {user['order_count']} buyurtma" for user in top_users) or "• Yo'q"
    products_text = "\n".join(f"• {item['product_name']} - {item['rent_count']} marta" for item in top_products) or "• Yo'q"
    text = (
        "📈 <b>Analytics</b>\n\n"
        f"💰 Kunlik daromad: <b>{analytics['daily_revenue']}</b>\n"
        f"📅 Haftalik daromad: <b>{analytics['weekly_revenue']}</b>\n"
        f"💳 Haftalik to'lovlar: <b>{analytics['weekly_payments']}</b>\n\n"
        f"🔥 Top userlar:\n{users_text}\n\n"
        f"🛠 Top asboblar:\n{products_text}"
    )
    await edit_or_send(callback, text, admin_back_markup())


async def show_admin_settings_panel(callback: CallbackQuery) -> None:
    settings_map = db.get_settings()
    text = "⚙️ <b>Settings</b>\n\nSozlamani tanlang:"
    await edit_or_send(callback, text, settings_markup(settings_map))


def admin_home_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="📊 Dashboard", callback_data="admin:dashboard"),
                InlineKeyboardButton(text="👥 Users", callback_data="admin:users"),
            ],
            [
                InlineKeyboardButton(text="🔧 Products", callback_data="admin:products"),
                InlineKeyboardButton(text="📦 Orders", callback_data="admin:orders"),
            ],
            [
                InlineKeyboardButton(text="💎 Subscriptions", callback_data="admin:subscriptions"),
                InlineKeyboardButton(text="💳 Payments", callback_data="admin:payments"),
            ],
            [
                InlineKeyboardButton(text="📈 Analytics", callback_data="admin:analytics"),
                InlineKeyboardButton(text="⚙️ Settings", callback_data="admin:settings"),
            ],
        ]
    )


def render_subscription_home_text(summary: sqlite3.Row) -> str:
    plan_key = summary["subscription_key"] or "basic"
    cycle_raw = summary["subscription_cycle"] or "-"
    cycle = SUBSCRIPTION_CYCLE_META.get(cycle_raw, {}).get("label", cycle_raw)
    expires_at = human_dt(summary["subscription_expires_at"])
    status_badge = subscription_status_badge(summary["subscription_status"])
    promo = ""
    if plan_key == "basic":
        promo = (
            "\n\n🚀 <b>Pro yoki VIP ga o'ting</b>\n"
            "Instant tasdiqlash, ko'proq e'lon, featured joylashuv va kuchli support oling."
        )
    return (
        "💎 <b>RentBox Subscription</b>\n\n"
        f"🏷 Joriy tarif: <b>{plan_display_name(plan_key)}</b> ({summary['tariff']})\n"
        f"📌 Status: <b>{status_badge}</b>\n"
        f"🗓 Cycle: <b>{cycle}</b>\n"
        f"⌛ Tugash vaqti: <b>{expires_at}</b>\n"
        f"🔁 Auto-renew: <b>{'ON' if summary['subscription_auto_renew'] else 'OFF'}</b>"
        f"{promo}"
    )


def render_subscription_history_text(items: list[sqlite3.Row]) -> str:
    if not items:
        return "🧾 Subscription tarixi hozircha yo'q."
    lines = ["🧾 <b>Subscription tarixi</b>", ""]
    for item in items:
        lines.append(
            f"• #{item['id']} {plan_display_name(item['tariff_key'])} / {item['billing_cycle']} / "
            f"{item['status']} / {format_money(int(item['price']))} so'm"
        )
    return "\n".join(lines)


def subscription_approved_text(subscription: sqlite3.Row, payment_method: str, renewal: bool = False) -> str:
    plan_key = subscription["tariff_key"]
    prefix = "🎉 Tabriklaymiz! Sizning subscriptioningiz yangilandi ✅" if renewal else "🎉 Tabriklaymiz! Sizning subscriptioningiz faollashtirildi ✅"
    features = "\n".join(f"  - {feature}" for feature in SUBSCRIPTION_CATALOG.get(plan_key, SUBSCRIPTION_CATALOG["pro"])["features"])
    return (
        f"{prefix}\n"
        f"💎 Tarif: <b>{plan_display_name(plan_key)}</b>\n"
        f"💎 Siz endi:\n{features}\n"
        f"📅 Subscription muddati: <b>{human_dt(subscription['expires_at'])}</b>\n"
        f"💳 To'lov: <b>{payment_method}</b> orqali tasdiqlangan"
    )


def subscription_rejected_text() -> str:
    return (
        "❌ Subscription tasdiqlanmadi\n"
        "💳 To'lov muvaffaqiyatsiz bo'ldi yoki admin rad etdi\n"
        "📌 Iltimos, qayta urinib ko'ring yoki admin bilan bog'laning"
    )


def subscription_expired_text() -> str:
    return (
        "⌛ Subscription muddati tugadi\n"
        "💎 Premium imkoniyatlar to'xtatildi\n"
        "📌 Qayta aktivlashtirish uchun obuna bo'limiga o'ting"
    )


async def show_admin_search_results(message: Message, target: str, query: str) -> None:
    if target == "users":
        items = db.search_admin_users(query)
        await message.answer(
            f"🔎 <b>User search</b>\nSo'rov: <code>{query}</code>\nNatija: <b>{len(items)}</b>",
            reply_markup=admin_users_markup(items, 0, len(items)),
        )
        return
    if target == "products":
        items = db.search_admin_products(query)
        await message.answer(
            f"🔎 <b>Product search</b>\nSo'rov: <code>{query}</code>\nNatija: <b>{len(items)}</b>",
            reply_markup=admin_products_markup(items, 0, len(items), ""),
        )
        return
    if target == "orders":
        items = db.search_admin_orders(query)
        await message.answer(
            f"🔎 <b>Order search</b>\nSo'rov: <code>{query}</code>\nNatija: <b>{len(items)}</b>",
            reply_markup=admin_orders_markup(items, 0, len(items), ""),
        )
        return
    items = db.search_admin_payments(query)
    await message.answer(
        f"🔎 <b>Payment search</b>\nSo'rov: <code>{query}</code>\nNatija: <b>{len(items)}</b>",
        reply_markup=admin_payments_markup(items, 0, len(items), ""),
    )


async def send_subscription_request_notification(bot: Bot, payment_id: int) -> None:
    payment = db.admin_get_payment(payment_id)
    if not payment or payment["payment_type"] != "SUBSCRIPTION" or not payment["subscription_id"]:
        return
    subscription = db.get_subscription(int(payment["subscription_id"]))
    user = db.get_user(int(payment["user_telegram_id"]))
    if not subscription or not user:
        return
    username = f"@{user['username']}" if user["username"] else f"<code>{user['telegram_id']}</code>"
    text = (
        "🆕 <b>Yangi subscription so'rovi</b>\n\n"
        f"👤 User: {username} (#ID: {format_public_id(user['public_id'])})\n"
        f"💎 Subscription turi: <b>{plan_display_name(subscription['tariff_key'])}</b>\n"
        f"💳 To'lov usuli: <b>{PAYMENT_PROVIDER_LABELS.get((payment['provider'] or '').lower(), (payment['provider'] or 'Manual').title())}</b>\n"
        f"📅 So'rov sanasi: <b>{human_dt(payment['created_at'])}</b>"
    )
    await notify_admins_with_markup(bot, text, admin_subscription_request_markup(payment))


async def notify_subscription_status_change(
    bot: Bot,
    payment: sqlite3.Row,
    status: str,
    reason: Optional[str] = None,
) -> None:
    if payment["payment_type"] != "SUBSCRIPTION" or not payment["subscription_id"]:
        return
    subscription = db.get_subscription(int(payment["subscription_id"]))
    user = db.get_user(int(payment["user_telegram_id"]))
    if not subscription or not user:
        return
    payment_method = PAYMENT_PROVIDER_LABELS.get((payment["provider"] or "").lower(), (payment["provider"] or "Manual").title())
    if status == "approved":
        renewal = db.has_prior_paid_subscription(int(payment["user_telegram_id"]), int(subscription["id"]))
        await bot.send_message(
            payment["user_telegram_id"],
            subscription_approved_text(subscription, payment_method, renewal=renewal),
            reply_markup=subscription_success_markup(),
        )
        username = f"@{user['username']}" if user["username"] else f"<code>{user['telegram_id']}</code>"
        await notify_admins(
            bot,
            f"✅ User {username} (#ID: {format_public_id(user['public_id'])}) subscription faollashtirildi",
        )
        return
    if status == "rejected":
        text = subscription_rejected_text()
        if reason:
            text += f"\n📝 Sabab: {reason}"
        await bot.send_message(
            payment["user_telegram_id"],
            text,
            reply_markup=subscription_failure_markup(int(payment["id"])),
        )


async def cancel_current_flow(message: Message, state: FSMContext) -> None:
    await state.clear()
    user = require_user(message)
    if user:
        if user["is_admin"]:
            await message.answer("❌ Jarayon bekor qilindi. Admin panelga qaytdingiz.", reply_markup=admin_keyboard())
            return
        await message.answer("❌ Jarayon bekor qilindi.", reply_markup=main_menu_keyboard(user))
        return
    await message.answer(
        "❌ Ro'yxatdan o'tish bekor qilindi. Qayta boshlash uchun /start bosing.",
        reply_markup=ReplyKeyboardRemove(),
    )

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, bot: Bot) -> None:
    if not await ensure_channel_subscription(message, state, bot):
        return
    user = require_user(message)
    if user:
        await state.clear()
        if user["is_admin"]:
            await send_visual_feedback(message, "admin")
            await message.answer("⚙️ Admin boshqaruvi.", reply_markup=admin_keyboard())
            await open_admin_home(message)
            return
        await message.answer(
            "👋 <b>Assalomu alaykum!</b>\n\nPastdagi menyudan kerakli bo'limni tanlang.",
            reply_markup=main_menu_keyboard(user),
        )
        return
    await prompt_registration(message, state)


@router.message(F.text.in_({BTN_MENU, "Menu"}))
async def return_menu(message: Message, state: FSMContext, bot: Bot) -> None:
    if not await ensure_channel_subscription(message, state, bot):
        return
    user = require_user(message)
    if user:
        await state.clear()
        if user["is_admin"]:
            await message.answer("⚙️ Admin panel.", reply_markup=admin_keyboard())
            await open_admin_home(message)
            return
        await message.answer("🏠 Asosiy menyu.", reply_markup=main_menu_keyboard(user))
        return
    await prompt_registration(message, state)


@router.message(Command("myid"))
async def my_id_command(message: Message) -> None:
    await show_user_id(message)


@router.message(F.text == "\U0001F194 Mening ID")
async def my_id_button(message: Message) -> None:
    await show_user_id(message)


async def show_user_id(message: Message) -> None:
    user = require_user(message)
    if not user:
        await message.answer("Avval ro'yxatdan o'ting.")
        return
    await message.answer(
        f"🏷 Sizning RentBox ID raqamingiz: <b>{format_public_id(user['public_id'])}</b>\n"
        f"🆔 Telegram ID: <code>{user['telegram_id']}</code>"
    )


@router.message(F.text == BTN_CANCEL)
async def cancel_action(message: Message, state: FSMContext) -> None:
    await cancel_current_flow(message, state)


@router.message(F.text.in_({BTN_ADMIN_DASHBOARD, BTN_ADMIN_USERS, BTN_ADMIN_PRODUCTS, BTN_ADMIN_ORDERS, BTN_ADMIN_PAYMENTS, BTN_ADMIN_ANALYTICS, BTN_ADMIN_SETTINGS}))
async def admin_text_shortcuts(message: Message, state: FSMContext) -> None:
    user = require_user(message)
    if not is_admin_user(user):
        await message.answer("Admin huquqi yo'q.")
        return
    await state.clear()
    if message.text == BTN_ADMIN_DASHBOARD:
        await show_admin_dashboard(message)
        return
    if message.text == BTN_ADMIN_USERS:
        await message.answer(
            "👥 <b>User management</b>\n\nUserni tanlang:",
            reply_markup=admin_users_markup(db.admin_list_users(), 0, db.count_users()),
        )
        return
    if message.text == BTN_ADMIN_PRODUCTS:
        await message.answer(
            "🔧 <b>Product management</b>\n\nFilter: <b>ALL</b>\nJami mahsulotlar: "
            f"<b>{db.count_products()}</b>\nMahsulotni tanlang:",
            reply_markup=admin_products_markup(db.admin_list_products(), 0, db.count_products(), ""),
        )
        return
    if message.text == BTN_ADMIN_ORDERS:
        await message.answer(
            "📦 <b>Order management</b>\n\nFilter: <b>ALL</b>\nJami buyurtmalar: "
            f"<b>{db.count_orders()}</b>\nBuyurtmani tanlang:",
            reply_markup=admin_orders_markup(db.admin_list_orders(), 0, db.count_orders(), ""),
        )
        return
    if message.text == BTN_ADMIN_PAYMENTS:
        await message.answer(
            "💳 <b>Payment management</b>\n\nFilter: <b>ALL</b>\nJami to'lovlar: "
            f"<b>{db.count_payments()}</b>\nTo'lovni tanlang:",
            reply_markup=admin_payments_markup(db.admin_list_payments(), 0, db.count_payments(), ""),
        )
        return
    if message.text == BTN_ADMIN_ANALYTICS:
        await message.answer(
            "📈 Analytics bo'limi:",
            reply_markup=admin_home_inline(),
        )
        return
    await message.answer(
        "⚙️ <b>Settings</b>\n\nSozlamani tanlang:",
        reply_markup=settings_markup(db.get_settings()),
    )


@router.message(AdminSettingsState.waiting_for_value)
async def admin_setting_value_handler(message: Message, state: FSMContext) -> None:
    user = require_user(message)
    if not is_admin_user(user):
        await message.answer("Admin huquqi yo'q.")
        return
    data = await state.get_data()
    setting_key = data.get("setting_key")
    if not setting_key:
        await state.clear()
        await open_admin_home(message)
        return
    db.update_setting(setting_key, (message.text or "").strip())
    await state.clear()
    await message.answer("✅ Sozlama yangilandi.", reply_markup=ReplyKeyboardRemove())
    await message.answer(
        "⚙️ <b>Settings</b>\n\nSozlamani tanlang:",
        reply_markup=settings_markup(db.get_settings()),
    )


@router.message(AdminSearchState.waiting_for_query)
async def admin_search_value_handler(message: Message, state: FSMContext) -> None:
    user = require_user(message)
    if not is_admin_user(user):
        await message.answer("Admin huquqi yo'q.")
        return
    data = await state.get_data()
    target = data.get("search_target")
    query = (message.text or "").strip()
    if not target or not query:
        await message.answer("❌ So'rov bo'sh bo'lmasin.")
        return
    await state.clear()
    await show_admin_search_results(message, target, query)


@router.callback_query(F.data == "admin:home")
async def admin_home_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    await open_admin_home(callback)


@router.callback_query(F.data == "check_subscription")
async def check_subscription_callback(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    if not await verify_subscription(bot, callback.from_user.id):
        await callback.message.answer(
            "❌ Hali kanalga obuna aniqlanmadi.\n\n"
            "1. Kanalga kirib obuna bo'ling\n"
            "2. 1-2 soniya kuting\n"
            "3. Keyin yana <b>Tekshirish</b> tugmasini bosing\n\n"
            "Agar muammo davom etsa, bot kanalda admin bo'lishi kerak.",
            reply_markup=channel_subscription_keyboard(),
        )
        await callback.answer("Obuna hali aniqlanmadi.", show_alert=True)
        return
    user = db.get_user(callback.from_user.id)
    await state.clear()
    await callback.answer("✅ Obuna tasdiqlandi.")
    if user:
        if user["is_admin"]:
            await callback.message.answer("⚙️ Admin boshqaruvi.", reply_markup=admin_keyboard())
            await open_admin_home(callback.message)
            return
        await callback.message.answer(
            "✅ Obuna tasdiqlandi. Endi botdan foydalanishingiz mumkin.",
            reply_markup=main_menu_keyboard(user),
        )
        return
    await prompt_registration(callback.message, state)


@router.callback_query(F.data == "admin:noop")
async def admin_noop_callback(callback: CallbackQuery) -> None:
    await callback.answer()


@router.callback_query(F.data.startswith("admin:search:"))
async def admin_search_pick_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    target = callback.data.split(":")[2]
    prompt_map = {
        "users": "👥 User qidirish uchun ism, username, telefon, Telegram ID yoki RentBox ID (#12 / 12) yuboring.",
        "products": "🔧 Mahsulot yoki owner bo'yicha qidirish uchun matn yuboring.",
        "orders": "📦 Order ID, user yoki product nomini yuboring.",
        "payments": "💳 Payment ID, user yoki amount yuboring.",
    }
    await state.set_state(AdminSearchState.waiting_for_query)
    await state.update_data(search_target=target)
    await callback.message.answer(prompt_map[target], reply_markup=cancel_keyboard())
    await callback.answer()


@router.callback_query(F.data == "admin:dashboard")
async def admin_dashboard_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    await show_admin_dashboard(callback)


@router.callback_query(F.data == "admin:users")
async def admin_users_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    await show_admin_users_panel(callback)


@router.callback_query(F.data.startswith("admin:userspage:"))
async def admin_users_page_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    page = int(callback.data.split(":")[2])
    await show_admin_users_panel(callback, page=page)


@router.callback_query(F.data.startswith("admin:user:"))
async def admin_user_profile_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    telegram_id = int(callback.data.split(":")[2])
    await show_admin_user_profile(callback, telegram_id)


@router.callback_query(F.data.startswith("admin:userban:"))
async def admin_user_ban_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    telegram_id = int(callback.data.split(":")[2])
    profile = db.admin_get_user_profile(telegram_id)
    if not profile:
        await callback.answer("User topilmadi.", show_alert=True)
        return
    db.admin_update_user_ban(telegram_id, not bool(profile["is_banned"]))
    await show_admin_user_profile(callback, telegram_id)


@router.callback_query(F.data.startswith("admin:usertariff:"))
async def admin_user_tariff_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    telegram_id = int(callback.data.split(":")[2])
    profile = db.admin_get_user_profile(telegram_id)
    if not profile:
        await callback.answer("User topilmadi.", show_alert=True)
        return
    new_tariff = "FREE" if profile["tariff"] == "PRO" else "PRO"
    db.admin_update_user_tariff(telegram_id, new_tariff)
    await show_admin_user_profile(callback, telegram_id)


@router.callback_query(F.data.startswith("admin:userrole:"))
async def admin_user_role_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    _, _, raw_user_id, role = callback.data.split(":")
    db.admin_update_user_role(int(raw_user_id), role)
    await show_admin_user_profile(callback, int(raw_user_id))


@router.callback_query(F.data == "admin:products")
async def admin_products_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    await show_admin_products_panel(callback)


@router.callback_query(F.data.startswith("admin:productsfilter:"))
async def admin_products_filter_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    _, _, status, raw_page = callback.data.split(":")
    await show_admin_products_panel(callback, page=int(raw_page), status="" if status == "all" else status)


@router.callback_query(F.data.startswith("admin:productspage:"))
async def admin_products_page_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    _, _, status, raw_page = callback.data.split(":")
    await show_admin_products_panel(callback, page=int(raw_page), status="" if status == "all" else status)


@router.callback_query(F.data.startswith("admin:product:"))
async def admin_product_profile_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    ad_id = int(callback.data.split(":")[2])
    await show_admin_product_profile(callback, ad_id)


@router.callback_query(F.data.startswith("admin:productstatus:"))
async def admin_product_status_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    ad_id = int(callback.data.split(":")[2])
    product = db.admin_get_product(ad_id)
    if not product:
        await callback.answer("Mahsulot topilmadi.", show_alert=True)
        return
    new_status = "ACTIVE" if product["status"] != "ACTIVE" else "INACTIVE"
    db.admin_update_product_status(ad_id, new_status)
    await show_admin_product_profile(callback, ad_id)


@router.callback_query(F.data.startswith("admin:productfeature:"))
async def admin_product_feature_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    ad_id = int(callback.data.split(":")[2])
    db.admin_toggle_featured(ad_id)
    await show_admin_product_profile(callback, ad_id)


@router.callback_query(F.data.startswith("admin:productdelete:"))
async def admin_product_delete_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    ad_id = int(callback.data.split(":")[2])
    db.admin_soft_delete_product(ad_id)
    await show_admin_products_panel(callback)


@router.callback_query(F.data == "admin:orders")
async def admin_orders_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    await show_admin_orders_panel(callback)


@router.callback_query(F.data.startswith("admin:ordersfilter:"))
async def admin_orders_filter_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    _, _, status, raw_page = callback.data.split(":")
    await show_admin_orders_panel(callback, page=int(raw_page), status="" if status == "all" else status)


@router.callback_query(F.data.startswith("admin:orderspage:"))
async def admin_orders_page_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    _, _, status, raw_page = callback.data.split(":")
    await show_admin_orders_panel(callback, page=int(raw_page), status="" if status == "all" else status)


@router.callback_query(F.data.startswith("admin:order:"))
async def admin_order_profile_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    order_id = int(callback.data.split(":")[2])
    await show_admin_order_profile(callback, order_id)


@router.callback_query(F.data.startswith("admin:orderstatus:"))
async def admin_order_status_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    _, _, raw_order_id, status = callback.data.split(":")
    db.admin_update_order_status(int(raw_order_id), status)
    await show_admin_order_profile(callback, int(raw_order_id))


@router.callback_query(F.data == "admin:payments")
async def admin_payments_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    await show_admin_payments_panel(callback)


@router.callback_query(F.data == "admin:subscriptions")
async def admin_subscriptions_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    await show_admin_subscriptions_panel(callback)


@router.callback_query(F.data.startswith("admin:subsfilter:"))
async def admin_subscriptions_filter_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    _, _, filter_key, raw_page = callback.data.split(":")
    await show_admin_subscriptions_panel(callback, page=int(raw_page), filter_key=filter_key)


@router.callback_query(F.data.startswith("admin:subspage:"))
async def admin_subscriptions_page_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    _, _, filter_key, raw_page = callback.data.split(":")
    await show_admin_subscriptions_panel(callback, page=int(raw_page), filter_key=filter_key)


@router.callback_query(F.data.startswith("admin:sub:"))
async def admin_subscription_profile_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    subscription_id = int(callback.data.split(":")[2])
    await show_admin_subscription_profile(callback, subscription_id)


@router.callback_query(F.data.startswith("admin:substatus:"))
async def admin_subscription_status_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    _, _, raw_subscription_id, status = callback.data.split(":")
    subscription_id = int(raw_subscription_id)
    if status == "active":
        db.activate_subscription(subscription_id, source="admin")
    elif status == "expired":
        with db.connect() as conn:
            subscription = conn.execute("SELECT * FROM subscriptions WHERE id = ?", (subscription_id,)).fetchone()
            if subscription:
                conn.execute(
                    "UPDATE subscriptions SET status = 'expired', is_current = 0, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (subscription_id,),
                )
                conn.execute(
                    """
                    UPDATE users
                    SET tariff = 'FREE', subscription_key = 'basic', subscription_status = 'expired',
                        subscription_cycle = NULL, subscription_expires_at = CURRENT_TIMESTAMP, subscription_auto_renew = 0
                    WHERE telegram_id = ?
                    """,
                    (subscription["user_telegram_id"],),
                )
    elif status == "rejected":
        db.reject_subscription(subscription_id, "Admin rejected")
    await show_admin_subscription_profile(callback, subscription_id)


@router.callback_query(F.data.startswith("admin:paymentsfilter:"))
async def admin_payments_filter_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    _, _, status, raw_page = callback.data.split(":")
    await show_admin_payments_panel(callback, page=int(raw_page), status="" if status == "all" else status)


@router.callback_query(F.data.startswith("admin:paymentspage:"))
async def admin_payments_page_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    _, _, status, raw_page = callback.data.split(":")
    await show_admin_payments_panel(callback, page=int(raw_page), status="" if status == "all" else status)


@router.callback_query(F.data.startswith("admin:payment:"))
async def admin_payment_profile_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    payment_id = int(callback.data.split(":")[2])
    await show_admin_payment_profile(callback, payment_id)


@router.callback_query(F.data.startswith("admin:paymentstatus:"))
async def admin_payment_status_callback(callback: CallbackQuery, bot: Bot) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    _, _, raw_payment_id, status = callback.data.split(":")
    payment_id = int(raw_payment_id)
    payment = db.admin_update_payment_status(payment_id, status)
    if payment and payment["payment_type"] == "SUBSCRIPTION" and payment["subscription_id"]:
        try:
            await notify_subscription_status_change(
                bot,
                payment,
                status,
                payment["failure_reason"] if status == "rejected" else None,
            )
        except Exception as exc:  # noqa: BLE001
            logging.warning("Subscription payment status notify failed for %s: %s", payment["user_telegram_id"], exc)
    await show_admin_payment_profile(callback, payment_id)


@router.callback_query(F.data == "admin:analytics")
async def admin_analytics_callback(callback: CallbackQuery) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    await show_admin_analytics_panel(callback)


@router.callback_query(F.data == "admin:settings")
async def admin_settings_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    await state.clear()
    await show_admin_settings_panel(callback)


@router.callback_query(F.data.startswith("admin:setting:"))
async def admin_setting_pick_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not require_admin_row(callback.from_user.id):
        await callback.answer("Admin huquqi yo'q.", show_alert=True)
        return
    setting_key = callback.data.split(":")[2]
    await state.set_state(AdminSettingsState.waiting_for_value)
    await state.update_data(setting_key=setting_key)
    await callback.message.answer(
        f"⚙️ `{setting_key}` uchun yangi qiymatni yuboring.",
        reply_markup=cancel_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "go_menu")
async def return_menu_callback(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    if not await is_user_subscribed(bot, callback.from_user.id):
        await state.clear()
        await callback.message.answer(
            "❗ <b>Botdan foydalanish uchun kanalga obuna bo'ling</b>\n\n"
            "Obuna bo'lgach, <b>Tekshirish</b> tugmasini bosing.",
            reply_markup=channel_subscription_keyboard(),
        )
        await callback.answer()
        return
    user = db.get_user(callback.from_user.id)
    if user:
        await state.clear()
        if user["is_admin"]:
            await callback.message.answer("⚙️ Admin panel.", reply_markup=admin_keyboard())
            await callback.message.answer("Inline admin menyu:", reply_markup=admin_home_inline())
            await callback.answer()
            return
        await send_menu(callback, "🏠 Asosiy menyu.")
        return
    await state.clear()
    await callback.message.answer(
        "Botdan foydalanish uchun avval ro'yxatdan o'ting.",
        reply_markup=contact_keyboard(),
    )
    await state.set_state(RegistrationState.waiting_for_phone)
    await callback.answer()


@router.message(F.text == "Ro'yxatdan o'tish")
async def register_start(message: Message, state: FSMContext, bot: Bot) -> None:
    if not await ensure_channel_subscription(message, state, bot):
        return
    user = require_user(message)
    if user:
        await message.answer(
            "Siz allaqachon ro'yxatdan o'tgansiz.",
            reply_markup=main_menu_keyboard(user),
        )
        return
    await prompt_registration(message, state)


@router.message(RegistrationState.waiting_for_phone, F.contact)
async def register_phone_contact(message: Message, state: FSMContext) -> None:
    await state.update_data(phone=message.contact.phone_number)
    await state.set_state(RegistrationState.waiting_for_name)
    await message.answer(
        "✅ Telefon qabul qilindi!\n\n📝 Endi to'liq ismingizni kiriting (F.I.Sh):",
        reply_markup=cancel_keyboard(),
    )


@router.message(RegistrationState.waiting_for_phone)
async def register_phone_text(message: Message, state: FSMContext) -> None:
    phone = (message.text or "").strip()
    if len(phone) < 9:
        await message.answer("❌ Telefon raqam noto'g'ri. Qayta kiriting.")
        return
    await state.update_data(phone=phone)
    await state.set_state(RegistrationState.waiting_for_name)
    await message.answer(
        "✅ Telefon qabul qilindi!\n\n📝 Endi to'liq ismingizni kiriting (F.I.Sh):",
        reply_markup=cancel_keyboard(),
    )


@router.message(RegistrationState.waiting_for_name)
async def register_name(message: Message, state: FSMContext) -> None:
    full_name = (message.text or "").strip()
    if len(full_name) < 3:
        await message.answer("❌ F.I.Sh juda qisqa. Qayta kiriting.")
        return
    data = await state.get_data()
    is_admin = message.from_user.id in admin_ids_from_env()
    db.upsert_user(
        telegram_id=message.from_user.id,
        full_name=full_name,
        phone=data["phone"],
        username=message.from_user.username,
        is_admin=is_admin,
    )
    user = db.get_user(message.from_user.id)
    await state.clear()
    if user and user["is_admin"]:
        await send_visual_feedback(message, "admin")
        await message.answer(
            "🎉 <b>Ro'yxatdan muvaffaqiyatli o'tdingiz!</b>\n\n"
            f"🏷 RentBox ID: <b>{format_public_id(user['public_id'])}</b>\n"
            f"👤 Ism: <b>{full_name}</b>\n"
            f"📱 Telefon: <b>{data['phone']}</b>\n\n"
            "Siz uchun admin panel ochildi.",
            reply_markup=admin_keyboard(),
        )
        await open_admin_home(message)
        await send_visual_feedback(message, "registration_success")
        return
    await message.answer(
        "🎉 <b>Ro'yxatdan muvaffaqiyatli o'tdingiz!</b>\n\n"
        f"🏷 RentBox ID: <b>{format_public_id(user['public_id'])}</b>\n"
        f"👤 Ism: <b>{full_name}</b>\n"
        f"📱 Telefon: <b>{data['phone']}</b>\n\n"
        "Pastdagi menyudan kerakli bo'limni tanlang.",
        reply_markup=main_menu_keyboard(user),
    )
    await send_visual_feedback(message, "registration_success")


@router.message(F.text.in_({BTN_CREATE_AD, "E'lon berish"}))
async def ad_start(message: Message, state: FSMContext) -> None:
    if not require_user(message):
        await message.answer("Avval ro'yxatdan o'ting.")
        return
    await state.clear()
    await state.set_state(AdState.waiting_for_name)
    await message.answer(
        "📣 <b>E'lon berish</b>\n\n1️⃣ Mahsulot / xizmat nomini kiriting:",
        reply_markup=cancel_keyboard(),
    )


@router.message(AdState.waiting_for_name)
async def ad_name(message: Message, state: FSMContext) -> None:
    await state.update_data(product_name=(message.text or "").strip())
    await state.set_state(AdState.waiting_for_info)
    await message.answer(
        "2️⃣ Mahsulot haqida <b>batafsil ma'lumot</b> kiriting:",
        reply_markup=cancel_keyboard(),
    )


@router.message(AdState.waiting_for_info)
async def ad_info(message: Message, state: FSMContext) -> None:
    await state.update_data(product_info=(message.text or "").strip())
    await state.set_state(AdState.waiting_for_price)
    await message.answer(
        "3️⃣ <b>Narxini kiriting</b> (masalan: 150 000 so'm yoki Kelishiladi):",
        reply_markup=cancel_keyboard(),
    )


@router.message(AdState.waiting_for_price)
async def ad_price(message: Message, state: FSMContext) -> None:
    await state.update_data(product_price=(message.text or "").strip())
    await state.set_state(AdState.waiting_for_condition)
    await message.answer(
        "4️⃣ Mahsulot holatini tanlang:",
        reply_markup=condition_keyboard(),
    )


@router.message(AdState.waiting_for_condition)
async def ad_condition(message: Message, state: FSMContext) -> None:
    await state.update_data(product_condition=(message.text or "").strip())
    await state.set_state(AdState.waiting_for_owner)
    await message.answer(
        "5️⃣ <b>Egasi haqida ma'lumot kiriting</b>\n"
        "(ism, telefon raqam yoki manzil):",
        reply_markup=cancel_keyboard(),
    )


@router.message(AdState.waiting_for_owner)
async def ad_owner(message: Message, state: FSMContext) -> None:
    owner_info = (message.text or "").strip()
    await state.update_data(owner_info=owner_info, media_items=[])
    await state.set_state(AdState.waiting_for_media)
    await message.answer(
        "6️⃣ <b>Mahsulot media fayllarini yuboring</b>\n"
        "Foto yoki video yuborishingiz mumkin. 5 tagacha media qabul qilinadi.\n\n"
        f"Tayyor bo'lsangiz <b>{BTN_FINISH_MEDIA}</b>, media qo'shmasangiz <b>{BTN_SKIP_MEDIA}</b> bosing.",
        reply_markup=media_upload_keyboard(),
    )


@router.message(AdState.waiting_for_media, F.photo)
async def ad_media_photo(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    media_items = list(data.get("media_items", []))
    if len(media_items) >= 5:
        await message.answer("⚠️ Ko'pi bilan 5 ta media yuborish mumkin. Endi Yakunlash bosing.")
        return
    media_items.append({"type": "photo", "file_id": message.photo[-1].file_id})
    await state.update_data(media_items=media_items)
    await message.answer(
        f"✅ Foto qo'shildi. Hozircha <b>{len(media_items)}</b> ta media yig'ildi.",
        reply_markup=media_upload_keyboard(),
    )


@router.message(AdState.waiting_for_media, F.video)
async def ad_media_video(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    media_items = list(data.get("media_items", []))
    if len(media_items) >= 5:
        await message.answer("⚠️ Ko'pi bilan 5 ta media yuborish mumkin. Endi Yakunlash bosing.")
        return
    media_items.append({"type": "video", "file_id": message.video.file_id})
    await state.update_data(media_items=media_items)
    await message.answer(
        f"✅ Video qo'shildi. Hozircha <b>{len(media_items)}</b> ta media yig'ildi.",
        reply_markup=media_upload_keyboard(),
    )


@router.message(AdState.waiting_for_media, F.document)
async def ad_media_document(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    media_items = list(data.get("media_items", []))
    if len(media_items) >= 5:
        await message.answer("⚠️ Ko'pi bilan 5 ta media yuborish mumkin. Endi Yakunlash bosing.")
        return
    media_items.append({"type": "document", "file_id": message.document.file_id})
    await state.update_data(media_items=media_items)
    await message.answer(
        f"✅ Fayl qo'shildi. Hozircha <b>{len(media_items)}</b> ta media yig'ildi.",
        reply_markup=media_upload_keyboard(),
    )


@router.message(AdState.waiting_for_media, F.text == BTN_SKIP_MEDIA)
async def ad_media_skip(message: Message, state: FSMContext) -> None:
    await finalize_ad_creation(message, state, [])


@router.message(AdState.waiting_for_media, F.text == BTN_FINISH_MEDIA)
async def ad_media_finish(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    await finalize_ad_creation(message, state, list(data.get("media_items", [])))


@router.message(AdState.waiting_for_media)
async def ad_media_invalid(message: Message) -> None:
    await message.answer(
        "🖼 Foto, video yoki fayl yuboring. Yoki Yakunlash / O'tkazib yuborish tugmasidan foydalaning.",
        reply_markup=media_upload_keyboard(),
    )


@router.message(F.text.in_({BTN_MY_ADS, "E'lonlarim"}))
async def my_ads(message: Message) -> None:
    if not require_user(message):
        await message.answer("Avval ro'yxatdan o'ting.")
        return
    ads = db.get_ads_by_owner(message.from_user.id)
    if not ads:
        await message.answer("Sizda hozircha e'lonlar yo'q.")
        return
    await send_visual_feedback(message, "list")
    for ad in ads:
        await message.answer(format_ad(ad))

@router.message(F.text.in_({BTN_ORDER, "Buyurtma berish"}))
async def order_start(message: Message, state: FSMContext) -> None:
    if not require_user(message):
        await message.answer("Avval ro'yxatdan o'ting.")
        return
    await state.clear()
    await state.set_state(OrderSearchState.waiting_for_query)
    await message.answer("🔎 Mahsulot nomini yozing.", reply_markup=cancel_keyboard())


@router.message(OrderSearchState.waiting_for_query)
async def order_search(message: Message, state: FSMContext) -> None:
    query = (message.text or "").strip()
    total_count = db.count_search_ads(query)
    if not total_count:
        await message.answer("❌ Mahsulot topilmadi. Boshqa nom kiriting yoki Menu bosing.")
        return
    await state.update_data(search_query=query, search_page=0)
    await show_search_results(message, state, page=0)


@router.callback_query(F.data.startswith("search:page:"))
async def search_page_callback(callback: CallbackQuery, state: FSMContext) -> None:
    if not db.get_user(callback.from_user.id):
        await callback.answer("Avval ro'yxatdan o'ting.", show_alert=True)
        return
    page = int(callback.data.split(":")[2])
    await show_search_results(callback, state, page=page)


@router.callback_query(F.data.startswith("search:detail:"))
async def search_detail_callback(callback: CallbackQuery, state: FSMContext) -> None:
    _, _, raw_ad_id, raw_page = callback.data.split(":")
    await show_product_details(callback, state, int(raw_ad_id), int(raw_page))


@router.callback_query(F.data.startswith("search:inactive:"))
async def search_inactive_callback(callback: CallbackQuery) -> None:
    await callback.answer("Hoziroq mavjud emas.", show_alert=True)


@router.callback_query(F.data.startswith("search:back:"))
async def search_back_to_results_callback(callback: CallbackQuery, state: FSMContext) -> None:
    page = int(callback.data.split(":")[2])
    await show_search_results(callback, state, page=page)


@router.callback_query(F.data.startswith("search:fav:"))
async def search_favorite_callback(callback: CallbackQuery, state: FSMContext) -> None:
    _, _, raw_ad_id, raw_page = callback.data.split(":")
    ad_id = int(raw_ad_id)
    page = int(raw_page)
    ad = db.get_product_details(ad_id, callback.from_user.id)
    if not ad:
        await callback.answer("Mahsulot topilmadi.", show_alert=True)
        return
    is_now_favorite = db.toggle_favorite(callback.from_user.id, ad_id)
    updated = db.get_product_details(ad_id, callback.from_user.id)
    await edit_or_send(
        callback,
        ("⭐ Favoritesga qo'shildi." if is_now_favorite else "🗑 Favoritesdan olindi.") + "\n\n" + format_product_details(updated),
        product_details_markup(updated, page),
    )


@router.callback_query(F.data == "search:cancel")
async def search_cancel_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await send_menu(callback, "❌ Qidiruv bekor qilindi.")


@router.callback_query(F.data == "order_no")
async def order_no(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await send_visual_feedback(callback.message, "order_no")
    await send_menu(callback, "❌ Buyurtma bekor qilindi.")


@router.callback_query(F.data.startswith("order_yes:"))
async def order_yes(callback: CallbackQuery, state: FSMContext) -> None:
    ad_id = int(callback.data.split(":")[1])
    ad = db.get_ad(ad_id)
    if not ad:
        await callback.answer("E'lon topilmadi.", show_alert=True)
        return
    if (ad["status"] or "ACTIVE").upper() != "ACTIVE":
        await callback.answer("Hoziroq mavjud emas.", show_alert=True)
        return
    await state.set_state(OrderPaymentState.waiting_for_receipt)
    await state.update_data(ad_id=ad_id)
    await send_visual_feedback(callback.message, "order_yes")
    await send_visual_feedback(callback.message, "payment")
    await callback.message.answer(
        "💳 To'lov uchun karta:\n"
        f"<code>{CARD_NUMBER}</code>\n\n"
        "💸 Chek sifatida rasm yoki matn yuboring.",
        reply_markup=cancel_keyboard(),
    )
    await callback.answer()


@router.message(OrderPaymentState.waiting_for_receipt, F.photo)
async def order_receipt_photo(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    ad = db.get_ad(data["ad_id"])
    amount = parse_amount(ad["product_price"]) if ad else 0
    owner_id = int(ad["owner_telegram_id"]) if ad else None
    order_id = db.create_order(
        user_telegram_id=message.from_user.id,
        ad_id=data["ad_id"],
        receipt_file_id=message.photo[-1].file_id,
        receipt_note=message.caption,
        owner_telegram_id=owner_id,
        amount=amount,
    )
    db.create_payment(
        user_telegram_id=message.from_user.id,
        amount=amount,
        payment_type="ORDER",
        receipt_file_id=message.photo[-1].file_id,
        receipt_note=message.caption,
        order_id=order_id,
    )
    await state.clear()
    await message.answer(
        "✅ Chek qabul qilindi. Tez orada bog'lanamiz.",
        reply_markup=main_menu_keyboard(db.get_user(message.from_user.id)),
    )
    await notify_admins(bot, f"📦 Yangi buyurtma #{order_id} va to'lov cheki keldi.")


@router.message(OrderPaymentState.waiting_for_receipt)
async def order_receipt_text(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    ad = db.get_ad(data["ad_id"])
    amount = parse_amount(ad["product_price"]) if ad else 0
    owner_id = int(ad["owner_telegram_id"]) if ad else None
    order_id = db.create_order(
        user_telegram_id=message.from_user.id,
        ad_id=data["ad_id"],
        receipt_file_id=None,
        receipt_note=message.text,
        owner_telegram_id=owner_id,
        amount=amount,
    )
    db.create_payment(
        user_telegram_id=message.from_user.id,
        amount=amount,
        payment_type="ORDER",
        receipt_file_id=None,
        receipt_note=message.text,
        order_id=order_id,
    )
    await state.clear()
    await message.answer(
        "✅ Chek qabul qilindi. Tez orada bog'lanamiz.",
        reply_markup=main_menu_keyboard(db.get_user(message.from_user.id)),
    )
    await notify_admins(bot, f"📦 Yangi buyurtma #{order_id} va to'lov ma'lumoti keldi.")


@router.message(F.text.in_({BTN_MY_ORDERS, "Buyurtmalarim"}))
async def my_orders(message: Message) -> None:
    if not require_user(message):
        await message.answer("Avval ro'yxatdan o'ting.")
        return
    orders = db.get_orders_by_user(message.from_user.id)
    if not orders:
        await message.answer("Sizda hozircha buyurtmalar yo'q.")
        return
    await send_visual_feedback(message, "list")
    for order in orders:
        await message.answer(
            f"<b>Buyurtma #{order['id']}</b>\n"
            f"Mahsulot: {order['product_name']}\n"
            f"Status: {order['status']}\n"
            f"Sana: {order['created_at']}"
        )


@router.message(Command("subscription"))
@router.message(F.text.in_({BTN_SUBSCRIPTION, "Subscription", "Obuna"}))
async def subscription_start(message: Message) -> None:
    user = require_user(message)
    if not user:
        await message.answer("Avval ro'yxatdan o'ting.")
        return
    await send_visual_feedback(message, "subscription")
    summary = db.get_user_subscription_summary(message.from_user.id)
    await message.answer(
        render_subscription_home_text(summary),
        reply_markup=subscription_home_markup(summary),
    )


@router.callback_query(F.data == "sub:home")
async def subscription_home_callback(callback: CallbackQuery) -> None:
    summary = db.get_user_subscription_summary(callback.from_user.id)
    await edit_or_send(callback, render_subscription_home_text(summary), subscription_home_markup(summary))


@router.callback_query(F.data == "sub:history")
async def subscription_history_callback(callback: CallbackQuery) -> None:
    items = db.list_user_subscriptions(callback.from_user.id)
    await edit_or_send(
        callback,
        render_subscription_history_text(items),
        InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Orqaga", callback_data="sub:home")]]),
    )


@router.callback_query(F.data == "user:create_listing")
async def subscription_create_listing_callback(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(AdState.waiting_for_name)
    await callback.message.answer(
        "📣 <b>E'lon berish</b>\n\n1️⃣ Mahsulot / xizmat nomini kiriting:",
        reply_markup=cancel_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "user:analytics")
async def subscription_user_analytics_callback(callback: CallbackQuery) -> None:
    summary = db.user_analytics_summary(callback.from_user.id)
    user = db.get_user(callback.from_user.id)
    text = (
        "📈 <b>Sizning analytics</b>\n\n"
        f"💎 Tarif: <b>{user['tariff']}</b>\n"
        f"📣 E'lonlar: <b>{summary['ad_count']}</b>\n"
        f"🟢 Aktiv e'lonlar: <b>{summary['active_ad_count']}</b>\n"
        f"📦 Buyurtmalar: <b>{summary['order_count']}</b>\n"
        f"⭐ Favorites: <b>{summary['favorite_count']}</b>"
    )
    await edit_or_send(
        callback,
        text,
        InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Orqaga", callback_data="sub:home")]]),
    )


@router.callback_query(F.data == "sub:plans")
async def subscription_plans_callback(callback: CallbackQuery) -> None:
    summary = db.get_user_subscription_summary(callback.from_user.id)
    text = "📋 <b>Subscription tariflari</b>\n\nKerakli tarifni tanlang."
    await edit_or_send(callback, text, subscription_plans_markup(summary["subscription_key"] or "basic"))


@router.callback_query(F.data.startswith("sub:plan:"))
async def subscription_plan_callback(callback: CallbackQuery, state: FSMContext) -> None:
    plan_key = callback.data.split(":")[2]
    await state.set_state(SubscriptionState.waiting_for_checkout)
    await state.update_data(subscription_plan=plan_key, subscription_auto_renew=False)
    text = format_subscription_caption(plan_key, "monthly")
    if plan_key == "basic":
        text += "\n\n⬇️ Basic tarifga qaytish uchun periodni tanlang."
    await edit_or_send(callback, text, subscription_cycle_markup(plan_key, False))


@router.callback_query(F.data.startswith("sub:renew:"))
async def subscription_renew_checkout_callback(callback: CallbackQuery, state: FSMContext) -> None:
    _, _, plan_key, current_flag = callback.data.split(":")
    enabled = current_flag != "1"
    await state.set_state(SubscriptionState.waiting_for_checkout)
    await state.update_data(subscription_plan=plan_key, subscription_auto_renew=enabled)
    await edit_or_send(
        callback,
        format_subscription_caption(plan_key, "monthly"),
        subscription_cycle_markup(plan_key, enabled),
    )


@router.callback_query(F.data == "sub:toggle_renew")
async def subscription_toggle_current_renew_callback(callback: CallbackQuery) -> None:
    summary = db.get_user_subscription_summary(callback.from_user.id)
    enabled = not bool(summary["subscription_auto_renew"])
    db.update_subscription_auto_renew(callback.from_user.id, enabled)
    summary = db.get_user_subscription_summary(callback.from_user.id)
    await edit_or_send(callback, render_subscription_home_text(summary), subscription_home_markup(summary))


@router.callback_query(F.data.startswith("sub:cycle:"))
async def subscription_cycle_callback(callback: CallbackQuery, state: FSMContext) -> None:
    _, _, plan_key, cycle = callback.data.split(":")
    data = await state.get_data()
    auto_renew = bool(data.get("subscription_auto_renew", False))
    await state.set_state(SubscriptionState.waiting_for_checkout)
    await state.update_data(subscription_plan=plan_key, subscription_cycle=cycle, subscription_auto_renew=auto_renew)
    if plan_key == "basic":
        db.activate_basic_subscription(callback.from_user.id)
        summary = db.get_user_subscription_summary(callback.from_user.id)
        await edit_or_send(
            callback,
            "✅ Basic tarif faollashtirildi.\n\n" + render_subscription_home_text(summary),
            subscription_home_markup(summary),
        )
        return
    await edit_or_send(
        callback,
        format_subscription_caption(plan_key, cycle) + "\n\nTo'lov providerini tanlang.",
        subscription_provider_markup(plan_key, cycle, auto_renew),
    )


@router.callback_query(F.data.startswith("sub:provider:"))
async def subscription_provider_callback(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
    _, _, plan_key, cycle, provider, auto_flag = callback.data.split(":")
    auto_renew = bool(int(auto_flag))
    amount = subscription_amount(plan_key, cycle)
    reference = build_subscription_reference(callback.from_user.id, plan_key, cycle)
    subscription_id = db.create_subscription(
        user_telegram_id=callback.from_user.id,
        tariff_key=plan_key,
        tariff_name=plan_display_name(plan_key),
        price=amount,
        receipt_file_id=None,
        receipt_note=None,
        billing_cycle=cycle,
        provider=provider,
        auto_renew=auto_renew,
        reference=reference,
    )
    payment_id = db.create_payment(
        user_telegram_id=callback.from_user.id,
        amount=amount,
        payment_type="SUBSCRIPTION",
        receipt_file_id=None,
        receipt_note=f"{plan_key}/{cycle}",
        subscription_id=subscription_id,
        provider=provider,
        reference=reference,
        metadata={"plan_key": plan_key, "cycle": cycle, "auto_renew": auto_renew},
    )
    payment = db.get_payment(payment_id)
    subscription = db.get_subscription(subscription_id)
    await state.clear()
    if provider == "payme" and payme_provider_token():
        await bot.send_invoice(
            chat_id=callback.from_user.id,
            title=f"RentBox {plan_display_name(plan_key)} {SUBSCRIPTION_CYCLE_META[cycle]['label']}",
            description=format_subscription_caption(plan_key, cycle),
            payload=f"subpay:{payment_id}:{subscription_id}",
            provider_token=payme_provider_token(),
            currency="UZS",
            prices=[LabeledPrice(label=f"{plan_display_name(plan_key)} {cycle}", amount=amount * 100)],
        )
        await callback.message.answer(
            "💳 Payme invoice yuborildi. To'lov tugagach subscription avtomatik faollashadi.",
            reply_markup=subscription_payment_markup(payment_id, None),
        )
        await callback.answer()
        return
    payment_url = build_payment_url(provider, payment, subscription) if payment and subscription else None
    text = (
        f"💳 <b>{PAYMENT_PROVIDER_LABELS.get(provider, provider.title())}</b> orqali to'lov\n\n"
        f"Tarif: <b>{plan_display_name(plan_key)}</b>\n"
        f"Cycle: <b>{SUBSCRIPTION_CYCLE_META[cycle]['label']}</b>\n"
        f"Summa: <b>{format_money(amount)} so'm</b>\n"
        f"Ref: <code>{reference}</code>\n\n"
        "To'lovdan keyin <b>To'lovni tekshirish</b> tugmasini bosing."
    )
    if not payment_url:
        text += "\n\n⚠️ Provider linki hali sozlanmagan. .env ga payment URL template kiriting."
    await edit_or_send(callback, text, subscription_payment_markup(payment_id, payment_url))
    await send_subscription_request_notification(bot, payment_id)


@router.callback_query(F.data.startswith("sub:verify:"))
async def subscription_verify_callback(callback: CallbackQuery) -> None:
    payment_id = int(callback.data.split(":")[2])
    status, text = await verify_subscription_payment(payment_id)
    summary = db.get_user_subscription_summary(callback.from_user.id)
    final_text = f"{text}\n\n{render_subscription_home_text(summary)}"
    await edit_or_send(callback, final_text, subscription_home_markup(summary))


@router.pre_checkout_query()
async def pre_checkout_handler(pre_checkout_query: PreCheckoutQuery, bot: Bot) -> None:
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)


@router.message(F.successful_payment)
async def successful_payment_handler(message: Message, bot: Bot) -> None:
    payload = message.successful_payment.invoice_payload or ""
    if not payload.startswith("subpay:"):
        return
    _, raw_payment_id, raw_subscription_id = payload.split(":")
    payment_id = int(raw_payment_id)
    subscription_id = int(raw_subscription_id)
    provider_payment_id = message.successful_payment.provider_payment_charge_id
    with db.connect() as conn:
        conn.execute(
            """
            UPDATE payments
            SET
                status = 'approved',
                provider = COALESCE(provider, 'payme'),
                provider_payment_id = ?,
                verified_at = CURRENT_TIMESTAMP,
                failure_reason = NULL
            WHERE id = ?
            """,
            (provider_payment_id, payment_id),
        )
    db.activate_subscription(subscription_id, source="payme_invoice")
    payment = db.get_payment(payment_id)
    if payment:
        await notify_subscription_status_change(bot, payment, "approved")


@router.callback_query(F.data == "sub_list")
async def subscription_list(callback: CallbackQuery) -> None:
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"{name} - {price:,} so'm".replace(",", " "),
                    callback_data=f"sub_pick:{key}",
                )
            ]
            for key, (name, price) in SUBSCRIPTION_PRICES.items()
        ]
    )
    await callback.message.answer("📋 Tariflar ro'yxati:", reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("sub_pick:"))
async def subscription_pick(callback: CallbackQuery, state: FSMContext) -> None:
    tariff_key = callback.data.split(":")[1]
    tariff_name, price = SUBSCRIPTION_PRICES[tariff_key]
    await state.set_state(SubscriptionState.waiting_for_receipt)
    await state.update_data(tariff_key=tariff_key, tariff_name=tariff_name, price=price)
    await send_visual_feedback(callback.message, "payment")
    await callback.message.answer(
        f"<b>{tariff_name}</b> tanlandi.\n"
        f"To'lov summasi: {price:,} so'm\n"
        f"Karta: <code>{CARD_NUMBER}</code>\n\n"
        "Chek yuboring.".replace(",", " "),
        reply_markup=cancel_keyboard(),
    )
    await callback.answer()


@router.message(SubscriptionState.waiting_for_receipt, F.photo)
async def subscription_receipt_photo(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    subscription_id = db.create_subscription(
        user_telegram_id=message.from_user.id,
        tariff_key=data["tariff_key"],
        tariff_name=data["tariff_name"],
        price=data["price"],
        receipt_file_id=message.photo[-1].file_id,
        receipt_note=message.caption,
    )
    payment_id = db.create_payment(
        user_telegram_id=message.from_user.id,
        amount=int(data["price"]),
        payment_type="SUBSCRIPTION",
        receipt_file_id=message.photo[-1].file_id,
        receipt_note=message.caption,
        subscription_id=subscription_id,
    )
    await state.clear()
    await message.answer(
        "✅ Obuna cheki qabul qilindi. Tasdiqlanishi kutilmoqda.",
        reply_markup=main_menu_keyboard(db.get_user(message.from_user.id)),
    )
    await send_subscription_request_notification(bot, payment_id)


@router.message(SubscriptionState.waiting_for_receipt)
async def subscription_receipt_text(message: Message, state: FSMContext, bot: Bot) -> None:
    data = await state.get_data()
    subscription_id = db.create_subscription(
        user_telegram_id=message.from_user.id,
        tariff_key=data["tariff_key"],
        tariff_name=data["tariff_name"],
        price=data["price"],
        receipt_file_id=None,
        receipt_note=message.text,
    )
    payment_id = db.create_payment(
        user_telegram_id=message.from_user.id,
        amount=int(data["price"]),
        payment_type="SUBSCRIPTION",
        receipt_file_id=None,
        receipt_note=message.text,
        subscription_id=subscription_id,
    )
    await state.clear()
    await message.answer(
        "✅ Obuna cheki qabul qilindi. Tasdiqlanishi kutilmoqda.",
        reply_markup=main_menu_keyboard(db.get_user(message.from_user.id)),
    )
    await send_subscription_request_notification(bot, payment_id)


@router.message(F.text.in_({BTN_ABOUT, "Bot haqida"}))
async def about_bot(message: Message) -> None:
    bot_username = os.getenv("BOT_USERNAME", "@your_bot_username")
    await send_visual_feedback(message, "about")
    await message.answer(
        "Bu bot orqali foydalanuvchi ro'yxatdan o'tadi, e'lon joylaydi, "
        "mahsulot qidiradi, buyurtma beradi va obuna yuboradi.\n"
        f"Bot username: {bot_username}\n"
        "Admin kirish uchun /admin buyrug'idan foydalaning."
    )


@router.message(F.text.in_({BTN_MASTER, "Usta topish"}))
async def find_master(message: Message) -> None:
    await send_visual_feedback(message, "master")
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🔗 UstaZone havolasi", url=SITE_URL)]]
    )
    await message.answer("UstaZone haqida ma'lumot va havola quyida.", reply_markup=keyboard)


@router.message(Command("admin"))
@router.message(F.text == BTN_ADMIN_PANEL)
async def choose_admin_role(message: Message, state: FSMContext) -> None:
    if message.from_user.id not in admin_ids_from_env():
        await state.clear()
        await message.answer("🚫 Ruxsat yo'q.")
        return
    user = require_user(message)
    if not user:
        await prompt_registration(message, state)
        return
    if user["is_admin"]:
        await state.clear()
        await send_visual_feedback(message, "admin")
        await message.answer("⚙️ Admin panelga xush kelibsiz.", reply_markup=admin_keyboard())
        await open_admin_home(message)
        return
    await state.clear()
    db.set_admin(message.from_user.id, True)
    await send_visual_feedback(message, "admin")
    await message.answer("⚙️ Admin panelga xush kelibsiz.", reply_markup=admin_keyboard())
    await open_admin_home(message)


@router.message(AdminAccessState.waiting_for_password)
async def admin_password_check(message: Message, state: FSMContext) -> None:
    user = require_user(message)
    if not user:
        await prompt_registration(message, state)
        return
    if message.from_user.id not in admin_ids_from_env():
        await state.clear()
        await message.answer("🚫 Ruxsat yo'q.")
        return
    if (message.text or "").strip() != ADMIN_PASSWORD:
        await message.answer("❌ Kod noto'g'ri. Qayta urinib ko'ring yoki Menu bosing.")
        return
    db.set_admin(message.from_user.id, True)
    await state.clear()
    await send_visual_feedback(message, "admin")
    await message.answer("✅ Kod tasdiqlandi. Admin panel ochildi.", reply_markup=admin_keyboard())
    await open_admin_home(message)


@router.message(F.text.in_({BTN_ADMIN_USERS, "Userlarni ko'rish"}))
async def admin_users(message: Message) -> None:
    user = require_user(message)
    if not user or not user["is_admin"]:
        await message.answer("Admin huquqi yo'q.")
        return
    users = db.list_users()
    if not users:
        await message.answer("Userlar yo'q.")
        return
    for item in users:
        username = f"@{item['username']}" if item["username"] else "-"
        role = "admin" if item["is_admin"] else "user"
        await message.answer(
            f"{format_public_id(item['public_id'])} | {item['full_name']} | {item['phone']} | {username} | {role}\n"
            f"ID: {item['telegram_id']}"
        )


@router.message(F.text.in_({BTN_ADMIN_ORDERS, "Buyurtmalar"}))
async def admin_orders(message: Message) -> None:
    user = require_user(message)
    if not user or not user["is_admin"]:
        await message.answer("Admin huquqi yo'q.")
        return
    orders = db.list_orders()
    if not orders:
        await message.answer("Buyurtmalar yo'q.")
        return
    for order in orders:
        await message.answer(
            f"<b>#{order['id']}</b> {order['product_name']}\n"
            f"Mijoz: {order['full_name']} | {order['phone']}\n"
            f"Status: {order['status']}\n"
            f"Sana: {order['created_at']}"
        )


async def main() -> None:
    load_dotenv()
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT_TOKEN .env faylda ko'rsatilmagan.")

    db.init()
    logging.basicConfig(level=logging.INFO)

    bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)
    worker_task = asyncio.create_task(subscription_worker(bot))
    try:
        await dp.start_polling(bot)
    finally:
        worker_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await worker_task


if __name__ == "__main__":
    asyncio.run(main())
