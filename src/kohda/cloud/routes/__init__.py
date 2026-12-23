"""Cloud-mode routes: /auth/* (sign-in), /workspaces/*, /invites/*, /connections/*, /uploads/* and /voice/*. Added by cloud.app.install."""

from kohda.cloud.routes import auth, connections, invites, uploads, voice, workspaces

ROUTERS = [auth.router, workspaces.router, invites.router, connections.router, uploads.router, voice.router]
