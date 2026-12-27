# How scores work

Each hiker has one score from 0 to 10 for each trail they've ranked. It comes from two things: their **reviews** of hikes on the trail, and the **choices** they've made between trails. The code is in [`reviews.py`](backend/app/services/reviews.py) and [`ranking_service.py`](backend/app/services/ranking_service.py).

## 1. Reviews set the score

A review of a hike starts with one of three levels, each worth a fixed number:

| Level | Worth | Shown as this level from |
| --- | --- | --- |
| A Hill | 2.0 | 0.0 |
| Another Hike | 5.5 | 4.0 |
| Peak | 8.5 | 7.0 |

A hike has at most one review, and reviewing it again replaces it. A trail can have several, one for each time you hiked it.

**Each review keeps a score of its own, which you never see.** It starts at its level, and the choices you make right after writing it move it. **The trail's score is the average of these**, leaving out hidden (deleted) hikes. That one number is all the app shows.

A further review at a level you've already used starts where your other reviews at that level are, so that saying the same thing again doesn't pull the trail down before you've answered anything.

## 2. Choices move it

After a review the app asks "which was better?" about this trail and another you've ranked.

- **Which trail you're asked about:** the one whose result is least predictable (close scores, and unsure ones). Pairs your earlier answers already settle aren't asked.
- **How many:** at most 2 per trail, 3 once you have 9 other ranked trails, and 4 from 32 (`2 + int(ln(n/5 + 1))`).
- **What an answer does:** the winner goes up and the loser down, using a simplified [TrueSkill](https://en.wikipedia.org/wiki/TrueSkill) update. Each trail also has an uncertainty (σ), which starts at 1 and shrinks as you answer, so later answers move it less.
- **Answers always hold:** a trail you chose ends up above the one you chose it over. If the update alone wouldn't do that, the score is moved just past (by up to 0.05).

| Before | You pick | After |
| --- | --- | --- |
| Two Peaks, 8.50 and 8.50 | the first | 8.90 and 8.10 |
| A Peak 8.50 and an Another Hike 5.50 | the Peak, as expected | 8.57 and 5.43 |
| The same two | the Another Hike, an upset | 7.58 and 7.53 |

The update, with β = 1 and τ = 0.05, for winner *w* and loser *l*:

```text
c² = σw² + σl² + 2β²
t  = (μw − μl) / c
v  = pdf(t) / cdf(t)          (standard normal)
k  = v · (v + t)

μw += (σw² / c) · v           μl −= (σl² / c) · v
σ²  = σ² · (1 − (σ² / c²) · k) + τ²      for each
```

Scores are kept between 0 and 10.

## 3. What happens when reviews change

The rule: **the trail's score is always the average of the reviews that are left.** Nothing has to be asked again, because each review remembers where it was put. If the average changes, old choices about the trail are dropped.

| You do | The reviews' own scores | Trail score |
| --- | --- | --- |
| One Peak review, moved up by your choices | 8.90 | 8.90 |
| Add a second Peak; it starts beside the first | 8.90, 8.90 | 8.90 |
| Your choices put the second visit lower | 8.90, 8.40 | 8.65 |
| Delete the second review | 8.90 | 8.90 |
| Or delete the first instead | 8.40 | 8.40 |

| You do | What happens |
| --- | --- |
| Edit only the words, or who can see it | Nothing moves |
| Review a hike again at the same level | It stays where it was, and you're asked to compare again |
| Review a hike again at another level | It starts over at that level |
| Delete the only review, or "Delete whole ranking" | The trail is no longer ranked |

**Deleting a hike** hides it, with its review, and the same rule applies to what is left: **with no reviews left the trail is not ranked**, even if you have other hikes of it. Restoring the hike from Settings brings back its review, with its score. Choices forgotten along the way don't come back. Moving a reviewed hike to another trail takes the review along, and leaves the old trail's score as it was.

## What your choices are between

A choice is between two **trails**, as you see it. However many reviews a trail has, it has one score and one place in your order.

- For the trail you just reviewed, your answers move **that review's** score.
- The other trail in the question moves as a whole: all its reviews shift by the same amount.
- When a trail's average changes because a review was added, changed or removed, the choices involving it are dropped, so no old answer applies to a score it was never about.

## 4. Scores from before this

Reviews written before each had a score of its own started at the number then shown beside them, so no trail score changed.

## 5. What others see

- **Circle:** the average score of the people you follow, of those you're allowed to see.
- **Global:** the average of everyone's. A friends-only score counts only once the trail has 3 ratings, so it can't be read off the average.
- **Public lists** put trails with 3 or more ratings first.
- **Your own scores** are hidden until you've ranked 5 trails.
