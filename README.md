# BunkerManager

A private web app for the card game "Bunker". After the players choose who enters the bunker, the
app reads photos of the cards, invents what happens next, rolls the dice and tells the story in
Russian, as an MP3 with voices and sound effects.

**Status: all features work.** The app has not been released on a Raspberry Pi yet, and the speed there
has not been measured.

## Play

1. The first start creates an admin. Under "Настройки" choose an LLM service, enter its API key and
   test the connection. "Демо" needs no key: it ignores the photos and gives canned answers.
2. "Новая игра": add photos of the cards (JPEG, PNG, WebP or HEIC), choose the tone and the length,
   start.
3. Check the recognised cards, correct them and start the story. It runs in the background; the page
   can be closed. If a stage fails, the page offers to continue from it, with the same dice rolls.
4. Listen to the MP3 on the page or download it. The text is below it.

## Settings

"Настройки" is for admins only:

- LLM service, models and keys, and the cache of recognised photos.
- Extra instructions for events, assessment and stories. Every stage uses those that are saved when it
  starts, so they also reach a game that is already running.
- Defaults of a new game: length and rules. Existing games keep their own values.
- Users. The games of a deleted user go to the admin who deletes the account. Nobody can delete their
  own account, so an admin always remains.
- History of all games with their size on disk.

Games are kept until somebody deletes them; users can delete their own at the bottom of the game's
page. The files go as soon as the background worker has finished its current stage.

## Voice

The speech engine is [Silero](https://github.com/snakers4/silero-models), model `v5_6_ru`. Its licence
allows non-commercial use only. The model (148 MB) is not part of the image: the app downloads it into
`models/` of the data directory on the first start and checks its SHA-256 every time before it loads
it. Without internet everything but the MP3 works, and the MP3 can be made later from the page.

Making an MP3 takes up to about 850 MB of memory for the whole app; afterwards the model is unloaded. To
measure speed and memory on the Raspberry Pi:

```sh
cd ~/bunker
docker compose exec bunker python -m app.benchmark_speech              # --threads 2 to compare
```

"Work per audio second" below 0.5 means that a 10-minute story takes less than 5 minutes. If more
threads help a lot, raise `THREADS` in `app/speech/silero.py`. Locally:
`.venv\Scripts\python -m app.benchmark_speech`.

## Requirements

- PC: Windows with PowerShell 5.1, Python 3.13 or newer, git. Docker Desktop to build images.
- Server: Raspberry Pi 5 with a 64-bit OS, Docker with the compose plugin, 2 GB of free disk space
  and 1 GB of free memory.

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

1. Copy `.env.example` to `.env` and set `BUNKER_IMAGE`, for example `yourname/bunker-manager`.
2. Start Docker Desktop and run `docker login` once.
3. Commit your changes, then:

```powershell
.\publish.ps1 -Version 0.1.0 -DryRun   # checks and CI, prints the docker command
.\publish.ps1 -Version 0.1.0           # builds linux/arm64, pushes 0.1.0 and latest
```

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
nano .env              # set BUNKER_IMAGE; change BUNKER_PORT if 8080 is taken
docker login           # only if the Docker Hub repository is private
docker compose up -d
docker compose ps      # wait for "healthy"
```

Open `http://<pi-address>:8080` and create the admin right away: until then, anybody on the network
can do it.

The app encrypts saved API keys with `BUNKER_SECRET_KEY`, or with a key that it creates in the data
volume when the variable is empty. If that key changes, everybody has to log in again and the API
keys have to be entered again.

## Forgotten password

On the Pi, with the user name (leave it out to list the users):

```sh
cd ~/bunker
docker compose exec bunker python -m app.reset_password NAME
```

Locally: `.venv\Scripts\python -m app.reset_password NAME`. The user's old logins stop working.

## Update

Publish a new version from the PC, then on the Pi:

```sh
cd ~/bunker
docker compose pull
docker compose up -d
```

To pin or roll back a version, set `BUNKER_TAG` in `.env` and run the same two commands. Data stays
in the `bunker-data` volume.
