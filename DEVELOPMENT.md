# Development Guide

This document covers the setup, installation, and internal tools for developing on Ometto.

## Setup and Installation

### 1. Configure Environment
Copy the `.env.example` file to `.env` and fill in your credentials:
```bash
cp .env.example .env
```

**Frontend Environment:**
Create a `.env` file in the `frontend` directory:
```bash
# frontend/.env
EXPO_PUBLIC_API_URL=https://your-ngrok-url.ngrok-free.dev
```

### 2. Start Services
Ensure Docker is running and execute:

```bash
docker compose up -d
docker compose exec backend alembic upgrade head
```

The database, the API and the ngrok dashboard listen on this machine only.
- **A phone on the same Wi-Fi:** set `BACKEND_BIND=0.0.0.0` in `.env`, and set `EXPO_PUBLIC_API_URL` to `http://<this machine's address>:8000`. Anyone on that network can then reach the API.
- **A public tunnel** (Strava webhooks, or a phone elsewhere): ngrok starts only when asked for, with `docker compose --profile tunnel up -d`. Stop it with `docker compose --profile tunnel rm -sf ngrok`.

> [!TIP]
> If you've just pulled changes that updated `backend/requirements.txt`, you should rebuild your backend image to install new dependencies:
> ```bash
> docker compose up -d --build
> ```

### 3. Database Migrations (Alembic)
Ometto uses Alembic for database migrations, providing a workflow similar to Django:

*   **Create a migration** (after changing `models.py`):
    ```bash
    docker compose exec backend alembic revision --autogenerate -m "description of change"
    ```
*   **Apply migrations**:
    ```bash
    docker compose exec backend alembic upgrade head
    ```
*   **Revert last migration** (only on a database you can throw away):
    ```bash
    docker compose exec backend alembic downgrade -1
    ```

> [!CAUTION]
> Never downgrade a database with real data: downgrading drops columns and tables. Restore a backup instead.

### Backups
```bash
scripts/backup.sh                                             # Saved in ~/cairn-backups
scripts/restore.sh ~/cairn-backups/cairn_db-backup-<time>.dump  # Replaces the database
```
`backup.sh` needs the `db` service running. It reports success only after reading the whole dump back, keeps the newest 14 it made, and makes each file readable by you alone. The files hold people's email addresses and GPS tracks, and stay on this machine, so copy them somewhere else too.

`restore.sh` asks you to type the database name, takes a safety backup (`*-prerestore-*`, never removed for you), loads the file into a new database and only then swaps it in. It stops the backend for the swap and starts it again. If the backup is from older code, run `docker compose exec backend alembic upgrade head` afterwards.

For another database or folder, set `CAIRN_DB` or `CAIRN_BACKUP_DIR`.

### 4. Seed Trail Data
Populate the database with trails from specific regions. This command automatically triggers automated enrichment (descriptions from Wikipedia and imagery from Wikimedia Commons):

```bash
# Seed and enrich a park (e.g., yosemite)
docker compose exec backend python -m app.seed_osm --park yosemite
# Others: rainier, zion, olympic, rocky-mountain, grand-canyon, southern-california

# Or seed a custom bounding box
docker compose exec backend python -m app.seed_osm --bbox "lat_min,lon_min,lat_max,lon_max"

# Or 13 Yosemite trails with named points and sections, without the network
docker compose exec backend python -m app.seed_osm --sample
```

To try the app with people in it, fill the database with demo data. This adds 76 trails and sections from 13 national and state parks and 24 made-up hikers who follow, rank and review them, without the network. It only runs with `ENVIRONMENT=development`:

```bash
docker compose exec backend python -m app.seed_demo
```

Trails with a photo show it from Wikimedia's servers, so that part needs a connection. `services/photos.py` finds photos for imported trails by matching Wikidata landmarks to the trail's line. About one in ten isn't a good header, so look through them after importing a park.

It prints four hikers to [sign in](#signing-in) as. Running it again starts the made-up hikers over, and leaves other accounts alone.

Besides hiking routes, this imports ordinary paths that have a name. Pieces with the same name close together become one trail, whose `osm_id` is minus the lowest way id. If OpenStreetMap's server is busy it tries three times, then imports nothing.

##### Without the server
The public server is often busy. To import without it, download a state's map first. It comes from [Geofabrik](https://download.geofabrik.de/), needs no account and is updated about once a day:

```bash
docker compose up -d --build backend  # Once, for the tools that read it
docker compose exec backend python -m app.get_map north-america/us/california
```

Imports and previews then read the file, if it has all of the area, and say so with its date. Otherwise they ask the server. Run the same command again for newer data: the old file stays until the new one is ready.

*   California is a 1.3 GB download, which needs about 2.7 GB of free disk space and Docker 3 GB of memory while it is prepared. The part that is kept, in `backend/map_data/`, is 0.4 GB. Git ignores it.
*   A trail that goes on in the next state is left out, and the import names it. A park that does is looked up on the server. If that doesn't answer, trails without a park in the file keep what they had.
*   The USGS's trails, and photos and descriptions, still come from their servers.

##### Look before you import
Add `--dry-run` to see what an import would change, without changing anything:

```bash
docker compose exec backend python -m app.seed_osm --park yosemite --dry-run
```

It fetches the same map data, runs the real import on a temporary copy of the trails, and prints what would be added, get another length, start at the other end, be renamed or be left out, with how many ratings and hikes each trail has. Add `--names` to list every trail. Hikers can use the site meanwhile: the real tables are only read for a moment, to copy them, and [the database refuses any other change](backend/app/services/preview.py). The map can change before the real import, which fetches it again.

##### Importing again
Seeding again is safe. It updates trails by `osm_id`, so they keep their ids, ratings and sections. If a trail's new line no longer passes one of its sections, the old line is kept and the log says so. A trail that starts at its far end is turned round, with its sections, places and climb, and the log lists those too.

Each trail is saved when it's done. If an import is stopped, by Ctrl+C, a restart of the database or a map service that is down, no trail is left half changed, and running the same command again does the rest. Only one import, `seed_demo` or `add_areas` runs at a time: a second one says so and does nothing. `add_elevation` can run beside them.

A trail whose end is a short walk from a named viewpoint or waterfall goes on to it, along the paths without a name that lead there. Only where that end is where people leave the trail for it: see `services/last_stretch.py`. Imports do this every time. For the trails that are in the database already, read the list first, then run `add_elevation` for their climb:

```bash
docker compose exec backend python -m app.add_last_stretches --dry-run
docker compose exec backend python -m app.add_last_stretches
```

A named peak, viewpoint or waterfall that only a path without a name leads to gets a trail of its own, named after it, from the nearest road or parking: see `services/place_trails.py`. A place only reached by way of another trail gets none, and can have a hike by that trail instead (below). Imports from a downloaded map file do this. For the areas imported already, read the list first, then run `add_full_hikes`, `add_places` and `add_elevation`:

```bash
docker compose exec backend python -m app.add_place_trails --dry-run
docker compose exec backend python -m app.add_place_trails
docker compose exec backend python -m app.add_place_trails --bbox 34.15,-118.1,34.4,-117.75
```

Some trails are past where cars can go, as when a road is closed after a washout. This notes how far it is to ride to them, along roads closed to motor vehicles and open to bikes. It shows next to the trail's distance, not in it. Check the list with `--dry-run` first:

```bash
docker compose exec backend python -m app.add_bike_ins
```

A named peak, viewpoint or waterfall that is more than about 300 ft (90 m) off a trail along a path without a name gets a hike of its own, such as "West Baldy via Baldy Bowl Trail": along the trail from where that is shortest, then the path. A walk of up to 2 km from a road or parking to the trail counts in the hike. A place can have up to three hikes, each over mostly other ground. The trail stays as it is. Nearer places are on the way, and search finds them by the trail. See `services/place_hikes.py`. Imports don't do this, so after an import or `add_place_trails`, read the list first, then run `add_places`, `add_sac_scale` and `add_elevation`:

```bash
docker compose exec backend python -m app.add_place_hikes --dry-run --area "Angeles National Forest"
docker compose exec backend python -m app.add_place_hikes --area "Angeles National Forest"
```

Trails that are closed to hikers, and tracks that are clearly [roads for vehicles](backend/app/services/trail_rules.py), aren't imported. One that is in the database already is never changed or removed for that: the log names it, and those that are partly closed, so that an admin can [add a notice](#trail-notices).

> [!IMPORTANT]
> Trails seeded before sections were added have wrong shapes and lengths. After running the migration, seed the same areas again to repair them.

Trail data is © OpenStreetMap contributors, under the [ODbL](https://www.openstreetmap.org/copyright). That includes `backend/app/sample_data/`, part of which the tests use. Anything that shows it to people needs that credit.

An import also fetches the USGS's trails for the area, which are in the public domain, to [compare them](backend/app/services/official.py) with ours. USGS asks to be credited. Lines from it end up in the same table as OpenStreetMap's, so treat the whole table as under the ODbL when sharing it.

#### Trail notices
Permits, closures and cautions show on a trail's page. To add the few in `backend/app/sample_data/trail_notices.json`, after importing their trails:

```bash
docker compose exec backend python -m app.load_notices
```

Each was read on the official page it links to, on its `checked_on` day. It finds trails by `osm_id`, with either sign, and part of the name. Running it again is safe: a trail that ever had a notice of that kind is left as it is, also if an admin ended it.

Admins manage them under **trail notices** in the profile menu. A notice that nobody has checked for 30 days is listed first there. A notice for a season, such as the Half Dome permit, has a first and last day and shows only between them. Half Dome's starts on March 1, when the first permit lottery opens. Afterwards it is listed as past its last day, so that an admin can set next year's.

The same can be done through the API, with a new `checked_on` only after reading the page again:

*   `GET /api/v1/admin/notices` lists them, those checked longest ago first.
*   `POST /api/v1/admin/trails/{id}/notices` adds one, with `kind` (`permit`, `closure` or `caution`), `text`, `source_url`, `checked_on` and optionally `start_on` and `end_on`.
*   `PUT /api/v1/admin/notices/{id}` replaces its fields, and `POST /api/v1/admin/notices/{id}/end` takes it down.
*   `POST /api/v1/admin/notices/{id}/checked` says that its page was read today and it still holds.

#### Closures from parks
Yosemite and Great Smoky Mountains publish which trails are closed. To ask them, and save suggestions for an admin to answer under **trail notices**:

```bash
docker compose exec backend alembic upgrade head  # Once, for the table
docker compose exec backend python -m app.check_closures
```

It makes three or four requests, needs no key and never changes a notice. Nothing runs it by itself yet: once a day is enough. Running it again is safe. If a park can't be read, it says so, changes nothing for that park and ends with status 1. What each park's data holds, and why Rocky Mountain's isn't used, is at the top of `services/park_closures.py`.

#### Parks
An import also stores the park or forest each trail is in. For trails that were there before, or when an admin has changed a trail's line, run:

```bash
docker compose exec backend python -m app.add_areas
```

It asks OpenStreetMap's server for the parks around each group of trails, 15 or so requests for a few hundred trails, and takes a few minutes when the server is busy. Each group is saved when it's done. Running it again is safe: it checks every trail again, and those it gets no answer for keep what they had. It counts the trails left without a park. The rules for that are at the top of `services/areas.py`.

#### Climb
Trail pages show how much a trail climbs once its heights are stored. After an import, or when an admin has changed a trail's line, run:

```bash
docker compose exec backend python -m app.add_elevation
```

It takes the height every 30 metres of each trail that has none or whose line has changed from the USGS's [3D Elevation Program](https://www.usgs.gov/3d-elevation-program), which needs no key. It downloads the program's files for the areas it needs into `backend/map_data/dem`, about 50 MB for each degree square, and keeps them. Where there's no file, it asks the program's service instead, which takes a few seconds to a minute per trail. Each one is saved when it's done, so it can be stopped and run again. If the USGS doesn't answer for three trails in a row, it stops.

*   Trails that the USGS doesn't have all of, such as most abroad, are left out. They are asked for again each time.
*   A trail whose line has changed shows no climb until this has run.
*   The numbers that turn heights into a climb are at the top of `services/elevation.py`. Raise `RECIPE` when changing them, so every trail is worked out again.
*   The data is in the public domain. USGS asks for the credit that `MapCredit` shows.

### 5. Trail Sections
A section is a `canonical_routes` row with a `parent_id` and its `start_m` and `end_m` along the parent, so it can be ranked, reviewed and bookmarked like a trail. A section can't have sections.

*   A hike matches a trail only if it covers all of it, and a section only if it covers that section. A hike on part of a trail gets a suggested section instead, cached in `section_suggestions` until the next seeding.
*   The tolerances are at the top of `services/sections.py`, and the overlap settings are in `core/config.py`.
*   Loops: a section can't cross the point where the loop's line starts, so such a hike gets no suggestion.
*   `GET /api/v1/routes/{id}/sections` also returns `line`, the trail simplified to at most 1,500 `[longitude, latitude, metres from the start]` points, which the map uses to choose a start and end.

---

### Loops

A popular loop that OpenStreetMap has no one entry for, such as up one trail and down another, can be added by hand. Give the start first, then points in the order walked (latitude,longitude), check the length with `--dry-run`, and get its climb afterwards. Where a trail has no mapped way within the detour limit between two points, add a point between them.

```bash
docker compose exec backend python -m app.add_loop "Name Loop" --via=34.1,-117.6 --via=34.2,-117.6 --via=34.2,-117.5 --dry-run
```

A trail called a loop that has a gap on the map is closed by `load_region`, or for every area with a downloaded map file by `close_loops`. It only adds a way back that is the only one, off the road and at most half as long as the trail. Imports keep it. `add_mapped_loops` adds loops that are mapped as hiking routes just outside the areas that were imported. Run both with `--dry-run` first to read the list, and pick from it with `--only` and the ids. Then run `add_areas`, `add_places` and `add_elevation`.

```bash
docker compose exec backend python -m app.close_loops --dry-run
docker compose exec backend python -m app.add_mapped_loops --dry-run
```

### Correcting trails

Imports take two spellings of a name for one trail (`services/trail_names.py`), and leave out single paths under 400 m. `correct_trails` does the same for the trails we have, and updates the shapes that their distances depend on after a change to the rules in `services/trail_line.py`. Back up first, and read its list before running it without `--dry-run`:

```bash
docker compose exec backend python -m app.correct_trails --dry-run --report corrections.md
docker compose exec backend python -m app.correct_trails --skip 123 456
docker compose exec backend python -m app.correct_trails --also 789
```

Of two entries of one trail, it hides the one that imports wouldn't go on with. Its hikes with their reviews and photos, ratings, comparisons, bookmarks and notices move to the one that stays, and links to it still work. It also puts the pieces of one trail together where one goes on from the other, as imports do now ("Stewart" and "Stewart Trail"), and takes the full hikes along to the new end. A piece under 800 m with up to 300 m between it and its trail is hidden, since there is no mapped path across. Run it before the next import, which would otherwise find the whole trail beside its old pieces, and `add_sac_scale` after it. It lists those it isn't sure about, such as a short piece that somebody hiked, and merges them only with `--also`. Running it again is safe.

### How hard a trail is

OpenStreetMap grades some paths by the scale of the Swiss Alpine Club (`sac_scale`), from `hiking` to `difficult_alpine_hiking`. Imports store how many metres of a trail are on each grade in `canonical_routes.sac_scale`, for difficulty ratings to use later. Nothing shows it yet, and no trail is left out for it. To add it to the trails we have, from the downloaded map files:

```bash
docker compose exec backend python -m app.add_sac_scale --dry-run
docker compose exec backend python -m app.add_sac_scale
```

About a quarter of the trails have a grade. An empty value means that the map has none, and not that the trail is easy. Trails outside the downloaded maps keep what they have.

### Searching by place

Search knows parks and states from the trails' own `area` and `region`, and towns from `app/data/towns.tsv.gz` (GeoNames, CC BY 4.0). A place's popular trails come first. Popularity is mostly how often a trail's Wikipedia article is read, plus Ometto's own ratings. Imports look the articles up; to do it for every trail, or only for those never looked up:

```bash
docker compose exec backend python -m app.add_article_views
docker compose exec backend python -m app.add_article_views --only-new
```

Wikipedia limits how fast it can be asked, so 20,000 trails take about an hour. The server keeps map tiles for up to an hour, and browsers and phones for 10 minutes more, so an import can take that long to show on the map of all trails. Searches find new trails at once.

Searches read `trail_search`, which has a row for each trail that is shown, with its names and places written plainly (no capitals, accents or punctuation) and indexed by trigrams. A trigger on `canonical_routes` keeps it up to date, so never write to it. `trail_words` has every word in it: a mistyped word is compared with those few thousand, and the index then finds the trails that have the likely ones. What is typed goes through `plain_words` in `services/trail_search.py`, which must agree with `plain_text` in the database. To change either, add a migration that replaces `plain_text` and fills both tables again.

Its `points` are the peaks, viewpoints, waterfalls and passes that `trail_points` has for the trail, so that "Top of the World" finds the trails that pass it. Triggers on `trail_points` keep them right. They come after trails with the words in their own name. Junctions and guideposts are left out, since those mostly have other trails' names.

### Trails that are hidden
Trails that their name or the map says are abandoned, unmaintained or closed for good aren't in search, trending or the leaderboard. Their pages, hikes and ratings stay. Imports hide new ones. `inactive_trails` hides those we have by name, and can hide or show any trail; one shown this way stays shown.

Imports also hide trails that are mostly made for something else: downhill and one-way bike lines, hard trails designated for bikes, ski runs, and service roads (`why_not_a_walk` in `services/trail_rules.py`). So are mapped routes that hold every path of a park, such as "Ohiopyle Hiking". They leave alone what the map says walkers may use, except by name, and trails with a photo, an article, a hike, a rating or a bookmark. `--bikes-and-skis` does the same for the trails we have, by the downloaded map files.

```bash
docker compose exec backend python -m app.inactive_trails --dry-run
docker compose exec backend python -m app.inactive_trails --bikes-and-skis --dry-run
docker compose exec backend python -m app.inactive_trails --hide 123
docker compose exec backend python -m app.inactive_trails --show 123
```

## Production
`docker-compose.prod.yml` runs the database, the backend, the website and, when asked, a [Cloudflare Tunnel](https://developers.cloudflare.com/tunnel/). It has its own containers and data, so it can run beside the development setup. Only the tunnel lets visitors in: no port is open to the network.

### Rehearse on your own machine
```bash
cp .env.production.example .env.production
```
In `.env.production`, switch to the second `COMPOSE_FILE` line, set `SITE_URL=http://localhost:8080`, and fill in `POSTGRES_PASSWORD` and `SECRET_KEY` with the commands shown there. Then:
```bash
docker compose --env-file .env.production up -d --build
```
The first build takes several minutes. The site is at http://localhost:8080, and every email it sends lands at http://localhost:8025. Everything else behaves as in production.

A new database has no trails. Add some with either of:
```bash
docker compose --env-file .env.production exec backend python -m app.seed_osm --sample
docker compose --env-file .env.production exec backend python -m app.seed_osm --park yosemite
```
`seed_demo` and the `wipe_` tools refuse to run in production.

To stop it, use `docker compose --env-file .env.production down`. That keeps the data; adding `-v` deletes it.

### On a server
1. Keep the first `COMPOSE_FILE` line, set `SITE_URL` to the site's `https://` address, and fill in the `SMTP_*` values.
2. In Cloudflare, create a tunnel, point its public hostname at `http://web:8080`, and put its token in `TUNNEL_TOKEN`.
3. Start it with `docker compose --env-file .env.production --profile tunnel up -d --build`.

**Website hosted somewhere else:** set `API_URL` to the API's own address, point the tunnel at `http://web:8081`, which serves the API and no pages, and build the website with `EXPO_PUBLIC_API_URL` set to `API_URL`.

To host those pages on Cloudflare, import the repository under **Workers & Pages** with root directory `frontend`, build command `npx expo export -p web --output-dir dist`, deploy command `npx wrangler deploy`, and `EXPO_PUBLIC_API_URL` and `EXPO_PUBLIC_SITE_URL` as build variables. `frontend/wrangler.jsonc` holds the site's addresses. Cloudflare then publishes the website on every merge to `main`. That doesn't update the server, so when a change needs both, update the server first.

Run the command from step 3 to update the server, after a backup. The database is brought up to date before the new backend starts. The site is briefly unavailable.

Building the website is the heaviest step. On a server with little memory, build the images elsewhere, for the same kind of processor.

### Backups
The backup scripts work on production when told to:
```bash
CAIRN_ENV_FILE=.env.production scripts/backup.sh
CAIRN_ENV_FILE=.env.production scripts/restore.sh ~/cairn-backups/cairn-backup-<time>.dump
```
Nothing runs them for you yet, and they save to the same machine. Schedule them with `cron` and copy the files elsewhere.

### The phone app
It needs the site's address when it is built: set `EXPO_PUBLIC_API_URL` to `SITE_URL`, or to `API_URL` if you set one. The website doesn't, since it calls the address it was loaded from.

---

## Useful Developer CLI Tools

### Wipe Rankings
Reset all comparison history and personal scores for testing:
```bash
docker compose exec backend python -m app.wipe_rankings
```
`app.wipe_db` drops every table. Both run only with `ENVIRONMENT=development` and ask for the database name first. Without a terminal, pass `--yes-really <name>`.

### Signing In
People sign in with a link or a six-digit code sent by email. Without `SMTP_HOST` in `.env`, the email is written to the backend log instead:
```bash
docker compose logs backend | grep -A3 "sign-in code"
```
To open links on a phone, set `PUBLIC_API_URL` to your ngrok URL.

App store reviewers can't read our email. Set `REVIEW_EMAIL` and `REVIEW_CODE` (six digits) and that one address is sent nothing and signs in with that code. The address need not exist. Make it hard to guess, since 10 wrong codes lock the code for a day, and never an admin's. Unset both to turn it off.

A code lasts 5 minutes and works only in the browser or app that asked for it. A link lasts 15. After 10 wrong codes in a day, an address can sign in only with the link. The limits are at the top of `services/email_login.py`.

[Production](#production) differs in a few ways:
- The backend refuses to start with a weak `SECRET_KEY`, `STRAVA_MOCK` or `exp://`.
- Email sign-in is unavailable without the `SMTP_*` values.
- Sign-in limits use the visitor's address from Cloudflare (`CLIENT_IP_HEADER`). With another proxy, change it, or everyone shares one limit.
- `/docs` is served only in development.

Strava is optional and is connected in **Settings**. Each way to sign in is a row in `auth_identities`.

#### Google and Apple
Each is offered once the server has all of its values, so the app needs no new build to turn one on or off. On iOS, Google shows only if Apple does too, as the App Store asks. `services/social_login.py` has the server's part, and `lib/socialLogin.ts` the app's.

The same email means the same account, whichever way someone comes in, if Google or Apple says that it has verified the address. One that isn't verified is ignored. Google answers only for Gmail and Workspace addresses. For any other, someone has to enter an emailed code once before it is connected. Apple can hide the address: that account is opened only with Apple.

**Google** ([Google Cloud console](https://console.cloud.google.com/auth/clients)): make an OAuth client of type *Web application*. It serves the phone app too. Add the redirect address `<API address>/api/v1/auth/google/callback`, and publish the consent screen, or only test users get in. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.

**Apple** ([developer account](https://developer.apple.com/account/resources)):
1. Turn on *Sign in with Apple* for the app's id, `com.krishjp.cairn`.
2. Make a key with *Sign in with Apple*. Set `APPLE_KEY_ID` to the key's id and `APPLE_TEAM_ID` to your team's. Set `APPLE_PRIVATE_KEY` to the text of the key's `.p8` file, in double quotes on one line with `\n` for the line breaks. This is enough for the iOS app.
3. For the website, make a *Services ID* grouped with the app's id, with the website's domain and the return address `<API address>/api/v1/auth/apple/callback`, which has to be `https`. Set `APPLE_SERVICES_ID`.

To try either one on your computer, set `PUBLIC_API_URL` to the address that you gave them, such as your ngrok URL. The server makes the return address from it.

**Apple's logo:** the button has to use Apple's own file, whose licence doesn't let it be shared, so it isn't in this repository. Without it, the button shows a stand-in, which App Review may reject. Get *Sign in with Apple Logo* from [Apple's design resources](https://developer.apple.com/design/resources/), open it and accept the licence. Then run this from the repository, before building the app:
```bash
echo "EXPO_PUBLIC_APPLE_LOGO=$(base64 -i '/Volumes/Logo-Sign-in-with-Apple/Sign in with Apple - Left Aligned/SVG/Logo - SIWA - Left-aligned - White - Medium.svg')" >> frontend/.env.local
```
For the website, add the same line to `.env.production` if your server builds it, or the same name and value as a build variable on Cloudflare.

The key is also used when an account is deleted, to end Apple's access, which Apple requires. So keep it while anyone signs in with Apple. Changing `SECRET_KEY` loses the stored tokens for that.

### Adding Hikes Without Strava
Every activity has a `source`: `manual` ("I hiked this", which has no track), `gpx` (an uploaded file, or a hike from the phone recorder) or `strava`.

### Mock Strava
Set `STRAVA_MOCK=true` in `.env` to develop without a Strava account or API subscription. "Sign in with Strava" then signs you in as `mockhiker` (or connects it to your account, from Settings), and **Settings > Strava Sync** pulls hikes along the first few trails in your database (seed some first), plus one on part of the longest trail and one that matches no trail.

Never turn this on in production: anyone could log in as the mock hiker.

### Mock Strava Webhooks
Simulate the end-to-end ingestion flow (creation + matching) without real Strava API calls:
```bash
# Mock a new hike for a user using an existing trail as geometry
docker compose exec backend python -m app.mock_webhook --username <USERNAME> --route "Mist Trail"
```

### User Management
Admins approve the routes hikers name, under **new routes** in the profile menu. Promote or demote users to admin status, then have them sign in again:
```bash
# Promote a user to admin
docker compose exec backend python -m app.manage_users --username <USERNAME> --admin

# Demote a user from admin
docker compose exec backend python -m app.manage_users --username <USERNAME> --no-admin
```

---

## Frontend Setup (Mobile & Web)
The app is built with Expo and can be run on iOS, Android, or Web.

```bash
cd frontend
npm install
npm run web  # For browser access
# OR
npx expo start  # Scan QR code with Expo Go on your phone
```

### Trail map
The map for choosing part of a trail uses MapLibre, with tiles from [OpenFreeMap](https://openfreemap.org). It needs no key or account, but has no uptime guarantee.

*   On phones it needs its own build of the app. In Expo Go the step says the map can't be shown, and the list and typed miles still work. Explore loads its map at once, so don't expect it to open in Expo Go.
*   Without a connection the trail and its places are still drawn, without the background. Phones also leave out the names on the map; the list under it has them.
*   Tiles must be credited to OpenMapTiles and OpenStreetMap. `TileCredit` does this.
*   Keep `maplibre-gl` on version 5. Version 6 is only published as ES modules, which Metro's web bundles can't load.

### Explore map

`/explore` shows every trail from `/routes/tiles/{z}/{x}/{y}`, on the website (`ExploreMap.web.tsx`) and in the phone app (`ExploreMap.tsx`). What both draw is in `lib/exploreStyle.ts`. Further out than `TRAILS_FROM`, about a few states across a phone, it asks the server for nothing. From there to `LINES_FROM` trails are dots, then lines. The list beside it is `/routes/in-view`, the popular trails that start in view. It opens where the visitor is, if they allow it. The map selector (`components/MapPicker.tsx`) changes the base map and layers. Satellite and Topo are from the USGS National Map, in detail for the US only. The browser or phone loads them directly from its servers. Admins can also turn on Imports, which outlines the areas in `imported_areas`. Each import adds its own; sample and demo trails don't. An import leaves out trails that go on past the end of the map file, so those can be missing from an area.

### Hike recorder
The recorder needs its own build of the app; Expo Go can't run it. See [BATTERY_TEST.md](BATTERY_TEST.md) for building it and measuring its battery use. Its tests need Node 22.18 or newer:

```bash
cd frontend && npm test
```

## API Documentation
Once the stack is running with `ENVIRONMENT=development`, interactive documentation is available at:
*   **Swagger UI:** http://localhost:8000/docs
*   **Ngrok Dashboard** (with the `tunnel` profile): http://localhost:4040
