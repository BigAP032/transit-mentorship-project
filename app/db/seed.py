"""Sample data: part of lines 1 and 16.

The stop names and their order are real. The travel times are made up.
"""

from sqlalchemy import select

from app.db.models import Route, RouteStop, Segment, Stop

# Line name -> its stops, in driving order.
LINES = {
    "1": [
        "kv. Yuzhen", "Yuzhen Polah", "CDG Valentina", "Asen Hristoforov St",
        "OU Stefan Karadzha", "Poshtata", "Municipality District South", "Makedonia St",
        "Billa 2", "Stochna Gara", "Baykal", "Trimontium",
    ],
    "16": [
        "kv. Yuzhen (Last stop)", "kv. Yuzhen", "Yuzhen Polah", "CDG Valentina",
        "Asen Hristoforov St", "Verdi", "Kamela", "Belia Dom",
        "Roman Aqueduct", "Youth Hill", "Stomatologichen Fakultet", "Central Railway Station",
    ],
}

# (stop, next stop, seconds). Each street is saved as 2 segments, one per direction.
STREETS = [
    # Both lines
    ("kv. Yuzhen", "Yuzhen Polah", 60),
    ("Yuzhen Polah", "CDG Valentina", 60),
    ("CDG Valentina", "Asen Hristoforov St", 90),
    # Only line 1
    ("Asen Hristoforov St", "OU Stefan Karadzha", 60),
    ("OU Stefan Karadzha", "Poshtata", 60),
    ("Poshtata", "Municipality District South", 90),
    ("Municipality District South", "Makedonia St", 60),
    ("Makedonia St", "Billa 2", 90),
    ("Billa 2", "Stochna Gara", 120),
    ("Stochna Gara", "Baykal", 90),
    ("Baykal", "Trimontium", 90),
    # Only line 16
    ("kv. Yuzhen (Last stop)", "kv. Yuzhen", 60),
    ("Asen Hristoforov St", "Verdi", 90),
    ("Verdi", "Kamela", 60),
    ("Kamela", "Belia Dom", 90),
    ("Belia Dom", "Roman Aqueduct", 60),
    ("Roman Aqueduct", "Youth Hill", 90),
    ("Youth Hill", "Stomatologichen Fakultet", 120),
    ("Stomatologichen Fakultet", "Central Railway Station", 120),
]


# Adds the sample data, only if there are no stops yet. The caller does the commit.
def add_sample_data(session):
    if session.scalar(select(Stop)) is not None:
        return

    # 1. Stops and routes. dict.fromkeys() makes sure a stop on both lines is added once.
    stops = {name: Stop(name=name) for name in dict.fromkeys(LINES["1"] + LINES["16"])}
    routes = {line_name: Route(line_name=line_name) for line_name in LINES}
    session.add_all([*stops.values(), *routes.values()])
    session.flush()  # sends them to PostgreSQL now, so they get the ids used below

    # 2. Segments: there and back.
    for first, second, seconds in STREETS:
        a, b = stops[first].id, stops[second].id
        session.add(Segment(from_stop_id=a, to_stop_id=b, base_time_seconds=seconds))
        session.add(Segment(from_stop_id=b, to_stop_id=a, base_time_seconds=seconds))

    # 3. The stops of each route, numbered 1, 2, 3, ...
    for line_name, stop_names in LINES.items():
        for order, name in enumerate(stop_names, start=1):
            session.add(RouteStop(
                route_id=routes[line_name].id, stop_id=stops[name].id, stop_order=order,
            ))
