# Mobile extension (device management, Android, iOS)

Status: idea, not scheduled for a version yet. This note collects what we know so that a later version can pick it up.

## Goal

Let a user see one goal's progress across their PC **and** phone: "studied 2h today" should count time spent in study apps on the phone too.

## Principles we keep

- **Local first.** Raw usage (which apps, when) stays on the device that recorded it. The server only receives what it already receives from the PC:
  goal name/target/weekdays/period and **minutes per goal per day per device** (see [data-handling.md](../../data-handling.md)).
- **Links stay on the device.** Which apps belong to which goal is decided on each device (a phone has different apps than a PC) and is never uploaded.
- Login stays optional on the PC. A phone companion that wants to sync needs the same account.

## What already exists

- **Per-device progress.** The server stores one row per (goal, device, day) and sums them (`PUT /progress`, `GET /progress`). Each device writes only its own rows,
  so adding a phone needs no new sync model.
- **Device ids** are random UUIDs created by the device (no hardware ids). The server keeps no device names.
- **Device API.** `GET /devices` (devices that sent progress, last sent time, row count) and `DELETE /devices/{id}`. Up to 10 devices per user.
- **Device management screen** exists in the PC app but is hidden from the menu: `GET /devices` is deployed, but devices are only random ids, so a list is hard to use.
- Known limitation: using two devices at the same time double-counts (the definition is "sum of per-device active time").

## Step 0 — Device management (do this first)

Planned for 1.0.0 (#7 in [1.0.0.md](../1.0.0.md)): device kinds and a display table that new kinds extend without changes. The notes below are the original idea.

- Show the menu entry again (`GET /devices` is already deployed) once devices are recognizable (below).
- Make devices recognizable without sending names: keep a user-chosen label **on each device**, and add a coarse `kind` (`windows` / `android` / `ios`) that the
  server may store (not identifying). Show "this device" and "last synced".
- Removing a device deletes its rows (already supported). Decide what happens when a removed device syncs again (today it re-creates its rows).

## Step 1 — Android companion

- **Recording.** Android exposes per-app foreground events through `UsageStatsManager` / `UsageEvents` once the user grants *Usage access*
  (`PACKAGE_USAGE_STATS`, a special access the user enables in system settings — not a normal runtime prompt). From resume/pause events we can compute
  per-app foreground minutes per day. There is no direct "idle" signal like the PC's last-input time; screen on/off and keyguard events are the closest.
- **Goal minutes on device.** The phone app links goals to apps locally, computes minutes per goal per day with the same definition as the PC (active foreground time
  of linked apps), and uploads only those minutes with `PUT /progress`.
- **Background work.** Periodic work (e.g. `WorkManager`, minimum interval ~15 min) is enough: minutes per day do not need real-time sync.
- **Store policy.** Google Play reviews apps that use usage access; check the current policy before building. A sideloaded build is fine for a first trial.
- **Tech choice (open).** Native Kotlin keeps usage-stats code simple; a cross-platform shell (or reusing the web UI in a WebView) saves UI work. The
  recording part is native either way.

## Step 2 — iOS (feasibility first)

iOS does not let an app read other apps' usage. The Screen Time APIs (`FamilyControls`, `DeviceActivity`, `ManagedSettings`) are the only route, and they are
designed so the app **never sees** which apps were used or for how long:

- The user picks apps with a system picker; the app only gets opaque tokens.
- A `DeviceActivityMonitor` extension can be told "notify me when the selected apps reach N minutes today". That event is the only signal the app can act on.
- `DeviceActivityReport` can *display* usage, but the data stays in a sandboxed extension and cannot be sent to a server.
- Using these APIs requires the Family Controls entitlement, which needs Apple's approval for distribution.

So on iOS we could at best report **thresholds** ("reached 30 min / 60 min today") and turn them into bucketed minutes — not exact minutes. Manual check-ins or
Shortcuts automations are the fallback. Verify all of this against Apple's current documentation before planning; the APIs and the review rules change.

## Data model notes

- No server change is needed for Android minutes. iOS bucketed minutes fit the same row (minutes), but the UI should say they are approximate.
- If phones join, consider a per-device `kind` and an API version bump (server first, then apps — see [server.md](../../server.md), rule 2).
- Double counting across devices stays a documented limitation unless we add time ranges to progress rows (which would send more data to the server).

## Open questions

- Do we need goals that exist only on the phone?
- Should alerts (local rules today) also exist on the phone, and do they need to know the PC's minutes?
- Login on the phone: same Google flow with a mobile OAuth client.
