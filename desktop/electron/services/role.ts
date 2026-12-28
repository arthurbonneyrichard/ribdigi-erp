/**
 * One installer, three roles. A "shop" build asks once what this computer is:
 *   - the main computer: runs the company's data (the Lifetime edition), or
 *   - another computer in the shop: the Client, which connects to the main one, or
 *   - the online Ribdigi server (the cloud edition): the company's data lives on the hosted service, not on this computer.
 * The answer is kept in a small file. A computer that already has a Lifetime licence is the main computer without being asked,
 * so existing customers upgrade without a question and their data folder is untouched.
 */
import fs from 'node:fs';
import path from 'node:path';

export type BuildEdition = 'cloud' | 'local' | 'client' | 'shop';
export type Edition = 'cloud' | 'local' | 'client';
export type Role = 'server' | 'client' | 'cloud';

export type RoleInput = {
  build: BuildEdition;
  /** The folder given with --user-data-dir (tests, support), or null. */
  userDataOverride: string | null;
  appData: string;
  fileExists?: (file: string) => boolean;
  readFile?: (file: string) => string;
};

export function roleFilePath(o: Pick<RoleInput, 'userDataOverride' | 'appData'>): string {
  return o.userDataOverride ? path.join(o.userDataOverride, 'role.json') : path.join(o.appData, 'Ribdigi ERP', 'role.json');
}

export function resolveEdition(o: RoleInput): { edition: Edition; needsChoice: boolean; existingData: boolean } {
  if (o.build !== 'shop') return { edition: o.build, needsChoice: false, existingData: false };
  const exists = o.fileExists ?? fs.existsSync;
  const read = o.readFile ?? ((f: string) => fs.readFileSync(f, 'utf8'));
  try {
    const role = JSON.parse(read(roleFilePath(o))).role;
    if (role === 'server') return { edition: 'local', needsChoice: false, existingData: false };
    if (role === 'client') return { edition: 'client', needsChoice: false, existingData: false };
    if (role === 'cloud') return { edition: 'cloud', needsChoice: false, existingData: false };
  } catch {
    /* no answer yet */
  }
  const lifetimeDir = o.userDataOverride ?? path.join(o.appData, 'Ribdigi ERP Lifetime');
  // A new install always asks. If this computer already holds Lifetime data the question says so (choosing main keeps it).
  return { edition: 'local', needsChoice: true, existingData: exists(path.join(lifetimeDir, 'licence.json')) };
}

export function writeRole(o: Pick<RoleInput, 'userDataOverride' | 'appData'>, role: Role): void {
  const file = roleFilePath(o);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify({ role }), 'utf8');
  fs.renameSync(tmp, file);
}
