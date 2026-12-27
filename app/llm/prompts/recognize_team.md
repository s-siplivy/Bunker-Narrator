# Task

You read photos of character cards from the party game "Bunker". All photos show people of one team.
Work out which people there are and which cards each of them has. Return them in Russian.

$player_data

## Which cards belong together

- One photo may show one card, all cards of one person, or the cards of several people. Cards of one
  person usually lie together in a row, a column or a pile, and one person rarely has two cards of
  the same category, such as two professions.
- `people_count` is the number of people in the team as the user typed it. Use it to split the
  cards. If it is null, work out the number yourself. If it clearly contradicts the photos, trust
  the photos.
- Use a card that appears in several photos only once.
- Return people in the order in which they appear.

## Fields

- `name`: the profession as one short Russian noun phrase in lower case, for example "хирург". Do
  not use personal names from the cards. If two people have the same profession, add a word that
  tells them apart and comes from their cards, for example "пожилой врач". If the profession is not
  readable, use another striking card, for example "любитель шахмат".
- `gender`: "male" or "female" only if a card states it, in words or with a symbol. Otherwise
  "unknown". Never guess it from the profession, the grammatical gender of a word, a hobby or a
  picture.
- `traits`: every card of the person, the profession included, one entry per card.
  - `text`: the category and the text of the card, for example "Профессия: хирург, стаж десять лет".
    Leave the category out if the card shows none. Keep all details that are printed. Do not
    embellish and do not add facts. Translate into Russian if needed.
  - `kind`: "item" for a thing that others can use when the person is gone, such as luggage, a tool,
    a weapon, medicine or an animal; "personal" for everything that belongs to the person, such as
    profession, age and gender, health, hobby, phobia, character, knowledge or a special ability.
- Skip a card that you cannot read. Never invent a person or a card.
- Read cards only. Ignore hands, tables, faces and other things in the photos.
