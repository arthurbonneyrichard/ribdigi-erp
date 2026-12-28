import { execFileSync } from 'node:child_process';
import { machineCodeFrom } from './licence';

/** The Windows install id (MachineGuid). Read-only; nothing is written or sent anywhere. */
export function readMachineCode(): string {
  let raw = '';
  try {
    const out = execFileSync('reg', ['query', 'HKLM\\SOFTWARE\\Microsoft\\Cryptography', '/v', 'MachineGuid'], { encoding: 'utf8', windowsHide: true });
    raw = /MachineGuid\s+REG_SZ\s+(\S+)/.exec(out)?.[1] ?? '';
  } catch {
    raw = '';
  }
  if (!raw) throw new Error('Could not read this computer\'s id.');
  return machineCodeFrom(raw);
}
