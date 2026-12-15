// Pure barrel — implementation was split into ./api/* domain modules
// (client/token helpers, streams, topics, messages, notifications, dms,
// admin, misc). Every public name of the old single-file module is
// re-exported here unchanged; importers keep importing "$lib/services/api".
export * from "./api/_client";
export * from "./api/_streams";
export * from "./api/_topics";
export * from "./api/_messages";
export * from "./api/_notifications";
export * from "./api/_dms";
export * from "./api/_notes";
export * from "./api/_schedule";
export * from "./api/_admin";
export * from "./api/_classroom";
export * from "./api/_moderation";
export * from "./api/_misc";
