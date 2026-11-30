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
# YSNZ ANTI-THEFT CHARGING v3.0
# ==========================================

TARGET_PERCENT = 100
ALARM_DURATION = 30
TARGET_ALARM_DURATION = 15
ALARM_GAP = 1
CHECK_INTERVAL = 3
MEDIA_MAX_VOLUME = 150

volume_guard_enabled = threading.Event()
volume_guard_stop = threading.Event()
waiting_animation_stop = threading.Event()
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

def print_banner(operation_mode):

    width = shutil.get_terminal_size((80, 24)).columns
    width = max(30, width)

    if operation_mode == "ANTI_THEFT":
        title = "// ＡＮＴＩ－ＴＨＥＦＴ ＳＹＳＴＥＭ //"
    else:
        title = "// ＣＨＡＲＧＩＮＧ ＡＬＡＲＭ ＳＹＳＴＥＭ //"

    left_footer = "VERSION : 1.0.0"
    right_footer = "BY : YSNZ"

    CYAN = "\033[38;2;0;215;255m"
    WHITE = "\033[38;2;230;237;243m"
    GREY = "\033[38;2;115;127;140m"
    BOLD = "\033[1m"
    RESET = "\033[0m"

    inner_width = width - 2

    def display_width(value):
        return sum(
            2 if ord(char) > 127 else 1
            for char in value
        )

    title_width = display_width(title)

    left_padding = max(0, (inner_width - title_width) // 2)
    right_padding = max(0, inner_width - title_width - left_padding)

    title_line = (
        " " * left_padding
        + title
        + " " * right_padding
    )

    footer_gap = max(
        1,
        inner_width - display_width(left_footer) - display_width(right_footer)
    )

    footer_line = left_footer + (" " * footer_gap) + right_footer
    empty_line = " " * inner_width

    top = "┌" + "─" * inner_width + "┐"
    bottom = "└" + "─" * inner_width + "┘"

    print()
    print(CYAN + top + RESET)
    print(CYAN + "│" + empty_line + "│" + RESET)
    print(CYAN + "│" + WHITE + BOLD + title_line + RESET + CYAN + "│" + RESET)
    print(CYAN + "│" + empty_line + "│" + RESET)
    print(CYAN + "│" + GREY + footer_line + RESET + CYAN + "│" + RESET)
    print(CYAN + bottom + RESET)
    print()

def get_battery():
    result = subprocess.check_output(
        ["termux-battery-status"],
        text=True
    )
    return json.loads(result)

def get_cycle_count(data):

    cycle = data.get("cycle")

    try:
        return int(cycle)
    except (TypeError, ValueError):
        return "N/A"


def start_charging_session(data, mode):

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
        "End Reason"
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
        "End Reason": end_reason
    }

    # CSV BACKUP

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)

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
        "              YSNZ REPORT",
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
            f"Start Time : {datetime.fromisoformat(session.get('Start Time', 'N/A')).strftime('%d-%m-%Y %H:%M:%S') if session.get('Start Time', 'N/A') != 'N/A' else 'N/A'}",
            f"End Time   : {datetime.fromisoformat(session.get('End Time', 'N/A')).strftime('%d-%m-%Y %H:%M:%S') if session.get('End Time', 'N/A') != 'N/A' else 'N/A'}",
            f"Duration   : {format_duration(session.get('Duration Seconds', 0))}",
            f"Battery    : {session.get('Start Battery', 'N/A')}% -> {session.get('End Battery', 'N/A')}%",
            f"Cycle      : {session.get('Cycle Start', 'N/A')} -> {session.get('Cycle End', 'N/A')}",
            f"Cycle Delta: {session.get('Cycle Delta', 'N/A')}",
            f"Temperature: {session.get('Start Temperature', 'N/A')} -> {session.get('End Temperature', 'N/A')}",
            f"End Reason : {session.get('End Reason', 'N/A')}",
        ])

        if operation_mode == "ANTI_THEFT":
            lines.append(
                f"Volume Restores   : {session.get('Volume Restore Count', 0)}"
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
        "%H-%M -- %d-%m-%Y.txt"
    )

    report_path = report_dir / filename

    report_path.write_text(
        report,
        encoding="utf-8"
    )

    return report_path

def print_system_status(state, connected, percentage, temperature):

    charger_status = "CONNECTED" if connected else "DISCONNECTED"

    battery_status = (
        f"{percentage}%"
        if percentage is not None else "--"
    )

    temp_status = (
        f"{temperature:.1f}°C"
        if temperature is not None else "--"
    )

    print()
    print("[ SYSTEM STATUS ]")
    print()

    if OPERATION_MODE == "ANTI_THEFT":
        print(f" ├─ State                : {state}")

    print(f" ├─ Charger              : {charger_status}")
    print(f" ├─ Battery              : {battery_status}")

    if OPERATION_MODE == "ANTI_THEFT":
        print(f" ├─ Temp                 : {temp_status}")

        with volume_restore_lock:
            restore_count = volume_restore_count

        print(f" └─ Volume Restore Count : {restore_count}")

    else:
        print(f" └─ Temp                 : {temp_status}")

    print("--------------------------------------")
    print()


def waiting_animation():

    print()

    dots = 1

    while not waiting_animation_stop.is_set():

        print(
            f"\rWaiting for charger{'.' * dots}\033[K",
            end="",
            flush=True
        )

        dots += 1

        if dots > 5:
            dots = 1

        waiting_animation_stop.wait(0.8)

    print("\r" + " " * 40 + "\r", end="", flush=True)


def start_waiting_animation():

    global waiting_animation_thread

    if waiting_animation_thread is None:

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
                    text=True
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
                        stderr=subprocess.DEVNULL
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

    print(f"\n{LOG_RED}{get_time()} | THEFT ALARM ACTIVATED!{LOG_RESET}")
    ACTIVE_FILE.touch()

    try:
        while True:

            if STOP_FILE.exists():
                print(f"\n{get_time()} | ALARM STOPPED BY USER.")
                break

            subprocess.run(
                ["termux-media-player", "play", str(ALARM_FILE)],
                check=True
            )

            for _ in range(ALARM_DURATION):

                if STOP_FILE.exists():
                    break

                time.sleep(1)

            if STOP_FILE.exists():
                break

            time.sleep(ALARM_GAP)

    finally:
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
            check=True
        )

        for _ in range(TARGET_ALARM_DURATION):

            if STOP_FILE.exists():
                break

            time.sleep(1)

    finally:
        stop_player()
        ACTIVE_FILE.unlink(missing_ok=True)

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

    print("\033[38;2;0;215;255m")
    print("YSNZ BATTERY CONFIGURATION")
    print(LOG_RESET)

    print("\nSELECT OPERATION MODE :")
    print()
    print("[1] Anti-Theft Mode")
    print("[2] Charging Alarm Mode")
    print()

    while True:
        mode_input = input("Select mode (1-2): ").strip()

        if mode_input == "1":
            OPERATION_MODE = "ANTI_THEFT"
            break

        elif mode_input == "2":
            OPERATION_MODE = "CHARGING_ALARM"
            break

        print("Invalid selection! Enter 1 or 2.")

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

    print_banner(OPERATION_MODE)

    print("[ CONFIGURATION ]")
    print()

    if OPERATION_MODE == "CHARGING_ALARM":
        print(f" Target       : {TARGET_PERCENT}%")

    print(f" Alarm        : {ALARM_DURATION} SEC")
    print(f" Repeat       : {'ON' if OPERATION_MODE == 'ANTI_THEFT' else 'OFF'}")
    print(" TTS          : OFF")
    print("--------------------------------------")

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

        print()

        if initial_connected:
            print(
                f"{LOG_CYAN}{get_time()} | "
                f"CHARGER CONNECTED{LOG_RESET}"
            )

        print_system_status(
            state,
            initial_connected,
            initial_percentage,
            initial_temperature
        )

    else:

        print_system_status(
            state,
            False,
            None,
            None
        )

    shutdown_reason = "Unknown."

    while True:

        try:

            if STOP_FILE.exists():

                shutdown_reason = "Stop Command."
                break

            data = get_battery()
            plugged = data["plugged"]
            percentage = data["percentage"]
            temperature = float(data["temperature"])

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

                    else:
                        session_record = finish_charging_session(
                            active_session,
                            data,
                            "CHARGER DISCONNECTED"
                        )

                        if session_record is not None:
                            worker_history.append(session_record)

                        active_session = None

                    print("\033[9A\033[J", end="")

                    if connected:
                        print(
                            f"{LOG_CYAN}{get_time()} | "
                            f"CHARGER CONNECTED{LOG_RESET}"
                        )
                    else:
                        print(
                            f"{LOG_YELLOW}{get_time()} | "
                            f"CHARGER DISCONNECTED{LOG_RESET}"
                        )

                    print_system_status(
                        state,
                        connected,
                        percentage,
                        temperature
                    )

                    last_connected = connected

                if percentage != last_percentage:

                    stop_waiting_animation()

                    print(
                        f"{LOG_TIME}{get_time()}{LOG_RESET} | "
                        f"BATTERY {percentage}%"
                        f" | TEMP {temperature:.1f}°C"
                    )

                    last_percentage = percentage

                if connected:
                    stop_waiting_animation()
                else:
                    start_waiting_animation()

                if percentage >= TARGET_PERCENT and not target_alarm_triggered:

                    target_alarm_triggered = True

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

                    print_system_status(
                        state,
                        connected,
                        percentage,
                        temperature
                    )

                time.sleep(CHECK_INTERVAL)
                continue


            # ==================================
            # IDLE
            # ==================================

            if state == "IDLE":

                if connected:

                    stop_waiting_animation()
                    print("\033[9A\033[J", end="")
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
                    volume_guard_enabled.set()

                    print()

                    print_system_status(
                        state,
                        connected,
                        percentage,
                        temperature
                    )

                    print(
                        f"{LOG_CYAN}{get_time()} | "
                        f"CHARGER CONNECTED{LOG_RESET}"
                    )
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

                    print(
                        f"{LOG_TIME}{get_time()}{LOG_RESET} | "
                        f"BATTERY {percentage}%"
                        f" | TEMP {temperature:.1f}°C"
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

                    print_system_status(
                        state,
                        connected,
                        percentage,
                        temperature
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

                    print(
                        f"{LOG_YELLOW}{get_time()} | CHARGER DISCONNECTED!{LOG_RESET}"
                    )
                    state = "ALARM"

                    print_system_status(
                        state,
                        connected,
                        percentage,
                        temperature
                    )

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

                alarm_loop()
                volume_guard_enabled.clear()

                state = "IDLE"
                last_percentage = None

                print()
                print(f"{LOG_GREY}{get_time()} | SESSION ENDED.{LOG_RESET}")

                print_system_status(
                    state,
                    connected,
                    percentage,
                    temperature
                )

            time.sleep(CHECK_INTERVAL)

        except KeyboardInterrupt:

            shutdown_reason = "CTRL + C"
            break

        except Exception as error:

            print(f"\n{LOG_RED}{get_time()} | ERROR: {error}{LOG_RESET}")
            time.sleep(CHECK_INTERVAL)

    # ==================================
    # WORKER FINALIZATION
    # ==================================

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

    print()
    print(report)
    print()

    while True:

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

