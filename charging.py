import threading
import csv
import atexit
import subprocess
import json
import time
import sys
from pathlib import Path
from datetime import datetime
import shutil
import os
import fcntl

# LOG COLORS
LOG_CYAN = "\033[38;2;0;215;255m"
LOG_GREEN = "\033[38;2;0;220;130m"
LOG_YELLOW = "\033[38;2;255;200;0m"
LOG_RED = "\033[38;2;255;70;70m"
LOG_TIME = "\033[38;2;255;239;163m"
LOG_GREY = "\033[38;2;115;127;140m"
LOG_RESET = "\033[0m"

# ==========================================
# YSNZ ANTI-THEFT CHARGING
# ==========================================

VERSION = "1.0.6"
TARGET_PERCENT = 100
ALARM_DURATION = 30
TARGET_ALARM_DURATION = 15
ALARM_GAP = 1
CHECK_INTERVAL = 3

volume_guard_enabled = threading.Event()
volume_guard_stop = threading.Event()
waiting_animation_stop = threading.Event()
waiting_dots = 1
waiting_animation_thread = None
volume_restore_count = 0
volume_restore_lock = threading.Lock()

BASE_DIR = Path.home() / "YSNZ"
ALARM_FILE = BASE_DIR / "assets" / "theft-alarm.mp3"
RUNTIME_DIR = BASE_DIR / "runtime"

LOG_DIR = BASE_DIR / "logs"
HISTORY_FILE = LOG_DIR / "charging_history.csv"
STOP_FILE = RUNTIME_DIR / "stop.flag"
SESSION_FILE = RUNTIME_DIR / "session.pid"
ACTIVE_FILE = RUNTIME_DIR / "alarm.active"
SESSION_LOCK_FILE = RUNTIME_DIR / "session.lock"
session_lock_handle = None

def is_process_running(pid):

    try:
        os.kill(pid, 0)
        return True

    except ProcessLookupError:
        return False

    except PermissionError:
        return True

    except OSError:
        return False

def release_session_lock():

    global session_lock_handle

    if session_lock_handle is not None:

        try:
            fcntl.flock(
                session_lock_handle,
                fcntl.LOCK_UN
            )

        finally:
            session_lock_handle.close()
            session_lock_handle = None

def get_time():
    return datetime.now().strftime("%H:%M:%S")

def acquire_session_lock():

    global session_lock_handle

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)

    session_lock_handle = open(SESSION_LOCK_FILE, "a+")

    try:
        fcntl.flock(
            session_lock_handle,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

        return True

    except BlockingIOError:
        session_lock_handle.close()
        session_lock_handle = None
        return False

def get_battery():
    result = subprocess.check_output(
        ["termux-battery-status"],
        text=True,
        timeout=5
    )
    return json.loads(result)

def get_cycle_count(data):

    cycle = data.get("cycle")

    try:
        return int(cycle)
    except (TypeError, ValueError):
        return "N/A"


def start_charging_session(data, mode):

    global uptime_started_at
    uptime_started_at = time.monotonic()

    now = datetime.now().astimezone()

    return {
        "mode": mode,
        "start_time": now.isoformat(timespec="seconds"),
        "start_timestamp": time.monotonic(),
        "start_battery": data.get("percentage", "N/A"),
        "start_temperature": data.get("temperature", "N/A"),
        "cycle_start": get_cycle_count(data)
    }

def finish_charging_session(session, data, end_reason):

    if session is None:
        return

    end_time = datetime.now().astimezone()

    duration = int(
        time.monotonic() - session["start_timestamp"]
    )

    cycle_end = get_cycle_count(data)
    cycle_start = session["cycle_start"]

    if isinstance(cycle_start, int) and isinstance(cycle_end, int):
        cycle_delta = cycle_end - cycle_start
    else:
        cycle_delta = "N/A"

    columns = [
        "Session ID",
        "Mode",
        "Start Time",
        "End Time",
        "Duration Seconds",
        "Start Battery",
        "End Battery",
        "Cycle Start",
        "Cycle End",
        "Cycle Delta",
        "Start Temperature",
        "End Temperature",
        "End Reason",
        "Volume Restore Count"
   ]

    row = {
        "Session ID": session["start_time"],
        "Mode": session["mode"],
        "Start Time": session["start_time"],
        "End Time": end_time.isoformat(timespec="seconds"),
        "Duration Seconds": duration,
        "Start Battery": session["start_battery"],
        "End Battery": data.get("percentage", "N/A"),
        "Cycle Start": cycle_start,
        "Cycle End": cycle_end,
        "Cycle Delta": cycle_delta,
        "Start Temperature": session["start_temperature"],
        "End Temperature": data.get("temperature", "N/A"),
        "End Reason": end_reason,
        "Volume Restore Count" : 0
}

    # CSV BACKUP

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        ensure_history_schema(columns)

        file_exists = (
            HISTORY_FILE.exists()
            and HISTORY_FILE.stat().st_size > 0
        )

        with HISTORY_FILE.open(
            "a",
            newline="",
            encoding="utf-8"
        ) as file:

            writer = csv.DictWriter(
                file,
                fieldnames=columns
            )

            if not file_exists:
                writer.writeheader()

            writer.writerow(row)

    except OSError as error:
        print(
            f"{LOG_RED}Unable to save charging history: "
            f"{error}{LOG_RESET}"
        )

    return row

def ensure_history_schema(columns):

    if not HISTORY_FILE.exists() or HISTORY_FILE.stat().st_size == 0:
        return

    with HISTORY_FILE.open(
        "r",
        newline="",
        encoding="utf-8"
    ) as file:

        reader = csv.DictReader(file)
        old_columns = reader.fieldnames or []

        if old_columns == columns:
            return

        old_rows = list(reader)

    backup_file = HISTORY_FILE.with_suffix(".csv.bak")
    shutil.copy2(HISTORY_FILE, backup_file)

    with HISTORY_FILE.open(
        "w",
        newline="",
        encoding="utf-8"
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=columns
        )

        writer.writeheader()

        for old_row in old_rows:

            new_row = {
                column: old_row.get(column, "")
                for column in columns
            }

            if not old_row.get("Volume Restore Count"):
                new_row["Volume Restore Count"] = 0

            writer.writerow(new_row)


def update_history_restore_count(session_id, restore_count):

    if not HISTORY_FILE.exists():
        return

    with HISTORY_FILE.open(
        "r",
        newline="",
        encoding="utf-8"
    ) as file:

        reader = csv.DictReader(file)
        columns = reader.fieldnames or []
        rows = list(reader)

    if "Volume Restore Count" not in columns:
        return

    for row in rows:

        if row.get("Session ID") == session_id:
            row["Volume Restore Count"] = restore_count
            break

    with HISTORY_FILE.open(
        "w",
        newline="",
        encoding="utf-8"
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=columns
        )

        writer.writeheader()
        writer.writerows(rows)

def format_duration(seconds):

    seconds = int(seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)

    return f"{hours:02d}h {minutes:02d}m {seconds:02d}s"


def format_worker_report(
    operation_mode,
    worker_start_time,
    worker_start_monotonic,
    worker_history,
    end_reason
):

    worker_end_time = datetime.now().astimezone()
    worker_duration = time.monotonic() - worker_start_monotonic

    mode_name = (
        "ANTI-THEFT"
        if operation_mode == "ANTI_THEFT"
        else "CHARGING ALARM"
    )

    lines = [
        "",
        "========================================",
        "              CHARGING REPORT",
        "========================================",
        "",
        "",
        f"MODE              : {mode_name}",
        f"MONITORING START  : {worker_start_time.strftime('%d-%m-%Y %H:%M:%S')}",
        f"MONITORING END    : {worker_end_time.strftime('%d-%m-%Y %H:%M:%S')}",
        f"TOTAL DURATION    : {format_duration(worker_duration)}",
        f"STOP REASON       : {end_reason}",
        f"TOTAL SESSIONS    : {len(worker_history)}",
        "",
    ]

    for index, session in enumerate(worker_history, 1):

        lines.extend([
            "",
            f"[ SESSION {index} ]",
            "",
            f"Start Time     : {datetime.fromisoformat(session.get('Start Time', 'N/A')).strftime('%d-%m-%Y %H:%M:%S') if session.get('Start Time', 'N/A') != 'N/A' else 'N/A'}",
            f"End Time       : {datetime.fromisoformat(session.get('End Time', 'N/A')).strftime('%d-%m-%Y %H:%M:%S') if session.get('End Time', 'N/A') != 'N/A' else 'N/A'}",
            f"Duration       : {format_duration(session.get('Duration Seconds', 0))}",
            f"Battery        : {session.get('Start Battery', 'N/A')}% -> {session.get('End Battery', 'N/A')}%",
            f"Cycle          : {session.get('Cycle Start', 'N/A')} -> {session.get('Cycle End', 'N/A')}",
            f"Cycle Delta    : {session.get('Cycle Delta', 'N/A')}",
            f"Temperature    : {session.get('Start Temperature', 'N/A')} -> {session.get('End Temperature', 'N/A')}",
            f"End Reason     : {session.get('End Reason', 'N/A')}",
        ])

        if operation_mode == "ANTI_THEFT":
            lines.append(
                f"Volume Restores: {session.get('Volume Restore Count', 0)}"
            )

    lines.extend([
        "",
        "========================================",
        "             END OF REPORT",
        "========================================",
    ])

    return "\n".join(lines)

def save_worker_report(report, operation_mode):

    mode_folder = (
        "Anti-Theft"
        if operation_mode == "ANTI_THEFT"
        else "Alarm-Charging"
    )

    report_dir = Path(
        f"~/storage/shared/Download/Charging/{mode_folder}"
    ).expanduser()

    report_dir.mkdir(parents=True, exist_ok=True)

    filename = datetime.now().strftime(
        "%H-%M-%S -- %d-%m-%Y.txt"
    )

    report_path = report_dir / filename

    report_path.write_text(
        report,
        encoding="utf-8"
    )

    return report_path

# ==========================================
# LOG HELPERS
# ==========================================

TEMP_WARN_C = 40.0
TEMP_ALERT_C = 45.0
waiting_announced = False


def temp_color(temperature):

    if temperature >= TEMP_ALERT_C:
        return LOG_RED

    if temperature >= TEMP_WARN_C:
        return LOG_YELLOW

    return LOG_GREEN


def log_event(color, message):

    print(f"{color}{get_time()} | {message}{LOG_RESET}", flush=True)


def log_battery(percentage, temperature, previous_percentage, eta_text=None):

    if previous_percentage is None:
        battery_color = ""
    elif percentage > previous_percentage:
        battery_color = LOG_GREEN
    elif percentage < previous_percentage:
        battery_color = LOG_YELLOW
    else:
        battery_color = ""

    line = (
        f"{LOG_TIME}{get_time()}{LOG_RESET} | "
        f"{battery_color}BATTERY {percentage}%{LOG_RESET} | "
        f"{temp_color(temperature)}TEMP {temperature:.1f}°C{LOG_RESET}"
    )

    if eta_text:
        line += f" | {eta_text}"

    print(line, flush=True)


def log_session_started(number):

    global waiting_announced

    waiting_announced = False

    log_event(LOG_CYAN, f"CHARGER CONNECTED | SESSION {number} STARTED")


def log_session_ended(number, record):

    if record is None:
        duration = "--"
    else:
        duration = format_duration(record.get("Duration Seconds", 0))

    log_event(
        LOG_YELLOW,
        f"CHARGER DISCONNECTED | SESSION {number} ENDED ({duration})"
    )


def print_info_box():

    columns = shutil.get_terminal_size((44, 24)).columns

    inner = max(30, columns - 3)

    if OPERATION_MODE == "ANTI_THEFT":

        title = "// ANTI-THEFT SYSTEM //"

        rows = [
            f"Alarm    {ALARM_DURATION} SEC        Repeat  ON",
        ]

    else:

        title = "// CHARGING ALARM SYSTEM //"

        rows = [
            f"Target   {TARGET_PERCENT}%",
            f"Alarm    {TARGET_ALARM_DURATION} SEC        Repeat  OFF",
        ]

    rows.append(f"Stop     {get_stop_command()}")

    def row(text="", color=None):

        body = (" " + text)[:inner].ljust(inner)

        if color:
            body = color + body + LOG_RESET

        return LOG_CYAN + "│" + LOG_RESET + body + LOG_CYAN + "│" + LOG_RESET

    def split_row(left, right):

        gap = max(1, inner - 2 - len(left) - len(right))

        return left + " " * gap + right

    top = LOG_CYAN + "┌" + "─" * inner + "┐" + LOG_RESET
    sep = LOG_CYAN + "├" + "─" * inner + "┤" + LOG_RESET
    bottom = LOG_CYAN + "└" + "─" * inner + "┘" + LOG_RESET

    print(top)
    print(row(split_row(title, f"v{VERSION}")))
    print(sep)

    for text in rows:
        print(row(text))

    print(sep)
    print(row(split_row(f"VERSION : {VERSION}", "BY : YSNZ"), LOG_GREY))
    print(bottom)
    print()


# ==========================================
# FIXED STATUS HEADER
# ==========================================

HEADER_MIN_WIDTH = 36

last_status = {}
alarm_started_at = None
script_started_at = time.monotonic()
uptime_started_at = None
header_active = False
header_frozen = False


def format_clock(seconds):

    seconds = int(seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)

    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def get_stop_command():

    script = str(Path(__file__).resolve())
    home = str(Path.home())

    if script.startswith(home):
        script = "~" + script[len(home):]

    return f"python {script} stop"


def progress_bar(percentage, width=14):

    if percentage is None:
        return "░" * width

    percentage = max(0, min(100, percentage))
    filled = round(width * percentage / 100)

    return "█" * filled + "░" * (width - filled)

# ==========================================
# BATTERY ETA (CHARGING ALARM)
# ==========================================

battery_samples = []
ETA_WINDOW_SECONDS = 600


def record_battery_sample(percentage):

    if percentage is None:
        return

    now = time.monotonic()

    if battery_samples and battery_samples[-1][1] == percentage:
        return

    battery_samples.append((now, percentage))

    cutoff = now - ETA_WINDOW_SECONDS

    while battery_samples and battery_samples[0][0] < cutoff:
        battery_samples.pop(0)


def estimate_remaining_seconds(target, percentage):

    if percentage is None or percentage >= target:
        return None

    if len(battery_samples) < 2:
        return None

    first_time, first_pct = battery_samples[0]
    last_time, last_pct = battery_samples[-1]

    gained = last_pct - first_pct

    if gained <= 0:
        return None

    seconds_per_percent = (last_time - first_time) / gained

    return seconds_per_percent * (target - percentage)


def format_eta(seconds):

    if seconds is None:
        return "--"

    minutes = max(1, round(seconds / 60))

    return f"~{minutes} min"

def build_header_rows():

    state = last_status.get("state", "IDLE")
    connected = last_status.get("connected")
    percentage = last_status.get("percentage")
    temperature = last_status.get("temperature")

    battery_text = f"{percentage}%" if percentage is not None else "--"
    temp_text = f"{temperature:.1f}°C" if temperature is not None else "--"
    if connected:
        charger_text = "Connected"
    elif waiting_animation_thread is not None:
        charger_text = "Waiting for charger" + "." * waiting_dots
    else:
        charger_text = "Disconnected"

    rows = []

    if OPERATION_MODE == "ANTI_THEFT":

        if alarm_started_at is not None:
            elapsed = format_clock(time.monotonic() - alarm_started_at)
            rows.append((f"State    ● ALARM  {elapsed}", LOG_RED))

        elif state == "IDLE":
            rows.append(("State    ● IDLE", LOG_GREY))

        else:
            rows.append((f"State    ● {state.replace('_', ' ')}", LOG_GREEN))

    rows.append((f"Charger  ● {charger_text}", None))
    rows.append((f"Battery  {progress_bar(percentage)}  {battery_text}", None))

    if OPERATION_MODE == "ANTI_THEFT":

        with volume_restore_lock:
            restore_count = volume_restore_count

        rows.append((f"Temp     {temp_text}   Restore {restore_count}x", None))

    else:
        eta = estimate_remaining_seconds(TARGET_PERCENT, last_status.get("percentage"))
        rows.append((f"Target   {TARGET_PERCENT}%   ETA {format_eta(eta)}", None))
        rows.append((f"Temp     {temp_text}", None))

    if uptime_started_at is None or (OPERATION_MODE == "CHARGING_ALARM" and not connected):
        uptime = "--:--:--"
    else:
        uptime = format_clock(time.monotonic() - uptime_started_at)

    rows.append((f"Uptime   {uptime}", None))
    rows.append((f"Stop     {get_stop_command()}", None))

    return rows


def draw_header():
    return 0  # header dimatikan sementara

    global header_active

    if header_frozen:
        return 0

    columns, total_rows = shutil.get_terminal_size((40, 24))

    rows = build_header_rows()

    inner = max(20, columns - 3)

    if OPERATION_MODE == "ANTI_THEFT":
        name = "// ANTI-THEFT SYSTEM //"
    else:
        name = "// CHARGING ALARM SYSTEM //"

    version = f"v{VERSION}"

    def boxed(text, color=None):

        body = (" " + text)[:inner].ljust(inner)

        if color:
            body = color + body + LOG_RESET

        return LOG_CYAN + "│" + LOG_RESET + body + LOG_CYAN + "│" + LOG_RESET

    title_gap = max(1, inner - 2 - len(name) - len(version))
    title_text = name + " " * title_gap + version

    footer_left = f"VERSION : {VERSION}"
    footer_right = "BY : YSNZ"
    footer_gap = max(1, inner - 2 - len(footer_left) - len(footer_right))
    footer_text = footer_left + " " * footer_gap + footer_right

    top = LOG_CYAN + "┌" + "─" * inner + "┐" + LOG_RESET
    sep = LOG_CYAN + "├" + "─" * inner + "┤" + LOG_RESET
    bottom = LOG_CYAN + "└" + "─" * inner + "┘" + LOG_RESET

    lines = [top, boxed(title_text), sep]

    for text, color in rows:
        lines.append(boxed(text, color))

    lines.append(sep)
    lines.append(boxed(footer_text, LOG_GREY))
    lines.append(bottom)

    if total_rows < len(lines) + 3:

        sys.stdout.write("\0337\033[r\0338")
        sys.stdout.flush()

        return 0

    output = ["\0337", f"\033[{len(lines) + 1};{total_rows}r"]

    for number, line in enumerate(lines, 1):
        output.append(f"\033[{number};1H{line}\033[K")

    output.append("\0338")

    sys.stdout.write("".join(output))
    sys.stdout.flush()

    header_active = True

    return len(lines)

def setup_header():

    height = draw_header()

    if height:
        sys.stdout.write(f"\033[{height + 1};1H")
        sys.stdout.flush()
    atexit.register(reset_screen)


def reset_screen():

    global header_active

    if not header_active:
        return

    header_active = False

    total_rows = shutil.get_terminal_size((38, 24)).lines

    sys.stdout.write(f"\033[r\033[{total_rows};1H\n")
    sys.stdout.flush()


def print_system_status(state, connected, percentage, temperature):

    last_status.update(
        state=state,
        connected=connected,
        percentage=percentage,
        temperature=temperature
    )

    draw_header()

def waiting_animation():

    global waiting_dots

    waiting_dots = 1

    while not waiting_animation_stop.is_set():

        print(
            f"\r{LOG_GREY}Waiting for charger{'.' * waiting_dots}{LOG_RESET}\033[K",
            end="",
            flush=True
        )

        waiting_dots += 1

        if waiting_dots > 5:
            waiting_dots = 1

        waiting_animation_stop.wait(0.8)

    print("\r\033[K", end="", flush=True)

def start_waiting_animation():

    global waiting_animation_thread, waiting_announced

    if waiting_animation_thread is None:

        if not waiting_announced:
            log_event(LOG_GREY, "WAITING FOR CHARGER")
            waiting_announced = True

        waiting_animation_stop.clear()

        waiting_animation_thread = threading.Thread(
            target=waiting_animation,
            daemon=True
        )

        waiting_animation_thread.start()


def stop_waiting_animation():

    global waiting_animation_thread

    if waiting_animation_thread is not None:

        waiting_animation_stop.set()
        waiting_animation_thread.join()

        waiting_animation_thread = None
        waiting_animation_stop.clear()

def restore_music_volume():

    try:
        result = subprocess.check_output(
            ["termux-volume"],
            text=True
        )

        streams = json.loads(result)

        music = next(
            item for item in streams
            if item["stream"] == "music"
        )

        maximum = music["max_volume"]

        restore_result = subprocess.run(
            [
                "termux-volume",
                "music",
                str(maximum)
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )

        if restore_result.returncode == 0:
            print(
                f"{get_time()} | MUSIC VOLUME RESTORED "
                f"| MAX: {maximum}",
                flush=True
            )

    except Exception as error:
        print(
            f"{get_time()} | VOLUME RESTORE FAILED: {error}",
            flush=True
        )

def volume_guard_worker():

    global volume_restore_count

    while not volume_guard_stop.is_set():

        if volume_guard_enabled.is_set():

            try:
                result = subprocess.check_output(
                    ["termux-volume"],
                    text=True,
                    timeout=3
                )

                streams = json.loads(result)

                music = next(
                    item for item in streams
                    if item["stream"] == "music"
                )

                current = music["volume"]
                maximum = music["max_volume"]

                if current < maximum:

                    restore_result = subprocess.run(
                        [
                            "termux-volume",
                            "music",
                            str(maximum)
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=3
                    )

                    if restore_result.returncode == 0:
                        with volume_restore_lock:
                            volume_restore_count += 1
                            restored_count = volume_restore_count

                        if ACTIVE_FILE.exists():
                            print(
                                f"{get_time()} | VOLUME RESTORED "
                                f"| COUNT: {restored_count}",
                                flush=True
                            )

            except Exception:
                pass

        time.sleep(1)

def acquire_wake_lock():

    subprocess.run(
        ["termux-wake-lock"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True
    )

def release_wake_lock():
    subprocess.run(
        ["termux-wake-unlock"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )

def stop_player():
    subprocess.run(
        ["termux-media-player", "stop"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )

def stop_command():

    try:
        lock_handle = open(SESSION_LOCK_FILE, "a+")

    except OSError:
        print("Unable to access session lock.")
        return

    try:
        fcntl.flock(
            lock_handle,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

        print("No active session.")

        SESSION_FILE.unlink(missing_ok=True)
        return

    except BlockingIOError:

        STOP_FILE.touch()
        stop_player()

        print("Stop command sent.")

    finally:

        try:
            fcntl.flock(
                lock_handle,
                fcntl.LOCK_UN
            )
        except OSError:
            pass

        lock_handle.close()

def alarm_loop():

    global alarm_started_at
    print(f"\n{LOG_RED}{get_time()} | THEFT ALARM ACTIVATED!{LOG_RESET}")
    ACTIVE_FILE.touch()
    alarm_started_at = time.monotonic()
    last_status["connected"] = False
    draw_header()

    try:
        while True:

            if STOP_FILE.exists():
                print(f"\n{get_time()} | ALARM STOPPED BY USER.")
                break

            subprocess.run(
                ["termux-media-player", "play", str(ALARM_FILE)],
                stdout=subprocess.DEVNULL,
                check=True
            )

            for _ in range(ALARM_DURATION):

                if STOP_FILE.exists():
                    break

                time.sleep(1)
                draw_header()

            if STOP_FILE.exists():
                break

            time.sleep(ALARM_GAP)

    finally:
        alarm_started_at = None
        stop_player()
        ACTIVE_FILE.unlink(missing_ok=True)

def target_alarm_loop():

    if STOP_FILE.exists():
        return

    print(
        f"\n{LOG_GREEN}{get_time()} | "
        f"BATTERY TARGET ALARM ACTIVATED!{LOG_RESET}"
    )

    ACTIVE_FILE.touch()

    try:
        subprocess.run(
            ["termux-media-player", "play", str(ALARM_FILE)],
            stdout=subprocess.DEVNULL,
            check=True
        )

        for _ in range(TARGET_ALARM_DURATION):

            if STOP_FILE.exists():
                break

            time.sleep(1)

    finally:
        stop_player()
        ACTIVE_FILE.unlink(missing_ok=True)


def draw_mode_box():

    columns, _ = shutil.get_terminal_size((40, 24))

    inner = max(20, columns - 3)
    content = inner - 2

    title = "// YSNZ ANTI-THEFT //"
    version = f"v{VERSION}"

    if len(title) + len(version) + 1 > content:
        title = "// YSNZ //"

    footer_left = f"VERSION : {VERSION}"
    footer_right = "BY : YSNZ"

    def line(text="", color=None):
        text = text[:content].ljust(content)

        if color:
            text = color + text + LOG_RESET

        return LOG_CYAN + "│" + LOG_RESET + " " + text + " " + LOG_CYAN + "│" + LOG_RESET

    def split_row(left, right):
        gap = max(1, content - len(left) - len(right))
        return left + " " * gap + right

    top = LOG_CYAN + "┌" + "─" * inner + "┐" + LOG_RESET
    sep = LOG_CYAN + "├" + "─" * inner + "┤" + LOG_RESET
    bottom = LOG_CYAN + "└" + "─" * inner + "┘" + LOG_RESET

    print()
    print(top)
    print(line(split_row(title, version), LOG_CYAN))
    print(sep)
    print(line("SELECT OPERATION MODE"))
    print(line())
    print(line("[1]  Anti-Theft Mode"))
    print(line("     alarm saat charger dicabut"))
    print(line())
    print(line("[2]  Charging Alarm Mode"))
    print(line("     alarm saat target tercapai"))
    print(line())
    print(sep)
    print(line(split_row(footer_left, footer_right), LOG_CYAN))
    print(bottom)
    print()


def choose_operation_mode():

    draw_mode_box()

    while True:

        mode_input = input("Select mode (1-2): ").strip()

        if mode_input == "1":
            return "ANTI_THEFT"

        if mode_input == "2":
            return "CHARGING_ALARM"

        print(f"{LOG_RED}Invalid selection! Enter 1 or 2.{LOG_RESET}")

def main():

    global volume_restore_count, TARGET_PERCENT, OPERATION_MODE

    if not ALARM_FILE.exists():
        print("ERROR: Alarm audio file not found!")
        return

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)

    if not acquire_session_lock():
        print("a YSNZ session is already running.")
        return

    atexit.register(release_session_lock)
    atexit.register(release_wake_lock)

    OPERATION_MODE = choose_operation_mode()

    if OPERATION_MODE == "CHARGING_ALARM":

        while True:

            user_input = input(
                f"\nEnter battery target (1-100) [{TARGET_PERCENT}%]: "
            ).strip()

            if user_input == "":
                target = TARGET_PERCENT
            else:
                try:
                    target = int(user_input)
                except ValueError:
                    print("Invalid input! Please enter a number.")
                    continue

            if not 1 <= target <= 100:
                print("Invalid target! Enter a value between 1 and 100.")
                continue

            current_percentage = get_battery()["percentage"]

            if target <= current_percentage:
                print(
                    f"\nINVALID TARGET: {target}%"
                    f" is not higher than current battery: "
                    f"{current_percentage}%"
                )
                continue

            TARGET_PERCENT = target
            break

    print("\033[3J\033[2J\033[H", end="", flush=True)
    print_info_box()
    worker_start_time = datetime.now().astimezone()
    worker_start_monotonic = time.monotonic()

    acquire_wake_lock()


    STOP_FILE.unlink(missing_ok=True)
    SESSION_FILE.write_text(str(os.getpid()))


    if OPERATION_MODE == "ANTI_THEFT":

        volume_thread = threading.Thread(
            target=volume_guard_worker,
            daemon=True
        )

        volume_thread.start()


    state = "IDLE"
    last_percentage = None
    last_displayed_restore_count = 0
    target_alarm_triggered = False
    active_session = None
    worker_history = []

    if OPERATION_MODE == "CHARGING_ALARM":

        initial_data = get_battery()
        initial_connected = initial_data["plugged"] != "UNPLUGGED"
        last_connected = initial_connected
        initial_percentage = initial_data["percentage"]
        initial_temperature = float(initial_data["temperature"])

        if initial_connected:
            active_session = start_charging_session(
                initial_data,
                OPERATION_MODE
            )
            state = "ARMED"
            log_session_started(len(worker_history) + 1)

    shutdown_reason = "Unknown."
    MAX_BATTERY_FAILURES = 3
    battery_failures = 0

    while True:

        try:

            if STOP_FILE.exists():

                shutdown_reason = "Stop Command."
                break

            data = get_battery()
            plugged = data["plugged"]
            percentage = data["percentage"]
            record_battery_sample(percentage)
            temperature = float(data["temperature"])
            battery_failures = 0

            connected = plugged != "UNPLUGGED"

            # ==================================
            # CHARGING ALARM MODE
            # ==================================

            if OPERATION_MODE == "CHARGING_ALARM":


                if connected != last_connected:

                    stop_waiting_animation()

                    if connected:
                        active_session = start_charging_session(
                            data,
                            OPERATION_MODE
                        )

                        log_session_started(len(worker_history) + 1)

                    else:
                        session_record = finish_charging_session(
                            active_session,
                            data,
                            "CHARGER DISCONNECTED"
                        )

                        if session_record is not None:
                            worker_history.append(session_record)

                        active_session = None

                        log_session_ended(len(worker_history), session_record)

                    last_connected = connected

                if percentage != last_percentage:

                    stop_waiting_animation()

                    eta_text = None

                    if connected:
                        eta = estimate_remaining_seconds(
                            TARGET_PERCENT,
                            percentage
                        )
                        eta_text = f"ETA {format_eta(eta)}"

                    log_battery(
                        percentage,
                        temperature,
                        last_percentage,
                        eta_text
                    )

                    last_percentage = percentage

                if connected:
                    stop_waiting_animation()
                else:
                    start_waiting_animation()

                if percentage >= TARGET_PERCENT and not target_alarm_triggered:

                    target_alarm_triggered = True
                    stop_waiting_animation()

                    print(
                        f"{LOG_GREEN}{get_time()} | TARGET REACHED "
                        f"({TARGET_PERCENT}%){LOG_RESET}"
                    )

                    restore_music_volume()

                    target_alarm_loop()

                    if STOP_FILE.exists():
                        continue

                    print(
                        f"{LOG_GREEN}{get_time()} | "
                        f"CHARGING ALARM COMPLETED. MONITORING CONTINUES."
                        f"{LOG_RESET}"
                    )

                    state = "TARGET_REACHED"

                time.sleep(CHECK_INTERVAL)
                continue


            # ==================================
            # IDLE
            # ==================================

            if state == "IDLE":

                if connected:

                    stop_waiting_animation()
                    state = "ARMED"

                    active_session = start_charging_session(
                        data,
                        OPERATION_MODE
                    )

                    last_percentage = None
                    target_alarm_triggered = False

                    with volume_restore_lock:
                        volume_restore_count = 0

                    last_displayed_restore_count = 0

                    print()

                    log_session_started(len(worker_history) + 1)
                    print(
                        f"{LOG_CYAN}{get_time()} | "
                        f"PROTECTION ARMED{LOG_RESET}"
                    )

                else:
                    start_waiting_animation()

            # ==================================
            # ARMED / TARGET REACHED
            # ==================================

            if state in ("ARMED", "TARGET_REACHED"):

                if percentage != last_percentage:

                    log_battery(
                        percentage,
                        temperature,
                        last_percentage
                    )

                    last_percentage = percentage

                if percentage >= TARGET_PERCENT and state == "ARMED":

                    state = "TARGET_REACHED"

                    print(
                        f"{LOG_GREEN}{get_time()} | TARGET REACHED "
                        f"({TARGET_PERCENT}%){LOG_RESET}"
                    )
                    print(
                        f"{LOG_GREEN}{get_time()} | "
                        f"PROTECTION REMAINS ACTIVE{LOG_RESET}"
                    )

                if not connected:

                    session_record = finish_charging_session(
                        active_session,
                        data,
                        "CHARGER DISCONNECTED"
                    )

                    if session_record is not None:
                        with volume_restore_lock:
                            session_record["Volume Restore Count"] = (
                                volume_restore_count
                            )

                        worker_history.append(session_record)

                    active_session = None
                    uptime_started_at = None

                    log_session_ended(len(worker_history), session_record)
                    state = "ALARM"

            if state in ("ARMED", "TARGET_REACHED"):

                with volume_restore_lock:
                    current_restore_count = volume_restore_count

                if current_restore_count != last_displayed_restore_count:

                    print(
                        f"{get_time()} | VOLUME RESTORED "
                        f"| COUNT: {current_restore_count}"
                    )

                    last_displayed_restore_count = current_restore_count


            # ==================================
            # ALARM
            # ==================================

            if state == "ALARM":

                volume_guard_enabled.set()
                alarm_loop()
                volume_guard_enabled.clear()

                state = "IDLE"
                last_percentage = None


            time.sleep(CHECK_INTERVAL)

        except KeyboardInterrupt:

            shutdown_reason = "CTRL + C"
            break

        except Exception as error:

            print(f"\n{LOG_RED}{get_time()} | ERROR: {error}{LOG_RESET}")

            battery_failures += 1

            if (
                battery_failures >= MAX_BATTERY_FAILURES
                and OPERATION_MODE == "ANTI_THEFT"
            ):

                print(
                    f"\n{LOG_RED}{get_time()} | "
                    f"BATTERY MONITORING LOST!{LOG_RESET}"
                )

                volume_guard_enabled.set()

                try:
                    alarm_loop()

                except Exception as alarm_error:
                    print(
                        f"{LOG_RED}{get_time()} | "
                        f"ALARM ERROR: {alarm_error}{LOG_RESET}"
                    )

                finally:
                    volume_guard_enabled.clear()

            time.sleep(CHECK_INTERVAL)

    # ==================================
    # WORKER FINALIZATION
    # ==================================
    header_frozen = True
    volume_guard_enabled.clear()

    if active_session is not None:

        try:
            stop_data = get_battery()

            session_record = finish_charging_session(
                active_session,
                stop_data,
                "MONITORING STOPPED"
            )

            if session_record is not None:

                if OPERATION_MODE == "ANTI_THEFT":

                    with volume_restore_lock:
                        session_record["Volume Restore Count"] = (
                            volume_restore_count
                        )

                worker_history.append(session_record)

        except Exception as error:

            print(f"\n{LOG_RED}FINALIZATION ERROR: {error}{LOG_RESET}")

    stop_waiting_animation()

    report = format_worker_report(
        OPERATION_MODE,
        worker_start_time,
        worker_start_monotonic,
        worker_history,
        shutdown_reason
    )

    if worker_history:
        print("\033[r\033[2J\033[H", end="", flush=True)

        print()
        print(report)
        print()

    while worker_history:

        try:
            save_choice = input("Save report to TXT? [y/n]: ").strip().lower()

        except (KeyboardInterrupt, EOFError):
            save_choice = "n"
            print()

        if save_choice in ("y", "yes"):

            try:
                report_path = save_worker_report(
                    report,
                    OPERATION_MODE
                )

                print(f"\nReport saved: {report_path}")

            except Exception as error:

                print(f"\n{LOG_RED}SAVE ERROR: {error}{LOG_RESET}")

            break

        elif save_choice in ("n", "no"):

            print("\nReport not saved.")
            break

        else:

            print("Invalid input. Enter y or n.")


    # ==================================
    # WORKER CLEANUP
    # ==================================

    stop_waiting_animation()

    volume_guard_enabled.clear()
    volume_guard_stop.set()

    stop_player()

    for runtime_file in (
        ACTIVE_FILE,
        STOP_FILE,
        SESSION_FILE
    ):

        try:
            runtime_file.unlink(missing_ok=True)

        except Exception:
            pass

    release_wake_lock()

    print(f"\n{LOG_GREY}{get_time()} | MONITORING STOPPED.{LOG_RESET}")

# ==========================================
# LAUNCHER & WORKER
# ==========================================

def launch_worker():

    command = [
        "am",
        "startservice",
        "--user", "0",
        "-n",
        "com.termux/com.termux.app.RunCommandService",
        "-a",
        "com.termux.RUN_COMMAND",
        "--es",
        "com.termux.RUN_COMMAND_PATH",
        sys.executable,
        "--esa",
        "com.termux.RUN_COMMAND_ARGUMENTS",
        f"{Path(__file__).resolve()},worker",
        "--es",
        "com.termux.RUN_COMMAND_WORKDIR",
        str(Path.home()),
        "--ez",
        "com.termux.RUN_COMMAND_BACKGROUND",
        "false",
        "--es",
        "com.termux.RUN_COMMAND_SESSION_ACTION",
        "0"
    ]

    result = subprocess.run(command)

    if result.returncode != 0:
        print("ERROR: Unable to launch YSNZ session.")


# ==========================================
# COMMAND HANDLER
# ==========================================

if __name__ == "__main__":

    if len(sys.argv) > 1 and sys.argv[1] == "stop":
        stop_command()

    elif len(sys.argv) > 1 and sys.argv[1] == "worker":
        main()

    else:
        launch_worker()

