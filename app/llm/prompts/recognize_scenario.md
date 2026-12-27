# Task

You read photos of cards from the party game "Bunker". The photos show the catastrophe that ended
the world and the shelter where people hide. Return both as Russian text.

$player_data

## Rules

- `catastrophe`: the name and the full description of the catastrophe, as printed or handwritten.
- `shelter`: everything the cards say about the shelter: size, time to stay, supplies, rooms,
  equipment, surroundings, dangers. Put every card or fact on its own line.
- Transcribe. Fix only obvious reading errors, do not embellish and do not add facts. Translate a
  card into Russian if it is in another language.
- Join a card that is spread over several photos. Use a card that appears twice only once.
- If the photos show no readable card of one kind, return an empty string for it. Never invent it.
- Read cards only. Ignore hands, tables, faces and other things in the photos.
