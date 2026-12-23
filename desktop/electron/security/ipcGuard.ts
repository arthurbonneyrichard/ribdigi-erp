/**
 * IPC allow-list. Only channels listed here exist; every handler also checks who is asking.
 * Channels: app info (read-only) and the offline sales journal (save one sale, list this person's sales).
 */

export const IPC_CHANNELS = {
  appInfo: 'ribdigi:app-info',
  journalPut: 'ribdigi:journal-put',
  journalList: 'ribdigi:journal-list',
} as const;

export type IpcChannel = (typeof IPC_CHANNELS)[keyof typeof IPC_CHANNELS];

const ALLOWED = new Set<string>(Object.values(IPC_CHANNELS));

export function isAllowedChannel(channel: unknown): channel is IpcChannel {
  return typeof channel === 'string' && ALLOWED.has(channel);
}

/** True only when the calling frame is the top frame of an allowed origin. */
export function isTrustedSender(
  senderUrl: string | undefined,
  isMainFrame: boolean,
  allowedOrigins: readonly string[],
): boolean {
  if (!senderUrl || !isMainFrame) return false;
  try {
    return allowedOrigins.includes(new URL(senderUrl).origin);
  } catch {
    return false;
  }
}
