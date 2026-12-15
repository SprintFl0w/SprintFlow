import { Capacitor, registerPlugin } from "@capacitor/core";
import { getApiUrl, getWsUrl, IS_MOBILE } from "$lib/api/config";

interface BackgroundNotificationsPlugin {
  start(options: { wsUrl: string; refreshUrl: string; token: string; userId: string; enabled: boolean; messages: boolean; dms: boolean; calls: boolean }): Promise<void>;
  stop(): Promise<void>;
  status(): Promise<{ connected: boolean }>;
}
const plugin = registerPlugin<BackgroundNotificationsPlugin>("BackgroundNotifications");
let running = false;
let generation = 0;
let pending: Promise<void> = Promise.resolve();
function isAndroid(): boolean { return IS_MOBILE && Capacitor.getPlatform() === "android"; }
export async function androidBackgroundNotificationsRunning(): Promise<boolean> {
  if (!running) return false;
  try { return (await plugin.status()).connected; } catch { return false; }
}
export function startAndroidBackgroundNotifications(path: string, userId: string, token: string, enabled: boolean, messages: boolean, dms: boolean, calls: boolean): Promise<void> {
  if (!isAndroid()) return Promise.resolve();
  const current = ++generation;
  pending = pending.catch(() => {}).then(async () => {
    if (current !== generation) return;
    try {
      if (!enabled) { await plugin.stop(); running = false; return; }
      await plugin.start({ wsUrl: getWsUrl(`/omni/${path}`), refreshUrl: getApiUrl("/access/mobile/refresh"), token, userId, enabled, messages, dms, calls });
      if (current === generation) running = true;
    } catch (error) { running = false; console.error("[BackgroundNotifications] start failed", error); }
  });
  return pending;
}
export function stopAndroidBackgroundNotifications(): Promise<void> {
  if (!isAndroid()) return Promise.resolve();
  ++generation;
  running = false;
  pending = pending.catch(() => {}).then(async () => { await plugin.stop(); running = false; });
  return pending;
}
