# Project "Ometto" (Beli for Hikes) - Technical Specification

## 1. Project Vision
A social platform for hikers to connect, log hikes by hand, with the phone recorder, from GPX files or from Strava, and rank trails using a Bayesian ranking engine (TrueSkill model). The system bridges the gap between variable GPS tracks and static "Canonical Routes" by matching tracks to trails, with a **Staging Area** where hikers settle whatever wasn't matched for certain.

## 2. Technical Stack
- **Frontend:** React Native (Expo) for iOS, Android and the web.
- **Backend:** FastAPI (Python) - chosen for its geospatial libraries (`Shapely`, `pyproj`).
- **Database:** PostgreSQL with **PostGIS** extension for spatial indexing and geometry comparisons.
- **Data Ingestion:** Manual logs, the phone recorder, GPX uploads and, optionally, the Strava API (OAuth2 + Webhooks).
- **Adding without a connection:** A finished hike that can't be sent waits on the phone, and is added by itself the next time Ometto can be reached with the app open.
- **Map Data:** OpenStreetMap (OSM) via Overpass API or a [Geofabrik](https://download.geofabrik.de/) file, checked against the USGS National Digital Trails data. Heights from the USGS 3D Elevation Program.
- **Map Display:** MapLibre with OpenFreeMap tiles. Explore also has satellite and topo maps from the USGS National Map.

## 3. Core Modules & Logic

### A. The Staging Area (Activity Lifecycle)
A recorded, uploaded or synced hike that covers a whole trail is matched to it. The rest wait under "unranked" in My Rankings, and nobody else sees them.
- **Unmatched Activity**: Raw GPS track without a canonical association.
- **Suggestions**: The part of a trail the hike covers, to accept, change or decline, and the trails it went along.
- **Manual Matching**: The hiker can also search for the trail.
- **Ranking Prompt**: Once matched, the user is prompted to rank the trail against their previous hikes.

### B. The Canonical Route Engine (Source of Truth)
Unlike restaurants, hikes are lines, not points.
- **Database Schema:** `canonical_routes` table with `geometry` column (GEOMETRY type).
- **Seeding:** Use Overpass API to pull `route=hiking` relations from OSM, and the ordinary paths with a name, joined into one trail per name. A trail that OSM had as a single path, and now has as part of a hiking route of the same name, takes on the whole route and keeps its hikes and ratings. OSM names only the last part of some hikes, such as Angels Landing above Scout Lookout. After an import, any trail that no road, parking or bus stop reaches is checked: if the way there adds at least a quarter of its length, an admin is asked where people set out, with up to six places to pick from, or keeps the trail as it is. Later imports keep the answer. `APPROACHES` in `osm.py` holds two answers known from the start, Angels Landing and Half Dome.
- **Map files:** `app.get_map` downloads a state's OpenStreetMap data, and imports read it instead of asking the Overpass server when it has all of the area. Both give the same trails: `services/osm_files.py` finds what the queries in `services/osm.py` ask for, so a change to one needs the other.
- **Several starts:** an admin can pick more than one. The first listed keeps the trail's hikes and ratings, and each other one becomes a trail of its own, with the same places and notices. Imports don't update those.
- **Name of a new start:** when an admin picks where a trail starts, its name gets "via" and the trail or road the way there follows. Later imports keep it, and compare names without it.
- **Importing safely:** `--dry-run` shows what an import would change, by running it on temporary copies of the trail tables that only its own connection can see, so nobody waits for it. A real import fetches everything first, holding nothing in the database, and then changes and saves one trail at a time. A hiker who logs or rates a hike on that trail doesn't wait, except in the moment that a trail gets another OpenStreetMap id. An advisory lock keeps two imports from running at once.
- **Official Maps:** An import in the US also compares the trails with USGS data, which is in the public domain and includes the National Park Service's lines. Where two agencies map the same ground, only one of their lines is used there. An admin is asked about trails whose official line covers ground that none of our trails do, or measures the same ground differently, and about named trails we don't have. Agencies often name less of a trail, so ours being longer isn't asked about. Later imports keep the answers.
- **Where a trail ends:** Some trails on OSM go on for miles past the peak or lake they are named after, where the hike people mean by that name ends, such as Gem Lake and Clouds Rest. An import asks an admin about a trail that passes its place and goes on for at least 500 m and 15% of its length on both sides, if people can start at one of its ends. The answer is to end it there, from an end people can reach, or to keep all of it. Later imports keep the answer, also with an official line. A trail with sections that go on past the place can't be ended there, nor one that has a section for that hike already. Trails go through passes by nature, so those aren't asked about. Published lengths aren't used: nothing free has them for enough trails.
- **Closed trails:** A trail isn't imported if more than half of it is closed to hikers on OSM, by `access` or `foot` being `no` or `private`, on the route or on its paths. What `foot` says counts before `access`, since a path closed to vehicles is often open to hikers. The official map isn't used to suggest it either. A trail that was imported before stays exactly as it was, with its ratings, and the import logs it. A route with a shorter closed part is imported whole, and the log says so if that is 100 m or more, since it may need a notice. Of a trail joined from named paths, only the open ones are used.
- **Roads:** Many hikes follow old roads, so a named `highway=track` is only left out if it is clearly for vehicles. That is when OSM allows cars, ATVs or motorcycles on it, or when it has a road's name or number, such as "Cox Drive", "Pine Valley ATV Trail" or "Forest Route 2S20", and nothing says it's for hikers or closed to cars. Names with "Trail", "Fire Road" or "Old" stay, as do hiking routes and their paths, tracks with a hiking difficulty (`sac_scale`) or marked for hikers, and trails that are mostly a path. Official trails with such names, or along a road that was left out, aren't suggested, unless their agency says they are for hikers. Roads that were imported before stay as they are, like closed trails. The rule is in `services/trail_rules.py`.
- **Where a trail starts:** An imported trail starts at the end that people can reach, which is one at most 300 m along the paths from a road, parking or a bus stop. If that is true of both ends or neither, or it is a loop, or an end is outside the imported area, it keeps the direction it has. A path to a loop starts with the path. A later import may turn a trail round, and then measures its sections, places and heights from the new start, so each stays where it was on the ground. Sections named after their ends or their miles are named again. A trail isn't turned if a hiker wrote a mile marker in a section's name, or a notice has one, or an admin picked its start. An admin can't pick another start in the first two cases either. When a trail's line changes, a notice about a part that a park closed shows on all its sections, until the park's data is checked again.
- **Distances:** A one-way trail of up to 10 miles shows its distance there and back. Its page also says how far it is one way, for those who hike it through and get a ride back: the map can't tell which trails those are. Longer ones and sections show it one way, and a loop just shows it. A trail is a loop if its ends are close for its length: at most 10% of it apart, or 6% if that is more than 200 m. One named a loop can miss up to 25%, as many have a stretch on a road, but never more than 1,600 m. One with a wider gap shows "at least" its length, since a part of it isn't on the map. On a path to a loop, or with one along the way, the path counts twice and the loop once. The trail's line decides the rest, not its name. Stored lengths are always one way. Trail pages, search, the "I hiked this" sheet, choosing a part, matching a hike and the comparison cards say when a length is one way. A hiker's recorded distance shows as recorded.
- **Climb:** Trail pages show the climb beside the distance, for the same hike: there and back for a round trip, and otherwise in the direction of the line, with the other way too if it differs a lot. It is all the climbing, so it can be more than the difference between start and summit that parks often publish. Heights come from the USGS's 3D Elevation Program, stored by a command and never fetched while a hiker waits. They are taken every 30 m and smoothed, and rises and falls of up to 2 m don't count. A section uses its trail's heights. A trail without heights for all of its current line shows none.
- **Parks:** A trail's page, search and the comparison cards show the park or forest it is in, which tells trails with the same name apart, and search finds a park's trails by its name. It comes from the park's boundary in OpenStreetMap, checked against the trail's own line. A trail that isn't nearly all inside one, such as one that crosses into the next forest, shows none, since the wrong park would be worse. Where areas overlap, a park comes before a forest, and either before a monument or preserve within it. Routes named by hikers have none.
- **Auto-Matching (Heuristic):** The system attempts to suggest a match based on geospatial overlap (>80%) in both directions: the hike lies on the trail, and covers it from end to end. A hike that covers a whole trail but also other paths is offered that trail if at least half of the hike is on it. The **User Match** is the final authority. Between two points of a recording that are both on the trail, the hiker is taken to have followed it, so a tracker that saves a point every few minutes still matches a winding trail. A gap in the recording doesn't split a hike whose trail was recorded for at least 80%. Of two trails that fit equally well, such as paths side by side, the one closer to the recorded points wins.
- **Cleaning a track:** Before a GPX file, a recording or a Strava hike with times is measured, single positions that jump over 30 m away and back faster than anyone hikes are left out, and so are moves of under 5 m, since GPS wandering adds up. The line of a Ometto recording keeps moves of 2 m, as often as the Detailed setting records, though its distance and time are still measured in 5 m steps. A hike shows its total time, rests included, and its moving time where the two differ. A file without times stays as it is. For a Strava hike, only the track is cleaned: distance and time are Strava's own.
- **Drives:** Two minutes or more at over 25 km/h is a drive, and matching leaves it out. The hike is then offered its trail, not matched, so that the hiker sees it first, and shows the distance and time that were on the trail. The recording and its full distance stay.
- **Several trails:** A hiker can pick more than one of the trails a recording went along. Each gets its own rating, and the distance and moving time that were on it, both ways if it was walked both ways. Hiding or deleting the hike takes them all along.
- **Named routes:** A hiker can name a GPX or recorded hike that isn't on a known trail. Only they and admins see it until an admin approves it, perhaps under a changed name. The first and last 200 m are left off, and so is a drive: only the longest walk between drives becomes the route. Strava hikes can't be named, since others may not be shown Strava data.
- **Notices:** A trail can have notices: a permit it needs, a closure, or a caution, each with a short text, the official page it was read on and the day that was checked. An admin adds them. They show on the trail's page, permits and cautions behind a "See alerts" line and a closure behind its title, while they are in force, also for its sections unless the park's data says the closed part is elsewhere, and stay when the trail is imported again. A first day starts, and a last day ends, with the day at the trail, going by the sun there. Search and comparison cards only say when a trail is closed, so a closure is for a whole trail, and a caution for part of one.
- **Closures from parks:** `python -m app.check_closures` reads which trails Yosemite and Great Smoky Mountains say are closed, from the National Park Service's public map data, and saves suggestions for an admin. It never publishes, changes or ends a notice, and no request from the app waits for it. A closure is matched to a trail by its name and by at least 50 m of the trail running along the closed line, or by 400 m of it under another name, as Half Dome shares the John Muir Trail's. The suggested text says from which mile or named place to which. It is only a closure if at most 200 m and 5% of the trail is left open and the park's own words don't hint at a part. In the Smokies, whose lines are whole pieces of trail, such words are used instead of miles. An admin publishes a suggestion, perhaps with other words and dates, or dismisses it, and is asked again only if the closure's part, dates or words change. When a closure is gone from the source, the suggestion is to end the notice that came from it. A park that doesn't answer, or whose data has another format, has nothing changed. Rocky Mountain's data isn't used: it has no dates and isn't kept up. The reasons are in `services/park_closures.py`.
- **Checking again:** Admins see which notices were last checked 30 days ago or longer (`CHECK_AGAIN_DAYS`) and mark one as checked once they have read its page. A closure still being in a park's data doesn't count as that.
- **Sections:** Part of a trail, stored as a canonical route with a parent and a start and end in metres along it, so it is ranked like any trail. One level deep. A hike on part of a trail gets a suggested section, named from the trailheads, passes, peaks, viewpoints and junctions there.

### C. The Ranking Engine (The "Beli" Logic)
- **Algorithm:** **TrueSkill Bayesian Inference**.
- **Metrics:** Tracks Quality ($\mu$) and Uncertainty ($\sigma$) for every trail.
- **Buckets**: Labelled from the hiker's own score, with the ranges the bucket screen shows: **Peak (7.0 - 10.0)**, **Another Hike (4.0 - 6.9)** and **A Hill (0.0 - 3.9)**.
- **Active Selection**: Calibration is driven by match quality, prioritizing comparisons between trails with similar scores and high uncertainty to maximize information gain.
- **Choices hold**: A hike always scores above those it was chosen over and below those chosen over it. Pairs whose order is already settled aren't asked.
- **Public lists**: Trails with at least **3 ratings** come before the rest, so one person's favourite can't top them.
- **Metric:** Human-readable **0.00 - 10.00 scale**.
- **Calibration Phase**: Users must rank **5 trails** before they see their own scores. Other people's and public averages show. The full rules are in [RANKING.md](RANKING.md).
- **Reading offline** (phone): What was last seen of the feed, rankings, friends, trails and hikes is kept on the phone for a week and shown when Ometto can't be reached. Searches and exports are not kept, nothing is kept in a browser, and signing out removes it.
- **Reviewing offline** (phone): The level, words and audience are saved on the phone and sent when Ometto can be reached, after the recording they belong to. A review changed elsewhere meanwhile is never replaced without asking. Comparisons are asked after it is sent. Deleting needs a connection.
- **Scores of reviews**: Each review has a score of its own that is never shown, and a trail's score is their average.
- **Hidden hikes**: A rating and its review count and show only while its hiker has a hike on that trail that isn't hidden, and not if every hike they reviewed there is hidden.
- **Public averages**: A friends-only rating counts in a trail's public average only when the trail has at least **3 ratings**. With fewer, the average would give it away, so the average and count use public ratings only, and with none there is no score. Circle scores include the ratings of followed hikers that the viewer may see.
- **Changing a rating**: From the trail page or My Rankings, or by logging the trail again, the hiker can rank it again. The choices about that trail start over, and a new bucket starts that review over. They can also keep the rating and change only the comment or who can see it, and whichever they don't change stays. Every hike on a trail is kept. The feed shows each hiker's trail once, and comparison votes don't reorder it.
- **Deleting a rating**: From the trail page or the hike's page. The score, the review and the choices about that trail go. The hikes stay, as not ranked yet, and other scores don't change.
- **Workflow:**
    - The hiker logs a hike, or matches one to a trail, and picks a bucket.
    - UI presents: "Which was better: [New Hike] or [Previous Hike]?"
    - Database updates $\mu$ and $\sigma$ values.

### D. The Hike Recorder
- **On the phone**: Records in the background and offline, and needs no account. The web app has no recorder.
- **While hiking**: A full-screen map shows where you are and the way walked, with the time, miles and pace. Started from a trail's page, it also draws the trail, gives the miles to go and the elevation chart, and warns after 45 seconds more than 50 m off it. Starting a trail that isn't saved for offline offers to save it first.
- **Hard to lose**: Points are saved as they arrive. An unfinished recording carries on when the app is opened again, and says where nothing was saved.
- **Pause**: Location is off while paused, and the time doesn't count as moving.
- **Trim**: A finished recording can be shortened at both ends. A drive at the start or end is noticed and offered as a trim. The full track stays on the phone.
- **Sent again**: Each recording has a random id, sent with it. If the answer to an upload gets lost and the hiker trims the recording before trying again, the hike they already have gets the new track, distance and time, and its trail is matched again. It stays on its trail, whatever the new track covers, if the hiker picked that trail or those trails, or if their rating of it would stop showing without this hike. If the new track doesn't cover all of a trail they ranked any more, the recorder and the hike's page say so and ask: keep it there, pick another trail, or delete the ranking and let the trail be looked for again (`is_off_trail`). A hike whose route they named is only offered a trail, and a name that is still waiting is sent back with a note if the track can't be a route any more. An id only counts for the hiker who sent it. Files without one are recognised by their start time and place, or by their exact line.
- **Deleting**: A deleted or discarded recording can be brought back for 30 days, unless the hiker deletes it for good. No copies of a track are kept outside the recorder.
- **Battery**: Three presets, a point every 1, 3 or 5 m, trade detail for battery. Nothing may be claimed about battery use until `BATTERY_TEST.md` has results.

### E. Immersive Trail Discovery
- **Explore** (website and phone): Every trail on one map, with the popular ones in view listed and search for trails, parks, states and towns. A search for a peak, viewpoint, waterfall or pass also finds the trails along it, after those named after it, and says which place it was. It opens where the hiker is, if they allow it. Zoomed out past a few states it shows no trails and asks the server for nothing. Trails that share a path can be told apart by tapping it. Admins can outline the areas that were imported.
- **Getting around**: A bar at the bottom of the main pages has Home (the feed and My Rankings) and Explore, and Record in the phone app. Each keeps its place when switching. Anything opened from them covers the bar.
- **Route Detail Page**: Rich dictionary-inspired view for every trail. "Your hikes" lists each of the hiker's own, reviewed or not.
- **Hikers' Photos**: Up to 10 on a review and 500 per hiker. The app shrinks them to 1600 px at most before sending, and the server makes each anew from its pixels, so nothing a camera writes into a file is kept. Lists show a smaller copy first, which the phone keeps (up to 300 photos and profile pictures, removed on sign-out). Their addresses are signed, expire, and are only given to those who may see the review. A post in the feed or My Rankings shows the photos from all of that hiker's hikes of the trail.
- **Trail Photos**: The trail page's header shows a cover chosen from publicly shared hikers' photos, then free photos of landmarks the trail passes, from Wikidata and Wikimedia Commons, each with its author and licence. A trail without either has no photo space.
- **Consensus Rankings**: Displays Personal, Mountain Circle Average, and Global Consensus scores.
- **Social Proof**: Toggleable reviews between friends and the global community.
- **Automated Content**: Automatic Wikipedia summary fetching and Wikimedia Commons photo population during seeding.
- **Wide screens** (900 px and up): The feed, trail, hike and profile pages use one column up to 1200 px. Photos and maps grow with the window, and several photos show together: one large, two beside it and a count of the rest. Tapping one opens the same full view as on a phone. Forms stay narrow. In a browser a page scrolls from the space beside its column too, with the bar at the edge of the window.

## 4. Security & Identity
- **JWT-Based Session Management**: Endpoints that show or change a hiker's data require a valid JWT bearer token, and take their identity from it. Signing in, trail search and the Explore map's data, the public leaderboard and trending list, and Strava's callback and webhook work without one. Photos open by their signed addresses.
- **Caching**: API answers are sent with `Cache-Control: no-store`, so browsers and proxies keep none of them. Two kinds differ: map tiles, which are the same for everyone, may be kept for 10 minutes, and photos for a day, by the viewer's own browser only.
- **Sign-in**: By an emailed link or six-digit code, with Google or Apple where the server has their keys, or with Strava. Codes last 5 minutes and work only where they were asked for. A verified email from Google or Apple opens the account that has it, after an emailed code if it comes from Google and isn't a Gmail or Workspace address, and a new account can be opened by email too. What comes back from their pages works only on the device that asked. Deleting an account ends Apple's access.
- **Hike Pages**: Each ranked hike has its own page, opened from a review or the feed. Whoever may see the ranking sees the review, date, distance, time and a map. The map shows just the part on the trail and side trips up to 100 m from it, so the way there and back stays private. A review shows a small map icon when its hike has a map the viewer may see. Hikes from Strava show only their review to others, as Strava's terms require.
- **Privacy Controls**: A new hiker who signs up by email, Google or Apple chooses a public or private account. Strava notes and unranked activities are private. The hiker chooses who can see each ranking, with its review and hike: everyone, or friends only. Friends are followers of a private account, and for a public account, which anyone can follow, the followers its owner follows back. The choice starts as the account is set, and can be changed later. When an account goes private, followers its owner doesn't follow back become requests, since nobody approved them. Lists give others no more about a hike than its page does.

## 5. Database Schema
`backend/app/models/models.py` is the full definition, and Alembic holds the history. These are the tables and what matters about each:

| Table | Holds |
| --- | --- |
| `users` | Name, unique username, `is_private`, `is_admin`, and `token_version`, which signs out every device when raised |
| `auth_identities` | Ways to sign in to an account: an email address, or an id from Google or Apple |
| `apple_tokens` | Encrypted, and used only to end Apple's access when an account is deleted. One without an account is still to be ended |
| `email_logins` | Sign-in links and codes, stored as hashes |
| `strava_accounts` | The Strava connection and its tokens, encrypted whenever they are saved, for those who have one |
| `follows` | Who follows whom, `pending` or `accepted` |
| `canonical_routes` | Trails and their sections. A section has a `parent_id`, `start_m` and `end_m`. `osm_id` is negative for a trail joined from paths with the same name. `area` is the park or forest it is in, empty when that isn't sure. `images` holds photos with their credits. The three `rating_` columns are unused: public averages come from `user_route_ratings` |
| `trail_search`, `trail_words` | What searches look through, kept up to date by the database. Never written to by hand |
| `imported_areas` | The boxes whose trails were imported, and when |
| `trail_points` | Named places along a trail, replaced on every seeding |
| `activities` | Hikes. `source` is `manual`, `gpx` or `strava`, and only `manual` may have no track. `track_breaks` marks gaps in the recording, and `track_times` holds the moving time up to each of its points. `on_trail_m` and `on_trail_s` are the part of a longer recording that was on its trail. `is_off_trail` is set while a ranked hike, trimmed off its trail, waits for its hiker's answer. `part_of_id` links the extra trails of one recording to the first. `recording_id` is the phone's id for a recording, unique per hiker and not in any API answer |
| `section_suggestions` | The part of a trail an unmatched hike covers. No `route_id` means it was checked and nothing was found |
| `trail_approaches` | Imported trails nobody can start on: `pending` with the ways to them, `joined` with the chosen one, or `kept` as they were |
| `trail_ends` | Imported trails that go on past the peak or lake they are named after: `pending`, `ended` there with the end they start from, or `kept` whole |
| `official_trails` | Lines from government maps: `pending` for an admin, `used` for our trail or a new one, or `skipped` |
| `trail_notices` | Permits, closures and cautions, with an optional first and last day. `checked_on` is when someone last read the source, and `ended_at` when an admin took it down |
| `closure_suggestions` | What a park's data says is closed on a trail, one per trail and source: `pending` for an admin, `published` as `notice_id`, or `dismissed`. `is_gone` once the park no longer has it. `parts` holds the closed parts in metres, to tell when it changes, and `version` goes up when it does |
| `trail_elevations` | Metres up and down along a trail's line, its lowest and highest point, and smoothed heights every 30 m. `line_key` tells whether they are for the line as it is now. Sections have none of their own |
| `route_proposals` | Names hikers gave their routes: `pending`, `approved` or `declined` |
| `hike_reviews` | What a hiker thought of one hike. A trail's score starts as the average of these |
| `review_photos`, `user_avatars` | Photos on reviews and profile pictures, as cleaned JPEGs in the database, so they are backed up and deleted with the rest |
| `trail_covers` | The hiker's photo at the top of a trail's page |
| `data_exports` | A hiker's requests for a copy of their data |
| `user_route_ratings` | One rating per hiker and trail: score, $\mu$, $\sigma$, comment, `is_private` for friends only, and when it was last ranked |
| `comparisons` | Each choice between two trails |
| `bookmarks` | Trails a hiker wants to hike |
| `blocks` | Who blocked whom |
| `reports` | Reviews, hikes and profiles that hikers reported, for an admin |

## 6. Development Roadmap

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
- [x] **New:** Automated tests for the backend (`pytest`) and the app (`npm test`).
- [x] Build "Recently Ranked" Social Feed with outer-join ordering.
- [x] Implement Immersive Trail Detail page with Banner Overlap design.
- [x] Integrate Wikimedia Commons API for automated photo galleries.
- [x] Sections of long trails, hikes on several trails, and routes named by hikers.
- [x] Rerank a hike, and log a trail again.
- [ ] Build global leaderboard visualization with Mountain Circle graph.
- [x] A page with a map for each hike.
- [x] Explore map and search by place, on the website and the phone.

### Phase 5: Recording on the Phone (Active)
- [x] Record in the background, pause, resume after the app is closed, and trim.
- [ ] Measure battery use against AllTrails.
