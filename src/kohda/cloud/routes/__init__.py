"""Cloud-mode routes: /auth/* (sign-in), /workspaces/*, /invites/*, /uploads/* and /voice/*. Added by cloud.app.install."""

from kohda.cloud.routes import auth, invites, uploads, voice, workspaces

ROUTERS = [auth.router, workspaces.router, invites.router, uploads.router, voice.router]
