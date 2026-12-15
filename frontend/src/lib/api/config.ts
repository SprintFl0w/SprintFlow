// API Base URL configuration
// Uses environment variables for backend URL
// In development: http://localhost:8000/api
// In production (integrated): /api

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "/api";
// Unset or false keeps web behavior; only the literal "true" opts in.
export const IS_MOBILE = import.meta.env.VITE_IS_MOBILE === "true";
export const API_BASE = IS_MOBILE ? API_BASE_URL.replace(/\/+$/, "") : "/api";

export function getApiUrl(path: string): string {
	if (!IS_MOBILE) {
		// Preserve the web application's original URL handling.
		if (API_BASE_URL.startsWith("http")) {
			const baseUrl = API_BASE_URL.endsWith("/")
				? API_BASE_URL.slice(0, -1)
				: API_BASE_URL;
			return `${baseUrl}${path.startsWith("/") ? path : "/" + path}`;
		}
		return `${API_BASE_URL}${path.startsWith("/") ? path : "/" + path}`;
	}

	// Keep already-qualified URLs intact. API responses and stored attachment
	// references may contain either relative or absolute URLs.
	if (/^(?:[a-z][a-z\d+.-]*:)?\/\//i.test(path)) return path;

	// Some older call sites pass a complete /api/... path while the configured
	// base already ends in /api. Remove that prefix before joining to avoid
	// producing /api/api/....
	const apiPath = path.replace(/^\/?api(?=\/|[?#]|$)/, "");
	const normalizedPath = apiPath.startsWith("/") ? apiPath : `/${apiPath}`;
	return `${API_BASE}${normalizedPath}`;
}

// WebSocket URL configuration
export const WS_URL = import.meta.env.VITE_WS_URL || "/ws";

export function getWsUrl(path: string): string {
	if (WS_URL.startsWith("ws")) {
		const baseUrl = WS_URL.endsWith("/") ? WS_URL.slice(0, -1) : WS_URL;
		const wsPath = path.startsWith("/") ? path : "/" + path;
		return `${baseUrl}${wsPath}`;
	}
	return `${WS_URL}${path.startsWith("/") ? path : "/" + path}`;
}
