# Cairn: Trail Rankings

Cairn is a social platform for hikers to log hikes (by hand, from a GPX file or from Strava) and rank trails using a Bayesian ranking engine (TrueSkill model). It bridges the gap between variable GPS tracks and static "Canonical Routes" to create definitive leaderboards within social circles.

---

### Documentation
[Overview](README.md) • [Development Setup](DEVELOPMENT.md) • [Contributing](CONTRIBUTING.md)

---

## Technical Stack

*   **Frontend:** Expo / React Native (TypeScript) - Cross-platform (iOS, Android, Web)
*   **Backend:** FastAPI (Python 3.11)
*   **Database:** PostgreSQL 18 + PostGIS 3.6 (Geospatial indexing)
*   **ORM:** SQLModel (SQLAlchemy-based) + GeoAlchemy2
*   **Tunnels:** Dockerized ngrok for local webhook/OAuth testing
*   **Integration (optional):** Strava API (OAuth2 + Webhooks)
*   **Map Data:** OpenStreetMap (OSM) via Overpass API
*   **Map Display:** MapLibre with OpenFreeMap tiles

## System Architecture

```mermaid
graph TD
    subgraph Ingestion
        A1[Strava Webhook]
        A2[Hikebox Upload]
    end

    A1 --> B[FastAPI Backend]
    A2 --> B
    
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

*   **Matching Logic:** Implemented using `Shapely`. A hike matches a trail when at least 80% of it is within 20 meters of the trail and it covers the trail from end to end. A hike on part of a longer trail gets a suggested section, which can be ranked like a trail.
*   **Automated Enrichment:** New trails are automatically enriched with descriptions from Wikipedia and credited photos of landmarks they pass from Wikimedia Commons.
*   **Trail Promotion:** For activities with <80% match, users can "promote" their track to a new Canonical Route with automated geometry cleaning.
*   **Your Data:** People can export everything they gave Cairn, delete their account, and sign out every device.

### 2. Ranking Engine
Trails are ranked using a **TrueSkill Bayesian model** that handles sparse 1v1 comparisons with high efficiency. The system tracks both **Quality ($\mu$)** and **Uncertainty ($\sigma$)**.

*   **Pairwise Comparisons:** Users calibrate their list by comparing two trails. The system uses **Active Selection** to suggest pairs that drive convergence as fast as possible.
*   **Buckets**: Hikes are labelled **Peak** (7.0 - 10.0), **Another Hike** (4.0 - 6.9) or **A Hill** (0.0 - 3.9) from your own score.

### 3. Social Feed & Engagement
The **Mountain Circle** feed aggregates hiking activities from the user and their followed friends, ordered by **recency of ranking/calibration**.

*   **Hike Detail Page**: A minimalist, dictionary-style overview for every trail.
*   **Privacy Isolation**: Strava notes and unranked activities are private by default; users can create platform-native public reviews.

## UI & Design Philosophy

Cairn follows a premium **"Dictionary-Style"** aesthetic:
*   **Architectural Layouts:** Sharp lines and nature-inspired dark mode.
*   **Dual Viewports:** Seamlessly toggle between social feeds and personal rankings.
*   **Contextual Splash:** Loading screens that define the platform's philosophy.

---

**Ready to start?** Head over to the [**Development Guide**](DEVELOPMENT.md) to set up your local environment.
