# Bunker-Narrator

A private web app for the card game "Bunker". After the players choose who enters the bunker, the
app reads photos of the cards, invents what happens next, rolls the dice and tells the story in
Russian, as an MP3 with voices and sound effects.

**Status: built, not yet run on the Pi.** All features work on the PC, and the `linux/arm64` image was
tested there under emulation. Not tried yet: the speed on a real Raspberry Pi, and real LLM services.

## Play

1. The first start creates an admin. Under "Настройки" choose an LLM service, enter its API key and
   press "Сохранить и проверить связь". "Демо" needs no key: it ignores the photos and gives canned
   answers.
2. "Новая игра": add photos of the cards (JPEG, PNG, WebP or HEIC), choose the tone and the length,
   start.
3. Check the recognised cards, correct them and start the story. It runs in the background; the page
   can be closed. If a stage fails, the page offers to continue from it, with the same dice rolls.
4. Listen to the MP3 on the page or download it. The text is below it. "Итоги" tells who survived and
   how it ended; it is closed, so nobody sees the end by accident.
   "Скачать страницу" saves the results as one HTML file with the MP3 inside. It works offline and can
   be sent to people who have no access to the app; photos, costs and user names are not in it.

## How an event is decided

The LLM rates every card, thing and earlier result that matters for an event; code adds the ratings
to the base chance and rolls from 1 to 100. An effect of 3 points or less does not count.

- A critical success brings a reward: a thing for the bunker or a skill for one person.
- A failure costs the bunker a life and leaves lasting damage that makes later events harder. In a
  critical failure somebody can also die.
- With the default rules the main bunker survives about 9 of 10 games with a strong team, 2 of 3 with
  an average one and 1 of 3 with a weak one. The reserve bunker has a harder time.

## Settings

"Настройки" is for admins only:

- "Нейросеть": LLM service, models and keys, the prices of the models per million tokens, and the
  cache of recognised photos. Photos, events and card assessment may each use another, cheaper model
  of the service; by default Claude reads photos with Haiku 5.5 and invents events with Sonnet 5.6.
  The page of a game shows its tokens and what they cost by these prices.
- Extra instructions for events, assessment and stories. Every stage uses those that are saved when it
  starts, so they also reach a game that is already running.
- "Ударения": words that the voice stresses wrongly, one per line, with "+" before the stressed vowel
  ("кл+апан"). They count from the next recording on. "Озвучить заново" on the page of a finished
  game makes a new MP3 with them, without the LLM. The previous one stays available at its address
  until the next recording, for those who are still listening to it.
- "Правила игры", the defaults of a new game: length and rules. Existing games keep their own values.
- Users. Only admins change passwords. The games of a deleted user go to the admin who deletes the
  account. Nobody can delete their own account, so an admin always remains.
- "Все игры": all games with their size on disk.

Games are kept until somebody deletes them; users can delete their own at the bottom of the game's
page. The files go as soon as the background worker has finished its current stage.

## Voice

The speech engine is [Silero](https://github.com/snakers4/silero-models), model `v5_6_ru`. Its licence
allows non-commercial use only. The model (148 MB) is not part of the image: the app downloads it into
`models/` of the data directory on the first start and checks its SHA-256 every time before it loads
it. Without internet everything but the MP3 works, and the MP3 can be made later from the page.

Word stress comes from four places, the first one wins: the list under "Ударения", "+" in the text
(the LLM marks words whose stress depends on the meaning), the words that Silero is known to get wrong
(`app/speech/stress.py`), and Silero itself. So words with two valid stresses do not belong on the
list. Some words with several meanings can still be read wrong.

Making an MP3 takes up to about 900 MB of memory for the whole app. Afterwards the model is
unloaded, and about 470 MB stay in use until the next restart.
To measure speed and memory, see "First run on the Raspberry Pi"; locally:
`.venv\Scripts\python -m app.benchmark_speech`.

## Requirements

- PC: Windows with PowerShell 5.1, Python 3.13 or newer, git. Docker Desktop to build images.
- Server: Raspberry Pi 5 with a 64-bit OS, Docker with the compose plugin, 3 GB of free disk space
  (the image takes 1.2 GB, twice that during an update) and 1 GB of free memory.

The app is served over plain HTTP, for a home LAN or Tailscale only. Do not expose it to the internet.

## Run locally

```powershell
.\dev.ps1              # http://localhost:8000
.\dev.ps1 -Port 8001
```

The first run creates `.venv` and installs the dependencies. If PowerShell blocks the script, use
`powershell -ExecutionPolicy Bypass -File .\dev.ps1`.

The first page asks you to create the admin. Data is kept in `data/`; set `BUNKER_DATA_DIR` to use
another directory. Variables can also be set in `.env` in the repository root.

## Tests and CI

```powershell
.\test.ps1             # tests only; extra arguments go to pytest
.\ci.ps1               # ruff check, ruff format check, tests
.\ci.ps1 -Docker       # the same, then a local image build
```

The tests use a stand-in for the voice. To include the real model, set `BUNKER_TEST_MODELS` to the
directory that holds it, for example `data\models`.

There is no hosted CI: run `.\ci.ps1` before you push.

## Publish

Once:

1. Copy `.env.example` to `.env` and set `BUNKER_IMAGE`, for example `yourname/bunker-narrator`.
   If the repository holds other apps too, also set `BUNKER_TAG_PREFIX`, for example
   `bunker-narrator`: the tags are then `bunker-narrator-0.1.0` and `bunker-narrator` instead of
   `0.1.0` and `latest`.
2. Create that repository on Docker Hub. Make it private if the code should stay private: a push to
   a name that does not exist usually creates a public one.
3. Start Docker Desktop and run `docker login`.

For every version, commit your changes, then:

```powershell
.\publish.ps1 -Version 0.1.0 -DryRun   # checks and CI, prints the docker command
.\publish.ps1 -Version 0.1.0           # builds linux/arm64, pushes 0.1.0 and latest
```

Use a new number every time, so that you can go back to an old version. A release is always built
from scratch, without cached layers, to include the latest security updates of Python and the
libraries. That makes it slow; publish now and then even without changes of your own.

## Deploy on the Raspberry Pi

Copy the two templates from the PC (replace `pi@raspberrypi` with your user and host):

```powershell
ssh pi@raspberrypi "mkdir -p ~/bunker"
scp compose.example.yml pi@raspberrypi:bunker/compose.yml
scp .env.example pi@raspberrypi:bunker/.env
```

Then on the Pi:

```sh
cd ~/bunker
nano .env              # set BUNKER_IMAGE, and BUNKER_TAG=<prefix> if you publish with a prefix;
                       # change BUNKER_PORT if 8080 is taken
docker login           # only if the Docker Hub repository is private
docker compose up -d
docker compose ps      # wait for "healthy", usually less than a minute
```

Open `http://<pi-address>:8080` and create the admin right away: until then, anybody on the network
can do it.

The app starts again by itself after a reboot, as long as Docker does (`systemctl is-enabled docker`
says "enabled") and you did not stop it with `docker compose stop`.

The app encrypts saved API keys with `BUNKER_SECRET_KEY`, or with a key that it creates in the data
volume when the variable is empty. If that key changes, everybody has to log in again and the API
keys have to be entered again.

## First run on the Raspberry Pi

1. The voice model is downloaded in the background after the first start. This shows
   "the voice model is ready" when it is there:

   ```sh
   docker compose logs bunker | grep voice
   ```

2. Measure the voice, about a minute or two:

   ```sh
   docker compose exec bunker python -m app.benchmark_speech
   ```

   "Work per audio second" below 0.5 is fine: a 10-minute story takes less than 5 minutes. If it is
   higher, compare with `--threads 2` and `--threads 4` at the end of the command. If that helps a
   lot, raise `THREADS` in `app/speech/silero.py` and publish a new version.
3. In "Настройки" choose the LLM service, enter its key and press "Сохранить и проверить
   связь".
4. Play a short game first: a few photos taken with the phone, length "Короткая", and under
   "Настройки игры" 1 or 2 events per bunker. It shows whether the cards are read well, how the voices
   sound and what a game costs: its page shows the tokens and an estimated price. The bill of the
   LLM service is the exact one.

If something fails, the page says what; the details are in `docker compose logs --tail 100 bunker`.

## Forgotten password

On the Pi, with the user name (leave it out to list the users):

```sh
cd ~/bunker
docker compose exec bunker python -m app.reset_password NAME
```

Locally: `.venv\Scripts\python -m app.reset_password NAME`. The user's old logins stop working.

## Update and roll back

Make a backup (see below), publish a new version from the PC, then on the Pi:

```sh
cd ~/bunker
docker compose pull
docker compose up -d
docker image prune -f  # removes the old image; every one takes 1.2 GB
```

A game that is being made goes on after the restart. Data stays in the `bunker-data` volume. If
`compose.example.yml` has changed, copy it to the Pi again as well.

To go back, set `BUNKER_TAG=0.1.0` (the version you want, with the prefix if you use one) in `.env`
and run `docker compose up -d`. If the old version does not work with the newer data, restore the
backup. Set `BUNKER_TAG` to `latest`, or to the prefix alone, to follow the updates again.

## Back up and restore

On the Pi. The app is stopped for a moment, so that the copy is consistent:

```sh
cd ~/bunker
docker compose stop
(umask 077; docker compose run --rm -T bunker tar -C /data --exclude=./models -czf - . > backup-$(date +%F).tar.gz)
docker compose start
```

The file holds the games, the users and the API keys together with the key that decrypts them, so
keep it private. It does not hold the voice model, which is downloaded again when needed, or `.env`.
Copy it to the PC, outside the repository:

```powershell
scp "pi@raspberrypi:bunker/backup-*.tar.gz" $HOME\Documents
```

To restore, on the same Pi or on a new one that has `compose.yml` and `.env` (this replaces all current
data):

```sh
cd ~/bunker
docker compose stop
docker compose run --rm -T bunker sh -c 'rm -rf /data/bunker.db* /data/secret.key /data/sessions && tar -C /data -xzf -' < backup-2026-12-31.tar.gz
docker compose up -d
```

`docker compose down` keeps the data; `docker compose down -v` deletes it.

## Licence

[Apache License 2.0](LICENSE). You may use, change and share the code, also commercially, as long as
you keep the licence and the [NOTICE](NOTICE) file, which names the original source, and mark the files
you changed.

Libraries, tools and the voice model keep their own licences, see
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md). Two of them matter if you pass the app on: the voice
model is for non-commercial use only, and a built Docker image contains GPL and LGPL libraries.
