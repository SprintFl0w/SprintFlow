// Vite ?raw asset imports (no vite/client types in this project's tsconfig).
declare module "*.svg?raw" {
	const content: string;
	export default content;
}
