"""Moderation domain — team-admin, stream-owner and superuser moderation.

Three tiers (see docs/MODERATION-BRAINSTORM.md, decisions locked 2026-12-07):

- **Team Admin / Team Owner** moderate the MEMBERS of their team (warn,
  kick with a rejoin-approval flow, change roles — but an admin cannot
  demote another admin, D2).
- **Stream Owner** (and, per D1, a team ADMIN of a team assigned to the
  stream) moderate the stream's SUBSCRIBERS: warn, mute/timeout, remove
  subscriber, moderator-delete. Bans are stream STRUCTURE — owner+SU only.
- **Superuser** moderates everything, everywhere, and is exempt from every
  restriction (the house pattern).

Reading is NEVER revoked (the DM-policy principle applied org-wide): a
muted/timeout user keeps viewing everything; only writes are refused.
"""