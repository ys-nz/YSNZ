# YSNZ

Battery monitoring and charging protection system for Android using Termux.

## Features

- Anti-Theft Mode
- Charging Alarm Mode
- Battery status monitoring with colored log output
- Temperature monitoring with colored warning levels
- Estimated time to target (ETA) in Charging Alarm Mode
- Charger connection detection
- Session tracking with start and end times
- CSV charging history
- TXT session reports
- Volume guard during alarm, with original volume restored afterwards
- STOP command handling

## Requirements

- Android
- Termux
- Termux:API application
- Termux:API package
- Python

## Installation

Install Termux and the Termux:API application from the same source (for example F-Droid). Then, inside Termux, run:

    pkg install -y curl
    curl -fsSL https://raw.githubusercontent.com/ys-nz/YSNZ/main/install.sh -o install.sh
    bash install.sh

The installer updates packages, installs `python`, `git` and `termux-api`, asks for storage access, and downloads YSNZ to `~/YSNZ`. Read `install.sh` before running it.

Run YSNZ:

    python ~/YSNZ/charging.py

### Manual installation

    pkg update && pkg upgrade
    pkg install python git termux-api
    termux-setup-storage
    git clone https://github.com/ys-nz/YSNZ.git ~/YSNZ

## Modes

### ANTI_THEFT

Protects your phone while it charges in a public place.

1. Start YSNZ and choose `[1] Anti-Theft Mode`.
2. Connect the charger. The log shows `PROTECTION ARMED`.
3. If the charger is disconnected, the theft alarm (`assets/theft-alarm.mp3`) plays in repeating cycles at maximum media volume. A volume guard keeps the volume at maximum while the alarm runs.
4. Stop the alarm from another Termux session:

   ```
   python ~/YSNZ/charging.py stop
   ```

   Stopping also ends the session and shows the session report.

### CHARGING_ALARM

Alerts you when the battery reaches a target level.

1. Start YSNZ and choose `[2] Charging Alarm Mode`.
2. Enter a battery target (1-100).
3. While the charger is connected, the log shows the battery level, temperature, and an estimated time to target (ETA).
4. When the target is reached, the alarm plays once for 15 seconds at maximum media volume. Monitoring continues until you stop it with `python ~/YSNZ/charging.py stop`.

## Log Output

- Battery lines are green when the level rises and yellow when it falls.
- Temperature is green below 40°C, yellow from 40°C to 44.9°C, and red from 45°C.
- Each charging session is logged with its start and end time, and the end line shows the session duration.
- After the session report, the original music volume is restored.

## Files

- `charging.py` — main program
- `assets/theft-alarm.mp3` — alarm audio

Runtime data and reports are generated locally during operation:

- Session history: `~/YSNZ/logs/charging_history.csv`
- Optional TXT report: `Download/Charging/` on shared storage (you are asked after each session ends)

## Changelog

- **1.0.8**: restore the original music volume after the report.
- **1.0.7**: code cleanup, removed the pinned header and unused helpers.
- **1.0.6**: scrolling log redesign. The info box prints once, session start and end lines, colored battery and temperature, ETA on the battery line in Charging Alarm Mode.
- **1.0.5**: configuration block is cleared when Charging Alarm Mode starts with the charger connected.
- **1.0.4**: header and session display fixes, volume guard only active during the alarm, report only when a session happened.
- **1.0.0**: initial public release.

## Status

Version 1.0.8

Testing has been done on one device. Testing across different Android devices is still ongoing. Behavior may vary depending on Android version, battery management settings, and Termux configuration.

### Troubleshooting: "Unable to launch YSNZ session"

`charging.py` starts its worker in a new Termux session. If that fails,
allow Termux to run commands from intents, then reload the settings:

```
mkdir -p ~/.termux
echo "allow-external-apps=true" >> ~/.termux/termux.properties
termux-reload-settings
```

If it still fails, fully close and reopen Termux.

### Troubleshooting: Timeouts from `termux-battery-status`

If the log shows `Command ['termux-battery-status'] timed out after 5 seconds`, Android may be delaying Termux:API in the background. Set both Termux and Termux:API to unrestricted battery usage in Android settings.

## Disclaimer

This project is provided as-is. Users should test its functionality on their own devices. Android background restrictions may affect operation.