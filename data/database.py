"""
Менеджер базы данных (JSON-файлы)
"""

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, List
from config import (
    DB_FILE,
    USERS_FILE,
    DEFAULT_YEAR,
    CONQUERED_FILE,
    WIPE_FILE,
    REQUESTS_FILE,
    REQUEST_TTL_HOURS,
    STAFF,
)


def _load(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8-sig") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Ожидался JSON-объект в {path}")
    return data


def _save(path: str, data: dict):
    dir_name = os.path.dirname(path)
    if dir_name:
        os.makedirs(dir_name, exist_ok=True)

    tmp_path = f"{path}.tmp"
    try:
        # Сначала записываем данные во временный файл
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())  # Принудительно сбрасываем кэш на физический диск

        # Атомарная замена: файл заменяется мгновенно, данные не повредятся при сбое
        os.replace(tmp_path, path)
    except Exception as e:
        print(f"[ERROR] Ошибка сохранения {path}: {e}")
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
        raise


# ===================== БАЗА РЕГИСТРАЦИЙ =====================

def get_db() -> dict:
    db = _load(DB_FILE)
    if "year" not in db:
        db["year"] = DEFAULT_YEAR
    if "registrations" not in db:
        db["registrations"] = {}
    if "reg_message_id" not in db:
        db["reg_message_id"] = None
    if "reg_open" not in db:
        db["reg_open"] = True
    if "bot_status" not in db:
        db["bot_status"] = "on"  # on - работает, off - техобслуживание
    if "banned_users" not in db or not isinstance(db["banned_users"], list):
        db["banned_users"] = []
    if isinstance(db.get("banned"), list):
        db["banned_users"].extend(db.pop("banned"))
    return db


def save_db(db: dict):
    _save(DB_FILE, db)


def get_current_year() -> int:
    return get_db().get("year", DEFAULT_YEAR)


def set_year(year: int):
    db = get_db()
    if db["year"] != year:
        db["epoch"] = db.get("epoch", 0) + 1
        clear_requests()
    db["year"] = year
    save_db(db)


def get_reg_message_id() -> Optional[int]:
    return get_db().get("reg_message_id")


def set_reg_message_id(msg_id: Optional[int]):
    db = get_db()
    db["reg_message_id"] = msg_id
    save_db(db)


def is_registration_open() -> bool:
    return bool(get_db().get("reg_open", True))


def set_registration_open(state: bool):
    db = get_db()
    db["reg_open"] = bool(state)
    save_db(db)


def get_registrations() -> dict:
    return get_db().get("registrations", {})


def get_user_registration(user_id: int) -> Optional[Dict]:
    regs = get_registrations()
    for slot_key, reg in regs.items():
        if reg.get("user_id") == user_id:
            return {"slot_key": slot_key, **reg}
    return None


def register_slot(
    slot_key: str,
    user_id: int,
    username: str,
    full_name: str,
    slot_info: dict,
    *, count_move=False,
):
    db = get_db()

    if not username or not full_name:
        users_db = _load(USERS_FILE)
        user_data = users_db.get(str(user_id), {})
        if not username:
            username = user_data.get("username", "")
        if not full_name:
            full_name = user_data.get("full_name", str(user_id))

    if slot_key in db["registrations"] or is_slot_conquered(slot_key):
        raise ValueError("Позиция уже недоступна.")
    for key, reg in list(db["registrations"].items()):
        if reg["user_id"] == user_id:
            _release(db, key)
    db.setdefault("last_slot", {})[str(user_id)] = slot_key
    db["registrations"][slot_key] = {
        "user_id": user_id,
        "username": username,
        "full_name": full_name,
        "slot_name": slot_info.get("name", "?"),
        "slot_type": slot_info.get("type", "other"),
        "slot_flag": slot_info.get("flag", "🏳️"),
        "slot_year": slot_info.get("year"),
        "registered_at": datetime.now().isoformat(),
    }
    save_db(db)
    _update_user_in_db(user_id, username, full_name)
    if count_move:
        increment_relocations(user_id)


def _update_user_in_db(user_id: int, username: str, full_name: str):
    if not username and not full_name:
        return
    users_db = _load(USERS_FILE)
    uid = str(user_id)
    now = datetime.now().isoformat()
    if uid in users_db:
        if username:
            users_db[uid]["username"] = username
        if full_name:
            users_db[uid]["full_name"] = full_name
        users_db[uid]["last_seen"] = now
    else:
        users_db[uid] = {
            "user_id": user_id,
            "username": username,
            "full_name": full_name or str(user_id),
            "first_seen": now,
            "last_seen": now,
            "relocations": 0,
        }
    _save(USERS_FILE, users_db)


def _release(db, key):
    regs = db["registrations"]
    removed = regs.pop(key, None)
    if removed:
        db.setdefault("last_slot", {})[str(removed["user_id"])] = key
        for other in regs.values():
            if other.get("contract") == key:
                other.pop("contract")
                other.pop("contract_id", None)
    return removed


def unregister_slot(slot_key: str) -> Optional[dict]:
    db = get_db()
    removed = _release(db, slot_key)
    save_db(db)
    return removed


def unregister_user(user_id: int) -> Optional[dict]:
    regs = get_registrations()
    for slot_key, reg in regs.items():
        if reg.get("user_id") == user_id:
            return unregister_slot(slot_key)
    return None


def wipe_all_registrations() -> int:
    db = get_db()
    count = len(db["registrations"])
    db["registrations"] = {}
    db["last_slot"] = {}
    db["request_after"] = {}
    db["epoch"] = db.get("epoch", 0) + 1
    save_db(db)
    clear_requests()

    users_db = _load(USERS_FILE)
    for uid in users_db:
        users_db[uid]["relocations"] = 0
    _save(USERS_FILE, users_db)

    return count


def find_slot_by_name(name: str) -> Optional[tuple]:
    regs = get_registrations()
    name_lower = name.strip().lower()
    for slot_key, reg in regs.items():
        if reg.get("slot_name", "").lower() == name_lower:
            return (slot_key, reg)
    return None


def is_slot_occupied(slot_key: str) -> bool:
    return slot_key in get_registrations()


# ===================== СТАТУС БОТА =====================

def get_bot_status() -> str:
    """Вернуть статус бота: 'on' или 'off'."""
    return get_db().get("bot_status", "on")


def set_bot_status(status: str):
    """Установить статус бота: 'on' или 'off'."""
    db = get_db()
    db["bot_status"] = status
    save_db(db)


# ===================== БАНЫ =====================

def is_user_banned(user_id: int, *, data=None) -> bool:
    """Проверить, заблокирован ли пользователь."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    banned = (get_db() if data is None else data).get("banned_users", [])
    return any(int(x) == uid for x in banned if str(x).lstrip("-").isdigit())


def ban_user(user_id: int):
    """Заблокировать пользователя."""
    uid = int(user_id)
    db = get_db()
    banned = {int(x) for x in db.get("banned_users", []) if str(x).lstrip("-").isdigit()}
    banned.add(uid)
    db["banned_users"] = sorted(banned)
    save_db(db)


def unban_user(user_id: int):
    """Разблокировать пользователя."""
    uid = int(user_id)
    db = get_db()
    banned = {int(x) for x in db.get("banned_users", []) if str(x).lstrip("-").isdigit()}
    if uid in banned:
        banned.remove(uid)
        db["banned_users"] = sorted(banned)
        save_db(db)


def get_banned_users() -> List[int]:
    """Вернуть список ID заблокированных пользователей."""
    banned = get_db().get("banned_users", [])
    return sorted({int(x) for x in banned if str(x).lstrip("-").isdigit()})


# ===================== ЗАВОЁВАННЫЕ СЛОТЫ =====================

def _load_conquered() -> dict:
    return _load(CONQUERED_FILE)


def _save_conquered(data: dict):
    _save(CONQUERED_FILE, data)


def conquer_slot(slot_key: str, slot_name: str, slot_flag: str, reason: str = ""):
    data = _load_conquered()
    data[slot_key] = {
        "slot_name": slot_name,
        "slot_flag": slot_flag,
        "reason": reason,
        "conquered_at": datetime.now().isoformat(),
    }
    _save_conquered(data)


def unconquer_slot(slot_key: str) -> bool:
    data = _load_conquered()
    if slot_key in data:
        del data[slot_key]
        _save_conquered(data)
        return True
    return False


def clear_conquered_slots() -> int:
    """Очистить все завоёванные слоты и вернуть их количество."""
    data = _load_conquered()
    count = len(data)
    _save_conquered({})
    return count


def is_slot_conquered(slot_key: str) -> bool:
    return slot_key in _load_conquered()


def get_conquered_slots() -> dict:
    return _load_conquered()


def get_staff() -> dict:
    """Получить актуальный список основных лиц (с учётом правок из /admin)."""
    db = get_db()
    saved = db.get("staff")
    result = dict(STAFF)
    if isinstance(saved, dict):
        for role, val in saved.items():
            if role in result and str(val).strip():
                result[role] = str(val).strip()
    return result


def set_staff_member(role: str, value: str):
    """Сохранить обновлённое значение для роли в основных лицах проекта."""
    db = get_db()
    staff = dict(db.get("staff") or {})
    staff[role] = value.strip()
    db["staff"] = staff
    save_db(db)


def find_conquered_by_name(name: str) -> Optional[tuple]:
    data = _load_conquered()
    name_lower = name.strip().lower()
    # Сначала точное совпадение
    for slot_key, info in data.items():
        if info.get("slot_name", "").lower() == name_lower:
            return (slot_key, info)
    # Затем частичное
    for slot_key, info in data.items():
        if name_lower in info.get("slot_name", "").lower():
            return (slot_key, info)
    return None


# ===================== ВАЙП ПЛАНИРОВЩИК =====================

def get_wipe_data() -> dict:
    return _load(WIPE_FILE)


def save_wipe_data(data: dict):
    _save(WIPE_FILE, data)


def set_planned_wipe(dt_str: str, year: int):
    data = {
        "planned_at": dt_str,
        "year": year,
        "notified": False,
        "executed": False,
    }
    save_wipe_data(data)


def get_planned_wipe() -> Optional[dict]:
    data = get_wipe_data()
    if not data or data.get("executed"):
        return None
    return data


def mark_wipe_executed():
    data = get_wipe_data()
    if data:
        data["executed"] = True
        save_wipe_data(data)


def mark_wipe_notified():
    data = get_wipe_data()
    if data:
        data["notified"] = True
        save_wipe_data(data)


def cancel_wipe():
    save_wipe_data({})


# ===================== БАЗА ПОЛЬЗОВАТЕЛЕЙ =====================

def get_users_db() -> dict:
    return _load(USERS_FILE)


def save_users_db(db: dict):
    _save(USERS_FILE, db)


def register_user_start(user_id: int, username: str, full_name: str):
    db = get_users_db()
    uid = str(user_id)
    now = datetime.now().isoformat()

    if uid not in db:
        db[uid] = {
            "user_id": user_id,
            "username": username,
            "full_name": full_name,
            "first_seen": now,
            "last_seen": now,
            "relocations": 0,
        }
    else:
        db[uid]["username"] = username
        db[uid]["full_name"] = full_name
        db[uid]["last_seen"] = now

    _save(USERS_FILE, db)
    _sync_registration_username(user_id, username, full_name)


def _sync_registration_username(user_id: int, username: str, full_name: str):
    db = get_db()
    changed = False
    for slot_key, reg in db["registrations"].items():
        if reg.get("user_id") == user_id:
            if username and reg.get("username") != username:
                reg["username"] = username
                changed = True
            if full_name and reg.get("full_name") != full_name:
                reg["full_name"] = full_name
                changed = True
            break
    if changed:
        save_db(db)


def get_user_data(user_id: int) -> Optional[dict]:
    return get_users_db().get(str(user_id))


def get_user_relocations(user_id: int) -> int:
    data = get_user_data(user_id)
    return data.get("relocations", 0) if data else 0


def set_user_relocations(user_id: int, count: int):
    """Установить счётчик пересадок пользователя."""
    db = get_users_db()
    uid = str(user_id)
    safe_count = max(0, int(count))
    now = datetime.now().isoformat()
    if uid not in db:
        db[uid] = {
            "user_id": user_id,
            "username": "",
            "full_name": str(user_id),
            "first_seen": now,
            "last_seen": now,
            "relocations": safe_count,
        }
    else:
        db[uid]["relocations"] = safe_count
        db[uid]["last_seen"] = now
    _save(USERS_FILE, db)


def increment_relocations(user_id: int):
    db = get_users_db()
    uid = str(user_id)
    now = datetime.now().isoformat()
    if uid not in db:
        db[uid] = {
            "user_id": user_id,
            "username": "",
            "full_name": str(user_id),
            "first_seen": now,
            "last_seen": now,
            "relocations": 1,
        }
    else:
        db[uid]["relocations"] = db[uid].get("relocations", 0) + 1
    _save(USERS_FILE, db)


def get_all_users() -> List[dict]:
    return list(get_users_db().values())


def get_user_by_username(username: str) -> Optional[dict]:
    db = get_users_db()
    uname = username.lstrip("@").lower()
    for uid, data in db.items():
        if data.get("username", "").lower() == uname:
            return data
    return None


# ===================== ПЕРСИСТЕНТНЫЕ ЗАЯВКИ =====================

def _load_requests() -> dict:
    return _load(REQUESTS_FILE)


def _save_requests(data: dict):
    _save(REQUESTS_FILE, data)


def create_request(request_id: str, data: dict) -> dict:
    """Создать/обновить заявку в REQUESTS_FILE."""
    requests = _load_requests()
    record = dict(data)
    if not record.get("created_at"):
        record["created_at"] = datetime.now(timezone.utc).isoformat()
    requests[str(request_id)] = record
    _save_requests(requests)
    return dict(record)


def get_request(request_id: str) -> Optional[dict]:
    """Получить заявку по ID без удаления."""
    req = _load_requests().get(str(request_id))
    return dict(req) if isinstance(req, dict) else None


def pop_request(request_id: str) -> Optional[dict]:
    """Извлечь и удалить заявку по ID."""
    requests = _load_requests()
    req = requests.pop(str(request_id), None)
    if req is not None:
        _save_requests(requests)
    return dict(req) if isinstance(req, dict) else None


def get_pending_requests(approver_id: Optional[int] = None) -> dict:
    """Получить все ожидающие заявки (или отфильтрованные по approver_id)."""
    requests = _load_requests()
    if approver_id is None:
        return dict(requests)
    return {
        req_id: req
        for req_id, req in requests.items()
        if isinstance(req, dict) and req.get("approver_id") == approver_id
    }


def clear_requests() -> int:
    """Удалить все заявки и вернуть их количество."""
    requests = _load_requests()
    count = len(requests)
    _save_requests({})
    return count


def cleanup_expired_requests(ttl_hours: int = REQUEST_TTL_HOURS) -> int:
    return prune_requests(ttl_hours)[1]


def prune_requests(ttl_hours: int = REQUEST_TTL_HOURS, *, valid=None):
    """Фильтруем очередь за одно чтение и максимум одну запись."""
    requests = _load_requests()
    if not requests:
        return {}, 0

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=ttl_hours)
    kept = {}
    removed = 0

    for req_id, req in requests.items():
        if not isinstance(req, dict):
            removed += 1
            continue
        created_raw = req.get("created_at")
        if not created_raw:
            removed += 1
            continue
        try:
            created_at = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            removed += 1
            continue
        if created_at <= cutoff or (valid is not None and not valid(req_id, req)):
            removed += 1
        else:
            kept[req_id] = req

    if removed:
        _save_requests(kept)
    return kept, removed
