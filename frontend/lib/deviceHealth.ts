/** What this device can honestly say about itself. Anything a browser cannot check is "unknown". */

export type HealthState = 'operational' | 'degraded' | 'unavailable' | 'unknown';
export type HealthItem = { key: string; label: string; status: HealthState; detail: string };

export type DeviceFacts = {
  browserOnline: boolean;
  server: 'online' | 'offline' | 'api_down';
  /** Sales kept on this device and not yet on the server; null when they could not be read. */
  waiting: number | null;
  needsAttention: number;
  storage: boolean;
};

export function describeDevice(f: DeviceFacts): HealthItem[] {
  const network: HealthItem = f.browserOnline
    ? { key: 'network', label: "This device's network", status: 'operational', detail: 'The browser reports a network connection.' }
    : { key: 'network', label: "This device's network", status: 'unavailable', detail: 'No network. Check Wi-Fi, cable or mobile data.' };
  const server: HealthItem = {
    key: 'server',
    label: 'Reaching the ERP from this device',
    status: f.server === 'online' ? 'operational' : 'unavailable',
    detail:
      f.server === 'online'
        ? 'The ERP server answered.'
        : f.server === 'offline'
          ? 'The server cannot be reached because this device is offline.'
          : 'The device has a network, but the ERP server did not answer.',
  };
  const queue: HealthItem =
    f.waiting === null
      ? { key: 'queue', label: 'Sales waiting on this device', status: 'unknown', detail: 'The offline list could not be read.' }
      : f.needsAttention
        ? { key: 'queue', label: 'Sales waiting on this device', status: 'degraded', detail: `${f.needsAttention} sale(s) need attention on the till.` }
        : f.waiting
          ? { key: 'queue', label: 'Sales waiting on this device', status: 'degraded', detail: `${f.waiting} sale(s) saved here and not yet on the server.` }
          : { key: 'queue', label: 'Sales waiting on this device', status: 'operational', detail: 'Nothing is waiting to sync.' };
  const storage: HealthItem = f.storage
    ? { key: 'storage', label: 'Offline storage on this device', status: 'operational', detail: 'This browser can keep offline work.' }
    : { key: 'storage', label: 'Offline storage on this device', status: 'unavailable', detail: 'This browser cannot save offline work. Leave private mode or free some space.' };
  const printer: HealthItem = {
    key: 'device-printer',
    label: 'Printer attached to this device',
    status: 'unknown',
    detail: 'A browser cannot see whether a printer is switched on. Print a test receipt to be sure.',
  };
  return [network, server, queue, storage, printer];
}
