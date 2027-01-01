# Contributing to Ometto

Thank you for your interest in improving Ometto! This document outlines our development standards and upcoming goals.

## Development and Testing

### Running Tests
The project uses `pytest` with database transaction rollbacks for isolated testing:

```bash
# Once: a database for the tests, with PostGIS
docker compose exec db psql postgresql://cairn_user:cairn_password@localhost/postgres -c "create database cairn_test"
docker compose exec db psql postgresql://cairn_user:cairn_password@localhost/cairn_test -c "create extension postgis"

# Before each run, to apply new migrations, then the tests
export TEST_DB=postgresql://cairn_user:cairn_password@db:5432/cairn_test
docker compose exec -e DATABASE_URL=$TEST_DB backend alembic upgrade head
docker compose exec -e DATABASE_URL=$TEST_DB -e STRAVA_MOCK=false backend pytest
```

These use the user and password from `.env.example`. Don't run the tests against your main database: what is already in it can make them fail.

The app has type checks and tests of its own, which need Node 22.18 or newer:

```bash
cd frontend
npx tsc --noEmit
npm test
```

[USER_FLOWS.md](USER_FLOWS.md) lists what to try by hand. Add a row when you add something a hiker can do.

### Linting and Formatting
We use `ruff` to ensure a consistent code style. Please run these before submitting a Pull Request:

```bash
docker compose exec backend ruff check .
docker compose exec backend ruff format .
```

### Automated Checks
GitHub runs these on every pull request and on `main` (`.github/workflows/checks.yml`): `ruff check`, the server tests on a new database built from the migrations, `alembic check` for a model change with no migration, and the app's tests and type check.

## Commit Messages

Each commit has a short title that says what changed, then bullet points with the details:

```text
<type>: <what the commit does>

- <one change, and why if it isn't obvious>
- <another change>
```

### Title
- Start with a type from the table below, in lowercase, then a colon and a space.
- Write it as an instruction: "add", "fix" or "update", not "added" or "fixes".
- Start in lowercase, except for names such as Strava, and leave off the final period.
- Aim for 50 characters and stay under 72.
- Leave a blank line after it. Without one, Git treats the bullets as part of the title.

| Type | Use it for |
| --- | --- |
| `feat` | New features, or changes to how one works |
| `fix` | Bug fixes |
| `docs` | Documentation only |
| `security` | Closing a vulnerability or tightening access |
| `chore` | Upkeep, such as migrations on their own, renames and icons |
| `deps` | Dependency and image upgrades |
| `ci` | Build and automation setup |

### Bullet Points
- Start each one with `- ` and a verb: "Add", "Limit", "Refresh".
- Describe what changes for users or developers, rather than listing files.
- Wrap lines at about 72 characters, and indent wrapped lines by two spaces.
- In a large commit, group the bullets under short headings, such as "Frontend" or "Fixes".
- Mention anything others must do after pulling, such as running a migration or seeding again.
- Skip the bullets if the title already says everything.

### Example

```text
fix: keep the welcome screen from staying blank on slow launches

- Show the content without a fade-in, which could finish before the content
  was on screen and leave it invisible
```

### Before You Commit
- Prefer a few larger commits over many small ones. One commit can hold several features and fixes: name the main one in the title, and give the others a bullet each.
- Fix something that isn't pushed yet in the commit that added it, not in a new one.
- Use a separate commit for what may have to be undone by itself, such as a security fix or a risky migration.
- Run the tests, and include any tests and documentation that belong with the change.
- Check `git diff --staged` for secrets, real GPS data and leftover debugging code.
- Work on a branch rather than on `main`. Name it `<type>/<short-description>`, in lowercase with hyphens, such as `feat/oauth-sign-in`. Don't start it with a person's or a tool's name. The types match the ones in commit messages:
  - `feat/` for something new
  - `fix/` for a bug
  - `docs/` for documentation only
  - `chore/` for upkeep, such as releases and settings
  - `deps/` for adding or updating dependencies
  - `refactor/`, `perf/`, `test/` and `ci/` for work that is only that

## Project Roadmap

We are currently focused on the following areas:

- [ ] **Mocked Webhook Testing**: Expand `mock_webhook.py` to support full JSON payload simulation via `curl` to the actual `/webhook` endpoint.
- [ ] **Geometry Distortion**: Add more realistic GPS "drift" to mock activities to test matching robustness.
- [ ] **Strava Webhook Signature Verification**: Implement security headers for production webhooks.

## Community Standards

- **Privacy First**: Never commit real user GPS data or Strava credentials to the repository.
- **Architectural Integrity**: Keep the "Dictionary-Style" aesthetic consistent across new components.
- **Documentation**: Update the documents a change makes wrong, in the same commit. Setup and CLI tools go in `DEVELOPMENT.md`, how things work in `spec.md`, and what is and isn't done in `handoff.md`.
