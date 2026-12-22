# TechPoint Home Assistant Integration

[![License: BSD-2-Clause](https://img.shields.io/badge/License-BSD%202--Clause-orange.svg)](https://opensource.org/licenses/BSD-2-Clause)
[![hacs_badge](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/integration)
![Version](https://img.shields.io/badge/version-0.13.0-blue.svg)
[![HA min version](https://img.shields.io/badge/Home%20Assistant-%3E%3D2026.3-blue.svg)](https://www.home-assistant.io/)

Custom Home Assistant integration for **TechPoint Access Control Systems** (both cloud and LAN-based controllers).

## Features

- **Cloud & LAN Support**: Connects to TechPoint via cloud API or direct LAN controller
- **Real-time Events**: WebHook-based real-time event notifications for instant state updates (LAN only)
- **Device Types**: Supports doors, zones, areas, user-defined I/O, and events
- **Smart Device Grouping**: Group devices by type or per-item for flexible organization
- **Multi-language**: Danish (da), English (en), and 10+ other languages
- **Custom Services**: Door control, access management, threat level, global door control, and more
- **Sensors & State**: Door status, door open and tamper sensors, cardholder count, and a live event log
- **Access Management**: Full cardholder and card management with example dashboard
- **Dashboard generator**: One service call builds ready-made dashboard cards for all your doors, outputs, zones and areas
- **Automatic discovery**: Finds TechPoint controllers on the LAN, offers new ones under *Discovered*, and knows master from slave
- **Self-maintaining**: Entities for doors/outputs removed on the controller are cleaned up automatically, and a temporary connection problem recovers on its own without a reload

## Installation

### Via HACS (recommended)

TechPoint is in the HACS default store.

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=GregersK&repository=homeassistant-techpoint&category=integration)

1. Open **HACS** in Home Assistant and search for **TechPoint**
2. Open it and click **Download**
3. Restart Home Assistant
4. Add the integration (see [Setup](#setup))

If TechPoint doesn't show up in the search (for example on an older HACS installation that hasn't refreshed its list), add it as a custom repository instead:

1. In **HACS**, click the three-dot menu → **Custom repositories**
2. Add `https://github.com/GregersK/homeassistant-techpoint` with type **Integration**
3. Click **TechPoint** → **Download**, then restart Home Assistant

### Manual

```bash
git clone https://github.com/GregersK/homeassistant-techpoint.git
cp -r homeassistant-techpoint/custom_components/techpoint ~/.homeassistant/custom_components/
```

Restart Home Assistant.

## Setup

1. Go to **Settings → Devices & Services → Add Integration**
2. Search for **TechPoint**
3. Choose **Cloud** or **LAN** mode and enter your credentials

### Finding controllers automatically (LAN)

In LAN mode, setup first searches the network the way TechSolutions' own tool does (UDP broadcast on port 7020) and lists the controllers that answer, so you only pick one and enter the login. Once the integration is installed, Home Assistant also searches every 15 minutes and shows new controllers under **Settings → Devices & Services → Discovered**.

In a master/slave system only the master can be added: it covers the whole system. Once it is set up, its slaves are no longer offered. If you pick a slave during setup, it is refused and the form is filled in with its master's address instead.

The search only reaches controllers on the same network segment as Home Assistant (broadcasts don't pass routers or VPNs), and Home Assistant must use the host network (as Home Assistant OS does). If nothing is found, enter the address manually.

To test the search from any computer on the controllers' network, run `python3 custom_components/techpoint/discovery.py` (close TechSolutions' tool first; it uses the same port).

### Prerequisites

- Home Assistant 2026.3 or later
- TechPoint API access — requires an API LAN or Cloud license on the TechPoint / Siedle Secure SC-600
- Network connectivity to the TechPoint controller

## Configuration

### Cloud Mode

| Field | Example |
|---|---|
| Base URL | `https://api.techpoint.cloud` |
| Device ID | `your-device-id` |
| Username | `your-username` |
| Password | `your-password` |
| Auth Type | `2` |

### LAN Mode

| Field | Example |
|---|---|
| Base URL | `https://192.168.1.100:8080` |
| Username | `admin` |
| Password | `controller-password` |
| Verify SSL | No (for self-signed certificates) |

## Supported Platforms

| Platform | Description |
|---|---|
| **Lock** | Door lock — lock (Secure) / unlock (Permanent release) |
| **Select** | Door mode selection (Normal, Release, PermanentRelease, Secure, Block) |
| **Button** | Pulse-open a door (momentary release) |
| **Alarm Control Panel** | Area intrusion arm (away) / disarm; shows *Triggered* while the area is in alarm |
| **Binary Sensor** | Door open, door tamper, zone intrusion detection, user-defined inputs (ioType 28) |
| **Switch** | User-defined outputs (ioType 29) — toggle active/passive; global door control |
| **Sensor** | Door status, cardholder count, event log |
| **Select** (controller) | Threat level (off, normal, level 1–3) |

## Update intervals

Each kind of data is fetched on its own schedule, so the time-critical inputs can be fast without the controller having to answer everything else that often. Set them under **Options**:

| Data | Default |
|---|---|
| Inputs (user-defined, ioType 28) | 4 s |
| Outputs (ioType 29) | 10 s |
| Doors | 10 s |
| Alarm areas | 10 s |
| Alarm zones | 60 s |
| Other (global door control, threat level) | 60 s |

Requests are sent one at a time. Door/area/zone names and the cardholder count are refreshed every 15 minutes. A command from Home Assistant, or a realtime event from the controller, refreshes only the data it concerns within a second or two.

### Reducing the load on the controller

- Data that no enabled entity uses is not fetched at all. If you don't use e.g. the alarm areas or the inputs, disable those entities in Home Assistant and their polling stops.
- If [realtime events](#real-time-events-lan-only) report your door and alarm changes, polling them is only a safety net: set **Doors** and **Alarm areas** to 60 s.
- On a slow controller, everything except the inputs is automatically polled less often than configured, so it takes at most about 15% of the controller's time.

To see how hard the controller is worked, download the integration's diagnostics (**Settings → Devices & services → TechPoint → ⋮ → Download diagnostics**): `requests` shows the requests per minute and the response time of each endpoint.

## Device Grouping

By default, devices are grouped **by type** (Doors, Zones, Areas). You can also group **per-item** for a flatter structure.

Change the grouping in **Options** after installation.

## Services

The integration provides the following custom services:

| Service | Description |
|---|---|
| `techpoint.management_set_door_status` | Set door status by door ID (Normal, Release, PermanentRelease, Secure, Block) |
| `techpoint.door_set_status_by_entity` | Set door status by selecting a TechPoint door entity |
| `techpoint.access_list_cardholders` | List access cardholders |
| `techpoint.access_list_cardholders_filter` | Filter cardholders |
| `techpoint.access_create_cardholder` | Create a new cardholder — returns `cardholder_id` |
| `techpoint.access_update_cardholder` | Update a cardholder |
| `techpoint.access_delete_cardholder` | Delete a cardholder |
| `techpoint.access_list_cards` | List access cards |
| `techpoint.access_list_cards_filter` | Filter access cards |
| `techpoint.access_create_card` | Create an access card — returns `card_id` |
| `techpoint.access_update_card` | Update an access card (use `accessGroupLinks` to assign access groups) |
| `techpoint.access_delete_card` | Delete an access card |
| `techpoint.access_get_groups` | List access groups — returns `access_groups` list |
| `techpoint.access_get_static_types` | List card option types — returns `types` |
| `techpoint.management_get_global_door_control` | Get global door control state — returns `active` (bool) |
| `techpoint.management_set_global_door_control` | Open or close all globally-controlled doors (`active: true/false`) |
| `techpoint.management_get_threat_level` | Get current threat level — returns `level` (0–4) |
| `techpoint.management_set_threat_level` | Set threat level (0=off, 1=normal, 2–4=level 1–3) |
| `techpoint.config_get_io_inputs` | List user-defined inputs with state — returns `inputs` list |
| `techpoint.config_get_io_outputs` | List user-defined outputs with state — returns `outputs` list |
| `techpoint.config_set_io_userdefined` | Set active (2) or passive (0) state on user-defined I/O |
| `techpoint.events_get` | Fetch events from the controller's log, with optional `since`, `until`, `limit` and `filters` — returns `events` |
| `techpoint.call_api` | Call any TechPoint API endpoint directly (admins only) |
| `techpoint.refresh` | Trigger an immediate data refresh |
| `techpoint.get_cache` | Return the latest polled snapshot (doors, areas, zones, I/O, …) |
| `techpoint.generate_dashboard_yaml` | Build ready-made Lovelace cards for this controller — returns `yaml` (see [Dashboard generator](#dashboard-generator)) |
| `techpoint.cleanup_stale_entities` | Immediately remove entities for doors/zones/areas/I/O no longer present on the controller, plus devices left empty |
| `techpoint.cleanup_orphan_devices` | Remove legacy orphan devices |

See `custom_components/techpoint/services.yaml` for full parameter documentation.

Services that do something (set, create, update, delete, refresh, clean up) can be called with or without a `response_variable`; the ones that fetch data need one.

> **Note:** The `entry_id` parameter is optional for all services. When only one TechPoint integration instance is configured, it is detected automatically.

## Dashboard generator

Instead of building cards by hand, let the integration generate them:

1. Go to **Developer tools → Actions**, pick **TechPoint: Generate dashboard YAML** and run it (add `entry_id` if you have more than one TechPoint).
2. Copy the `yaml` value from the response.
3. Create a new dashboard (or view), open **⋮ → Edit dashboard → ⋮ → Raw configuration editor**, and paste it.

You get one card per door (lock, open/tamper sensors, mode select, pulse button), a card each for outputs, inputs and zones, and an alarm panel per intrusion area. Run it again after adding doors or outputs on the controller.

## Automatic cleanup

When a door, zone, area or I/O is deleted on the TechPoint controller, its entities are removed automatically once several consecutive polls confirm it is gone, so a single failed request never deletes anything. Run `techpoint.cleanup_stale_entities` to clean up immediately.

A single failed request never blanks entities: they keep their last values, reads are resent once if the connection was dropped, and it is retried after 5 seconds. Only if the controller keeps failing for 30 seconds do entities show as unavailable/unknown. A controller that does not answer is tried every 10 seconds, and everything resumes as soon as it answers again — no reload needed. If it does not answer while Home Assistant starts, setup is retried automatically.

## Access Management Package

The `examples/` directory contains a ready-to-use HA package for full cardholder and access management via the UI.

### Setup

1. Copy `examples/techpoint_access_package.yaml` to `config/packages/techpoint_access.yaml`
2. Enable packages in `configuration.yaml`:
   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```
3. Restart Home Assistant
4. Copy the dashboard from `examples/techpoint_access_dashboard.yaml` into a new Lovelace dashboard (Settings → Dashboards → Add → raw config editor)

### Creating a cardholder with access

1. Fill in the **Cardholder** fields (first name, last name, optional external ID)
2. Enter a **Card number**
3. Set **Valid from** and **Valid to** dates (local time; they apply to the cardholder)
4. Click **Load access groups** to populate the dropdowns
5. Select up to 3 **Access groups**
6. Click **Create cardholder, card & assign access**

A persistent notification confirms success.

### Managing existing cardholders

1. Click **Load cardholders** in the "Manage cardholder" section
2. Select a cardholder from the dropdown
3. Set a new **Valid to** date and/or change the **Access groups**
4. Click **Update** to save, or **Delete** to remove the cardholder and their linked card

### Scripts provided

| Script | Description |
|---|---|
| `script.techpoint_load_access_groups` | Fetch access groups from TechPoint and populate the three dropdowns |
| `script.techpoint_load_cardholders` | Fetch all cardholders (with card numbers) and populate the management dropdown |
| `script.techpoint_full_flow` | Create cardholder + card and assign access groups in one step |
| `script.techpoint_update_selected` | Update expiry date and access groups for the selected cardholder |
| `script.techpoint_delete_selected` | Delete the selected cardholder and their linked card |
| `script.techpoint_apply_threat_level` | Apply the selected threat level to TechPoint |
| `script.techpoint_global_door_open` | Open all globally-controlled doors |
| `script.techpoint_global_door_release` | Release global door control (return to normal) |

## Real-time Events (LAN Only)

When using LAN mode, the integration automatically registers a WebHook on the TechPoint controller for instant event notifications. Doors, alarms, and other events are reflected in Home Assistant within seconds.

Configure which event categories to receive under **Options** (all enabled by default for LAN):
- Door/access events
- Alarm/intrusion events
- Tamper/sabotage events
- Error/fault events

A controller has one webhook. If it is already used by another system, the integration leaves it alone and writes a warning in the log. To let Home Assistant take it over, open **Options** and save.

The webhook only accepts calls from the configured controller address and is not reachable through Home Assistant Cloud. Its URL contains a random id and is shown on the **Options** page (admins only) for reference. On integration reload or update, the webhook registration is preserved — no manual reconfiguration in TechPoint is needed. The webhook is only removed when the integration is fully uninstalled.

> **Note:** Real-time events are not supported in Cloud mode.

## Troubleshooting

### "Device not found" in cloud mode

- Verify the device ID is correct
- Check that API credentials are valid
- Ensure the device is online (check `isDeviceOnline` in the log)

### Connection fails in LAN mode

- Verify the controller IP and port are reachable from Home Assistant
- If using a self-signed SSL certificate: disable SSL verification in **Options**
- Check firewall rules allow HTTPS traffic

### WebHook not being called

- Confirm the Home Assistant instance is reachable from the TechPoint controller
- Check that outbound HTTPS to Home Assistant is not blocked on the LAN
- Review Home Assistant logs for webhook registration errors
- A log line *"rejected webhook call from …"* means the request did not come from the controller address configured in the integration. If the controller reaches Home Assistant through NAT or a proxy, configure the integration with the address Home Assistant sees.

### Privacy

Card numbers and chip serials from access events are never stored in entity attributes, sent on the event bus or included in diagnostics. The rolling event log is kept out of the recorder.

## Development

### Structure

```
custom_components/techpoint/
├── api/              # API clients (cloud, LAN, factory)
├── __init__.py       # Setup & platform loading
├── config_flow.py    # Configuration UI
├── coordinator.py    # Data coordinator
├── services.py       # Custom service handlers
├── webhook.py        # Real-time event handler
└── *.py              # Platform implementations (lock, select, button, ...)
```

### API Documentation

See the official TechPoint API docs:
https://app.swaggerhub.com/apis-docs/techsolutions.dk/tech-point-api/1

## License

[BSD 2-Clause License](LICENSE)

## Support

For issues and feature requests: https://github.com/GregersK/homeassistant-techpoint/issues

---

**Author**: [@GregersK](https://github.com/GregersK)
