/**
 * Lifetime (own-machine) edition: activation, first-run company or restore, backups, and the bundled backend.
 * After activation nothing here talks to a Ribdigi server.
 */
import { messageBox } from './modernDialog';
import { app, clipboard, dialog } from 'electron';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFile, spawn } from 'node:child_process';
import { FORMAT, MIN_PASSWORD, pack, unpack, type BackupFile } from '../backup/archive';
import { checkLicence, REASON_TEXT, type LicenceBody } from '../licence/licence';
import { limitsFor } from '../licence/plans';
import { readMachineCode } from '../licence/machine';
import { activateOnline } from '../licence/online';
import { realSpawn, startBackend, type Backend } from '../services/backend';
import { showPrompt } from './promptWindow';

export const BACKEND_PORT = 47840;
const TITLE = 'Ribdigi ERP';
const DB_NAME = 'ribdigi-local.db';
const KEYS_NAME = 'local-keys.json';
const MAX_BACKUP_BYTES = 1_500_000_000;
export const BACKUP_EXT = 'ribdigi-backup';
export const REMIND_AFTER_DAYS = 7;

export type EditionInfo = { edition: 'cloud' | 'local' | 'client' | 'shop' };

export function readEdition(file: string): EditionInfo {
  try {
    const e = JSON.parse(fs.readFileSync(file, 'utf8')).edition;
    return e === 'local' ? { edition: 'local' } : e === 'client' ? { edition: 'client' } : e === 'shop' ? { edition: 'shop' } : { edition: 'cloud' };
  } catch {
    return { edition: 'cloud' };
  }
}

function backendRoot(): string {
  if (process.env.RIBDIGI_BACKEND_ROOT) return process.env.RIBDIGI_BACKEND_ROOT;
  return app.isPackaged ? path.join(process.resourcesPath, 'backend') : path.join(__dirname, '..', '..', '..', 'resources', 'backend');
}

function activationBase(resourcesDir: string): string {
  try {
    const v = JSON.parse(fs.readFileSync(path.join(resourcesDir, 'release-info.json'), 'utf8')).activationUrl;
    if (typeof v === 'string' && /^https:\/\//.test(v)) return v;
  } catch {
    /* fall through */
  }
  return '';
}

/** Asks for a licence until a valid one is saved. Returns null when the person quits instead. */
async function ensureLicence(userData: string, publicKeyPem: string, apiBase: string): Promise<LicenceBody | null> {
  const saved = path.join(userData, 'licence.json');
  const machine = readMachineCode();
  let problem = '';
  if (fs.existsSync(saved)) {
    const r = checkLicence(fs.readFileSync(saved, 'utf8'), publicKeyPem, machine);
    if (r.ok) return r.licence;
    problem = REASON_TEXT[r.reason];
  }
  const keep = (text: string, licence: LicenceBody) => {
    fs.mkdirSync(userData, { recursive: true });
    fs.writeFileSync(saved, text, 'utf8');
    return licence;
  };
  for (;;) {
    const answer = await showPrompt({
      title: TITLE,
      heading: 'Activate Ribdigi ERP',
      error: problem || undefined,
      note:
        `This computer's code: ${machine}\n\n` +
        (apiBase
          ? 'Type the activation code from Ribdigi House and press Activate. This needs the internet once. After that the app works without it.\n\nNo internet here? Use a licence file instead.'
          : 'Choose the licence file you received from Ribdigi House. No internet is needed.'),
      fields: apiBase ? [{ name: 'code', label: 'Activation code', type: 'text', placeholder: 'RIB-XXXX-XXXX-XXXX' }] : [],
      buttons: [
        ...(apiBase ? [{ id: 'activate', label: 'Activate', primary: true }] : []),
        { id: 'file', label: 'Use a licence file…', primary: !apiBase },
        { id: 'copy', label: 'Copy computer code' },
        { id: 'quit', label: 'Quit' },
      ],
    });
    if (!answer || answer.button === 'quit') return null;
    problem = '';
    if (answer.button === 'copy') {
      clipboard.writeText(machine);
      problem = 'Computer code copied.';
      continue;
    }
    if (answer.button === 'activate') {
      const r = await activateOnline({ fetchFn: (url, init) => fetch(url, init), apiBase, code: answer.values.code ?? '', machine, publicKeyPem });
      if (!r.ok) {
        problem = r.message;
        continue;
      }
      const c = checkLicence(r.licenceText, publicKeyPem, machine);
      if (c.ok) return keep(r.licenceText, c.licence);
      continue;
    }
    const pick = await dialog.showOpenDialog({ title: 'Choose your licence file', properties: ['openFile'], filters: [{ name: 'Ribdigi licence', extensions: ['ribdigi-licence', 'json'] }] });
    if (pick.canceled || !pick.filePaths[0]) continue;
    let text = '';
    try {
      text = fs.readFileSync(pick.filePaths[0], 'utf8');
    } catch {
      problem = 'That file could not be read.';
      continue;
    }
    const r = checkLicence(text, publicKeyPem, machine);
    if (!r.ok) {
      problem = REASON_TEXT[r.reason];
      continue;
    }
    return keep(text, r.licence);
  }
}

// ---------------------------------------------------------------------------------------------------------------------
// Backup and restore
// ---------------------------------------------------------------------------------------------------------------------

function walk(dir: string, base = ''): string[] {
  if (!fs.existsSync(dir)) return [];
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? walk(path.join(dir, e.name), `${base}${e.name}/`) : [`${base}${e.name}`]));
}

/** Runs `local_tools.py cert <folder> <addresses...>` with the bundled Python (the shop-network certificate). */
export function makeLanCertificate(args: string[]): Promise<void> {
  const root = backendRoot();
  return new Promise((resolve, reject) => {
    execFile(path.join(root, 'python', 'python.exe'), [path.join(root, 'src', 'local_tools.py'), 'cert', ...args], { windowsHide: true, timeout: 60000 }, (err, _o, stderr) =>
      err ? reject(new Error(`Could not make the certificate: ${String(stderr || err.message).slice(-300)}`)) : resolve(),
    );
  });
}

function snapshotDb(root: string, db: string, out: string): Promise<void> {
  return new Promise((resolve, reject) => {
    execFile(path.join(root, 'python', 'python.exe'), [path.join(root, 'src', 'local_tools.py'), 'snapshot', db, out], { windowsHide: true, timeout: 120000 }, (err, _o, stderr) =>
      err ? reject(new Error(`Could not copy the database: ${String(stderr || err.message).slice(-300)}`)) : resolve(),
    );
  });
}

/** Builds the encrypted backup of a running installation. The database is copied with SQLite's own online backup. */
export async function createBackup(userData: string, licence: LicenceBody, password: string): Promise<Buffer> {
  const data = path.join(userData, 'local-data');
  const tmp = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'ribdigi-bak-')), DB_NAME);
  try {
    await snapshotDb(backendRoot(), path.join(data, DB_NAME), tmp);
    const files: BackupFile[] = [
      { name: DB_NAME, data: fs.readFileSync(tmp) },
      { name: KEYS_NAME, data: fs.readFileSync(path.join(data, KEYS_NAME)) },
    ];
    let total = files[0].data.length;
    for (const rel of walk(path.join(data, 'media'))) {
      const bytes = fs.readFileSync(path.join(data, 'media', rel));
      total += bytes.length;
      if (total > MAX_BACKUP_BYTES) throw new Error('The data is too large to back up in one file (over 1.5 GB).');
      files.push({ name: `media/${rel}`, data: bytes });
    }
    return pack({ format: FORMAT, slug: licence.slug, company: licence.company, appVersion: app.getVersion(), createdAt: new Date().toISOString() }, files, password);
  } finally {
    fs.rmSync(path.dirname(tmp), { recursive: true, force: true });
  }
}

export type RestoreResult = { ok: true } | { ok: false; message: string };

/** Puts a backup in place. Only for an installation that has no company yet. */
export function restoreBackup(userData: string, licence: LicenceBody, file: Buffer, password: string): RestoreResult {
  const r = unpack(file, password);
  if (!r.ok) {
    return {
      ok: false,
      message: r.reason === 'not-a-backup' ? 'This file is not a Ribdigi backup.' : r.reason === 'unsupported' ? 'This backup was made by a newer version. Install the latest Ribdigi ERP Lifetime first.' : 'Wrong password, or the file is damaged.',
    };
  }
  if (r.meta.slug !== licence.slug) return { ok: false, message: `This backup belongs to company "${r.meta.slug}", but this licence is for "${licence.slug}".` };
  if (!r.files.some((f) => f.name === DB_NAME) || !r.files.some((f) => f.name === KEYS_NAME)) return { ok: false, message: 'The backup is incomplete.' };
  const data = path.join(userData, 'local-data');
  fs.rmSync(data, { recursive: true, force: true });
  fs.mkdirSync(data, { recursive: true });
  for (const f of r.files) {
    const target = path.join(data, ...f.name.split('/'));
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, f.data);
  }
  return { ok: true };
}

export function lastBackupAt(userData: string): number | null {
  try {
    const t = Date.parse(JSON.parse(fs.readFileSync(path.join(userData, 'last-backup.json'), 'utf8')).at);
    return Number.isNaN(t) ? null : t;
  } catch {
    return null;
  }
}

export function backupDue(userData: string, now = Date.now()): boolean {
  const at = lastBackupAt(userData);
  return at === null || now - at > REMIND_AFTER_DAYS * 86_400_000;
}

/** Menu action: ask for a password, then where to save. Returns the saved path, or null if cancelled. */
export async function backupWithDialogs(userData: string, licence: LicenceBody): Promise<string | null> {
  let problem = '';
  let password = '';
  for (;;) {
    const a = await showPrompt({
      title: TITLE,
      heading: 'Back up my data',
      error: problem || undefined,
      note: `Choose a password for the backup file (at least ${MIN_PASSWORD} characters). You need it to restore. If you lose it, the backup cannot be opened by anyone, including Ribdigi House.\n\nKeep the file somewhere safe that is not this computer: a USB stick or cloud storage.`,
      fields: [
        { name: 'p1', label: 'Backup password', type: 'password' },
        { name: 'p2', label: 'Type it again', type: 'password' },
      ],
      buttons: [{ id: 'go', label: 'Choose where to save…', primary: true }, { id: 'cancel', label: 'Cancel' }],
    });
    if (!a || a.button === 'cancel') return null;
    if ((a.values.p1 ?? '').length < MIN_PASSWORD) problem = `The password needs at least ${MIN_PASSWORD} characters.`;
    else if (a.values.p1 !== a.values.p2) problem = 'The two passwords are not the same.';
    else {
      password = a.values.p1;
      break;
    }
  }
  const stamp = new Date().toISOString().slice(0, 10);
  const target = await dialog.showSaveDialog({ title: 'Save backup', defaultPath: `Ribdigi-backup-${licence.slug}-${stamp}.${BACKUP_EXT}`, filters: [{ name: 'Ribdigi backup', extensions: [BACKUP_EXT] }] });
  if (target.canceled || !target.filePath) return null;
  try {
    fs.writeFileSync(target.filePath, await createBackup(userData, licence, password));
    fs.writeFileSync(path.join(userData, 'last-backup.json'), JSON.stringify({ at: new Date().toISOString() }));
    await messageBox({ type: 'info', title: TITLE, message: 'Backup saved', detail: `${target.filePath}\n\nCopy it to a USB stick or cloud storage too. To use it on another computer, install Ribdigi ERP Lifetime there, activate, and choose "Restore from a backup".` });
    return target.filePath;
  } catch (err) {
    await messageBox({ type: 'error', title: TITLE, message: 'The backup could not be saved', detail: (err as Error).message });
    return null;
  }
}

async function restoreWithDialogs(userData: string, licence: LicenceBody): Promise<boolean> {
  const pick = await dialog.showOpenDialog({ title: 'Choose your backup file', properties: ['openFile'], filters: [{ name: 'Ribdigi backup', extensions: [BACKUP_EXT] }] });
  if (pick.canceled || !pick.filePaths[0]) return false;
  const file = fs.readFileSync(pick.filePaths[0]);
  let problem = '';
  for (;;) {
    const a = await showPrompt({
      title: TITLE,
      heading: 'Restore from a backup',
      error: problem || undefined,
      note: 'Type the password you chose when you made this backup.',
      fields: [{ name: 'p', label: 'Backup password', type: 'password' }],
      buttons: [{ id: 'go', label: 'Restore', primary: true }, { id: 'cancel', label: 'Cancel' }],
    });
    if (!a || a.button === 'cancel') return false;
    const r = restoreBackup(userData, licence, file, a.values.p ?? '');
    if (r.ok) return true;
    problem = r.message;
    if (!problem.startsWith('Wrong password')) {
      await messageBox({ type: 'warning', title: TITLE, message: 'This backup cannot be used', detail: problem });
      return false;
    }
  }
}


// ---------------------------------------------------------------------------------------------------------------------
// Move to the Ribdigi server (subscription)
// ---------------------------------------------------------------------------------------------------------------------

function exportCompany(root: string, data: string, out: string): Promise<void> {
  return new Promise((resolve, reject) => {
    execFile(path.join(root, 'python', 'python.exe'), [path.join(root, 'src', 'local_tools.py'), 'export', data, out], { cwd: path.join(root, 'src'), windowsHide: true, timeout: 300000, env: { SystemRoot: process.env.SystemRoot ?? '', PATH: process.env.PATH ?? '', TEMP: process.env.TEMP ?? '', PYTHONUTF8: '1' } }, (err, _o, stderr) =>
      err ? reject(new Error(`Could not read the company data: ${String(stderr || err.message).slice(-300)}`)) : resolve(),
    );
  });
}

/** A password-protected file for the Ribdigi server (a company administrator uploads it there). Not the same as a backup. */
export async function exportForServer(userData: string, licence: LicenceBody, password: string): Promise<Buffer> {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ribdigi-exp-'));
  const out = path.join(dir, 'export.json');
  try {
    await exportCompany(backendRoot(), path.join(userData, 'local-data'), out);
    return pack({ format: FORMAT, kind: 'lifetime-export', slug: licence.slug, company: licence.company, appVersion: app.getVersion(), createdAt: new Date().toISOString() }, [{ name: 'export.json', data: fs.readFileSync(out) }], password);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

/** Menu action. Asks for a password, then where to save. Returns the saved path, or null if cancelled. */
export async function exportForServerWithDialogs(userData: string, licence: LicenceBody): Promise<string | null> {
  let problem = '';
  let password = '';
  for (;;) {
    const a = await showPrompt({
      title: TITLE,
      heading: 'Move my data to the Ribdigi server',
      error: problem || undefined,
      note:
        'Use this when you want to switch to a Ribdigi subscription. It makes one file with your products, customers, suppliers, stock, sales and accounts.\n\n' +
        'Next: sign in to your company on the Ribdigi server, open Backup, and upload this file there with the password you choose now. People who sign in (users) are not included: create them again on the server.\n\n' +
        `Choose a password of at least ${MIN_PASSWORD} characters.`,
      fields: [
        { name: 'p1', label: 'Password for this file', type: 'password' },
        { name: 'p2', label: 'Type it again', type: 'password' },
      ],
      buttons: [{ id: 'go', label: 'Choose where to save…', primary: true }, { id: 'cancel', label: 'Cancel' }],
    });
    if (!a || a.button === 'cancel') return null;
    if ((a.values.p1 ?? '').length < MIN_PASSWORD) problem = `The password needs at least ${MIN_PASSWORD} characters.`;
    else if (a.values.p1 !== a.values.p2) problem = 'The two passwords are not the same.';
    else {
      password = a.values.p1;
      break;
    }
  }
  const target = await dialog.showSaveDialog({ title: 'Save file for the Ribdigi server', defaultPath: `Ribdigi-move-to-server-${licence.slug}-${new Date().toISOString().slice(0, 10)}.ribdigi-export`, filters: [{ name: 'Ribdigi export', extensions: ['ribdigi-export'] }] });
  if (target.canceled || !target.filePath) return null;
  try {
    fs.writeFileSync(target.filePath, await exportForServer(userData, licence, password));
    await messageBox({ type: 'info', title: TITLE, message: 'File ready', detail: `${target.filePath}\n\nKeep using this app until the server company is set up and checked. This file is a copy, nothing was removed here.`, noLink: true });
    return target.filePath;
  } catch (err) {
    await messageBox({ type: 'error', title: TITLE, message: 'The file could not be made', detail: (err as Error).message });
    return null;
  }
}

// ---------------------------------------------------------------------------------------------------------------------

// Administrator password recovery -----------------------------------------------------------------------------------
// A Lifetime computer has no email service of its own, so a forgotten administrator password is reset here, from the app's
// menu on the main computer. The web page and the shop network cannot reach it. The new password goes to the tool on stdin.

export type AdminInfo = { email: string; name: string; active: boolean };
export type ResetReply = { ok: true; admins?: AdminInfo[] } | { ok: false; message: string };

/** Runs `local_tools.py reset-admin` and understands its one line of JSON. */
export function resetAdminTool(root: string, data: string, args: string[], stdin = ''): Promise<ResetReply> {
  return new Promise((resolve) => {
    const child = spawn(path.join(root, 'python', 'python.exe'), [path.join(root, 'src', 'local_tools.py'), 'reset-admin', data, ...args], {
      cwd: path.join(root, 'src'),
      windowsHide: true,
      env: { SystemRoot: process.env.SystemRoot ?? '', PATH: process.env.PATH ?? '', TEMP: process.env.TEMP ?? '', PYTHONUTF8: '1' },
    });
    let out = '';
    let err = '';
    const timer = setTimeout(() => child.kill(), 120000);
    child.stdout.on('data', (d) => (out += d));
    child.stderr.on('data', (d) => (err += d));
    child.on('error', (e) => resolve({ ok: false, message: e.message }));
    child.on('close', () => {
      clearTimeout(timer);
      resolve(parseResetReply(out, err));
    });
    child.stdin.end(stdin);
  });
}

export function parseResetReply(out: string, err: string): ResetReply {
  const line = out.trim().split(/\r?\n/).filter(Boolean).pop() ?? '';
  try {
    const j = JSON.parse(line);
    if (j && j.ok === true) return { ok: true, admins: Array.isArray(j.admins) ? j.admins : undefined };
    if (j && typeof j.message === 'string') return { ok: false, message: j.message };
  } catch {
    /* fall through */
  }
  return { ok: false, message: `The password could not be changed. ${err.trim().split(/\r?\n/).pop() ?? ''}`.trim() };
}

/** Menu action on the main computer: choose a new password for a company administrator who forgot theirs. */
export async function resetAdminPasswordWithDialogs(userData: string): Promise<boolean> {
  const root = backendRoot();
  const data = path.join(userData, 'local-data');
  const listed = await resetAdminTool(root, data, ['list']);
  if (!listed.ok || !listed.admins || listed.admins.length === 0) {
    await messageBox({ type: 'error', title: TITLE, message: 'No administrator found', detail: listed.ok ? 'This company has no administrator account.' : listed.message });
    return false;
  }
  const admins = listed.admins;
  let problem = '';
  for (;;) {
    const a = await showPrompt({
      title: TITLE,
      heading: 'Reset the administrator password',
      error: problem || undefined,
      note:
        'Use this when the administrator has forgotten their password. It works only here, on the main computer. Nothing else in the company changes.\n\n' +
        `Administrator${admins.length > 1 ? 's' : ''}: ${admins.map((x) => x.email).join(', ')}\n\n` +
        'The administrator is signed out everywhere and can sign in with the new password straight away. Use at least 8 characters with upper and lower case letters, a number and a symbol.',
      fields: [
        ...(admins.length > 1 ? [{ name: 'email', label: 'Administrator email', type: 'text' as const, placeholder: admins[0].email }] : []),
        { name: 'p1', label: 'New password', type: 'password' as const },
        { name: 'p2', label: 'Type it again', type: 'password' as const },
      ],
      buttons: [{ id: 'go', label: 'Change password', primary: true }, { id: 'cancel', label: 'Cancel' }],
    });
    if (!a || a.button === 'cancel') return false;
    const email = admins.length > 1 ? (a.values.email ?? '').trim() : admins[0].email;
    if (!email) problem = 'Type the email of the administrator.';
    else if (a.values.p1 !== a.values.p2) problem = 'The two passwords are not the same.';
    else if (!(a.values.p1 ?? '')) problem = 'Type a new password.';
    else {
      const r = await resetAdminTool(root, data, ['set', email], a.values.p1);
      if (r.ok) {
        await messageBox({ type: 'info', title: TITLE, message: 'Password changed', detail: `${email} can now sign in with the new password.`, noLink: true });
        return true;
      }
      problem = r.message;
    }
  }
}

export type LocalEdition = { licence: LicenceBody; backend: Backend; userData: string };
export type TestHooks = { adminPassword?: string; restoreFile?: string; restorePassword?: string };

/** Returns null when the person quit at the activation or first-run screen. Throws when the data service cannot start. */
export async function prepareLocalEdition(opts: { userData: string; resourcesDir: string; webOrigin: string; test?: TestHooks; onBackendStarting?: () => void }): Promise<LocalEdition | null> {
  const publicKey = fs.readFileSync(path.join(opts.resourcesDir, 'licence-public.pem'), 'utf8');
  const licence = await ensureLicence(opts.userData, publicKey, activationBase(opts.resourcesDir));
  if (!licence) return null;

  const data = path.join(opts.userData, 'local-data');
  const marker = path.join(data, '.first-run-done');
  const firstRun = !fs.existsSync(marker);
  let password = '';
  let restored = false;
  if (firstRun) {
    // Nothing worth keeping exists before the first start finished, so a half-made database is simply replaced.
    fs.rmSync(path.join(data, DB_NAME), { force: true });
    if (opts.test?.restoreFile) {
      const r = restoreBackup(opts.userData, licence, fs.readFileSync(opts.test.restoreFile), opts.test.restorePassword ?? '');
      if (!r.ok) throw new Error(r.message);
      restored = true;
    } else if (!opts.test?.adminPassword) {
      const choice = await showPrompt({
        title: TITLE,
        heading: 'Welcome',
        note: `Licence accepted for ${licence.company}.\nBusiness type: ${licence.industry.toUpperCase()} (set by your licence).\n\nIs this a new company, or are you moving here from another computer?`,
        fields: [],
        buttons: [{ id: 'new', label: 'Start a new company', primary: true }, { id: 'restore', label: 'Restore from a backup' }, { id: 'quit', label: 'Quit' }],
      });
      if (!choice || choice.button === 'quit') return null;
      if (choice.button === 'restore') {
        restored = await restoreWithDialogs(opts.userData, licence);
        if (!restored) return null;
      }
    }
    if (!restored) password = opts.test?.adminPassword || `${crypto.randomBytes(12).toString('base64url')}-9`;
  }
  const root = backendRoot();
  const python = path.join(root, 'python', 'python.exe');
  if (!fs.existsSync(python)) throw new Error('The bundled data service is missing from this installation.');
  const env: Record<string, string> = {
    SystemRoot: process.env.SystemRoot ?? '',
    PATH: process.env.PATH ?? '',
    TEMP: process.env.TEMP ?? '',
    PYTHONUTF8: '1',
    RIBDIGI_LOCAL_DATA: data,
    RIBDIGI_LOCAL_PORT: String(BACKEND_PORT),
    RIBDIGI_LOCAL_ORIGIN: opts.webOrigin,
    RIBDIGI_LOCAL_INDUSTRY: licence.industry,
    // A licence with a plan limits the branches (stores); one without leaves the company's own setting alone.
    ...(limitsFor(licence).branches !== null ? { RIBDIGI_LOCAL_MAX_STORES: String(limitsFor(licence).branches) } : {}),
    ...(firstRun && !restored
      ? { RIBDIGI_LOCAL_COMPANY: licence.company, RIBDIGI_LOCAL_SLUG: licence.slug, RIBDIGI_LOCAL_ADMIN_EMAIL: licence.adminEmail, RIBDIGI_LOCAL_ADMIN_PASSWORD: password }
      : {}),
  };
  // The licence and first-run screens are done. Let the app show its window and start the web server while the data service loads.
  opts.onBackendStarting?.();
  const backend = await startBackend(realSpawn, python, [path.join(root, 'src', 'local_edition.py')], path.join(root, 'src'), env, BACKEND_PORT);
  if (firstRun) {
    fs.writeFileSync(marker, new Date().toISOString(), 'utf8');
    if (restored) {
      if (!opts.test) await messageBox({ type: 'info', title: TITLE, message: 'Your data is back', detail: 'Sign in with the same company code, email and password you used on the old computer.', noLink: true });
    } else if (!opts.test?.adminPassword) {
      const r = await messageBox({
        type: 'info',
        title: TITLE,
        message: 'Your company is ready',
        detail:
          `Sign in with:\nCompany code:  ${licence.slug}\nEmail:  ${licence.adminEmail}\nPassword:  ${password}\n\n` +
          'This password is shown only now. Write it down or copy it, then change it in the ERP under your profile.\n\n' +
          'Also make a backup soon: Window menu, "Back up my data".',
        buttons: ['Copy password and continue', 'Continue'],
        defaultId: 0,
        noLink: true,
      });
      if (r.response === 0) clipboard.writeText(password);
    }
  }
  return { licence, backend, userData: opts.userData };
}
