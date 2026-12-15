from __future__ import annotations

import re

from app.lib.utils.emoji_parser import (
    PROGRESS_EMOJIS,
    PROGRESS_VALUES,
    STATUS_EMOJIS,
    STATUS_VALUES,
)
from app.lib.utils.slash_commands._data import SlashCommand
from app.lib.utils.slash_commands._status import parse_priority_command, parse_progress_command, parse_status_command
from app.lib.utils.slash_commands._tables import (
    PROGRESS_ALIASES,
    STATUS_ALIASES,
)
from app.lib.utils.slash_commands._task import parse_task_command


def parse_slash_command(text: str) -> SlashCommand | None:
    """Parse any slash command into a structured SlashCommand.

    Chat-first task & project management:

    Task state (current topic):
      /done /working /checkin /block /cancel /reopen
      /status <value>       - word or emoji alias
      /progress [<value>|+] - set or step progress
      /priority <value>
      /assign <user>        - by name/username/email or "me"
      /unassign
      /due <date|clear>     - today/tomorrow/<weekday>/next week/YYYY-MM-DD
      /title <text>
      /desc <text>

    Creation & overview:
      /task <title>         - create a task in the current stream
      /notes <title>        - create a draft Note topic in the current stream
      /tasks                - list the stream's tasks grouped by status
      /my                   - list my open tasks in the stream
      /project <name>       - create a project (stream)
      /projects             - list projects with task counts
      /move <project>       - move this topic to another project's lobby

    Sprints (F6):
      /sprint               - add the current task to the active sprint
      /sprint remove        - take the current task out of the sprint
      /sprint start <name>  - start a new 2-week sprint in this stream

    Scheduling (2026-11):
      /schedule <when> | <message> - queue a send ("tomorrow 09:00 | hi",
                                     "in 2h …", "14:30 …"); --daily /
                                     --weekly / --weekdays / --monthly repeat
      /schedule list               - pending schedules in this topic
      /schedule cancel <id>        - cancel one (id prefix ok)

    Bot:
      /sprinty (or /bot)    - Sprinty, the system pup, says hi
    """
    text = text.strip()
    if not text.startswith("/"):
        return None

    # Normalize unicode dashes — LLMs (and some keyboards) emit –/— for --.
    text = text.replace("—", "--").replace("–", "--")

    command_match = re.match(r"^/(\w+)", text)
    if not command_match:
        return None

    command_type = command_match.group(1).lower()
    rest = text[command_match.end() :].strip()

    # Task creation (rich parser: emoji prefixes, --flags, minimal syntax)
    if command_type == "task":
        body = re.sub(r"^create\b\s*", "", rest)
        looks_structured = bool(re.match(r"^[A-Za-z]+\d*[-_]\w+", body)) or "--" in body
        if body and not looks_structured:
            # Chat-friendly: the whole text is the task title
            return SlashCommand(
                command_type="task_create",
                args={
                    "task_id": None,
                    "task_type": None,
                    "title": body,
                    "priority": "normal",
                    "status": "not_started",
                    "progress": "empty",
                    "tags": [],
                    "assignee": None,
                    "due_date": None,
                },
                raw_text=text,
            )
        result = parse_task_command("/task " + body if body else text)
        if result:
            return SlashCommand(
                command_type="task_create",
                args={
                    "task_id": result.task_id,
                    "task_type": result.task_type,
                    "title": result.title,
                    "priority": result.priority,
                    "status": result.status,
                    "progress": result.progress,
                    "tags": result.tags,
                    "assignee": result.assignee,
                    "due_date": result.due_date,
                },
                raw_text=text,
            )
        return None

    # One-shot state commands
    if command_type in ("done", "working", "checkin", "block", "cancel", "reopen"):
        return SlashCommand(
            command_type="task_state",
            args={"state": command_type},
            raw_text=text,
        )

    # /status <value> — task id optional; a leading known status/emoji
    # means "apply to the current topic".
    if command_type in ("status", "s") and (command_type == "status" or text.startswith("/s ")):
        st = parse_status_command(text)
        if st:
            # Legacy form put a task id first; if the "task_id" is actually
            # a status alias, treat the command as context-based.
            maybe = str(st.task_id or "").strip().lower().lstrip("@")
            if st.status is None and (maybe in STATUS_VALUES or maybe in STATUS_ALIASES or maybe in STATUS_EMOJIS):
                return SlashCommand(
                    command_type="status_update",
                    args={
                        "task_id": "",
                        "status": (
                            STATUS_ALIASES.get(maybe)
                            or STATUS_EMOJIS.get(maybe)
                            or (maybe if maybe in STATUS_VALUES else None)
                        ),
                    },
                    raw_text=text,
                )
            return SlashCommand(
                command_type="status_update",
                args={"task_id": st.task_id, "status": st.status},
                raw_text=text,
            )
        return None

    # /progress [value | +] — empty means step forward
    if command_type in ("progress", "prog") and (text.startswith(("/progress", "/prog", "/p "))):
        if text.startswith("/p "):
            # "/p" is ambiguous: try priority first when it looks like one
            pr = parse_priority_command(text)
            if pr:
                return SlashCommand(
                    command_type="priority_update",
                    args={"task_id": pr[0], "priority": pr[1]},
                    raw_text=text,
                )
        prg = parse_progress_command(text)
        if prg:
            value: str | None = prg.status
            token = str(prg.task_id or "").strip()
            if token in ("+", "++") and value is None:
                return SlashCommand(command_type="increment_progress", args={}, raw_text=text)
            if value is None and token:
                # A single token that is a known progress value/alias/emoji
                # is the value for the current topic, not a task id.
                lowered = token.lower()
                if lowered in PROGRESS_VALUES or lowered in PROGRESS_ALIASES or token in PROGRESS_EMOJIS:
                    value = (
                        PROGRESS_ALIASES.get(lowered)
                        or PROGRESS_EMOJIS.get(token)
                        or (lowered if lowered in PROGRESS_VALUES else None)
                    )
                    return SlashCommand(
                        command_type="progress_update",
                        args={"task_id": "", "progress": value},
                        raw_text=text,
                    )
            return SlashCommand(
                command_type="progress_update",
                args={"task_id": prg.task_id, "progress": value},
                raw_text=text,
            )
        return None

    # /priority <value>
    if command_type == "priority":
        prio = parse_priority_command(text)
        if prio:
            return SlashCommand(
                command_type="priority_update",
                args={"task_id": prio[0], "priority": prio[1]},
                raw_text=text,
            )
        return None

    # /assign <user> | /unassign
    if command_type == "assign":
        if not rest:
            return SlashCommand(command_type="assign", args={"assignee": "me"}, raw_text=text)
        return SlashCommand(command_type="assign", args={"assignee": rest.lstrip("@")}, raw_text=text)

    if command_type == "unassign":
        return SlashCommand(command_type="unassign", args={}, raw_text=text)

    # /due <date|clear>
    if command_type == "due":
        if not rest:
            return None
        return SlashCommand(command_type="due_date", args={"due_date": rest}, raw_text=text)

    # /title <text>
    if command_type in ("title", "rename"):
        if not rest:
            return None
        return SlashCommand(command_type="title_update", args={"title": rest}, raw_text=text)

    # /desc <text>
    if command_type in ("desc", "description"):
        if not rest:
            return None
        return SlashCommand(command_type="desc_update", args={"description": rest}, raw_text=text)

    # /sprint — chat-first sprint membership (F6)
    #   /sprint            → add the current task to the stream's active sprint
    #   /sprint remove     → take the current task back out
    #   /sprint start <name> → start a new 2-week sprint in this stream
    #   /sprint status     → the sprint's live rollup in chat (2026-11)
    #   /sprint checkin-all → check ME in on every unchecked task I hold (2026-11)
    #   /sprint carry      → move the current task to the next planned sprint (2026-11)
    if command_type == "sprint":
        if rest in ("remove", "leave", "out"):
            return SlashCommand(command_type="sprint_leave", args={}, raw_text=text)
        if rest in ("checkin-all", "checkin_all", "check-in-all", "checkin all", "check-in all"):
            return SlashCommand(command_type="sprint_checkin_all", args={}, raw_text=text)
        if rest in ("status", "stats", "health"):
            return SlashCommand(command_type="sprint_status", args={}, raw_text=text)
        if rest.startswith("carry"):
            return SlashCommand(
                command_type="sprint_carry",
                args={"task_id": rest[len("carry") :].strip()},
                raw_text=text,
            )
        if rest.startswith("start"):
            return SlashCommand(
                command_type="sprint_start",
                args={"name": rest[len("start") :].strip()},
                raw_text=text,
            )
        return SlashCommand(command_type="sprint_join", args={}, raw_text=text)

    # /move — move the current topic to another project (stream lobby)
    if command_type == "move":
        return SlashCommand(
            command_type="topic_move",
            args={"target": rest.strip()},
            raw_text=text,
        )

    # /tags — manage the current task's tags
    #   /tags 🎁 🐞 🔧           → replace all tags
    #   /tags --add "feature bug" → append (quoted = one tag each)
    #   /tags --clear             → remove all
    if command_type in ("tags", "tag"):
        stripped = rest.strip()
        if stripped[:2] == "--" or stripped.lower() in ("clear", "none"):
            if stripped.lower().lstrip("-") in ("clear", "none", "remove"):
                return SlashCommand(command_type="tags_update", args={"mode": "clear", "tags": []}, raw_text=text)
            body = stripped[2:].strip()
            if body.startswith("add"):
                body = body[3:].strip()
                mode = "add"
            else:
                mode = "set"
            raw_tokens = re.findall(r'"([^"]+)"|(\S+)', body)
            names = [(g1 or g2).strip().lstrip("#") for g1, g2 in raw_tokens]
            names = [n for n in names if n]
            if not names:
                return None  # bare --set with no tags → usage hint, never a wipe
            return SlashCommand(command_type="tags_update", args={"mode": mode, "tags": names}, raw_text=text)
        raw_tokens = re.findall(r'"([^"]+)"|(\S+)', stripped)
        names = [(g1 or g2).strip().lstrip("#") for g1, g2 in raw_tokens]
        names = [n for n in names if n]
        if not names:
            return None
        return SlashCommand(command_type="tags_update", args={"mode": "set", "tags": names}, raw_text=text)

    # /poll — reactions-powered poll topic
    #   /poll "Question" "Option A" "Option B"  (quoted form)
    #   /poll Question | Option A | Option B    (pipe form)
    if command_type == "poll":
        from app.lib.utils.polls import parse_poll_args

        question, options = parse_poll_args(rest)
        return SlashCommand(
            command_type="poll_create",
            args={"question": question or "", "options": options},
            raw_text=text,
        )

    # /schedule — queue a chat message for later (2026-11)
    #   /schedule <when> | <message>          pipe form (explicit split)
    #   /schedule "<when>" <message>          quoted-when form
    #   /schedule <when> <message>            bare form — the LONGEST
    #                                         parseable time prefix wins
    #   /schedule <when> --daily <message>    recurrence: --daily --weekly
    #                                         --weekdays --monthly
    #   /schedule list                        pending schedules in this topic
    #   /schedule cancel <id>                 cancel one (id prefix ok)
    if command_type == "schedule":
        body = rest.strip()
        if body.lower() in ("list", "ls", "pending"):
            return SlashCommand(command_type="schedule_list", args={}, raw_text=text)
        cancel_match = re.match(r"^(?:cancel|rm|delete)\s+(\S+)", body, re.IGNORECASE)
        if cancel_match:
            return SlashCommand(
                command_type="schedule_cancel",
                args={"schedule_id": cancel_match.group(1)},
                raw_text=text,
            )

        recurrence = None
        flag_match = re.search(r"--(daily|weekly|weekdays|monthly)\b", body, re.IGNORECASE)
        if flag_match:
            recurrence = flag_match.group(1).lower()
            body = (body[: flag_match.start()] + " " + body[flag_match.end() :]).strip()

        when_text = ""
        content = ""
        if "|" in body:
            when_text, _, content = body.partition("|")
            when_text = when_text.strip()
            content = content.strip()
        else:
            quoted = re.match(r'^"([^"]+)"\s*(.*)$', body)
            if quoted:
                when_text = quoted.group(1).strip()
                content = quoted.group(2).strip()
            else:
                # Bare form: the LONGEST token prefix that parses as a time
                # is the when; the remainder is the message ("tomorrow 09:00
                # standup" → when="tomorrow 09:00", msg="standup").
                from app.domain.scheduling.services import parse_when

                tokens = body.split()
                best = 0
                for count in range(min(len(tokens), 6), 0, -1):
                    candidate = " ".join(tokens[:count])
                    try:
                        parse_when(candidate)
                    except ValueError:
                        continue
                    best = count
                    break
                if not best:
                    return SlashCommand(
                        command_type="schedule_error",
                        args={
                            "reason": "Couldn't find a time. Try `/schedule tomorrow 09:00 | standup notes`.",
                        },
                        raw_text=text,
                    )
                when_text = " ".join(tokens[:best])
                content = " ".join(tokens[best:]).strip()
        return SlashCommand(
            command_type="schedule_create",
            args={"when": when_text, "content": content, "recurrence": recurrence},
            raw_text=text,
        )

    # /notes — create a draft note topic in the current stream (2026-10)
    #   /notes <title>   - a Note (draft topic: no status/priority/sprint;
    #                      any task command later converts it into a task)
    # /note is the same command. The stream is ALWAYS the current stream —
    # the executor resolves it from ctx (topic/stream context).
    if command_type in ("notes", "note"):
        return SlashCommand(command_type="notes_create", args={"title": rest.strip()}, raw_text=text)

    # Overview commands
    if command_type == "tasks":
        return SlashCommand(command_type="list_tasks", args={}, raw_text=text)

    # /help — post the full command reference into the channel
    if command_type == "help":
        return SlashCommand(command_type="help", args={}, raw_text=text)

    if command_type == "my":
        return SlashCommand(command_type="list_my", args={}, raw_text=text)

    if command_type == "projects":
        return SlashCommand(command_type="list_projects", args={}, raw_text=text)

    if command_type == "project":
        if not rest:
            return None
        return SlashCommand(command_type="project_create", args={"name": rest}, raw_text=text)

    # Bot: /sprinty and /bot — say hi to the system pup
    if command_type in ("sprinty", "bot"):
        return SlashCommand(command_type="bot_info", args={"bot": "sprinty"}, raw_text=text)

    return None
