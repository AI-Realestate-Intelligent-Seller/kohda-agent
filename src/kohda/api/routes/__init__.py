"""Kohda's routes, one file per group in the API reference. main.create_app includes them in this order."""

from kohda.api.routes import admin, chat, knowledge, memories, system, threads

ROUTERS = [system.router, chat.router, threads.router, admin.router, memories.router, knowledge.router]
HUB_ONLY = [admin.router, knowledge.router]  # left out in cloud mode (main.create_app)
