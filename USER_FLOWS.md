# User Flows

What people do in Ometto, and what should happen in each state. Use it as a checklist when testing the web and the app.

"Follow" is one-way: Ana sees Ben's hikes when Ana follows Ben, whether or not Ben follows back. A hiker's "circle" is themselves in the feed and everyone they follow. Scores stay hidden until someone has ranked 5 hikes.

## A. Signing in

| ID | Flow | Expected |
| --- | --- | --- |
| A1 | New hiker: "Sign In", "New to Ometto? Create account", email, code, name, public or private | Lands on an empty feed that says what to do next |
| A2 | Returning hiker: email, code | Lands on the feed; no name question |
| A3 | Wrong code, then the right one | Clear error, then signed in |
| A4 | Reload, or close and reopen the app | Still signed in |
| A5 | Sign out, then open a signed-in page | Back at the welcome or sign-in screen |
| A6 | Saved session is no longer valid | Signed out cleanly, never stuck on a blank or loading screen |
| A7 | Open the app, signed in, with a good signal and a slow one | The intro stays with a loading bar, at least 2.5 seconds, then the feed is there already. With a slow signal it goes on after 8 seconds without the feed, which keeps loading |
| A8 | Tap the intro | It goes on as soon as the feed is there |
| A9 | Open the app while Ometto can't be reached, or doesn't answer | The intro is not held up, an "Offline" label shows within 2 seconds, and you are still signed in. A refused connection shows "Try again" at once; silence does after about 8 seconds |
| A10 | Lose the connection or stop the server while using the app, then get it back | What had loaded stays, with the "Offline" label. Within about 15 seconds of coming back, the label goes, and whatever had failed to load does so by itself: the feed, rankings, a trail or a hike, lists of people, a search, hidden activities, parts of a trail. What you were typing stays |
| A11 | Use the app on a very slow signal, where Ometto takes a few seconds to answer | "Offline" can show while you wait, and goes when the answer comes. Pages still load, each given up to 20 seconds |
| A12 | On a slow signal, sign out or switch account while something is still loading | Nothing that arrives for the earlier sign-in signs you out, signs that hiker in again, or shows what was theirs |
| A13 | New hiker: "Continue with Google" or "Continue with Apple", then name, public or private | The name is filled in if they shared it. Lands on the intro. Settings lists the ways to sign in |
| A14 | Use Google, Apple and an emailed code with one verified address, in any order | Always the same account, with no name question after the first time |
| A15 | Back out of Google's or Apple's page or sheet | The sign-in screen as it was, with no error |
| A16 | Google or Apple fails, or the connection goes | A clear error on the sign-in screen, and every way to sign in still works |
| A17 | Sign up with Apple and hide the email | An account without an email, opened again with Apple |
| A18 | Delete an account that uses Apple | Ometto is gone from the Apple Account's list of apps, and signing in again starts afresh |
| A19 | The server has no keys for Google or Apple | Only email is offered |
| A20 | Google account with an address that isn't Gmail or Workspace, the first time | An emailed code is asked for once, then it opens the account with that address or a new one |

## B. Logging a hike

| ID | Flow | Expected |
| --- | --- | --- |
| B1 | On Explore, search a short trail, "I hiked this", today, 2 hr 30 min | Goes straight to ranking, and the time shows on its card in My Rankings. Without a time, the card shows none |
| B2 | Same, for an earlier day | The chosen day is saved; future days can't be picked |
| B3 | Long trail, pick an existing section | Section is logged, not the whole trail |
| B4 | Long trail, choose start and end from the list | New section with a sensible name and length |
| B5 | Long trail, choose start and end on the map | Same result as B4 |
| B6 | Long trail, the whole trail | Whole trail is logged |
| B7 | "Upload a GPX file" on Home, with one of a whole trail | Matched, goes to ranking |
| B8 | Upload a GPX file of part of a trail | Section suggested; accept, change or decline |
| B9 | Upload a file that isn't a GPX, or the same file twice | Clear error; no duplicate hike |
| B10 | Search with no results | Says so |
| B11 | "Record" in the bar at the bottom | App: recorder opens. Web: the bar has no Record, and "Record a hike" on the welcome screen explains that it needs the app |
| B12 | Connect Strava (mock) and sync | Hikes arrive; partial ones ask to be confirmed |
| B13 | Hide a hike, then restore it from Settings | Leaves the staging area, then comes back |
| B14 | Upload a hike that went along several trails, pick two | Each is ranked by itself, with its own distance and time; hiding the hike hides both |
| B15 | Upload a hike on no known trail and name it | Shows "Being checked"; nobody else can find it |
| B16 | As an admin, rename and approve it | Hiker can rank it under the new name; others can find it |
| B17 | As an admin, decline it with a note | Hiker sees the note and can send it in again |
| B18 | Search for Angels Landing and Half Dome | 4.1 mi and 16.4 mi round trip, from the trailhead. The John Muir Trail stays one way. The "I hiked this" sheet and the comparison cards say the same |
| B19 | As an admin, open New routes after importing a park | Trails that start partway along another one, the most incomplete first |
| B20 | Pick another place to start, and save | The map and lengths follow the pick; the trail's page shows the new length; importing again keeps it |
| B21 | Keep a side trail as it is | Nothing changes, and it isn't asked about again |
| B22 | As an admin, answer a trail that the official map shows differently | The map follows the pick. The official line keeps hikes, ratings and sections; importing again keeps the answer |
| B23 | Add a trail that only the official map has, or leave it out | An added one can be searched and hiked under the name given; neither is asked about again |
| B24 | Import a park whose trails are already there under another id or name | Each stays one trail with its hikes and ratings, and search finds it by its other name |
| B25 | Open a trail that needs a permit or is closed, and one of its sections | A notice near the top says so, with the day it was checked and a link to the official page. A screen reader reads all of it |
| B26 | Search for a closed trail, and compare it with another | Both say "Closed now" |
| B27 | As an admin, open trail notices from the profile menu, then add, edit and end one | The trail's page follows. Outside its dates, or once ended, it doesn't show. Other hikers don't see the menu item, and the page's address sends them to the feed |
| B28 | After running `app.add_elevation`, open a trail, one of its sections and a trail in Europe | The climb is beside the distance: there and back for a round trip, one way for the section. The trail in Europe shows none |
| B29 | Search for a loop, a path that leads to a loop, and a trail called a loop whose line ends elsewhere | "3.0 mi", "9.5 mi round trip" with the loop counted once, and "1.2 mi round trip" |
| B30 | Open a trail that people hike through, such as Franconia Ridge or Panorama | "9.0 mi round trip" with the climb right after it, then "4.5 mi one way". Search and the comparison cards say only the round trip |
| B31 | After running `app.add_areas`, search for a name that several trails have, open one, and compare it | Its park or forest is a line of its own in all three. A trail across a park's edge and a route named by a hiker show none |
| B32 | Look at a long trail's sections on its page, in "Which part?" and when matching a hike | Each says once that lengths are one way, not on every section. The whole trail says what its page does |
| B33 | Search for a park | Trails with that in their name, then the others in that park |
| B34 | Import a park again that has a trail starting at its far end, with a section | The trail starts at the road, and its section, places and climb are where they were on the ground. Importing once more changes nothing |
| B35 | Import a park again after a trail in it has closed on OpenStreetMap | It stays as it was, with its hikes and ratings, and the log names it. In a new database it isn't added |
| B36 | Import Yosemite, then search for Forest Route 2S20 and Old Tioga Road | Only Old Tioga Road is there |
| B37 | Run `app.check_closures`, then open trail notices as an admin | A closure from a park, with the park's words, its page and the closed part by mile or place. Hikers see nothing yet |
| B38 | Change its text or dates and publish it, or dismiss it, then run the command again | The trail's page follows the answer. It isn't asked about again |
| B39 | Run the command after the park has reopened the trail | The notice stays until the admin ends it |
| B40 | Run the command without a connection | It says that it couldn't check and that nothing was changed |
| B41 | As an admin, open trail notices when one was checked 30 days ago, and press "I checked the page today" | It moves from "Not checked for a while" to "Showing now", with today as its day |
| B42 | Import Yosemite, then answer for Clouds Rest Trail as an admin in New routes | The map follows the pick. Ending it at Clouds Rest keeps its hikes, ratings and sections, and importing again keeps the answer |
| B43 | Upload a file from a tracker that saves a point every few minutes, on a trail with switchbacks | Matched like any other |
| B44 | Upload a hike with a drive home at the end | "Found a trail", without the drive. Once ranked, its distance and time are those on the trail |
| B45 | Name a hike on no known trail that has a drive home at the end, then look at it as an admin | The map and the length are of the walk only |

## C. Ranking

| ID | Flow | Expected |
| --- | --- | --- |
| C1 | First ever hike | Bucket question, then "first ranked hike" |
| C2 | Second hike | Bucket question, then a comparison |
| C3 | Skip a comparison | Another pair, or finished; scores don't change |
| C4 | Close halfway through | Bucket score is kept, or the hike still shows as needing a rank |
| C5 | Rank hikes 1 to 4 | Scores hidden everywhere, for this hiker |
| C6 | Rank the 5th hike | Scores appear in the feed, My Rankings and trail pages |
| C7 | Winner and loser of a vote | Winner's score goes up, loser's goes down, both within 0 to 10 |
| C8 | Double tap a bucket or a vote | Counts once |
| C9 | Log the same trail a second time | Both hikes count; no second rating; can keep or redo the rating; the feed shows the trail once |
| C10 | Hide a ranked hike, or move it to another trail | Its score and review stop showing on the old trail; restoring brings them back |
| C11 | Rerank a hike, same bucket | Compared again, starting from the score it has; closing early keeps that score |
| C12 | Keep the rating but change the comment | Only the comment changes |
| C13 | Rank a hike | Asks who can see it. Starts on Everyone, or Friends only for a private account |
| C14 | Rerank it, or keep the rating and change who can see it | Starts on the last choice; the score stays when kept |
| C15 | Delete a ranking from the hike's page or the trail page | Asks first. Score and review go, the hike stays and needs ranking; other scores don't change |
| C16 | Hike a trail twice, then open its page | "Your hikes" lists both, each opening its own page, with its review or "Review this hike" |
| C17 | Add photos to a review, then log the trail again without any | The feed post and My Rankings keep showing the photos |
| C18 | Change the date of a hike that has photos | They stay on the trail page and on the feed post |
| C19 | "More" on a hike's page, then "Delete hike" | Asks first. The hike, its review and photos go; it can be restored from Settings |
| C20 | "More" on a trail | Share, want to hike and log a past hike |
| C21 | With two hikes of a trail and one review, delete the reviewed hike, then restore it | The trail stops being ranked, then is ranked again as before |
| C22 | Scroll down a feed of more than 20 posts | Older ones are there before the end is reached; offline, the newest 20 show |
| C23 | Review a second hike of a ranked trail at the same level, pick the other trail in a comparison, then delete that review | The score drops after the choice, and returns to what it was after the delete, with nothing asked |
| C24 | Look at a trail's page and a hike's page with several reviews | One score for each hiker; none on your own hikes |
| C25 | Offline, finish a recording and tap "Review it now", then reconnect | Saved on the phone; the hike is added, then the review; the feed offers "Rank it". A hike that matched no trail waits until one is chosen |
| C26 | Offline, edit a review, change the same review on the website, then reconnect | Nothing is overwritten: the feed shows both and asks which to keep |

## D. Two hikers and the same trail

Ana and Ben each rank the same trail. Both have ranked 5 hikes, for everyone to see, unless the row says otherwise.

| ID | Relationship | Ana's feed | Trail page: circle | Trail page: global | Reviews |
| --- | --- | --- | --- | --- | --- |
| D1 | Neither follows the other | Only Ana's hike | Empty | Average of both | Ben under Global only |
| D2 | Ana follows Ben | Both hikes | Ben's score | Unchanged | Ben under Circle and Global |
| D3 | Ben's own view in D2 | Only Ben's hike | Empty | Same as Ana's | Ana under Global only |
| D4 | Both follow each other | Both hikes, for both | The other's score | Unchanged | Both under both |
| D5 | Ana unfollows Ben | Back to D1 | Empty | Unchanged | Back to D1 |
| D6 | Ben is private and ranks for friends only, Ana's request is pending | Only Ana's hike | Empty | Doesn't reveal Ben's score | Ben's review hidden |
| D7 | Ben approves | Both hikes | Ben's score | | Ben's review visible |
| D8 | Ben rejects, or removes Ana | Only Ana's hike | Empty | | Ben's review hidden |
| D9 | Ben turns his account private | Ana, whom he doesn't follow back, has to ask again. His friends-only rankings stay hidden from her | Empty until he approves | Unchanged | What he ranked for everyone stays public. New rankings start as friends only |
| D10 | Ana has ranked fewer than 5 | Both hikes, no scores | Hidden | Hidden | Text without scores |
| D11 | Ben changes his score by voting | Ben's new score shows | New score | Moves by half the change | |
| D12 | Ana and Ben rank different sections of one trail | Sections appear as separate hikes | Separate | Separate; parent trail unchanged | |
| D13 | Third hiker ranks the trail, followed by nobody | Not in the feed | Unchanged | Average of three | Global only |
| D14 | Fewer than 3 ratings, one for friends only | | | Public ratings only, or no score | |
| D15 | Ana opens Ben's review, or his hike in her feed | His hike's page | | | With his date, distance, time and map. Hikes from Strava show only the review, also in the feed |
| D16 | Ben ranks for friends only; Ana follows his public account, he doesn't follow her | Only Ana's hike | Empty | Counts from 3 ratings | Ben's review and hike hidden |
| D17 | Ben follows Ana back | Both hikes | Ben's score | Unchanged | Ben under Circle only, marked Friends only |
| D18 | Ben's review of a recorded hike, and of one logged by hand | | | | Only the recorded one has a map icon, and only for those who may see it |

A friends-only score counts in the global average only when the trail has 3 or more ratings.

The global average also drives the leaderboard, the trending list on the welcome screen and the score in search results. They should agree with each other.

## E. People

| ID | Flow | Expected |
| --- | --- | --- |
| E1 | Find a hiker by name or handle and follow them (public) | Followed at once |
| E2 | Follow a private hiker | Shows as requested, can be cancelled |
| E3 | Request count on the feed; approve or reject | Count and lists update |
| E4 | Remove a follower; unfollow someone | Gone from both hikers' lists |
| E5 | Turn a private account on and off | Saved after a reload |

## F. Recording on a phone

| ID | Flow | Expected |
| --- | --- | --- |
| F1 | Start, lock the phone and walk | Keeps recording; the point count has grown |
| F2 | Pause for a break, then resume | The break isn't counted as moving |
| F3 | Close the app without finishing, then open it | Carries on by itself and says where nothing was saved |
| F4 | Finish after driving home | Offers to trim the drive; "Keep all" leaves it |
| F5 | Trim both ends by hand | The hike is shorter; the full track stays on the phone |
| F6 | Record in airplane mode, tap "Add to my hikes", then turn it off with the app open | It says it is waiting, then adds itself within about 15 seconds, as one hike |
| F7 | Delete a recording, or discard one, then bring it back | It waits under recently deleted for 30 days, with its track |
| F8 | Delete it for good | Gone from the phone at once, with no copy of its track left |
| F9 | Add a hike, lose the connection before the answer, trim it, then add it again | One hike, with the trimmed track, distance and time |
| F10 | Like F9, but rank the hike on the web before trimming off part of its trail and adding it again | Says that the track doesn't cover the whole trail any more, on the recorder and on the hike's page, until answered |
| F11 | Answer it: keep it, pick another trail, or delete the ranking | Kept as it was; moved, and the old ranking is hidden; or the ranking is gone, and the hike is on the trail it follows or waits in My Rankings |
| F12 | Tap "Start" on a trail that isn't saved | Offers to download it first, or to start without |
| F13 | Start from a trail and walk it | The trail, your position and the way walked on one map; miles to go counts down |
| F14 | Walk well off the trail for a minute, then back | A warning with how far off, which goes once back |
| F15 | Start "Record" without a trail | The same map and time, with miles and pace |

## Saved trails (phone)

| ID | Flow | Expected |
| --- | --- | --- |
| S1 | Open a trail and tap "Offline" in the bar at the bottom | A progress bar, then the arrow in the circle fills in and says "Saved" |
| S2 | Leave the page, or put the app in the background, while it saves | The bar is where the download is on return, and it finishes |
| S3 | Close the app while it saves, then open it | It carries on by itself from where it was |
| S4 | Open a saved trail without a connection, from "saved trails" in the profile | Alerts, map with hill shading and named places, with the date saved |
| S5 | Save a long trail | One tap saves every part, one after the other, each within the providers' size limits |
| S6 | "More", then "Share" on a trail, then "GPX file" or "Link" | The share sheet, or in a browser a download or a copied link. The file has the line and named places. A saved trail needs no connection |
| S7 | "Import a GPX route" under saved trails, with a track or a planned route | It shows on a map and can be saved for offline. Nothing is stored on the server |
| S8 | Open the app without a connection after using it | The feed and rankings as last seen, for up to 7 days. Signing out removes them |
| S9 | Look at the feed, then open the app without a connection | Photos and profile pictures already seen still show |

## Explore

| ID | Flow | Expected |
| --- | --- | --- |
| X1 | Open Explore for the first time and allow location | The map opens where you are, with the popular trails there listed |
| X2 | Same, but don't allow it, or answer late | It opens on the whole US. A late yes moves it to you, unless you have moved the map |
| X3 | Zoom out past a few states | Trails go, and the list says to zoom in. Nothing is asked of the server |
| X4 | Zoom in from there | Dots, then lines, and the list follows the map |
| X5 | Search for a trail, also misspelled, such as "halfdome" | It is found, and the map moves to the results |
| X6 | Search for a park, state or town, then tap it | The map goes there, with its trails |
| X7 | "best hikes in zion" | Zion's popular trails, the most popular first |
| X8 | Tap a trail on the map, and its row in the card | The card names it, then its page opens. Trails that share a path are all listed |
| X9 | The layers button: satellite, topo and parks | The map changes. Places without photos show the standard map, not white. Imports is there only for admins |
| X10 | Leave Explore for Home and come back, or open a trail and go back | The map and list are as they were |
| X11 | On a phone, tap the search field | The results have the room of the map while the keyboard is up. Recent searches show before typing |
| X12 | Explore in a window 1280 wide | The list is beside the map, with the bar under the list |
| X13 | Search for a place along trails, such as "Top of the World" | Trails with that name first, then those that go there, such as West Ridge Trail, which say "passes Top of the World" |

## Trail names (admin)

| ID | Flow | Expected |
| --- | --- | --- |
| N1 | Change the name while reviewing a trail's start or end | The trail has that name; its old one still finds it |
| N2 | A trail reviewed already | Renamed from the server: `PUT /api/v1/admin/trails/{id}/name`. Later imports keep the name |
| N3 | Open any trail page | The trail and its named places on a map |

## Reporting, blocking and legal

| ID | Flow | Expected |
| --- | --- | --- |
| R1 | The three dots on someone else's review, hike or profile, then "Report" and a reason | Thanks, and an admin sees it under "reports" |
| R2 | Same menu, "Block", then confirm | Neither sees the other's profile, reviews or photos, and they stop following each other. Settings, "Blocked hikers", undoes it |
| R3 | Admin: "reports", then keep, remove, or delete the account | The report leaves the list, and the content or account goes as chosen |
| R4 | Write a slur or a threat in a review or a name | Refused with a message, and nothing is saved |
| R5 | Signed out, open /privacy and /terms | Both show |

## G. When things go wrong

| ID | Flow | Expected |
| --- | --- | --- |
| G1 | Server unreachable on each main screen | Says so and offers a retry; never blank |
| G2 | Trail page that doesn't exist | Clear message and a way back |
| G3 | Screen sizes 375, 768 and 1280 wide | Nothing cut off or overlapping |
| G4 | Very long names and comments | Wrap or shorten cleanly |
| G5 | Another hiker's private data through the API | Refused |

## Results: December 23, 2026

Tested at commit `4937b30` with made-up hikers on local servers: web at 375, 768 and 1280 wide, and an iPhone 17e simulator. Section D was also checked through the API.

| Section | Passed | Failed |
| --- | --- | --- |
| A. Signing in | All | |
| B. Logging a hike | All | |
| C. Ranking | C1 to C8 | C9: the feed repeats the trail, and the new rating and comment are dropped |
| D. Two hikers | All but D6 and D10 on screen, with exact averages | D6, D10: scores can be read from the leaderboard and other API answers |
| E. People | All | |
| G. When things go wrong | G2 to G5 | G1: hiker search and Settings say there is nothing instead of showing an error |

Not every row was run on both web and iPhone. On iPhone, B7 to B9, B12, C9, D3, D4, D8, D9, D11 to D13, A6, G1 and G3 weren't tried on screen.

Not tested: a real phone, Android, real Strava, landscape, large text and screen readers.

## Retest after fixes: December 23, 2026

The problems above were fixed on top of `4937b30` and retested in part.

| Flows | How | Result |
| --- | --- | --- |
| C9, C10, D6, D10, D14 and the rest of the score rules | Backend tests (194 passed) and API calls | Passed |
| C9, C10 parallel and repeated requests | 8 identical requests at once against a local server | One hike, one rating, one vote |
| C9, D2, D10, E2, G1 | Web in the built-in browser, mostly at 375 wide | Passed |
| Feed, empty feed and sign out confirmation | Web at 1280 wide | Passed |

Not tested after the fixes: iPhone and Android on screen (both bundles build), including the search keyboard and the tall sheet fixes; web at 768 wide.

## New flows: December 24, 2026

| Flows | How | Result |
| --- | --- | --- |
| B14 to B16 | Web at phone width, and backend tests | Passed |
| B17 | Backend tests | Passed |
| C9, C11, C12 | Web at phone width, and backend tests. C12 was tried on screen only with the comment left as it was | Passed |

Not tested: these flows on iPhone or Android on screen, and section F on a real phone.
