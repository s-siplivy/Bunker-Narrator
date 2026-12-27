"""Demo provider: canned Russian answers for every stage, without a key and without a network.

The texts of the events are in demo_texts.py. The answers fit the data of the request,
so a whole game can run on them.
"""

import re
from collections.abc import Iterator
from itertools import cycle
from typing import Any

from pydantic import BaseModel

from app.llm.demo_texts import (
    AFTER_DEATH,
    CARD_EFFECTS,
    FILLERS,
    FINAL_EVENT,
    FINAL_FILLERS,
    MAIN_EVENTS,
    RESERVE_EVENTS,
    DemoEvent,
    Effects,
)
from app.llm.provider import Request
from app.llm.schemas import (
    NARRATOR,
    AssessmentAnswer,
    AssessmentInput,
    Card,
    ChapterAnswer,
    ChapterInput,
    CharacterAnswer,
    EventAnswer,
    EventAssessmentAnswer,
    EventsAnswer,
    EventsInput,
    EventStory,
    FinalAssessmentAnswer,
    FinalAssessmentInput,
    FinalEventAnswer,
    Gender,
    ModifierAnswer,
    PingAnswer,
    PingInput,
    RewardAnswer,
    ScenarioAnswer,
    ScenarioInput,
    StoryCharacter,
    StoryEvent,
    StoryLine,
    TeamAnswer,
    TeamInput,
    TimeAnswer,
    TraitAnswer,
)

DEFAULT_PEOPLE = {"main": 4, "reserve": 3}
UNKNOWN_VALUES = (12, 6, 18, 9)  # for cards that a player has written
HARMFUL = ("Фобия", "Характер")
REPEATED = "Снова беда: "  # when a game has more events than there are texts


class DemoProvider:
    name = "demo"
    model = "demo"

    def complete(self, request: Request[Any]) -> str:
        """Return a canned answer that fits the data."""
        return _answer(request.data).model_dump_json()


def _answer(data: BaseModel) -> BaseModel:
    match data:
        case PingInput():
            return PingAnswer(ok=True)
        case ScenarioInput():
            return SCENARIO
        case TeamInput():
            return _team(data)
        case EventsInput():
            return _events(data)
        case AssessmentInput():
            return _assessment(data)
        case FinalAssessmentInput():
            return _final_assessment(data)
        case ChapterInput():
            return _chapter(data)
    raise TypeError(f"no demo answer for {type(data).__name__}")


# --- Recognition

SCENARIO = ScenarioAnswer(
    catastrophe=(
        "Ядерная зима. После обмена ударами небо закрыли тучи пепла. На поверхности минус сорок"
        " градусов, радиация и почти полная темнота."
    ),
    shelter=(
        "Площадь: сто двадцать квадратных метров.\n"
        "Время в бункере: один год.\n"
        "Есть запас воды и консервов на восемь месяцев.\n"
        "Есть дизельный генератор и маленькая мастерская."
    ),
)


def _person(name: str, gender: Gender, item: str, *personal: str) -> CharacterAnswer:
    traits = [TraitAnswer(text=text, kind="personal") for text in personal]
    return CharacterAnswer(
        name=name, gender=gender, traits=[*traits, TraitAnswer(text=item, kind="item")]
    )


PEOPLE = (
    _person(
        "хирург",
        "female",
        "Багаж: набор хирургических инструментов",
        "Профессия: хирург, стаж двенадцать лет",
        "Здоровье: полностью здорова",
        "Фобия: боязнь темноты",
        "Хобби: вязание",
    ),
    _person(
        "инженер",
        "male",
        "Багаж: ящик с инструментами",
        "Профессия: инженер-электрик",
        "Здоровье: астма",
        "Хобби: ремонт старых радиоприёмников",
        "Характер: вспыльчивость",
    ),
    _person(
        "повар",
        "male",
        "Багаж: мешок гречки",
        "Профессия: повар в школьной столовой",
        "Здоровье: лишний вес",
        "Хобби: рыбалка",
        "Характер: лень",
    ),
    _person(
        "учительница",
        "female",
        "Багаж: энциклопедия выживания",
        "Профессия: учительница биологии",
        "Здоровье: близорукость",
        "Фобия: боязнь замкнутого пространства",
        "Хобби: выращивание овощей",
    ),
    _person(
        "охранник",
        "male",
        "Багаж: мощный фонарь",
        "Профессия: ночной охранник",
        "Здоровье: бессонница",
        "Хобби: самбо",
        "Характер: подозрительность",
    ),
    _person(
        "актриса",
        "female",
        "Багаж: сундук с костюмами",
        "Профессия: актриса театра",
        "Здоровье: крепкие лёгкие и выносливость",
        "Фобия: боязнь крыс",
        "Хобби: скалолазание",
    ),
    _person(
        "программист",
        "unknown",
        "Багаж: ноутбук с офлайн-картами",
        "Профессия: программист",
        "Здоровье: больная спина",
        "Хобби: шахматы",
        "Характер: замкнутость",
    ),
    _person(
        "фермер",
        "male",
        "Багаж: семена овощей",
        "Профессия: фермер",
        "Здоровье: крепкое, но плохой слух",
        "Хобби: игра на гармони",
        "Характер: упрямство",
    ),
)


def _team(data: TeamInput) -> TeamAnswer:
    # The reserve team goes from the other end, so that the teams differ.
    pool = PEOPLE if data.team == "main" else PEOPLE[::-1]
    people = []
    for index in range(data.people_count or DEFAULT_PEOPLE[data.team]):
        person = pool[index % len(pool)]
        if index >= len(pool):
            person = person.model_copy(update={"name": f"{person.name} номер {_repeat(index)}"})
        people.append(person)
    return TeamAnswer(characters=people)


def _repeat(index: int) -> int:
    return index // len(PEOPLE) + 1


# --- Events


def _events(data: EventsInput) -> EventsAnswer:
    count = max(data.main_event_count, data.reserve_event_count)
    return EventsAnswer(
        main_events=_take(MAIN_EVENTS, MAIN_TIMES, data.main_event_count, data.description_words),
        reserve_shelter=_shorten(
            "Резервный бункер оказался старым подвалом под разрушенным заводом. Здесь тесно, сыро"
            " и холодно, а припасов хватит на пару месяцев.",
            data.description_words,
        )
        if data.reserve_event_count
        else "",
        reserve_events=_take(
            RESERVE_EVENTS, RESERVE_TIMES, data.reserve_event_count, data.description_words
        ),
        final_event=FinalEventAnswer(
            time=_final_time(count),
            title=FINAL_EVENT.title,
            description=_shorten(FINAL_EVENT.description, data.description_words),
        ),
    )


# The first events; later ones come one month after another.
MAIN_TIMES = ((3, "day"), (12, "day"), (4, "week"), (3, "month"), (5, "month"))
RESERVE_TIMES = ((2, "day"), (9, "day"), (3, "week"), (2, "month"), (4, "month"))


def _final_time(count: int) -> TimeAnswer:
    last = count + 1  # a month that is after all events, see _time
    return (
        TimeAnswer(amount=2, unit="year") if last <= 12 else TimeAnswer(amount=last, unit="month")
    )


def _time(times: tuple[tuple[int, str], ...], index: int) -> TimeAnswer:
    amount, unit = times[index] if index < len(times) else (index + 1, "month")
    return TimeAnswer(amount=amount, unit=unit)


def _take(
    pool: tuple[DemoEvent, ...], times: tuple[tuple[int, str], ...], count: int, words: int
) -> list[EventAnswer]:
    events = []
    for index in range(count):
        event = pool[index % len(pool)]
        is_new = index < len(pool)
        events.append(
            EventAnswer(
                time=_time(times, index),
                title=event.title if is_new else f"{REPEATED}{event.title.lower()}",
                description=_shorten(event.description, words),
                reward=RewardAnswer(text=event.reward, kind=event.kind),
                consequence=event.consequence,
            )
        )
    return events


def _shorten(text: str, words: int) -> str:
    """Keep the first sentences that fit, at least one."""
    first, *others = re.split(r"(?<=[.!?]) ", text)
    for sentence in others:
        if len(f"{first} {sentence}".split()) > words:
            break
        first = f"{first} {sentence}"
    return first


def _known(title: str) -> DemoEvent | None:
    """Find the texts of an event; None if another provider has invented it."""
    return BY_TITLE.get(title.removeprefix(REPEATED).lower())


BY_TITLE = {event.title.lower(): event for event in (*MAIN_EVENTS, *RESERVE_EVENTS, FINAL_EVENT)}


# --- Assessment


def _assessment(data: AssessmentInput) -> AssessmentAnswer:
    cards = [card for character in data.characters for card in character.cards]
    events = []
    for index, event in enumerate(data.events):
        earlier = data.events[:index]
        left = [card for e in earlier for card in (e.reward, e.consequence) if card]
        modifiers = _modifiers([*cards, *left], event.title, index, data)
        values = {m.source_id: m.value for m in modifiers}
        # Those with the most useful cards; the rotation decides between equals.
        ranked = sorted(
            _rotate(data.characters, index),
            key=lambda c: -sum(values.get(card.id, 0) for card in c.cards),
        )
        events.append(
            EventAssessmentAnswer(
                event_id=event.id, participants=[c.id for c in ranked[:2]], modifiers=modifiers
            )
        )
    return AssessmentAnswer(events=events)


def _final_assessment(data: FinalAssessmentInput) -> FinalAssessmentAnswer:
    cards = [card for character in data.characters for card in character.cards]
    everything = [*cards, *data.inventory, *data.consequences]
    return FinalAssessmentAnswer(modifiers=_modifiers(everything, data.event.title, 0, data))


def _modifiers(
    cards: list[Card], title: str, start: int, data: AssessmentInput | FinalAssessmentInput
) -> list[ModifierAnswer]:
    event = _known(title)
    modifiers = []
    for index, card in enumerate(cards, start):
        subject = card.text.split(":", 1)[-1].strip().rstrip(".")
        effects = EFFECTS.get(subject)
        if effects is not None and event:
            value, reason = effects.get(event.topic, (0, ""))
        elif index % 4 == 0:  # a quarter of the unknown cards matters
            value = UNKNOWN_VALUES[index // 4 % len(UNKNOWN_VALUES)]
            is_harmful = card.kind == "damage" or card.text.startswith(HARMFUL)
            value = -value if is_harmful else value
            # These words fit a noun of any gender and number.
            reason = f"{subject or 'карта'} сейчас {'некстати' if is_harmful else 'кстати'}"
        else:
            continue
        value = max(-data.modifier_limit, min(data.modifier_limit, value))
        # A second flashlight does not help, and the same words twice sound like a mistake.
        if abs(value) > data.ignored_effect and reason not in (m.reason for m in modifiers):
            modifiers.append(ModifierAnswer(source_id=card.id, reason=reason, value=value))
    return modifiers


EFFECTS: dict[str, Effects] = CARD_EFFECTS | {
    text: effects
    for event in (*MAIN_EVENTS, *RESERVE_EVENTS)
    for text, effects in (
        (event.reward, event.reward_effects),
        (event.consequence, event.consequence_effects),
    )
}


# --- Stories


def _chapter(data: ChapterInput) -> ChapterAnswer:
    people = {c.id: c for c in data.characters}
    living = dict(people)
    # The bunkers start with different halves, so that the same words come back late.
    start = len(FILLERS) // 2 if data.chapter == "reserve" else 0
    is_final = data.chapter == "final"  # one event, so nothing may come twice
    fillers = iter(FINAL_FILLERS) if is_final else cycle(_rotate(list(FILLERS), start))
    events = []
    for index, event in enumerate(data.events):
        actors = [living[i] for i in event.participants if i in living]
        actor = (actors or _rotate(list(living.values()), index) or [None])[0]
        lines = _event_lines(event, actor, people, data.words_per_event, fillers)
        if event.died:
            living.pop(event.died, None)
        if data.bunker_lost and event is data.events[-1]:
            end = "Никто не спасся." if data.characters_can_die else "Связь с группой оборвалась."
            lines.append(_narrate(f"Свет погас в последний раз. {end}"))
        events.append(
            EventStory(event_id=event.id, introduction=_introduction(data, index), lines=lines)
        )
    return ChapterAnswer(
        events=events,
        epilogue=_epilogue(data) if data.write_epilogue else [],
        summary=_summary(data),
    )


def _introduction(data: ChapterInput, index: int) -> str:
    """The description after a sentence or two about what the earlier events have left."""
    event = data.events[index]
    # A success has changed nothing, so a short introduction leaves it out.
    is_short = data.introduction_words < 20
    before = []
    if index:
        previous = data.events[index - 1]
        known = _known(previous.title)
        if known and previous.consequence:
            before.append(known.after_failure)
        elif known and previous.reward:
            before.append(known.after_reward)
        elif known and previous.outcome in ("critical_success", "success") and not is_short:
            before.append(known.after_success)
        if previous.died:
            before.append(AFTER_DEATH)
    elif data.chapter == "final":
        before += [
            known.after_failure
            for known in (*MAIN_EVENTS, *RESERVE_EVENTS)
            if known.consequence in data.consequences
        ][-1:]
    words = data.introduction_words - len(" ".join(before).split())
    return " ".join([*before, _shorten(event.description, words)])


def _event_lines(
    event: StoryEvent,
    actor: StoryCharacter | None,
    people: dict[str, StoryCharacter],
    words: int,
    fillers: Iterator[str],
) -> list[StoryLine]:
    if actor is None:
        return [_narrate("В бункере было тихо.")]
    known = _known(event.title) or UNKNOWN_EVENT
    is_success = event.outcome in ("critical_success", "success")
    end = [_narrate(_shorten(known.success if is_success else known.failure, words + 2))]
    if event.outcome == "critical_success" and known.gained and (event.reward or not known.reward):
        holder = people.get(event.reward_holder or "", actor)
        end.append(_narrate(_inflect(known.gained, holder)))
    if event.died in people:
        text = "{Name} не дожил{a} до утра."
        end.append(_narrate(_inflect(text, people[event.died])))
    elif event.outcome == "critical_failure":
        end.append(_narrate(known.disaster))

    # A short story has only the end. A line of a character needs a scene around it.
    lines = [_narrate(_inflect(known.action, actor))]
    if _count_words(lines + end) > words * 1.4:
        return end
    if known.quote:
        lines.append(StoryLine(text=known.quote, role=actor.id))
    while _count_words(lines + end) + 8 < words and (filler := next(fillers, "")):
        lines.append(_narrate(filler))
    return lines + end


# For events that another provider has invented.
UNKNOWN_EVENT = DemoEvent(
    title="",
    topic="",
    description="",
    action="{Name} взял{as_} за дело и работал{a} до глубокой ночи.",
    success="К утру опасность миновала, и в бункере снова стало тихо.",
    failure="К утру стало только хуже, и часть комнат пришлось запереть.",
)


def _count_words(lines: list[StoryLine]) -> int:
    return sum(len(line.text.split()) for line in lines)


def _epilogue(data: ChapterInput) -> list[StoryLine]:
    if data.chapter != "final":
        return [
            _narrate(
                "Снег занёс вход, и к весне от бункера не осталось и следа. Только на стене внутри"
                " сохранились имена."
            )
        ]
    if data.events and data.events[-1].outcome in ("critical_success", "success"):
        texts = (
            "За перевалом снег уже сошёл. Впервые с начала зимы люди увидели солнце.",
            "Смотрите, трава! Настоящая трава!",
            "Через месяц на склоне стоял первый дом, и из трубы шёл дым.",
        )
    else:
        texts = (
            "Перевал остался за метелью. Люди вернулись под землю, растопили печь и заперли дверь.",
            "Весной попробуем ещё раз.",
            "Снег шёл всю ночь и к утру засыпал вход.",
        )
    before, quote, after = texts
    speech = [StoryLine(text=quote, role=c.id) for c in data.characters[:1]]
    return [_narrate(before), *speech, _narrate(after)]


def _summary(data: ChapterInput) -> str:
    place = {"main": "Основной бункер", "reserve": "Резервный бункер", "final": "Финал"}
    left = [text for e in data.events for text in (e.reward, e.consequence) if text]
    fate = (
        "Бункер потерян, из группы никого не осталось." if data.bunker_lost else "Группа держится."
    )
    traces = f" Остались: {', '.join(left)}." if left and not data.bunker_lost else ""
    return f"{place[data.chapter]}: пройдено событий {len(data.events)}. {fate}{traces}"


def _narrate(text: str) -> StoryLine:
    return StoryLine(text=text, role=NARRATOR)


def _inflect(text: str, character: StoryCharacter) -> str:
    female = character.gender == "female"
    name = character.name
    return text.format(
        name=name,
        Name=name[:1].upper() + name[1:],
        a="а" if female else "",
        la="ла" if female else "",
        as_="ась" if female else "ся",
    )


def _rotate[T](items: list[T], start: int) -> list[T]:
    start %= len(items) or 1
    return items[start:] + items[:start]
