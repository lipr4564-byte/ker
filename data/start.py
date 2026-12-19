"""
Обработчики старта и главного меню
"""

import asyncio
from html import escape

from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from config import OWNER_ID, PROJECT_CHANNEL
from database import (
    get_user_registration,
    is_user_banned,
    register_user_start,
)
from keyboards import main_menu_kb, cancel_to_main_kb
from logger import log_start
from membership import check_member
from messages import build_world_message
from premium_emoji import pe

router = Router()


def _esc(text: object) -> str:
    return escape(str(text))


@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext):
    user = message.from_user
    if not user:
        return

    username = user.username or ""
    full_name = user.full_name or str(user.id)

    register_user_start(user.id, username, full_name)

    if user.id != OWNER_ID and is_user_banned(user.id):
        await message.answer(
            f"{pe('⛔')} Вы заблокированы и не можете пользоваться ботом.",
            parse_mode="HTML",
        )
        return

    is_member, _ = await asyncio.gather(
        check_member(message.bot, user.id),
        log_start(message.bot, user.id, username, full_name),
    )
    if not is_member:
        await message.answer(
            f"{pe('⛔')} Сначала вступите в группу {_esc(PROJECT_CHANNEL)}!",
            parse_mode="HTML",
        )
        return

    await state.clear()

    current_reg = get_user_registration(user.id)

    await message.answer(
        f"{pe('🌍')} Привет, <b>{_esc(full_name)}</b>!\n\n"
        f"Добро пожаловать в бот регистрации <b>Rise of Europe</b>.\n"
        f"Выбери действие в меню ниже:",
        parse_mode="HTML",
        reply_markup=main_menu_kb(has_registration=bool(current_reg)),
    )


@router.callback_query(F.data == "back_main")
async def back_main(callback: CallbackQuery, state: FSMContext):
    user = callback.from_user
    if user.id != OWNER_ID and is_user_banned(user.id):
        await callback.answer(
            "⛔ Вы заблокированы.",
            show_alert=True,
        )
        return

    full_name = user.full_name or str(user.id)
    await state.clear()
    current_reg = get_user_registration(user.id)

    await callback.message.edit_text(
        f"{pe('🌍')} Привет, <b>{_esc(full_name)}</b>!\n\n"
        f"Добро пожаловать в бот регистрации <b>Rise of Europe</b>.\n"
        f"Выбери действие в меню ниже:",
        parse_mode="HTML",
        reply_markup=main_menu_kb(has_registration=bool(current_reg)),
    )
    await callback.answer()


@router.message(Command("cancel"))
@router.message(F.text.casefold() == "отмена")
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    user = message.from_user
    has_reg = bool(user and get_user_registration(user.id))
    await message.answer(
        f"{pe('✅')} Действие отменено. Возвращаемся в главное меню.",
        parse_mode="HTML",
        reply_markup=main_menu_kb(has_registration=has_reg),
    )


@router.message(Command("world"))
async def cmd_world(message: Message):
    await message.answer(
        build_world_message(),
        parse_mode="HTML",
        reply_markup=cancel_to_main_kb(),
    )


@router.callback_query(F.data == "world_menu")
async def world_menu(callback: CallbackQuery):
    await callback.message.edit_text(
        build_world_message(),
        parse_mode="HTML",
        reply_markup=cancel_to_main_kb(),
    )
    await callback.answer()
