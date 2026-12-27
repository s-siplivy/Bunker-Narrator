"""Demo provider: canned Russian answers for every stage, without a key and without a network.

The answers fit the data of the request, so a whole game can run on them.
"""

import re
from typing import Any

from pydantic import BaseModel

from app.llm.provider import Request
from app.llm.schemas import (
    NARRATOR,
    AssessmentAnswer,
    AssessmentInput,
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
    RewardKind,
    ScenarioAnswer,
    ScenarioInput,
    StoryCharacter,
    StoryEvent,
    StoryLine,
    TeamAnswer,
    TeamInput,
    TeamMember,
    TraitAnswer,
)

DEFAULT_PEOPLE = {"main": 4, "reserve": 3}
MODIFIER_VALUES = (10, 6, 8, 5, 12)
HARMFUL = ("Фобия", "Характер")  # as in the canned characters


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
        "Здоровье: полностью здорова",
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


def _event(title: str, description: str, reward: str, kind: RewardKind) -> EventAnswer:
    return EventAnswer(
        title=title, description=description, reward=RewardAnswer(text=reward, kind=kind)
    )


MAIN_EVENTS = (
    _event(
        "Тишина в генераторной",
        "На третий день генератор захлебнулся и замолчал. Лампы гаснут одна за другой, а воздух"
        " быстро становится тяжёлым. Запустить машину нужно до того, как остынет бункер.",
        "исправный запасной генератор",
        "item",
    ),
    _event(
        "Стук снаружи",
        "Среди ночи кто-то стучит в наружную дверь. Голос просит впустить его и обещает"
        " рассказать, где лежат припасы. В мутном глазке видна только тень.",
        "карта соседних складов",
        "item",
    ),
    _event(
        "Мутная вода",
        "Вода из бака пахнет железом и болотом. Утром у двоих начинается лихорадка. Чистых канистр"
        " осталось на несколько дней.",
        "надёжный фильтр для воды",
        "item",
    ),
    _event(
        "Кто взял консервы",
        "При пересчёте запасов не хватает целого ящика тушёнки. Все смотрят друг на друга, и"
        " старые обиды выходят наружу. Ещё немного, и бункер расколется на два лагеря.",
        "умение мирить людей",
        "skill",
    ),
    _event(
        "Трещина в стене",
        "После подземного толчка по бетону поползла трещина. Из неё тянет холодом, а дозиметр"
        " начинает тревожно щёлкать. Стена может не выдержать второго толчка.",
        "укреплённая стена",
        "item",
    ),
    _event(
        "Голос в эфире",
        "Старая рация вдруг оживает. Кто-то повторяет странные цифры и просит ответить. Сигнал"
        " слабеет с каждой минутой, а батарея почти пуста.",
        "умение настраивать дальнюю связь",
        "skill",
    ),
    _event(
        "Зелёная комната",
        "Последние овощи в теплице покрылись серым налётом. Если болезнь перейдёт на семена,"
        " свежей еды больше не будет. Решать надо сегодня.",
        "устойчивые к болезням семена",
        "item",
    ),
)

RESERVE_EVENTS = (
    _event(
        "Дверь не закрывается",
        "Ржавая дверь резервного бункера осталась приоткрытой на ладонь. Зам+ок сломан, а снаружи"
        " поднимается ледяная буря. Через час внутри будет так же холодно, как на поверхности.",
        "прочный засов",
        "item",
    ),
    _event(
        "Крысиный ход",
        "За стеной слышен шорох, и к утру половина сухарей исчезает. Крыс здесь намного больше,"
        " чем людей. Следующей ночью они придут снова.",
        "привычка спать вполглаза",
        "skill",
    ),
    _event(
        "Вода по щиколотку",
        "Лопнула старая труба, и тёмная вода быстро заливает пол. Рядом под напряжением искрит"
        " щиток. Сухим остаётся только узкий проход.",
        "ручной насос",
        "item",
    ),
    _event(
        "Чужой огонь",
        "К бункеру вышли трое с факелами и ружьём. Они уверены, что это место принадлежит им."
        " Уходить в метель они не собираются.",
        "умение торговаться",
        "skill",
    ),
    _event(
        "Угарный дым",
        "Самодельная печь потянула дым обратно в комнату. Люди просыпаются с тяжёлой головой, а"
        " кто-то не просыпается вовсе. Вытяжка забита снегом и пеплом.",
        "исправная вытяжка",
        "item",
    ),
    _event(
        "Последняя банка",
        "На полке осталась одна банка фасоли. До ближайшего склада два километра темноты и"
        " радиации. Голод уже сильнее страха.",
        "ящик консервов",
        "item",
    ),
    _event(
        "Обвал",
        "Потолок дальней комнаты рухнул и перекрыл запасной выход. Сверху продолжают сыпаться"
        " камни. Балки стонут и вот-вот сломаются.",
        "умение чувствовать опасность",
        "skill",
    ),
)

FINAL_EVENT = FinalEventAnswer(
    title="Дорога к солнцу",
    description=(
        "Запасы закончились, и двери бункера пора открыть. По слухам, за горами уже видно солнце и"
        " живут люди. Туда ведёт один замёрзший перевал, и идти по нему нужно всем вместе."
    ),
)


def _events(data: EventsInput) -> EventsAnswer:
    has_reserve = data.reserve_event_count > 0
    return EventsAnswer(
        main_events=_take(MAIN_EVENTS, data.main_event_count, data.description_words),
        reserve_shelter=(
            "Резервный бункер оказался старым подвалом под разрушенным заводом. Здесь тесно, сыро"
            " и холодно, а припасов хватит на пару месяцев."
        )
        if has_reserve
        else "",
        reserve_events=_take(RESERVE_EVENTS, data.reserve_event_count, data.description_words),
        final_event=FINAL_EVENT.model_copy(
            update={"description": _shorten(FINAL_EVENT.description, data.description_words)}
        ),
    )


def _take(pool: tuple[EventAnswer, ...], count: int, words: int) -> list[EventAnswer]:
    events = []
    for index in range(count):
        event = pool[index % len(pool)]
        event = event.model_copy(update={"description": _shorten(event.description, words)})
        if index >= len(pool):
            event = event.model_copy(update={"title": f"Снова беда: {event.title.lower()}"})
        events.append(event)
    return events


def _shorten(text: str, words: int) -> str:
    """Keep the first sentences that fit, at least one."""
    first, *others = re.split(r"(?<=[.!?]) ", text)
    for sentence in others:
        if len(f"{first} {sentence}".split()) > words:
            break
        first = f"{first} {sentence}"
    return first


# --- Assessment


def _assessment(data: AssessmentInput) -> AssessmentAnswer:
    events = []
    for index, event in enumerate(data.events):
        team = _rotate(data.characters, index)[:2]
        modifiers = _modifiers(team, index, data.modifier_limit)
        if index:
            reward = data.events[index - 1].reward
            value = min(5, data.modifier_limit)
            modifiers.append(_modifier(reward.id, reward.text, value))
        events.append(
            EventAssessmentAnswer(
                event_id=event.id, participants=[c.id for c in team], modifiers=modifiers
            )
        )
    return AssessmentAnswer(events=events)


def _final_assessment(data: FinalAssessmentInput) -> FinalAssessmentAnswer:
    modifiers = _modifiers(data.characters[:3], 0, data.modifier_limit)
    if data.inventory:
        thing = data.inventory[-1]
        modifiers.append(_modifier(thing.id, thing.text, min(7, data.modifier_limit)))
    return FinalAssessmentAnswer(modifiers=modifiers)


def _modifiers(team: list[TeamMember], start: int, limit: int) -> list[ModifierAnswer]:
    modifiers = []
    for index, character in enumerate(team, start):
        # Health can go either way, so it is left out.
        cards = [card for card in character.cards if not card.text.startswith("Здоровье")]
        if cards:
            card = cards[index % len(cards)]
            value = min(limit, MODIFIER_VALUES[index % len(MODIFIER_VALUES)])
            harmful = card.text.startswith(HARMFUL)
            modifiers.append(_modifier(card.id, card.text, -value if harmful else value))
    return modifiers


def _modifier(source_id: str, text: str, value: int) -> ModifierAnswer:
    subject = text.split(":", 1)[-1].strip() or "карта"
    reason = f"{'помогает' if value > 0 else 'мешает'} {subject}"
    return ModifierAnswer(source_id=source_id, reason=reason, value=value)


# --- Stories

# {name} is the character, {a} the feminine ending of a past tense verb.
STORY_LINES = {
    "critical_success": (
        "Всё получилось даже лучше, чем они надеялись. {Name} сразу понял{a}, что делать, и"
        " остальные подхватили без лишних слов.",
        "Никто не ожидал такой удачи. {Name} действовал{a} так уверенно, будто всю жизнь"
        " готовил{as_} к этому часу.",
    ),
    "success": (
        "Было страшно, но они справились. {Name} взял{a} дело на себя, а остальные помогали, чем"
        " могли.",
        "Работали до глубокой ночи, почти без слов. К утру {name} устало сел{a} у стены:"
        " опасность миновала.",
    ),
    "failure": (
        "На этот раз не вышло. {Name} сделал{a} всё, что мог{la}, но времени не хватило, и бункер"
        " дорого заплатил за эту ночь.",
        "Они спорили слишком долго. Когда {name} наконец решил{as_} действовать, было уже поздно.",
    ),
    "critical_failure": (
        "Всё пошло прахом с первой минуты. {Name} успел{a} только крикнуть, и свет погас.",
        "Это была настоящая катастрофа. {Name} кинул{as_} к выходу, но там уже был только дым.",
    ),
}
QUOTES = {
    "critical_success": ("Вот это да! Кажется, нам наконец повезло.", "Запомните этот день!"),
    "success": ("Фух. Справились, и ладно.", "Живы, и это главное."),
    "failure": ("Мы ещё пожалеем об этом.", "Простите меня. Я надеялся на лучшее."),
    "critical_failure": ("Все назад! Быстро!", "Нет, только не это!"),
}
# Added until an event has the length that was asked for; they fit every outcome.
FILLERS = (
    "За стеной глухо ворочался ветер, и с потолка сыпалась мелкая бетонная пыль. Каждый старался не"
    " смотреть на часы, но стрелки всё равно бежали слишком быстро.",
    "Кто-то предложил всё бросить и просто ждать. Ему не ответили. В таких местах быстро понимаешь,"
    " что ожидание обходится дороже любой ошибки.",
    "Свет фонаря дрожал на мокрых стенах. Инструменты передавали из рук в руки, говорили шёпотом и"
    " прислушивались к каждому звуку из темноты.",
    "Прошёл час, за ним второй. Чай в кружках давно остыл, а спор всё не кончался, и у каждого был"
    " свой единственно верный план.",
    "Говорили мало и только о деле: кому держать фонарь, кому стоять у двери. Никто не остался в"
    " стороне, и никто не спал до самого утра.",
    "Наверху по-прежнему шёл серый снег. Он засыпал дороги, крыши и следы, будто мир хотел поскорее"
    " забыть всех, кто остался под землёй.",
    "Они знали друг друга всего несколько недель, а казалось, что целую жизнь. Беда быстро учит"
    " читать по глазам и понимать с полуслова.",
)
FEMALE_QUOTES = {"Простите меня. Я надеялся на лучшее.": "Простите меня. Я надеялась на лучшее."}


def _chapter(data: ChapterInput) -> ChapterAnswer:
    people = {c.id: c for c in data.characters}
    living = dict(people)
    events = []
    fillers = 0
    for index, event in enumerate(data.events):
        actors = [living[i] for i in event.participants if i in living]
        actor = (actors or _rotate(list(living.values()), index) or [None])[0]
        lines = _event_lines(event, index, actor, people)
        while _count_words(lines) + 15 < data.words_per_event:
            lines.insert(-1, _narrate(FILLERS[fillers % len(FILLERS)]))
            fillers += 1
        if event.died:
            living.pop(event.died, None)
        if data.bunker_lost and event is data.events[-1]:
            end = "Никто не спасся." if data.characters_can_die else "Связь с группой оборвалась."
            lines.append(_narrate(f"Свет погас в последний раз. {end}"))
        events.append(EventStory(event_id=event.id, lines=lines))
    return ChapterAnswer(
        events=events,
        epilogue=_epilogue(data) if data.write_epilogue else [],
        summary=_summary(data),
    )


def _count_words(lines: list[StoryLine]) -> int:
    return sum(len(line.text.split()) for line in lines)


def _event_lines(
    event: StoryEvent, index: int, actor: StoryCharacter | None, people: dict[str, StoryCharacter]
) -> list[StoryLine]:
    if actor is None:
        return [_narrate("В бункере было тихо. Рассказать об этом дне уже некому.")]
    story = STORY_LINES[event.outcome][index % 2]
    quote = QUOTES[event.outcome][index % 2]
    if actor.gender == "female":
        quote = FEMALE_QUOTES.get(quote, quote)
    lines = [_narrate(_inflect(story, actor)), StoryLine(text=quote, role=actor.id)]
    if event.died in people:
        lines.append(
            _narrate(_inflect("{Name} погиб{la}, пытаясь спасти остальных.", people[event.died]))
        )
    if event.reward:
        lines.append(_narrate(f"И теперь у них есть кое-что новое: {event.reward}."))
    return lines


def _epilogue(data: ChapterInput) -> list[StoryLine]:
    if data.chapter != "final":
        return [
            _narrate("Снег занёс оба входа. Когда-нибудь сюда придут люди и прочтут эти имена.")
        ]
    if data.events and data.events[-1].outcome in ("critical_success", "success"):
        text = "За перевалом они впервые за год увидели солнце. Так начался новый город."
        quote = "Смотрите, трава! Настоящая трава!"
    else:
        text = "Перевал остался за метелью. Люди вернулись в темноту, но не перестали ждать весны."
        quote = "Мы попробуем ещё раз. Обязательно попробуем."
    lines = [_narrate(text)]
    if data.characters:
        lines.append(StoryLine(text=quote, role=data.characters[0].id))
    return lines


def _summary(data: ChapterInput) -> str:
    place = {"main": "Основной бункер", "reserve": "Резервный бункер", "final": "Финал"}
    fate = (
        "Бункер потерян, из группы никого не осталось." if data.bunker_lost else "Группа держится."
    )
    return f"{place[data.chapter]}: пройдено событий {len(data.events)}. {fate}"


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
