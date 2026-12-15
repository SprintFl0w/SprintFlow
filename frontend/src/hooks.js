/** @type {import('@sveltejs/kit').Handle} */
export async function handle({ event, resolve }) {
	// Check for auth token in cookies or localStorage (via query param for now)
	// In production, you'd use cookies or a proper auth library

	const response = await resolve(event);
	return response;
}
