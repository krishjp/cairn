# Ometto: Trail Rankings

Ometto is a social platform for hikers to log hikes (by hand, with the phone recorder, from a GPX file or from Strava) and rank trails using a Bayesian ranking engine (TrueSkill model). It bridges the gap between variable GPS tracks and static "Canonical Routes" to create definitive leaderboards within social circles.

---

### Documentation
[Overview](README.md) • [Development Setup](DEVELOPMENT.md) • [Contributing](CONTRIBUTING.md) • [Specification](spec.md) • [How Scores Work](RANKING.md) • [User Flows](USER_FLOWS.md) • [Battery Test](BATTERY_TEST.md) • [Test Environment](TESTING.md) • [Current Status](handoff.md)

---

## Technical Stack

*   **Frontend:** Expo / React Native (TypeScript) - Cross-platform (iOS, Android, Web)
*   **Backend:** FastAPI (Python 3.11)
*   **Database:** PostgreSQL 18 + PostGIS 3.6 (geospatial indexing), which also holds hikers' photos
*   **ORM:** SQLModel (SQLAlchemy-based) + GeoAlchemy2
*   **Tunnels:** [Cloudflare Tunnel](DEVELOPMENT.md#production) (`cloudflared`) in production, and Dockerized ngrok for local webhook/OAuth testing
*   **Web Hosting:** Cloudflare Workers, or the production stack's own Caddy container
*   **Email:** Any SMTP provider, for sign-in links and codes
*   **Integration (optional):** Strava API (OAuth2 + Webhooks)
*   **Map Data:** OpenStreetMap (OSM), from the Overpass API or a downloaded file, checked against USGS trail data
*   **Map Display:** MapLibre with OpenFreeMap tiles, and satellite and topo maps from the USGS National Map on Explore

## System Architecture

### Infrastructure
Production is the [`docker-compose.prod.yml`](docker-compose.prod.yml) stack. No port is open to the network: visitors come in through a Cloudflare Tunnel.

```mermaid
graph LR
    subgraph Clients
        P[Phone app<br/>iOS and Android]
        W[Web browser]
    end

    subgraph Cloudflare
        CW[Workers<br/>website files]
        CT[Tunnel endpoint<br/>API address]
    end

    subgraph Host[Docker host]
        T[tunnel<br/>cloudflared]
        WEB[web<br/>Caddy]
        API[backend<br/>FastAPI]
        M[migrate<br/>Alembic, runs once]
        DB[(db<br/>PostgreSQL + PostGIS)]
    end

    W -->|loads pages| CW
    W -->|API calls| CT
    P -->|API calls| CT
    T -->|outbound connection| CT
    T --> WEB
    WEB --> API
    API --> DB
    M --> DB
    API -->|sign-in email| SMTP[SMTP provider]
    P -->|map tiles| OFM[OpenFreeMap<br/>and USGS]
    W -->|map tiles| OFM
```

The website can instead be served by the `web` container itself, which then sits behind the same tunnel as the API: see [Production](DEVELOPMENT.md#production). Development runs `db` and `backend` from [`docker-compose.yml`](docker-compose.yml), with ngrok when a public address is needed.

### Data Flow
```mermaid
graph TD
    subgraph Hikes
        A1[Logged by hand]
        A2[Phone recorder]
        A3[GPX upload]
        A4[Strava, optional]
    end

    subgraph Sources[Trail data, loaded by command]
        S1[OpenStreetMap<br/>Overpass or Geofabrik]
        S2[USGS trails and heights]
        S3[Wikipedia and Wikimedia]
        S4[National Park Service closures]
    end

    A1 --> B[FastAPI backend]
    A2 --> B
    A3 --> B
    A4 --> B

    S1 --> I[Import commands]
    S2 --> I
    S3 --> I
    S4 --> I
    I --> D[(PostgreSQL + PostGIS)]

    B --> D
    R[Reviews and comparisons] --> B
    B --> F[Ranking engine]
    F --> D

    D --> G1[Personal rankings]
    D --> G2[Circle scores]
    D --> G3[Global scores]
```

## Core Modules

### 1. Ingestion & Geometry Matching
Ometto automatically identifies which trail a user hiked by comparing their raw GPS stream against "Canonical Routes" seeded from OpenStreetMap.

*   **Matching Logic:** Implemented using `Shapely`. A hike matches a trail when at least 80% of it is within 20 meters of the trail and it covers the trail from end to end. A hike on part of a longer trail gets a suggested section, which can be ranked like a trail. One that went along several trails can be ranked on each.
*   **Automated Enrichment:** New trails are automatically enriched with descriptions from Wikipedia and credited photos of landmarks they pass from Wikimedia Commons.
*   **Named Routes:** A hiker can name a recorded or uploaded hike that is on no known trail. It becomes a trail once an admin approves it.
*   **Hike Recorder:** The phone app records in the background, without an account or a signal. It can be paused, carries on after the app is closed, and suggests trimming off a drive home. While recording it draws the walk on a map, and a hike started from a trail's page also shows the trail, how far is left and a warning when you stray.
*   **Reading without a signal:** The phone shows the feed, rankings, trails and hikes as last seen.
*   **Reviewing without a signal:** Write it right after a hike. The phone sends it later, never over a newer review without asking, and then you rank it.
*   **Photos:** Up to 10 on each review, and a profile picture. They are stored without location or camera data. The phone keeps the small copies it has shown, so lists have them without a signal.
*   **Your Data:** People can export everything they gave Ometto, delete their account, and sign out every device.

### Adding a region
One command loads an area's trails from OpenStreetMap and everything else there is a source for: official trails, parks, descriptions, photos, towns, climbs, notices and closures. Back up first. It can be run again to finish, or to pick up map changes.

```bash
docker compose --env-file .env.production --profile tunnel exec backend \
  python -m app.load_region --park zion --dry-run
```

Drop `--dry-run` to load it. Use `--bbox` for an area that isn't named in `app/core/constants.py`, and `--map north-america/us/utah` to read a downloaded map file.

Outside the US there are no climbs (USGS), official trails (The National Map) or closures (National Park Service). Towns come from the public Nominatim server, which is for small jobs: don't load whole states with it.

### 2. Ranking Engine
[How scores work](RANKING.md) has the formulas, and what adding or deleting a review does.

Trails are ranked using a **TrueSkill Bayesian model** that handles sparse 1v1 comparisons with high efficiency. The system tracks both **Quality ($\mu$)** and **Uncertainty ($\sigma$)**.

*   **Reviews:** Each hike can have its own. A trail's score starts as the average of yours, and comparisons move it from there.
*   **Pairwise Comparisons:** Users calibrate their list by comparing two trails. The system uses **Active Selection** to suggest pairs that drive convergence as fast as possible.
*   **Second Thoughts:** A hike can be ranked again at any time, and a trail hiked as often as you like.
*   **Buckets**: Hikes are labelled **Peak** (7.0 - 10.0), **Another Hike** (4.0 - 6.9) or **A Hill** (0.0 - 3.9) from your own score.

### 3. Explore
Every trail on one map, on the website and in the phone app, with search beside it.

*   **Search:** By trail, park, state or town, also misspelled. "best hikes in zion" finds Zion's popular trails.
*   **Map:** Opens where you are, if you allow it, and lists the popular trails in view. It asks for nothing until it shows a few states or less. Standard, satellite or topo, with parks.

### 4. Social Feed & Engagement
The **Mountain Circle** feed aggregates hiking activities from the user and their followed friends, ordered by **recency of ranking/calibration**.

*   **Hike Detail Page**: A minimalist, dictionary-style overview for every trail, listing each of your own hikes of it.
*   **Privacy Isolation**: Strava notes and unranked activities are private by default; each ranking and review is shared with everyone or with friends only.

## UI & Design Philosophy

Ometto follows a premium **"Dictionary-Style"** aesthetic:
*   **Architectural Layouts:** Sharp lines and nature-inspired dark mode.
*   **Dual Viewports:** Seamlessly toggle between social feeds and personal rankings.
*   **One Bar:** Home, Explore and, in the app, Record, in the style of the bar on trails and reviews.
*   **Contextual Splash:** Loading screens that define the platform's philosophy.

---

**Ready to start?** Head over to the [**Development Guide**](DEVELOPMENT.md) to set up your local environment.
