"""The graph of the bus network, and Dijkstra's algorithm to find the fastest path in it."""

import heapq


# Seconds it takes to drive a segment right now: base time x traffic, at least 1.
def segment_seconds(segment):
    return max(1, round(segment.base_time_seconds * segment.traffic_multiplier))


# Builds the graph: {from_stop_id: [(to_stop_id, seconds), ...]}
# with_traffic=False uses the base times, as if no street had any traffic.
def build_graph(segments, with_traffic=True):
    graph = {}
    for segment in segments:
        seconds = segment_seconds(segment) if with_traffic else segment.base_time_seconds
        neighbours = graph.setdefault(segment.from_stop_id, [])
        neighbours.append((segment.to_stop_id, seconds))
    return graph


# Dijkstra: returns (seconds, [stop ids]) for the fastest path, or None if there is no path.
def shortest_path(graph, start_id, goal_id):
    # Each item is (seconds so far, number of stops, path). heapq always gives back the
    # smallest one: the fewest seconds first, then (on a tie) the fewest stops.
    queue = [(0, 1, [start_id])]
    visited = set()

    while queue:
        seconds, stop_count, path = heapq.heappop(queue)
        stop_id = path[-1]
        if stop_id == goal_id:
            return seconds, path
        if stop_id in visited:
            continue  # we already got here in a faster way
        visited.add(stop_id)

        for next_id, travel_seconds in graph.get(stop_id, []):
            heapq.heappush(queue, (seconds + travel_seconds, stop_count + 1, path + [next_id]))

    return None
