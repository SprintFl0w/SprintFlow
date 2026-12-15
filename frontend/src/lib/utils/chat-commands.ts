// Shared slash-command metadata — used by the ChatBox autocomplete/help,
// the StreamLobby composer and the CommandPalette (omnibar) so every
// surface stays in sync.
//
// 2026-10 overhaul: commands carry a `group` (the redesigned "/" menu and
// the /help reference render grouped sections), and client-handled
// commands (`clientHandled`) never POST to /slash-commands/execute — the
// browser runs them (Ask Sprinty composes its own DM + session client-side).

export type CommandGroup =
	| "sprinty"
	| "task-state"
	| "task-fields"
	| "create"
	| "sprints"
	| "scheduling"
	| "chat";

/** Section labels for the "/" menu and the /help reference panel. */
export const commandGroupLabels: Record<CommandGroup, string> = {
	sprinty: "Sprinty",
	"task-state": "Task state — this topic",
	"task-fields": "Task fields",
	create: "Create & overview",
	sprints: "Sprints",
	scheduling: "Scheduling — send later",
	chat: "Chat & meta",
};

/** Section icon (Phosphor glyph) per group. */
export const commandGroupIcons: Record<CommandGroup, string> = {
	sprinty: "ph-paw-print",
	"task-state": "ph-arrows-clockwise",
	"task-fields": "ph-list-checks",
	create: "ph-plus-circle",
	sprints: "ph-flag-checkered",
	scheduling: "ph-clock",
	chat: "ph-chat-circle-text",
};

export interface ChatCommand {
	name: string;
	description: string;
	params: string;
	example: string;
	/** Menu section (default "chat"). */
	group?: CommandGroup;
	/** Executed in the browser — never sent to /slash-commands/execute. */
	clientHandled?: boolean;
	/** Icon override for the menu row (defaults to the group icon). */
	icon?: string;
}

export const chatCommands: ChatCommand[] = [
	// ── Sprinty — ask the assistant from anywhere ────────────────────────
	{
		name: "/ask",
		description: "Ask Sprinty — opens a fresh session in your Sprinty DM",
		params: "<question>",
		example: "/ask What's overdue?",
		group: "sprinty",
		clientHandled: true,
	},
	// Task state (current topic)
	{ name: "/done", description: "Mark completed (progress 100%)", params: "", example: "/done", group: "task-state" },
	{ name: "/working", description: "Start working (in progress)", params: "", example: "/working", group: "task-state" },
	{ name: "/checkin", description: "Checked-in — ready for review", params: "", example: "/checkin", group: "task-state" },
	{ name: "/block", description: "Mark blocked", params: "", example: "/block", group: "task-state" },
	{ name: "/cancel", description: "Cancel the task", params: "", example: "/cancel", group: "task-state" },
	{ name: "/reopen", description: "Reopen (back to in progress)", params: "", example: "/reopen", group: "task-state" },
	{ name: "/status", description: "Set status", params: "<status>", example: "/status checked-in", group: "task-state" },
	{ name: "/progress", description: "Set or step progress", params: "[value|+]", example: "/progress mostly_done", group: "task-state" },
	{ name: "/priority", description: "Set priority", params: "<level>", example: "/priority urgent", group: "task-state" },
	// Task fields
	{ name: "/assign", description: "Assign a user", params: "<user>", example: "/assign @Test User 2", group: "task-fields" },
	{ name: "/unassign", description: "Clear the assignee", params: "", example: "/unassign", group: "task-fields" },
	{ name: "/due", description: "Set due date", params: "<date|clear>", example: "/due tomorrow", group: "task-fields" },
	{ name: "/tags", description: "Set tags · --add/--remove/--clear to adjust", params: "<tags…>", example: "/tags backend urgent", group: "task-fields" },
	{ name: "/title", description: "Rename the task", params: "<text>", example: "/title New name", group: "task-fields" },
	{ name: "/desc", description: "Set the description", params: "<text>", example: "/desc Does the thing", group: "task-fields" },
	// Creation & overview
	{ name: "/task", description: "Create a task in this project", params: "<title>", example: "/task Fix the login bug", group: "create" },
	{ name: "/notes", description: "Create a draft Note topic here", params: "<title>", example: "/notes Onboarding ideas", group: "create" },
	{ name: "/tasks", description: "List this project's tasks", params: "", example: "/tasks", group: "create" },
	{ name: "/my", description: "List my open tasks here", params: "", example: "/my", group: "create" },
	{ name: "/project", description: "Create a project", params: "<name>", example: "/project Launch plan", group: "create" },
	{ name: "/projects", description: "List projects with task counts", params: "", example: "/projects", group: "create" },
	{ name: "/move", description: "Move this topic to another project's lobby", params: "<project>", example: "/move Sprint Playground", group: "create" },
	// Sprints
	{ name: "/sprint", description: "Add this task to the active sprint", params: "", example: "/sprint", group: "sprints" },
	{ name: "/sprint remove", description: "Take this task out of the sprint", params: "", example: "/sprint remove", group: "sprints" },
	{ name: "/sprint start", description: "Start a 2-week sprint here", params: "<name>", example: "/sprint start Sprint 26", group: "sprints" },
	// Scheduling — send later (this topic)
	{ name: "/schedule", description: "Send a message later — add --daily/--weekly/--weekdays/--monthly to repeat", params: "<when> | <message>", example: "/schedule tomorrow 09:00 | standup notes", group: "scheduling", icon: "ph-clock" },
	{ name: "/schedule list", description: "Pending scheduled sends in this topic", params: "", example: "/schedule list", group: "scheduling", icon: "ph-clock" },
	{ name: "/schedule cancel", description: "Cancel a scheduled send (id prefix ok)", params: "<id>", example: "/schedule cancel 01a14c", group: "scheduling", icon: "ph-clock" },
	// Chat & meta
	{ name: "/me", description: "Send an action message", params: "<action>", example: "/me is reviewing", group: "chat" },
	{ name: "/poll", description: "Create a reactions-powered poll", params: '"Question" "A" "B"', example: '/poll "Deploy window?" "Friday" "Monday"', group: "chat" },
	{ name: "/create-topic", description: "Create topic via modal", params: "<subject>", example: "/create-topic Fix login bug", group: "chat" },
	{ name: "/sprinty", description: "Sprinty, the system pup, says hi", params: "", example: "/sprinty", group: "chat" },
	{ name: "/help", description: "Show all available commands", params: "", example: "", group: "chat" },
];

/** Commands that need a task (topic) context to run. */
export const topicScopedCommands = new Set([
	"/done", "/working", "/checkin", "/block", "/cancel", "/reopen",
	"/status", "/progress", "/priority", "/assign", "/unassign",
	"/due", "/title", "/desc", "/sprint", "/move", "/schedule",
]);

/**
 * Match slash commands for autocomplete across ChatBox, the lobby and the
 * omnibar.
 *
 * Matched case-insensitively by prefix against the full typed phrase, so
 * multi-token commands ("/sprint remove") suggest while typing their second
 * word. Suggestions stop once a complete single-token command name is
 * followed by arguments (e.g. "/status ch"). Returns up to `limit` matches
 * in definition order.
 */
export function matchSlashCommands(input: string, limit = 8): ChatCommand[] {
	const trimmed = input.trimStart();
	if (!trimmed.startsWith("/")) return [];
	const normalized = trimmed.toLowerCase().replace(/\s+/g, " ").trimEnd();
	const parts = normalized.split(" ");
	const token = parts[0];

	// Old behavior: a complete single-token command followed by args stops
	// suggestions — unless that command has multi-token variants ("/sprint ").
	const hasMultiTokenVariants = chatCommands.some((c) => c.name.startsWith(token + " "));
	if (parts.length > 1 && !hasMultiTokenVariants && chatCommands.some((c) => c.name === token)) {
		return [];
	}

	const matches = chatCommands.filter((c) => c.name.startsWith(normalized));
	if (matches.length === 0 && hasMultiTokenVariants) {
		return chatCommands
			.filter((c) => c.name.startsWith(token + " ") && c.name.startsWith(normalized))
			.slice(0, limit);
	}
	return matches.slice(0, limit);
}

/** The command named exactly by the first token of `input`, if any. */
export function exactSlashCommand(input: string): ChatCommand | undefined {
	const token = input.trimStart().split(/\s+/)[0].toLowerCase();
	return chatCommands.find((c) => c.name === token);
}

/** Text that completes a command name into an input (name + one space). */
export function completeSlashCommand(cmd: { name: string }): string {
	return `${cmd.name} `;
}

/**
 * `/ask <question>` composer-prefix detection (pure, shared by the chat
 * send pipeline, the lobby composer and the omnibar).
 *
 * Accepts the `/ask` alias AND `/sprinty` WITH arguments — plain `/sprinty`
 * (no args) stays the server's "system pup says hi" command.
 */
export function parseAskCommand(content: string): string | null {
	const trimmed = content.trim();
	const match = /^\/(ask|sprinty)\s+(.+)$/is.exec(trimmed);
	return match ? match[2].trim() : null;
}

/**
 * Collapse a flat (filtered) command list into ordered, non-empty
 * sections for the grouped menu/help renderers. Definition order is
 * preserved both across and within groups.
 */
export function groupCommands(
	commands: ChatCommand[],
): Array<{ key: CommandGroup; label: string; icon: string; items: ChatCommand[] }> {
	const sections: Array<{ key: CommandGroup; label: string; icon: string; items: ChatCommand[] }> = [];
	const index = new Map<CommandGroup, number>();
	for (const cmd of commands) {
		const key = cmd.group ?? "chat";
		let at = index.get(key);
		if (at === undefined) {
			at = sections.length;
			index.set(key, at);
			sections.push({
				key,
				label: commandGroupLabels[key],
				icon: commandGroupIcons[key],
				items: [],
			});
		}
		sections[at].items.push(cmd);
	}
	return sections;
}
