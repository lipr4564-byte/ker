"""Офлайн-проверки. Все записи идут во временный каталог."""
import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch, AsyncMock

import applications as app
import database as db
import data_loader as dl
import registration as reg
from messages import build_reg_message


def user(uid):
    return SimpleNamespace(id=uid, username=None, full_name="Игрок <&>")


class Rules(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for key in ("DB_FILE", "USERS_FILE", "CONQUERED_FILE", "REQUESTS_FILE"):
            ctx = patch.object(db, key, os.path.join(tmp.name, key))
            ctx.start()
            self.addCleanup(ctx.stop)
        for key, value in (("OWNER_ID", 99), ("MAX_RELOCATIONS", 2)):
            ctx = patch.object(app, key, value)
            ctx.start()
            self.addCleanup(ctx.stop)
        db.set_year(1936)
        self.mo = dl.get_mo(1936)[0]
        self.parent = dl.find_parent_country(self.mo, 1936)
        self.pmc = dl.get_pmcs(1936)[0]
        self.countries = dl.get_regular_countries(1936)
        self.assign(1, self.parent)

    def assign(self, uid, slot):
        db.register_slot(slot["key"], uid, "", "Тест", slot)

    def test_owner_only_and_replay(self):
        rid, req = app.submit(user(2), self.mo)
        self.assertEqual(db.get_request(rid), req)
        self.assertIsNone(db.get_user_registration(2))
        for uid in (2, 99, 3):
            self.assertRaises(app.Refused, app.resolve, rid, uid, "approve")
        app.resolve(rid, 1, "approve")
        self.assertEqual(db.get_user_registration(2)["slot_key"], self.mo["key"])
        self.assertRaises(app.Refused, app.resolve, rid, 1, "approve")

    def test_vice_deny(self):
        vice = next(s for s in dl.get_vice(1936) if dl.find_parent_country(s, 1936) == self.parent)
        rid, _ = app.submit(user(2), vice)
        self.assertRaises(app.Refused, app.submit, user(2), self.mo)
        app.resolve(rid, 1, "deny")
        self.assertIsNone(db.get_user_registration(2))
        self.assertRaises(app.Refused, app.resolve, rid, 1, "approve")

    def test_new_ruler(self):
        rid, _ = app.submit(user(2), self.mo)
        db.unregister_user(1)
        self.assign(3, self.parent)
        for uid in (1, 3):
            self.assertRaises(app.Refused, app.resolve, rid, uid, "approve")

    def test_closed_and_wipe(self):
        rid, _ = app.submit(user(2), self.mo)
        db.set_registration_open(False)
        self.assertRaises(app.Refused, app.resolve, rid, 1, "approve")
        db.wipe_all_registrations()
        self.assertFalse(db.get_pending_requests())

    def test_ban(self):
        rid, _ = app.submit(user(2), self.mo)
        db.ban_user(2)
        self.assertRaises(app.Refused, app.resolve, rid, 1, "approve")

    def test_expired(self):
        rid, req = app.submit(user(2), self.mo)
        db.create_request(rid, dict(req, created_at="2000-01-01T00:00:00Z"))
        self.assertFalse(app.active())

    def test_move_after_unregister(self):
        for slot in self.countries[:3]:
            app.submit(user(2), slot)
            db.unregister_user(2)
        self.assertEqual(db.get_user_relocations(2), 2)
        rid, _ = app.submit(user(2), self.mo)
        next_id, req = app.resolve(rid, 1, "approve")
        self.assertIsNone(db.get_user_registration(2))
        self.assertEqual(req["approver_id"], 99)
        app.resolve(next_id, 99, "approve")
        self.assertEqual(db.get_user_relocations(2), 3)

    def test_race_preserves_old_slot(self):
        self.assign(2, self.countries[0])
        rid, _ = app.submit(user(2), self.mo)
        self.assign(3, self.mo)
        self.assertRaises(app.Refused, app.resolve, rid, 1, "approve")
        self.assertEqual(db.get_user_registration(2)["slot_key"], self.countries[0]["key"])

    def test_contract(self):
        self.assertIsNone(app.submit(user(3), self.pmc)[0])
        rid, _ = app.submit(user(1), self.pmc, True)
        self.assertRaises(app.Refused, app.resolve, rid, 1, "approve")
        app.resolve(rid, 3, "approve")
        self.assertIn("→", build_reg_message())
        db.unregister_user(1)
        self.assertNotIn("contract", db.get_user_registration(3))

    def test_superpower_and_cancel(self):
        rid, req = app.submit(user(4), dl.get_superpowers(1936)[1])
        self.assertEqual(req["approver_id"], 99)
        app.resolve(rid, 4, "cancel")
        self.assertFalse(app.active())

    def test_cooldown(self):
        rid, _ = app.submit(user(2), self.mo)
        app.resolve(rid, 1, "deny")
        self.assertRaises(app.Refused, app.submit, user(2), self.mo)

    def test_unoccupied_country(self):
        db.unregister_user(1)
        self.assertRaises(app.Refused, app.submit, user(2), self.mo)

    def test_corrupt_storage(self):
        with open(db.DB_FILE, "w") as f:
            f.write("{")
        self.assertRaises(ValueError, db.get_db)
        with open(db.DB_FILE) as f:
            self.assertEqual(f.read(), "{")

    def test_year(self):
        rid, _ = app.submit(user(2), self.mo)
        db.set_year(1991)
        self.assertRaises(app.Refused, app.resolve, rid, 1, "approve")

    def test_conquest(self):
        rid, _ = app.submit(user(2), self.mo)
        db.conquer_slot(self.parent["key"], "test", "")
        self.assertRaises(app.Refused, app.resolve, rid, 1, "approve")


class Telegram(unittest.IsolatedAsyncioTestCase):
    setUp = Rules.setUp
    assign = Rules.assign

    async def test_delivery_failure(self):
        rid, req = app.submit(user(2), self.mo)
        with patch.object(reg, "notify", AsyncMock(return_value=False)):
            await reg.deliver(None, rid, req)
        self.assertFalse(app.active())

    async def test_menu_reads(self):
        with patch.object(db, "_load", wraps=db._load) as load:
            await reg.type_mo(AsyncMock(), AsyncMock())
            self.assertLessEqual(load.call_count, 3)

    async def test_batch_reads(self):
        rid, req = app.submit(user(2), self.mo)
        db._save_requests({str(i): dict(req, user_id=i) for i in range(2, 52)})
        with patch.object(db, "_load", wraps=db._load) as load:
            self.assertEqual(len(app.active()), 50)
            self.assertLessEqual(load.call_count, 3)
        db.ban_user(3)
        self.assertNotIn("3", app.active(viewer=1))
        self.assertIn(3, db.get_banned_users())

    async def test_board_burst(self):
        entered = asyncio.Event()
        release = asyncio.Event()

        async def hold(bot, year):
            entered.set()
            await release.wait()

        with patch.object(reg, "_board_lock", asyncio.Lock()), patch.object(reg, "_publish", side_effect=hold) as publish:
            first = asyncio.create_task(reg.update_reg_message(None, 1936))
            await entered.wait()
            pending = [asyncio.create_task(reg.update_reg_message(None, 1936)) for _ in range(10)]
            await asyncio.sleep(0)
            release.set()
            await asyncio.gather(first, *pending)
            self.assertEqual(publish.await_count, 2)

    async def test_dispatch(self):
        from aiogram import Bot, Dispatcher
        from aiogram.types import Update
        from aiogram.methods import SendMessage, EditMessageText
        from aiogram.client.default import DefaultBotProperties
        from datetime import datetime
        dp = Dispatcher()
        dp.include_router(reg.router)
        bot = Bot("100:fake", default=DefaultBotProperties(parse_mode="HTML"))
        calls = []
        async def fake(self, method, **kwargs):
            calls.append(method)
            return True

        async def click(uid, value):
            calls.clear()
            event = dict(id="1", chat_instance="1", data=value,
                         message=dict(message_id=1, date=datetime.now(), chat=dict(id=uid,type="private"),text="x"))
            event["from"] = dict(id=uid, first_name="Тест", is_bot=False)
            await dp.feed_update(bot, Update.model_validate(dict(update_id=1, callback_query=event)))
            self.assertTrue(calls, value)

        def button(cls, prefix):
            for method in calls:
                if isinstance(method, cls) and method.reply_markup:
                    for row in method.reply_markup.inline_keyboard:
                        for b in row:
                            self.assertLessEqual(len(b.callback_data.encode()), 64)
                            if b.callback_data.startswith(prefix):
                                return b.callback_data
            self.fail(str([type(x).__name__ for x in calls]) + prefix)

        with patch.object(Bot, "__call__", fake), patch.object(reg, "check_member", AsyncMock(return_value=True)), \
                patch.object(reg, "announce", AsyncMock()), patch.object(reg, "update_reg_message", AsyncMock()):
            await click(2, "reg_start")
            await click(2, "type_mo_vice")
            await click(2, "type_mo")
            await click(2, button(EditMessageText, "select_"))
            await click(2, button(EditMessageText, "confirm_register_"))
            approve = button(SendMessage, "approve_")
            await click(1, "inbox")
            await click(1, button(EditMessageText, "card_"))
            await click(1, approve)
            self.assertEqual(db.get_user_registration(2)["slot_type"], "mo")
            self.assign(3, self.pmc)
            await click(1, "team")
            await click(1, button(EditMessageText, "invite_"))
            await click(3, button(SendMessage, "approve_"))
            self.assertIn("contract", db.get_user_registration(3))
            await click(3, "team")
            await click(3, button(EditMessageText, "release_"))
            self.assertNotIn("contract", db.get_user_registration(3))
        await bot.session.close()


if __name__ == "__main__":
    unittest.main()

