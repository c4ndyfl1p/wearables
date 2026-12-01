# expressive_bridge.py — the two synth gloves (IDs 1 and 2), read in detail.
#
# For each glove it works out:
#   energy    how much the hand is moving                       0..1
#   roll      palm turned down (-1) ... palm turned up (+1)     -1..1
#   pitch     hand pointing down (-1) ... pointing up (+1)      -1..1
#   register  hand lowered (-1), level (0), raised (+1)         -1, 0, 1
#   twist     wrist rotating one way (-1) ... the other (+1)    -1..1
#   grit      smooth, flowing movement (0) ... jerky (1)        0..1
#
# Sends to Sonic Pi:
#   /glove/1, /glove/2   energy roll twist grit register     20 times per second
#   /flick               id strength direction grit register  on each flick
#   /still               id                                   when a hand comes to rest
#
# Run:  ~/gyroenv/bin/python expressive_bridge.py
# Hold both gloves still for 2 seconds when they connect.

import math
import time

import serial
from pythonosc.udp_client import SimpleUDPClient

# ================= SETTINGS =================
PORT = "/dev/ttyUSB0"
BAUD = 115200               # must match Serial.begin(...) in the receiver sketch
GLOVES = (1, 2)

# Energy and flicks (same as the two-hand bridge)
GYRO_FULL = 8.0
ACCEL_FULL = 15.0
SMOOTH = 0.3
FLICK_ON = 0.5
FLICK_OFF = 0.2

# How the sensor sits on the glove. Watch the meter and adjust:
#   FORWARD_AXIS points towards the fingers, SIDE_AXIS across the back of the hand.
#   If raising your hand makes "pit" go negative, flip FORWARD_SIGN, and so on.
FORWARD_AXIS, FORWARD_SIGN = 0, 1.0
SIDE_AXIS, SIDE_SIGN = 1, 1.0
TWIST_AXIS, TWIST_SIGN = 0, 1.0    # gyro axis along the forearm (turning the wrist)
FLICK_AXIS, FLICK_SIGN = 1, 1.0    # gyro axis for flicking the hand up or down

TWIST_FULL = 6.0            # rad/s of wrist rotation that counts as full twist
JERK_FULL = 400.0           # m/s^3 that counts as fully jerky
REGISTER_UP, REGISTER_DOWN, REGISTER_LEVEL = 0.45, -0.45, 0.25
STILL_ENERGY = 0.04         # below this the hand counts as still
STILL_TIME = 1.2            # seconds of stillness before a /still event
SEND_INTERVAL = 0.05        # /glove messages: 20 per second per glove
CALIBRATION_SAMPLES = 100   # about 2 seconds

# ================= SETUP =================
sonic_pi = SimpleUDPClient("127.0.0.1", 4560)
receiver = serial.Serial(PORT, BAUD, timeout=1)


def clamp(v, lo=-1.0, hi=1.0):
    return max(lo, min(hi, v))


calibration = {}
state = {}
last_print = 0.0

print("Expressive bridge running. Hold both gloves still for 2 seconds. Ctrl+C to stop.\n")

while True:
    line = receiver.readline().decode(errors="ignore").strip()
    parts = line.split(",")
    if len(parts) != 8:
        continue
    try:
        sensor = int(parts[0])
        t_ms = int(parts[1])
        ax, ay, az, gx, gy, gz = [float(v) for v in parts[2:]]
    except ValueError:
        continue
    if sensor not in GLOVES:
        continue

    now = time.monotonic()

    if sensor not in state:
        state[sensor] = {
            "energy": 0.0, "ready": True, "flicks": 0, "last_send": 0.0,
            "gravity": 9.81, "gyro_offset": [0.0] * 3,
            "lp": [0.0] * 3, "prev_lin": None, "prev_t": None,
            "twist": 0.0, "grit": 0.0, "pitch": 0.0, "roll": 0.0, "register": 0,
            "moved": False, "still_since": None,
        }
        calibration[sensor] = []
        print(f"\nGlove {sensor} connected - hold it still for 2 seconds...")

    readings = calibration[sensor]
    if len(readings) < CALIBRATION_SAMPLES:
        readings.append((ax, ay, az, gx, gy, gz))
        if len(readings) == CALIBRATION_SAMPLES:
            s = state[sensor]
            n = len(readings)
            s["gravity"] = sum(math.sqrt(r[0]**2 + r[1]**2 + r[2]**2) for r in readings) / n
            s["gyro_offset"] = [sum(r[i] for r in readings) / n for i in (3, 4, 5)]
            s["lp"] = [sum(r[i] for r in readings) / n for i in range(3)]
            print(f"\nGlove {sensor} calibrated")
        continue

    s = state[sensor]
    acc = [ax, ay, az]
    gyro = [gx - s["gyro_offset"][0], gy - s["gyro_offset"][1], gz - s["gyro_offset"][2]]

    # ---- energy (as before) ----
    turning = math.sqrt(sum(v * v for v in gyro)) / GYRO_FULL
    pushing = abs(math.sqrt(ax * ax + ay * ay + az * az) - s["gravity"]) / ACCEL_FULL
    s["energy"] += SMOOTH * (min(turning + pushing, 1.0) - s["energy"])

    # ---- orientation: a slow average of the accelerometer points at gravity ----
    for i in range(3):
        s["lp"][i] += 0.08 * (acc[i] - s["lp"][i])
    norm = math.sqrt(sum(v * v for v in s["lp"])) or 1.0
    g = [v / norm for v in s["lp"]]
    s["pitch"] = math.asin(clamp(FORWARD_SIGN * g[FORWARD_AXIS])) / (math.pi / 2)
    s["roll"] = math.asin(clamp(SIDE_SIGN * g[SIDE_AXIS])) / (math.pi / 2)

    # register with hysteresis, so it doesn't flicker at the boundaries
    if s["pitch"] > REGISTER_UP:
        s["register"] = 1
    elif s["pitch"] < REGISTER_DOWN:
        s["register"] = -1
    elif abs(s["pitch"]) < REGISTER_LEVEL:
        s["register"] = 0

    # ---- twist: rotation of the wrist ----
    raw_twist = clamp(TWIST_SIGN * gyro[TWIST_AXIS] / TWIST_FULL)
    s["twist"] += 0.4 * (raw_twist - s["twist"])

    # ---- grit: how sharply the acceleration changes (jerk) ----
    lin = [acc[i] - s["lp"][i] for i in range(3)]
    if s["prev_lin"] is not None and s["prev_t"] is not None:
        dt = (t_ms - s["prev_t"]) / 1000.0
        if 0.0 < dt <= 0.1:
            jerk = math.sqrt(sum((lin[i] - s["prev_lin"][i]) ** 2 for i in range(3))) / dt
            s["grit"] += 0.2 * (min(jerk / JERK_FULL, 1.0) - s["grit"])
    s["prev_lin"], s["prev_t"] = lin, t_ms

    # ---- continuous message ----
    if now - s["last_send"] >= SEND_INTERVAL:
        sonic_pi.send_message(f"/glove/{sensor}",
                              [s["energy"], s["roll"], s["twist"], s["grit"], s["register"]])
        s["last_send"] = now

    # ---- flicks, with a direction ----
    if s["ready"] and s["energy"] > FLICK_ON:
        direction = 1 if FLICK_SIGN * gyro[FLICK_AXIS] >= 0 else -1
        s["flicks"] += 1
        sonic_pi.send_message("/flick", [sensor, s["energy"], direction, s["grit"], s["register"]])
        s["ready"] = False
    elif not s["ready"] and s["energy"] < FLICK_OFF:
        s["ready"] = True

    # ---- coming to rest after moving ----
    if s["energy"] > 0.3:
        s["moved"] = True
    if s["energy"] < STILL_ENERGY:
        if s["still_since"] is None:
            s["still_since"] = now
        elif s["moved"] and now - s["still_since"] > STILL_TIME:
            sonic_pi.send_message("/still", [sensor])
            s["moved"] = False
    else:
        s["still_since"] = None

    # ---- meter, for tuning the settings above ----
    if now - last_print > 0.1:
        last_print = now
        out = ""
        for gid in sorted(state):
            v = state[gid]
            out += (f" [{gid}] en {v['energy']:.2f} pit {v['pitch']:+.2f} rol {v['roll']:+.2f} "
                    f"tw {v['twist']:+.2f} grit {v['grit']:.2f} reg {v['register']:+d} fl {v['flicks']:<3}")
        print("\r" + out, end="")
