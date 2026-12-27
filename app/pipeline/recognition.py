"""Stages 1 and 2: from photos to the scenario and the teams."""

from pathlib import Path

from app.game.models import Gender, TraitKind
from app.llm import stages
from app.llm.provider import Provider
from app.llm.schemas import ScenarioAnswer, TeamAnswer, TeamInput
from app.pipeline.state import SessionState, Zone, make_characters

NOTHING_FOUND = "На фото не нашлось карточек. Переснимите их или заполните поля сами."


def pending_zones(state: SessionState) -> list[Zone]:
    """List the zones that wait for recognition."""
    return [zone for zone in Zone if state.photos[zone].pending]


def read_zone(
    state: SessionState, zone: Zone, provider: Provider, db_path: Path, photo_dir: Path
) -> ScenarioAnswer | TeamAnswer:
    """Read the photos of one zone; the state stays as it is. Raises LlmError."""
    photos = state.photos[zone]
    images = [(photo_dir / name).read_bytes() for name in photos.files]
    if zone == Zone.SCENARIO:
        return stages.recognize_scenario(provider, db_path, images, photos.refresh)
    people_count = state.team(zone).people_count
    data = TeamInput(team=zone.value, photo_count=len(images), people_count=people_count)
    return stages.recognize_team(provider, db_path, images, data, photos.refresh)


def store_answer(state: SessionState, zone: Zone, answer: ScenarioAnswer | TeamAnswer) -> None:
    """Put the answer into the state. Whatever the photos do not show stays as it was.

    An answer that cannot be used raises before anything is changed.
    """
    if isinstance(answer, ScenarioAnswer):
        found = [answer.catastrophe.strip(), answer.shelter.strip()]
        state.catastrophe = found[0] or state.catastrophe
        state.shelter = found[1] or state.shelter
    else:
        found = [
            (c.name, Gender(c.gender), [(t.text, TraitKind(t.kind)) for t in c.traits])
            for c in answer.characters
        ]
        if found:
            state.team(zone).characters = make_characters(zone, found)
    finish_zone(state, zone, "" if any(found) else NOTHING_FOUND)


def finish_zone(state: SessionState, zone: Zone, error: str) -> None:
    """Note that a zone no longer waits, and what went wrong with it, if anything."""
    photos = state.photos[zone]
    photos.error = error
    photos.pending = photos.refresh = False
