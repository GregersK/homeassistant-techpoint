# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.13.0] - 2026-12-22

### Changed
- **Fewer requests to the controller.**
  - Data that no enabled entity uses is no longer fetched. An installation
    without user-defined I/O and intrusion areas/zones goes from 36 to 8
    requests per minute with the default intervals; disabling entities you
    don't need stops their polling too.
  - Realtime events refresh each data type at most every 5 seconds. A busy
    door could make the doors be read 24 times a minute, now 12.
  - Everything except the inputs takes at most about 15% of the controller's
    time, so a slow controller is polled less often instead of being kept
    busy. The inputs keep their interval.
  - `homeassistant.update_entity` reads only that entity's data instead of
    everything.
- **Commands show in Home Assistant faster**, typically after 1-2 seconds
  instead of about 10.
  - The controller carries out a command after it has answered it, so the
    refresh right after a command read the old state, and the new one was not
    shown until the next poll. The state is now read back after half a second,
    and again until the change shows.
  - A command no longer waits behind a queue of polls, only for the request in
    progress.
- Entities are only written when something changed, instead of on every poll.
- Diagnostics include the number of requests per minute and the response time
  of each endpoint.
- **Realtime events are now on by default for LAN**, as documented. Until now
  they only started after the options had been opened and saved once, so
  changes made on the controller showed at the next poll. A webhook that
  another system uses on the controller is left alone, unless you turn
  realtime events on in the options yourself.
- `techpoint.call_api` is for admins only.

### Removed
- `techpoint.aia_update_zone` and `techpoint.aia_update_area`. They never
  worked: TechPoint's API can't change intrusion zones or areas.

### Fixed
- **Access created with the example package may never have expired.** The
  package set *Valid from* and *Valid to* on the card, but in TechPoint's API
  they belong to the cardholder. They are now set there. The times were also
  sent as UTC without being converted, which made them one to two hours late
  in Denmark. **Copy the new `examples/techpoint_access_package.yaml`, and
  check the validity of cardholders created with the old one.**
- An area in alarm showed as armed. It now shows as *Triggered*.
- Services that do something failed when called without a `response_variable`,
  e.g. from a normal automation. The example dashboard's buttons for threat
  level, global door control and deleting a cardholder failed for that reason.
- `techpoint.call_api` and `techpoint.events_get` failed with
  `NotImplementedError`. `events_get` leaves out card numbers and chip serials.
- Listing cardholders returned nothing usable when there were none.
- With realtime events off, the integration deleted the controller's webhook at
  every start, also when it belonged to another system.
- If the controller did not answer while Home Assistant started, the
  integration was set up without any entities until it was reloaded. Setup is
  now retried automatically.
- A single failed request for data with a 60-second interval (alarm zones,
  global door control, threat level) still cleared it after 30 seconds. It is
  now retried after 5 seconds and only cleared if it keeps failing.
- An unresponsive controller is checked with one request every 10 seconds
  instead of a request for every data type.

## [0.12.2] - 2026-12-08

### Fixed
- **Entities briefly going unavailable for a few seconds.** Since 0.11.1 a
  single failed request emptied that data type at once: one failed door poll
  made every door lock unavailable until the next door poll, and one failed
  input poll left the inputs unknown and paused them for 10 seconds. With the
  faster polling this happened more often, typically when the controller
  closed a keep-alive connection just as it was reused.
  - Read requests (GET, and the POSTs that only carry a filter) are resent once
    on a fresh connection when the connection was dropped or reset. Commands
    such as opening a door are never resent.
  - A failed poll keeps the last known values. Data is only cleared once that
    data type has kept failing for 30 seconds, so a real outage still shows.
  - The first failure is retried at the next regular poll instead of after a
    10-second pause, and is logged at debug level; repeated failures still back
    off and log a warning.

## [0.12.1] - 2026-11-29

### Changed
- **Slaves can no longer be added.** Only the master of a multi-TechPoint
  system can be set up; it covers the whole system. If setup targets a slave
  (detected after login from the controller's `GET /techpoints`), it is
  refused and the form is filled in with the master's address and name, so
  only the password has to be entered again. This replaces the 0.12.0 warning
  that could be confirmed anyway.
- **New logo** from TechSolutions. `brand/icon.png` (256×256) and
  `brand/icon@2x.png` (512×512) use it; the old photo-based `logo.png` /
  `logo@2x.png` are removed, so Home Assistant falls back to the icon wherever
  it shows a logo. The legacy images in the integration folder and the
  repository root are updated too.

## [0.12.0] - 2026-11-29

### Added
- **Controllers are found automatically on the LAN.** TechPoint controllers
  don't announce themselves over mDNS or SSDP and have no common MAC prefix, so
  the integration now uses the same UDP broadcast search as TechSolutions' own
  tool (port 7020, `InitialBroadcast` / `InitialBroadcastResponse`).
  - Choosing LAN in setup searches first and lists the controllers that
    answered (name, address, firmware version); picking one fills in the
    address and name, so only the login is left. "Enter address manually" is
    always available.
  - While the integration is installed, Home Assistant searches every 15
    minutes and offers new controllers under *Discovered*. Controllers that are
    already set up (or ignored) are skipped.
  - **Master/slave systems:** only the master is normally added. Once it is
    set up, the integration reads the system's controllers from the master
    (`GET /techpoints`) and no longer offers its slaves. Choosing a slave in
    setup shows a warning naming its master, but can still be confirmed.

### Changed
- TechPoint is now in the HACS default store. The README install section now
  starts with the HACS search (plus a "open in HACS" button), and keeps the
  custom repository steps as a fallback.
  - `discovery.py` can be run on its own (`python3 discovery.py`) to test the
    search from any computer on the controllers' network.
- The protocol was reconstructed from the vendor tool and verified against two
  controllers on firmware 3.019.006. Manual setup works as before.

## [0.11.1] - 2026-11-15

### Changed
- **Separate update interval per kind of data**, set under Options: inputs
  (default 4 s), outputs (10 s), doors (10 s), alarm areas (10 s), alarm zones
  (60 s), and other controller state such as global door control and threat
  level (60 s, the existing *Update interval* setting). The coordinator wakes up
  exactly when the next one is due, so most wake-ups send a single small
  request. Existing installations keep their stored values for inputs and
  "other"; check them under Options after upgrading.
- Commands from Home Assistant refresh only what they changed (a door button
  refreshes doors, an output switch refreshes outputs, and so on) instead of
  everything.

### Fixed
- **Brand logo size.** `brand/logo.png` was 512×512, but hassfest requires a
  logo's shortest side to be 128–256 px. That is only a warning for custom
  integrations, but HACS's inclusion check fails new repositories on it. The
  logo is now 256×256, and the 512×512 version is kept as `brand/logo@2x.png`
  for high-resolution screens.
- **Realtime events no longer trigger a full refresh.** Every forwarded webhook
  event used to refresh all data, including error and uncategorized events. If
  the controller logs events for API calls, that turned polling into a loop
  that fetched everything about every 10 seconds regardless of the configured
  interval. Events now refresh only what they concern (door events → doors,
  I/O events → inputs and outputs, alarm events → areas and zones, tamper →
  doors and zones), and error/other events trigger no refresh at all.
- After the controller has been unreachable, everything that backed off during
  the outage is retried as soon as it answers again, instead of each data type
  waiting out its own backoff (up to 5 minutes for the inputs). The first
  retry after a failure is now after 10 s instead of 30 s.

## [0.11.0] - 2026-11-13

Security and privacy fixes from the HACS review, and a much lighter load on the controller.

### Performance
- **The integration no longer overloads the controller's web service.** Each poll
  used to send 12 HTTPS requests to the controller at the same time (door, area
  and zone config plus status, API info, inputs, outputs, cardholder count,
  global door control, threat level), every 10 seconds by default.
  - Requests are now sent one at a time over a reused connection, instead of up
    to 12 in parallel.
  - Door, area and zone configuration (names) is cached for 15 minutes, and API
    info and the cardholder count are refreshed every 15 minutes; each poll
    only fetches live status (7 requests).
  - Webhook events now trigger an immediate (debounced) refresh, so state
    changes show up right away without fast polling.
  - **User-defined inputs have their own, fast schedule** (new option *Input
    update interval*, default 5 s): most polls fetch only the inputs, one small
    request. Everything else is fetched on the normal update interval, whose
    default for new installations is now 60 s instead of 10. Existing
    installations keep their setting; change it under Options. A command from
    Home Assistant or a webhook event still refreshes everything at once.
  - With the defaults that is roughly 26,000 small, sequential requests per
    day, down from about 104,000 requests in bursts of 12.

### Security
- **Webhook only accepts the controller.** Calls whose source address is not the
  configured controller are rejected with HTTP 403, so a leaked URL can no longer
  be used to inject fake access-granted or alarm events. The webhook is registered
  with `local_only=True` (not reachable through Home Assistant Cloud), and its id
  is now a random token stored in the config entry instead of `techpoint_<entry_id>`.
  The new URL is pushed to the controller automatically on the next start.
- **No credential data leaves the integration.** Card numbers and chip serials
  (event detail types 1503, 1504, 1506) are stripped from the event before it
  reaches state attributes, the recorder, the `techpoint_event` bus event or the
  event log. The bus event no longer carries the `raw` event.

### Removed
- The **Webhook URL** sensor, which showed the URL to every user. It is removed
  from the entity registry on upgrade. The URL is still shown in the options
  form, which only admins can open.
- `card_badge` and `chip_serial` attributes on the *Latest event* sensor, and
  the same fields on *Last event* and in the *Event log*.
- Arm home and arm custom bypass on the area alarm panels. TechPoint's API has
  no command for them, so the buttons raised `NotImplementedError`. Partial-set
  and isolated states reported by the controller are still shown.

### Changed
- The *Event log* sensor's `events` and `last` attributes are excluded from the
  recorder (the full log is far over its 16 KB attribute limit).
- Diagnostics now redact the cloud `username`, `device_id` and webhook id/URL,
  and include only a non-personal summary of the latest event (no cardholder or
  operator name, no details).
- The webhook URL is no longer written to the log at info level.

## [0.10.4] - 2026-09-26

### Changed
- Devices now link to the controller with `via_device_id` instead of the
  identifier-based `via_device`, which HA 2026.8 deprecated (devices are now
  scoped to a single config entry, so identifiers no longer point at one device
  unambiguously). Custom integrations only get a warning today, but it becomes
  an error in HA 2027.8. The controller's device id is taken from the
  `async_get_or_create` result in `async_setup_entry`. On HA releases older than
  2026.8, which don't accept `via_device_id`, `via_device` is still used.

## [0.10.3] - 2026-09-26

### Fixed
- **Areas/zones/inputs/outputs going permanently "Unknown" after a single transient
  API hiccup, requiring an integration reload to recover.** The coordinator used
  to permanently disable a data type (e.g. "areas") for the rest of the running
  session on its very first fetch failure — even a one-off network blip that had
  nothing to do with the TechPoint controller itself. Since that data type was
  never fetched again, its snapshot list stayed empty forever, and every entity
  backed by it (e.g. all intrusion-area alarm panels) showed "Unknown" state
  indefinitely. Replaced the permanent per-key disable with a self-healing
  exponential backoff (30s → 60s → 120s → 300s, capped): a resource that fails
  now automatically retries and recovers within at most 5 minutes on its own,
  no reload required.

## [0.10.2] - 2026-08-13

### Fixed
- Entity "name stutter" under `device_grouping: item`. HA composes the displayed
  friendly name as `f"{device_name} {entity_name}"`; since each door/zone/area/
  input/output already gets its own device named after itself in that mode (e.g.
  "Dør Hjejlebakken"), entities that also embedded the same label in their own
  `name` (e.g. the lock, or "Dør Hjejlebakken (Status)") produced doubled names
  like "Dør Hjejlebakken Dør Hjejlebakken (Status)". Added `entity_name()` in
  `device.py`, which is grouping-aware: under `item` grouping the entity that is
  the primary representation of its device (lock, output switch, input sensor,
  zone sensor, area alarm panel) now returns `None` (bare device name), and
  secondary entities (door status/mode/pulse/open/sabotage) return just their
  short suffix ("Status", "Tilstand", …) instead of repeating the door name.
  Under `device_grouping: type` (the default, where many items share one
  device) behavior is unchanged — the item's own label is still needed there
  to tell entities apart.

## [0.10.1] - 2026-08-13

### Fixed
- **Breaking on HA 2026.8**: `TechPointCoordinator` never passed `config_entry` to
  `DataUpdateCoordinator.__init__`. HA 2026.8 removes the deprecated `ContextVar`
  fallback that used to infer the coordinator's config entry automatically —
  without an explicit `config_entry`, coordinator init now raises and the
  integration fails to load. Fixed by threading the `ConfigEntry` through
  `TechPointCoordinator.__init__` and passing `config_entry=entry` explicitly.
- `strings.json` had drifted out of sync with `translations/en.json` (missing the
  `entity.sensor.*` block and `options.step.init.data.event_log_max`, plus a
  stale options description without the webhook placeholders actually used by
  `config_flow.py`). Since `strings.json` is the schema source of truth for
  hassfest and for other-language fallback, re-synced it to match `en.json`.

### Changed
- Added `PARALLEL_UPDATES = 1` to `switch`, `lock`, `select`, and `button` —
  the four platforms that write to the controller — so entity actions are
  serialized instead of firing concurrently against the same LAN device.

## [0.10.0] - 2026-06-20

### Added
- New service `generate_dashboard_yaml`: builds ready-made Lovelace cards from the
  entities currently registered for an entry — one "entities" card per door (lock,
  open/sabotage sensors, mode select, pulse button), plus grouped cards for outputs,
  inputs, zones, and one alarm-panel card per intrusion area. Returns the YAML
  (and the raw card list) so it can be pasted into a dashboard's raw YAML editor.
- New service `cleanup_stale_entities`: removes entities for doors/zones/areas/IO
  that no longer exist on the TechPoint controller (e.g. a door was deleted there),
  then removes any devices left empty by that.
- Automatic background cleanup: the integration now also runs this stale-entity
  check itself after every successful poll, removing an entity only once its
  underlying object has been confirmed missing for several consecutive polls (so
  a single transient API failure can never cause an entity to be deleted).

## [0.9.1] - 2026-06-12

### Fixed
- Output toggle (switch turn_on/turn_off) still failing with 400 "RapidJson internal
  assertion failed". Three bugs in the POST body for `set_io_userdefined` (now verified
  against the official TechPoint Swagger v1.13.0 spec):
  1. `ids` was a plain integer — must be an **array** of objects.
  2. `id` inside each item must be a **string** (`"1"`), not an integer.
  3. `status` was at the body root — must be **inside** each array item.
  Correct body: `{"ids": [{"id": "<str>", "status": 0|2}]}`.

### Changed
- `list_doors`, `list_areas_status`, and `list_zones_status` now fetch config and status
  concurrently with `asyncio.gather`, halving per-poll round-trip time for those endpoints.
- Added official TechPoint API Swagger spec (`docs/swagger.yaml`) to the repository.

## [0.8.5] - 2026-05-05

### Fixed
- Output toggle (switch turn_on/turn_off) was failing with 400 "RapidJson internal
  assertion failed". Two bugs in the POST body for `set_io_userdefined`:
  1. `id` was sent as a string (`"1"`) instead of an integer (`1`) — RapidJSON's
     C++ type assertion fires when it reads the wrong JSON type.
  2. Wrapper key was `ids` instead of `ios` per TechPoint's API schema.
  Body is now `{"ios": [{"id": <int>, "status": 2|0}]}`.
- Updated `services.yaml` example body to match the corrected format.

## [0.8.4] - 2026-05-05

### Fixed
- IO userdefined: TP firmware parses the request body even on GET and rejects
  the empty `{}` default body with 400 "Expected ioFilter member". `get_io_userdefined`
  now sends `{"ioFilter": {"ioType": N}}` as the body alongside the `?ioType=N`
  query param, so it works on every firmware variant.
- Diagnostics no longer triggers a "blocking call to import_module" warning at
  HA startup. Switched from `homeassistant.helpers.redact.redact_data` to
  `homeassistant.components.diagnostics.async_redact_data` — the canonical
  helper that's eagerly loaded by HA's diagnostics component.

## [0.8.3] - 2026-05-05

### Fixed
- Same fix as v0.8.2 — re-released to ensure HACS picks up the updated manifest
  and resolves the 415 "Content type must be application/json" errors on
  `GET /info/api`, `GET /config/io/userdefined`, etc.
- All requests now send `Content-Type: application/json` and a valid JSON body
  (defaulting to `{}` when no body is provided), satisfying TechPoint's
  RapidJSON parser on every endpoint.

## [0.8.2] - 2026-05-05

### Fixed
- Reverted v0.8.1 change that removed `Content-Type: application/json` from GET requests.
  TechPoint requires `Content-Type: application/json` on **all** requests (including GET),
  and its RapidJSON parser also requires a valid JSON body when that header is set.
  `_request()` now always sends `Content-Type: application/json` and falls back to an
  empty `{}` body when no explicit body is provided, satisfying both constraints.
- This resolves 415 "Content type must be application/json" errors on `GET /info/api`,
  `GET /config/io/userdefined`, and all other GET endpoints introduced by v0.8.1.

## [0.8.1] - 2026-05-04

### Fixed
- IO userdefined endpoint now matches official TechPoint Swagger v1.13.0 spec:
  `GET /config/io/userdefined?ioType=N` (where N is 28 for inputs, 29 for outputs).
- `_request` no longer sends `Content-Type: application/json` on requests without a body.
  This was causing TP's RapidJSON parser to attempt to parse the empty body and fail
  with 400 "Could not parse input" on every GET that used the JSON content header.

### Note
- Response field is `iotype` (lowercase) per spec, not `ioType` — coordinator now reads
  the correct field name. Other fields per spec: `id` (int), `name`, `techpoint`,
  `state` (0=passive, 2=active), `statename`, `time`.

## [0.8.0] - 2026-05-04

### Fixed
- IO userdefined read endpoint now probes three candidates because TechPoint requires a valid JSON body on every request (RapidJSON parser):
  1. `GET /config/io/userdefined` with body `{}`
  2. `POST /config/io/filter` with `{"ioFilter": {"ioType": N}}`
  3. `POST /management/io/status` with `{"ioFilter": {"ioType": N}}`
- Each probe attempt is logged at DEBUG level so the working endpoint can be identified per firmware version.
- IO records normalized on read: `id` populated from `ioId`/`ioID` fallback, `name` from `ioName`/`displayName`/`text`.
- Cardholder count sensor: `list_card_holders_filter` now returns raw response so coordinator can read the `count` field.

### Note
- Supersedes v0.7.7 — the v0.7.7 GitHub release was tagged on a commit where `manifest.json` was still `0.7.6`, so HACS would install it as 0.7.6.

## [0.7.7] - 2026-05-04

### Fixed
- IO userdefined read endpoint now probes three candidates because TechPoint requires a valid JSON body on every request (RapidJSON parser):
  1. `GET /config/io/userdefined` with body `{}`
  2. `POST /config/io/filter` with `{"ioFilter": {"ioType": N}}`
  3. `POST /management/io/status` with `{"ioFilter": {"ioType": N}}`
- Each probe attempt is logged at DEBUG level so the working endpoint can be identified per firmware version.

## [0.7.6] - 2026-05-04

### Fixed
- IO userdefined read endpoint changed from `POST /config/io/userdefined` (setter-only → 400 "Expected ids member") to `GET /config/io/userdefined` without query params, with client-side filtering by `ioType`. `GET ?ioType=N` caused 400 "Could not parse input".
- IO records normalized on read: `id` populated from `ioId`/`ioID` fallback, `name` from `ioName`/`displayName`/`text` — covers firmware field name variations.
- Cardholder count sensor: `list_card_holders_filter` now returns raw response so coordinator can read the `count` field (previously only returned records list, losing `count`).

## [0.7.5] - 2026-05-04

### Fixed
- IO userdefined endpoint: `/config/io/userdefined/filter` returned 404,
  reverted to `/config/io/userdefined` with `{"ioFilter": {"ioType": N}}` body
- Coordinator now disables a failing optional fetch (areas, zones, IO,
  cardholders) for the rest of the session after first failure, so the
  TechPoint controller's error log no longer fills with repeated 400/404
  responses every poll cycle. Reset on integration reload.

## [0.7.4] - 2026-05-04

### Added
- **User-defined Inputs** as `binary_sensor` entities (ioType 28) — active when state=2
- **User-defined Outputs** as `switch` entities (ioType 29) — toggle active/passive via HA
- **Cardholder count** sensor on the controller device
- **I/O and System control** view in example dashboard (4-view multi-tab layout)
- **Cardholder management** and **Create access** views in example dashboard
- Card numbers shown in cardholder dropdown (e.g. `Name (12345, 67890)`)
- New scripts: `techpoint_apply_threat_level`, `techpoint_global_door_open`, `techpoint_global_door_release`
- Threat level dropdown (`input_select`) with options 0–4 in access package
- Event categories default to `true` for new LAN installations
- Webhook `registered_at` timestamp and `event_filter` exposed as sensor attributes
- I/O state change events added to webhook event filter (keyword: output/input/relay/digital)

### Fixed
- Webhook POST body now correctly wrapped in `{"eventWebHook": {...}}` — previously returned 400
- User-defined I/O fetch changed from `GET ?ioType=` to `POST /filter` with body — fixes 400 errors flooding TechPoint event log every poll cycle
- Webhook no longer deleted on integration reload/update — only removed on true uninstall (`async_remove_entry`)
- HACS zip structure fixed: files now at zip root, resolving "Integration not found" after update
- Removed non-existent `email`/`phone` fields from cardholder create/update package scripts

### Changed
- `Platform.SWITCH` added to `PLATFORMS` list
- Coordinator uses `asyncio.gather(return_exceptions=True)` for resilient multi-fetch
- `device.py` extended with `input`/`output` kind branches for `build_device_info()`
- Release workflow (`release.yml`): zip built with `cd custom_components/techpoint && zip -r ../../techpoint.zip .`

## [0.5.2] - 2026-03-21

### Added
- Faroese (fo), Ukrainian (uk) and Kalaallisut/Greenlandic (kl) translations

### Fixed
- Danish (da) translation: replaced English words with proper Danish equivalents (Auth type → Godkendelsestype, Device ID → Enheds-ID, Devices → Enheder, Realtime → Realtid, Eventlog → Hændelseslog, copy/paste → kopiér/indsæt)
- Completed all previously partial translations (de, el, es, fi, is, it, nl, no, pl, sv) — only door mode states were translated before; all config flow, options and sensor strings are now fully translated

## [0.5.0] - 2026-03-21

### Changed
- Version bump to 0.5.0 for first public HACS release
- Added `hacs.json` for HACS integration store compatibility
- Updated `manifest.json` documentation URL to GitHub repository

### Fixed
- Removed duplicate `add_update_listener` registration in `async_setup_entry`
- Translated all Danish error messages in API clients to English
- Cloud mode diagnostics now reports configuration correctly without webhook setup
- Silent `except: pass` blocks in unload path now emit debug log entries

## [0.4.7] - 2025-03-01

### Fixed
- Removed duplicate `add_update_listener` registration in `async_setup_entry`
- Translated Danish error messages in API clients to English for international compatibility
- Cloud mode diagnostics now correctly reports configuration even without webhook setup
- Silent `except: pass` blocks in unload path now emit debug log entries

### Changed
- `manifest.json` documentation URL updated to GitHub repository
- Added `hacs.json` for HACS integration store compatibility

## [0.4.6] - 2025-02-15

### Fixed
- Cloud auth error messages now show device online status when `jwtToken` is missing
- LAN and Cloud API error messages unified to English

## [0.4.5] - 2025-02-01

### Added
- Real-time WebHook support for LAN mode (instant event updates)
- Device grouping options: group by type or per-item
- Full Danish translation (da) support
- Support for multiple TechPoint instances in Home Assistant
- Controller device in device registry (like Shelly devices)
- Automatic cleanup of orphan devices from legacy versions

### Changed
- Refactored API client factory to support both cloud and LAN cleanly
- Improved device naming and organization
- Enhanced error handling for SSL verification failures

### Fixed
- Device name conflicts when using grouped devices
- Service registration on multiple integration instances
- WebHook cleanup on integration unload

## [0.4.0] - 2024-12-15

### Added
- Basic cloud and LAN mode support
- Lock, Select, Button, Alarm Control Panel, Binary Sensor, Sensor platforms
- Config flow for easy setup
- Custom services (lock/unlock, call relay, clear alarm, set mode)
- Sensor data: battery, signal strength, last activity

### Fixed
- Initial API connection errors

## [0.3.0] - Earlier versions

- Development versions, not released publicly
