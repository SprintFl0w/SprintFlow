import { Capacitor, registerPlugin } from "@capacitor/core";

type MediaKind = "camera" | "microphone";
interface MediaPermissionsPlugin {
	requestAccess(options: { kind: MediaKind }): Promise<{ granted: boolean }>;
}

// Local implementations live in the Android and iOS shell projects.
const MediaPermissions = registerPlugin<MediaPermissionsPlugin>("MediaPermissions");

/** Ask at the point of use. Never persist permission state: Settings can change it. */
export async function requireMediaPermission(kind: MediaKind): Promise<void> {
	if (!Capacitor.isNativePlatform()) return;
	const { granted } = await MediaPermissions.requestAccess({ kind });
	if (!granted) {
		throw new Error(`Allow ${kind} access for SprintFlow in your device Settings, then try again.`);
	}
}
