# Project Ometto: Current Status

Where the project stands, for someone picking it up. How things work is in [spec.md](spec.md), and setup is in [DEVELOPMENT.md](DEVELOPMENT.md).

*Updated December 31, 2026.*

## Works Today
- **Released**: version 1.0 (build 4) is on the App Store. Explore on phones and the bar at the bottom are on the website, and come to the App Store with version 1.1.0. Build 5 was withdrawn from review, and build 6, which asks new hikers whether their account is public or private, takes its place.
- **Explore**: a map of every trail with search by trail, park, state or town, on the website and phones.
- **Logging hikes**: by hand, with the phone recorder, from a GPX file, or from Strava, which is optional.
- **Hiking with a map**: while recording, with progress and an off-trail warning on a chosen trail.
- **Photos**: on reviews and as profile pictures, and as trail covers.
- **Offline**: trails saved on the phone, with their map.
- **Matching**: whole trails, sections of long trails, several trails from one hike, and routes named by hikers and approved by an admin.
- **Ranking**: a bucket, then comparisons. Every choice holds, and a hike can be ranked again.
- **People**: following, private accounts, a feed, and circle and global scores that don't give private hikers away.
- **Accounts**: sign-in by emailed link or code, or with Google or Apple once their keys are set, data export, account deletion, and signing out every device.
- **Safety**: reporting and blocking, with a page for admins to answer reports.
- **Trail data**: hiking routes and named paths from OpenStreetMap, with credited photos.
- **Trail notices**: permits, closures and cautions on trail pages, each linked to its official page. Admins manage them on a page of their own.
- **Trails that go on past their lake or peak**: an import asks an admin whether they end there. Other trails whose line isn't the hike people mean by the name aren't found, such as Yosemite Valley Loop Trail.
- **Importing again**: `seed_osm --dry-run` says what it would change first.
- **Closures from parks**: suggested to admins from Yosemite's and Great Smoky Mountains' own data.
- **Climb**: on trail pages, from USGS heights.
- **Parks**: the park or forest each trail is in, from its boundary in OpenStreetMap.

## Not Done Yet
- **Climb and parks after `seed_osm`**: `load_region` adds the climb by itself; after `seed_osm` alone, or a change to a trail's line, run `python -m app.add_elevation`. See [DEVELOPMENT.md](DEVELOPMENT.md#climb).
- **Closures are checked by hand**: run `python -m app.check_closures`. See [DEVELOPMENT.md](DEVELOPMENT.md#closures-from-parks). For other parks and forests, admins read the official pages.
- **Seasonal notices**: their days are for one year, and an admin sets the next.
- **Hosting**: the [production setup](DEVELOPMENT.md#production) is live, with a Cloudflare Tunnel and real email, but runs on a developer's machine. The website is built by Cloudflare from `main`; the server is updated by hand.
- **Backups**: `scripts/backup.sh` is run by hand and saves to the same machine. Restoring has been tested.
- **Strava** is off in production until its webhook and sign-in are hardened. New tokens are stored encrypted; any saved before that stay as they were until they are renewed.
- **Battery**: no measurements yet. See [BATTERY_TEST.md](BATTERY_TEST.md).
- **Not tested**: following a trail on a real hike (only in the iOS simulator), Android on screen, and real Strava. See the results in [USER_FLOWS.md](USER_FLOWS.md).

## Where to Look
- `backend/app/core/config.py`: settings, including the matching and ranking constants
- `backend/app/services/matching.py` and `sections.py`: which trail a hike was on
- `backend/app/services/ranking_service.py`: scores, choices and public averages
- `backend/app/services/osm.py`: importing trails, and `preview.py`: what an import would change
- `backend/app/services/trail_search.py` and `places.py`: search
- `frontend/app/(app)/(tabs)/`: Home (the feed and My Rankings) and Explore, with their bar in `frontend/components/TabBar.tsx`
- `frontend/lib/recorder/`: the hike recorder
