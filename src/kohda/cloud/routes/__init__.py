"""Cloud-mode routes: /auth/* (sign-in), /workspaces/* (with projects, the coding desk, its analytics and the GitHub pickers), /invites/*, /connections/*,
/uploads/*, /voice/*, /slack/* (Phase 6) /shared/* (a chat's share link), /preview/* (a coding task's preview) and /unsubscribe/* (follow-up emails). Added by cloud.app.install."""

from kohda.cloud.routes import (
           agents,
           analytics,
           apps,
           auth,
           coding,
           connections,
           database,
           email_sign_in,
           invites,
           onboarding,
           panel,
           previews,
           projects,
           shared,
           slack,
           unsubscribe,
           uploads,
           visitors,
           voice,
           workspaces,
)

ROUTERS = [email_sign_in.router, auth.router, onboarding.router, workspaces.router, invites.router, connections.router, uploads.router, voice.router, projects.router, apps.router,
           coding.router, analytics.router, agents.router, database.router, panel.router, visitors.router, slack.router, shared.router, previews.router, unsubscribe.router]
