from datetime import datetime, timedelta
from functools import singledispatch
import io
import os
import sqlite3
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Union

try:
    from PIL import Image, ImageDraw, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

USD_RATE = 41.50
DAILY_OVERDUE_FEE = 50.0  

SPORT_COLORS = {
    "Фітнес": "#1B4332",
    "Тренажерний зал": "#1D3557",
    "Плавання": "#0077B6",
    "Бокс": "#6B1D2F",
    "Йога": "#4A2E5D",
    "Кроссфіт": "#7F4F24",
}

COVER_CACHE = {}


def get_sport_banner_image(sport_type: str, width=220, height=440):
    if not HAS_PIL:
        return None
    cache_key = f"{sport_type}_{width}x{height}"
    if cache_key in COVER_CACHE:
        return COVER_CACHE[cache_key]

    color = SPORT_COLORS.get(sport_type, "#1B4332")
    img = Image.new("RGB", (width, height), color=color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, width - 10, height - 10], outline="#E2E8F0", width=3)
    draw.text((width // 2, height // 2 - 15), "SPORTPULSE CLUB", fill="#FFFFFF", anchor="mm")
    draw.text((width // 2, height // 2 + 15), f"Напрямок: {sport_type}", fill="#CBD5E0", anchor="mm")

    photo = ImageTk.PhotoImage(img)
    COVER_CACHE[cache_key] = photo
    return photo


@singledispatch
def process_club_query(data):
    raise TypeError(f"[Помилка]: Непідтримуваний тип запиту: {type(data).__name__}")


@process_club_query.register(int)
def _(data: int) -> str:
    return f"[Пошук за ID (int)]: Знайдено об'єкт клубу з ідентифікатором #{data}."


@process_club_query.register(str)
def _(data: str) -> str:
    clean_str = data.strip()
    return f"[Текстовий пошук (str)]: Фільтрація за ключем '{clean_str.upper()}' ({len(clean_str)} симв.)."


@process_club_query.register(list)
def _(data: list) -> str:
    if not data:
        return "[Пакетний режим (list)]: Список ідентифікаторів порожній!"
    return f"[Пакетний режим (list)]: Обробка пакету з {len(data)} абонементів: {data}"


def calculate_subscription_cost(*args: Union[int, float]) -> float:
    """Перевантажений розрахунок вартості: (ціна), (ціна, місяці) або (ціна, місяці, знижка_частка)."""
    if len(args) == 0:
        raise ValueError("Необхідно передати хоча б один параметр розрахунку!")
    for arg in args:
        if not isinstance(arg, (int, float)):
            raise TypeError(f"Параметр '{arg}' має бути числом!")
        if arg < 0:
            raise ValueError(f"Значення '{arg}' не може бути від'ємним!")

    if len(args) == 1:
        return float(args[0])
    elif len(args) == 2:
        return float(args[0] * args[1])
    elif len(args) == 3:
        if args[2] > 1:
            raise ValueError("Коефіцієнт знижки має бути в межах [0, 1]!")
        base_sum = args[0] * args[1]
        return round(base_sum * (1.0 - args[2]), 2)
    else:
        raise ValueError("Підтримується від 1 до 3 параметрів включно.")


class TrainingZone:
    def __init__(self, zone_name: str, area_sqm: float, max_capacity: int):
        self.zone_name = zone_name
        self.area_sqm = area_sqm
        self.max_capacity = max_capacity

    def get_info(self) -> str:
        return f"[Тренувальна зона] {self.zone_name} | Площа: {self.area_sqm} м² | Місткість: {self.max_capacity} осіб"


class SwimmingPoolZone(TrainingZone):
    def __init__(self, zone_name: str, area_sqm: float, max_capacity: int, lanes: int, water_temp: float):
        super().__init__(zone_name, area_sqm, max_capacity)
        self.lanes = lanes
        self.water_temp = water_temp

    def get_info(self) -> str:
        return (
            f"[Басейн] {self.zone_name} | Доріжок: {self.lanes} | "
            f"Температура води: {self.water_temp}°C | Місткість: {self.max_capacity} осіб"
        )


class MembershipPlan:
    def __init__(self, membership_id: int, title: str, sport_type: str, duration_days: int,
                 price: float, description: str = "", is_active: bool = True):
        if not title or not title.strip():
            raise ValueError("Назва абонемента не може бути порожньою.")
        if not (1 <= int(duration_days) <= 365):
            raise ValueError("Тривалість абонемента має бути в межах від 1 до 365 днів.")
        if float(price) <= 0:
            raise ValueError("Вартість абонемента має бути більшою за 0.")

        self.membership_id = int(membership_id)
        self.title = title.strip()
        self.sport_type = sport_type
        self.duration_days = int(duration_days)
        self.price = float(price)
        self.description = description or f"Абонемент '{self.title}' ({self.sport_type}) на {self.duration_days} дн."
        self.is_active = bool(is_active)


class Client:
    def __init__(self, client_id: int, full_name: str, card_no: str, phone: str,
                 birth_date: str = "01.01.2000", is_blocked: bool = False,
                 photo_blob: bytes = None, password: str = "1234"):
        if not full_name or not full_name.strip():
            raise ValueError("ПІБ клієнта не може бути порожнім.")
        self.client_id = int(client_id)
        self.full_name = full_name.strip()
        self.card_no = card_no.strip()
        self.phone = phone.strip()
        self.birth_date = birth_date
        self.is_blocked = bool(is_blocked)
        self.photo_blob = photo_blob
        self.password = password or "1234"


class SubscriptionRecord:
    def __init__(self, sub_id: int, plan: MembershipPlan, client: Client,
                 start_date: datetime = None, end_date: datetime = None,
                 visits_used: int = 0, is_closed: bool = False, penalty_paid: bool = False):
        self.sub_id = int(sub_id)
        self.plan = plan
        self.client = client
        self.start_date = start_date or datetime.now()
        self.end_date = end_date or (self.start_date + timedelta(days=plan.duration_days))
        self.visits_used = int(visits_used)
        self.is_closed = bool(is_closed)
        self.penalty_paid = bool(penalty_paid)

    def get_overdue_days(self) -> int:
        now = datetime.now()
        if not self.is_closed and now > self.end_date:
            return (now - self.end_date).days
        return 0

    def calculate_penalty(self) -> int:
        if self.penalty_paid:
            return 0
        return int(self.get_overdue_days() * DAILY_OVERDUE_FEE)


class SportClubDataModule:
    def __init__(self, db_path: str = "sport_club.db"):
        self.conn = sqlite3.connect(db_path)
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self._init_schema()

    def _init_schema(self):
        cur = self.conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS Memberships (
                membership_id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                sport_type TEXT NOT NULL,
                duration_days INTEGER NOT NULL,
                price REAL NOT NULL,
                description TEXT,
                is_active INTEGER DEFAULT 1
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS Clients (
                client_id INTEGER PRIMARY KEY,
                full_name TEXT NOT NULL,
                card_no TEXT UNIQUE NOT NULL,
                phone TEXT NOT NULL,
                birth_date TEXT,
                is_blocked INTEGER DEFAULT 0,
                photo_blob BLOB,
                password TEXT DEFAULT '1234'
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS Subscriptions (
                sub_id INTEGER PRIMARY KEY,
                membership_id INTEGER NOT NULL,
                client_id INTEGER NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                visits_used INTEGER DEFAULT 0,
                is_closed INTEGER DEFAULT 0,
                penalty_paid INTEGER DEFAULT 0,
                FOREIGN KEY (membership_id) REFERENCES Memberships(membership_id) ON DELETE RESTRICT,
                FOREIGN KEY (client_id) REFERENCES Clients(client_id) ON DELETE CASCADE
            )
        """)
        self.conn.commit()

    def is_empty(self) -> bool:
        cur = self.conn.cursor()
        cur.execute("SELECT COUNT(*) FROM Memberships")
        return cur.fetchone()[0] == 0

    def save_membership(self, m: MembershipPlan):
        self.conn.execute("""
            INSERT OR REPLACE INTO Memberships
            (membership_id, title, sport_type, duration_days, price, description, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (m.membership_id, m.title, m.sport_type, m.duration_days, m.price, m.description, int(m.is_active)))
        self.conn.commit()

    def delete_membership(self, membership_id: int):
        self.conn.execute("DELETE FROM Memberships WHERE membership_id = ?", (int(membership_id),))
        self.conn.commit()

    def save_client(self, c: Client):
        self.conn.execute("""
            INSERT OR REPLACE INTO Clients
            (client_id, full_name, card_no, phone, birth_date, is_blocked, photo_blob, password)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (c.client_id, c.full_name, c.card_no, c.phone, c.birth_date, int(c.is_blocked), c.photo_blob, c.password))
        self.conn.commit()

    def update_client_photo_blob(self, client_id: int, blob_bytes: bytes):
        self.conn.execute("UPDATE Clients SET photo_blob = ? WHERE client_id = ?", (blob_bytes, int(client_id)))
        self.conn.commit()

    def save_subscription(self, s: SubscriptionRecord):
        self.conn.execute("""
            INSERT OR REPLACE INTO Subscriptions
            (sub_id, membership_id, client_id, start_date, end_date, visits_used, is_closed, penalty_paid)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            s.sub_id,
            s.plan.membership_id,
            s.client.client_id,
            s.start_date.strftime("%Y-%m-%d %H:%M:%S"),
            s.end_date.strftime("%Y-%m-%d %H:%M:%S"),
            s.visits_used,
            int(s.is_closed),
            int(s.penalty_paid),
        ))
        self.conn.commit()

    def load_memberships(self) -> list[MembershipPlan]:
        rows = self.conn.execute(
            "SELECT membership_id, title, sport_type, duration_days, price, description, is_active FROM Memberships ORDER BY sport_type, price"
        ).fetchall()
        return [MembershipPlan(r[0], r[1], r[2], r[3], r[4], r[5], bool(r[6])) for r in rows]

    def load_clients(self) -> list[Client]:
        rows = self.conn.execute(
            "SELECT client_id, full_name, card_no, phone, birth_date, is_blocked, photo_blob, password FROM Clients ORDER BY client_id"
        ).fetchall()
        return [Client(r[0], r[1], r[2], r[3], r[4] or "01.01.2000", bool(r[5]), r[6], r[7] or "1234") for r in rows]

    def load_subscriptions(self, plans_map: dict[int, MembershipPlan], clients_map: dict[int, Client]) -> list[SubscriptionRecord]:
        rows = self.conn.execute("""
            SELECT sub_id, membership_id, client_id, start_date, end_date, visits_used, is_closed, penalty_paid
            FROM Subscriptions ORDER BY sub_id
        """).fetchall()
        records = []
        for r in rows:
            p = plans_map.get(r[1])
            c = clients_map.get(r[2])
            if p and c:
                st = datetime.strptime(r[3], "%Y-%m-%d %H:%M:%S")
                en = datetime.strptime(r[4], "%Y-%m-%d %H:%M:%S")
                records.append(SubscriptionRecord(r[0], p, c, st, en, r[5], bool(r[6]), bool(r[7])))
        return records

    def get_subscriptions_lookup_rows(self) -> list[tuple]:
        query = """
            SELECT
                S.sub_id,
                M.title,
                C.full_name || ' (' || C.card_no || ')',
                substr(S.start_date, 1, 10),
                substr(S.end_date, 1, 10),
                S.visits_used,
                CASE WHEN S.is_closed = 1 THEN 'Закрито' ELSE 'Активний' END
            FROM Subscriptions S
            INNER JOIN Memberships M ON S.membership_id = M.membership_id
            INNER JOIN Clients C ON S.client_id = C.client_id
            ORDER BY S.sub_id DESC
        """
        return self.conn.execute(query).fetchall()


class SportClub:
    def __init__(self, name: str, db_module: SportClubDataModule):
        self.name = name
        self.dm = db_module
        self._plans: list[MembershipPlan] = []
        self._clients: list[Client] = []
        self._subscriptions: list[SubscriptionRecord] = []
        self._sub_counter = 1
        self.cash_balance = 15000.0
        self.currency = "UAH"

        self.zones: list[TrainingZone] = [
            TrainingZone("Силова та кардіо-зона", 420.0, 45),
            TrainingZone("Зал групових програм та йоги", 180.0, 25),
            SwimmingPoolZone("Олімпійський басейн", 650.0, 40, lanes=6, water_temp=27.5),
        ]

    def sync_from_db(self):
        self._plans = self.dm.load_memberships()
        self._clients = self.dm.load_clients()
        p_map = {p.membership_id: p for p in self._plans}
        c_map = {c.client_id: c for c in self._clients}
        self._subscriptions = self.dm.load_subscriptions(p_map, c_map)
        self._sub_counter = max([s.sub_id for s in self._subscriptions] or [0]) + 1

    def add_plan(self, plan: MembershipPlan):
        self._plans.append(plan)
        self.dm.save_membership(plan)

    def remove_plan(self, plan: MembershipPlan) -> tuple[bool, str]:
        has_active = any(s.plan.membership_id == plan.membership_id and not s.is_closed for s in self._subscriptions)
        if has_active:
            return False, "Неможливо видалити тариф: існують активні абонементи клієнтів за цим планом!"
        self._plans.remove(plan)
        self.dm.delete_membership(plan.membership_id)
        return True, f"Тариф '{plan.title}' успішно видалено з каталогу."

    def register_client(self, client: Client):
        self._clients.append(client)
        self.dm.save_client(client)

    def toggle_client_block(self, client_id: int) -> tuple[bool, str]:
        c = next((x for x in self._clients if x.client_id == int(client_id)), None)
        if not c:
            return False, "Клієнта не знайдено."
        c.is_blocked = not c.is_blocked
        self.dm.save_client(c)
        state = "заблоковано" if c.is_blocked else "розблоковано"
        return True, f"Клієнта {c.full_name} ({c.card_no}) {state}."

    def sell_subscription(self, membership_id: int, client_id: int, simulate_days_ago: int = 0) -> tuple[bool, str]:
        plan = next((p for p in self._plans if p.membership_id == int(membership_id)), None)
        client = next((c for c in self._clients if c.client_id == int(client_id)), None)

        if not plan:
            return False, "Обраний тарифний план не знайдено."
        if not plan.is_active:
            return False, "Обраний тарифний план архівовано і недоступний для продажу."
        if not client:
            return False, "Клієнта з таким ID не знайдено."
        if client.is_blocked:
            return False, f"Клієнт {client.full_name} заблокований (відсутній медогляд або борг)!"

        start_dt = datetime.now() - timedelta(days=simulate_days_ago)
        end_dt = start_dt + timedelta(days=plan.duration_days)
        sub = SubscriptionRecord(self._sub_counter, plan, client, start_date=start_dt, end_date=end_dt)

        self._subscriptions.append(sub)
        self._sub_counter += 1
        self.cash_balance += plan.price
        self.dm.save_subscription(sub)

        return True, (
            f"Абонемент '{plan.title}' оформлено для {client.full_name} "
            f"(діє до {end_dt.strftime('%d.%m.%Y')}). До каси зараховано {plan.price} грн."
        )

    def check_in_visit(self, sub_id: int) -> tuple[bool, str]:
        sub = next((s for s in self._subscriptions if s.sub_id == int(sub_id) and not s.is_closed), None)
        if not sub:
            return False, "Активний абонемент не знайдено."
        if sub.client.is_blocked:
            return False, "Доступ до залу заборонено: картку клієнта заблоковано."
        sub.visits_used += 1
        self.dm.save_subscription(sub)
        return True, f"Візит зафіксовано! Клієнт: {sub.client.full_name}. Всього відвідувань: {sub.visits_used}."

    def close_subscription(self, sub_id: int) -> tuple[bool, str, int]:
        sub = next((s for s in self._subscriptions if s.sub_id == int(sub_id) and not s.is_closed), None)
        if not sub:
            return False, "Активний запис не знайдено.", 0

        penalty = sub.calculate_penalty()
        sub.is_closed = True
        if penalty > 0:
            sub.penalty_paid = True
            self.cash_balance += penalty

        self.dm.save_subscription(sub)
        if penalty > 0:
            return True, f"Абонемент закрито. Сплачено пеню за прострочення: {penalty} грн.", penalty
        return True, "Абонемент успішно закрито без заборгованості.", 0

    def calculate_statistics(self) -> dict:
        total_plans = len(self._plans)
        active_subs = sum(1 for s in self._subscriptions if not s.is_closed)
        overdue_subs = sum(1 for s in self._subscriptions if not s.is_closed and s.calculate_penalty() > 0)
        return {
            "total_plans": total_plans,
            "active_clients": sum(1 for c in self._clients if not c.is_blocked),
            "active_subs": active_subs,
            "overdue_subs": overdue_subs,
        }


class AuthDialog(tk.Toplevel):
    def __init__(self, parent, club: SportClub):
        super().__init__(parent)
        self.club = club
        self.title("Авторизація — ІС «SportPulse»")
        self.geometry("440x380")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.result_role = None
        self.result_client_id = None
        self.configure(bg="#F8FAFC", padx=25, pady=20)

        tk.Label(self, text="ІС «SportPulse»", font=("Segoe UI", 18, "bold"), bg="#F8FAFC", fg="#1B4332").pack()
        tk.Label(self, text="Система управління спортивним клубом", font=("Segoe UI", 9), bg="#F8FAFC", fg="#64748B").pack(pady=(0, 15))

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)

        # Вкладка Клієнта
        tab_client = tk.Frame(nb, bg="#FFFFFF", padx=18, pady=15)
        nb.add(tab_client, text="Клієнт клубу")

        tk.Label(tab_client, text="Оберіть профіль клієнта:", font=("Segoe UI", 9, "bold"), bg="#FFFFFF").pack(anchor="w")
        c_vals = [f"{c.client_id}: {c.full_name} ({c.card_no})" for c in self.club._clients]
        self.cb_client = ttk.Combobox(tab_client, values=c_vals, state="readonly")
        self.cb_client.pack(fill="x", pady=(4, 10))
        if c_vals:
            self.cb_client.current(0)

        tk.Label(tab_client, text="Пароль (за замовчуванням: 1234):", font=("Segoe UI", 9, "bold"), bg="#FFFFFF").pack(anchor="w")
        self.ent_client_pwd = ttk.Entry(tab_client, show="*")
        self.ent_client_pwd.insert(0, "1234")
        self.ent_client_pwd.pack(fill="x", pady=(4, 15))

        ttk.Button(tab_client, text="Увійти як Клієнт", style="Accent.TButton", command=self._login_client).pack(fill="x")

        tab_admin = tk.Frame(nb, bg="#FFFFFF", padx=18, pady=15)
        nb.add(tab_admin, text="Адміністратор")

        tk.Label(tab_admin, text="Логін адміністратора:", font=("Segoe UI", 9, "bold"), bg="#FFFFFF").pack(anchor="w")
        self.ent_admin_login = ttk.Entry(tab_admin)
        self.ent_admin_login.insert(0, "admin")
        self.ent_admin_login.pack(fill="x", pady=(4, 10))

        tk.Label(tab_admin, text="Пароль (admin):", font=("Segoe UI", 9, "bold"), bg="#FFFFFF").pack(anchor="w")
        self.ent_admin_pwd = ttk.Entry(tab_admin, show="*")
        self.ent_admin_pwd.insert(0, "admin")
        self.ent_admin_pwd.pack(fill="x", pady=(4, 15))

        ttk.Button(tab_admin, text="Увійти як Адміністратор", style="Accent.TButton", command=self._login_admin).pack(fill="x")

        ttk.Button(self, text="Продовжити як Гість (тільки огляд тарифів)", command=self._login_guest).pack(fill="x", pady=(12, 0))

    def _login_client(self):
        val = self.cb_client.get()
        if not val:
            return messagebox.showwarning("Увага", "Оберіть профіль клієнта!", parent=self)
        c_id = int(val.split(":")[0])
        client = next((x for x in self.club._clients if x.client_id == c_id), None)
        if not client or self.ent_client_pwd.get().strip() != client.password:
            return messagebox.showerror("Помилка авторизації", "Невірний пароль клієнта!", parent=self)
        if client.is_blocked:
            return messagebox.showerror("Доступ заборонено", f"Картку {client.card_no} заблоковано адміністратором!", parent=self)
        self.result_role = "Клієнт"
        self.result_client_id = client.client_id
        self.destroy()

    def _login_admin(self):
        if self.ent_admin_login.get().strip() == "admin" and self.ent_admin_pwd.get().strip() == "admin":
            self.result_role = "Адміністратор"
            self.destroy()
        else:
            messagebox.showerror("Помилка авторизації", "Невірний логін або пароль адміністратора!", parent=self)

    def _login_guest(self):
        self.result_role = "Гість"
        self.destroy()

    def _on_close(self):
        if not self.result_role:
            self.result_role = "Гість"
        self.destroy()


class SportClubApp:
    def __init__(self, root: tk.Tk, club: SportClub):
        self.root = root
        self.club = club
        self.root.title("SportPulse / ІС Спортивного клубу")
        self.root.geometry("1180x740")

        self.current_role = tk.StringVar(value="Гість")
        self.active_client_id = tk.IntVar(value=1)
        self.sport_filter_var = tk.StringVar(value="Усі напрямки")
        self.sort_mode_var = tk.StringVar(value="За напрямком (А-Я)")

        s = ttk.Style()
        s.theme_use("clam")
        s.configure("Accent.TButton", font=("Segoe UI", 10, "bold"), foreground="#FFFFFF", background="#1B4332")
        s.configure("Treeview", rowheight=30)

        self.top_bar = tk.Frame(root, bg="#1B4332", padx=20, pady=12)
        self.top_bar.pack(fill="x")
        tk.Label(self.top_bar, text="SPORTPULSE CLUB", font=("Segoe UI", 14, "bold"), bg="#1B4332", fg="#FFFFFF").pack(side="left")

        self.lbl_user = tk.Label(self.top_bar, text="", font=("Segoe UI", 10), bg="#1B4332", fg="#D8F3DC")
        self.lbl_user.pack(side="right", padx=(10, 0))
        ttk.Button(self.top_bar, text="Змінити користувача", command=self.prompt_authentication).pack(side="right", padx=10)

        self.container = tk.Frame(root, bg="#F8FAFC")
        self.container.pack(fill="both", expand=True)

        self.sidebar = tk.Frame(self.container, bg="#E2E8F0", width=220, padx=12, pady=15)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        self.main_area = tk.Frame(self.container, bg="#F8FAFC", padx=20, pady=15)
        self.main_area.pack(side="right", fill="both", expand=True)

        self.pages = {k: tk.Frame(self.main_area, bg="#F8FAFC") for k in ["plans", "clients", "subscriptions", "db_info"]}
        self._build_plans_page()
        self._build_clients_page()
        self._build_subscriptions_page()
        self._build_db_info_page()

    def prompt_authentication(self):
        self.root.update_idletasks()
        dlg = AuthDialog(self.root, self.club)
        self.root.wait_window(dlg)
        self.current_role.set(dlg.result_role or "Гість")
        if dlg.result_client_id:
            self.active_client_id.set(dlg.result_client_id)
        self._refresh_navigation()
        self.show_page("plans")
        self.refresh_all()

    def _refresh_navigation(self):
        for w in self.sidebar.winfo_children():
            w.destroy()

        role = self.current_role.get()
        self.lbl_user.config(text=f"Роль: {role} | Каса клубу: {self.club.cash_balance:.2f} грн")

        nav_items = [("Каталог абонементів", "plans")]
        if role == "Адміністратор":
            nav_items += [
                ("Реєстр клієнтів", "clients"),
                ("Активні абонементи", "subscriptions"),
                ("Інспектор БД (SQL)", "db_info"),
            ]
        elif role == "Клієнт":
            nav_items += [("Мої абонементи", "subscriptions")]

        for title, key in nav_items:
            ttk.Button(self.sidebar, text=title, command=lambda k=key: self.show_page(k)).pack(fill="x", pady=4)

    def show_page(self, key: str):
        for p in self.pages.values():
            p.pack_forget()
        self.pages[key].pack(fill="both", expand=True)

    def refresh_all(self):
        self._refresh_plans()
        self._refresh_clients()
        self._refresh_subscriptions()
        self._refresh_db_info()
        self.lbl_user.config(text=f"Роль: {self.current_role.get()} | Каса клубу: {self.club.cash_balance:.2f} грн")

    def _build_plans_page(self):
        p = self.pages["plans"]
        top = tk.Frame(p, bg="#F8FAFC")
        top.pack(fill="x", pady=(0, 10))
        tk.Label(top, text="Каталог абонементів та програм", font=("Segoe UI", 16, "bold"), bg="#F8FAFC").pack(side="left")

        self.btn_add_plan = ttk.Button(top, text="+ Додати абонемент", style="Accent.TButton", command=self._open_add_plan_dialog)
        self.btn_buy_plan = ttk.Button(top, text="Оформити обраний абонемент", style="Accent.TButton", command=self._client_buy_plan)

        flt = tk.Frame(p, bg="#F8FAFC")
        flt.pack(fill="x", pady=(0, 8))
        tk.Label(flt, text="Напрямок:", bg="#F8FAFC").pack(side="left")
        cb_sp = ttk.Combobox(flt, textvariable=self.sport_filter_var, values=["Усі напрямки"] + list(SPORT_COLORS.keys()), state="readonly", width=18)
        cb_sp.pack(side="left", padx=(5, 15))
        cb_sp.bind("<<ComboboxSelected>>", lambda e: self._refresh_plans())

        tk.Label(flt, text="Сортування:", bg="#F8FAFC").pack(side="left")
        cb_so = ttk.Combobox(flt, textvariable=self.sort_mode_var, values=["За напрямком (А-Я)", "За ціною (зростання)", "За тривалістю"], state="readonly", width=20)
        cb_so.pack(side="left", padx=5)
        cb_so.bind("<<ComboboxSelected>>", lambda e: self._refresh_plans())

        self.lbl_stats = tk.Label(p, text="", bg="#FFFFFF", bd=1, relief="solid", pady=6)
        self.lbl_stats.pack(fill="x", pady=(0, 8))

        cols = ("id", "sport", "title", "days", "price", "status")
        self.tree_plans = ttk.Treeview(p, columns=cols, show="headings")
        for c, h, w in [("id", "Код", 50), ("sport", "Напрямок", 140), ("title", "Назва тарифу", 280), ("days", "Тривалість (дн.)", 110), ("price", "Ціна (грн)", 100), ("status", "Статус", 100)]:
            self.tree_plans.heading(c, text=h)
            self.tree_plans.column(c, width=w, anchor="center" if c not in ("sport", "title") else "w")
        self.tree_plans.pack(fill="both", expand=True)

        btn_bar = tk.Frame(p, bg="#F8FAFC")
        btn_bar.pack(fill="x", pady=(8, 0))
        self.btn_del_plan = ttk.Button(btn_bar, text="Видалити обраний тариф", command=self._delete_selected_plan)

    def _refresh_plans(self):
        role = self.current_role.get()
        self.btn_add_plan.pack_forget()
        self.btn_buy_plan.pack_forget()
        self.btn_del_plan.pack_forget()

        if role == "Адміністратор":
            self.btn_add_plan.pack(side="right")
            self.btn_del_plan.pack(side="left")
        elif role == "Клієнт":
            self.btn_buy_plan.pack(side="right")

        self.tree_plans.delete(*self.tree_plans.get_children())
        items = list(self.club._plans)
        if self.sport_filter_var.get() != "Усі напрямки":
            items = [x for x in items if x.sport_type == self.sport_filter_var.get()]

        sm = self.sort_mode_var.get()
        if sm == "За напрямком (А-Я)":
            items.sort(key=lambda x: (x.sport_type, x.price))
        elif sm == "За ціною (зростання)":
            items.sort(key=lambda x: x.price)
        elif sm == "За тривалістю":
            items.sort(key=lambda x: x.duration_days)

        for m in items:
            st = "Доступний" if m.is_active else "Архівний"
            self.tree_plans.insert("", "end", values=(m.membership_id, m.sport_type, m.title, m.duration_days, f"{m.price:.2f}", st))

        st = self.club.calculate_statistics()
        self.lbl_stats.config(text=f"Тарифів у каталозі: {st['total_plans']} | Активних клієнтів: {st['active_clients']} | Чинних абонементів: {st['active_subs']} | Прострочено: {st['overdue_subs']}")

    def _open_add_plan_dialog(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("Новий абонемент")
        dlg.geometry("380x360")
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.configure(padx=20, pady=15)

        tk.Label(dlg, text="Назва тарифу:").pack(anchor="w")
        e_title = ttk.Entry(dlg)
        e_title.pack(fill="x", pady=(0, 8))

        tk.Label(dlg, text="Напрямок тренувань:").pack(anchor="w")
        cb_sport = ttk.Combobox(dlg, values=list(SPORT_COLORS.keys()), state="readonly")
        cb_sport.current(0)
        cb_sport.pack(fill="x", pady=(0, 8))

        tk.Label(dlg, text="Тривалість (1–365 днів):").pack(anchor="w")
        e_days = ttk.Entry(dlg)
        e_days.insert(0, "30")
        e_days.pack(fill="x", pady=(0, 8))

        tk.Label(dlg, text="Вартість (грн):").pack(anchor="w")
        e_price = ttk.Entry(dlg)
        e_price.insert(0, "1200")
        e_price.pack(fill="x", pady=(0, 12))

        def save():
            try:
                new_id = max([m.membership_id for m in self.club._plans] or [100]) + 1
                plan = MembershipPlan(new_id, e_title.get(), cb_sport.get(), int(e_days.get()), float(e_price.get()))
                self.club.add_plan(plan)
                messagebox.showinfo("Успіх", f"Абонемент '{plan.title}' додано до БД!", parent=dlg)
                self.refresh_all()
                dlg.destroy()
            except ValueError as err:
                messagebox.showerror("Помилка валідації", str(err), parent=dlg)

        ttk.Button(dlg, text="Зберегти тариф", style="Accent.TButton", command=save).pack(fill="x")

    def _delete_selected_plan(self):
        sel = self.tree_plans.selection()
        if not sel:
            return messagebox.showwarning("Увага", "Оберіть тарифний план у таблиці!")
        m_id = int(self.tree_plans.item(sel[0])["values"][0])
        plan = next((x for x in self.club._plans if x.membership_id == m_id), None)
        if plan:
            ok, msg = self.club.remove_plan(plan)
            if ok:
                messagebox.showinfo("Видалено", msg)
                self.refresh_all()
            else:
                messagebox.showwarning("Операцію заблоковано", msg)

    def _client_buy_plan(self):
        sel = self.tree_plans.selection()
        if not sel:
            return messagebox.showwarning("Увага", "Оберіть абонемент зі списку!")
        m_id = int(self.tree_plans.item(sel[0])["values"][0])
        ok, msg = self.club.sell_subscription(m_id, self.active_client_id.get())
        if ok:
            messagebox.showinfo("Абонемент оформлено", msg)
            self.refresh_all()
        else:
            messagebox.showerror("Відмова", msg)

    def _build_clients_page(self):
        p = self.pages["clients"]
        top = tk.Frame(p, bg="#F8FAFC")
        top.pack(fill="x", pady=(0, 10))
        tk.Label(top, text="Реєстр клієнтів клубу", font=("Segoe UI", 16, "bold"), bg="#F8FAFC").pack(side="left")
        ttk.Button(top, text="+ Зареєструвати клієнта", style="Accent.TButton", command=self._open_add_client_dialog).pack(side="right")

        cols = ("id", "card", "name", "phone", "bdate", "status")
        self.tree_clients = ttk.Treeview(p, columns=cols, show="headings")
        for c, h, w in [("id", "ID", 50), ("card", "Картка", 90), ("name", "ПІБ Клієнта", 230), ("phone", "Телефон", 130), ("bdate", "Дата нар.", 100), ("status", "Статус", 110)]:
            self.tree_clients.heading(c, text=h)
            self.tree_clients.column(c, width=w, anchor="center" if c != "name" else "w")
        self.tree_clients.pack(fill="both", expand=True)

        ttk.Button(p, text="Заблокувати / Розблокувати картку", command=self._toggle_block_client).pack(anchor="e", pady=(8, 0))

    def _refresh_clients(self):
        self.tree_clients.delete(*self.tree_clients.get_children())
        for c in self.club._clients:
            st = "Заблоковано" if c.is_blocked else "Активний"
            self.tree_clients.insert("", "end", values=(c.client_id, c.card_no, c.full_name, c.phone, c.birth_date, st))

    def _open_add_client_dialog(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("Реєстрація клієнта")
        dlg.geometry("360x300")
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.configure(padx=20, pady=15)

        tk.Label(dlg, text="ПІБ клієнта:").pack(anchor="w")
        e_name = ttk.Entry(dlg)
        e_name.pack(fill="x", pady=(0, 8))

        tk.Label(dlg, text="Номер картки (СК-XXX):").pack(anchor="w")
        e_card = ttk.Entry(dlg)
        e_card.insert(0, f"СК-{len(self.club._clients) + 101}")
        e_card.pack(fill="x", pady=(0, 8))

        tk.Label(dlg, text="Телефон:").pack(anchor="w")
        e_phone = ttk.Entry(dlg)
        e_phone.insert(0, "+380")
        e_phone.pack(fill="x", pady=(0, 12))

        def save():
            try:
                if len(e_phone.get().strip()) < 10:
                    raise ValueError("Некоректний номер телефону!")
                new_id = max([c.client_id for c in self.club._clients] or [0]) + 1
                client = Client(new_id, e_name.get(), e_card.get(), e_phone.get())
                self.club.register_client(client)
                messagebox.showinfo("Успіх", f"Клієнта {client.full_name} зареєстровано!", parent=dlg)
                self.refresh_all()
                dlg.destroy()
            except (ValueError, sqlite3.IntegrityError) as err:
                messagebox.showerror("Помилка", f"Перевірте дані або унікальність картки: {err}", parent=dlg)

        ttk.Button(dlg, text="Зареєструвати", style="Accent.TButton", command=save).pack(fill="x")

    def _toggle_block_client(self):
        sel = self.tree_clients.selection()
        if not sel:
            return messagebox.showwarning("Увага", "Оберіть клієнта у таблиці!")
        c_id = int(self.tree_clients.item(sel[0])["values"][0])
        ok, msg = self.club.toggle_client_block(c_id)
        if ok:
            messagebox.showinfo("Статус змінено", msg)
            self.refresh_all()

    def _build_subscriptions_page(self):
        p = self.pages["subscriptions"]
        top = tk.Frame(p, bg="#F8FAFC")
        top.pack(fill="x", pady=(0, 10))
        tk.Label(top, text="Облік абонементів та відвідувань", font=("Segoe UI", 16, "bold"), bg="#F8FAFC").pack(side="left")

        self.btn_sell_sub = ttk.Button(top, text="+ Продати абонемент", style="Accent.TButton", command=self._open_sell_dialog)

        cols = ("sub_id", "plan", "client", "end_date", "visits", "overdue", "penalty")
        self.tree_subs = ttk.Treeview(p, columns=cols, show="headings")
        for c, h, w in [("sub_id", "ID", 45), ("plan", "Абонемент", 200), ("client", "Клієнт", 190), ("end_date", "Діє до", 100), ("visits", "Візитів", 70), ("overdue", "Простроч.", 85), ("penalty", "Пеня (грн)", 90)]:
            self.tree_subs.heading(c, text=h)
            self.tree_subs.column(c, width=w, anchor="center" if c not in ("plan", "client") else "w")
        self.tree_subs.pack(fill="both", expand=True)

        bar = tk.Frame(p, bg="#F8FAFC")
        bar.pack(fill="x", pady=(8, 0))
        ttk.Button(bar, text="Зафіксувати візит (+1)", command=self._action_checkin).pack(side="left")
        self.btn_close_sub = ttk.Button(bar, text="Закрити абонемент / Сплатити пеню", style="Accent.TButton", command=self._action_close_sub)
        self.btn_close_sub.pack(side="right")

    def _refresh_subscriptions(self):
        role = self.current_role.get()
        if role == "Адміністратор":
            self.btn_sell_sub.pack(side="right")
        else:
            self.btn_sell_sub.pack_forget()

        self.tree_subs.delete(*self.tree_subs.get_children())
        for s in self.club._subscriptions:
            if s.is_closed:
                continue
            if role == "Клієнт" and s.client.client_id != self.active_client_id.get():
                continue
            ov = s.get_overdue_days()
            pen = s.calculate_penalty()
            self.tree_subs.insert("", "end", values=(
                s.sub_id, s.plan.title, f"{s.client.full_name} ({s.client.card_no})",
                s.end_date.strftime("%d.%m.%Y"), s.visits_used, f"{ov} дн." if ov > 0 else "Вчасно", f"{pen} грн"
            ))

    def _open_sell_dialog(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("Оформлення абонемента")
        dlg.geometry("400x310")
        dlg.transient(self.root)
        dlg.grab_set()
        dlg.configure(padx=20, pady=15)

        tk.Label(dlg, text="Оберіть тарифний план:").pack(anchor="w")
        cb_p = ttk.Combobox(dlg, values=[f"{m.membership_id}: {m.title} ({m.price} грн)" for m in self.club._plans if m.is_active], state="readonly")
        cb_p.pack(fill="x", pady=(0, 8))

        tk.Label(dlg, text="Оберіть клієнта:").pack(anchor="w")
        cb_c = ttk.Combobox(dlg, values=[f"{c.client_id}: {c.full_name} ({c.card_no})" for c in self.club._clients if not c.is_blocked], state="readonly")
        cb_c.pack(fill="x", pady=(0, 8))

        tk.Label(dlg, text="Симуляція зсуву дати початку (днів тому):").pack(anchor="w")
        sp_days = ttk.Spinbox(dlg, from_=0, to=90, width=10)
        sp_days.set(0)
        sp_days.pack(anchor="w", pady=(0, 12))

        def submit():
            if not cb_p.get() or not cb_c.get():
                return messagebox.showwarning("Увага", "Оберіть тариф і клієнта!", parent=dlg)
            m_id = int(cb_p.get().split(":")[0])
            c_id = int(cb_c.get().split(":")[0])
            ok, msg = self.club.sell_subscription(m_id, c_id, simulate_days_ago=int(sp_days.get() or 0))
            if ok:
                messagebox.showinfo("Успіх", msg, parent=dlg)
                self.refresh_all()
                dlg.destroy()
            else:
                messagebox.showerror("Помилка", msg, parent=dlg)

        ttk.Button(dlg, text="Оформити та прийняти оплату", style="Accent.TButton", command=submit).pack(fill="x")

    def _action_checkin(self):
        sel = self.tree_subs.selection()
        if not sel:
            return messagebox.showwarning("Увага", "Оберіть активний абонемент!")
        sub_id = int(self.tree_subs.item(sel[0])["values"][0])
        ok, msg = self.club.check_in_visit(sub_id)
        if ok:
            messagebox.showinfo("Відвідування", msg)
            self.refresh_all()
        else:
            messagebox.showerror("Помилка", msg)

    def _action_close_sub(self):
        sel = self.tree_subs.selection()
        if not sel:
            return messagebox.showwarning("Увага", "Оберіть запис у таблиці!")
        sub_id = int(self.tree_subs.item(sel[0])["values"][0])
        ok, msg, _ = self.club.close_subscription(sub_id)
        if ok:
            messagebox.showinfo("Результат", msg)
            self.refresh_all()

    def _build_db_info_page(self):
        p = self.pages["db_info"]
        tk.Label(p, text="Інспектор реляційної БД SQLite (JOIN + PRAGMA table_info)", font=("Segoe UI", 15, "bold"), bg="#F8FAFC").pack(anchor="w", pady=(0, 8))
        self.txt_db_meta = tk.Text(p, height=18, font=("Consolas", 9))
        self.txt_db_meta.pack(fill="both", expand=True)

    def _refresh_db_info(self):
        self.txt_db_meta.delete("1.0", tk.END)
        for tbl in ["Memberships", "Clients", "Subscriptions"]:
            self.txt_db_meta.insert(tk.END, f"=== ТАБЛИЦЯ: {tbl} ===\n")
            for col in self.club.dm.conn.execute(f"PRAGMA table_info({tbl})").fetchall():
                self.txt_db_meta.insert(tk.END, f"  CID={col[0]} | {col[1]:<15} | {col[2]:<10} | NOT NULL={col[3]} | PK={col[5]}\n")
            self.txt_db_meta.insert(tk.END, "\n")

        self.txt_db_meta.insert(tk.END, "=== ЗВЕДЕНИЙ SQL JOIN-ЖУРНАЛ ===\n")
        for row in self.club.dm.get_subscriptions_lookup_rows():
            self.txt_db_meta.insert(tk.END, f"  {row}\n")


if __name__ == "__main__":
    dm = SportClubDataModule("sport_club.db")
    club = SportClub("SportPulse", dm)

    if dm.is_empty():
        club.add_plan(MembershipPlan(101, "Безліміт Тренажерний зал (30 дн.)", "Тренажерний зал", 30, 1100.0))
        club.add_plan(MembershipPlan(102, "Ранковий Фітнес (30 дн.)", "Фітнес", 30, 850.0))
        club.add_plan(MembershipPlan(103, "Басейн + Сауна (30 дн.)", "Плавання", 30, 1450.0))
        club.add_plan(MembershipPlan(104, "Бокс Групові тренування (30 дн.)", "Бокс", 30, 1200.0))
        club.add_plan(MembershipPlan(105, "Йога та стретчинг (14 дн.)", "Йога", 14, 600.0))
        club.add_plan(MembershipPlan(106, "Річна клубна картка All-Inclusive", "Кроссфіт", 365, 9800.0))

        club.register_client(Client(1, "Коваленко Андрій Олегович", "СК-101", "+380671112233", "14.03.1999"))
        club.register_client(Client(2, "Бондаренко Олена Сергіївна", "СК-102", "+380504445566", "21.08.2001"))
        club.register_client(Client(3, "Мельник Дмитро Іванович", "СК-103", "+380937778899", "05.12.1995", is_blocked=True))

        club.sell_subscription(101, 2, simulate_days_ago=35)
    else:
        club.sync_from_db()

    root = tk.Tk()
    app = SportClubApp(root, club)
    app.prompt_authentication()
    root.mainloop()