"""Voices of the characters."""

from app.speech.voices import VOICES, assign_voices


def test_voices_match_the_gender_and_differ_within_a_bunker() -> None:
    main = {"a": "unknown", "b": "female", "c": "male", "d": "female", "e": "unknown"}
    reserve = {"f": "male", "g": "female", "h": "unknown"}

    voices = assign_voices([main, reserve])

    for bunker in (main, reserve):
        assert len({voices[c] for c in bunker}) == len(bunker)
        assert all(voices[c].gender == g for c, g in bunker.items() if g != "unknown")
    assert len(set(voices.values())) == 8


def test_voices_repeat_evenly_when_they_run_out() -> None:
    voices = assign_voices([{str(number): "male" for number in range(20)}])

    male = [v for v in VOICES if v.gender == "male"]
    uses = [list(voices.values()).count(v) for v in male]
    assert sum(uses) == 20 and max(uses) - min(uses) <= 1
