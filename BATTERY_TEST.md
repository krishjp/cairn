# Battery test for the hike recorder

This protocol compares the recorder's presets with each other and with AllTrails, on one phone.

**No results exist yet.** Until the table at the end is filled in, don't claim that Ometto uses less battery than anything. AllTrails' help page says "tracking apps typically use 10-15% of your phone's battery per hour" ([source](https://support.alltrails.com/hc/en-us/articles/360019244951), checked 2026-12-23). That is a rule of thumb for tracking apps in general, not a measurement of AllTrails, so it can't stand in for the AllTrails runs below.

## Presets

| | Detailed | Balanced | Saver |
|---|---|---|---|
| Accuracy asked for on iOS | best | 10 m | 10 m |
| Accuracy asked for on Android | high | high | high |
| Time between fixes (Android only) | 1 s | 3 s | 5 s |
| Distance between points | 1 m | 3 m | 5 m |
| Delivered to the app | at once | every minute | every minute |
| iOS may pause when you stop | no | no | no |
| Android foreground service | yes | yes | yes |

Saver is what Balanced used to be, the level that recorded well on a real hike.

What to expect from the settings, from reading expo-location 19's source:

- iOS ignores the time between fixes. Apple says both a lower accuracy and a longer distance between points can save power, but [gives no figures](https://developer.apple.com/documentation/corelocation/getting-the-current-location-of-a-device) (checked 2026-12-25). Expect accuracy to matter more; the other settings mostly wake the app less often.
- Delivering in groups keeps fixes in memory until they are handed over. If the app is killed, Balanced and Saver can lose about the last minute, plus up to 30 seconds waiting to be written.
- All presets use the Android foreground service. Without it, Android gives a backgrounded app only a few fixes an hour.
- While the tracking screen is open it also follows your position for the map, which uses more than recording alone. Run the battery test with the phone locked.

## 1. Install a release build

Use a **release** build. A debug build runs slower code and keeps a connection to the computer, so its numbers don't count. The export records which one was used (`debugBuild` in `session.json`).

You need Node 22.18 or newer. For an iPhone you also need Xcode, CocoaPods (`brew install cocoapods`) and an Apple ID for signing. For Android you need Android Studio. Expo Go won't work.

```bash
cd frontend && npm install
```

iPhone, connected by cable:

```bash
npx expo run:ios --device --configuration Release
```

Android, connected by cable with USB debugging on:

```bash
npx expo run:android --device --variant release
```

Open the recorder with "Record a hike" on the first screen, which needs no account, or with "Record" in the bar at the bottom once signed in. On iPhone, choose "Allow While Using App", then "Change to Always Allow" if asked, and leave Precise Location on.

## 2. Check that it records (15 minutes, once per phone)

1. Start **Detailed**, lock the phone and walk for 10 minutes.
2. Unlock. The point count should have grown, and the last point should be recent.
3. Swipe the app away and open it again. It should carry on by itself and say where nothing was saved. Walk another minute, then press **Finish** and confirm.
4. Press **Export**, unzip, and open `track.gpx` in any GPX viewer. There should be one track with a break where the app was closed.

### Offline

Recording has to work with no signal, so check it that way too:

1. Turn on airplane mode, with Wi-Fi off. Swipe Ometto away and open it again.
2. Open the recorder, record a 5-minute walk with the phone locked, then finish it.
3. Export and choose "Save to Files" (iPhone) or a local folder or file app (Android). All of it should work before you turn airplane mode off.

GPS works in airplane mode, but the first fix can take several minutes, because the phone can't download satellite data. Start outdoors with a clear view of the sky, and check that points are arriving before you lock the phone.

Don't start the battery runs until both checks work.

## 3. Battery runs

### What to compare

| Run | What it is |
|---|---|
| Idle | Same walk, nothing recording. Shows what the phone uses anyway. |
| Detailed, Balanced, Saver | One preset each |
| AllTrails | Recording with Navigate, map already downloaded |

Do each at least **3 times**. If that is too much at first, do Idle, Detailed, Saver and AllTrails, and add Balanced later.

Run only one at a time. Two apps recording together share the GPS, so neither number means anything.

### Keep the same every time

- The same phone, OS version, app versions and walk, at about the same pace and time of day
- **At least 2 hours.** Battery is only shown in whole percents, so each run is off by up to about 1 point: 0.5% per hour over 2 hours, but 2% per hour over 30 minutes.
- Start at the same charge, between 80% and 90%, unplugged for 10 minutes first. The top few percent often drain unevenly.
- Low Power Mode or Battery Saver off, Bluetooth accessories and watches disconnected, all other apps closed
- Airplane mode the same for every run. On is the more repeatable choice; download the AllTrails map first.
- The phone in the same pocket, and not much warmer or colder than on the other days
- Screen off for the whole run. Look only at the start and the end.

Change the order between rounds (for example Idle, Detailed, Saver, AllTrails, then AllTrails, Saver, Detailed, Idle), so that weather or an ageing battery doesn't always favour the same one.

### Each run

1. Read the battery % **from the status bar**. For Ometto, open **Battery test** under the Start button and type it in before pressing **Start recording**. For Idle and AllTrails, write it down with the time.
2. Start, lock the phone, walk. Don't pause: a paused recorder has location turned off.
3. At the end, unlock and read the battery % first, then stop (**Finish** in Ometto).
4. For Ometto, open **Battery test** on the finished recording, type in the end %, then **Export** and save the zip. For AllTrails, export the GPX too.
5. Note anything odd: a call, screen use, rain, a different pace. Leave out a run where the screen was on for more than about a minute, and say why.

Use the status bar number because iOS 17 and later gives apps a battery level rounded to about 5% ([Apple forum thread](https://developer.apple.com/forums/thread/732903)). `battery.csv` is still useful for the shape of the drain, and for checking that the phone wasn't charging or in Low Power Mode.

## 4. Results

Battery per hour = (start % − end %) ÷ hours. Subtract the average Idle rate to get what recording itself costs.

| Date | Run | Phone, OS | Start % | End % | Hours | % per hour | Distance (m) | Notes |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |

`session.json` has the distance (`trackMeters`), number of points and times the app was woken.

Before drawing a conclusion:

- Compare the full spread of runs, not just averages. If two options' ranges overlap, the result is "no difference found".
- Check the track as well. A preset that uses less battery but cuts corners isn't a win, so compare its distance and shape with the Detailed runs.
- The result holds for this phone and OS. Say so when quoting it.

## What is in an export

| File | Contents |
|---|---|
| `track.gpx` | The track, without anything trimmed off. A pause or break in recording is a new segment. |
| `battery.csv` | Battery level, charging state, Low Power Mode, whether the app was on screen, points and wakeups, about once a minute or once per delivery if that is less often |
| `points.csv` | Every point with its reported accuracy |
| `session.json` | Preset, exact settings, phone, typed-in battery %, distance. `trackMeters` covers everything recorded; `hike` covers the trimmed hike |

`battery_state`: 1 unplugged, 2 charging, 3 full, 4 plugged in but not charging.
