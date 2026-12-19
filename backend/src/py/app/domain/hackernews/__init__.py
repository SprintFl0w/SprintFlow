"""Hacker News → simple topics (2026-12, minimal rewrite).

One SAQ job (``jobs.py``), no schema, no policy module, no knobs: every
hour the job takes HN's CURRENT top 20 and — for each story —
find-or-creates a SIMPLE topic in the public ``hacker-news`` simple-mode
stream, posting one bot message with the link + score + comment count.
The topic row itself is the dedupe (a story whose topic already exists is
skipped), so there is no ledger table and nothing to configure.

The ``hn-aggregator`` webhook bot is the posting identity (visible and
pausable in /admin/integrations); if an admin DELETES it, the next hour's
run simply re-creates it. If an admin deletes the stream, the next run
re-creates that too — the sync is fully self-healing by design.
"""

from app.domain.hackernews.jobs import sync_top_stories

__all__ = ["sync_top_stories"]
