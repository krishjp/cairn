import math
import uuid
from typing import Optional, Tuple

from sqlalchemy import and_, case, delete, exists, or_, update
from sqlalchemy.orm import aliased
from sqlmodel import Session, func, select

from app.core.config import settings
from app.services.blocking import blocked_with
from app.models.models import (
    Activity,
    Comparison,
    Follow,
    HikeReview,
    User,
    UserRouteRating,
)

# Scaling factor for match quality
QUALITY_NORMALIZER = math.sqrt(2 * settings.RANKING_BETA**2)


# With fewer ratings than this, a private score could be read off the average
PRIVATE_RATINGS_MIN = 3


# Trails with fewer ratings than this come after the others in public lists, so one
# person's favourite can't top them
PUBLIC_LIST_MIN = 3

# How far past a neighbour a hike moves when a choice puts it on the other side
STEP = 0.05


def _has_review(is_hidden: bool):
    """Where clause: the hiker reviewed a hike of this rating's trail that is, or isn't, hidden."""
    hike = aliased(Activity)
    return (
        exists()
        .where(
            HikeReview.activity_id == hike.id,
            hike.user_id == UserRouteRating.user_id,
            hike.canonical_route_id == UserRouteRating.canonical_route_id,
            hike.is_ignored.is_(is_hidden),
        )
        .correlate(UserRouteRating)
    )


def is_live():
    """
    Where clause: a rating counts and shows only while its hiker has a hike on that
    trail that isn't hidden, and not if every hike they reviewed there is hidden.
    """
    # Its own names for the tables, as the query around it often reads them too
    hike = aliased(Activity)
    is_hiked = (
        exists()
        .where(
            hike.user_id == UserRouteRating.user_id,
            hike.canonical_route_id == UserRouteRating.canonical_route_id,
            hike.is_ignored.is_(False),
        )
        .correlate(UserRouteRating)
    )
    return and_(is_hiked, or_(~_has_review(True), _has_review(False)))


def is_lapsed(user_id: uuid.UUID, route_id: int, session: Session) -> bool:
    """A rating kept only so that restoring the hikes it came from brings it back."""
    found = select(UserRouteRating.user_id).where(
        UserRouteRating.user_id == user_id,
        UserRouteRating.canonical_route_id == route_id,
        _has_review(True),
        ~_has_review(False),
    )
    return session.exec(found).first() is not None


def visible_to(viewer_id: uuid.UUID):
    """
    Where clause: ratings this person may see. Anyone may see a public one. A private
    one is for friends: followers the hiker approved, or whom they follow back.
    Following a public account needs no approval, so it isn't enough by itself.
    """
    following, back, hiker = aliased(Follow), aliased(Follow), aliased(User)
    follows_back = exists().where(
        back.follower_id == following.followed_id,
        back.followed_id == viewer_id,
        back.status == "accepted",
    )
    friends = (
        select(following.followed_id)
        .join(hiker, hiker.id == following.followed_id)
        .where(
            following.follower_id == viewer_id,
            following.status == "accepted",
            or_(hiker.is_private, follows_back),
        )
    )
    return and_(
        UserRouteRating.user_id.not_in(blocked_with(viewer_id)),
        or_(
            UserRouteRating.is_private.is_(False),
            UserRouteRating.user_id == viewer_id,
            UserRouteRating.user_id.in_(friends),
        ),
    )


def public_ratings_query():
    """
    The public average and number of ratings of each route. Private ratings count once
    a route has enough of them to hide in; a route left with none has a null score.
    """
    total = func.count()
    public = func.count().filter(UserRouteRating.is_private.is_(False))
    everyone = total >= PRIVATE_RATINGS_MIN
    return (
        select(
            UserRouteRating.canonical_route_id.label("route_id"),
            case(
                (everyone, func.avg(UserRouteRating.rating_score)),
                else_=func.avg(UserRouteRating.rating_score).filter(
                    UserRouteRating.is_private.is_(False)
                ),
            ).label("score"),
            case((everyone, total), else_=public).label("count"),
        )
        .where(is_live())
        .group_by(UserRouteRating.canonical_route_id)
    )


def public_ratings(route_ids: list[int], session: Session) -> dict:
    """(score, number of ratings) by route id, for routes with a public score."""
    stmt = public_ratings_query().where(
        UserRouteRating.canonical_route_id.in_(route_ids)
    )
    return {
        route_id: (score, count)
        for route_id, score, count in session.exec(stmt).all()
        if count
    }


def hikes_until_scores(user: User, session: Session) -> int:
    """How many more hikes someone must rank before they see scores."""
    ranked = session.exec(
        select(func.count()).where(UserRouteRating.user_id == user.id, is_live())
    ).one()
    return max(settings.RANKING_CALIBRATION_THRESHOLD - ranked, 0)


def can_see_scores(user: User, session: Session) -> bool:
    """Their own scores stay hidden until someone has ranked enough hikes. Others' don't."""
    return hikes_until_scores(user, session) == 0


def lock_user(user: User, session: Session) -> None:
    """Makes identical requests sent at once take turns, until the next commit."""
    session.exec(select(User.id).where(User.id == user.id).with_for_update()).one()


class Choices:
    """
    A hiker's scores and past choices. A choice holds: a hike scores above those it
    was chosen over and below those chosen over it. A trail's score is an average of its
    hikes', so an older choice can stop being true of it, and then it binds nothing.
    """

    def __init__(self, user: User, session: Session, at: Optional[dict] = None):
        """`at` gives the score to use for a trail: that of the hike being placed."""
        self.ratings = {
            r.canonical_route_id: r
            for r in session.exec(
                select(UserRouteRating).where(UserRouteRating.user_id == user.id)
            )
        }
        self.scores = {id: r.rating_mu for id, r in self.ratings.items()} | (at or {})
        self.pairs = {
            (c.winner_route_id, c.loser_route_id)
            for c in session.exec(
                select(Comparison).where(Comparison.user_id == user.id)
            )
            if self.scores.get(c.winner_route_id, 10.0)
            >= self.scores.get(c.loser_route_id, 0.0)
        }

    def limits(self, route_id: int) -> Tuple[float, float]:
        """The scores a hike must stay between, given the choices made about it."""
        beaten = [lost for won, lost in self.pairs if won == route_id]
        better = [won for won, lost in self.pairs if lost == route_id]
        return (
            max((self.scores[id] for id in beaten if id in self.scores), default=0.0),
            min((self.scores[id] for id in better if id in self.scores), default=10.0),
        )

    def move(self, route_id: int, mu: float) -> None:
        """Gives a hike a new score, or the nearest one its choices allow."""
        low, high = self.limits(route_id)
        if low >= high:  # Choices from before they had to hold, or that go in a circle
            return
        if mu <= low:
            mu = low + min(STEP, (high - low) / 2)
        elif mu >= high:
            mu = high - min(STEP, (high - low) / 2)
        self.scores[route_id] = mu
        rating = self.ratings[route_id]
        rating.rating_mu = rating.rating_score = mu

    def choose(self, winner_id: int, loser_id: int) -> None:
        """Updates both scores for a new choice, which overrides the opposite one."""
        winner, loser = self.ratings[winner_id], self.ratings[loser_id]
        (winner_mu, winner.rating_sigma), (loser_mu, loser.rating_sigma) = (
            update_rating(
                self.scores[winner_id],
                winner.rating_sigma,
                self.scores[loser_id],
                loser.rating_sigma,
            )
        )
        self.pairs.discard((loser_id, winner_id))
        # Each within its older choices first, then the winner above the loser
        self.move(loser_id, loser_mu)
        self.move(winner_id, winner_mu)
        self.pairs.add((winner_id, loser_id))
        if self.scores[winner_id] > self.scores[loser_id]:
            return
        ceiling = self.limits(winner_id)[1]
        if ceiling > self.scores[loser_id]:
            self.move(winner_id, self.scores[winner_id])
        else:
            self.move(loser_id, self.scores[loser_id])


def forget_choices(user_id: uuid.UUID, route_id: int, session: Session) -> None:
    """Drops the choices about a hike the hiker now feels differently about."""
    session.exec(
        delete(Comparison).where(
            Comparison.user_id == user_id,
            or_(
                Comparison.winner_route_id == route_id,
                Comparison.loser_route_id == route_id,
            ),
        )
    )


def delete_rating(user: User, route_id: int, session: Session) -> None:
    """
    Drops the score of a trail, the reviews of the hikes on it and the choices about
    it. The caller commits.
    """
    session.exec(
        delete(HikeReview).where(
            HikeReview.activity_id.in_(
                select(Activity.id).where(
                    Activity.user_id == user.id,
                    Activity.canonical_route_id == route_id,
                )
            )
        )
    )
    drop_score(user.id, route_id, session)


def drop_score(user_id: uuid.UUID, route_id: int, session: Session) -> None:
    """
    Makes a trail not ranked. Hikes that were trimmed off it have nothing to ask
    about any more. The caller commits.
    """
    rating = session.get(UserRouteRating, (user_id, route_id))
    if rating:
        forget_choices(user_id, route_id, session)
        session.delete(rating)
    session.exec(
        update(Activity)
        .where(Activity.user_id == user_id, Activity.canonical_route_id == route_id)
        .values(is_off_trail=False)
    )


def calculate_v_w(difference: float, draw_margin: float):
    """Additive and Multiplicative correction functions for TrueSkill update."""
    # This is a simplified version for 1v1 without ties
    # In a 1v1 win/loss, the margin is essentially 0
    t = difference / settings.RANKING_BETA
    # Standard normal PDF and CDF
    pdf = (1.0 / math.sqrt(2 * math.pi)) * math.exp(-0.5 * t**2)
    cdf = 0.5 * (1.0 + math.erf(t / math.sqrt(2.0)))

    if cdf == 0:
        v = -t
        w = 0.0
    else:
        v = pdf / cdf
        w = v * (v + t)
    return v, w


def update_rating(
    winner_mu: float, winner_sigma: float, loser_mu: float, loser_sigma: float
) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """
    Updates the ratings for a winner and a loser using TrueSkill 1v1 formulas.
    Returns: ((new_winner_mu, new_winner_sigma), (new_loser_mu, new_loser_sigma))
    """
    # Calculate the variance sum
    c_squared = winner_sigma**2 + loser_sigma**2 + 2 * (settings.RANKING_BETA**2)
    c = math.sqrt(c_squared)

    # Difference between means
    mu_diff = winner_mu - loser_mu

    # Calculate corrections
    v, w = calculate_v_w(mu_diff / c, 0.0)

    # Update Means
    new_winner_mu = winner_mu + (winner_sigma**2 / c) * v
    new_loser_mu = loser_mu - (loser_sigma**2 / c) * v

    # Update Sigmas (Uncertainty)
    # Apply TAU to prevent sigma from shrinking to absolute zero
    new_winner_sigma = math.sqrt(
        winner_sigma**2 * (1 - (winner_sigma**2 / c_squared) * w)
        + settings.RANKING_TAU**2
    )
    new_loser_sigma = math.sqrt(
        loser_sigma**2 * (1 - (loser_sigma**2 / c_squared) * w)
        + settings.RANKING_TAU**2
    )

    # Clip means to the 0.0 - 10.0 range (with a small buffer)
    new_winner_mu = max(0.0, min(10.0, new_winner_mu))
    new_loser_mu = max(0.0, min(10.0, new_loser_mu))

    return (new_winner_mu, new_winner_sigma), (new_loser_mu, new_loser_sigma)


def calculate_match_quality(
    mu1: float, sigma1: float, mu2: float, sigma2: float
) -> float:
    """
    Calculates the 'Match Quality' between two items.
    High quality means the outcome is uncertain (similar mu, similar sigma).
    This is used for 'Active Selection' of pairs.
    """
    # Formula: exp(- (mu1 - mu2)^2 / (2 * (sigma1^2 + sigma2^2 + 2*BETA^2)))
    # Plus a factor for the sigmas (we prefer items we are unsure about)
    var_sum = sigma1**2 + sigma2**2 + 2 * (settings.RANKING_BETA**2)
    mu_diff_sq = (mu1 - mu2) ** 2

    quality = math.exp(-mu_diff_sq / (2 * var_sum)) * (
        QUALITY_NORMALIZER / math.sqrt(var_sum)
    )
    return quality


def assign_bucket_label(score: float) -> str:
    """The bucket a score falls in, with the ranges the bucket screen shows."""
    score = round(score, 2)  # As shown to the hiker
    if score >= 7:
        return "Peak"
    return "Another Hike" if score >= 4 else "A Hill"
