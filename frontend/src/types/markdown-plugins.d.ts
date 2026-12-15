// Type declarations for markdown-it plugins that ship without them.
declare module "markdown-it-task-checkbox" {
	import type { MarkdownItPlugin } from "markdown-it";

	interface TaskCheckboxOptions {
		enabled?: boolean;
		label?: boolean;
		divWrap?: boolean;
		divClass?: string;
		idPrefix?: string;
		inputClass?: string;
		checkedClass?: string;
		ulClass?: string;
		liClass?: string;
	}

	const taskCheckbox: MarkdownItPlugin<TaskCheckboxOptions>;
	export default taskCheckbox;
}

declare module "markdown-it-github-alerts" {
	import type { MarkdownItPlugin } from "markdown-it";

	const githubAlerts: MarkdownItPlugin;
	export default githubAlerts;
}

declare module "markdown-it-table" {
	import type { MarkdownItPlugin } from "markdown-it";

	const markdownItTable: MarkdownItPlugin;
	export default markdownItTable;
}
