# Elero for Home Assistant

![Elero](elero.png) ![Home Assistant](home_assistant_logo.png)

An asynchronous Home Assistant custom integration for controlling covers through an Elero Transmitter Stick. One integration entry represents one transmitter; each learned transmitter channel becomes a cover entity.

## Features

- Automatic USB discovery
- Manual local serial configuration
- Raw TCP connections through `ser2net`
- Open, close, and stop commands
- Elero intermediate and ventilation presets through Home Assistant tilt commands
- Adaptive polling while covers are moving
- Automatic reconnect after a communication failure
- English, German, and French setup translations

## Requirements

At least one Elero receiver must be learned by the Transmitter Stick before setup. The integration discovers channels from the transmitter and will reject setup when no channels are learned.

## Installation

### Marketplace (Home Assistant 2026.11 or newer)

1. Open **Settings → Marketplace**.
2. Add `https://github.com/markoberholzer-es/W00D00-home-assistant-elero-async` as a custom repository (type: integration).
3. Install **Elero** and restart Home Assistant.

### HACS (Home Assistant 2026.10 or older)

1. Open HACS.
2. Add `https://github.com/markoberholzer-es/W00D00-home-assistant-elero-async` as a custom integration repository.
3. Install **Elero** and restart Home Assistant.

### Manual

Copy `custom_components/elero` into your Home Assistant configuration directory:

```text
/config/custom_components/elero
```

Restart Home Assistant after copying or updating the integration.

## Configuration

Configuration is UI-only. Do not add an `elero` platform to `configuration.yaml`.

1. Open **Settings → Devices & services**.
2. Accept the discovered Elero USB device, or select **Add integration → Elero**.
3. Select a local serial device or enter a raw TCP endpoint.
4. Configure the name, device class, and supported features for every learned channel.

Communication settings can later be changed from the integration's **Configure** dialog. Saving options reloads the integration so the connection and entities change atomically.

### Remote connection with ser2net

Configure ser2net as a raw TCP listener using the stick's normal `38400 8N1` serial settings. A ser2net 4.x configuration can look like this:

```yaml
connection: &elero
  accepter: tcp,20109
  connector: serialdev,/dev/serial/by-id/<your-elero-stick>,38400n81,local
  options:
    kickolduser: true
```

Enter the endpoint in Home Assistant as:

```text
tcp://192.168.1.10:20109
```

The legacy `192.168.1.10:20109` form is also accepted and normalized. Telnet and RFC2217 URLs are not supported because this integration communicates with a raw TCP stream.

Raw TCP has no authentication or encryption. Keep ser2net on a trusted network or access it through a secured VPN; do not expose the listener directly to the internet.

## Cover controls

Elero drives expose discrete commands rather than arbitrary positions:

| Home Assistant action | Elero command       |
| --------------------- | ------------------- |
| Open                  | Up                  |
| Close                 | Down                |
| Stop                  | Stop                |
| Open tilt             | Intermediate preset |
| Close tilt            | Ventilation preset  |

Exact position and tilt sliders are intentionally not exposed. Elero reports discrete states and presets rather than positions on a continuous percentage scale.

## Limitations

- The Transmitter Stick supports channels 1 through 15.
- Channel requests are sent sequentially because multi-channel commands are unreliable on the tested hardware.
- Movement and stopped responses do not include an exact position; the integration exposes only discrete Elero status.
- Elero-specific protocol status is available as the `elero_status` entity attribute.

## Troubleshooting

Enable debug logging temporarily:

```yaml
logger:
  logs:
    custom_components.elero: debug
```

Check that:

- The receiver is learned by the transmitter.
- Home Assistant can access the serial device.
- Serial parameters match the transmitter defaults.
- A remote endpoint uses raw TCP and is reachable from Home Assistant.

Remove debug logging after diagnosis to avoid excessive logs.

## Development and testing

Create an isolated environment and run the unit suite:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --requirement requirements-test.txt
.venv/bin/python -m pytest
```

Run lint and formatting checks:

```bash
.venv/bin/ruff check custom_components/elero tests
.venv/bin/ruff format --check custom_components/elero tests
```

Run with branch coverage:

```bash
.venv/bin/python -m pytest --cov --cov-report=term-missing
```

The suite covers packet encoding, framed stream recovery, queue ordering and shutdown, Ser2Net parsing, local serial integration, response/state mapping, coordinator polling, and reconnect behavior. GitHub Actions enforces Ruff linting and formatting, at least 50% branch-aware coverage, runs the same unit tests, validates Python compilation and JSON metadata, and smoke-imports the integration against pinned Home Assistant 2026.12.0 on every pull request and push to `master`.

## Version

Current integration version: **1.1.7**.

See [GitHub Issues](https://github.com/markoberholzer-es/W00D00-home-assistant-elero-async/issues) for support and feature requests.
