"""File attachments domain (F4): uploads, storage backends, visibility.

Every uploaded file in SprintFlow is an ``attachment`` row — on a message
(chat, DMs, task/doc descriptions), on a task (its own file list) or on a
stream (description files, reading-room library). ``visibility`` holds the
one rule that decides who may read a row's bytes; ``storage`` (app.lib)
sits behind local/memory/s3 backends. See docs/ATTACHMENTS.md.
"""
