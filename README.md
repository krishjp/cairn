# Cairn: Trail Rankings

Cairn is a social platform for hikers to log hikes (by hand, with the phone recorder, from a GPX file or from Strava) and rank trails using a Bayesian ranking engine (TrueSkill model). It bridges the gap between variable GPS tracks and static "Canonical Routes" to create definitive leaderboards within social circles.

---

### Documentation
[Overview](README.md) • [Development Setup](DEVELOPMENT.md) • [Contributing](CONTRIBUTING.md) • [Specification](spec.md) • [User Flows](USER_FLOWS.md) • [Battery Test](BATTERY_TEST.md) • [Current Status](handoff.md)

---

## Technical Stack

*   **Frontend:** Expo / React Native (TypeScript) - Cross-platform (iOS, Android, Web)
*   **Backend:** FastAPI (Python 3.11)
*   **Database:** PostgreSQL 18 + PostGIS 3.6 (Geospatial indexing)
*   **ORM:** SQLModel (SQLAlchemy-based) + GeoAlchemy2
*   **Tunnels:** [Cloudflare Tunnel](DEVELOPMENT.md#production) (`cloudflared`) in production, and Dockerized ngrok for local webhook/OAuth testing
*   **Web Hosting:** Cloudflare Workers, or the production stack's own web container
*   **Integration (optional):** Strava API (OAuth2 + Webhooks)
*   **Map Data:** OpenStreetMap (OSM), from the Overpass API or a downloaded file, checked against USGS trail data
*   **Map Display:** MapLibre with OpenFreeMap tiles

## System Architecture

```mermaid
graph TD
    subgraph Ingestion
        A1[Logged by Hand]
        A2[Phone Recorder]
        A3[GPX Upload]
        A4[Strava, optional]
    end

    A1 --> B[FastAPI Backend]
    A2 --> B
    A3 --> B
    A4 --> B
    
    B --> C[Overpass API]
    B --> D[(PostgreSQL/PostGIS)]
    C --> D
    
    E[User Vote] --> B
    B --> F[Ranking Engine]
    F --> D
    
    D --> G[Leaderboards]
    subgraph Tiers
        G1[Personal]
        G2[Friends]
        G3[Global]
    end
    G --> G1
    G --> G2
    G --> G3
```

## Core Modules

### 1. Ingestion & Geometry Matching
Cairn automatically identifies which trail a user hiked by comparing their raw GPS stream against "Canonical Routes" seeded from OpenStreetMap.

*   **Matching Logic:** Implemented using `Shapely`. A hike matches a trail when at least 80% of it is within 20 meters of the trail and it covers the trail from end to end. A hike on part of a longer trail gets a suggested section, which can be ranked like a trail. One that went along several trails can be ranked on each.
*   **Automated Enrichment:** New trails are automatically enriched with descriptions from Wikipedia and credited photos of landmarks they pass from Wikimedia Commons.
*   **Named Routes:** A hiker can name a recorded or uploaded hike that is on no known trail. It becomes a trail once an admin approves it.
*   **Hike Recorder:** The phone app records in the background, without an account or a signal. It can be paused, carries on after the app is closed, and suggests trimming off a drive home. While recording it draws the walk on a map, and a hike started from a trail's page also shows the trail, how far is left and a warning when you stray.
*   **Photos:** Up to 10 on each review, and a profile picture. They are stored without location or camera data.
*   **Your Data:** People can export everything they gave Cairn, delete their account, and sign out every device.

### Adding a region
One command loads an area's trails from OpenStreetMap and everything else there is a source for: official trails, parks, descriptions, photos, towns, climbs, notices and closures. Back up first. It can be run again to finish, or to pick up map changes.

```bash
docker compose --env-file .env.production --profile tunnel exec backend \
  python -m app.load_region --park zion --dry-run
```

Drop `--dry-run` to load it. Use `--bbox` for an area that isn't named in `app/core/constants.py`, and `--map north-america/us/utah` to read a downloaded map file.

Outside the US there are no climbs (USGS), official trails (The National Map) or closures (National Park Service). Towns come from the public Nominatim server, which is for small jobs: don't load whole states with it.

### 2. Ranking Engine
Trails are ranked using a **TrueSkill Bayesian model** that handles sparse 1v1 comparisons with high efficiency. The system tracks both **Quality ($\mu$)** and **Uncertainty ($\sigma$)**.

*   **Pairwise Comparisons:** Users calibrate their list by comparing two trails. The system uses **Active Selection** to suggest pairs that drive convergence as fast as possible.
*   **Second Thoughts:** A hike can be ranked again at any time, and a trail hiked as often as you like.
*   **Buckets**: Hikes are labelled **Peak** (7.0 - 10.0), **Another Hike** (4.0 - 6.9) or **A Hill** (0.0 - 3.9) from your own score.

### 3. Social Feed & Engagement
The **Mountain Circle** feed aggregates hiking activities from the user and their followed friends, ordered by **recency of ranking/calibration**.

*   **Hike Detail Page**: A minimalist, dictionary-style overview for every trail, listing each of your own hikes of it.
*   **Privacy Isolation**: Strava notes and unranked activities are private by default; each ranking and review is shared with everyone or with friends only.

## UI & Design Philosophy

Cairn follows a premium **"Dictionary-Style"** aesthetic:
*   **Architectural Layouts:** Sharp lines and nature-inspired dark mode.
*   **Dual Viewports:** Seamlessly toggle between social feeds and personal rankings.
*   **Contextual Splash:** Loading screens that define the platform's philosophy.

---

**Ready to start?** Head over to the [**Development Guide**](DEVELOPMENT.md) to set up your local environment.
