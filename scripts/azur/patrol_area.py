"""Patrol-only geographic exclusions in registered atlas pixels."""
import heapq
import math

from azur_navigation import travel

# Conservative operator-policy buffer around the registered central city
# waypoint, not a claim about the game's exact multiplayer boundary.
CITY_MAP = "101000"
CITY_CENTER = (2875., 3389.)
CITY_RADIUS = 720.
BYPASS_RADIUS = 850.


def excluded(map_id, point, radius=CITY_RADIUS):
    return map_id == CITY_MAP and math.dist(point, CITY_CENTER) <= radius


def segment_allowed(map_id, start, end, radius=CITY_RADIUS):
    if map_id != CITY_MAP:
        return True
    dx, dy = (end[0]-start[0], end[1]-start[1])
    size = dx*dx+dy*dy
    fraction = 0. if not size else max(0., min(1., (
        (CITY_CENTER[0]-start[0])*dx+(CITY_CENTER[1]-start[1])*dy)/size))
    return not excluded(map_id, (start[0]+fraction*dx, start[1]+fraction*dy), radius)


def bypass(map_id, start, end, radius=CITY_RADIUS):
    """Shortest visible chain around the city; None means do not send movement."""
    if segment_allowed(map_id, start, end, radius):
        return []
    if excluded(map_id, start, radius) or excluded(map_id, end, radius):
        return None
    outer = radius + (BYPASS_RADIUS - CITY_RADIUS)
    nodes = [start, end] + [(CITY_CENTER[0]+outer*math.cos(i*math.tau/16),
                             CITY_CENTER[1]+outer*math.sin(i*math.tau/16))
                            for i in range(16)]
    queue = [(0., 0, ())]
    seen = set()
    while queue:
        distance, index, path = heapq.heappop(queue)
        if index in seen:
            continue
        if index == 1:
            return [nodes[i] for i in path]
        seen.add(index)
        steps = path if index == 0 else (*path, index)
        for j in range(1, len(nodes)):
            if j not in seen and segment_allowed(map_id, nodes[index], nodes[j], radius):
                heapq.heappush(queue, (distance+math.dist(nodes[index], nodes[j]), j, steps))
    return None


def eligible_node(map_id, node):
    return (map_id != CITY_MAP or
            (math.dist((node["LandingX"], node["LandingY"]), CITY_CENTER) >
             CITY_RADIUS + node.get("ArrivalRadius", 0) + 70.))


def patrol_travel(client, atlas, target, exclude=None):
    map_id = atlas.map["Id"]
    return travel(client, atlas, target, exclude=exclude,
                  allowed_node=lambda node: eligible_node(map_id, node))
