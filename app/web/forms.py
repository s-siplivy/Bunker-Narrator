"""Reading the forms of a session: options, photos and the reviewed cards."""

from collections import Counter
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request
from pydantic import ValidationError
from starlette.datastructures import FormData, UploadFile

from app.game.models import Gender, TraitKind
from app.game.settings import GameSettings
from app.llm.tones import TONES
from app.pipeline.lengths import LENGTHS
from app.pipeline.state import SessionState, Zone, make_characters
from app.web.auth import CurrentUser

MAX_UPLOAD_BYTES = 300_000_000  # one request
MAX_PHOTO_BYTES = 40_000_000
MAX_PHOTOS = 30  # per zone
MAX_PEOPLE = 30  # per team
MAX_CARDS = 30  # per person
MAX_WISHES = 2000
MAX_LONG_TEXT = 5000
MAX_CARD_TEXT = 1000
MAX_NAME = 100

ZONE_LABELS = {
    Zone.SCENARIO: "Катастрофа и бункер",
    Zone.MAIN: "Основная команда",
    Zone.RESERVE: "Резервная команда",
}
TEAM_ZONES = (Zone.MAIN, Zone.RESERVE)

# All settings except characters_can_die, which is not a number.
NUMBER_LABELS = {
    "events_per_bunker": "Событий на бункер",
    "lives_per_bunker": "Жизней у бункера",
    "main_base_chance": "Базовый шанс основного бункера, %",
    "reserve_base_chance": "Базовый шанс резервного бункера, %",
    "final_base_chance": "Базовый шанс в финале, %",
    "modifier_limit": "Влияние одной карты, не больше ±%",
    "modifiers_total_limit": "Влияние всех карт вместе, не больше ±%",
    "lowest_chance": "Наименьший шанс, %",
    "highest_chance": "Наибольший шанс, %",
    "critical_success_max": "Критический успех: бросок до",
    "critical_failure_min": "Критический провал: бросок от",
}
LIMITS_ERROR = (
    "Границы шансов противоречат друг другу. Наименьший шанс должен быть не больше наибольшего и"
    " не ниже границы критического успеха, а наибольший — ниже границы критического провала."
)


async def _read_upload_form(request: Request, user: CurrentUser) -> AsyncIterator[FormData]:
    """Parse a form with files. FastAPI would accept the whole upload before it checks the login."""
    try:
        form = await request.form(
            # An empty input is sent as a nameless empty file.
            max_files=len(Zone) * (MAX_PHOTOS + 1),
            max_fields=10_000,
            max_part_size=100_000,
        )
    except HTTPException as error:
        if error.status_code == 413:
            raise
        message = f"Форма не принята. Можно добавить не больше {MAX_PHOTOS} фото в каждую зону."
        raise HTTPException(400, message) from None
    try:
        yield form
    finally:
        await form.close()  # deletes the temporary files with the original bytes


UploadForm = Annotated[FormData, Depends(_read_upload_form)]


def read_options(state: SessionState, form: FormData) -> list[str]:
    """Take the tone, the wishes, the settings and the team sizes. Returns errors in Russian.

    An empty tone, length or setting stays as it is in the state.
    """
    read_story_options(
        state, read_text(form, "tone"), read_text(form, "length"), read_text(form, "wishes")
    )
    state.settings, errors = read_game_settings(form, state.settings)
    for zone in TEAM_ZONES:
        count = read_text(form, f"{zone}.people_count", 10)
        if not count:
            state.team(zone).people_count = None
        elif count.isdecimal() and 1 <= int(count) <= MAX_PEOPLE:
            state.team(zone).people_count = int(count)
        else:
            errors.append(f"{ZONE_LABELS[zone]}: число людей должно быть от 1 до {MAX_PEOPLE}.")
    return errors


def read_game_settings(form: FormData, base: GameSettings) -> tuple[GameSettings, list[str]]:
    """Return the settings with base for the empty fields, or base and errors in Russian."""
    values = base.model_dump()
    sent = {name: value for name in values if (value := _setting(form, name))}
    try:
        return GameSettings.model_validate(values | sent), []
    except ValidationError as error:
        return base, _settings_errors(error)


def read_story_options(state: SessionState, tone: str, length: str, wishes: str) -> None:
    """Take the options that can still change after the dice were rolled."""
    state.tone = tone if tone in TONES else state.tone
    state.length = length if length in LENGTHS else state.length
    state.wishes = _clean(wishes, MAX_WISHES)


def setting_values(settings: GameSettings, form: FormData | None = None) -> dict[str, str]:
    """Return the settings as the form shows them. Fields that were just sent win, also empty."""
    values = settings.model_dump()
    values["characters_can_die"] = "yes" if settings.characters_can_die else "no"
    return {
        name: _setting(form, name) if form and f"setting.{name}" in form else str(value)
        for name, value in values.items()
    }


def number_limits() -> dict[str, tuple[int, int]]:
    """Return the range of every number setting."""
    properties = GameSettings.model_json_schema()["properties"]
    return {
        name: (properties[name]["minimum"], properties[name]["maximum"]) for name in NUMBER_LABELS
    }


def read_photos(form: FormData) -> tuple[dict[Zone, list[UploadFile]], list[str]]:
    """Return the new photos by zone, only zones that have any, and errors in Russian."""
    uploads: dict[Zone, list[UploadFile]] = {}
    errors = []
    for zone in Zone:
        files = [f for f in form.getlist(f"{zone}.photos") if isinstance(f, UploadFile) and f.size]
        if len(files) > MAX_PHOTOS:
            errors.append(f"{ZONE_LABELS[zone]}: не больше {MAX_PHOTOS} фото.")
        errors += [
            f"{f.filename}: файл больше {MAX_PHOTO_BYTES // 1_000_000} МБ."
            for f in files
            if f.size and f.size > MAX_PHOTO_BYTES
        ]
        if files:
            uploads[zone] = files
    return uploads, errors


def read_review(state: SessionState, form: FormData) -> list[str]:
    """Take everything the user can edit on the review page. Returns errors in Russian."""
    errors = read_options(state, form)
    state.catastrophe = read_text(form, "catastrophe", MAX_LONG_TEXT)
    state.shelter = read_text(form, "shelter", MAX_LONG_TEXT)
    for zone in TEAM_ZONES:
        people = _read_people(form, zone)
        state.team(zone).characters = make_characters(zone, people)
        if len(people) > MAX_PEOPLE:
            errors.append(f"{ZONE_LABELS[zone]}: не больше {MAX_PEOPLE} человек.")
        errors += [
            f"{ZONE_LABELS[zone]}, {name or 'человек без подписи'}: не больше {MAX_CARDS} карт."
            for name, _, cards in people
            if len(cards) > MAX_CARDS
        ]
    # Nothing to complain about once the cards are there, read or typed.
    if state.catastrophe and state.shelter:
        state.photos[Zone.SCENARIO].error = ""
    for zone in TEAM_ZONES:
        if state.team(zone).characters:
            state.photos[zone].error = ""
    return errors


def find_gaps(state: SessionState) -> list[str]:
    """Return what is missing for the generation, in Russian."""
    gaps = []
    if not state.catastrophe:
        gaps.append("Опишите катастрофу.")
    if not state.shelter:
        gaps.append("Опишите бункер.")
    if not state.main.characters:
        gaps.append("В основной команде должен быть хотя бы один человек.")
    gaps += [
        f"{ZONE_LABELS[zone]}: у каждого человека заполните поле «Кто это»."
        for zone in TEAM_ZONES
        if not all(c.name for c in state.team(zone).characters)
    ]
    return gaps


def repeated_names(state: SessionState) -> list[str]:
    """Return names that belong to several people of the game."""
    names = Counter(c.name.lower() for zone in TEAM_ZONES for c in state.team(zone).characters)
    return [name for name, count in names.items() if name and count > 1]


def _read_people(
    form: FormData, zone: Zone
) -> list[tuple[str, Gender, list[tuple[str, TraitKind]]]]:
    """Collect fields such as main.3.name and main.3.card.1.text in the order of the page.

    An emptied card, and a person without a name and cards, count as removed.
    """
    people: dict[str, dict[str, Any]] = {}
    for key, value in form.multi_items():
        parts = key.split(".")
        if len(parts) < 3 or parts[0] != zone or not isinstance(value, str):
            continue
        person = people.setdefault(
            parts[1], {"name": "", "gender": Gender.UNKNOWN, "texts": {}, "items": set()}
        )
        match parts[2:]:
            case ["name"]:
                person["name"] = " ".join(_clean(value, MAX_NAME).split())
            case ["gender"] if value in Gender:
                person["gender"] = Gender(value)
            case ["card", index, "text"]:
                person["texts"][index] = _clean(value, MAX_CARD_TEXT)
            case ["card", index, "item"]:
                person["items"].add(index)
    result = []
    for person in people.values():
        cards = [
            (text, TraitKind.ITEM if index in person["items"] else TraitKind.PERSONAL)
            for index, text in person["texts"].items()
            if text
        ]
        if person["name"] or cards:
            result.append((person["name"], person["gender"], cards))
    return result


def _settings_errors(error: ValidationError) -> list[str]:
    errors = []
    limits = number_limits()
    for problem in error.errors(include_input=False):
        name = problem["loc"][0] if problem["loc"] else None
        if name in NUMBER_LABELS:
            low, high = limits[name]
            errors.append(f"«{NUMBER_LABELS[name]}»: нужно целое число от {low} до {high}.")
        else:
            errors.append(LIMITS_ERROR)
    return errors


def _setting(form: FormData | None, name: str) -> str:
    return read_text(form, f"setting.{name}", 20) if form else ""


def read_text(form: FormData, name: str, limit: int = 100_000) -> str:
    """Return a text field, trimmed and cut to the limit; empty when it was not sent."""
    value = form.get(name)
    return _clean(value, limit) if isinstance(value, str) else ""


def _clean(text: str, limit: int) -> str:
    return text.replace("\r\n", "\n").strip()[:limit]
