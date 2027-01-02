from typing import Optional, List
from datetime import date, datetime, time, timedelta, timezone
import uuid
from sqlmodel import SQLModel, Field, Relationship, Column
from geoalchemy2 import Geometry
from geoalchemy2.shape import to_shape
from sqlalchemy import (
    Index,
    event,
    LargeBinary,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    Text,
    UniqueConstraint,
    Uuid,
)
from app.core.secret_text import SecretText
from app.services.trail_line import TrailLine

# Where an activity came from. Only a manual log may have no track.
SOURCE_MANUAL = "manual"
SOURCE_GPX = "gpx"
SOURCE_STRAVA = "strava"


class UserRouteRating(SQLModel, table=True):
    __tablename__ = "user_route_ratings"
    user_id: uuid.UUID = Field(foreign_key="users.id", primary_key=True)
    canonical_route_id: int = Field(
        foreign_key="canonical_routes.id", primary_key=True, index=True
    )
    rating_score: float = Field(default=5.0, sa_column=Column(Float, nullable=False))
    rating_mu: float = Field(default=5.0, sa_column=Column(Float, nullable=False))
    rating_sigma: float = Field(default=1.5, sa_column=Column(Float, nullable=False))
    last_ranked_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime, default=datetime.utcnow, nullable=False),
    )
    public_comment: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    # The hike whose review the choices being asked now are about. One at most per hiker
    placing_activity_id: Optional[uuid.UUID] = Field(
        default=None,
        sa_column=Column(
            Uuid,
            ForeignKey(
                "activities.id",
                ondelete="SET NULL",
                name="fk_user_route_ratings_placing_activity",
                use_alter=True,
            ),
            nullable=True,
        ),
    )
    # Only friends can see the score, the review and the hike. See visible_to.
    is_private: bool = Field(
        default=False, sa_column_kwargs={"server_default": "false"}
    )

    user: "User" = Relationship(back_populates="route_ratings")
    canonical_route: "CanonicalRoute" = Relationship(back_populates="user_ratings")


class HikeReview(SQLModel, table=True):
    """
    What a hiker thought of one hike. Their score of a trail is worked out from these:
    see services/reviews.py. Who sees them is set on the trail's UserRouteRating.
    """

    __tablename__ = "hike_reviews"
    activity_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid, ForeignKey("activities.id", ondelete="CASCADE"), primary_key=True
        )
    )
    # The starting score of the level picked: A Hill, Another Hike or Peak
    score: float = Field(sa_column=Column(Float, nullable=False))
    # Where this hike came out after its choices. Never shown: the trail's score is the
    # average of these. Without one, it is the level's
    placed_score: Optional[float] = None
    public_comment: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    reviewed_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime, default=datetime.utcnow, nullable=False),
    )


class TrailCover(SQLModel, table=True):
    """
    The photo at the top of a trail's page, kept so that the trail's photos aren't
    ranked again each time the page loads. Goes when the photo does.
    """

    __tablename__ = "trail_covers"
    canonical_route_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("canonical_routes.id", ondelete="CASCADE"),
            primary_key=True,
        )
    )
    photo_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid, ForeignKey("review_photos.id", ondelete="CASCADE"), nullable=False
        )
    )


class ReviewPhoto(SQLModel, table=True):
    """
    A photo on a hike's review, as a JPEG with nothing but the picture: see
    services/review_photos.py. Kept here, so it is backed up and deleted with the rest.
    """

    __tablename__ = "review_photos"
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    activity_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid,
            ForeignKey("hike_reviews.activity_id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )
    )
    data: bytes = Field(sa_column=Column(LargeBinary, nullable=False))
    created_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime, default=datetime.utcnow, nullable=False),
    )
    # From 0 to 1, to choose a trail's cover: see services/photo_quality.py
    quality: Optional[float] = None
    # Where on the trail it was taken. Never set for one taken elsewhere
    lon: Optional[float] = None
    lat: Optional[float] = None


class UserAvatar(SQLModel, table=True):
    """A profile picture, cleaned like a review's photo."""

    __tablename__ = "user_avatars"
    user_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        )
    )
    data: bytes = Field(sa_column=Column(LargeBinary, nullable=False))
    updated_at: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime, default=datetime.utcnow, nullable=False),
    )


class User(SQLModel, table=True):
    __tablename__ = "users"
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    display_name: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    username: str = Field(
        sa_column=Column(Text, unique=True, index=True, nullable=False)
    )
    is_private: bool = Field(default=False)
    is_admin: bool = Field(default=False)
    # Sign-in tokens carry this, so raising it signs out every device
    token_version: int = Field(default=0, sa_column_kwargs={"server_default": "0"})

    # Relationships
    strava_account: Optional["StravaAccount"] = Relationship(
        back_populates="user", sa_relationship_kwargs={"uselist": False}
    )
    activities: List["Activity"] = Relationship(back_populates="user")
    comparisons: List["Comparison"] = Relationship(back_populates="user")
    route_ratings: List["UserRouteRating"] = Relationship(back_populates="user")

    # Friends / Following
    following: List["User"] = Relationship(
        link_model=None,
        back_populates="followers",
        sa_relationship_kwargs={
            "secondary": "follows",
            "primaryjoin": "and_(User.id == Follow.follower_id, Follow.status == 'accepted')",
            "secondaryjoin": "User.id == Follow.followed_id",
        },
    )
    followers: List["User"] = Relationship(
        link_model=None,
        back_populates="following",
        sa_relationship_kwargs={
            "secondary": "follows",
            "primaryjoin": "and_(User.id == Follow.followed_id, Follow.status == 'accepted')",
            "secondaryjoin": "User.id == Follow.follower_id",
        },
    )


class StravaAccount(SQLModel, table=True):
    __tablename__ = "strava_accounts"
    strava_id: int = Field(unique=True, index=True, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", unique=True)

    access_token: Optional[str] = Field(default=None, sa_column=Column(SecretText))
    refresh_token: Optional[str] = Field(default=None, sa_column=Column(SecretText))
    expires_at: Optional[int] = None

    # Relationship
    user: User = Relationship(back_populates="strava_account")


class AuthIdentity(SQLModel, table=True):
    """A way to sign in to an account. `subject` is the provider's id for the person."""

    __tablename__ = "auth_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject", name="uq_auth_identities_subject"),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    # "email", "google" or "apple"
    provider: str = Field(sa_column=Column(Text, nullable=False))
    # For "email", the normalized address. Private: never include it in API output
    # about anyone but the signed-in user.
    subject: str = Field(sa_column=Column(Text, nullable=False))
    created_at: datetime = Field(default_factory=datetime.utcnow)


class AppleToken(SQLModel, table=True):
    """
    Only for ending Apple's access when the account is deleted. The app and the website
    have different ids at Apple, and each is given its own.
    """

    __tablename__ = "apple_tokens"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "subject", "client_id", name="uq_apple_tokens_client"
        ),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    # Both are None once the account is deleted, until Apple has been told
    user_id: Optional[uuid.UUID] = Field(default=None, foreign_key="users.id")
    # As in auth_identities, where one account can have two from Apple
    subject: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    client_id: str = Field(sa_column=Column(Text, nullable=False))
    refresh_token: str = Field(sa_column=Column(SecretText, nullable=False))
    created_at: datetime = Field(default_factory=datetime.utcnow)


class EmailLogin(SQLModel, table=True):
    """A sign-in email: one link and one code, either of which works once."""

    __tablename__ = "email_logins"
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    email: str = Field(sa_column=Column(Text, index=True, nullable=False))
    token_hash: str = Field(sa_column=Column(Text, unique=True, nullable=False))
    code_hash: str = Field(sa_column=Column(Text, nullable=False))
    code_attempts: int = Field(default=0)  # Wrong guesses
    # Keyed hash of the network address that asked, for rate limits
    ip_hash: Optional[str] = Field(
        default=None, sa_column=Column(Text, index=True, nullable=True)
    )
    created_at: datetime = Field(default_factory=datetime.utcnow)
    expires_at: datetime
    used_at: Optional[datetime] = None


class Follow(SQLModel, table=True):
    __tablename__ = "follows"
    follower_id: uuid.UUID = Field(foreign_key="users.id", primary_key=True)
    followed_id: uuid.UUID = Field(foreign_key="users.id", primary_key=True, index=True)
    status: str = Field(default="accepted")  # "pending" or "accepted"
    created_at: datetime = Field(default_factory=datetime.utcnow)
    # Set where this began as a request, when it was approved
    accepted_at: Optional[datetime] = Field(default=None)


class CanonicalRoute(SQLModel, table=True):
    __tablename__ = "canonical_routes"
    __table_args__ = (
        CheckConstraint(
            "(parent_id IS NULL AND start_m IS NULL AND end_m IS NULL)"
            " OR (parent_id IS NOT NULL AND parent_id <> id"
            " AND start_m >= 0 AND end_m > start_m)",
            name="ck_canonical_routes_section",
        ),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    # "loop", "lollipop" or "out_and_back". Set from the line whenever that is saved.
    # app.correct_trails sets it for all trails after a change to how it is told.
    shape: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    # The points from its end back to its start, for a loop that has a gap on the map.
    # Imports add them again. See services.loops.
    way_back: Optional[list] = Field(
        default=None, sa_column=Column(JSON(none_as_null=True), nullable=True)
    )
    # True for one that is abandoned or closed for good: it isn't found or listed, but
    # what people did on it stays. False if somebody said that it is fine, which imports
    # leave alone.
    is_inactive: Optional[bool] = Field(
        default=None, sa_column=Column(Boolean, nullable=True)
    )
    # An OSM relation or way. Negative for a trail put together from ways with the same
    # name: minus the lowest way's id.
    osm_id: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, unique=True, nullable=True)
    )
    name: str = Field(sa_column=Column(Text, nullable=False))
    # Set when an admin has renamed a trail: what it would be called otherwise, which
    # imports know it by. They leave its name alone.
    map_name: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    geometry: str = Field(
        sa_column=Column(Geometry("LINESTRING", srid=4326), nullable=False)
    )
    difficulty_rating: Optional[float] = Field(
        default=None, sa_column=Column(Float, nullable=True)
    )
    # Metres on each grade of the SAC scale, as the map has it: {"hiking": 622.0}. Parts
    # without a grade aren't in it, and None is for not looked up. See services.sac_scale.
    sac_scale: Optional[dict] = Field(
        default=None, sa_column=Column(JSON(none_as_null=True), nullable=True)
    )
    rating_score: float = Field(default=5.0, sa_column=Column(Float, nullable=False))
    rating_mu: float = Field(default=5.0, sa_column=Column(Float, nullable=False))
    rating_sigma: float = Field(default=1.5, sa_column=Column(Float, nullable=False))
    description: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    # The article the description is taken from, which its licence asks us to credit
    description_source: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    # How often people read about it on Wikipedia in a month. See add_article_views.
    article_views: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    images: Optional[list] = Field(default=None, sa_column=Column(JSON, nullable=True))
    # Other names people search for, like "JMT", one per line
    aliases: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    length_m: Optional[float] = Field(
        default=None, sa_column=Column(Float, nullable=True)
    )
    # How far it is to ride to it, if cars can't get there. Not in length_m. See
    # services.bike_in.
    bike_in_m: Optional[float] = Field(
        default=None, sa_column=Column(Float, nullable=True)
    )
    # The park or forest it is in, to tell trails with the same name apart. Empty when
    # that isn't sure. See services.areas.
    area: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    # Where it starts, to say where it is. See add_places.
    town: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    region: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    # A section is a route with a parent and its place along it, in metres from the
    # parent's start. Sections have no sections of their own.
    parent_id: Optional[int] = Field(
        default=None, foreign_key="canonical_routes.id", index=True
    )
    start_m: Optional[float] = Field(
        default=None, sa_column=Column(Float, nullable=True)
    )
    end_m: Optional[float] = Field(default=None, sa_column=Column(Float, nullable=True))

    activities: List["Activity"] = Relationship(back_populates="canonical_route")
    user_ratings: List["UserRouteRating"] = Relationship(
        back_populates="canonical_route"
    )


@event.listens_for(CanonicalRoute, "before_insert")
@event.listens_for(CanonicalRoute, "before_update")
def _set_shape(_mapper, _connection, route: CanonicalRoute) -> None:
    if route.geometry is not None:
        name = route.name if route.parent_id is None else ""
        route.shape = TrailLine.of(route.geometry, name=name or "").shape


class TrailSearch(SQLModel, table=True):
    """
    What searches look through: a row for each trail and section that is shown. The
    database writes it whenever the trail changes, so nothing here should.
    """

    __tablename__ = "trail_search"
    __table_args__ = (
        *(
            Index(
                f"ix_trail_search_{name}",
                name,
                postgresql_using="gin",
                postgresql_ops={name: "gin_trgm_ops"},
            )
            for name in ("names", "places", "points")
        ),
        Index("ix_trail_search_start_at", "start_at", postgresql_using="gist"),
    )
    route_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("canonical_routes.id", ondelete="CASCADE"),
            primary_key=True,
            autoincrement=False,
        )
    )
    # Its name and aliases, and its park and town, one to a line: without capitals,
    # accents and punctuation, and with a space on both sides of every word
    names: str = Field(sa_column=Column(Text, nullable=False))
    places: str = Field(sa_column=Column(Text, nullable=False))
    # The same of the peaks, viewpoints, waterfalls and passes along it, if any
    points: str = Field(sa_column=Column(Text, nullable=False, server_default=""))
    area: Optional[str] = Field(sa_column=Column(Text, index=True, nullable=True))
    region: Optional[str] = Field(sa_column=Column(Text, index=True, nullable=True))
    parent_id: Optional[int] = Field(sa_column=Column(Integer, nullable=True))
    start_at: str = Field(
        sa_column=Column(
            Geometry("POINT", srid=4326, spatial_index=False), nullable=False
        )
    )
    # Before anyone here rated it. See services.trail_search.
    popularity: int = Field(sa_column=Column(Integer, nullable=False))


class TrailWord(SQLModel, table=True):
    """The words of trails, their places and what they pass. A mistyped word is looked for in these."""

    __tablename__ = "trail_words"
    id: Optional[int] = Field(default=None, primary_key=True)
    word: str = Field(sa_column=Column(Text, index=True, nullable=False))


class ImportedArea(SQLModel, table=True):
    """A box whose trails were imported, and when that last was."""

    __tablename__ = "imported_areas"
    south: float = Field(primary_key=True)
    west: float = Field(primary_key=True)
    north: float = Field(primary_key=True)
    east: float = Field(primary_key=True)
    imported_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class TrailPoint(SQLModel, table=True):
    """A named place along a trail. Replaced whenever the trail is imported again."""

    __tablename__ = "trail_points"
    id: Optional[int] = Field(default=None, primary_key=True)
    route_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("canonical_routes.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )
    )
    name: str = Field(sa_column=Column(Text, nullable=False))
    # trailhead, pass, peak, waterfall, viewpoint, guidepost or junction
    kind: str = Field(sa_column=Column(Text, nullable=False))
    distance_m: float = Field(sa_column=Column(Float, nullable=False))


class Activity(SQLModel, table=True):
    __tablename__ = "activities"
    __table_args__ = (
        CheckConstraint(
            "source IN ('manual', 'gpx', 'strava')", name="ck_activities_source"
        ),
        CheckConstraint(
            "source = 'manual' OR raw_polyline IS NOT NULL",
            name="ck_activities_track",
        ),
        UniqueConstraint(
            "user_id", "strava_activity_id", name="uq_activities_user_strava"
        ),
        UniqueConstraint(
            "user_id", "recording_id", name="uq_activities_user_recording"
        ),
    )
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    strava_activity_id: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, nullable=True)
    )
    # Made up by the phone for each recording, so that one sent again is the same hike.
    # Anyone could send any id, so it only means something together with the user.
    recording_id: Optional[uuid.UUID] = None
    source: str = Field(
        default=SOURCE_STRAVA,
        sa_column=Column(Text, nullable=False, server_default=SOURCE_STRAVA),
    )
    # Missing for hikes logged by hand
    raw_polyline: Optional[str] = Field(
        default=None,
        sa_column=Column(Geometry("LINESTRING", srid=4326), nullable=True),
    )
    # Vertices of raw_polyline reached by a gap in the recording, not on foot
    track_breaks: Optional[list] = Field(
        default=None, sa_column=Column(JSON(none_as_null=True), nullable=True)
    )
    # Seconds of moving time up to each vertex of raw_polyline, if the file had times
    track_times: Optional[list] = Field(
        default=None, sa_column=Column(JSON(none_as_null=True), nullable=True)
    )
    name: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    sport_type: Optional[str] = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )
    distance: Optional[float] = Field(
        default=None, sa_column=Column(Float, nullable=True)
    )
    moving_time: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, nullable=True)
    )
    start_date: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime, nullable=True)
    )
    # Seconds from the first point of the recording to the last, rests included.
    # None without timestamps.
    elapsed_time: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, nullable=True)
    )
    # Set once the hiker corrects the day or the time, which a later upload keeps.
    # `recorded_start` is what the file said, to know it again by.
    date_edited: bool = Field(
        default=False, sa_column_kwargs={"server_default": "false"}
    )
    time_edited: bool = Field(
        default=False, sa_column_kwargs={"server_default": "false"}
    )
    recorded_start: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime, nullable=True)
    )
    is_ignored: bool = Field(default=False)
    notes: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    reactions_count: int = Field(default=0)
    comments_count: int = Field(default=0)
    canonical_route_id: Optional[int] = Field(
        default=None, foreign_key="canonical_routes.id", index=True
    )
    match_confidence: Optional[float] = Field(
        default=None, sa_column=Column(Float, nullable=True)
    )
    # One recording can cover several trails. It is on the first itself, and has an
    # activity like this, without a track, for each of the others.
    part_of_id: Optional[uuid.UUID] = Field(
        default=None,
        sa_column=Column(
            ForeignKey("activities.id", ondelete="CASCADE"), index=True, nullable=True
        ),
    )

    # How much of a longer recording was on its trail, when the hiker picked that trail
    # out of it. `distance` and `moving_time` stay those of the whole recording.
    on_trail_m: Optional[float] = Field(
        default=None, sa_column=Column(Float, nullable=True)
    )
    on_trail_s: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, nullable=True)
    )

    # Its recording was trimmed and doesn't follow all of its trail any more, but the
    # hiker had ranked that. True until they say what they want.
    is_off_trail: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )

    user: User = Relationship(back_populates="activities")
    canonical_route: Optional[CanonicalRoute] = Relationship(
        back_populates="activities"
    )


# Fields of a route that must not be sent as they are: scores go through
# services.ranking_service, which decides who may see them
ROUTE_UNSENT = {
    "geometry",
    "way_back",
    "is_inactive",
    "article_views",
    "rating_score",
    "rating_mu",
    "rating_sigma",
}


def as_utc(moment: Optional[datetime]) -> Optional[datetime]:
    """Times are stored in UTC without a zone. Without one, clients read them as local."""
    return moment.replace(tzinfo=timezone.utc) if moment else None


def start_of(activity: "Activity") -> Optional[datetime]:
    """When a hike started. A hand-logged one is a calendar day, so it gets no zone."""
    if activity.source == SOURCE_MANUAL and not activity.part_of_id:
        return activity.start_date
    return as_utc(activity.start_date)


def day_of(activity: "Activity") -> Optional[datetime]:
    """
    When a hike was, as others are told it: the day without the time, which can say
    when someone left home. Midnight with no zone, so it reads as that day anywhere.
    """
    start = activity.start_date
    if start is None:
        return None
    # A day chosen or logged by hand is already the hiker's own
    by_hand = activity.date_edited or (
        activity.source == SOURCE_MANUAL and start.time() == time.min
    )
    day = start.date()
    if not by_hand:
        # The day where the trail is, as near as its longitude tells
        trail = activity.canonical_route
        hours = round(to_shape(trail.geometry).bounds[0] / 15) if trail else 0
        day = (as_utc(start) + timedelta(hours=hours)).date()
    return datetime.combine(day, time.min)


def hiked_on_trail(activity: "Activity") -> dict:
    """Distance and time to show beside a hike's trail."""
    if activity.on_trail_m is not None:
        return {
            "distance": activity.on_trail_m,
            "moving_time": activity.on_trail_s,
            # How long the trail took within a longer recording isn't measured
            "elapsed_time": None,
        }
    return {
        "distance": activity.distance,
        "moving_time": activity.moving_time,
        "elapsed_time": activity.elapsed_time,
    }


def activity_fields(activity: "Activity", exclude: tuple = ()) -> dict:
    """An activity as the API sends it."""
    activity.id  # Reloads it after a commit, or model_dump would leave fields out
    fields = activity.model_dump(
        exclude={
            "raw_polyline",
            "track_breaks",
            "track_times",
            "recording_id",
            *exclude,
        }
    )
    fields["start_date"] = start_of(activity)
    return fields


class SectionSuggestion(SQLModel, table=True):
    """
    The part of a trail that an unmatched hike covers. A row without a trail means
    the hike was checked and has no suggestion; no row means it needs checking.
    """

    __tablename__ = "section_suggestions"
    activity_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid, ForeignKey("activities.id", ondelete="CASCADE"), primary_key=True
        )
    )
    route_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("canonical_routes.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    start_m: Optional[float] = Field(
        default=None, sa_column=Column(Float, nullable=True)
    )
    end_m: Optional[float] = Field(default=None, sa_column=Column(Float, nullable=True))


class RouteProposal(SQLModel, table=True):
    """
    A name a hiker gave the route of their recording, for an admin to approve. Only
    those two see it until then. Goes when the hike does.
    """

    __tablename__ = "route_proposals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'declined')",
            name="ck_route_proposals_status",
        ),
    )
    activity_id: uuid.UUID = Field(
        sa_column=Column(
            Uuid, ForeignKey("activities.id", ondelete="CASCADE"), primary_key=True
        )
    )
    name: str = Field(sa_column=Column(Text, nullable=False))
    status: str = Field(
        default="pending", sa_column=Column(Text, index=True, nullable=False)
    )
    # Why it was declined, for the hiker
    note: Optional[str] = Field(default=None, sa_column=Column(Text, nullable=True))
    # An estimated way across a gap in the recording, as the hiker agreed to it
    fill: Optional[list] = Field(
        default=None, sa_column=Column(JSON(none_as_null=True), nullable=True)
    )
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime, nullable=False)
    )


class TrailApproach(SQLModel, table=True):
    """
    A trail nobody can start on, with the ways to it, for an admin to answer. `joined`
    trails start where one of those does, and `kept` ones are fine as they were.
    """

    __tablename__ = "trail_approaches"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'joined', 'kept')",
            name="ck_trail_approaches_status",
        ),
    )
    route_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("canonical_routes.id", ondelete="CASCADE"),
            primary_key=True,
        )
    )
    status: str = Field(
        default="pending", sa_column=Column(Text, index=True, nullable=False)
    )
    # Places to start, each with its line to the trail. Only the chosen one once joined
    ways: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    # The shortest way there compared with the trail, to ask about the worst ones first
    missing_share: float = Field(sa_column=Column(Float, nullable=False))
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime, nullable=False)
    )
    decided_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime, nullable=True)
    )


class TrailEnd(SQLModel, table=True):
    """
    A trail that goes on past the place it is named after, for an admin to answer.
    `ended` trails stop there, and `kept` ones are fine as they were.
    """

    __tablename__ = "trail_ends"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'ended', 'kept')", name="ck_trail_ends_status"
        ),
    )
    route_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("canonical_routes.id", ondelete="CASCADE"),
            primary_key=True,
        )
    )
    status: str = Field(
        default="pending", sa_column=Column(Text, index=True, nullable=False)
    )
    # The peak or lake, and where the trail passes it, as [longitude, latitude]
    place: str = Field(sa_column=Column(Text, nullable=False))
    at: list = Field(sa_column=Column(JSON, nullable=False))
    # The ends people can set out from, with a name if known. Only the chosen one once
    # ended
    starts: list = Field(sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime, nullable=False)
    )
    decided_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime, nullable=True)
    )


class OfficialTrail(SQLModel, table=True):
    """
    A government agency's line of a trail, for an admin to answer. It either differs
    from the line of `route_id`, or is a trail we don't have, until it is `used`.
    """

    __tablename__ = "official_trails"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'used', 'skipped')",
            name="ck_official_trails_status",
        ),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    route_id: Optional[int] = Field(
        default=None,
        sa_column=Column(
            Integer,
            ForeignKey("canonical_routes.id", ondelete="CASCADE"),
            unique=True,
            nullable=True,
        ),
    )
    name: str = Field(sa_column=Column(Text, nullable=False))
    source: str = Field(sa_column=Column(Text, nullable=False))  # The agency
    # [longitude, latitude] points. Kept when skipped, to know the trail again
    line: list = Field(sa_column=Column(JSON, nullable=False))
    length_m: float = Field(sa_column=Column(Float, nullable=False))
    status: str = Field(
        default="pending", sa_column=Column(Text, index=True, nullable=False)
    )
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime, nullable=False)
    )
    decided_at: Optional[datetime] = Field(
        default=None, sa_column=Column(DateTime, nullable=True)
    )


class TrailNotice(SQLModel, table=True):
    """
    Something to know before hiking a trail, with the official page it was read on. An
    import doesn't touch these, and a trail keeps its id, so it keeps its notices.
    """

    __tablename__ = "trail_notices"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('permit', 'closure', 'caution')", name="ck_trail_notices_kind"
        ),
        CheckConstraint("end_on >= start_on", name="ck_trail_notices_dates"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    route_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("canonical_routes.id", ondelete="CASCADE"),
            index=True,
            nullable=False,
        )
    )
    # A closure is for all of the trail. One of a part of it is a caution.
    kind: str = Field(sa_column=Column(Text, nullable=False))
    text: str = Field(sa_column=Column(Text, nullable=False))
    source_url: str = Field(sa_column=Column(Text, nullable=False))
    # First and last day, where the trail is
    start_on: Optional[date] = Field(default=None, sa_column=Column(Date))
    end_on: Optional[date] = Field(default=None, sa_column=Column(Date))
    checked_on: date = Field(sa_column=Column(Date, nullable=False))
    # When an admin took it down
    ended_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime))


class ClosureSuggestion(SQLModel, table=True):
    """
    What a park's own data says is closed on a trail, for an admin to answer. A trail has
    one per source, which stays after the answer, to know when the closure changes.
    """

    __tablename__ = "closure_suggestions"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('closure', 'caution')", name="ck_closure_suggestions_kind"
        ),
        CheckConstraint(
            "status IN ('pending', 'published', 'dismissed')",
            name="ck_closure_suggestions_status",
        ),
        UniqueConstraint("route_id", "source", name="uq_closure_suggestions_trail"),
    )
    id: Optional[int] = Field(default=None, primary_key=True)
    source: str = Field(sa_column=Column(Text, nullable=False))
    route_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("canonical_routes.id", ondelete="CASCADE"),
            nullable=False,
        )
    )
    # What the park calls the closed trails, and what it wrote about them
    names: str = Field(sa_column=Column(Text, nullable=False))
    words: str = Field(sa_column=Column(Text, nullable=False))
    # The closed parts of our trail, as [start, end] in metres from its start
    parts: list = Field(sa_column=Column(JSON, nullable=False))
    # The notice to suggest
    kind: str = Field(sa_column=Column(Text, nullable=False))
    text: str = Field(sa_column=Column(Text, nullable=False))
    source_url: str = Field(sa_column=Column(Text, nullable=False))
    start_on: Optional[date] = Field(default=None, sa_column=Column(Date))
    end_on: Optional[date] = Field(default=None, sa_column=Column(Date))
    # The last day the park's data had this closure
    seen_on: date = Field(sa_column=Column(Date, nullable=False))
    # No longer in the park's data, so the question is whether to end the notice
    is_gone: bool = Field(default=False, sa_column_kwargs={"server_default": "false"})
    status: str = Field(default="pending", sa_column=Column(Text, nullable=False))
    # Goes up with each change, so that an answer is for what the admin saw
    version: int = Field(default=1)
    # The notice that was published from it
    notice_id: Optional[int] = Field(
        default=None,
        sa_column=Column(Integer, ForeignKey("trail_notices.id", ondelete="SET NULL")),
    )
    created_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime, nullable=False)
    )
    decided_at: Optional[datetime] = Field(default=None, sa_column=Column(DateTime))


class TrailElevation(SQLModel, table=True):
    """
    Heights along a trail, from the USGS. Only good while `line_key` fits the trail's
    line: see services.elevation. Sections have no row, and use their trail's.
    """

    __tablename__ = "trail_elevations"
    route_id: int = Field(
        sa_column=Column(
            Integer,
            ForeignKey("canonical_routes.id", ondelete="CASCADE"),
            primary_key=True,
        )
    )
    # Metres climbed and descended in the direction of the line
    up_m: float = Field(sa_column=Column(Float, nullable=False))
    down_m: float = Field(sa_column=Column(Float, nullable=False))
    low_m: float = Field(sa_column=Column(Float, nullable=False))
    high_m: float = Field(sa_column=Column(Float, nullable=False))
    # Smoothed heights in metres at every services.elevation.STEP_M, and at the end
    profile: list = Field(sa_column=Column(JSON, nullable=False))
    line_key: str = Field(sa_column=Column(Text, nullable=False))
    fetched_at: datetime = Field(
        default_factory=datetime.utcnow, sa_column=Column(DateTime, nullable=False)
    )


class Comparison(SQLModel, table=True):
    __tablename__ = "comparisons"
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    winner_route_id: int = Field(foreign_key="canonical_routes.id")
    loser_route_id: int = Field(foreign_key="canonical_routes.id")
    timestamp: datetime = Field(
        default_factory=datetime.utcnow,
        sa_column=Column(DateTime, default=datetime.utcnow, nullable=False),
    )

    user: User = Relationship(back_populates="comparisons")


class Bookmark(SQLModel, table=True):
    __tablename__ = "bookmarks"
    user_id: uuid.UUID = Field(foreign_key="users.id", primary_key=True)
    canonical_route_id: int = Field(foreign_key="canonical_routes.id", primary_key=True)
    created_at: datetime = Field(default_factory=datetime.utcnow)

    user: User = Relationship()
    canonical_route: CanonicalRoute = Relationship()


class DataExport(SQLModel, table=True):
    """A download of someone's data, waiting to be collected. One each."""

    __tablename__ = "data_exports"
    user_id: uuid.UUID = Field(foreign_key="users.id", primary_key=True)
    requested_at: datetime
    ready_at: Optional[datetime] = None
    failed: bool = False
    data: Optional[bytes] = Field(
        default=None, sa_column=Column(LargeBinary, nullable=True)
    )


class Block(SQLModel, table=True):
    """Neither of the two sees the other's profile, hikes, reviews or photos."""

    __tablename__ = "blocks"
    blocker_id: uuid.UUID = Field(foreign_key="users.id", primary_key=True)
    blocked_id: uuid.UUID = Field(foreign_key="users.id", primary_key=True, index=True)
    created_at: datetime = Field(default_factory=datetime.utcnow)


class Report(SQLModel, table=True):
    """Something a hiker asked an admin to look at. Deleted once it is answered."""

    __tablename__ = "reports"
    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    reporter_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    reported_id: uuid.UUID = Field(foreign_key="users.id", index=True)
    # Left out when it is the person's name or profile photo
    activity_id: Optional[uuid.UUID] = Field(
        default=None,
        sa_column=Column(
            Uuid, ForeignKey("activities.id", ondelete="CASCADE"), index=True
        ),
    )
    reason: str = Field(sa_column=Column(Text, nullable=False))
    created_at: datetime = Field(default_factory=datetime.utcnow)
