# YSNZ

Battery monitoring and charging protection system for Android using Termux.

## Features

- Anti-Theft Mode
- Charging Alarm Mode
- Battery status monitoring
- Charger connection detection
- Session tracking
- CSV charging history
- TXT session reports
- STOP command handling

## Requirements

- Android
- Termux
- Termux:API application
- Termux:API package
- Python

## Installation

Install Termux and Termux:API from a compatible source.

Inside Termux, run:

    pkg update && pkg upgrade
    pkg install python git termux-api
    termux-setup-storage

Clone the repository:

    git clone https://github.com/ys-nz/YSNZ.git ~/YSNZ

Run YSNZ:

    python ~/YSNZ/charging.py

## Modes

### ANTI_THEFT

Monitors charger connection status and provides protection features.

### CHARGING_ALARM

Monitors charging activity and provides charging alarm functionality.

## Files

- `charging.py` — main program
- `assets/theft-alarm.mp3` — alarm audio

Runtime data and reports are generated locally during operation.

## Status

Version 1.0.0

Initial public release. Testing across different Android devices is still ongoing. Behavior may vary depending on Android version, battery management settings, and Termux configuration.

### Troubleshooting: "Unable to launch YSNZ session"

`charging.py` starts its worker in a new Termux session. If that fails,
allow Termux to run commands from intents, then reload the settings:

```
mkdir -p ~/.termux
echo "allow-external-apps=true" >> ~/.termux/termux.properties
termux-reload-settings
```

If it still fails, fully close and reopen Termux.

## Disclaimer

This project is provided as-is. Users should test its functionality on their own devices. Android background restrictions may affect operation.
