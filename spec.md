# Project "Cairn" (Beli for Hikes) - Technical Specification

## 1. Project Vision
A social platform for hikers to connect, track activity via Strava or custom hardware, and rank trails using a Bayesian ranking engine (TrueSkill model). The system bridges the gap between variable GPS tracks and static "Canonical Routes" using a **Staging Area** workflow where users manually verify and promote activities to definitive trail matches.

## 2. Technical Stack
- **Frontend:** React Native (Expo) for cross-platform mobile access and Bluetooth/Map integration.
- **Backend:** FastAPI (Python) - chosen for superior geospatial libraries (`Shapely`, `GeoPandas`, `MovingPandas`).
- **Database:** PostgreSQL with **PostGIS** extension for spatial indexing and geometry comparisons.
- **Data Ingestion:** Manual logs, GPX uploads and, optionally, the Strava API (OAuth2 + Webhooks).
- **Map Data:** OpenStreetMap (OSM) via Overpass API.
- **Map Display:** MapLibre with OpenFreeMap tiles.

## 3. Core Modules & Logic

### A. The Staging Area (Activity Lifecycle)
Raw activities from Strava or hardware enter a "Staging Area" before appearing in the social circle.
- **Unmatched Activity**: Raw GPS track without a canonical association.
- **Promotion Modal**: Dictionary-style search interface where users select the correct trail from the database.
- **Manual Matching**: User confirms the link between GPS track and `Canonical Route`.
- **Ranking Prompt**: Once matched, the user is prompted to rank the trail against their previous hikes.

### B. The Canonical Route Engine (Source of Truth)
Unlike restaurants, hikes are lines, not points.
- **Database Schema:** `canonical_routes` table with `geometry` column (GEOMETRY type).
- **Seeding:** Use Overpass API to pull `route=hiking` relations from OSM, and the ordinary paths with a name, joined into one trail per name.
- **Auto-Matching (Heuristic):** The system attempts to suggest a match based on geospatial overlap (>80%) in both directions: the hike lies on the trail, and covers it from end to end. A hike that covers a whole trail but also other paths is offered that trail if at least half of the hike is on it. The **User Match** is the final authority.
- **Several trails:** A hiker can pick more than one of the trails a recording went along. Each gets its own rating, and hiding or deleting the hike takes them all along.
- **Named routes:** A hiker can name a GPX or recorded hike that isn't on a known trail. Only they and admins see it until an admin approves it, perhaps under a changed name. The first and last 200 m are left off. Strava hikes can't be named, since others may not be shown Strava data.
- **Sections:** Part of a trail, stored as a canonical route with a parent and a start and end in metres along it, so it is ranked like any trail. One level deep. A hike on part of a trail gets a suggested section, named from the trailheads, passes, peaks, viewpoints and junctions there.

### C. The Ranking Engine (The "Beli" Logic)
- **Algorithm:** **TrueSkill Bayesian Inference**.
- **Metrics:** Tracks Quality ($\mu$) and Uncertainty ($\sigma$) for every trail.
- **Buckets**: Labelled from the hiker's own score, with the ranges the bucket screen shows: **Peak (7.0 - 10.0)**, **Another Hike (4.0 - 6.9)** and **A Hill (0.0 - 3.9)**.
- **Active Selection**: Calibration is driven by match quality, prioritizing comparisons between trails with similar scores and high uncertainty to maximize information gain.
- **Choices hold**: A hike always scores above those it was chosen over and below those chosen over it. Pairs whose order is already settled aren't asked.
- **Public lists**: Trails with at least **3 ratings** come before the rest, so one person's favourite can't top them.
- **Metric:** Human-readable **1.00 - 10.00 scale**.
- **Calibration Phase**: Users must rank **5 trails** before they see any scores. The public trending list on the welcome screen is the exception.
- **Hidden hikes**: A rating and its review count and show only while its hiker has a hike on that trail that isn't hidden.
- **Public averages**: A private hiker's rating counts in a trail's public average only when the trail has at least **3 ratings**. With fewer, the average and count use public hikers only, and with none there is no score. Circle scores include every followed hiker.
- **Changing a rating**: From the trail page or My Rankings, or by logging the trail again, the hiker can rank it again. The choices about that trail start over, and a new bucket resets the score. They can also keep the rating and change only the comment. Every hike on a trail is kept. The feed shows each hiker's trail once, and comparison votes don't reorder it.
- **Workflow:**
    - User promotes an activity to a Canonical Route.
    - UI presents: "Which was better: [New Hike] or [Previous Hike]?"
    - Database updates $\mu$ and $\sigma$ values.

### E. Immersive Trail Discovery
- **Route Detail Page**: Rich dictionary-inspired view for every trail.
- **Trail Photos**: The trail page's header shows free photos of landmarks the trail passes, from Wikidata and Wikimedia Commons, each with its author and licence. A trail without one has no photo space.
- **Consensus Rankings**: Displays Personal, Mountain Circle Average, and Global Consensus scores.
- **Social Proof**: Toggleable reviews between friends and the global community.
- **Automated Content**: Automatic Wikipedia summary fetching and Wikimedia Commons photo population during seeding.

## 4. Security & Identity
- **JWT-Based Session Management**: All endpoints require a valid JWT bearer token. Identity is resolved server-side from the token, eliminating IDOR vulnerabilities.
- **Privacy Controls**: Strava notes and unranked activities are treated as private logs. Public "Reviews" are explicitly created by users during the calibration/ranking process.

## 4. Database Schema (Current)
```sql
CREATE TABLE users (
    id UUID PRIMARY KEY,
    display_name TEXT,
    is_admin BOOLEAN DEFAULT FALSE,
    is_private BOOLEAN DEFAULT FALSE
);

CREATE TABLE canonical_routes (
    id SERIAL PRIMARY KEY,
    osm_id BIGINT UNIQUE,
    name TEXT,
    geometry GEOMETRY(LineString, 4326),
    description TEXT,
    images JSONB, -- Array of photos: url, credit, license, source, name
    rating_score FLOAT, -- Unused: public averages are worked out from user_route_ratings
    rating_mu FLOAT, -- Bayesian Mean
    rating_sigma FLOAT, -- Bayesian Uncertainty
    aliases TEXT, -- Other names, one per line
    length_m FLOAT,
    parent_id INT REFERENCES canonical_routes(id), -- Set only for sections, with start_m and end_m
    start_m FLOAT,
    end_m FLOAT
);

-- Named places along a trail, replaced on every seeding
CREATE TABLE trail_points (
    id SERIAL PRIMARY KEY,
    route_id INT REFERENCES canonical_routes(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL, -- trailhead, pass, peak, waterfall, viewpoint, guidepost or junction
    distance_m FLOAT NOT NULL
);

-- The part of a trail an unmatched hike covers. No route_id: checked, nothing found
CREATE TABLE section_suggestions (
    activity_id UUID PRIMARY KEY REFERENCES activities(id) ON DELETE CASCADE,
    route_id INT REFERENCES canonical_routes(id) ON DELETE CASCADE,
    start_m FLOAT,
    end_m FLOAT
);

CREATE TABLE activities (
    id UUID PRIMARY KEY,
    user_id UUID REFERENCES users(id),
    strava_activity_id BIGINT,
    source TEXT NOT NULL DEFAULT 'strava', -- manual, gpx or strava; only manual may have no raw_polyline
    raw_polyline GEOMETRY(LineString, 4326),
    canonical_route_id INT REFERENCES canonical_routes(id),
    is_ignored BOOLEAN DEFAULT FALSE,
    match_confidence FLOAT
);

CREATE TABLE user_route_ratings (
    user_id UUID,
    canonical_route_id INT,
    rating_score FLOAT,
    rating_mu FLOAT,
    rating_sigma FLOAT,
    public_comment TEXT,
    last_ranked_at TIMESTAMP DEFAULT now(),
    PRIMARY KEY (user_id, canonical_route_id)
);
```

## 5. Development Roadmap

### Phase 1: Ingestion Infrastructure (Complete)
- [x] Set up FastAPI project structure with PostgreSQL/PostGIS connection.
- [x] Implement Strava OAuth2 flow and Webhook validation.
- [x] Create utility to convert Strava Polylines to PostGIS LineStrings.
- [x] **New:** Build `mock_webhook.py` framework to simulate end-to-end ingestion without Strava API dependency.

### Phase 2: Geometry Matching & Seeding (Complete)
- [x] Build script to seed `canonical_routes` from OSM Overpass API.
- [x] Implement Map Matching logic using overlap calculation.

### Phase 3: The Staging Area & Matching UI (Complete)
- [x] Build "My Rankings" staging area logic.
- [x] Implement "Promote to Trail" search and manual matching endpoint.
*   [x] Add "Hide/Ignore" functionality for clean activity feeds.

### Phase 4: Ranking & Social Discovery (Active)
- [x] Implement TrueSkill Bayesian engine with $\mu$ and $\sigma$ updates.
- [x] Implement score-based bucket labels.
- [x] **New:** Automated Test Suite expanded to 20 integration tests covering authentication and webhook flows.
- [x] Build "Recently Ranked" Social Feed with outer-join ordering.
- [x] Implement Immersive Trail Detail page with Banner Overlap design.
- [x] Integrate Wikimedia Commons API for automated photo galleries.
- [ ] Build global leaderboard visualization with Mountain Circle graph.
- [ ] Add Activity Detail view with PostGIS-rendered maps.
