# =====================================================================
#  PAW FAMILY BOT — Полная чистая пересборка
#  Подсистемы: Казна, Реестр семьи, Заявки, Отчеты HR, Достижения
# =====================================================================
import os
import io
import sqlite3
import datetime
import asyncio
import traceback
from typing import Optional, Tuple, Any

from dotenv import load_dotenv
import discord
from discord.ext import commands, tasks
from discord import app_commands

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

# =====================================================================
#  КОНФИГУРАЦИЯ
# =====================================================================
FOOTER_TEXT = "Создатель бота: Foxy Paw | 78666"

# --- Каналы ---
TREASURY_LOG_CHANNEL_ID = 1538955358230421555
APPROVAL_CHANNEL_ID = 1234567890123456789          # ЗАМЕНИ НА РЕАЛЬНЫЙ КАНАЛ ОДОБРЕНИЙ

FAMILY_MOD_CHAT_ID = 1536743212830425088
MOD_FARM_CHANNEL_ID = 1533882712534941817
MOD_HR_CHANNEL_ID = 1533882802943168696
UNDERAGE_LOG_CHANNEL_ID = 1536741541001826416

HR_REPORT_CHANNEL_ID = 1534060577809498245
HR_MOD_CHANNEL_ID = 1542228478869512272

ACHIEVEMENTS_MAIN_CHANNEL = 1534520769269203044
ACHIEVEMENTS_FARM_CHANNEL = 1534541299443564544
ACHIEVEMENTS_HR_CHANNEL = 1534541356368662548

# --- Изображения ---
ACHIEVEMENT_GIF_URL = "https://cdn.discordapp.com/attachments/1123796785995984986/1272835872710066248/doc_2024-08-11_15-04-52.gif"

# --- Роли ---
HR_ROLE_ID = 1523428119879614494
FARM_ROLE_ID = 1523427732921385051
MAIN_FAMILY_ROLE_ID = 1533784762689388635
NEWBIE_ROLE_ID = 1533222498181713940

TREASURY_ACCESS_ROLE_ID = 1523441443346186351      # Доступ к казне/семейному балансу
TREASURY_RESET_ROLE_ID = 1523426454941991093       # Доступ к полному сбросу казны

# --- Теги ---
DEPT_PING_USER_ID = 314712656567205889
DEPT_PING_ROLE_ID = 1534552724186857602
CHECKER_USER_ID = 476688026223902720
CHECKER_ROLE_ID = 1534552606326652978

# --- Ранги и отделы Paw ---
PAW_RANKS_MAP = {
    1523426454941991093: "Femboy",
    1523426469294899240: "Dep. Femboy",
    1523426469844353154: "Head of Department",
    1523426470469304532: "Dep. Head of Department",
    1537716362183577681: "Good Boy",
    1523426471190855800: "Glamour",
    1537715252798423060: "Enforcer",
    1537715220385103962: "Sweethert",
    1537715272524238848: "Maid",
    1533222457031528509: "Little Fox",
    1533222511452360884: "Softie",
    1533222498181713940: "Cutie",
}

PAW_DEPTS_MAP = {
    1523426454941991093: "HIGH",
    1523426469294899240: "HIGH",
    1523426469844353154: "HIGH",
    1523426470469304532: "HIGH",
    1523441443346186351: "Fin",
    1523428119879614494: "HR",
    1523427732921385051: "Farm",
}

PAW_ADMIN_ROLES = {
    1523426454941991093,
    1523426469294899240,
    1523426469844353154,
    1523426470469304532,
    1523428119879614494,
}

PAW_DEPTS = ["HIGH", "Fin", "HR", "Farm"]

# Кэш-словари для загрузки скриншотов HR (сохраняются до рестарта)
hr_expected_uploads: dict = {}
hr_pending_uploads: dict = {}
_last_presence_count = -1


# =====================================================================
#  УТИЛИТЫ И ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# =====================================================================
def truncate_text(value: Any, limit: int) -> str:
    value = str(value)
    return value if len(value) <= limit else value[: limit - 3] + "..."

def parse_iso_datetime(value: Optional[str]) -> datetime.datetime:
    if not value:
        return datetime.datetime.now(datetime.timezone.utc)
    try:
        dt = datetime.datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except Exception:
        return datetime.datetime.now(datetime.timezone.utc)

def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

async def get_channel_safe(guild: Optional[discord.Guild], channel_id: int):
    if guild is not None:
        channel = guild.get_channel(channel_id)
        if channel is not None:
            return channel
    # Если канал не закэширован, пробуем стянуть через API
    # Примечание: bot должен быть доступен глобально
    try:
        return await bot.fetch_channel(channel_id)
    except Exception:
        return None

def has_treasury_access(user: discord.User | discord.Member) -> bool:
    return isinstance(user, discord.Member) and any(
        role.id == TREASURY_ACCESS_ROLE_ID for role in user.roles
    )

def has_treasury_reset_access(user: discord.User | discord.Member) -> bool:
    return isinstance(user, discord.Member) and any(
        role.id == TREASURY_RESET_ROLE_ID for role in user.roles
    )

def check_paw_admin(user: discord.User | discord.Member) -> bool:
    if not isinstance(user, discord.Member):
        return False
    user_roles = {role.id for role in user.roles}
    return bool(user_roles & PAW_ADMIN_ROLES) or user.guild_permissions.administrator

def add_chunked_embed_field(embed: discord.Embed, base_name: str, items: list):
    """Безопасно добавляет длинные списки в эмбед (учитывая лимиты Discord)."""
    base_name = truncate_text(base_name, 256)

    if not items:
        if len(embed.fields) < 25:
            embed.add_field(name=base_name, value="*Пусто*", inline=False)
        return

    chunk, size, part = [], 0, 1
    for item in items:
        item_size = len(item) + 1
        if chunk and (size + item_size > 900 or len(chunk) >= 12):
            if len(embed.fields) >= 25:
                break
            name = base_name if part == 1 else f"{base_name} · стр. {part}"
            embed.add_field(name=truncate_text(name, 256), value="\n".join(chunk), inline=False)
            chunk, size, part = [], 0, part + 1
        if len(embed.fields) >= 25:
            break
        chunk.append(item)
        size += item_size

    if chunk and len(embed.fields) < 25:
        name = base_name if part == 1 else f"{base_name} · стр. {part}"
        embed.add_field(name=truncate_text(name, 256), value="\n".join(chunk), inline=False)


# =====================================================================
#  БАЗА ДАННЫХ (SQLite, неблокирующе через потоки)
# =====================================================================
DB_PATH = "treasury_system.db"

def _db_query(query: str, params: tuple = (), fetchone=False, fetchall=False, commit=False):
    conn = None
    try:
        conn = sqlite3.connect(DB_PATH, timeout=15.0)
        cursor = conn.cursor()
        cursor.execute(query, params)

        result = None
        if fetchone:
            result = cursor.fetchone()
        elif fetchall:
            result = cursor.fetchall()
        if commit:
            conn.commit()
        return result
    except sqlite3.Error:
        traceback.print_exc()
        return [] if fetchall else None
    finally:
        if conn is not None:
            conn.close()

async def db_exec(query: str, params: tuple = (), fetchone=False, fetchall=False, commit=False) -> Any:
    return await asyncio.to_thread(_db_query, query, params, fetchone, fetchall, commit)

def init_db():
    try:
        conn = sqlite3.connect(DB_PATH, timeout=15.0)
        cursor = conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS treasury (
                id INTEGER PRIMARY KEY,
                total_balance REAL DEFAULT 0.0
            )""")
        cursor.execute("INSERT OR IGNORE INTO treasury (id, total_balance) VALUES (1, 0.0)")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS treasury_users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                balance REAL DEFAULT 0.0
            )""")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS savings_goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT,
                target_amount REAL,
                current_amount REAL DEFAULT 0.0,
                created_by INTEGER
            )""")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                username TEXT,
                type TEXT,
                amount REAL,
                description TEXT,
                created_at TEXT
            )""")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS paw_family (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                rank TEXT DEFAULT 'Cutie',
                dept TEXT DEFAULT 'Farm',
                points INTEGER DEFAULT 0
            )""")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS application_cooldowns (
                user_id INTEGER PRIMARY KEY,
                cooldown_until TEXT
            )""")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS system_config (
                key TEXT PRIMARY KEY,
                value TEXT
            )""")

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS scheduled_notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                notify_at TEXT,
                duration_hours REAL
            )""")

        conn.commit()
        conn.close()
    except sqlite3.Error:
        traceback.print_exc()

init_db()

async def get_config(key: str) -> Optional[str]:
    row = await db_exec("SELECT value FROM system_config WHERE key = ?", (key,), fetchone=True)
    return row[0] if row else None

async def set_config(key: str, value: str):
    await db_exec(
        "INSERT OR REPLACE INTO system_config (key, value) VALUES (?, ?)",
        (key, str(value)),
        commit=True,
    )


# =====================================================================
#  ЛОГИКА КАЗНЫ И БАЛАНСОВ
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
    await db_exec(
        "INSERT INTO treasury_users (user_id, username, balance) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET balance = balance + excluded.balance, username = excluded.username",
        (user_id, username, delta),
        commit=True,
    )

async def update_treasury_db(amount: float, trans_type: str, user_id: int, username: str, description: str) -> float:
    if amount <= 0:
        raise ValueError("Сумма должна быть больше нуля.")

    if trans_type == "income":
        await db_exec("UPDATE treasury SET total_balance = total_balance + ? WHERE id = 1", (amount,), commit=True)
    elif trans_type == "expense":
        if amount > await get_treasury_balance():
            raise ValueError("Недостаточно средств в общей казне.")
        await db_exec("UPDATE treasury SET total_balance = total_balance - ? WHERE id = 1", (amount,), commit=True)
    else:
        raise ValueError("Неизвестный тип операции.")

    await db_exec(
        "INSERT INTO transactions (user_id, username, type, amount, description, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, username, trans_type, amount, description, now_iso()),
        commit=True,
    )
    return await get_treasury_balance()

async def update_family_balance(amount: float, trans_type: str, user_id: int, username: str) -> Tuple[float, float]:
    if amount <= 0:
        raise ValueError("Сумма должна быть больше нуля.")

    if trans_type == "income":
        await db_exec("UPDATE treasury SET total_balance = total_balance + ? WHERE id = 1", (amount,), commit=True)
        await change_user_treasury_balance(user_id, username, amount)
    elif trans_type == "expense":
        if amount > await get_user_treasury_balance(user_id):
            raise ValueError("Недостаточно средств на семейном балансе.")
        if amount > await get_treasury_balance():
            raise ValueError("Недостаточно средств в общей казне.")
        await db_exec("UPDATE treasury SET total_balance = total_balance - ? WHERE id = 1", (amount,), commit=True)
        await change_user_treasury_balance(user_id, username, -amount)
    else:
        raise ValueError("Неизвестный тип операции.")

    await db_exec(
        "INSERT INTO transactions (user_id, username, type, amount, description, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (user_id, username, "family_" + trans_type, amount, "Семейный баланс", now_iso()),
        commit=True,
    )
    return await get_family_treasury_balance(), await get_treasury_balance()

async def reset_treasury():
    await db_exec("UPDATE treasury SET total_balance = 0.0 WHERE id = 1", commit=True)
    await db_exec("DELETE FROM treasury_users", commit=True)
    await db_exec("DELETE FROM transactions", commit=True)

async def log_treasury_action(guild: discord.Guild, title: str, user: discord.User | discord.Member, amount: float, reason: str, color: discord.Color):
    channel = await get_channel_safe(guild, TREASURY_LOG_CHANNEL_ID)
    if not channel:
        return

    embed = discord.Embed(
        title=f"🏛️ Логирование Казны | {title}",
        color=color,
        timestamp=datetime.datetime.now(datetime.timezone.utc),
    )
    embed.add_field(name="Сотрудник / Участник", value=user.mention, inline=True)
    embed.add_field(name="Сумма", value=f"{amount:,.2f} $", inline=True)
    embed.add_field(name="Причина / Описание", value=truncate_text(reason, 1000), inline=False)
    embed.set_footer(text=FOOTER_TEXT)

    try:
        await channel.send(embed=embed)
    except discord.HTTPException:
        pass

async def build_treasury_embed(guild: discord.Guild) -> discord.Embed:
    balance = await get_treasury_balance()
    family_balance = await get_family_treasury_balance()

    goals = await db_exec("SELECT id, title, target_amount FROM savings_goals", fetchall=True) or []
    user_balances = await db_exec(
        "SELECT username, balance FROM treasury_users WHERE balance > 0 ORDER BY balance DESC LIMIT 15",
        fetchall=True,
    ) or []

    embed = discord.Embed(
        title="🏛️ ГОСУДАРСТВЕННАЯ КАЗНА И БАЛАНС",
        description=(
            "Автоматический реестр средств, истории пополнений и целевых накоплений.\n"
            "Семейный баланс входит в общую казну, прогресс целей считается от общей казны."
        ),
        color=discord.Color.gold(),
        timestamp=datetime.datetime.now(datetime.timezone.utc),
    )

    embed.add_field(name="💵 Общая казна (включая семейный баланс)", value=f"```fix\n{balance:,.2f} $```", inline=False)
    embed.add_field(name="👪 Семейный баланс (часть общей казны)", value=f"```fix\n{family_balance:,.2f} $```", inline=False)

    if user_balances:
        lines = []
        for uname, bal in user_balances:
            try:
                bal = float(bal)
            except (TypeError, ValueError):
                bal = 0.0
            lines.append(f"• {uname}: **{bal:,.2f} $**")
        add_chunked_embed_field(embed, "👛 У кого сколько есть", lines)
    else:
        embed.add_field(name="👛 У кого сколько есть", value="*Вкладов пока нет*", inline=False)

    if goals:
        goals_text = ""
        for g_id, title, target in goals:
            try:
                target = float(target or 0.0)
            except (TypeError, ValueError):
                target = 0.0

            percent = (balance / target * 100.0) if target > 0 else 0.0
            filled = int(round((min(percent, 100.0) / 100.0) * 10))
            bar = "🟩" * filled + "⬛" * (10 - filled)
            status = " ✅ СОБРАНО" if target > 0 and balance >= target else ""

            line = f"**#{g_id} {truncate_text(title, 40)}**{status}\n{bar} `{percent:.1f}%` ({balance:,.0f} / {target:,.0f} $)\n\n"
            if len(goals_text) + len(line) > 950:
                goals_text += "\n*Список целей сокращён из-за лимита Discord.*"
                break
            goals_text += line

        embed.add_field(name="🎯 Активные Цели Накопления (прогресс от общей казны)", value=goals_text, inline=False)
    else:
        embed.add_field(name="🎯 Активные Цели", value="*Цели накопления не заданы*", inline=False)

    embed.set_footer(text=FOOTER_TEXT)
    return embed

async def sync_treasury_channel(guild: discord.Guild, target_channel=None) -> bool:
    ch_id = await get_config("treasury_channel_id")
    msg_id = await get_config("treasury_message_id")

    channel = target_channel
    if channel is None and ch_id:
        try:
            channel = await get_channel_safe(guild, int(ch_id))
        except ValueError:
            channel = None

    if channel is None:
        print("[TREASURY] Канал казны не найден.")
        return False

    embed = await build_treasury_embed(guild)

    if msg_id:
        try:
            msg = await channel.fetch_message(int(msg_id))
            await msg.edit(embed=embed, view=ControlPanelView())
            return True
        except (ValueError, discord.HTTPException):
            pass

    try:
        new_msg = await channel.send(embed=embed, view=ControlPanelView())
        await set_config("treasury_channel_id", str(channel.id))
        await set_config("treasury_message_id", str(new_msg.id))
        return True
    except discord.HTTPException:
        traceback.print_exc()
        return False


# =====================================================================
#  ЛОГИКА РЕЕСТРА СЕМЬИ
# =====================================================================
def get_member_rank_and_dept(member: discord.Member) -> Tuple[str, str]:
    user_role_ids = [role.id for role in member.roles]

    rank = "Участник"
    for role_id, r_name in PAW_RANKS_MAP.items():
        if role_id in user_role_ids:
            rank = r_name
            break

    dept = "Без отдела"
    for role_id, d_name in PAW_DEPTS_MAP.items():
        if role_id in user_role_ids:
            dept = d_name
            break

    return rank, dept

async def count_family_members(guild: discord.Guild) -> int:
    count = 0
    for member in guild.members:
        if member.bot:
            continue
        rank, dept = get_member_rank_and_dept(member)
        if rank != "Участник" or dept != "Без отдела":
            count += 1
    return count

async def build_paw_embed(guild: discord.Guild) -> discord.Embed:
    rows = await db_exec("SELECT user_id, points FROM paw_family", fetchall=True) or []
    points_data = dict(rows)

    dept_groups = {dept: [] for dept in PAW_DEPTS}
    dept_groups["Другие"] = []
    total_count = 0

    for member in guild.members:
        if member.bot:
            continue
        rank, dept = get_member_rank_and_dept(member)
        if rank != "Участник" or dept != "Без отдела":
            total_count += 1
            entry = f"• {member.mention} | Ранг: `{rank}` | Баллы: **{points_data.get(member.id, 0)}**"
            (dept_groups[dept] if dept in dept_groups else dept_groups["Другие"]).append(entry)

    embed = discord.Embed(
        title="🐾 РЕЕСТР СОСТАВА СЕМЬИ PAW",
        description=f"Всего участников: **{total_count}**\nИнформация автоматически синхронизирована с ролями сервера.",
        color=discord.Color.from_rgb(255, 182, 193),
        timestamp=datetime.datetime.now(datetime.timezone.utc),
    )

    for dept, member_list in dept_groups.items():
        add_chunked_embed_field(embed, f"🏢 Отдел {dept} ({len(member_list)})", member_list)

    embed.set_footer(text=FOOTER_TEXT)
    return embed

async def update_registry_message(guild: discord.Guild):
    ch_id = await get_config("registry_channel_id")
    msg_id = await get_config("registry_message_id")
    if not ch_id or not msg_id:
        return

    try:
        channel = await get_channel_safe(guild, int(ch_id))
    except ValueError:
        return
    if not channel:
        return

    try:
        msg = await channel.fetch_message(int(msg_id))
        await msg.edit(embed=await build_paw_embed(guild), view=PawPanelView())
    except discord.NotFound:
        try:
            new_msg = await channel.send(embed=await build_paw_embed(guild), view=PawPanelView())
            await set_config("registry_channel_id", str(channel.id))
            await set_config("registry_message_id", str(new_msg.id))
        except Exception:
            traceback.print_exc()
    except Exception:
        traceback.print_exc()

async def is_on_cooldown(user_id: int) -> bool:
    row = await db_exec("SELECT cooldown_until FROM application_cooldowns WHERE user_id = ?", (user_id,), fetchone=True)
    if row:
        if datetime.datetime.now(datetime.timezone.utc) < parse_iso_datetime(row[0]):
            return True
    return False

async def set_cooldown(user_id: int, hours: int = 24):
    until = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)
    await db_exec(
        "INSERT OR REPLACE INTO application_cooldowns (user_id, cooldown_until) VALUES (?, ?)",
        (user_id, until.isoformat()),
        commit=True,
    )


# =====================================================================
#  UI КОМПОНЕНТЫ: VIEWS И MODALS
# =====================================================================
class ControlPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Внести / Списать", style=discord.ButtonStyle.primary, emoji="💰", row=0, custom_id="btn_add_trans")
    async def add_transaction(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not has_treasury_access(interaction.user):
            return await interaction.response.send_message("❌ Доступно только роли казны.", ephemeral=True)
        await interaction.response.send_modal(TransactionModal())

    @discord.ui.button(label="Запросить Средства", style=discord.ButtonStyle.danger, emoji="📩", row=0, custom_id="btn_req_funds")
    async def request_funds(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(RequestFundsModal())

    @discord.ui.button(label="Создать Цель", style=discord.ButtonStyle.success, emoji="🎯", row=1, custom_id="btn_create_goal")
    async def create_goal(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not has_treasury_access(interaction.user):
            return await interaction.response.send_message("❌ Доступно только роли казны.", ephemeral=True)
        await interaction.response.send_modal(CreateGoalModal())

    @discord.ui.button(label="История Казны", style=discord.ButtonStyle.secondary, emoji="📜", row=1, custom_id="btn_history")
    async def show_history(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not has_treasury_access(interaction.user):
            return await interaction.response.send_message("❌ Доступно только роли казны.", ephemeral=True)

        rows = await db_exec(
            "SELECT username, type, amount, description, created_at FROM transactions ORDER BY id DESC LIMIT 10",
            fetchall=True,
        ) or []

        icons = {
            "income": "📈 Доход",
            "expense": "📉 Расход",
            "family_income": "👪 Семья: пополнение",
            "family_expense": "👪 Семья: снятие",
        }

        embed = discord.Embed(title="📜 Последние 10 операций Казны", color=discord.Color.purple())
        if not rows:
            embed.description = "История операций пока пуста."
        else:
            for name, t_type, amount, desc, created_at in rows:
                embed.add_field(
                    name=f"{icons.get(t_type, '❓ Операция')} | {amount:,.2f} $",
                    value=f"**Участник:** {name}\n**Причина:** {truncate_text(desc, 900)}\n**Дата:** `{created_at}`",
                    inline=False,
                )
        embed.set_footer(text=FOOTER_TEXT)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @discord.ui.button(label="Семейный Баланс", style=discord.ButtonStyle.success, emoji="👪", row=2, custom_id="btn_family_trans")
    async def family_transaction(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not has_treasury_access(interaction.user):
            return await interaction.response.send_message("❌ Доступно только роли казны.", ephemeral=True)
        await interaction.response.send_modal(FamilyBalanceModal())

    @discord.ui.button(label="Сброс Казны", style=discord.ButtonStyle.danger, emoji="🗑️", row=2, custom_id="btn_reset_treasury")
    async def reset_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not has_treasury_reset_access(interaction.user):
            return await interaction.response.send_message("❌ Полный сброс доступен только владельцу.", ephemeral=True)
        await interaction.response.send_modal(TreasuryResetModal())

class TransactionModal(discord.ui.Modal, title="Регистрация Финансовой Операции"):
    amount = discord.ui.TextInput(label="Сумма", placeholder="Пример: 5000", required=True)
    trans_type = discord.ui.TextInput(label="Тип (доход / расход)", placeholder="доход или расход", required=True)
    description = discord.ui.TextInput(label="Описание / Причина", style=discord.TextStyle.paragraph, required=False)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if not has_treasury_access(interaction.user):
            return await interaction.followup.send("❌ Доступно только роли казны.", ephemeral=True)

        try:
            val = float(self.amount.value)
        except ValueError:
            return await interaction.followup.send("❌ Введите корректное число.", ephemeral=True)

        is_income = "доход" in self.trans_type.value.lower()
        desc = self.description.value or "Без описания"

        try:
            new_balance = await update_treasury_db(val, "income" if is_income else "expense",
                                                   interaction.user.id, interaction.user.display_name, desc)
        except ValueError as e:
            return await interaction.followup.send(f"❌ {e}", ephemeral=True)
        except Exception:
            traceback.print_exc()
            return await interaction.followup.send("❌ Ошибка операции.", ephemeral=True)

        if interaction.guild:
            await log_treasury_action(interaction.guild, "Внесение" if is_income else "Списание",
                                      interaction.user, val, desc,
                                      discord.Color.green() if is_income else discord.Color.red())
            await sync_treasury_channel(interaction.guild)

        await interaction.followup.send(f"✅ Готово. Новый баланс общей казны: {new_balance:,.2f} $", ephemeral=True)

class FamilyBalanceModal(discord.ui.Modal, title="Семейный Баланс: Пополнение / Снятие"):
    amount = discord.ui.TextInput(label="Сумма", placeholder="Пример: 1000", required=True)
    trans_type = discord.ui.TextInput(label="Тип (пополнение / снятие)", placeholder="пополнение или снятие", required=True)
    comment = discord.ui.TextInput(label="Комментарий", style=discord.TextStyle.paragraph, required=False)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if not has_treasury_access(interaction.user):
            return await interaction.followup.send("❌ Доступно только роли казны.", ephemeral=True)

        try:
            val = float(self.amount.value)
        except ValueError:
            return await interaction.followup.send("❌ Введите корректное число.", ephemeral=True)

        is_income = "пополн" in self.trans_type.value.lower()

        try:
            new_family, new_total = await update_family_balance(
                val, "income" if is_income else "expense",
                interaction.user.id, interaction.user.display_name,
            )
        except ValueError as e:
            return await interaction.followup.send(f"❌ {e}", ephemeral=True)
        except Exception:
            traceback.print_exc()
            return await interaction.followup.send("❌ Ошибка операции.", ephemeral=True)

        if interaction.guild:
            await log_treasury_action(
                interaction.guild,
                "Пополнение семейного баланса" if is_income else "Снятие с семейного баланса",
                interaction.user, val, self.comment.value or "Без комментария",
                discord.Color.green() if is_income else discord.Color.red(),
            )
            await sync_treasury_channel(interaction.guild)

        await interaction.followup.send(
            f"✅ Готово.\n👪 Семейный баланс: {new_family:,.2f} $\n💵 Общая казна: {new_total:,.2f} $",
            ephemeral=True,
        )

class TreasuryResetModal(discord.ui.Modal, title="Полный сброс казны"):
    confirm = discord.ui.TextInput(label="Введите RESET для подтверждения", required=True)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if not has_treasury_reset_access(interaction.user):
            return await interaction.followup.send("❌ Доступно только владельцу.", ephemeral=True)

        if self.confirm.value.strip().upper() != "RESET":
            return await interaction.followup.send("❌ Введите RESET для подтверждения.", ephemeral=True)

        await reset_treasury()

        if interaction.guild:
            await log_treasury_action(interaction.guild, "ПОЛНЫЙ СБРОС КАЗНЫ", interaction.user, 0.0,
                                      "Казна, семейные балансы и история обнулены", discord.Color.dark_red())
            await sync_treasury_channel(interaction.guild)

        await interaction.followup.send("✅ Казна полностью сброшена.", ephemeral=True)

class CreateGoalModal(discord.ui.Modal, title="Новая Финансовая Цель"):
    goal_title = discord.ui.TextInput(label="Название цели", placeholder="Пример: Покупка автопарка")
    target_amount = discord.ui.TextInput(label="Целевая сумма", placeholder="100000")

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if not has_treasury_access(interaction.user):
            return await interaction.followup.send("❌ Доступно только роли казны.", ephemeral=True)

        try:
            target = float(self.target_amount.value)
        except ValueError:
            return await interaction.followup.send("❌ Введите корректное число.", ephemeral=True)

        await db_exec(
            "INSERT INTO savings_goals (title, target_amount, created_by) VALUES (?, ?, ?)",
            (self.goal_title.value, target, interaction.user.id),
            commit=True,
        )
        if interaction.guild:
            await sync_treasury_channel(interaction.guild)

        await interaction.followup.send(f"🎯 Цель **{self.goal_title.value}** создана!", ephemeral=True)

class RequestFundsModal(discord.ui.Modal, title="Запрос средств из Казны"):
    amount = discord.ui.TextInput(label="Запрашиваемая сумма ($)", placeholder="Пример: 15000", required=True)
    reason = discord.ui.TextInput(label="Причина / Цель расхода", style=discord.TextStyle.paragraph, required=True)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        try:
            val = float(self.amount.value)
        except ValueError:
            return await interaction.followup.send("❌ Введите корректную сумму.", ephemeral=True)

        if interaction.guild:
            approval_channel = await get_channel_safe(interaction.guild, APPROVAL_CHANNEL_ID)
            if approval_channel:
                embed = discord.Embed(
                    title="📩 Новая Заявка на Выдачу Средств",
                    color=discord.Color.orange(),
                    timestamp=datetime.datetime.now(datetime.timezone.utc),
                )
                embed.add_field(name="Заявитель", value=interaction.user.mention, inline=True)
                embed.add_field(name="Сумма", value=f"**{val:,.2f} $**", inline=True)
                embed.add_field(name="Причина", value=truncate_text(self.reason.value, 1000), inline=False)
                embed.set_footer(text=FOOTER_TEXT)
                try:
                    await approval_channel.send(embed=embed)
                except discord.HTTPException:
                    pass

            await log_treasury_action(interaction.guild, "Запрос средств", interaction.user, val,
                                      self.reason.value, discord.Color.gold())

        await interaction.followup.send("✅ Ваша заявка отправлена руководству!", ephemeral=True)


class PawPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Изменить Баллы", style=discord.ButtonStyle.success, emoji="⭐", custom_id="paw_edit_points")
    async def edit_points(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not check_paw_admin(interaction.user):
            return await interaction.response.send_message("❌ У вас нет прав!", ephemeral=True)
        view = discord.ui.View(timeout=60)
        view.add_item(PawUserSelect())
        await interaction.response.send_message("Выберите пользователя:", view=view, ephemeral=True)

    @discord.ui.button(label="Обновить Список", style=discord.ButtonStyle.secondary, emoji="🔄", custom_id="paw_refresh")
    async def refresh_list(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            return await interaction.response.send_message("❌ Доступно только на сервере.", ephemeral=True)
        try:
            await interaction.response.edit_message(embed=await build_paw_embed(interaction.guild), view=self)
        except Exception:
            traceback.print_exc()
            try:
                await interaction.response.send_message("❌ Не удалось обновить реестр.", ephemeral=True)
            except Exception:
                pass

class PawUserSelect(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(placeholder="Выберите участника...", min_values=1, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        if not check_paw_admin(interaction.user):
            return await interaction.response.send_message("❌ Отказано в доступе.", ephemeral=True)
        await interaction.response.send_modal(PawEditPointsModal(self.values[0]))

class PawEditPointsModal(discord.ui.Modal, title="Изменение Баллов Участника"):
    points = discord.ui.TextInput(label="Количество баллов", placeholder="Пример: 50", required=True)

    def __init__(self, target_member: discord.Member):
        super().__init__()
        self.target_member = target_member

    async def on_submit(self, interaction: discord.Interaction):
        if not check_paw_admin(interaction.user):
            return await interaction.response.send_message("❌ У вас нет прав!", ephemeral=True)

        try:
            pts = int(self.points.value)
        except ValueError:
            return await interaction.response.send_message("❌ Баллы должны быть целым числом!", ephemeral=True)

        rank, dept = get_member_rank_and_dept(self.target_member)
        await db_exec(
            "INSERT INTO paw_family (user_id, username, rank, dept, points) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET points = excluded.points, username = excluded.username, "
            "rank = excluded.rank, dept = excluded.dept",
            (self.target_member.id, self.target_member.display_name, rank, dept, pts),
            commit=True,
        )
        await interaction.response.send_message(f"✅ Баллы {self.target_member.mention} обновлены до **{pts}**!", ephemeral=True)

        if interaction.guild:
            await update_registry_message(interaction.guild)


class ApplicationsPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Подать в Семью Paw", style=discord.ButtonStyle.primary, emoji="🐾", custom_id="app_paw_fam")
    async def apply_family(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(PawFamilyAppModal())

class DeptSelectionView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Отдел FARM", style=discord.ButtonStyle.success, emoji="🌾", custom_id="btn_open_farm")
    async def open_farm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(FarmAppModal())

    @discord.ui.button(label="Отдел HR", style=discord.ButtonStyle.primary, emoji="👥", custom_id="btn_open_hr")
    async def open_hr(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(HRAppModal())

class PawFamilyAppModal(discord.ui.Modal, title="Заявка в Семью Paw"):
    name_id = discord.ui.TextInput(label="Имя Фамилия | Static ID", placeholder="John Doe | 12345", required=True)
    age = discord.ui.TextInput(label="Ваш возраст (OOC / IC)", placeholder="18 / 25", required=True)
    about = discord.ui.TextInput(label="О себе и ваш средний онлайн", style=discord.TextStyle.paragraph, required=True)

    async def on_submit(self, interaction: discord.Interaction):
        user_id = interaction.user.id

        if await is_on_cooldown(user_id):
            return await interaction.response.send_message(
                "❌ Повторная подача заблокирована (кулдаун 24 часа).", ephemeral=True)

        try:
            ooc_age = int(self.age.value.split("/")[0].strip())
        except ValueError:
            ooc_age = 18

        if ooc_age < 16:
            await set_cooldown(user_id, 24)
            return await interaction.response.send_message(
                "❌ Заявка отклонена: возраст. Повторная подача через 24 часа.", ephemeral=True)

        guild = interaction.guild
        if not guild:
            return await interaction.response.send_message("❌ Доступно только на сервере.", ephemeral=True)

        mod_channel = await get_channel_safe(guild, FAMILY_MOD_CHAT_ID)
        if not mod_channel:
            return await interaction.response.send_message("❌ Модерационный канал не найден.", ephemeral=True)

        embed = discord.Embed(title="🐾 Новая Заявка в Семью Paw", color=discord.Color.purple(),
                              timestamp=datetime.datetime.now(datetime.timezone.utc))
        embed.add_field(name="Кандидат", value=interaction.user.mention, inline=False)
        embed.add_field(name="Данные", value=truncate_text(self.name_id.value, 1000), inline=True)
        embed.add_field(name="Возраст", value=truncate_text(self.age.value, 100), inline=True)
        embed.add_field(name="Информация", value=truncate_text(self.about.value, 1000), inline=False)
        embed.set_footer(text=FOOTER_TEXT)

        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Одобрить ✅", style=discord.ButtonStyle.success,
                                        custom_id=f"fam_app_approve:{user_id}:{ooc_age}"))
        view.add_item(discord.ui.Button(label="Отклонить ❌", style=discord.ButtonStyle.danger,
                                        custom_id=f"fam_app_reject:{user_id}"))

        try:
            await mod_channel.send(embed=embed, view=view)
        except discord.HTTPException:
            return await interaction.response.send_message("❌ Не удалось отправить заявку.", ephemeral=True)

        await interaction.response.send_message("✅ Заявка отправлена руководству семьи!", ephemeral=True)

class FarmAppModal(discord.ui.Modal, title="Заявка в отдел FARM"):
    q1 = discord.ui.TextInput(label="1. Имя Фамилия | Static ID", placeholder="John Doe | 12345", required=True)
    q2 = discord.ui.TextInput(label="2. Что хотите получить от данного отдела?", style=discord.TextStyle.paragraph, required=True)
    q3 = discord.ui.TextInput(label="3. Почему хотите вступить?", style=discord.TextStyle.paragraph, required=True)

    async def on_submit(self, interaction: discord.Interaction):
        await send_dept_application(interaction, "Farm", MOD_FARM_CHANNEL_ID, [self.q1.value, self.q2.value, self.q3.value])

class HRAppModal(discord.ui.Modal, title="Заявка в отдел HR"):
    q1 = discord.ui.TextInput(label="1. Имя Фамилия | Static ID", placeholder="John Doe | 12345", required=True)
    q2 = discord.ui.TextInput(label="2. Что хотите получить от данного отдела?", style=discord.TextStyle.paragraph, required=True)
    q3 = discord.ui.TextInput(label="3. Почему хотите вступить?", style=discord.TextStyle.paragraph, required=True)
    q4 = discord.ui.TextInput(label="4. С какого возраста у нас принятие в семью?", placeholder="Укажите возраст...", required=True)

    async def on_submit(self, interaction: discord.Interaction):
        await send_dept_application(interaction, "HR", MOD_HR_CHANNEL_ID,
                                    [self.q1.value, self.q2.value, self.q3.value, self.q4.value])

async def send_dept_application(interaction: discord.Interaction, dept_type: str, channel_id: int, answers: list):
    guild = interaction.guild
    if not guild:
        return await interaction.response.send_message("❌ Доступно только на сервере.", ephemeral=True)

    ch = await get_channel_safe(guild, channel_id)
    if not ch:
        return await interaction.response.send_message(f"❌ Канал модерации {dept_type} не найден.", ephemeral=True)

    titles = ["1. Имя Фамилия | Static ID", "2. Что хотите получить от отдела?", "3. Почему хотите вступить?",
              "4. Знание возраста принятия"]

    embed = discord.Embed(title=f"{'🌾' if dept_type == 'Farm' else '👥'} Заявка в Отдел {dept_type}",
                          color=discord.Color.gold() if dept_type == "Farm" else discord.Color.blue(),
                          timestamp=datetime.datetime.now(datetime.timezone.utc))
        
    embed.add_field(name="Кандидат", value=interaction.user.mention, inline=False)
    for i, answer in enumerate(answers):
        embed.add_field(name=titles[i], value=truncate_text(answer, 1000), inline=False)
    embed.set_footer(text=FOOTER_TEXT)

    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="Принять ✅", style=discord.ButtonStyle.success,
                                    custom_id=f"dept_app_approve:{interaction.user.id}:{dept_type}"))
    view.add_item(discord.ui.Button(label="Отклонить ❌", style=discord.ButtonStyle.danger,
                                    custom_id=f"dept_app_reject:{interaction.user.id}:{dept_type}"))
    if dept_type == "HR":
        view.add_item(discord.ui.Button(label="Вызов на обзвон 📞", style=discord.ButtonStyle.primary,
                                        custom_id=f"dept_app_interview:{interaction.user.id}:HR"))

    pings = f"<@{DEPT_PING_USER_ID}> <@&{DEPT_PING_ROLE_ID}>"
    try:
        await ch.send(content=f"Новая заявка! {pings}", embed=embed, view=view)
    except discord.HTTPException:
        return await interaction.response.send_message("❌ Не удалось отправить заявку.", ephemeral=True)

    await interaction.response.send_message(f"✅ Заявка в отдел {dept_type} отправлена!", ephemeral=True)

class FamilyRejectReasonModal(discord.ui.Modal, title="Причина отклонения заявки"):
    reason = discord.ui.TextInput(label="Укажите причину", style=discord.TextStyle.paragraph, required=True)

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
                try:
                    await member.send(f"❌ Ваша заявка в семью Paw отклонена.\nПричина: {reason}")
                except discord.Forbidden:
                    pass

        if interaction.message and interaction.message.embeds:
            embed = interaction.message.embeds[0]
            embed.color = discord.Color.red()
            old = str(embed.title or "")
            if not old.startswith("❌"):
                embed.title = truncate_text(f"❌ Отклонено | {old}", 256)
            embed.add_field(name="Проверил", value=interaction.user.mention, inline=True)
            embed.add_field(name="Причина", value=reason, inline=False)
            embed.set_footer(text=FOOTER_TEXT)
            try:
                await interaction.message.edit(embed=embed, view=None)
            except discord.HTTPException:
                pass

        await interaction.followup.send("❌ Заявка отклонена.", ephemeral=True)

class DecisionReasonModal(discord.ui.Modal):
    reason = discord.ui.TextInput(label="Укажите причину решения", style=discord.TextStyle.paragraph, required=True)

    def __init__(self, action: str, applicant_id: int, dept_type: str):
        super().__init__(title=f"Причина: {action}")
        self.action = action
        self.applicant_id = applicant_id
        self.dept_type = dept_type

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        member = guild.get_member(self.applicant_id) if guild else None
        reason = truncate_text(self.reason.value, 1000)

        if not interaction.message or not interaction.message.embeds:
            return await interaction.followup.send("❌ Сообщение заявки не найдено.", ephemeral=True)

        embed = interaction.message.embeds[0]

        if self.action == "Принято":
            embed.color = discord.Color.green()
            old = str(embed.title or "")
            if not old.startswith("✅"):
                embed.title = truncate_text(f"✅ Принято | {old}", 256)

            if guild and member:
                role = guild.get_role(HR_ROLE_ID if self.dept_type == "HR" else FARM_ROLE_ID)
                if role:
                    try:
                        await member.add_roles(role, reason=f"Принят в отдел {self.dept_type}")
                    except discord.HTTPException:
                        pass
                await update_registry_message(guild)
        else:
            embed.color = discord.Color.red()
            old = str(embed.title or "")
            if not old.startswith("❌"):
                embed.title = truncate_text(f"❌ Отклонено | {old}", 256)

        embed.add_field(name="Проверил(а)", value=interaction.user.mention, inline=True)
        embed.add_field(name="Причина", value=reason, inline=False)
        embed.set_footer(text=FOOTER_TEXT)

        try:
            await interaction.message.edit(embed=embed, view=None)
        except discord.HTTPException:
            pass

        await interaction.followup.send("✅ Статус заявки сохранен.", ephemeral=True)

        if member:
            try:
                await member.send(f"Ваша заявка в **{self.dept_type}** была **{self.action.lower()}**.\n"
                                  f"Модератор: {interaction.user.mention}\nПричина: {reason}")
            except discord.Forbidden:
                pass


# =====================================================================
#  ОТЧЕТНОСТЬ HR И СКРИНШОТЫ
# =====================================================================
class HRActivitySelectView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Принятие участника", style=discord.ButtonStyle.success, emoji="👤", custom_id="hr_act_invite")
    async def act_invite(self, interaction: discord.Interaction, button: discord.ui.Button):
        view = discord.ui.View(timeout=60)
        view.add_item(HRNewbieSelect())
        await interaction.response.send_message("Выберите принятого участника:", view=view, ephemeral=True)

    @discord.ui.button(label="Объявление", style=discord.ButtonStyle.primary, emoji="📢", custom_id="hr_act_ad")
    async def act_ad(self, interaction: discord.Interaction, button: discord.ui.Button):
        hr_expected_uploads[interaction.user.id] = ("Объявление", interaction, datetime.datetime.now(datetime.timezone.utc))
        await interaction.response.send_message("📸 Отправьте скриншот объявления прямо в этот чат (до 5 минут).", ephemeral=True)

    @discord.ui.button(label="Маркетплейс", style=discord.ButtonStyle.secondary, emoji="🛒", custom_id="hr_act_market")
    async def act_market(self, interaction: discord.Interaction, button: discord.ui.Button):
        hr_expected_uploads[interaction.user.id] = ("Маркетплейс", interaction, datetime.datetime.now(datetime.timezone.utc))
        await interaction.response.send_message("📸 Отправьте скриншот рекламы прямо в этот чат (до 5 минут).", ephemeral=True)


class HRNewbieSelect(discord.ui.UserSelect):
    def __init__(self):
        super().__init__(placeholder="Выберите принятого участника...", min_values=1, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        selected = self.values[0]
        guild = interaction.guild
        if not guild:
            return await interaction.followup.send("❌ Доступно только на сервере.", ephemeral=True)

        target_ch = await get_channel_safe(guild, HR_REPORT_CHANNEL_ID)
        mod_ch = await get_channel_safe(guild, HR_MOD_CHANNEL_ID)
        if not target_ch or not mod_ch:
            return await interaction.followup.send("❌ Каналы отчетов не найдены.", ephemeral=True)

        embed = discord.Embed(title="📊 Отчет HR | Инвайтинг", color=discord.Color.blue(),
                              timestamp=datetime.datetime.now(datetime.timezone.utc))
        embed.add_field(name="1. Кто отправил отчет", value=interaction.user.mention, inline=False)
        embed.add_field(name="2. Принятый участник", value=selected.mention, inline=False)
        embed.set_footer(text=FOOTER_TEXT)

        try:
            user_msg = await target_ch.send(embed=embed)
        except discord.HTTPException:
            return await interaction.followup.send("❌ Не удалось отправить отчет.", ephemeral=True)

        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Одобрить ✅", style=discord.ButtonStyle.success,
                                        custom_id=f"rep_app:{interaction.user.id}:{user_msg.id}:{HR_REPORT_CHANNEL_ID}:0"))
        view.add_item(discord.ui.Button(label="Отклонить ❌", style=discord.ButtonStyle.danger,
                                        custom_id=f"rep_rej:{interaction.user.id}:{user_msg.id}:{HR_REPORT_CHANNEL_ID}"))

        try:
            await mod_ch.send(embed=embed, view=view)
        except discord.HTTPException:
            return await interaction.followup.send("❌ Не удалось отправить на модерацию.", ephemeral=True)

        try:
            await notify_hr_achievement(guild, interaction.user, "Рекрутёр", f"Принят участник {selected.mention}")
        except Exception:
            traceback.print_exc()

        await interaction.followup.send(f"✅ Отчет о принятии {selected.mention} отправлен!", ephemeral=True)


class HRAdDetailsModal(discord.ui.Modal, title="Форма: Объявление"):
    cost = discord.ui.TextInput(label="Стоимость рекламы ($)", placeholder="Пример: 5000", required=True)

    def __init__(self, source_message: Optional[discord.Message] = None):
        super().__init__()
        self.source_message = source_message

    async def on_submit(self, interaction: discord.Interaction):
        await process_hr_report(interaction, "Объявление", self.cost.value, 0, self.source_message)

class HRMarketDetailsModal(discord.ui.Modal, title="Форма: Маркетплейс"):
    cost = discord.ui.TextInput(label="Стоимость рекламы ($)", placeholder="Пример: 15000", required=True)
    duration = discord.ui.TextInput(label="Срок рекламы (в часах)", placeholder="Пример: 24", required=True)

    def __init__(self, source_message: Optional[discord.Message] = None):
        super().__init__()
        self.source_message = source_message

    async def on_submit(self, interaction: discord.Interaction):
        try:
            hours = float(self.duration.value)
        except ValueError:
            return await interaction.response.send_message("❌ Срок должен быть числом!", ephemeral=True)
        await process_hr_report(interaction, "Маркетплейс", self.cost.value, hours, self.source_message)


class ReportRejectModal(discord.ui.Modal, title="Причина отклонения отчета"):
    reason = discord.ui.TextInput(label="Укажите причину", style=discord.TextStyle.paragraph, required=True)

    def __init__(self, author_id: int, original_msg_id: int, target_channel_id: int):
        super().__init__()
        self.author_id = author_id
        self.original_msg_id = original_msg_id
        self.target_channel_id = target_channel_id

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        guild = interaction.guild
        reason = truncate_text(self.reason.value, 1000)

        if interaction.message and interaction.message.embeds:
            embed = interaction.message.embeds[0]
            embed.color = discord.Color.red()
            old = str(embed.title or "").replace("📊 ", "")
            if not old.startswith("❌"):
                embed.title = truncate_text(f"❌ Отклонено | {old}", 256)
            embed.add_field(name="Проверил", value=interaction.user.mention, inline=True)
            embed.add_field(name="Причина", value=reason, inline=False)
            embed.set_footer(text=FOOTER_TEXT)
            try:
                await interaction.message.edit(embed=embed, view=None)
            except discord.HTTPException:
                pass

        orig_ch = await get_channel_safe(guild, self.target_channel_id)
        if orig_ch:
            try:
                msg = await orig_ch.fetch_message(self.original_msg_id)
                await msg.edit(embed=embed)
            except discord.HTTPException:
                pass

        if guild:
            author = guild.get_member(self.author_id)
            if author:
                try:
                    await author.send(f"❌ Ваш отчет отклонен: {interaction.user.mention}\nПричина: {reason}")
                except discord.Forbidden:
                    pass

        await interaction.followup.send("❌ Отчет отклонен.", ephemeral=True)

async def process_hr_report(interaction: discord.Interaction, report_type: str, cost: str,
                            duration: float = 0, source_message: Optional[discord.Message] = None):
    await interaction.response.defer(ephemeral=True)
    user_id = interaction.user.id

    if user_id not in hr_pending_uploads:
        return await interaction.followup.send("❌ Скриншот не найден или истек.", ephemeral=True)

    file_bytes, filename, _ = hr_pending_uploads.pop(user_id)

    target_ch = await get_channel_safe(interaction.guild, HR_REPORT_CHANNEL_ID)
    mod_ch = await get_channel_safe(interaction.guild, HR_MOD_CHANNEL_ID)
    if not target_ch or not mod_ch:
        return await interaction.followup.send("❌ Каналы отчетов не найдены.", ephemeral=True)

    embed = discord.Embed(
        title=f"📊 Отчет HR | {report_type}",
        color=discord.Color.blue() if report_type == "Маркетплейс" else discord.Color.green(),
        timestamp=datetime.datetime.now(datetime.timezone.utc),
    )
    embed.add_field(name="1. Кто отправил отчет", value=interaction.user.mention, inline=False)
    embed.add_field(name="2. Тег пользователя", value=f"<@{CHECKER_USER_ID}> и роли <@&{CHECKER_ROLE_ID}>", inline=False)
    embed.add_field(name="3. Стоимость рекламы", value=f"**{truncate_text(cost, 900)} $**", inline=False)
    if report_type == "Маркетплейс" and duration > 0:
        embed.add_field(name="4. Срок рекламы в часах", value=f"**{duration} ч.**", inline=False)
    embed.set_image(url=f"attachment://{filename}")
    embed.set_footer(text=FOOTER_TEXT)

    try:
        user_msg = await target_ch.send(embed=embed, file=discord.File(fp=io.BytesIO(file_bytes), filename=filename))
    except discord.HTTPException:
        return await interaction.followup.send("❌ Не удалось отправить отчет.", ephemeral=True)

    view = discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="Одобрить ✅", style=discord.ButtonStyle.success,
                                    custom_id=f"rep_app:{user_id}:{user_msg.id}:{HR_REPORT_CHANNEL_ID}:{duration}"))
    view.add_item(discord.ui.Button(label="Отклонить ❌", style=discord.ButtonStyle.danger,
                                    custom_id=f"rep_rej:{user_id}:{user_msg.id}:{HR_REPORT_CHANNEL_ID}"))

    try:
        # Для модерации прикрепляем файл еще раз (Discord API требует новые BytesIO для каждого сообщения)
        await mod_ch.send(embed=embed, file=discord.File(fp=io.BytesIO(file_bytes), filename=filename), view=view)
    except discord.HTTPException:
        return await interaction.followup.send("❌ Не удалось отправить на модерацию.", ephemeral=True)

    try:
        await notify_hr_achievement(
            target_ch.guild, interaction.user, "Рекламный агент",
            f"Подана реклама на маркетплейс на {duration} ч." if report_type == "Маркетплейс" else "Подано объявление",
        )
    except Exception:
        traceback.print_exc()

    if source_message is not None:
        try:
            await source_message.delete()
        except Exception:
            pass

    await interaction.followup.send(f"✅ Отчет «{report_type}» отправлен на проверку!", ephemeral=True)


# =====================================================================
#  ДОСТИЖЕНИЯ И АЧИВКИ
# =====================================================================
class FarmAchievementView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Выполнить достижение (FARM)", style=discord.ButtonStyle.success, emoji="🏆", custom_id="btn_claim_farm_achieve")
    async def claim_farm(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(FarmAchievementClaimModal(interaction.message))

class FarmAchievementClaimModal(discord.ui.Modal, title="Заявка на выполнение достижения"):
    ach_name = discord.ui.TextInput(label="Название достижения", placeholder="ЯЯЯЯЯЗЬ / Я КАМЕНЩИК / Дальнобойщик", required=True)
    proof = discord.ui.TextInput(label="Ссылка на скриншот / Описание", style=discord.TextStyle.paragraph, required=True)

    def __init__(self, parent_msg: Optional[discord.Message]):
        super().__init__()
        self.parent_msg = parent_msg

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        if not self.parent_msg:
            return await interaction.followup.send("❌ Сообщение панели не найдено.", ephemeral=True)

        user_name = interaction.user.display_name if isinstance(interaction.user, discord.Member) else interaction.user.name

        embed = discord.Embed(title="🏆 Выполнение достижения FARM", color=discord.Color.gold(),
                              timestamp=datetime.datetime.now(datetime.timezone.utc))
        embed.add_field(name="Участник", value=interaction.user.mention, inline=True)
        embed.add_field(name="Достижение", value=truncate_text(self.ach_name.value, 200), inline=True)
        embed.add_field(name="Доказательства", value=truncate_text(self.proof.value, 1000), inline=False)
        embed.set_footer(text=FOOTER_TEXT)

        try:
            thread = await self.parent_msg.create_thread(name=f"Достижение - {user_name}", auto_archive_duration=1440)
            await thread.send(content=f"<@{CHECKER_USER_ID}> <@&{CHECKER_ROLE_ID}> Новая заявка на достижение!", embed=embed)
        except discord.HTTPException:
            return await interaction.followup.send("❌ Не удалось создать ветку.", ephemeral=True)

        await interaction.followup.send(f"✅ Ветка создана: {thread.mention}", ephemeral=True)

async def notify_hr_achievement(guild: discord.Guild, user: discord.User | discord.Member, ach_title: str, details: str):
    ch_hr = await get_channel_safe(guild, ACHIEVEMENTS_HR_CHANNEL)
    if not ch_hr:
        return

    base_msg = None
    try:
        async for msg in ch_hr.history(limit=20):
            if msg.author == bot.user and msg.embeds:
                base_msg = msg
                break

        if base_msg is None:
            base_embed = discord.Embed(title="📈 Активность HR", color=discord.Color.blue())
            base_embed.set_footer(text=FOOTER_TEXT)
            base_msg = await ch_hr.send(embed=base_embed)

        embed = discord.Embed(title=f"📈 Активность HR: {ach_title}", color=discord.Color.blue(),
                              timestamp=datetime.datetime.now(datetime.timezone.utc))
        embed.add_field(name="Сотрудник", value=user.mention, inline=True)
        embed.add_field(name="Детали", value=truncate_text(details, 1000), inline=False)
        embed.set_footer(text=FOOTER_TEXT)

        thread = await base_msg.create_thread(name=f"HR Достижение - {user.display_name}", auto_archive_duration=1440)
        await thread.send(content=f"<@{CHECKER_USER_ID}> <@&{CHECKER_ROLE_ID}> Автоматическое уведомление!", embed=embed)
    except Exception:
        traceback.print_exc()

async def publish_achievements(guild: discord.Guild):
    main_embed = discord.Embed(
        title="🏆 Достижения с выплатами",
        description="Выполняйте задания и отправляйте доказательства в соответствующие ветки!",
        color=discord.Color.purple(),
    )
    main_embed.add_field(
        name="Достижения для Основного состава Семьи",
        value=(
            f"<@&{MAIN_FAMILY_ROLE_ID}>\n"
            "• **Вам посылка** – На работе \"Почтальон\" доставить посылки в дом семьи, скриншот доказательства в ветку\n"
            "• **Тачка на прокачку** – Завершить контракт тюнинг. Bronze - 10 раз | Silver - 20 раз | Gold - 30 раз | Diamond - 40 раз. Скриншот планшета в ветку\n"
            "• **По стопам Данила** – Получить 2 одновременных Warn в семье. Скриншот в ветку\n"
            "• **Алло деньги? да да фракция** – Достичь в государственной фракции старшего состава. Скриншот планшета в ветку"
        ),
        inline=False,
    )
    main_embed.set_image(url=ACHIEVEMENT_GIF_URL)
    main_embed.set_footer(text=FOOTER_TEXT)

    hr_embed = discord.Embed(title="👥 Достижения для HR", color=discord.Color.blue())
    hr_embed.add_field(
        name="Список задач",
        value=(
            f"<@&{HR_ROLE_ID}>\n"
            "• **Рекрутёр** – Найти человека в семьи, подходящего под условия принятия. Bronze - 5 раз | Silver - 10 раз | Gold - 15 раз | Diamond - 20 раз\n"
            "• **Рекламный агент** – Самостоятельно оплатить 10 зелёных реклам семьи и 15 красных"
        ),
        inline=False,
    )
    hr_embed.set_footer(text=FOOTER_TEXT)

    farm_embed = discord.Embed(title="🌾 Достижения для Farm", color=discord.Color.gold())
    farm_embed.add_field(
        name="Список задач",
        value=(
            f"<@&{FARM_ROLE_ID}>\n"
            "• **ЯЯЯЯЯЗЬ** – Завершить Дары моря, не потратив деньги семьи или же свои. Bronze - 10 раз | Silver - 20 раз | Gold - 30 раз | Diamond - 40 раз\n"
            "• **Я КАМЕНЩИК** – Завершить Металлургия не потратив деньги семьи или же свои. Bronze - 10 раз | Silver - 20 раз | Gold - 30 раз | Diamond - 40 раз\n"
            "• **Дальнобойщик** – Заработать 50.000$ для семьи на работе \"Дальнобойщик\""
        ),
        inline=False,
    )
    farm_embed.set_footer(text=FOOTER_TEXT)

    for channel_id, embed, view in (
        (ACHIEVEMENTS_MAIN_CHANNEL, main_embed, None),
        (ACHIEVEMENTS_FARM_CHANNEL, farm_embed, FarmAchievementView()),
        (ACHIEVEMENTS_HR_CHANNEL, hr_embed, None),
    ):
        channel = await get_channel_safe(guild, channel_id)
        if channel:
            try:
                if view:
                    await channel.send(embed=embed, view=view)
                else:
                    await channel.send(embed=embed)
            except discord.HTTPException:
                pass


# =====================================================================
#  КЛАСС БОТА (Для поддержки Persistent Views)
# =====================================================================
class PawBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        # Обязательная регистрация View без таймаута, чтобы кнопки пережили перезапуск бота
        self.add_view(ControlPanelView())
        self.add_view(PawPanelView())
        self.add_view(ApplicationsPanelView())
        self.add_view(DeptSelectionView())
        self.add_view(HRActivitySelectView())
        self.add_view(FarmAchievementView())
        
        # Запуск луп-таски
        minute_update_task.start()
        
        # Синхронизация Slash-команд
        await self.tree.sync()
        print("Бот готов! Slash команды синхронизированы.")

bot = PawBot()

# =====================================================================
#  ОБРАБОТЧИКИ СОБЫТИЙ (Event Listeners)
# =====================================================================
@bot.listen("on_message")
async def hr_screenshot_listener(message: discord.Message):
    """Слушатель перехватывает скриншоты для HR отчетов."""
    if message.author.bot or not message.attachments:
        return
        
    uid = message.author.id
    if uid in hr_expected_uploads:
        report_type, interaction, ts = hr_expected_uploads.pop(uid)
        
        attachment = message.attachments[0]
        file_bytes = await attachment.read()
        
        hr_pending_uploads[uid] = (
            file_bytes, 
            attachment.filename, 
            datetime.datetime.now(datetime.timezone.utc)
        )

        view = discord.ui.View(timeout=300)
        view.add_item(
            discord.ui.Button(
                label="Заполнить форму отчета", 
                style=discord.ButtonStyle.primary, 
                custom_id=f"fill_hr_report:{uid}:{report_type}"
            )
        )
        
        try:
            await message.reply("📸 Скриншот принят! Нажми кнопку ниже для заполнения данных.", view=view)
        except discord.HTTPException:
            pass

@bot.listen("on_interaction")
async def dynamic_buttons_listener(interaction: discord.Interaction):
    """Динамический обработчик кнопок с аргументами в custom_id"""
    if interaction.type != discord.InteractionType.component or not interaction.data:
        return

    custom_id = interaction.data.get("custom_id", "")
    if not custom_id:
        return

    try:
        # --- Одобрение заявки в семью ---
        if custom_id.startswith("fam_app_approve:"):
            parts = custom_id.split(":")
            if len(parts) != 3:
                return
            applicant_id, ooc_age = int(parts[1]), int(parts[2])

            await interaction.response.defer(ephemeral=True)
            guild = interaction.guild
            if not guild:
                return await interaction.followup.send("❌ Только на сервере.", ephemeral=True)

            member = guild.get_member(applicant_id)
            if member:
                for role_id in (MAIN_FAMILY_ROLE_ID, NEWBIE_ROLE_ID):
                    role = guild.get_role(role_id)
                    if role:
                        try:
                            await member.add_roles(role, reason="Одобрение заявки в семью Paw")
                        except discord.HTTPException:
                            pass
                try:
                    await member.send("🎉 Ваша заявка в семью Paw была **одобрена**!")
                except discord.Forbidden:
                    pass

            if 16 <= ooc_age < 18:
                underage_ch = await get_channel_safe(guild, UNDERAGE_LOG_CHANNEL_ID)
                if underage_ch:
                    embed_u = discord.Embed(title="⚠️ Кандидат с ИС (16-17 лет)", color=discord.Color.orange(),
                                            timestamp=datetime.datetime.now(datetime.timezone.utc))
                    embed_u.add_field(name="Кандидат", value=member.mention if member else f"<@{applicant_id}>", inline=False)
                    embed_u.add_field(name="Возраст", value=str(ooc_age), inline=True)
                    embed_u.add_field(
                        name="Испытательный срок до",
                        value=(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=14)).strftime("%d.%m.%Y"),
                        inline=True,
                    )
                    embed_u.set_footer(text=FOOTER_TEXT)
                    try:
                        await underage_ch.send(embed=embed_u)
                    except discord.HTTPException:
                        pass

            if interaction.message and interaction.message.embeds:
                embed = interaction.message.embeds[0]
                embed.color = discord.Color.green()
                old = str(embed.title or "")
                if not old.startswith("✅"):
                    embed.title = truncate_text(f"✅ Одобрено | {old}", 256)
                embed.add_field(name="Проверил", value=interaction.user.mention, inline=False)
                embed.set_footer(text=FOOTER_TEXT)
                try:
                    await interaction.message.edit(embed=embed, view=None)
                except discord.HTTPException:
                    pass

            await interaction.followup.send("✅ Заявка одобрена!", ephemeral=True)
            await update_registry_message(guild)

        elif custom_id.startswith("fam_app_reject:"):
            parts = custom_id.split(":")
            if len(parts) != 2:
                return
            await interaction.response.send_modal(FamilyRejectReasonModal(int(parts[1])))

        # --- Заявки в отделы ---
        elif custom_id.startswith("dept_app_approve:"):
            parts = custom_id.split(":")
            if len(parts) != 3:
                return
            await interaction.response.send_modal(DecisionReasonModal("Принято", int(parts[1]), parts[2]))

        elif custom_id.startswith("dept_app_reject:"):
            parts = custom_id.split(":")
            if len(parts) != 3:
                return
            await interaction.response.send_modal(DecisionReasonModal("Отклонено", int(parts[1]), parts[2]))

        elif custom_id.startswith("dept_app_interview:"):
            parts = custom_id.split(":")
            if len(parts) != 3:
                return
            applicant_id = int(parts[1])

            await interaction.response.defer(ephemeral=True)
            guild = interaction.guild
            if not guild:
                return await interaction.followup.send("❌ Только на сервере.", ephemeral=True)

            applicant = guild.get_member(applicant_id)
            if not applicant:
                return await interaction.followup.send("❌ Кандидат не найден.", ephemeral=True)

            overwrites = {
                guild.default_role: discord.PermissionOverwrite(read_messages=False),
                applicant: discord.PermissionOverwrite(read_messages=True, send_messages=True, connect=True, speak=True),
            }
            hr_role = guild.get_role(HR_ROLE_ID)
            if hr_role:
                overwrites[hr_role] = discord.PermissionOverwrite(read_messages=True, send_messages=True, connect=True, speak=True)

            try:
                category = await guild.create_category(name=f"Обзвон - {applicant.display_name}", overwrites=overwrites)
                text_ch = await guild.create_text_channel(name="чат-обзвона", category=category)
                await guild.create_voice_channel(name="Голосовой-обзвон", category=category)
                await text_ch.send(f"📞 {applicant.mention}, вас вызвали на обзвон в отдел HR! Ожидайте модератора {interaction.user.mention}.")
            except discord.HTTPException as e:
                return await interaction.followup.send(f"❌ Не удалось создать комнаты: `{e}`", ephemeral=True)

            await interaction.followup.send(f"✅ Комнаты обзвона созданы: {text_ch.mention}", ephemeral=True)

        # --- Модерация отчетов ---
        elif custom_id.startswith("rep_app:"):
            parts = custom_id.split(":")
            if len(parts) != 5:
                return
            author_id, orig_msg_id, target_ch_id = int(parts[1]), int(parts[2]), int(parts[3])
            duration_hours = float(parts[4])

            await interaction.response.defer(ephemeral=True)

            if interaction.message and interaction.message.embeds:
                embed = interaction.message.embeds[0]
                embed.color = discord.Color.green()
                old = str(embed.title or "").replace("📊 ", "")
                if not old.startswith("✅"):
                    embed.title = truncate_text(f"✅ Одобрено | {old}", 256)
                embed.add_field(name="Проверил", value=interaction.user.mention, inline=False)
                embed.set_footer(text=FOOTER_TEXT)
                try:
                    await interaction.message.edit(embed=embed, view=None)
                except discord.HTTPException:
                    pass

                orig_ch = await get_channel_safe(interaction.guild, target_ch_id)
                if orig_ch:
                    try:
                        msg = await orig_ch.fetch_message(orig_msg_id)
                        await msg.edit(embed=embed)
                    except discord.HTTPException:
                        pass

            if duration_hours > 3:
                notify_at = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=duration_hours - 3)).isoformat()
                await db_exec(
                    "INSERT INTO scheduled_notifications (user_id, notify_at, duration_hours) VALUES (?, ?, ?)",
                    (author_id, notify_at, duration_hours),
                    commit=True,
                )

            await interaction.followup.send("✅ Отчет одобрен!", ephemeral=True)

        elif custom_id.startswith("rep_rej:"):
            parts = custom_id.split(":")
            if len(parts) != 4:
                return
            await interaction.response.send_modal(ReportRejectModal(int(parts[1]), int(parts[2]), int(parts[3])))

        # --- Заполнение отчета после загрузки скриншота ---
        elif custom_id.startswith("fill_hr_report:"):
            parts = custom_id.split(":", 2)
            if len(parts) != 3:
                return
            if interaction.user.id != int(parts[1]):
                return await interaction.response.send_message("❌ Это не ваш отчет!", ephemeral=True)

            if parts[2] == "Объявление":
                await interaction.response.send_modal(HRAdDetailsModal(source_message=interaction.message))
            else:
                await interaction.response.send_modal(HRMarketDetailsModal(source_message=interaction.message))

    except Exception:
        traceback.print_exc()
        try:
            if not interaction.response.is_done():
                await interaction.response.send_message("⚠️ Ошибка при обработке кнопки.", ephemeral=True)
            else:
                await interaction.followup.send("⚠️ Ошибка при обработке кнопки.", ephemeral=True)
        except Exception:
            pass


# =====================================================================
#  ФОНОВАЯ ЗАДАЧА (каждые 2 минуты)
# =====================================================================
@tasks.loop(minutes=2)
async def minute_update_task():
    global _last_presence_count

    try:
        now = datetime.datetime.now(datetime.timezone.utc)

        # Очистка устаревших кэшей скриншотов HR
        for cache in (hr_expected_uploads, hr_pending_uploads):
            for uid in [u for u, d in cache.items() if (now - d[2]).total_seconds() > 300]:
                cache.pop(uid, None)

        rows = await db_exec(
            "SELECT id, user_id, duration_hours FROM scheduled_notifications WHERE notify_at <= ?",
            (now.isoformat(),),
            fetchall=True,
        ) or []

        for row_id, user_id, duration_hours in rows:
            user = bot.get_user(user_id)
            if user is None:
                try:
                    user = await bot.fetch_user(user_id)
                except discord.HTTPException:
                    user = None
            if user:
                try:
                    await user.send(f"⚠️ До окончания вашей рекламы на Маркетплейсе (срок: {duration_hours} ч.) осталось **3 часа**!")
                except discord.Forbidden:
                    pass
            await db_exec("DELETE FROM scheduled_notifications WHERE id = ?", (row_id,), commit=True)

        for guild in bot.guilds:
            try:
                count = await count_family_members(guild)
                if count != _last_presence_count:
                    await bot.change_presence(activity=discord.Game(name=f"Состав семьи: {count} чел. | Dev: Foxy Paw | 78666"))
                    _last_presence_count = count
                await update_registry_message(guild)
            except Exception:
                traceback.print_exc()

    except Exception:
        traceback.print_exc()


# =====================================================================
#  SLASH-КОМАНДЫ (Полностью дописанные)
# =====================================================================
def get_command_channel(interaction: discord.Interaction):
    channel = interaction.channel
    if channel is None and interaction.guild:
        channel = interaction.guild.get_channel(interaction.channel_id)
    return channel if channel is not None and hasattr(channel, "send") else None

@bot.tree.command(name="force_refresh_panels", description="Принудительное обновление всех панелей")
@app_commands.checks.has_permissions(administrator=True)
async def force_refresh_panels(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    if not interaction.guild:
        return await interaction.followup.send("❌ Только на сервере.", ephemeral=True)

    ok = await sync_treasury_channel(interaction.guild)
    await update_registry_message(interaction.guild)

    try:
        count = await count_family_members(interaction.guild)
        await bot.change_presence(activity=discord.Game(name=f"Состав семьи: {count} чел. | Dev: Foxy Paw | 78666"))
    except Exception:
        traceback.print_exc()

    await interaction.followup.send(
        "🔄 Панели обновлены!" if ok else "🔄 Обновлено, но панель казны не найдена — используй /setup_treasury.",
        ephemeral=True,
    )

@bot.tree.command(name="setup_treasury", description="Развернуть панель Казны")
@app_commands.checks.has_permissions(administrator=True)
async def setup_treasury(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    if not interaction.guild:
        return await interaction.followup.send("❌ Только на сервере.", ephemeral=True)

    channel = get_command_channel(interaction)
    if not channel:
        return await interaction.followup.send("❌ Используйте команду в текстовом канале.", ephemeral=True)

    try:
        msg = await channel.send(embed=await build_treasury_embed(interaction.guild), view=ControlPanelView())
    except discord.HTTPException as e:
        traceback.print_exc()
        return await interaction.followup.send(
            f"❌ Не удалось создать панель. Проверьте права бота (View/Send/Embed/Attach).\n`{e}`", ephemeral=True)

    await set_config("treasury_channel_id", str(channel.id))
    await set_config("treasury_message_id", str(msg.id))
    await interaction.followup.send(f"✅ Панель Казны создана: {msg.jump_url}", ephemeral=True)

@bot.tree.command(name="setup_family_registry", description="Развернуть реестр состава Семьи Paw")
@app_commands.checks.has_permissions(administrator=True)
async def setup_family_registry(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    if not interaction.guild:
        return await interaction.followup.send("❌ Только на сервере.", ephemeral=True)

    channel = get_command_channel(interaction)
    if not channel:
        return await interaction.followup.send("❌ Используйте команду в текстовом канале.", ephemeral=True)

    try:
        msg = await channel.send(embed=await build_paw_embed(interaction.guild), view=PawPanelView())
        await set_config("registry_channel_id", str(channel.id))
        await set_config("registry_message_id", str(msg.id))
        await interaction.followup.send(f"✅ Реестр установлен: {msg.jump_url}", ephemeral=True)
    except discord.HTTPException as e:
        traceback.print_exc()
        await interaction.followup.send(f"❌ Не удалось создать реестр.\n`{e}`", ephemeral=True)

@bot.tree.command(name="setup_applications", description="Развернуть панель заявок (Семья и Отделы)")
@app_commands.checks.has_permissions(administrator=True)
async def setup_applications(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    channel = get_command_channel(interaction)
    if not channel:
        return await interaction.followup.send("❌ Используйте команду в текстовом канале.", ephemeral=True)

    embed_fam = discord.Embed(title="🐾 Заявки в Семью Paw", description="Нажмите кнопку ниже, чтобы подать заявку в нашу семью.", color=discord.Color.purple())
    embed_fam.set_footer(text=FOOTER_TEXT)
    
    embed_dept = discord.Embed(title="🏢 Заявки в Отделы", description="Выберите отдел, в который хотите вступить.", color=discord.Color.blue())
    embed_dept.set_footer(text=FOOTER_TEXT)

    try:
        await channel.send(embed=embed_fam, view=ApplicationsPanelView())
        await channel.send(embed=embed_dept, view=DeptSelectionView())
        await interaction.followup.send("✅ Панели заявок установлены.", ephemeral=True)
    except discord.HTTPException:
        await interaction.followup.send("❌ Ошибка отправки панелей.", ephemeral=True)

@bot.tree.command(name="setup_hr", description="Развернуть панель отчетов HR")
@app_commands.checks.has_permissions(administrator=True)
async def setup_hr(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    channel = get_command_channel(interaction)
    if not channel:
        return await interaction.followup.send("❌ Ошибка канала.", ephemeral=True)
        
    embed = discord.Embed(title="👥 Панель Отчетности HR", description="Выберите тип отчета ниже.", color=discord.Color.green())
    embed.set_footer(text=FOOTER_TEXT)
    try:
        await channel.send(embed=embed, view=HRActivitySelectView())
        await interaction.followup.send("✅ Панель HR установлена.", ephemeral=True)
    except discord.HTTPException:
        await interaction.followup.send("❌ Ошибка отправки панели.", ephemeral=True)

@bot.tree.command(name="setup_achievements", description="Опубликовать панели достижений")
@app_commands.checks.has_permissions(administrator=True)
async def setup_achievements(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    if not interaction.guild:
        return await interaction.followup.send("❌ Только на сервере.", ephemeral=True)
        
    await publish_achievements(interaction.guild)
    await interaction.followup.send("✅ Достижения опубликованы в соответствующих каналах.", ephemeral=True)


# =====================================================================
#  ТОЧКА ВХОДА
# =====================================================================
if __name__ == "__main__":
    if not TOKEN:
        print("❌ Токен бота не найден! Проверьте файл .env")
    else:
        bot.run(TOKEN)