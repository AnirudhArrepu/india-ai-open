import time
from uuid import UUID

GEO = "tomato:riders:geo"
SEEN = "tomato:riders:seen"

# Update the spatial index and freshness score together.
UPDATE = """
local old = redis.call('ZSCORE', KEYS[2], ARGV[1])
if old and tonumber(old) > tonumber(ARGV[4]) then return 0 end
redis.call('GEOADD', KEYS[1], ARGV[2], ARGV[3], ARGV[1])
redis.call('ZADD', KEYS[2], ARGV[4], ARGV[1])
return 1
"""


async def update_location(redis, rider_id: UUID, lat: float, lng: float):
    now = int(time.time())
    await redis.eval(UPDATE, 2, GEO, SEEN, str(rider_id), lng, lat, now)
    return now


async def location(redis, rider_id):
    seen = await redis.zscore(SEEN, str(rider_id))
    if seen is None or time.time() - seen >= 60:
        return None
    pos = await redis.geopos(GEO, str(rider_id))
    if not pos or pos[0] is None:
        return None
    lng, lat = pos[0]
    return {"lat": lat, "lng": lng, "timestamp": int(seen)}


async def nearby(redis, lat, lng, radius_km=5):
    results = await redis.execute_command("GEOSEARCH", GEO, "FROMLONLAT", lng, lat,
                                          "BYRADIUS", radius_km, "km", "ASC")
    if not results:
        return []
    scores = await redis.zmscore(SEEN, results)
    now = time.time()
    return [UUID(rider) for rider, seen in zip(results, scores) if seen is not None and now - seen < 60]
