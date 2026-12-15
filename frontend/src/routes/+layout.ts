// SprintFlow is a pure client-side SPA: all data is fetched from the backend
// API after login (token in localStorage), no load functions anywhere.
// Disable SSR so the static adapter can ship the whole app as static files.
export const ssr = false;
export const prerender = false;
