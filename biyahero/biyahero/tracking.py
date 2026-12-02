"""Works out where a bus is on its trip (a time-based simulation).

The bus drives in a straight line from stop to stop at AVERAGE_KMH and waits
DWELL_SECONDS at every stop point in between. There is no GPS device: the
position is calculated from the time since the trip started, so every viewer
sees the same thing.
"""
from models import Bus

AVERAGE_KMH = 40
DWELL_SECONDS = 5 * 60


def timetable(points):
    """[(arrive, depart, km_from_previous)] in seconds after the start."""
    rows = [(0.0, float(DWELL_SECONDS), 0.0)]     # boarding at the start
    for index in range(1, len(points)):
        km = Bus.distance_to(points[index - 1], points[index])
        arrive = rows[-1][1] + km / AVERAGE_KMH * 3600
        last = index == len(points) - 1
        rows.append((arrive, arrive if last else arrive + DWELL_SECONDS, km))
    return rows


def trip_position(points, elapsed):
    """The state of a trip 'elapsed' seconds after it started."""
    elapsed = max(0.0, elapsed)
    rows = timetable(points)
    status, current, following = "arrived", len(points) - 1, None
    latitude, longitude = points[-1].latitude, points[-1].longitude
    wait = 0.0

    for index, (arrive, depart, _) in enumerate(rows[:-1]):
        next_arrive = rows[index + 1][0]
        if elapsed < depart:                       # waiting at a stop
            status, current, following = "stopped", index, index + 1
            latitude, longitude = points[index].latitude, points[index].longitude
            wait = depart - elapsed
            break
        if elapsed < next_arrive:                  # driving to the next stop
            status, current, following = "driving", index, index + 1
            part = (elapsed - depart) / (next_arrive - depart)
            a, b = points[index], points[index + 1]
            latitude = a.latitude + (b.latitude - a.latitude) * part
            longitude = a.longitude + (b.longitude - a.longitude) * part
            break

    return {
        "status": status,
        "latitude": latitude,
        "longitude": longitude,
        "current_index": current,      # stop it is at, or last one it left
        "next_index": following,
        "departs_in": wait,
        # trip-time seconds until arrival at each stop (0 = already there)
        "etas": [max(0.0, arrive - elapsed) for arrive, _, _ in rows],
    }
