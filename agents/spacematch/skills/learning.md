---
name: learning
title: Learning & Growth Score
description: Academy (training modules and quizzes), the 90-day growth plan, and the Growth Score card (their marketing score, what to improve, rechecks); staff see the team's progress.
endpoints:
  - GET /learning/academy
  - PUT /learning/academy/modules/{moduleId}
  - POST /learning/academy/quiz/{trackId}
  - GET /learning/academy/team
  - PUT /learning/academy/certify
  - GET /learning/growth
  - PUT /learning/growth/items/{itemId}
  - PUT /learning/growth/level
  - GET /learning/growth/team
  - GET /growth-score/card
  - GET /growth-score/team
  - PUT /growth-score/profile
  - POST /growth-score/recheck
  - POST /growth-score/staff
  - GET /learning/academy/files
---
## Academy (/training)
- GET /learning/academy → tracks, modules done, quiz results.
- PUT /learning/academy/modules/{moduleId}: {"done": true|false}.
- POST /learning/academy/quiz/{trackId}: {"answers": [chosen option index per question]} → only when they tell you their answers.
- Staff: GET /learning/academy/team; PUT /learning/academy/certify {"email", "trackId", "on": bool}.

## 90-day plan (/growth)
- GET /learning/growth → their level and checklist. PUT /learning/growth/items/{itemId} {"done": bool}. PUT /learning/growth/level {"level": 1–10}.
- Staff: GET /learning/growth/team.

## Growth Score
- GET /growth-score/card → their score, the parts it's made of and what would raise it (staff: ?agentEmail= for an agent). GET /growth-score/team (staff) → everyone's.
- PUT /growth-score/profile: any of {"niche"?: up to 400, "instagram"?, "youtube"?, "links"?: {name: url}, "zillowReviews"?: number}.
- POST /growth-score/recheck {"agentEmail"?} → re-score now.
- Staff: POST /growth-score/staff {"agentEmail", "gbpLocation"?, "zillowVerified"?: bool}.

## Academy files
- GET /learning/academy/files → download links for the Academy files (each link works for an hour; null = not uploaded yet).
