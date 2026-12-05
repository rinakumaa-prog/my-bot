import os
import io
import sqlite3
import datetime
import asyncio
import traceback
import logging
import aiohttp 
import random
import re
from typing import Optional, Tuple, Any, List

from dotenv import load_dotenv
import discord
from discord.ext import commands, tasks
from discord import app_commands

# =====================================================================
# ЛОГИРОВАНИЕ И ВРЕМЯ
# =====================================================================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.FileHandler("bot.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("PawBot")

MSK_TZ = datetime.timezone(datetime.timedelta(hours=3))

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
MAJESTIC_API_KEY = os.getenv("MAJESTIC_API_KEY")
MAJESTIC_API_URL = os.getenv("MAJESTIC_API_URL")
SERVER_ID = os.getenv("SERVER_ID")

# =====================================================================
# КОНФИГУРАЦИЯ
# =====================================================================
FOOTER_TEXT = "Создатель бота: Foxy Paw | 78666"
TREASURY_LOG_CHANNEL_ID = 1538955358230421555
APPROVAL_CHANNEL_ID = 1234567890123456789 
FAMILY_MOD_CHAT_ID = 1536743212830425088
MOD_FARM_CHANNEL_ID = 1533882712534941817
MOD_HR_CHANNEL_ID = 1533882802943168696
UNDERAGE_LOG_CHANNEL_ID = 1536741541001826416
HR_REPORT_CHANNEL_ID = 1534060577809498245
HR_MOD_CHANNEL_ID = 1542228478869512272
ACHIEVEMENTS_MAIN_CHANNEL = 1534520769269203044
ACHIEVEMENTS_FARM_CHANNEL = 1534541299443564544
ACHIEVEMENTS_HR_CHANNEL = 1534541356368662548
ACHIEVEMENTS_LOG_THREAD_ID = 1542237746456698911 

BDAY_NOTIFY_CHANNEL_ID = 1523410315726032896
BDAY_LOG_CHANNEL_ID = 1550629775758991430
BDAY_ROLE_ID = 1533784762689388635

WELCOME_CHANNEL_ID = 1523410315726032896 # Канал для приветствия

ACHIEVEMENT_GIF_URL = "https://cdn.discordapp.com/attachments/1123796785995984986/127283587210066248/doc_2024-08-11_15-04-52.gif"
HR_ROLE_ID = 1523428119879614494
FARM_ROLE_ID = 1523427732921385051
MAIN_FAMILY_ROLE_ID = 1533784762689388635
NEWBIE_ROLE_ID = 1533222498181713940
TREASURY_ACCESS_ROLE_ID = 1523441443346186351
TREASURY_RESET_ROLE_ID = 1523426454941991093
DEPT_PING_USER_ID = 314712656567205889
DEPT_PING_ROLE_ID = 1534552724186857602
CHECKER_USER_ID = 476688026223902720
CHECKER_ROLE_ID = 1534552606326652978

PAW_RANKS_MAP = {
    1523426454941991093: "Femboy", 1523426469294899240: "Dep. Femboy",
    1523426469844353154: "Head of Department", 1523426470469304532: "Dep. Head of Department",
    1537716362183577681: "Good Boy", 1523426471190855800: "Glamour",
    1537715252798423060: "Enforcer", 1537715220385103962: "Sweethert",
    1537715272524238848: "Maid", 1533222457031528509: "Little Fox",
    1533222511452360884: "Softie", 1533222498181713940: "Cutie",
}

# ИЕРАРХИЯ РАНГОВ (От самого низкого к самому высокому)
RANK_ORDER = [
    1533222498181713940, # Cutie
    1533222511452360884, # Softie
    1533222457031528509, # Little Fox
    1537715272524238848, # Maid
    1537715220385103962, # Sweethert
    1537715252798423060, # Enforcer
    1523426471190855800, # Glamour
    1537716362183577681, # Good Boy
    1523426470469304532, # Dep. Head of Department
    1523426469844353154, # Head of Department
    1523426469294899240, # Dep. Femboy
    1523426454941991093, # Femboy
]

PAW_DEPTS_MAP = {
    1523426454941991093: "HIGH", 1523426469294899240: "HIGH",
    1523426469844353154: "HIGH", 1523426470469304532: "HIGH",
    1533784762689388635: "Main", 1523428119879614494: "HR", 1523427732921385051: "Farm",
}
PAW_ADMIN_ROLES = {1523426454941991093, 1523426469294899240, 1523426469844353154, 1523426470469304532, 1523428119879614494}
PAW_DEPTS = ["HIGH", "Fin", "HR", "Farm"]

hr_expected_uploads: dict = {}
hr_pending_uploads: dict = {}
_last_presence_count = -1

# =====================================================================
# УТИЛИТЫ
# =====================================================================
def truncate_text(value: Any, limit: int) -> str:
    value = str(value)
    return value if len(value) <= limit else value[: limit - 3] + "..."

def parse_iso_datetime(value: Optional[str]) -> datetime.datetime:
    if not value: return datetime.datetime.now(datetime.timezone.utc)
    try:
        dt = datetime.datetime.fromisoformat(value)
        if dt.tzinfo is None: dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except Exception: return datetime.datetime.now(datetime.timezone.utc)

def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()

async def get_channel_safe(guild: Optional[discord.Guild], channel_id: int):
    if guild is None: return None
    channel = guild.get_channel(channel_id)
    if channel: return channel
    try: return await bot.fetch_channel(channel_id)
    except Exception: return None

def has_treasury_access(user: discord.User | discord.Member) -> bool:
    return isinstance(user, discord.Member) and any(role.id == TREASURY_ACCESS_ROLE_ID for role in user.roles)

def has_treasury_reset_access(user: discord.User | discord.Member) -> bool:
    return isinstance(user, discord.Member) and any(role.id == TREASURY_RESET_ROLE_ID for role in user.roles)

def check_paw_admin(user: discord.User | discord.Member) -> bool:
    if not isinstance(user, discord.Member): return False
    user_roles = {role.id for role in user.roles}
    return bool(user_roles & PAW_ADMIN_ROLES) or user.guild_permissions.administrator

def add_chunked_embed_field(embed: discord.Embed, base_name: str, items: list):
    base_name = truncate_text(base_name, 256)
    if not items:
        if len(embed.fields) < 25: embed.add_field(name=base_name, value="*Пусто*", inline=False)
        return
    chunk, size, part = [], 0, 1
    for item in items:
        item_size = len(item) + 1
        if chunk and (size + item_size > 900 or len(chunk) >= 12):
            if len(embed.fields) >= 25: break
            name = base_name if part == 1 else f"{base_name} · стр. {part}"
            embed.add_field(name=truncate_text(name, 256), value="\n".join(chunk), inline=False)
            chunk, size, part = [], 0, part + 1
        if len(embed.fields) >= 25: break
        chunk.append(item)
        size += item_size
    if chunk and len(embed.fields) < 25:
        name = base_name if part == 1 else f"{base_name} · стр. {part}"
        embed.add_field(name=truncate_text(name, 256), value="\n".join(chunk), inline=False)

# =====================================================================
# БД
# =====================================================================
DB_PATH = "treasury_system.db"

def _db_query(query: str, params: tuple = (), fetchone=False, fetchall=False, commit=False):
    conn = None
    try:
        conn = sqlite3.connect(DB_PATH, timeout=15.0)
        cursor = conn.cursor()
        cursor.execute(query, params)
        result = None
        if fetchone: result = cursor.fetchone()
        elif fetchall: result = cursor.fetchall()
        if commit: conn.commit()
        return result
    except sqlite3.Error:
        logger.error(f"DB Error: {traceback.format_exc()}")
        return [] if fetchall else None
    finally:
        if conn: conn.close()

async def db_exec(query: str, params: tuple = (), fetchone=False, fetchall=False, commit=False) -> Any:
    return await asyncio.to_thread(_db_query, query, params, fetchone, fetchall, commit)

def init_db():
    try:
        conn = sqlite3.connect(DB_PATH, timeout=15.0)
        cursor = conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        tables = [
            "CREATE TABLE IF NOT EXISTS treasury (id INTEGER PRIMARY KEY, total_balance REAL DEFAULT 0.0)",
            "CREATE TABLE IF NOT EXISTS treasury_users (user_id INTEGER PRIMARY KEY, username TEXT, balance REAL DEFAULT 0.0)",
            "CREATE TABLE IF NOT EXISTS savings_goals (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, target_amount REAL, current_amount REAL DEFAULT 0.0, created_by INTEGER)",
            "CREATE TABLE IF NOT EXISTS transactions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, username TEXT, type TEXT, amount REAL, description TEXT, created_at TEXT)",
            "CREATE TABLE IF NOT EXISTS paw_family (user_id INTEGER PRIMARY KEY, username TEXT, rank TEXT DEFAULT 'Cutie', dept TEXT DEFAULT 'Farm', points INTEGER DEFAULT 0)",
            "CREATE TABLE IF NOT EXISTS application_cooldowns (user_id INTEGER PRIMARY KEY, cooldown_until TEXT)",
            "CREATE TABLE IF NOT EXISTS system_config (key TEXT PRIMARY KEY, value TEXT)",
            "CREATE TABLE IF NOT EXISTS scheduled_notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, notify_at TEXT, duration_hours REAL)",
            "CREATE TABLE IF NOT EXISTS birthdays (user_id INTEGER PRIMARY KEY, birth_date TEXT)",
            "CREATE TABLE IF NOT EXISTS giveaways (id INTEGER PRIMARY KEY AUTOINCREMENT, prize TEXT, end_time TEXT, created_by INTEGER, message_id INTEGER)"
        ]
        for table in tables: cursor.execute(table)
        cursor.execute("INSERT OR IGNORE INTO treasury (id, total_balance) VALUES (1, 0.0)")
        conn.commit()
        conn.close()
        logger.info("База данных инициализирована.")
    except sqlite3.Error: logger.error(f"DB Init Error: {traceback.format_exc()}")

init_db()

async def get_config(key: str) -> Optional[str]:
    row = await db_exec("SELECT value FROM system_config WHERE key = ?", (key,), fetchone=True)
    return row[0] if row else None

async def set_config(key: str, value: str):
    await db_exec("INSERT OR REPLACE INTO system_config (key, value) VALUES (?, ?)", (key, str(value)), commit=True)

# =====================================================================
# ЛОГИКА КАЗНЫ
# =====================================================================
async def get_treasury_balance() -> float:
    row = await db_exec("SELECT total_balance FROM treasury WHERE id = 1", fetchone=True)
    return float(row[0]) if row else 0.0

async def get_user_treasury_balance(user_id: int) -> float:
    row = await db_exec("SELECT balance FROM treasury_users WHERE user_id = ?", (user_id,), fetchone=True)
    return float(row[0]) if row else 0.0

async def get_family_treasury_balance() -> float:
    row = await db_exec("SELECT COALESCE(SUM(balance), 0.0) FROM treasury_users", fetchone=True)
    return float(row[0]) if row else 0.0

async def change_user_treasury_balance(user_id: int, username: str, delta: float):
    await db_exec("INSERT INTO treasury_users (user_id, username, balance) VALUES (?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET balance = balance + excluded.balance, username = excluded.username", (user_id, username, delta), commit=True)

async def update_treasury_db(amount: float, trans_type: str, user_id: int, username: str, description: str) -> float:
    if amount <= 0: raise ValueError("Сумма должна быть больше нуля.")
    if trans_type == "income": await db_exec("UPDATE treasury SET total_balance = total_balance + ? WHERE id = 1", (amount,), commit=True)
    elif trans_type == "expense":
        if amount > await get_treasury_balance(): raise ValueError("Недостаточно средств.")
        await db_exec("UPDATE treasury SET total_balance = total_balance - ? WHERE id = 1", (amount,), commit=True)
    else: raise ValueError("Неизвестный тип.")
    await db_exec("INSERT INTO transactions (user_id, username, type, amount, description, created_at) VALUES (?, ?, ?, ?, ?, ?)", (user_id, username, trans_type, amount, description, now_iso()), commit=True)
    return await get_treasury_balance()

async def update_family_balance(amount: float, trans_type: str, user_id: int, username: str) -> Tuple[float, float]:
    if amount <= 0: raise ValueError("Сумма должна быть больше нуля.")
    if trans_type == "income":
        await db_exec("UPDATE treasury SET total_balance = total_balance + ? WHERE id = 1", (amount,), commit=True)
        await change_user_treasury_balance(user_id, username, amount)
    elif trans_type == "expense":
        if amount > await get_user_treasury_balance(user_id): raise ValueError("Недостаточно средств на семейном балансе.")
        if amount > await get_treasury_balance(): raise ValueError("Недостаточно средств в общей казне.")
        await db_exec("UPDATE treasury SET total_balance = total_balance - ? WHERE id = 1", (amount,), commit=True)
        await change_user_treasury_balance(user_id, username, -amount)
    else: raise ValueError("Неизвестный тип.")
    await db_exec("INSERT INTO transactions (user_id, username, type, amount, description, created_at) VALUES (?, ?, ?, ?, ?, ?)", (user_id, username, "family_" + trans_type, amount, "Семейный баланс", now_iso()), commit=True)
    return await get_family_treasury_balance(), await get_treasury_balance()

async def reset_treasury():
    await db_exec("UPDATE treasury SET total_balance = 0.0 WHERE id = 1", commit=True)
    await db_exec("DELETE FROM treasury_users", commit=True)
    await db_exec("DELETE FROM transactions", commit=True)

async def log_treasury_action(guild: discord.Guild, title: str, user: discord.User | discord.Member, amount: float, reason: str, color: discord.Color):
    channel = await get_channel_safe(guild, TREASURY_LOG_CHANNEL_ID)
    if not channel: return
    embed = discord.Embed(title=f"🏛️ Логирование Казны | {title}", color=color, timestamp=datetime.datetime.now(datetime.timezone.utc))
    embed.add_field(name="Сотрудник / Участник", value=user.mention, inline=True)
    embed.add_field(name="Сумма", value=f"{amount:,.2f} $", inline=True)
    embed.add_field(name="Причина", value=truncate_text(reason, 1000), inline=False)
    embed.set_footer(text=FOOTER_TEXT)
    try: await channel.send(embed=embed)
    except discord.HTTPException: pass

async def build_treasury_embed(guild: discord.Guild) -> discord.Embed:
    balance = await get_treasury_balance()
    family_balance = await get_family_treasury_balance()
    goals = await db_exec("SELECT id, title, target_amount FROM savings_goals", fetchall=True) or []
    user_balances = await db_exec("SELECT username, balance FROM treasury_users WHERE balance > 0 ORDER BY balance DESC LIMIT 15", fetchall=True) or []
    embed = discord.Embed(title="🏛️ ГОСУДАРСТВЕННАЯ КАЗНА И БАЛАНС", color=discord.Color.gold(), timestamp=datetime.datetime.now(datetime.timezone.utc))
    embed.add_field(name="💵 Общая казна", value=f"```fix\n{balance:,.2f} $```", inline=False)
    embed.add_field(name="👪 Семейный баланс", value=f"```fix\n{family_balance:,.2f} $```", inline=False)
    if user_balances:
        lines = [f"• {uname}: **{float(bal):,.2f} $**" for uname, bal in user_balances]
        add_chunked_embed_field(embed, "👛 У кого сколько есть", lines)
    else: embed.add_field(name="👛 У кого сколько есть", value="*Вкладов пока нет*", inline=False)
    if goals:
        goals_text = ""
        for g_id, title, target in goals:
            target = float(target or 0.0)
            percent = (balance / target * 100.0) if target > 0 else 0.0
            filled = int(round((min(percent, 100.0) / 100.0) * 10))
            bar = "🟩" * filled + "⬛" * (10 - filled)
            status = " ✅ СОБРАНО" if target > 0 and balance >= target else ""
            line = f"**#{g_id} {truncate_text(title, 40)}**{status}\n{bar} `{percent:.1f}%` ({balance:,.0f} / {target:,.0f} $)\n\n"
            if len(goals_text) + len(line) > 950: break
            goals_text += line
        embed.add_field(name="🎯 Активные Цели", value=goals_text, inline=False)
    else: embed.add_field(name="🎯 Активные Цели", value="*Цели не заданы*", inline=False)
    embed.set_footer(text=FOOTER_TEXT)
    return embed

async def sync_treasury_channel(guild: discord.Guild, target_channel=None) -> bool:
    ch_id = await get_config("treasury_channel_id")
    msg_id = await get_config("treasury_message_id")
    channel = target_channel if target_channel else (await get_channel_safe(guild, int(ch_id)) if ch_id else None)
    if not channel: return False
    embed = await build_treasury_embed(guild)
    if msg_id:
        try:
            msg = await channel.fetch_message(int(msg_id))
            await msg.edit(embed=embed, view=ControlPanelView())
            return True
        except (ValueError, discord.HTTPException): pass
    try:
        new_msg = await channel.send(embed=embed, view=ControlPanelView())
        await set_config("treasury_channel_id", str(channel.id))
        await set_config("treasury_message_id", str(new_msg.id))
        return True
    except discord.HTTPException: return False

# =====================================================================
# РЕЕСТР
# =====================================================================
def get_member_rank_and_dept(member: discord.Member) -> Tuple[str, str]:
    user_role_ids = [role.id for role in member.roles]
    rank = next((r_name for role_id, r_name in PAW_RANKS_MAP.items() if role_id in user_role_ids), "Участник")
    dept = next((d_name for role_id, d_name in PAW_DEPTS_MAP.items() if role_id in user_role_ids), "Без отдела")
    return rank, dept

async def count_family_members(guild: discord.Guild) -> int:
    return sum(1 for member in guild.members if not member.bot and get_member_rank_and_dept(member) != ("Участник", "Без отдела"))

async def build_paw_embed(guild: discord.Guild) -> discord.Embed:
    rows = await db_exec("SELECT user_id, points FROM paw_family", fetchall=True) or []
    points_data = dict(rows)
    rank_groups = {rank: [] for rank in PAW_RANKS_MAP.values()}
    rank_groups["Остальные"] = []
    total_count = 0
    for member in guild.members:
        if member.bot: continue
        rank, dept = get_member_rank_and_dept(member)
        if rank != "Участник" or dept != "Без отдела":
            total_count += 1
            entry = f"• {member.mention} | Баллы: **{points_data.get(member.id, 0)}**"
            (rank_groups[rank] if rank in rank_groups else rank_groups["Остальные"]).append(entry)
    embed = discord.Embed(title="🐾 РЕЕСТР СОСТАВА СЕМЬИ PAW", description=f"Всего участников: **{total_count}**", color=discord.Color.from_rgb(255, 182, 193), timestamp=datetime.datetime.now(datetime.timezone.utc))
    for rank_name in PAW_RANKS_MAP.values():
        members_list = rank_groups[rank_name]
        if members_list: add_chunked_embed_field(embed, f"🎖️ {rank_name} ({len(members_list)})", members_list)
    if rank_groups["Остальные"]: add_chunked_embed_field(embed, f"👥 Остальные ({len(rank_groups['Остальные'])})", rank_groups["Остальные"])
    embed.set_footer(text=FOOTER_TEXT)
    return embed

async def update_registry_message(guild: discord.Guild):
    ch_id = await get_config("registry_channel_id")
    msg_id = await get_config("registry_message_id")
    if not ch_id or not msg_id: return
    channel = await get_channel_safe(guild, int(ch_id))
    if not channel: return
    try:
        msg = await channel.fetch_message(int(msg_id))
        await msg.edit(embed=await build_paw_embed(guild), view=PawPanelView())
    except discord.NotFound:
        try:
            new_msg = await channel.send(embed=await build_paw_embed(guild), view=PawPanelView())
            await set_config("registry_channel_id", str(channel.id))
            await set_config("registry_message_id", str(new_msg.id))
        except Exception: pass

async def is_on_cooldown(user_id: int) -> bool:
    row = await db_exec("SELECT cooldown_until FROM application_cooldowns WHERE user_id = ?", (user_id,), fetchone=True)
    if row and datetime.datetime.now(datetime.timezone.utc) < parse_iso_datetime(row[0]): return True
    return False

async def set_cooldown(user_id: int, hours: int = 24):
    until = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)
    await db_exec("INSERT OR REPLACE INTO application_cooldowns (user_id, cooldown_until) VALUES (?, ?)", (user_id, until.isoformat()), commit=True)

# =====================================================================
# UI (Views & Modals)
# =====================================================================
class ControlPanelView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label="Внести / Списать", style=discord.ButtonStyle.primary, emoji="💰", row=0, custom_id="btn_add_trans")
    async def add_transaction(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not has_treasury_access(interaction.user): return await interaction.response.send_message("❌ Доступ запрещен.", ephemeral=True)
        await interaction.response.send_modal(TransactionModal())
    @discord.ui.button(label="Запросить Средства", style=discord.ButtonStyle.danger, emoji="📩", row=0, custom_id="btn_req_funds")
    async def request_funds(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(RequestFundsModal())
    @discord.ui.button(label="Создать Цель", style=discord.ButtonStyle.success, emoji="🎯", row=1, custom_id="btn_create_goal")
    async def create_goal(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not has_treasury_access(interaction.user): return await interaction.response.send_message("❌ Доступ запрещен.", ephemeral=True)
        await interaction.response.send_modal(CreateGoalModal())
    @discord.ui.button(label="История Казны", style=discord.ButtonStyle.secondary, emoji="📜", row=1, custom_id="btn_history")
    async def show_history(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not has_treasury_access(interaction.user): return await interaction.response.send_message("❌ Доступ запрещен.", ephemeral=True)
        rows = await db_exec("SELECT username, type, amount, description, created_at FROM transactions ORDER BY id DESC LIMIT 10", fetchall=True) or []
        icons = {"income": "📈 Доход", "expense": "📉 Расход", "family_income": "👪 Семья: пополнение", "family_expense": "👪 Семья: снятие"}
        embed = discord.Embed(title="📜 Последние 10 операций Казны", color=discord.Color.purple())
        if not rows: embed.description = "История пуста."
        else:
            for name, t_type, amount, desc, created_at in rows:
                embed.add_field(name=f"{icons.get(t_type, '❓')} | {amount:,.2f} $", value=f"**Участник:** {name}\n**Причина:** {truncate_text(desc, 900)}\n**Дата:** `{created_at}`", inline=False)
        embed.set_footer(text=FOOTER_TEXT)
        await interaction.response.send_message(embed=embed, ephemeral=True)
    @discord.ui.button(label="Семейный Баланс", style=discord.ButtonStyle.success, emoji="👪", row=2, custom_id="btn_family_trans")
    async def family_transaction(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not has_treasury_access(interaction.user): return await interaction.response.send_message("❌ Доступ запрещен.", ephemeral=True)
        await interaction.response.send_modal(FamilyBalanceModal())
    @discord.ui.button(label="Сброс Казны", style=discord.ButtonStyle.danger, emoji="🗑️", row=2, custom_id="btn_reset_treasury")
    async def reset_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not has_treasury_reset_access(interaction.user): return await interaction.response.send_message("❌ Доступ запрещен.", ephemeral=True)
        await interaction.response.send_modal(TreasuryResetModal())

class TransactionModal(discord.ui.Modal, title="Регистрация Финансовой Операции"):
    amount = discord.ui.TextInput(label="Сумма", placeholder="Пример: 5000", required=True)
    trans_type = discord.ui.TextInput(label="Тип (доход / расход)", placeholder="доход или расход", required=True)
    description = discord.ui.TextInput(label="Описание / Причина", style=discord.TextStyle.paragraph, required=False)
    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try: val = float(self.amount.value)
        except ValueError: return await interaction.followup.send("❌ Неверное число.", ephemeral=True)
        is_income = "доход" in self.trans_type.value.lower()
        desc = self.description.value or "Без описания"
        try:
            new_balance = await update_treasury_db(val, "income" if is_income else "expense", interaction.user.id, interaction.user.display_name, desc)
            if interaction.guild:
                await log_treasury_action(interaction.guild, "Внесение" if is_income else "Списание", interaction.user, val, desc, discord.Color.green() if is_income else discord.Color.red())
                await sync_treasury_channel(interaction.guild)
            await interaction.followup.send(f"✅ Готово. Баланс: {new_balance:,.2f} $", ephemeral=True)
        except ValueError as e: await interaction.followup.send(f"❌ {e}", ephemeral=True)

class FamilyBalanceModal(discord.ui.Modal, title="Семейный Баланс"):
    amount = discord.ui.TextInput(label="Сумма", placeholder="Пример: 1000", required=True)
    trans_type = discord.ui.TextInput(label="Тип (пополнение / снятие)", placeholder="пополнение или снятие", required=True)
    comment = discord.ui.TextInput(label="Комментарий", style=discord.TextStyle.paragraph, required=False)
    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try: val = float(self.amount.value)
        except ValueError: return await interaction.followup.send("❌ Неверное число.", ephemeral=True)
        is_income = "пополн" in self.trans_type.value.lower()
        try:
            new_family, new_total = await update_family_balance(val, "income" if is_income else "expense", interaction.user.id, interaction.user.display_name)
            if interaction.guild:
                await log_treasury_action(interaction.guild, "Пополнение" if is_income else "Снятие", interaction.user, val, self.comment.value or "Без комментария", discord.Color.green() if is_income else discord.Color.red())
                await sync_treasury_channel(interaction.guild)
            await interaction.followup.send(f"✅ Готово.\n👪 Семейный: {new_family:,.2f} $\n💵 Общая: {new_total:,.2f} $", ephemeral=True)
        except ValueError as e: await interaction.followup.send(f"❌ {e}", ephemeral=True)

class TreasuryResetModal(discord.ui.Modal, title="Сброс казны"):
    confirm = discord.ui.TextInput(label="Введите RESET", required=True)
    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if self.confirm.value.strip().upper() != "RESET": return await interaction.followup.send("❌ Неверный код.", ephemeral=True)
        await reset_treasury()
        if interaction.guild:
            await log_treasury_action(interaction.guild, "СБРОС", interaction.user, 0.0, "Обнулено", discord.Color.dark_red())
            await sync_treasury_channel(interaction.guild)
        await interaction.followup.send("✅ Сброшено.", ephemeral=True)

class CreateGoalModal(discord.ui.Modal, title="Новая Цель"):
    goal_title = discord.ui.TextInput(label="Название", placeholder="Автопарк")
    target_amount = discord.ui.TextInput(label="Сумма", placeholder="100000")
    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try: target = float(self.target_amount.value)
        except ValueError: return await interaction.followup.send("❌ Неверное число.", ephemeral=True)
        await db_exec("INSERT INTO savings_goals (title, target_amount, created_by) VALUES (?, ?, ?)", (self.goal_title.value, target, interaction.user.id), commit=True)
        if interaction.guild: await sync_treasury_channel(interaction.guild)
        await interaction.followup.send(f"🎯 Цель {self.goal_title.value} создана!", ephemeral=True)

class RequestFundsModal(discord.ui.Modal, title="Запрос средств"):
    amount = discord.ui.TextInput(label="Сумма ($)", placeholder="15000", required=True)
    reason = discord.ui.TextInput(label="Причина", style=discord.TextStyle.paragraph, required=True)
    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try: val = float(self.amount.value)
        except ValueError: return await interaction.followup.send("❌ Неверное число.", ephemeral=True)
        if interaction.guild:
            approval_channel = await get_channel_safe(interaction.guild, APPROVAL_CHANNEL_ID)
            if approval_channel:
                embed = discord.Embed(title="📩 Заявка на средства", color=discord.Color.orange(), timestamp=datetime.datetime.now(datetime.timezone.utc))
                embed.add_field(name="Заявитель", value=interaction.user.mention, inline=True)
                embed.add_field(name="Сумма", value=f"**{val:,.2f} $**", inline=True)
                embed.add_field(name="Причина", value=truncate_text(self.reason.value, 1000), inline=False)
                embed.set_footer(text=FOOTER_TEXT)
                try: await approval_channel.send(embed=embed)
                except discord.HTTPException: pass
            await log_treasury_action(interaction.guild, "Запрос", interaction.user, val, self.reason.value, discord.Color.gold())
        await interaction.followup.send("✅ Заявка отправлена!", ephemeral=True)

class PawPanelView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label="Изменить Баллы", style=discord.ButtonStyle.success, emoji="⭐", custom_id="paw_edit_points")
    async def edit_points(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not check_paw_admin(interaction.user): return await interaction.response.send_message("❌ Нет прав.", ephemeral=True)
        view = discord.ui.View(timeout=60)
        view.add_item(PawUserSelect())
        await interaction.response.send_message("Выберите пользователя:", view=view, ephemeral=True)
    @discord.ui.button(label="Обновить Список", style=discord.ButtonStyle.secondary, emoji="🔄", custom_id="paw_refresh")
    async def refresh_list(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild: return await interaction.response.send_message("❌ Только на сервере.", ephemeral=True)
        try: await interaction.response.edit_message(embed=await build_paw_embed(interaction.guild), view=self)
        except Exception: await interaction.response.send_message("❌ Ошибка обновления.", ephemeral=True)

class PawUserSelect(discord.ui.UserSelect):
    def __init__(self): super().__init__(placeholder="Участник...", min_values=1, max_values=1)
    async def callback(self, interaction: discord.Interaction):
        if not check_paw_admin(interaction.user): return await interaction.response.send_message("❌ Нет прав.", ephemeral=True)
        await interaction.response.send_modal(PawEditPointsModal(self.values[0]))

class PawEditPointsModal(discord.ui.Modal, title="Изменение Баллов"):
    points = discord.ui.TextInput(label="Баллы", placeholder="50", required=True)
    def __init__(self, target_member: discord.Member):
        super().__init__()
        self.target_member = target_member
    async def on_submit(self, interaction: discord.Interaction):
        if not check_paw_admin(interaction.user): return await interaction.response.send_message("❌ Нет прав.", ephemeral=True)
        try: pts = int(self.points.value)
        except ValueError: return await interaction.response.send_message("❌ Число!", ephemeral=True)
        rank, dept = get_member_rank_and_dept(self.target_member)
        await db_exec("INSERT INTO paw_family (user_id, username, rank, dept, points) VALUES (?, ?, ?, ?, ?) ON CONFLICT(user_id) DO UPDATE SET points = excluded.points, username = excluded.username, rank = excluded.rank, dept = excluded.dept", (self.target_member.id, self.target_member.display_name, rank, dept, pts), commit=True)
        await interaction.response.send_message(f"✅ {self.target_member.mention} теперь имеет **{pts}** баллов!", ephemeral=True)
        if interaction.guild: await update_registry_message(interaction.guild)

class ApplicationsPanelView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label="Подать в Семью Paw", style=discord.ButtonStyle.primary, emoji="🐾", custom_id="app_paw_fam")
    async def apply_family(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(PawFamilyAppModal())

class DeptSelectionView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label="Отдел FARM", style=discord.ButtonStyle.success, emoji="🌾", custom_id="btn_open_farm")
    async def open_farm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(FarmAppModal())
    @discord.ui.button(label="Отдел HR", style=discord.ButtonStyle.primary, emoji="👥", custom_id="btn_open_hr")
    async def open_hr(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(HRAppModal())

class PawFamilyAppModal(discord.ui.Modal, title="Заявка в Семью Paw"):
    name_id = discord.ui.TextInput(label="Имя Фамилия | ID", placeholder="John Doe | 12345", required=True)
    ooc_name = discord.ui.TextInput(label="OOC Имя", placeholder="Иван Иванов", required=True)
    birth_date = discord.ui.TextInput(label="Дата рождения (ДД.ММ.ГГГГ)", placeholder="01.01.2000", required=True)
    age = discord.ui.TextInput(label="Возраст (OOC / IC)", placeholder="18 / 25", required=True)
    about = discord.ui.TextInput(label="О себе", style=discord.TextStyle.paragraph, required=True)
    async def on_submit(self, interaction: discord.Interaction):
        user_id = interaction.user.id
        if await is_on_cooldown(user_id): return await interaction.response.send_message("❌ Кулдаун 24ч.", ephemeral=True)
        try: ooc_age = int(self.age.value.split("/")[0].strip())
        except ValueError: ooc_age = 18
        if ooc_age < 16:
            await set_cooldown(user_id, 24)
            return await interaction.response.send_message("❌ Возраст слишком мал.", ephemeral=True)
        guild = interaction.guild
        if not guild: return await interaction.response.send_message("❌ Только на сервере.", ephemeral=True)
        mod_channel = await get_channel_safe(guild, FAMILY_MOD_CHAT_ID)
        if not mod_channel: return await interaction.response.send_message("❌ Канал не найден.", ephemeral=True)
        embed = discord.Embed(title="🐾 Новая Заявка в Семью Paw", color=discord.Color.purple(), timestamp=datetime.datetime.now(datetime.timezone.utc))
        embed.add_field(name="Кандидат", value=interaction.user.mention, inline=False)
        embed.add_field(name="Данные (IC)", value=truncate_text(self.name_id.value, 1000), inline=True)
        embed.add_field(name="Данные (OOC)", value=f"Имя: {self.ooc_name.value}\nДР: {self.birth_date.value}", inline=True)
        embed.add_field(name="Возраст", value=truncate_text(self.age.value, 100), inline=True)
        embed.add_field(name="Информация", value=truncate_text(self.about.value, 1000), inline=False)
        embed.set_footer(text=FOOTER_TEXT)
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Одобрить ✅", style=discord.ButtonStyle.success, custom_id=f"fam_app_approve:{user_id}:{ooc_age}"))
        view.add_item(discord.ui.Button(label="Отклонить ❌", style=discord.ButtonStyle.danger, custom_id=f"fam_app_reject:{user_id}"))
        try:
            await mod_channel.send(embed=embed, view=view)
            await interaction.response.send_message("✅ Заявка отправлена!", ephemeral=True)
        except discord.HTTPException: await interaction.response.send_message("❌ Ошибка отправки.", ephemeral=True)

class FarmAppModal(discord.ui.Modal, title="Заявка в отдел FARM"):
    q1 = discord.ui.TextInput(label="1. Имя Фамилия | ID", placeholder="John Doe | 12345", required=True)
    q2 = discord.ui.TextInput(label="2. Что хотите получить?", style=discord.TextStyle.paragraph, required=True)
    q3 = discord.ui.TextInput(label="3. Почему вы?", style=discord.TextStyle.paragraph, required=True)
    async def on_submit(self, interaction: discord.Interaction):
        await send_dept_application(interaction, "Farm", MOD_FARM_CHANNEL_ID, [self.q1.value, self.q2.value, self.q3.value])

class HRAppModal(discord.ui.Modal, title="Заявка в отдел HR"):
    q1 = discord.ui.TextInput(label="1. Имя Фамилия | ID", placeholder="John Doe | 12345", required=True)
    q2 = discord.ui.TextInput(label="2. Что хотите получить?", style=discord.TextStyle.paragraph, required=True)
    q3 = discord.ui.TextInput(label="3. Почему вы?", style=discord.TextStyle.paragraph, required=True)
    q4 = discord.ui.TextInput(label="4. Возраст принятия?", placeholder="Укажите...", required=True)
    async def on_submit(self, interaction: discord.Interaction):
        await send_dept_application(interaction, "HR", MOD_HR_CHANNEL_ID, [self.q1.value, self.q2.value, self.q3.value, self.q4.value])

async def send_dept_application(interaction: discord.Interaction, dept_type: str, channel_id: int, answers: list):
    guild = interaction.guild
    if not guild: return await interaction.response.send_message("❌ Только на сервере.", ephemeral=True)
    ch = await get_channel_safe(guild, channel_id)
    if not ch: return await interaction.response.send_message(f"❌ Канал {dept_type} не найден.", ephemeral=True)
    titles = ["1. Имя Фамилия | ID", "2. Что хотите получить?", "3. Почему вы?", "4. Знание возраста"]
    embed = discord.Embed(title=f"{'🌾' if dept_type == 'Farm' else '👥'} Заявка в {dept_type}", color=discord.Color.gold() if dept_type == "Farm" else discord.Color.blue(), timestamp=datetime.datetime.now(datetime.timezone.utc))
    embed.add_field(name="Кандидат", value=interaction.user.mention, inline=False)
    for i, answer in enumerate(answers): embed.add_field(name=titles[i], value=truncate_text(answer, 1000), inline=False)
    embed.set_footer(text=FOOTER_TEXT)
    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="Принять ✅", style=discord.ButtonStyle.success, custom_id=f"dept_app_approve:{interaction.user.id}:{dept_type}"))
    view.add_item(discord.ui.Button(label="Отклонить ❌", style=discord.ButtonStyle.danger, custom_id=f"dept_app_reject:{interaction.user.id}:{dept_type}"))
    if dept_type == "HR": view.add_item(discord.ui.Button(label="Обзвон 📞", style=discord.ButtonStyle.primary, custom_id=f"dept_app_interview:{interaction.user.id}:HR"))
    pings = f"<@{DEPT_PING_USER_ID}> <@&{DEPT_PING_ROLE_ID}>"
    try:
        await ch.send(content=f"Новая заявка! {pings}", embed=embed, view=view)
        await interaction.response.send_message(f"✅ Заявка в {dept_type} отправлена!", ephemeral=True)
    except discord.HTTPException: await interaction.response.send_message("❌ Ошибка отправки.", ephemeral=True)

class FamilyRejectReasonModal(discord.ui.Modal, title="Причина отклонения"):
    reason = discord.ui.TextInput(label="Причина", style=discord.TextStyle.paragraph, required=True)
    def __init__(self, applicant_id: int):
        super().__init__()
        self.applicant_id = applicant_id
    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        reason = truncate_text(self.reason.value, 1000)
        guild = interaction.guild
        if guild:
            member = guild.get_member(self.applicant_id)
            if member:
                try: await member.send(f"❌ Заявка в Paw отклонена.\nПричина: {reason}")
                except discord.Forbidden: pass
        if interaction.message and interaction.message.embeds:
            embed = interaction.message.embeds[0]
            embed.color = discord.Color.red()
            embed.title = f"❌ Отклонено | {embed.title}"
            embed.add_field(name="Проверил", value=interaction.user.mention, inline=True)
            embed.add_field(name="Причина", value=reason, inline=False)
            try: await interaction.message.edit(embed=embed, view=None)
            except discord.HTTPException: pass
        await interaction.followup.send("❌ Отклонено.", ephemeral=True)

class DecisionReasonModal(discord.ui.Modal):
    reason = discord.ui.TextInput(label="Причина решения", style=discord.TextStyle.paragraph, required=True)
    def __init__(self, action: str, applicant_id: int, dept_type: str):
        super().__init__(title=f"Причина: {action}")
        self.action, self.applicant_id, self.dept_type = action, applicant_id, dept_type
    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        member = guild.get_member(self.applicant_id) if guild else None
        reason = truncate_text(self.reason.value, 1000)
        if not interaction.message or not interaction.message.embeds: return await interaction.followup.send("❌ Ошибка.", ephemeral=True)
        embed = interaction.message.embeds[0]
        if self.action == "Принято":
            embed.color = discord.Color.green()
            embed.title = f"✅ Принято | {embed.title}"
            if guild and member:
                role = guild.get_role(HR_ROLE_ID if self.dept_type == "HR" else FARM_ROLE_ID)
                if role:
                    try: await member.add_roles(role, reason=f"Принят в {self.dept_type}")
                    except discord.HTTPException: pass
                await update_registry_message(guild)
        else:
            embed.color = discord.Color.red()
            embed.title = f"❌ Отклонено | {embed.title}"
        embed.add_field(name="Проверил", value=interaction.user.mention, inline=True)
        embed.add_field(name="Причина", value=reason, inline=False)
        try: await interaction.message.edit(embed=embed, view=None)
        except discord.HTTPException: pass
        if member:
            try: await member.send(f"Ваша заявка в **{self.dept_type}** была **{self.action.lower()}**.\nПричина: {reason}")
            except discord.Forbidden: pass
        await interaction.followup.send("✅ Решение сохранено.", ephemeral=True)

# =====================================================================
# HR ОТЧЕТЫ
# =====================================================================
class HRActivitySelectView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label="Принятие участника", style=discord.ButtonStyle.success, emoji="👤", custom_id="hr_act_invite")
    async def act_invite(self, interaction: discord.Interaction, button: discord.ui.Button):
        view = discord.ui.View(timeout=60)
        view.add_item(HRNewbieSelect())
        await interaction.response.send_message("Выберите участника:", view=view, ephemeral=True)
    @discord.ui.button(label="Объявление", style=discord.ButtonStyle.primary, emoji="📢", custom_id="hr_act_ad")
    async def act_ad(self, interaction: discord.Interaction, button: discord.ui.Button):
        hr_expected_uploads[interaction.user.id] = ("Объявление", interaction, datetime.datetime.now(datetime.timezone.utc))
        await interaction.response.send_message("📸 Отправьте скриншот в этот чат.", ephemeral=True)
    @discord.ui.button(label="Маркетплейс", style=discord.ButtonStyle.secondary, emoji="🛒", custom_id="hr_act_market")
    async def act_market(self, interaction: discord.Interaction, button: discord.ui.Button):
        hr_expected_uploads[interaction.user.id] = ("Маркетплейс", interaction, datetime.datetime.now(datetime.timezone.utc))
        await interaction.response.send_message("📸 Отправьте скриншот в этот чат.", ephemeral=True)

class HRNewbieSelect(discord.ui.UserSelect):
    def __init__(self): super().__init__(placeholder="Участник...", min_values=1, max_values=1)
    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        selected = self.values[0]
        guild = interaction.guild
        if not guild: return await interaction.followup.send("❌ Только на сервере.", ephemeral=True)
        target_ch = await get_channel_safe(guild, HR_REPORT_CHANNEL_ID)
        mod_ch = await get_channel_safe(guild, HR_MOD_CHANNEL_ID)
        if not target_ch or not mod_ch: return await interaction.followup.send("❌ Каналы не найдены.", ephemeral=True)
        embed = discord.Embed(title="📊 Отчет HR | Инвайтинг", color=discord.Color.blue(), timestamp=datetime.datetime.now(datetime.timezone.utc))
        embed.add_field(name="Кто отправил", value=interaction.user.mention, inline=False)
        embed.add_field(name="Принятый", value=selected.mention, inline=False)
        embed.set_footer(text=FOOTER_TEXT)
        try:
            user_msg = await target_ch.send(embed=embed)
            view = discord.ui.View(timeout=None)
            view.add_item(discord.ui.Button(label="Одобрить ✅", style=discord.ButtonStyle.success, custom_id=f"rep_app:{interaction.user.id}:{user_msg.id}:{HR_REPORT_CHANNEL_ID}:0"))
            view.add_item(discord.ui.Button(label="Отклонить ❌", style=discord.ButtonStyle.danger, custom_id=f"rep_rej:{interaction.user.id}:{user_msg.id}:{HR_REPORT_CHANNEL_ID}"))
            await mod_ch.send(embed=embed, view=view)
            await notify_hr_achievement(guild, interaction.user, "Рекрутёр", f"Принят {selected.mention}")
            await interaction.followup.send(f"✅ Отчет по {selected.mention} отправлен!", ephemeral=True)
        except discord.HTTPException: await interaction.followup.send("❌ Ошибка отправки.", ephemeral=True)

class HRAdDetailsModal(discord.ui.Modal, title="Форма: Объявление"):
    cost = discord.ui.TextInput(label="Стоимость ($)", placeholder="5000", required=True)
    def __init__(self, source_message=None):
        super().__init__()
        self.source_message = source_message
    async def on_submit(self, interaction: discord.Interaction):
        await process_hr_report(interaction, "Объявление", self.cost.value, 0, self.source_message)

class HRMarketDetailsModal(discord.ui.Modal, title="Форма: Маркетплейс"):
    cost = discord.ui.TextInput(label="Стоимость ($)", placeholder="15000", required=True)
    duration = discord.ui.TextInput(label="Срок (ч)", placeholder="24", required=True)
    def __init__(self, source_message=None):
        super().__init__()
        self.source_message = source_message
    async def on_submit(self, interaction: discord.Interaction):
        try: hours = float(self.duration.value.replace(',', '.'))
        except ValueError: return await interaction.response.send_message("❌ Число!", ephemeral=True)
        if hours <= 0 or hours > 8760: return await interaction.response.send_message("❌ Неверный срок.", ephemeral=True)
        await process_hr_report(interaction, "Маркетплейс", self.cost.value, hours, self.source_message)

class ReportRejectModal(discord.ui.Modal, title="Причина отклонения отчета"):
    reason = discord.ui.TextInput(label="Причина", style=discord.TextStyle.paragraph, required=True)
    def __init__(self, author_id, original_msg_id, target_channel_id):
        super().__init__()
        self.author_id, self.original_msg_id, self.target_channel_id = author_id, original_msg_id, target_channel_id
    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        reason = truncate_text(self.reason.value, 1000)
        if interaction.message and interaction.message.embeds:
            embed = interaction.message.embeds[0]
            embed.color = discord.Color.red()
            embed.title = f"❌ Отклонено | {embed.title.replace('📊 ', '')}"
            embed.add_field(name="Проверил", value=interaction.user.mention, inline=True)
            embed.add_field(name="Причина", value=reason, inline=False)
            try: await interaction.message.edit(embed=embed, view=None)
            except discord.HTTPException: pass
        orig_ch = await get_channel_safe(guild, self.target_channel_id)
        if orig_ch:
            try:
                msg = await orig_ch.fetch_message(self.original_msg_id)
                await msg.edit(embed=embed)
            except discord.HTTPException: pass
        if guild:
            author = guild.get_member(self.author_id)
            if author:
                try: await author.send(f"❌ Отчет отклонен: {interaction.user.mention}\nПричина: {reason}")
                except discord.Forbidden: pass
        await interaction.followup.send("❌ Отклонено.", ephemeral=True)

async def process_hr_report(interaction: discord.Interaction, report_type: str, cost: str, duration: float = 0, source_message=None):
    await interaction.response.defer(ephemeral=True)
    uid = interaction.user.id
    if uid not in hr_pending_uploads: return await interaction.followup.send("❌ Скриншот не найден.", ephemeral=True)
    file_bytes, filename, _ = hr_pending_uploads.pop(uid)
    target_ch = await get_channel_safe(interaction.guild, HR_REPORT_CHANNEL_ID)
    mod_ch = await get_channel_safe(interaction.guild, HR_MOD_CHANNEL_ID)
    if not target_ch or not mod_ch: return await interaction.followup.send("❌ Каналы не найдены.", ephemeral=True)
    try:
        temp_file = discord.File(fp=io.BytesIO(file_bytes), filename=filename)
        temp_msg = await target_ch.send(file=temp_file)
        image_url = temp_msg.attachments[0].url
        await asyncio.sleep(1)
        await temp_msg.delete()
    except Exception as e:
        logger.error(f"Error uploading image: {e}")
        return await interaction.followup.send("❌ Ошибка при обработке изображения.", ephemeral=True)
    embed = discord.Embed(title=f"📊 Отчет HR | {report_type}", color=discord.Color.blue() if report_type == "Маркетплейс" else discord.Color.green(), timestamp=datetime.datetime.now(datetime.timezone.utc))
    embed.add_field(name="Кто отправил", value=interaction.user.mention, inline=False)
    embed.add_field(name="Проверка", value=f"<@{CHECKER_USER_ID}> <@&{CHECKER_ROLE_ID}>", inline=False)
    embed.add_field(name="Стоимость", value=f"**{truncate_text(cost, 900)} $**", inline=False)
    if report_type == "Маркетплейс" and duration > 0: embed.add_field(name="Срок", value=f"**{duration} ч.**", inline=False)
    embed.set_image(url=image_url)
    embed.set_footer(text=FOOTER_TEXT)
    try:
        user_msg = await target_ch.send(embed=embed)
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Одобрить ✅", style=discord.ButtonStyle.success, custom_id=f"rep_app:{uid}:{user_msg.id}:{HR_REPORT_CHANNEL_ID}:{duration}"))
        view.add_item(discord.ui.Button(label="Отклонить ❌", style=discord.ButtonStyle.danger, custom_id=f"rep_rej:{uid}:{user_msg.id}:{HR_REPORT_CHANNEL_ID}"))
        await mod_ch.send(embed=embed, view=view)
        await notify_hr_achievement(target_ch.guild, interaction.user, "Рекламный агент", f"Реклама {duration} ч." if report_type == "Маркетплейс" else "Объявление")
        if source_message:
            try: await source_message.delete()
            except Exception: pass
        await interaction.followup.send(f"✅ Отчет {report_type} отправлен!", ephemeral=True)
    except discord.HTTPException: await interaction.followup.send("❌ Ошибка при отправке.", ephemeral=True)

# =====================================================================
# ДОСТИЖЕНИЯ
# =====================================================================
class FarmAchievementView(discord.ui.View):
    def __init__(self): super().__init__(timeout=None)
    @discord.ui.button(label="Выполнить достижение (FARM)", style=discord.ButtonStyle.success, emoji="🏆", custom_id="btn_claim_farm_achieve")
    async def claim_farm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(FarmAchievementClaimModal())

class FarmAchievementClaimModal(discord.ui.Modal, title="Заявка на достижение"):
    ach_name = discord.ui.TextInput(label="Название достижения", placeholder="ЯЯЯЯЯЗЬ / КАМЕНЩИК", required=True)
    proof = discord.ui.TextInput(label="Доказательства", style=discord.TextStyle.paragraph, required=True)
    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        log_thread = await get_channel_safe(interaction.guild, ACHIEVEMENTS_LOG_THREAD_ID)
        if not log_thread: return await interaction.followup.send("❌ Ветка достижений не найдена.", ephemeral=True)
        embed = discord.Embed(title="🏆 Заявка на выполнение достижения FARM", color=discord.Color.gold(), timestamp=datetime.datetime.now(datetime.timezone.utc))
        embed.add_field(name="Участник", value=interaction.user.mention, inline=True)
        embed.add_field(name="Достижение", value=truncate_text(self.ach_name.value, 200), inline=True)
        embed.add_field(name="Доказательства", value=truncate_text(self.proof.value, 1000), inline=False)
        embed.set_footer(text=FOOTER_TEXT)
        try:
            await log_thread.send(content=f"<@{CHECKER_USER_ID}> <@&{CHECKER_ROLE_ID}> Новая заявка!", embed=embed)
            await interaction.followup.send(f"✅ Заявка отправлена! {log_thread.mention}", ephemeral=True)
        except discord.HTTPException: await interaction.followup.send("❌ Ошибка при отправке.", ephemeral=True)

async def notify_hr_achievement(guild: discord.Guild, user: discord.User | discord.Member, ach_title: str, details: str):
    ch_hr = await get_channel_safe(guild, ACHIEVEMENTS_HR_CHANNEL)
    if not ch_hr: return
    embed = discord.Embed(title=f"📈 Активность HR: {ach_title}", color=discord.Color.blue(), timestamp=datetime.datetime.now(datetime.timezone.utc))
    embed.add_field(name="Сотрудник", value=user.mention, inline=True)
    embed.add_field(name="Детали", value=truncate_text(details, 1000), inline=False)
    embed.set_footer(text=FOOTER_TEXT)
    try:
        thread = await ch_hr.create_thread(name=f"HR Достижение - {user.display_name}", type=discord.ChannelType.public_thread, auto_archive_duration=1440)
        await thread.send(content=f"<@{CHECKER_USER_ID}> <@&{CHECKER_ROLE_ID}> Уведомление!", embed=embed)
    except Exception: pass

async def publish_achievements(guild: discord.Guild):
    main_embed = discord.Embed(title="🏆 Достижения с выплатами", description="Выполняйте задания и отправляйте доказательства!", color=discord.Color.purple())
    main_embed.add_field(name="Основной состав", value=f"<@&{MAIN_FAMILY_ROLE_ID}>\n• Почтальон\n• Тюнинг\n• 2 Warn\n• Старший состав гос.", inline=False)
    main_embed.set_image(url=ACHIEVEMENT_GIF_URL)
    main_embed.set_footer(text=FOOTER_TEXT)
    hr_embed = discord.Embed(title="👥 Достижения для HR", color=discord.Color.blue())
    hr_embed.add_field(name="Задачи", value=f"<@&{HR_ROLE_ID}>\n• **Рекрутёр** (5/10/15/20)\n• **Рекламный агент**", inline=False)
    hr_embed.set_footer(text=FOOTER_TEXT)
    farm_embed = discord.Embed(title="🌾 Достижения для Farm", color=discord.Color.gold())
    farm_embed.add_field(name="Задачи", value=f"<@&{FARM_ROLE_ID}>\n• **ЯЯЯЯЯЗЬ**\n• **КАМЕНЩИК**\n• **Дальнобойщик**", inline=False)
    farm_embed.set_footer(text=FOOTER_TEXT)
    for channel_id, embed, view in [(ACHIEVEMENTS_MAIN_CHANNEL, main_embed, None), (ACHIEVEMENTS_FARM_CHANNEL, farm_embed, FarmAchievementView()), (ACHIEVEMENTS_HR_CHANNEL, hr_embed, None)]:
        channel = await get_channel_safe(guild, channel_id)
        if channel:
            try: await channel.send(embed=embed, view=view)
            except discord.HTTPException: pass

# =====================================================================
# МОДУЛЬ МАРКЕТПЛЕЙСА
# =====================================================================
class MarketplaceAPI:
    def __init__(self):
        self.base_url = MAJESTIC_API_URL
        self.api_key = MAJESTIC_API_KEY
        self.server_id = SERVER_ID

    async def fetch_market_data(self, endpoint: str):
        if not self.api_key or not self.base_url:
            return None
        url = f"{self.base_url}{endpoint}/{self.server_id}"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(url, headers=headers, timeout=10) as response:
                    if response.status == 200:
                        return await response.json()
                    return None
        except Exception as e:
            logger.error(f"API Request Error: {e}")
            return None

class MarketSearchModal(discord.ui.Modal, title="Поиск товара на Маркетплейсе"):
    query = discord.ui.TextInput(label="Название товара", placeholder="Например: BMW M5", required=True)
    category = discord.ui.TextInput(label="Категория", placeholder="Транспорт / Предметы / Дома / Одежда", required=True)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        cat_map = {
            "транспорт": "/v1/ext/marketplace/vehicles",
            "предметы": "/v1/ext/marketplace/items",
            "дома": "/v1/ext/marketplace/houses",
            "одежда": "/v1/ext/marketplace/clothes"
        }
        endpoint = cat_map.get(self.category.value.lower())
        if not endpoint:
            return await interaction.followup.send("❌ Неверная категория. Используйте: Транспорт, Предметы, Дома или Одежда.", ephemeral=True)
        
        data = await bot.market_api.fetch_market_data(endpoint)
        if not data:
            return await interaction.followup.send("❌ Не удалось получить данные. Проверьте URL API в .env", ephemeral=True)
        
        items_list = data if isinstance(data, list) else data.get("data", [])
        search_q = self.query.value.lower()
        filtered = [i for i in items_list if search_q in i.get("name", "").lower()]
        
        if not filtered:
            return await interaction.followup.send("🔍 Ничего не найдено по вашему запросу.", ephemeral=True)
        
        embed = discord.Embed(title=f"🔍 Результаты поиска: {self.query.value}", color=discord.Color.gold(), timestamp=datetime.datetime.now(datetime.timezone.utc))
        results = [f"• {i.get('name')}: **{i.get('price')} $**" for i in filtered[:15]]
        add_chunked_embed_field(embed, "Найденные товары", results)
        embed.set_footer(text=FOOTER_TEXT)
        await interaction.followup.send(embed=embed, ephemeral=True)

class MarketplacePanelView(discord.ui.View):
    def __init__(self, bot_instance):
        super().__init__(timeout=None)
        self.bot = bot_instance

    async def process_market_request(self, interaction: discord.Interaction, endpoint: str, title: str):
        if not (check_paw_admin(interaction.user) or (isinstance(interaction.user, discord.Member) and any(role.id == TREASURY_ACCESS_ROLE_ID for role in interaction.user.roles))):
            return await interaction.response.send_message("❌ Доступно только руководству и отделу Fin.", ephemeral=True)

        await interaction.response.defer(ephemeral=False)
        data = await self.bot.market_api.fetch_market_data(endpoint)
        if not data:
            return await interaction.followup.send("❌ Ошибка API. Не удалось получить данные. Проверьте настройки .env", ephemeral=True)

        embed = discord.Embed(title=f"📈 Маркетплейс: {title}", color=discord.Color.blue(), timestamp=datetime.datetime.now(datetime.timezone.utc))
        items = []
        if isinstance(data, list):
            for item in data: items.append(f"• {item.get('name', 'Неизвестно')}: **{item.get('price', '0')} $**")
        elif isinstance(data, dict) and "data" in data:
            for item in data["data"]: items.append(f"• {item.get('name', 'Неизвестно')}: **{item.get('price', '0')} $**")
        
        if not items: embed.description = "На маркетплейсе сейчас пусто."
        else: add_chunked_embed_field(embed, "Текущие предложения", items)
        embed.set_footer(text=FOOTER_TEXT)
        await interaction.followup.send(embed=embed)

    @discord.ui.button(label="Автомобили", style=discord.ButtonStyle.primary, emoji="🚗", custom_id="market_btn_cars")
    async def cars_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.process_market_request(interaction, "/v1/ext/marketplace/vehicles", "Транспорт")

    @discord.ui.button(label="Предметы", style=discord.ButtonStyle.secondary, emoji="📦", custom_id="market_btn_items")
    async def items_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.process_market_request(interaction, "/v1/ext/marketplace/items", "Предметы")

    @discord.ui.button(label="Дома", style=discord.ButtonStyle.success, emoji="🏠", custom_id="market_btn_houses")
    async def houses_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.process_market_request(interaction, "/v1/ext/marketplace/houses", "Дома")

    @discord.ui.button(label="Одежда", style=discord.ButtonStyle.danger, emoji="👕", custom_id="market_btn_clothes")
    async def clothes_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.process_market_request(interaction, "/v1/ext/marketplace/clothes", "Одежда")

    @discord.ui.button(label="Поиск", style=discord.ButtonStyle.gray, emoji="🔍", custom_id="market_btn_search")
    async def search_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(MarketSearchModal())

# =====================================================================
# БОТ
# =====================================================================
class PawBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        super().__init__(command_prefix="!", intents=intents)
        self.market_api = MarketplaceAPI()

    async def setup_hook(self):
        self.add_view(ControlPanelView())
        self.add_view(PawPanelView())
        self.add_view(ApplicationsPanelView())
        self.add_view(DeptSelectionView())
        self.add_view(HRActivitySelectView())
        self.add_view(FarmAchievementView())
        
        minute_update_task.start()
        await self.tree.sync()
        logger.info("Бот готов! Slash команды синхронизированы.")

bot = PawBot()

# --- ЛОГИКА ПОЗДРАВЛЕНИЙ ---
async def perform_birthday_greetings(guild: discord.Guild):
    now_msk = datetime.datetime.now(MSK_TZ)
    today_date = now_msk.strftime("%d.%m")
    bdays = await db_exec("SELECT user_id FROM birthdays WHERE birth_date = ?", (today_date,), fetchall=True)
    if not bdays: return 0
    notify_ch = await get_channel_safe(guild, BDAY_NOTIFY_CHANNEL_ID)
    count = 0
    for (uid,) in bdays:
        member = guild.get_member(uid)
        if member:
            if notify_ch:
                embed_bd = discord.Embed(title="🎂 С ДНЕМ РОЖДЕНИЯ!", description=f"{member.mention}, поздравляем тебя с твоим праздником! Желаем всего самого наилучшего! 🎉🎁", color=discord.Color.magenta())
                embed_bd.set_footer(text=FOOTER_TEXT)
                try: await notify_ch.send(content=f"{member.mention} <@&{BDAY_ROLE_ID}>", embed=embed_bd)
                except discord.HTTPException: pass
            try:
                dm_embed = discord.Embed(title="🎉 Поздравление от семьи Paw!", description=f"Привет, {member.display_name}! Сегодня твой день рождения! Поздравляем тебя и желаем удачи, счастья и успехов во всем! 🎂🎁", color=discord.Color.magenta())
                dm_embed.set_footer(text=FOOTER_TEXT)
                await member.send(embed=dm_embed)
            except discord.Forbidden: pass
            count += 1
    return count

@bot.tree.command(name="set_birthday", description="Установить дату своего дня рождения")
async def set_birthday(interaction: discord.Interaction, date: str):
    date = date.strip()
    if len(date) != 5 or date[2] != ".":
        return await interaction.response.send_message("❌ Неверный формат! Используйте ДД.ММ (например 25.12)", ephemeral=True)
    await db_exec("INSERT OR REPLACE INTO birthdays (user_id, birth_date) VALUES (?, ?)", (interaction.user.id, date), commit=True)
    log_ch = await get_channel_safe(interaction.guild, BDAY_LOG_CHANNEL_ID)
    if log_ch: await log_ch.send(f"📅 {interaction.user.mention} установил дату рождения: `{date}`")
    await interaction.response.send_message(f"✅ Дата рождения `{date}` успешно сохранена!", ephemeral=True)

@bot.tree.command(name="set_birthday_admin", description="Установить дату рождения другому человеку (Админ)")
@app_commands.default_permissions(administrator=True)
async def set_birthday_admin(interaction: discord.Interaction, member: discord.Member, date: str):
    date = date.strip()
    if len(date) != 5 or date[2] != ".":
        return await interaction.response.send_message("❌ Неверный формат! Используйте ДД.ММ", ephemeral=True)
    await db_exec("INSERT OR REPLACE INTO birthdays (user_id, birth_date) VALUES (?, ?)", (member.id, date), commit=True)
    log_ch = await get_channel_safe(interaction.guild, BDAY_LOG_CHANNEL_ID)
    if log_ch: await log_ch.send(f"📅 Администратор {interaction.user.mention} установил дату рождения для {member.mention}: `{date}`")
    await interaction.response.send_message(f"✅ Дата рождения для {member.mention} установлена на `{date}`", ephemeral=True)

@bot.tree.command(name="force_birthday", description="Принудительно поздравить всех сегодняшних именинников (по МСК)")
@app_commands.default_permissions(administrator=True)
async def force_birthday(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    today_date = datetime.datetime.now(MSK_TZ).strftime("%d.%m")
    count = await perform_birthday_greetings(interaction.guild)
    if count > 0: await interaction.followup.send(f"✅ Поздравлено именинников на дату {today_date} (МСК): {count}!", ephemeral=True)
    else: await interaction.followup.send(f"❌ На дату {today_date} (МСК) именинников не найдено.", ephemeral=True)

@bot.tree.command(name="giveaway", description="Система розыгрышей")
async def cmd_giveaway(interaction: discord.Interaction, action: str, prize: str = None, minutes: int = None):
    if action.lower() == "start":
        if not prize or not minutes: return await interaction.response.send_message("❌ Используйте: `/giveaway start <приз> <минуты>`", ephemeral=True)
        end_time = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=minutes)
        embed = discord.Embed(title="🎉 РОЗЫГРЫШ! 🎉", description=f"Приз: **{prize}**\n\nДля участия нажмите на реакцию 🎉\nЗавершится: <t:{int(end_time.timestamp())}:R>", color=discord.Color.random())
        embed.set_footer(text=FOOTER_TEXT)
        msg = await interaction.channel.send(embed=embed)
        await msg.add_reaction("🎉")
        await db_exec("INSERT INTO giveaways (prize, end_time, created_by, message_id) VALUES (?, ?, ?, ?)", (prize, end_time.isoformat(), interaction.user.id, msg.id), commit=True)
        await interaction.response.send_message("✅ Розыгрыш запущен!", ephemeral=True)
    else: await interaction.response.send_message("❌ Неизвестное действие. Используйте `start`.", ephemeral=True)

@bot.tree.command(name="setup_online", description="Установить сообщение с мониторингом онлайна")
@app_commands.default_permissions(administrator=True)
async def setup_online(interaction: discord.Interaction):
    embed = discord.Embed(title="🌐 Онлайн сервера", description="Загрузка...", color=discord.Color.green())
    msg = await interaction.channel.send(embed=embed)
    await set_config("online_msg_id", str(msg.id))
    await set_config("online_msg_channel_id", str(interaction.channel.id))
    await interaction.response.send_message("✅ Мониторинг установлен!", ephemeral=True)

@bot.tree.command(name="force_refresh_panels", description="Принудительно обновить все панели (Казна и Реестр)")
@app_commands.default_permissions(administrator=True)
async def force_refresh(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    guild = interaction.guild
    await sync_treasury_channel(guild)
    await update_registry_message(guild)
    await interaction.followup.send("✅ Все панели обновлены!", ephemeral=True)

@bot.tree.command(name="market", description="Открыть панель мониторинга маркетплейса")
async def cmd_market(interaction: discord.Interaction):
    if not (check_paw_admin(interaction.user) or (isinstance(interaction.user, discord.Member) and any(role.id == TREASURY_ACCESS_ROLE_ID for role in interaction.user.roles))):
        return await interaction.response.send_message("❌ Доступно только руководству и отделу Fin.", ephemeral=True)
    embed = discord.Embed(title="📈 МОНИТОРИНГ МАРКЕТПЛЕЙСА", description="Выберите категорию или используйте поиск, чтобы найти товар.", color=discord.Color.blue())
    embed.set_footer(text=FOOTER_TEXT)
    await interaction.response.send_message(embed=embed, view=MarketplacePanelView(bot))

# =====================================================================
# АДМИНИСТРАТИВНЫЕ КОМАНДЫ РАНГОВ (НОВОЕ)
# =====================================================================

@bot.tree.command(name="promote", description="Повысить участника в ранге")
@app_commands.default_permissions(administrator=True)
async def promote(interaction: discord.Interaction, member: discord.Member):
    if not check_paw_admin(interaction.user):
        return await interaction.response.send_message("❌ У вас нет прав администратора Paw.", ephemeral=True)

    current_role_id = None
    for role in member.roles:
        if role.id in RANK_ORDER:
            current_role_id = role.id
            break
    
    if current_role_id is None:
        return await interaction.response.send_message("❌ Пользователь не состоит в иерархии рангов семьи.", ephemeral=True)
    
    current_index = RANK_ORDER.index(current_role_id)
    if current_index >= len(RANK_ORDER) - 1:
        return await interaction.response.send_message("❌ Пользователь уже имеет максимальный ранг!", ephemeral=True)
    
    new_role_id = RANK_ORDER[current_index + 1]
    new_role = interaction.guild.get_role(new_role_id)
    old_role = interaction.guild.get_role(current_role_id)

    if new_role:
        await member.remove_roles(old_role)
        await member.add_roles(new_role)
        
        current_nick = member.display_name
        new_nick_base = current_nick.split('|', 1)[-1] if '|' in current_nick else current_nick
        final_nick = f"{PAW_RANKS_MAP.get(new_role_id, 'Ранг')} | {new_nick_base.strip()}"
        try: await member.edit(nick=final_nick)
        except: pass
        await interaction.response.send_message(f"✅ {member.mention} повышен до **{PAW_RANKS_MAP.get(new_role_id)}**!")
    else: await interaction.response.send_message("❌ Ошибка: роль нового ранга не найдена.", ephemeral=True)

@bot.tree.command(name="demote", description="Понизить участника в ранге")
@app_commands.default_permissions(administrator=True)
async def demote(interaction: discord.Interaction, member: discord.Member):
    if not check_paw_admin(interaction.user):
        return await interaction.response.send_message("❌ У вас нет прав администратора Paw.", ephemeral=True)

    current_role_id = None
    for role in member.roles:
        if role.id in RANK_ORDER:
            current_role_id = role.id
            break
    
    if current_role_id is None:
        return await interaction.response.send_message("❌ Пользователь не состоит в иерархии рангов семьи.", ephemeral=True)
    
    current_index = RANK_ORDER.index(current_role_id)
    if current_index <= 0:
        return await interaction.response.send_message("❌ Пользователь имеет минимальный ранг!", ephemeral=True)
    
    new_role_id = RANK_ORDER[current_index - 1]
    new_role = interaction.guild.get_role(new_role_id)
    old_role = interaction.guild.get_role(current_role_id)

    if new_role:
        await member.remove_roles(old_role)
        await member.add_roles(new_role)
        
        current_nick = member.display_name
        new_nick_base = current_nick.split('|', 1)[-1] if '|' in current_nick else current_nick
        final_nick = f"{PAW_RANKS_MAP.get(new_role_id, 'Ранг')} | {new_nick_base.strip()}"
        try: await member.edit(nick=final_nick)
        except: pass
        await interaction.response.send_message(f"✅ {member.mention} понижен до **{PAW_RANKS_MAP.get(new_role_id)}**!")
    else: await interaction.response.send_message("❌ Ошибка: роль нового ранга не найдена.", ephemeral=True)

@bot.listen("on_message")
async def hr_screenshot_listener(message: discord.Message):
    if message.author.bot or not message.attachments: return
    uid = message.author.id
    if uid in hr_expected_uploads:
        report_type, interaction, ts = hr_expected_uploads[uid]
        if message.channel.id != interaction.channel_id: return
        hr_expected_uploads.pop(uid)
        attachment = message.attachments[0]
        file_bytes = await attachment.read()
        hr_pending_uploads[uid] = (file_bytes, attachment.filename, datetime.datetime.now(datetime.timezone.utc))
        view = discord.ui.View(timeout=300)
        view.add_item(discord.ui.Button(label="Заполнить форму отчета", style=discord.ButtonStyle.primary, custom_id=f"fill_hr_report:{uid}:{report_type}"))
        try:
            await message.delete()
            await message.channel.send(f"{message.author.mention}, 📸 Скриншот принят! Заполните форму.", view=view)
        except discord.HTTPException: pass

@bot.listen("on_interaction")
async def dynamic_buttons_listener(interaction: discord.Interaction):
    if interaction.type != discord.InteractionType.component or not interaction.data: return
    custom_id = interaction.data.get("custom_id", "")
    if not custom_id: return
    try:
        if custom_id.startswith("fam_app_approve:"):
            parts = custom_id.split(":")
            applicant_id, ooc_age = int(parts[1]), int(parts[2])
            await interaction.response.defer(ephemeral=True)
            guild = interaction.guild
            member = guild.get_member(applicant_id) if guild else None
            
            # Парсинг данных из эмбеда заявки
            embed = interaction.message.embeds[0]
            ic_name_raw, ooc_name, bday_raw = "", "Неизвестно", ""
            for field in embed.fields:
                if field.name == "Данные (IC)": ic_name_raw = field.value
                if field.name == "Данные (OOC)":
                    ooc_data = field.value
                    ooc_match = re.search(r"Имя: ([^\n]+)", ooc_data)
                    if ooc_match: ooc_name = ooc_match.group(1).strip()
                    bday_match = re.search(r"ДР: (\d{2}\.\d{2})", ooc_data)
                    if bday_match: bday_raw = bday_match.group(1)

            if member:
                # 1. Роли
                for role_id in (MAIN_FAMILY_ROLE_ID, NEWBIE_ROLE_ID):
                    role = guild.get_role(role_id)
                    if role:
                        try: await member.add_roles(role, reason="Одобрение в Paw")
                        except discord.HTTPException: pass
                
                # 2. Никнейм: Ранг | Имя Фамилия | Имя ООС
                rank_name, _ = get_member_rank_and_dept(member)
                clean_ic = ic_name_raw.split('|')[0].strip() if ic_name_raw else "Unknown"
                new_nick = f"{rank_name} | {clean_ic} | {ooc_name}"
                try: await member.edit(nick=new_nick)
                except: pass

                # 3. Дата рождения (ДД.ММ)
                if bday_raw:
                    await db_exec("INSERT OR REPLACE INTO birthdays (user_id, birth_date) VALUES (?, ?)", (member.id, bday_raw), commit=True)
                
                try: await member.send("🎉 Ваша заявка в Paw одобрена! Добро пожаловать в семью!")
                except discord.Forbidden: pass

            # 4. Приветствие в канал
            welcome_ch = await get_channel_safe(guild, WELCOME_CHANNEL_ID)
            if welcome_ch:
                w_embed = discord.Embed(title="✨ Новый участник семьи!", description=f"Рады приветствовать тебя, {member.mention if member else applicant_id}!", color=discord.Color.from_rgb(255, 182, 193), timestamp=datetime.datetime.now(datetime.timezone.utc))
                w_embed.add_field(name="Имя (IC)", value=clean_ic if member else "Неизвестно", inline=True)
                w_embed.add_field(name="Имя (OOC)", value=ooc_name, inline=True)
                w_embed.set_image(url=ACHIEVEMENT_GIF_URL)
                w_embed.set_footer(text=FOOTER_TEXT)
                await welcome_ch.send(embed=w_embed)

            if 16 <= ooc_age < 18 and guild:
                underage_ch = await get_channel_safe(guild, UNDERAGE_LOG_CHANNEL_ID)
                if underage_ch:
                    embed_u = discord.Embed(title="⚠️ Кандидат с ИС", color=discord.Color.orange(), timestamp=datetime.datetime.now(datetime.timezone.utc))
                    embed_u.add_field(name="Кандидат", value=member.mention if member else f"<@{applicant_id}>", inline=False)
                    embed_u.add_field(name="Возраст", value=str(ooc_age), inline=True)
                    embed_u.set_footer(text=FOOTER_TEXT)
                    try: await underage_ch.send(embed=embed_u)
                    except discord.HTTPException: pass
            if interaction.message and interaction.message.embeds:
                embed = interaction.message.embeds[0]
                embed.color = discord.Color.green()
                embed.title = f"✅ Одобрено | {embed.title}"
                embed.add_field(name="Проверил", value=interaction.user.mention, inline=False)
                try: await interaction.message.edit(embed=embed, view=None)
                except discord.HTTPException: pass
            await interaction.followup.send("✅ Одобрено и обработано!", ephemeral=True)
            if guild: await update_registry_message(guild)
        elif custom_id.startswith("fam_app_reject:"):
            await interaction.response.send_modal(FamilyRejectReasonModal(int(custom_id.split(":")[1])))
        elif custom_id.startswith("dept_app_approve:"):
            parts = custom_id.split(":")
            await interaction.response.send_modal(DecisionReasonModal("Принято", int(parts[1]), parts[2]))
        elif custom_id.startswith("dept_app_reject:"):
            parts = custom_id.split(":")
            await interaction.response.send_modal(DecisionReasonModal("Отклонено", int(parts[1]), parts[2]))
        elif custom_id.startswith("dept_app_interview:"):
            parts = custom_id.split(":")
            applicant_id = int(parts[1])
            await interaction.response.defer(ephemeral=True)
            guild = interaction.guild
            applicant = guild.get_member(applicant_id) if guild else None
            if not applicant: return await interaction.followup.send("❌ Не найден.", ephemeral=True)
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(read_messages=False),
                applicant: discord.PermissionOverwrite(read_messages=True, send_messages=True, connect=True, speak=True),
            }
            hr_role = guild.get_role(HR_ROLE_ID)
            if hr_role: overwrites[hr_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True, connect=True, speak=True)
            try:
                category = await guild.create_category(name=f"Обзвон - {applicant.display_name}", overwrites=overwrites)
                text_ch = await guild.create_text_channel(name="чат-обзвона", category=category)
                await guild.create_voice_channel(name="Голосовой-обзвон", category=category)
                await text_ch.send(f"📞 {applicant.mention}, вызваны на обзвон {interaction.user.mention}.")
                await interaction.followup.send(f"✅ Создано: {text_ch.mention}", ephemeral=True)
            except discord.HTTPException as e: await interaction.followup.send(f"❌ Ошибка: {e}", ephemeral=True)
        elif custom_id.startswith("rep_app:"):
            parts = custom_id.split(":")
            author_id, orig_msg_id, target_ch_id, duration_hours = int(parts[1]), int(parts[2]), int(parts[3]), float(parts[4])
            await interaction.response.defer(ephemeral=True)
            if interaction.message and interaction.message.embeds:
                embed = interaction.message.embeds[0]
                embed.color = discord.Color.green()
                embed.title = f"✅ Одобрено | {embed.title.replace('📊 ', '')}"
                embed.add_field(name="Проверил", value=interaction.user.mention, inline=False)
                try: await interaction.message.edit(embed=embed, view=None)
                except discord.HTTPException: pass
                orig_ch = await get_channel_safe(interaction.guild, target_ch_id)
                if orig_ch:
                    try:
                        msg = await orig_ch.fetch_message(orig_msg_id)
                        await msg.edit(embed=embed)
                    except discord.HTTPException: pass
            if duration_hours > 3:
                notify_at = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=duration_hours - 3)).isoformat()
                await db_exec("INSERT INTO scheduled_notifications (user_id, notify_at, duration_hours) VALUES (?, ?, ?)", (author_id, notify_at, duration_hours), commit=True)
            await interaction.followup.send("✅ Одобрено!", ephemeral=True)
        elif custom_id.startswith("rep_rej:"):
            parts = custom_id.split(":")
            await interaction.response.send_modal(ReportRejectModal(int(parts[1]), int(parts[2]), int(parts[3])))
        elif custom_id.startswith("fill_hr_report:"):
            parts = custom_id.split(":", 2)
            if interaction.user.id != int(parts[1]): return await interaction.response.send_message("❌ Не ваш отчет!", ephemeral=True)
            if parts[2] == "Объявление": 
                await interaction.response.send_modal(HRAdDetailsModal(source_message=interaction.message))
            else: 
                await interaction.response.send_modal(HRMarketDetailsModal(source_message=interaction.message))
    except Exception:
        logger.error(f"Error button {custom_id}: {traceback.format_exc()}")
        try:
            if not interaction.response.is_done(): await interaction.response.send_message("⚠️ Ошибка.", ephemeral=True)
            else: await interaction.followup.send("⚠️ Ошибка.", ephemeral=True)
        except Exception: pass

@tasks.loop(minutes=1.0)
async def minute_update_task():
    global _last_presence_count
    now_msk = datetime.datetime.now(MSK_TZ)
    today_date_msk = now_msk.strftime("%d.%m")

    for guild in bot.guilds:
        current_count = await count_family_members(guild)
        if current_count != _last_presence_count:
            try:
                await bot.change_presence(activity=discord.Activity(type=discord.ActivityType.watching, name=f"У нас {current_count} Фембоев! <3"))
                _last_presence_count = current_count
            except discord.HTTPException: pass
        
        await update_registry_message(guild)
        
        ch_id = await get_config("online_msg_channel_id")
        msg_id = await get_config("online_msg_id")
        if ch_id and msg_id:
            channel = await get_channel_safe(guild, int(ch_id))
            if channel:
                try:
                    msg = await channel.fetch_message(int(msg_id))
                    online_members = sum(1 for m in guild.members if m.status != discord.Member.Status.offline)
                    embed = discord.Embed(title="🌐 Онлайн сервера", description=f"Сейчас в сети: **{online_members}** человек", color=discord.Color.green())
                    await msg.edit(embed=embed)
                except Exception: pass

        last_check = await get_config("last_birthday_check")
        if last_check != today_date_msk:
            await perform_birthday_greetings(guild)
            await set_config("last_birthday_check", today_date_msk)

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    rows = await db_exec("SELECT id, user_id, notify_at, duration_hours FROM scheduled_notifications", fetchall=True) or []
    for r_id, user_id, notify_at, dur in rows:
        n_time = parse_iso_datetime(notify_at)
        if now_utc >= n_time:
            user = bot.get_user(user_id)
            if user:
                try: await user.send(f"⚠️ Реклама ({dur} ч.) скоро заканчивается!")
                except discord.Forbidden: pass
            await db_exec("DELETE FROM scheduled_notifications WHERE id = ?", (r_id,), commit=True)

    giveaways = await db_exec("SELECT id, prize, end_time, message_id FROM giveaways WHERE end_time <= ?", (now_utc.isoformat(),), fetchall=True) or []
    for g_id, prize, end_time, msg_id in giveaways:
        try:
            msg = await bot.fetch_message(msg_id)
            users = [u async for u in msg.reactions[0].users() if not u.bot]
            if users:
                winner = random.choice(users)
                await msg.channel.send(f"🎉 Поздравляем {winner.mention}! Ты выиграл **{prize}**!")
            else:
                await msg.channel.send(f"❌ Никто не принял участие в розыгрыше **{prize}**.")
            await db_exec("DELETE FROM giveaways WHERE id = ?", (g_id,), commit=True)
        except Exception: pass

@minute_update_task.before_loop
async def before_minute_task(): await bot.wait_until_ready()

# =====================================================================
# SETUP COMMANDS
# =====================================================================
@bot.tree.command(name="ping", description="Задержка")
async def cmd_ping(interaction: discord.Interaction):
    await interaction.response.send_message(f"🏓 {round(bot.latency * 1000)} мс", ephemeral=True)

@bot.tree.command(name="setup_treasury", description="Панель казны")
@app_commands.default_permissions(administrator=True)
async def cmd_setup_treasury(interaction: discord.Interaction):
    if not interaction.guild: return await interaction.response.send_message("Только на сервере.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    success = await sync_treasury_channel(interaction.guild, interaction.channel)
    await interaction.followup.send("✅ Установлено." if success else "❌ Ошибка.", ephemeral=True)

@bot.tree.command(name="setup_registry", description="Панель реестра")
@app_commands.default_permissions(administrator=True)
async def cmd_setup_registry(interaction: discord.Interaction):
    if not interaction.guild: return await interaction.response.send_message("Только на сервере.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    embed = await build_paw_embed(interaction.guild)
    try:
        msg = await interaction.channel.send(embed=embed, view=PawPanelView())
        await set_config("registry_channel_id", str(interaction.channel.id))
        await set_config("registry_message_id", str(msg.id))
        await interaction.followup.send("✅ Установлено.", ephemeral=True)
    except discord.HTTPException: await interaction.followup.send("❌ Ошибка.", ephemeral=True)

@bot.tree.command(name="setup_applications", description="Панель заявок")
@app_commands.default_permissions(administrator=True)
async def cmd_setup_applications(interaction: discord.Interaction):
    if not interaction.guild: return await interaction.response.send_message("Только на сервере.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    embed = discord.Embed(title="📝 ПОДАЧА ЗАЯВКИ В СЕМЬЮ PAW", description="Нажмите кнопку ниже.", color=discord.Color.purple())
    embed.set_footer(text=FOOTER_TEXT)
    try:
        await interaction.channel.send(embed=embed, view=ApplicationsPanelView())
        await interaction.followup.send("✅ Установлено.", ephemeral=True)
    except discord.HTTPException: await interaction.followup.send("❌ Ошибка.", ephemeral=True)

@bot.tree.command(name="setup_departments", description="Панель отделов")
@app_commands.default_permissions(administrator=True)
async def cmd_setup_departments(interaction: discord.Interaction):
    if not interaction.guild: return await interaction.response.send_message("Только на сервере.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    embed = discord.Embed(title="🏢 ВЫБОР ОТДЕЛА", description="Выберите отдел.", color=discord.Color.green())
    embed.set_footer(text=FOOTER_TEXT)
    try:
        await interaction.channel.send(embed=embed, view=DeptSelectionView())
        await interaction.followup.send("✅ Установлено.", ephemeral=True)
    except discord.HTTPException: await interaction.followup.send("❌ Ошибка.", ephemeral=True)

@bot.tree.command(name="setup_hr_activity", description="Панель HR")
@app_commands.default_permissions(administrator=True)
async def cmd_setup_hr_activity(interaction: discord.Interaction):
    if not interaction.guild: return await interaction.response.send_message("Только на сервере.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    embed = discord.Embed(title="📈 ОТЧЕТНОСТЬ HR", description="Выберите тип активности.", color=discord.Color.blue())
    embed.set_footer(text=FOOTER_TEXT)
    try:
        await interaction.channel.send(embed=embed, view=HRActivitySelectView())
        await interaction.followup.send("✅ Установлено.", ephemeral=True)
    except discord.HTTPException: await interaction.followup.send("❌ Ошибка.", ephemeral=True)

@bot.tree.command(name="setup_achievements", description="Достижения")
@app_commands.default_permissions(administrator=True)
async def cmd_setup_achievements(interaction: discord.Interaction):
    if not interaction.guild: return await interaction.response.send_message("Только на сервере.", ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    await publish_achievements(interaction.guild)
    await interaction.followup.send("✅ Разослано.", ephemeral=True)

if __name__ == "__main__":
    if not TOKEN: logger.critical("ОШИБКА: DISCORD_TOKEN не найден!")
    else:
        try:
            logger.info("Запуск бота...")
            bot.run(TOKEN)
        except Exception as e: logger.critical(f"Ошибка: {e}")
