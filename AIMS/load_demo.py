"""Charge bornée à un cœur pendant au plus 120 secondes."""
import time
end = time.monotonic() + 120
while time.monotonic() < end:
    busy = time.monotonic() + .08
    while time.monotonic() < busy:
        pass
    time.sleep(.02)
