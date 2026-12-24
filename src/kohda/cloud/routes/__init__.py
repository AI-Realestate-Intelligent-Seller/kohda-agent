"""Cloud-mode routes: /auth/* (sign-in), /workspaces/* (with projects, the coding desk and the GitHub pickers), /invites/*, /connections/*,
/uploads/*, /voice/* and /slack/* (Phase 6). Added by cloud.app.install."""

from kohda.cloud.routes import auth, coding, connections, invites, panel, projects, slack, uploads, voice, workspaces

ROUTERS = [auth.router, workspaces.router, invites.router, connections.router, uploads.router, voice.router, projects.router,
           coding.router, panel.router, slack.router]
