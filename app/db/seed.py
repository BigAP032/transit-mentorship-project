"""Sample data: part of lines 1 and 16.

The stop names and their order on the way there are real. The travel times are made up.
On the way back the bus stops on the other side of the street: every stop in the middle of a line
has a twin called "<name> (opposite)". The two end stops are used in both directions.
"""

from sqlalchemy import select

from app.models import Route, RouteStop, Segment, Stop

# Line name -> its stops in driving order, for each direction.
LINES = {
    "1": {
        "there": [
            "kv. Yuzhen", "Yuzhen Polah", "CDG Valentina", "Asen Hristoforov St",
            "OU Stefan Karadzha", "Poshtata", "Municipality District South", "Makedonia St",
            "Billa 2", "Stochna Gara", "Baykal", "Trimontium",
        ],
        "back": [
            "Trimontium", "Baykal (opposite)", "Stochna Gara (opposite)", "Billa 2 (opposite)",
            "Makedonia St (opposite)", "Municipality District South (opposite)", "Poshtata (opposite)",
            "OU Stefan Karadzha (opposite)", "Asen Hristoforov St (opposite)", "CDG Valentina (opposite)",
            "Yuzhen Polah (opposite)", "kv. Yuzhen",
        ],
    },
    "16": {
        "there": [
            "kv. Yuzhen (Last stop)", "kv. Yuzhen", "Yuzhen Polah", "CDG Valentina",
            "Asen Hristoforov St", "Verdi", "Kamela", "Belia Dom",
            "Roman Aqueduct", "Youth Hill", "Stomatologichen Fakultet", "Central Railway Station",
        ],
        "back": [
            "Central Railway Station", "Stomatologichen Fakultet (opposite)", "Youth Hill (opposite)",
            "Roman Aqueduct (opposite)", "Belia Dom (opposite)", "Kamela (opposite)", "Verdi (opposite)",
            "Asen Hristoforov St (opposite)", "CDG Valentina (opposite)", "Yuzhen Polah (opposite)",
            "kv. Yuzhen (opposite)", "kv. Yuzhen (Last stop)",
        ],
    },
}

# The number saved in route_stops.direction for each list above.
DIRECTIONS = {"there": 1, "back": -1}

# (stop, next stop, seconds): the driving time of each street, the same in both directions.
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


# Seconds to drive between two neighbouring stops. " (opposite)" is dropped first,
# so the way back uses the time of the same street.
def street_seconds(first, second):
    first = first.removesuffix(" (opposite)")
    second = second.removesuffix(" (opposite)")
    for a, b, seconds in STREETS:
        if {a, b} == {first, second}:
            return seconds
    raise ValueError(f"No street between {first!r} and {second!r}")


# Adds the sample data, only if there are no stops yet. The caller does the commit.
def add_sample_data(session):
    if session.scalar(select(Stop)) is not None:
        return

    # 1. Stops and routes. The stops of the way there come first, so they keep ids 1-20.
    #    dict.fromkeys() makes sure a stop used more than once is added once.
    all_names = [name for line in LINES.values() for name in line["there"]]
    all_names += [name for line in LINES.values() for name in line["back"]]
    stops = {name: Stop(name=name) for name in dict.fromkeys(all_names)}
    routes = {line_name: Route(line_name=line_name) for line_name in LINES}
    session.add_all([*stops.values(), *routes.values()])
    session.flush()  # sends them to PostgreSQL now, so they get the ids used below

    # 2. Segments: one one-way segment for every two neighbouring stops of every direction.
    #    A street that two lines share is added once.
    added = set()
    for direction_name in DIRECTIONS:
        for line in LINES.values():
            names = line[direction_name]
            for first, second in zip(names, names[1:]):
                if (first, second) in added:
                    continue
                added.add((first, second))
                session.add(Segment(
                    from_stop_id=stops[first].id, to_stop_id=stops[second].id,
                    base_time_seconds=street_seconds(first, second),
                ))

    # 3. The stops of each route, for each direction, numbered 1, 2, 3, ...
    for line_name, line in LINES.items():
        for direction_name, direction in DIRECTIONS.items():
            for order, name in enumerate(line[direction_name], start=1):
                session.add(RouteStop(
                    route_id=routes[line_name].id, direction=direction,
                    stop_id=stops[name].id, stop_order=order,
                ))
