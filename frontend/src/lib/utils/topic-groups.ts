/**
 * Shared parent/child topic nesting math — used by BOTH the sidebar tree
 * (sprint subtrees, flat list) and the task board sections so the two
 * surfaces always agree on what nests where (2026-12-07 topic-grouping
 * rollout: grouping is universal, not classroom-only).
 *
 * A "group" is any topic referenced as someone's parent_topic_id — no tag
 * required. Children nest under their parent ONLY when the parent is in
 * the same list (a child assigned to a sprint whose parent is elsewhere
 * still shows in the sprint — it belongs there).
 */

export interface TopicLike {
	id: string;
	parent_topic_id?: string | null;
}

export interface TopicNesting<T extends TopicLike> {
	/** parent id → children present in this list (parent included in list). */
	childrenByParent: Map<string, T[]>;
	/** Topics that render at top level: no parent, or parent not in list. */
	flat: T[];
	/** True when the topic has children in this list (renders expandable). */
	hasChildren(id: string): boolean;
	childrenOf(id: string): T[];
}

export function nestTopics<T extends TopicLike>(topics: T[] | undefined): TopicNesting<T> {
	const list = topics ?? [];
	const ids = new Set(list.map((t) => t.id));
	const byId = new Map(list.map((t) => [t.id, t] as const));
	// ONE nesting level (2026-12-08): a topic nests under the ROOT of its
	// parent chain, never under a mid-chain node. The old direct-parent math
	// made A←B←C swallow B AND C (both had a parent in the list, only A's
	// direct children rendered) — data created before the drop-side root
	// resolution, or by any other writer, could hide rows forever.
	const rootOf = (id: string): string => {
		const seen = new Set<string>();
		let cur = id;
		while (!seen.has(cur)) {
			seen.add(cur);
			const pid = byId.get(cur)?.parent_topic_id;
			if (!pid || !ids.has(pid) || seen.has(pid)) break;
			cur = pid;
		}
		return cur;
	};
	const childrenByParent = new Map<string, T[]>();
	for (const t of list) {
		if (!t.parent_topic_id || !ids.has(t.parent_topic_id)) continue;
		const root = rootOf(t.parent_topic_id);
		if (root === t.id) continue; // cycle guard — never self-nest
		if (!childrenByParent.has(root)) childrenByParent.set(root, []);
		childrenByParent.get(root)!.push(t);
	}
	const flat = list.filter((t) => {
		if (!t.parent_topic_id || !ids.has(t.parent_topic_id)) return true;
		return rootOf(t.parent_topic_id) === t.id; // only cycles land here
	});
	return {
		childrenByParent,
		flat,
		hasChildren: (id) => childrenByParent.has(id),
		childrenOf: (id) => childrenByParent.get(id) ?? [],
	};
}

/** Ids of topics that act as groups: referenced as a parent by anyone in
 *  the list. Tagged lessons are NOT required — but callers union them in
 *  so an empty lesson still owns a section before its first assignment. */
export function groupParentIds<T extends TopicLike>(topics: T[] | undefined, extra: string[] = []): string[] {
	const set = new Set(extra);
	for (const t of topics ?? []) {
		if (t.parent_topic_id) set.add(t.parent_topic_id);
	}
	return [...set];
}
