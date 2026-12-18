export interface User {
	id: string;
	email: string;
	name: string;
	username?: string | null;
	avatar_url?: string | null;
	is_bot?: boolean;
	isSuperuser?: boolean;
	is_superuser?: boolean;
	isActive?: boolean;
	is_active?: boolean;
	isVerified?: boolean;
	is_verified?: boolean;
	joined_at?: string;
	/** Custom profile fields (user profile cards) — wire casing is
	 * `profileFields` (camelized struct) on /users/public + /api/me. */
	profileFields?: ProfileField[] | null;
	profile_fields?: ProfileField[] | null;
}

/** One custom profile-field row the user curates about themselves. */
export interface ProfileField {
	label: string;
	value: string;
}

export interface Stream {
	id: string;
	name: string;
	description: string;
	/** Persisted emoji identity (sidebar/lobby). Null/undefined ⇒ the
	 *  hue-tinted hash/lock glyph fallback. */
	icon?: string | null;
	slug: string;
	subscription_count: number;
	topic_count?: number; // Added: count of topics in this stream
	/** Newest message timestamp in the stream (activity sort). */
	last_activity_at?: string | null;
	/** Stream creator — powers the OWNER role badge in the UI. */
	owner_id?: string | null;
	/** Sprints with status='active'. */
	active_sprint_count?: number;
	created_at: string;
	updated_at: string;
	/** Uploaded stream logo (owner-managed, /api/media/{key}). */
	logo_url?: string | null;
	/** Custom status workflow (null/undefined ⇒ global vocabulary). */
	statuses?: StreamStatusDef[] | null;
	/** Caller's unread messages across the stream (server rollup). */
	unread_count?: number;
	/** Tasks not yet done/cancelled — custom status semantics respected. */
	incomplete_task_count?: number;
	/** The caller pinned this stream to their sidebar. */
	is_pinned?: boolean;
	/** The caller muted (hid) this stream from their sidebar — personal,
	 *  never global. Muted streams stay searchable + directly URL-openable
	 *  and can be un-muted straight from the sidebar search result. */
	is_muted?: boolean;
	/** Private streams show a lock instead of the hash glyph in the sidebar/rail. */
	is_private?: boolean;
	/** Archived streams (is_active=false) are hidden from listings. */
	is_active?: boolean;
	/** Teams with access — a stream with assigned teams is team-restricted
	 *  (members/owner/subscribers only) and gets the lock treatment too. */
	teams?: { id: string; name: string; slug: string }[] | null;
	// ── Stream options (2026-11 "Stream Options" feature) ──────────────
	// Wire shape: StreamResponse is a PLAIN msgspec.Struct (no camelization
	// — the whole Stream payload is snake_case on the wire, like
	// is_private/subscription_count). Create and update take the same
	// snake_case keys, so one spelling serves both directions.
	/** "project" (default) or "simple" — simple streams are chat-only:
	 *  no task board, no sprints, every new topic is a simple topic. */
	mode?: "project" | "simple" | string;
	/** Lobby surface enabled (default true). Soft-hide: turning it off
	 *  hides the Lobby UI everywhere — data is never deleted. */
	lobby_enabled?: boolean;
	/** Read-only lobby (default false): the topic/status activity feed
	 *  keeps flowing, but human chat is disabled — the composer renders
	 *  disabled and direct posts 403. Bots (announcements/transcripts),
	 *  the owner, superusers and team ADMINs of assigned teams still post. */
	lobby_read_only?: boolean;
	/** Per-stream opt-in for "simple" (non-task chat) topics in a project
	 *  stream (default false; implied ON in simple-mode streams). */
	allow_simple_topics?: boolean;
	/** Per-stream sprint kill switch (2026-11-16): true hides the sprint
	 *  bar, refuses planning, and stops the auto-rollover. Data is never
	 *  deleted — flipping it back re-enables everything. */
	sprints_disabled?: boolean;
	/** Who may START a call (2026-12 Education Edition Phase 2): 'any' =
	 *  everyone (default); 'hosts' = owner + superusers only — everyone
	 *  else gets a waiting pill until a host's join flips the room live.
	 *  DMs are exempt at the call-service layer. */
	call_start_policy?: "any" | "hosts" | string;
	/** Moderation (2026-12): the CALLER may moderate this stream (owner,
	 *  superuser, or a team ADMIN/OWNER of an assigned team). Server is the
	 *  authority — drives the "Moderate" menus on messages and members. */
	can_moderate?: boolean;
}

/** One item on a stream's reading-room shelf (files + links). */
export interface StreamLibraryItem {
	id: string;
	stream_id: string;
	kind: "file" | "link";
	title: string;
	description?: string | null;
	/** External URL (kind="link"). */
	url?: string | null;
	/** Attachment metadata (kind="file") — raw_url is auth-scoped. */
	attachment?: Attachment | null;
	review_status: "pending" | "approved" | "changes_requested" | string;
	reviewed_by?: string | null;
	reviewed_by_name?: string | null;
	reviewed_at?: string | null;
	uploader_id: string;
	uploader_name?: string | null;
	position: number;
	created_at?: string | null;
}

/** One entry of a stream's custom status workflow. */
export interface StreamStatusDef {
	value: string;
	label: string;
	color?: string | null;
	emoji?: string | null;
	/** Global semantic this value maps onto ("done", "started", …). */
	semantic?: string | null;
}

export interface Topic {
	id: string;
	subject: string;
	stream_id: string;
	stream?: Stream;
	status:
		| "not_started"
		| "in_progress"
		| "review"
		| "completed"
		| "blocked"
		| "cancelled"
		| "deployed"
		| string;
	priority: "urgent" | "high" | "normal" | "low" | "trivial" | string;
	progress:
		| "empty"
		| "started"
		| "in_progress"
		| "progressing"
		| "mostly_done"
		| "ready"
		| "complete"
		| string;
	assignee_id?: string | null;
	assignee?: User | string | null;
	reporter_id: string;
	reporter?: User | string | null;
	due_date?: string | null;
	tags?: string[] | null;
	description?: string | null;
	acceptance_criteria?: { text: string; checked: boolean }[] | null;
	first_message_id?: string | null;
	task_id?: string | null;
	task_type?: string | null;
	parent_topic_id?: string | null;
	// F5/F6: docs are topics; sprint membership. 'transcript' = meeting
	// transcript doc (voice→task pipeline artifact). 'note' = draft note
	// (sidebar NOTES group). 'simple' = non-task chat topic (Stream
	// Options 2026-11) — chat only, no task fields, never a task.
	topic_type?:
		| "task"
		| "doc"
		| "transcript"
		| "simple"
		| string;
	// Voice transcription opt-in for this meeting place (call dock CC toggle)
	transcription_enabled?: boolean;
	// Per-caller lobby composer capability (2026-10-26): set ONLY by the
	// lobby-topic GET for its caller. `undefined/null` = never lock a
	// composer (the authoritative 403 still guards the API).
	lobby_can_post?: boolean | null;
	sprint_id?: string | null;
	// F0/F1: room-list (chat-style) fields from GET /api/topics
	last_activity_at?: string | null;
	last_message_id?: string | null;
	last_message_at?: string | null;
	last_message_preview?: string | null;
	last_message_sender_id?: string | null;
	last_message_sender_name?: string | null;
	unread_count?: number;
	has_mention?: boolean;
	created_at: string;
	updated_at: string;
}

/** F4: attachment shape returned by /api/messages/{id}/attachments and message payloads. */
export interface Attachment {
	id: string;
	message_id?: string | null;
	stream_id?: string | null;
	/** Task-level attachment (the topic's own detail-panel file list). */
	topic_id?: string | null;
	/** Team-description attachment (readable by the team's members). */
	team_id?: string | null;
	uploader_id: string;
	filename: string;
	mime_type: string;
	size_bytes: number;
	width?: number | null;
	height?: number | null;
	preview_kind: "image" | "pdf" | "video" | "audio" | "text" | "other" | string;
	/** Animated-media metadata (2026-10): server-probed at upload. Null on
	 *  legacy rows — the frontend falls back to a mime heuristic. */
	animated?: boolean | null;
	/** Total loop length in ms for animated images (gif/webp). */
	duration_ms?: number | null;
	raw_url: string;
}

export type MessageSenderType = "user" | "bot" | "system" | string;

/** One raw reaction (per user) on a message. */
export interface MessageReaction {
	emoji: string;
	user_id: string;
	user_name?: string | null;
}

/** Aggregated per-emoji reaction counts (REST + realtime events). */
export interface ReactionAggregate {
	emoji: string;
	count: number;
	users: string[];
	user_ids: string[];
}

export interface Message {
	id: string;
	content: string;
	sender_id: string;
	sender_type?: MessageSenderType;
	sender?: User;
	topic_id: string;
	is_first_message: boolean;
	is_edited: boolean;
	is_deleted?: boolean;
	created_at: string;
	updated_at?: string;
	attachments?: Attachment[];
	/** Raw per-user reactions (same shape across REST + realtime events). */
	reactions?: MessageReaction[];
	/** Structured meta — call_started rows carry {kind:"call_started", room, …};
	 * share announcements carry {kind:"share_event", share:"board|screen|…"}. */
	meta?: { kind?: string; room?: string; mode?: string; actor_id?: string; share?: string } | null;
}

export interface Notification {
	id: string;
	type: string;
	title: string;
	body?: string | null;
	resource_type?: string | null;
	resource_id?: string | null;
	topic_id?: string | null;
	stream_id?: string | null;
	is_read: boolean;
	created_at: string;
	actor?: {
		id: string;
		name?: string | null;
		email?: string | null;
		is_bot?: boolean;
		avatar_url?: string | null;
	} | null;
}

export interface NotificationList {
	items: Notification[];
	unread_count: number;
	total: number;
	limit?: number;
	offset?: number;
}

export type TeamRole = "ADMIN" | "MEMBER";

export interface TeamMember {
	id: string;
	user_id: string;
	email: string;
	name: string | null;
	role: TeamRole;
	is_owner: boolean;
}

export interface Team {
	id: string;
	name: string;
	slug: string;
	description: string | null;
	is_active: boolean;
	/**
	 * Team DM switch — the wire key is camelCase (`allowDms`), normalized to
	 * this snake_case field by the team views that map API rows. False turns
	 * direct messaging off for this team's members (opening + posting;
	 * reading an existing thread stays open).
	 */
	allow_dms?: boolean;
	logo_url?: string | null;
	created_at: string;
	updated_at: string;
	members: TeamMember[];
	member_count: number;
	owner_email: string | null;
}

export interface TeamCreate {
	name: string;
	description: string | null;
}

export interface TeamUpdate {
	name?: string;
	description?: string | null;
	is_active?: boolean;
}

export interface TeamMemberModify {
	user_name: string;
}

export interface TeamMemberUpdate {
	role: TeamRole;
}

export interface TopicParticipant {
	id: string;
	name: string;
	email?: string | null;
	avatar_url?: string | null;
	last_active_at?: string | null;
	message_count?: number;
}

export interface TopicParticipantsInfo {
	participants: TopicParticipant[];
	message_count: number;
}

export interface TopicParticipantsResponse {
	topics: Record<string, TopicParticipantsInfo>;
}

/** The caller's stake in a sprint (2026-11) — rides the currentSprint
 *  payload so the strip's check-in-all affordance needs no extra request. */
export interface SprintMyStatus {
	/** My non-doc topics in the sprint. */
	total: number;
	/** Mine that are NOT completed and NOT checked-in — the check-in-all
	 *  target set (topic_id + subject for confirmations). */
	unchecked: { topic_id: string; subject: string }[];
	/** Mine already checked-in (not counted in unchecked). */
	checked_in: number;
}

/** F6: live rollup for a sprint (GET /api/streams/{id}/sprints/current + /api/sprints/{id}). */
export interface SprintStats {
	sprint_id: string;
	name: string;
	/** Sprint planning (2026-10): one-line objective. */
	goal?: string | null;
	status: "planned" | "active" | "closed" | string;
	starts_at: string;
	ends_at: string;
	total: number;
	by_status: Record<string, number>;
	completed: number;
	percent: number;
	unassigned: number;
	velocity: number;
	doc_topic_id?: string;
	/** Sprint automation (2026-11) — stream-level switches that ride every
	 *  stats payload so the sprint bar's toggles need no extra request. */
	auto_add_tasks?: boolean;
	auto_done_checked_in?: boolean;
	/** Per-person WIP limit (2026-11) — null/0 = off. Warns on the board
	 *  when someone holds more in-progress sprint tasks than this. */
	wip_limit?: number | null;
	/** Per-stream kill switch (2026-11-16): true = no sprints on this
	 *  stream (planning refused, auto-rollover stopped, UI hidden). */
	sprints_disabled?: boolean;
	/** Live per-assignee WIP counts (working-semantic topics) in the sprint. */
	assignee_wip?: Record<string, number>;
	/** The caller's stake (currentSprint only): unchecked = the check-in-all
	 *  target set, checked_in = already acknowledged. */
	my_tasks?: SprintMyStatus;
}

/** F6: sidebar archive entry (GET /api/streams/{id}/sprints). */
export interface SprintSummary {
	sprint_id: string;
	name: string;
	/** Sprint planning (2026-10): one-line objective, shown on the board's
	 *  sprint header + the planner strip. */
	goal?: string | null;
	status: "planned" | "active" | "closed" | string;
	starts_at: string;
	ends_at: string;
	doc_topic_id: string;
}

/** F7 Stream Lobby — one merged activity-feed item (GET /api/streams/{id}/activity). */
export interface StreamActivityActor {
	id: string;
	email?: string | null;
	name?: string | null;
	username?: string | null;
	avatar_url?: string | null;
	is_bot?: boolean;
}

export type StreamActivityType =
	| "message.created"
	| "topic.status_changed"
	| "topic.sprint_changed"
	| "topic.updated";

export interface StreamActivityItem {
	id: string;
	type: StreamActivityType;
	topic_id: string;
	topic_subject: string;
	topic_status?: string | null;
	/** F7 v3: 'task' | 'doc' | 'lobby' — lobby rows render as stream chat. */
	topic_type?: string;
	actor?: StreamActivityActor | null;
	content?: string | null;
	is_first_message?: boolean;
	/** Structured meta (message rows) — call_started announcements carry {kind:"call_started", room}. */
	meta?: { kind?: string; room?: string; mode?: string; actor_id?: string } | null;
	/** F4: attachments claimed by the message (optimistic send + backend). */
	attachments?: import("./index").Attachment[];
	/** Flat per-user reactions for message rows (lobby ReactionBar). */
	reactions?: { emoji: string; user_id: string; user_name?: string }[];
	field_changed?: string | null;
	old_value?: string | null;
	new_value?: string | null;
	created_at: string;
}

// ── Feature flags ────────────────────────────────────────────────────────

/** Effective feature flags + edition metadata (GET /api/features). */
export interface FeatureFlags {
	/** Workspace edition template — 'vanilla' | 'default' | 'enterprise' | 'classroom'. */
	template?: string;
	/** Org-wide sprint gate: when true, sprints are off for EVERY stream. */
	sprintsDisabled?: boolean;
	/** Classroom Edition module (own policy — gated per org + per stream). */
	classroom?: boolean;
}
