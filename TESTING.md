# Test environment

A plan. **The scrub is built** ([`scripts/scrub.py`](scripts/scrub.py)); the rest isn't: a second stack to try server changes, migrations and website previews against data shaped like production, without real people's data in it.

How to run the automated tests today is in [CONTRIBUTING.md](CONTRIBUTING.md#running-tests), and what to try by hand is in [USER_FLOWS.md](USER_FLOWS.md).

## The stack

- A third Compose project (`cairn-test`) with its own database, volume, backend and Cloudflare Tunnel hostname, such as `cairn-test-api.krishjp.com`. It shares nothing with production.
- Its own `.env.test`, with a new `SECRET_KEY` and database password, so a sign-in from one stack never works on the other.
- `ENVIRONMENT=development` and no `SMTP_*`, so sign-in codes go to the backend log and no email leaves. Production mode turns email sign-in off without SMTP.
- `STRAVA_MOCK=false`. With the mock on, anyone who finds the address can sign in.
- Development mode also serves `/docs`, runs with what the wipe tools need, and is on the public internet. Put the hostname behind Cloudflare Access if nothing outside a browser needs it, or else keep only scrubbed data on it.

## Website previews

Each PR gets a preview of the website (the "Workers Builds: cairn" check). **For now previews use the production API**, since there is no test API yet: anything done in one while signed in is real. Once the test stack is up, set `EXPO_PUBLIC_API_URL` in the preview build settings to the test API, so that unmerged code can't write to real data.

Still to work out: preview addresses change between builds, and the test API has to accept them (`ALLOWED_REDIRECT_ORIGINS`, CORS).

## Refreshing from production

One way only, production to test.

1. Take a production backup (`scripts/backup.sh`).
2. Restore it into a scratch database that has no published port and that no backend serves.
3. Scrub it there, as below, in one transaction.
4. Run the checks. If any fails, stop.
5. Dump the scrubbed database and restore that into the test stack.
6. Drop the scratch database.

The raw backup is never copied to the test stack.

## Scrubbing

To scrub a restored copy by hand, run it in the backend image with `DATABASE_URL` naming a database that ends in `_scrub`, after `alembic upgrade head`:

```bash
docker compose run --rm -v "$PWD/scripts:/scripts:ro" -e DATABASE_URL=postgresql://cairn_user:cairn_password@db:5432/cairn_scrub backend python /scripts/scrub.py
```

**Delete and replace, don't filter.** Face detection misses people seen from behind, far off or in silhouette, so no real photo goes to test.

| Data | What happens |
| --- | --- |
| `review_photos.data` | Every row gets a generated picture (a colour and a number), at a few sizes and shapes to exercise layouts. Includes your own |
| `review_photos.lon`, `lat` | Replaced with a point on the trail, or emptied |
| `user_avatars.data` | Generated pictures |
| `users.display_name`, `username` | "Hiker 17", "hiker17" |
| `auth_identities.subject` | `hiker17@example.test`, except the accounts listed in `.env.test`, so you can sign in as yourself |
| `email_logins`, `strava_accounts`, `data_exports`, `blocks`, `reports` | Emptied. `data_exports.data` is a copy of everything a person gave |
| `hike_reviews.public_comment`, `user_route_ratings.public_comment` | Made-up sentences of about the same length, so layouts still behave |
| `activities.name`, `notes` | Made up |
| `activities.raw_polyline`, `track_times`, `track_breaks` | A hike matched to a trail gets that trail's line. An unmatched one gets a made-up line. Real tracks can show where someone lives |
| `activities.recording_id`, `strava_activity_id` | Emptied or renumbered |
| Dates of hikes, reviews, follows and the rest | Shifted by a random number of days per person, keeping each person's own order |
| `route_proposals.name`, `note` | Made up |
| Trails named by hikers (`canonical_routes`) | Their names and lines came from a real recording: replace both |

Trail data that came from public sources, and admins' notices, stay as they are. Scores, comparisons, follows and bookmarks stay, attached to the renamed accounts. With few hikers, that pattern may still show who is who to someone who knows them.

## Checks before the data moves

- No email address outside `example.test` except the listed accounts.
- No photo or avatar matches a production one (compare hashes).
- No review, note or name matches a production value.
- `email_logins`, `strava_accounts`, `data_exports`, `blocks` and `reports` are empty.
- **Every table and column is on the keep or scrub list.** A new one fails the refresh until someone decides what to do with it, so a later migration can't leak data by default.

## To build

- [ ] `docker-compose.test.yml` and `.env.test.example`
- [x] `scripts/scrub.py`, which refuses a database not named `..._scrub`, and a table or column it has no rule for
- [ ] `scripts/refresh-test.sh` to do the steps above, and a test of the scrub
- [ ] Tunnel hostname, and Cloudflare Access if used
- [ ] Previews that use the test API, and sign-in from preview addresses
- [ ] A way to point a build of the phone app at test
