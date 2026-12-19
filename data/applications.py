"""Правила записи. Между повторной проверкой и записью нет сетевых вызовов."""
from math import ceil
from time import time
from uuid import uuid4

import database as db
from config import MAX_RELOCATIONS, OWNER_ID, REQUEST_COOLDOWN_SECONDS
from data_loader import get_data_year, get_slots_for_year, find_parent_country


class Refused(ValueError):
    pass


def season():
    data = db.get_db()
    return [data["year"], data.get("epoch", 0)]


def catalog():
    return {s["key"]: s for s in get_slots_for_year(get_data_year(db.get_current_year()))}


def stamp(reg):
    return [reg["user_id"], reg.get("registered_at")] if reg else None


class Snapshot:
    """Только для одной синхронной проверки. Не хранится между событиями."""
    def __init__(self):
        self.data = db.get_db()
        self.season = [self.data["year"], self.data.get("epoch", 0)]
        self.conquered = db.get_conquered_slots()
        self.slots = {s["key"]: s for s in get_slots_for_year(get_data_year(self.data["year"]))}
        self.players = {}
        for key, reg in self.data["registrations"].items():
            self.players.setdefault(reg["user_id"], dict(reg, slot_key=key))
        self.users = None
        self.parents = {}

    def relocations(self, uid):
        if self.users is None:
            self.users = db.get_users_db()
        return self.users.get(str(uid), {}).get("relocations", 0)

    def parent(self, slot):
        key = slot["key"]
        if key not in self.parents:
            self.parents[key] = find_parent_country(slot, slot["year"])
        return self.parents[key]


def route(uid, slot, invite=False, *, snapshot=None):
    snapshot = snapshot or Snapshot()
    data = snapshot.data
    regs = data["registrations"]
    if db.is_user_banned(uid, data=data) or slot["key"] in snapshot.conquered:
        raise Refused("Позиция недоступна.")
    slots = snapshot.slots
    key, kind = slot["key"], slot["type"]
    if slots.get(key) != slot and not (kind == "other" and key.startswith("other_custom_")):
        raise Refused("Список позиций изменился.")
    current = snapshot.players.get(uid)
    previous = current["slot_key"] if current else data.get("last_slot", {}).get(str(uid))
    move = bool(previous and previous != key)
    parent = None
    reviewers = []
    if invite:
        if not current or current["slot_key"] not in slots or current["slot_type"] not in ("country", "superpower"):
            raise Refused("Приглашать ЧВК может только глава страны.")
        parent = current["slot_key"]
        target = regs.get(key)
        if kind != "pmc" or not target or target.get("contract") or target["user_id"] == uid:
            raise Refused("Эта ЧВК недоступна.")
        if any(r.get("contract") == parent for r in regs.values()):
            raise Refused("У страны уже есть контракт.")
        reviewers.append(target["user_id"])
    else:
        if key in regs:
            raise Refused("Позиция уже занята.")
        if kind in ("mo", "vice"):
            country = snapshot.parent(slot)
            if not country or country["key"] not in regs:
                raise Refused("Сначала нужен глава этой страны.")
            parent = country["key"]
            ruler = regs[parent]["user_id"]
            if ruler == uid:
                raise Refused("Нельзя одобрить себе должность.")
            reviewers.append(ruler)
        if kind in ("superpower", "other") or (move and snapshot.relocations(uid) >= MAX_RELOCATIONS):
            if OWNER_ID not in reviewers:
                reviewers.append(OWNER_ID)
    if parent and parent in snapshot.conquered:
        raise Refused("Страна завоёвана.")
    if any(db.is_user_banned(actor, data=data) for actor in reviewers):
        raise Refused("Получатель недоступен.")
    return dict(season=snapshot.season, previous=previous, source=stamp(current), move=move,
                parent=parent, ruler=stamp(regs.get(parent)), target=stamp(regs.get(key)),
                reviewers=reviewers)


def active(*, rid=None, sender=None, viewer=None, snapshot=None):
    """Проверяем только нужные заявки. Срок действия проверяем у всех."""
    def relevant(key, req):
        return ((rid is None or rid == key)
                and (sender is None or req.get("user_id") == sender)
                and (viewer is None or viewer in (req.get("user_id"), req.get("approver_id"))))

    def valid(key, req):
        nonlocal snapshot
        if not relevant(key, req):
            return True
        if snapshot is None:
            snapshot = Snapshot()
        try:
            return route(req["user_id"], req["slot"], req["invite"], snapshot=snapshot) == req["plan"]
        except (Refused, KeyError):
            return False

    kept, _ = db.prune_requests(valid=valid)
    return {key: req for key, req in kept.items() if relevant(key, req)}


def require_open():
    if not db.is_registration_open() or db.get_bot_status() != "on":
        raise Refused("Регистрация закрыта.")


def submit(user, slot, invite=False):
    require_open()
    uid = user.id
    snapshot = Snapshot()
    if active(sender=uid, snapshot=snapshot):
        raise Refused("У тебя уже есть заявка. Её можно отозвать в «Мои заявки».")
    plan = route(uid, slot, invite, snapshot=snapshot)
    req = dict(user_id=uid, username=user.username or "", full_name=user.full_name,
               slot=slot, slot_name=slot["name"], invite=invite, plan=plan, step=0)
    if not plan["reviewers"]:
        commit(req)
        return None, req
    wait_until = snapshot.data.get("request_after", {}).get(str(uid), 0)
    remaining = int(ceil(wait_until - time()))
    if remaining > 0:
        raise Refused(f"Слишком частые заявки. Попробуй снова через {remaining} сек.")
    req["approver_id"] = plan["reviewers"][0]
    rid = uuid4().hex[:20]
    return rid, db.create_request(rid, req)


def commit(req):
    uid, slot, plan = req["user_id"], req["slot"], req["plan"]
    if req["invite"]:
        data = db.get_db()
        data["registrations"][slot["key"]].update(contract=plan["parent"], contract_id=uuid4().hex)
        db.save_db(data)
    else:
        db.register_slot(slot["key"], uid, req["username"], req["full_name"], slot,
                         count_move=plan["move"])


def resolve(rid, actor, action):
    req = active(rid=rid).get(rid)
    if not req:
        raise Refused("Заявка закрыта или устарела.")
    if actor != req["user_id" if action == "cancel" else "approver_id"]:
        raise Refused("Эта кнопка не для тебя.")
    if action == "approve":
        require_open()
        step = req["step"] + 1
        reviewers = req["plan"]["reviewers"]
        if step < len(reviewers):
            req.update(step=step, approver_id=reviewers[step])
            db.pop_request(rid)
            new_id = uuid4().hex[:20]
            return new_id, db.create_request(new_id, req)
        commit(req)
    else:
        data = db.get_db()
        data.setdefault("request_after", {})[str(req["user_id"])] = time() + REQUEST_COOLDOWN_SECONDS
        db.save_db(data)
    db.pop_request(rid)
    return None, req


def end_contract(uid, key, expected):
    data = db.get_db()
    regs = data["registrations"]
    pmc = regs.get(key, {})
    country = regs.get(pmc.get("contract"))
    if not country or [stamp(pmc), stamp(country), pmc["contract"], pmc.get("contract_id")] != expected:
        raise Refused("Контракт уже изменился.")
    if uid not in (country["user_id"], pmc["user_id"]):
        raise Refused("Это не твой контракт.")
    del pmc["contract"]
    pmc.pop("contract_id", None)
    db.save_db(data)
    return country["user_id"] if uid == pmc["user_id"] else pmc["user_id"]

