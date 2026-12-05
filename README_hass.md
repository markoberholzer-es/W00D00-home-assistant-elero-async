---
layout: page
title: "Elero Cover"
description: "Control Elero covers through a local or network-connected Transmitter Stick."
sidebar: true
comments: false
sharing: true
footer: true
logo: elero.png
ha_category: Cover
ha_release: "1.1.5"
---

The Elero integration connects Home Assistant to an Elero Transmitter Stick and creates one cover entity for every learned channel.

## Prerequisites

At least one receiver must be learned by the transmitter before setup. The integration supports Elero Transmitter Stick channels 1 through 15.

## Installation

Install the custom integration through the Marketplace (Home Assistant 2026.11 or newer) or HACS (older versions) using:

```text
https://github.com/markoberholzer-es/W00D00-home-assistant-elero-async
```

Alternatively, copy `custom_components/elero` to `/config/custom_components/elero` and restart Home Assistant.

## Configuration

Configuration is available exclusively through the Home Assistant UI:

1. Open **Settings → Devices & services**.
2. Accept an automatically discovered USB transmitter or add the **Elero** integration manually.
3. Select a serial device or enter a raw TCP ser2net endpoint such as `tcp://192.168.1.10:20109`.
4. Configure each learned channel.

Do not add an Elero platform to `configuration.yaml`.

## Supported controls

- Open
- Close
- Stop
- Open tilt: Elero intermediate preset
- Close tilt: Elero ventilation preset

Arbitrary position sliders are not exposed because the Elero protocol provides discrete movement and preset commands rather than dependable percentage positioning.

## Remote transmitters

Remote connections require a raw TCP ser2net listener. Telnet and RFC2217 endpoints are not supported. Raw TCP is unencrypted and should only be used on trusted networks or through a VPN.

## Options

Communication timeout and serial parameters can be changed from the integration's **Configure** dialog. Saving options reloads the integration and reconnects safely.
