# Study Cockpit

[![CI](https://github.com/robynumberone/study-cockpit/actions/workflows/ci.yml/badge.svg)](https://github.com/robynumberone/study-cockpit/actions/workflows/ci.yml)

One page for my studies: this week's timetable, upcoming deadlines with a countdown and open to-dos, plus reminders on my phone. I keep maintaining everything in Notion. To-dos can be ticked off on the page, which is saved in Notion too.

**Stack:** Python 3.14, FastAPI, SQLAlchemy, Alembic, PostgreSQL 18, Notion API, iCalendar, ntfy, Docker Compose, GitHub Actions.

## Architecture

```mermaid
flowchart LR
  notion[Notion] <--> sync
  calendar[University calendar] --> sync
  subgraph server [Home server]
    sync[Sync process] -->|Notion every 5 min, calendar hourly| db[(PostgreSQL)] --> web[FastAPI]
  end
  sync -->|reminders| ntfy[ntfy] --> phone[Phone]
  web --> browser[Browser via Tailscale]
```

## Design decisions

- **Local copy instead of live requests.** The page is fast and keeps showing the last data when Notion or the calendar is unavailable. It names the source that is out of date.
- **Separate processes.** Only the sync container gets the credentials. The web container can't leak what it doesn't have.
- **No login, but not public.** The page binds to the server's Tailscale address and only answers to known host names, which also stops DNS rebinding.
- **Secrets stay out of the logs.** The calendar address works like a password, so error messages never contain addresses.
- **Ticking off works offline.** The page stores the change, the sync process saves it in Notion within seconds and retries if Notion is unavailable. Until then it takes precedence over synced data.
- **Every reminder is sent once.** Failed messages are retried, moved deadlines start over.

## Try it

Requires Docker. The demo mode uses invented data and needs no accounts.

```bash
cp .env.example .env   # then change the password
export COMPOSE_FILE=compose.yaml:compose.dev.yaml
docker compose build
docker compose run --rm migrate
docker compose up -d
```

Open http://localhost:8010. To run the tests with [uv](https://docs.astral.sh/uv/):

```bash
docker compose up -d --wait test-db
uv run pytest
```

## Use your own data

The settings are described in [.env.example](.env.example). The property names in [app/sources/notion.py](app/sources/notion.py) match my databases and need to be adapted to yours.

## Install on a server

Requires Docker and Tailscale:

```bash
git clone https://github.com/robynumberone/study-cockpit.git
cd study-cockpit
sudo ./deploy/install.sh ghcr.io/robynumberone/study-cockpit
```

A systemd timer then checks for a new image every minute. If a new version does not become healthy, the previous one is started again.
