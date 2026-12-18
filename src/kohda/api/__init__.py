"""Kohda's HTTP API. Only the Node backend calls it: browsers never reach Kohda directly.

security.py checks who is asking, deps.py hands routes their services, schemas.py holds request bodies,
streaming.py sends answers as server-sent events, routes/ holds the routes (one file per Swagger tag group),
and docs.py adds the signed-in Swagger page.
"""
