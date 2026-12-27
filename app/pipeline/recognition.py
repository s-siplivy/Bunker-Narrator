"""Stages 1 and 2: from photos to the scenario and the teams."""

from pathlib import Path

from app.game.models import Gender, TraitKind
from app.llm import stages
from app.llm.provider import Provider
from app.llm.schemas import TeamInput
from app.pipeline.state import SessionState, Zone, make_characters

NOTHING_FOUND = "На фото не нашлось карточек. Переснимите их или заполните поля сами."


def next_zone(state: SessionState) -> Zone | None:
    """Return the first zone that waits for recognition."""
    return next((zone for zone in Zone if state.photos[zone].pending), None)


def recognize_zone(
    state: SessionState, zone: Zone, provider: Provider, db_path: Path, photo_dir: Path
) -> None:
    """Read the photos of one zone. Whatever they do not show stays as it was. Raises LlmError."""
    photos = state.photos[zone]
    images = [(photo_dir / name).read_bytes() for name in photos.files]
    if zone == Zone.SCENARIO:
        scenario = stages.recognize_scenario(provider, db_path, images, photos.refresh)
        found = [scenario.catastrophe.strip(), scenario.shelter.strip()]
        state.catastrophe = found[0] or state.catastrophe
        state.shelter = found[1] or state.shelter
    else:
        team = state.team(zone)
        data = TeamInput(team=zone.value, photo_count=len(images), people_count=team.people_count)
        both_teams = all(state.photos[z].files for z in (Zone.MAIN, Zone.RESERVE))
        answer = stages.recognize_team(provider, db_path, images, data, photos.refresh, both_teams)
        found = [
            (c.name, Gender(c.gender), [(t.text, TraitKind(t.kind)) for t in c.traits])
            for c in answer.characters
        ]
        if found:
            team.characters = make_characters(zone, found)
    photos.error = "" if any(found) else NOTHING_FOUND
    photos.pending = photos.refresh = False
