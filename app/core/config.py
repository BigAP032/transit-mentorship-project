"""The app's settings, read from .env once when the app starts."""

import os

from load_env import load_env

load_env()


# Reads SIMULATION_SPEED from .env (1 if it's missing). Stops the app with a clear message
# if the value isn't a number from above 0 up to 100.
def read_speed():
    text = os.environ.get("SIMULATION_SPEED", "1")
    try:
        speed = float(text)
    except ValueError:
        speed = 0  # not a number: refused just below
    # "not 0 < speed <= 100" also refuses "nan" and "inf", which float() accepts.
    if not 0 < speed <= 100:
        raise ValueError(f"SIMULATION_SPEED must be a number above 0 and at most 100, not {text!r}")
    return speed


# How fast the simulation runs. One tick is always 1 simulated second; the speed sets how many
# ticks happen per real second: 1 = real time, 10 = ten times faster (for demos).
SIMULATION_SPEED = read_speed()
