"""Motorload mini-game bot example.

This example shows how to build a simple text-based Telegram game using
:mod:`aiogram`. Players are challenged to load a motorcycle with cargo without
exceeding its capacity. Random cargo pieces are generated for each round, and
the user interacts with inline buttons to pick items, stop loading, or restart
the game.

To run this bot you must provide the ``BOT_TOKEN`` environment variable::

    export BOT_TOKEN=your_token_here
    python examples/motorload_game.py

The game rules are explained when a user runs the ``/start`` command.
"""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass
from typing import Dict, List

import os

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Message
from aiogram.utils.callback_data import CallbackData
from aiogram.utils.keyboard import InlineKeyboardBuilder


@dataclass
class CargoPiece:
    """Cargo item that can be loaded onto the motorcycle."""

    name: str
    weight: int


class GameState(StatesGroup):
    """Finite states for the Motorload game."""

    playing = State()


class MotorloadAction(CallbackData, prefix="motorload"):
    """Structured callback data for the game."""

    action: str
    index: int | None = None


MAX_CAPACITY = 100
TARGET_RANGE = (60, 90)
ITEM_WEIGHTS = [5, 8, 10, 12, 15, 18, 20, 25]
ITEM_NAMES = [
    "Toolbox",
    "Spare Tire",
    "Fuel Canister",
    "Camping Gear",
    "First Aid Kit",
    "Helmet Crate",
    "Cargo Net",
    "Supply Pack",
]


def build_keyboard(items: List[CargoPiece]) -> InlineKeyboardBuilder:
    builder = InlineKeyboardBuilder()
    for idx, piece in enumerate(items):
        builder.button(
            text=f"{piece.name} (+{piece.weight}kg)",
            callback_data=MotorloadAction(action="take", index=idx).pack(),
        )
    builder.button(text="Stop loading", callback_data=MotorloadAction(action="stop").pack())
    builder.adjust(1)
    return builder


async def send_status(message: Message | CallbackQuery, data: Dict[str, object]) -> None:
    text = (
        "🏍 *Motorload Challenge*\n\n"
        f"Capacity: `{MAX_CAPACITY}` kg\n"
        f"Current load: `{data['current_load']}` kg\n"
        f"Target load: `{data['target']}` kg\n\n"
        "Pick items to reach the target without overloading!"
    )

    if isinstance(message, CallbackQuery):
        await message.message.edit_text(
            text,
            reply_markup=build_keyboard(data["items"]).as_markup(),
            parse_mode=ParseMode.MARKDOWN,
        )
        await message.answer()
    else:
        await message.answer(
            text,
            reply_markup=build_keyboard(data["items"]).as_markup(),
            parse_mode=ParseMode.MARKDOWN,
        )


def generate_items() -> List[CargoPiece]:
    pool = list(zip(ITEM_NAMES, ITEM_WEIGHTS))
    random.shuffle(pool)
    sample_size = random.randint(4, len(pool))
    return [CargoPiece(name, weight) for name, weight in pool[:sample_size]]


async def start_game(state: FSMContext) -> Dict[str, object]:
    data = {
        "items": generate_items(),
        "current_load": 0,
        "target": random.randint(*TARGET_RANGE),
    }
    await state.set_state(GameState.playing)
    await state.update_data(**data)
    return data


router = Router()


@router.message(CommandStart())
async def handle_start(message: Message, state: FSMContext) -> None:
    intro = (
        "Welkom bij *Motorload*!\n\n"
        "Je bestuurt een motor met beperkte capaciteit. Kies zorgvuldig de lading om het doelgewicht te halen zonder te zwaar te worden.\n\n"
        "Gebruik de knoppen om items toe te voegen. Stop op tijd of je verliest alles!"
    )
    await message.answer(intro, parse_mode=ParseMode.MARKDOWN)
    data = await start_game(state)
    await send_status(message, data)


@router.message(Command("restart"))
async def handle_restart(message: Message, state: FSMContext) -> None:
    data = await start_game(state)
    await message.answer("Nieuwe ronde gestart!", parse_mode=ParseMode.MARKDOWN)
    await send_status(message, data)


@router.callback_query(GameState.playing, MotorloadAction.filter(F.action == "take"))
async def handle_take(callback: CallbackQuery, callback_data: MotorloadAction, state: FSMContext) -> None:
    data = await state.get_data()
    items: List[CargoPiece] = data["items"]
    if callback_data.index is None:
        await callback.answer()
        return

    piece = items.pop(callback_data.index)
    current_load = data["current_load"] + piece.weight

    if current_load > MAX_CAPACITY:
        await state.clear()
        await callback.message.edit_text(
            "💥 Je motor is overbeladen! Start met /restart om opnieuw te spelen.",
            parse_mode=ParseMode.MARKDOWN,
        )
        await callback.answer("Overbeladen!", show_alert=True)
        return

    data["current_load"] = current_load
    data["items"] = items
    await state.update_data(**data)

    if current_load >= data["target"]:
        await state.clear()
        await callback.message.edit_text(
            "🏁 *Gefeliciteerd!* Je hebt de juiste lading bereikt. Gebruik /restart voor een nieuwe ronde.",
            parse_mode=ParseMode.MARKDOWN,
        )
        await callback.answer("Gewonnen!", show_alert=True)
        return

    if not items:
        await state.clear()
        await callback.message.edit_text(
            "😕 Geen items meer! Je zat {difference} kg onder het doel. Gebruik /restart voor een nieuwe ronde.".format(
                difference=data["target"] - current_load
            ),
            parse_mode=ParseMode.MARKDOWN,
        )
        await callback.answer()
        return

    await send_status(callback, data)


@router.callback_query(GameState.playing, MotorloadAction.filter(F.action == "stop"))
async def handle_stop(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    await state.clear()

    current_load = data["current_load"]
    target = data["target"]
    if current_load >= target:
        text = "🏁 *Mooi werk!* Je stopte op tijd en hebt het doel gehaald. Gebruik /restart voor een nieuwe ronde."
    else:
        text = (
            "🧮 Je stopte {difference} kg te vroeg. Probeer het nog eens met /restart."
        ).format(difference=target - current_load)

    await callback.message.edit_text(text, parse_mode=ParseMode.MARKDOWN)
    await callback.answer()


@router.message()
async def handle_fallback(message: Message) -> None:
    await message.answer(
        "Gebruik /start om het spel te beginnen of /restart voor een nieuwe ronde.",
        parse_mode=ParseMode.MARKDOWN,
    )


async def main() -> None:
    bot = Bot(token=os.environ["BOT_TOKEN"], default=DefaultBotProperties(parse_mode=ParseMode.MARKDOWN))
    storage = MemoryStorage()
    dp = Dispatcher(storage=storage)
    dp.include_router(router)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
