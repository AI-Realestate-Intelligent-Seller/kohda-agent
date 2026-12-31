"""Cloud-mode routes: /auth/* (sign-in), /workspaces/* (with projects, the coding desk and the GitHub pickers), /invites/*, /connections/*,
/uploads/*, /voice/* and /slack/* (Phase 6). Added by cloud.app.install."""

from kohda.cloud.routes import (
           agents,
           apps,
           auth,
           coding,
           connections,
           database,
           email_sign_in,
           invites,
           onboarding,
           panel,
           projects,
           slack,
           uploads,
           visitors,
           voice,
           workspaces,
)

ROUTERS = [email_sign_in.router, auth.router, onboarding.router, workspaces.router, invites.router, connections.router, uploads.router, voice.router, projects.router, apps.router,
           coding.router, agents.router, database.router, panel.router, visitors.router, slack.router]
