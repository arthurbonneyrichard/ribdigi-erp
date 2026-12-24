/**
 * Lifetime (own-machine) edition: licence check, first-run company, and the bundled backend.
 * Nothing here talks to a Ribdigi server.
 */
import { app, clipboard, dialog } from 'electron';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { checkLicence, REASON_TEXT, type LicenceBody } from '../licence/licence';
import { readMachineCode } from '../licence/machine';
import { realSpawn, startBackend, type Backend } from '../services/backend';

export const BACKEND_PORT = 47840;
const TITLE = 'Ribdigi ERP';

export type EditionInfo = { edition: 'cloud' | 'local' };

export function readEdition(file: string): EditionInfo {
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8')).edition === 'local' ? { edition: 'local' } : { edition: 'cloud' };
  } catch {
    return { edition: 'cloud' };
  }
}

function backendRoot(): string {
  if (process.env.RIBDIGI_BACKEND_ROOT) return process.env.RIBDIGI_BACKEND_ROOT;
  return app.isPackaged ? path.join(process.resourcesPath, 'backend') : path.join(__dirname, '..', '..', '..', 'resources', 'backend');
}

/** Asks for a licence until a valid one is saved. Returns null when the person quits instead. */
async function ensureLicence(userData: string, publicKeyPem: string): Promise<LicenceBody | null> {
  const saved = path.join(userData, 'licence.json');
  const machine = readMachineCode();
  let problem = '';
  if (fs.existsSync(saved)) {
    const r = checkLicence(fs.readFileSync(saved, 'utf8'), publicKeyPem, machine);
    if (r.ok) return r.licence;
    problem = REASON_TEXT[r.reason];
  }
  for (;;) {
    const answer = await dialog.showMessageBox({
      type: problem ? 'warning' : 'info',
      title: TITLE,
      message: problem ? `Licence problem: ${problem}` : 'Activate Ribdigi ERP',
      detail:
        `This computer's code:\n${machine}\n\n` +
        'Send this code to Ribdigi House to get your licence file, then choose that file here. ' +
        'No internet connection is needed to activate.',
      buttons: ['Choose licence file…', 'Copy computer code', 'Quit'],
      defaultId: 0,
      cancelId: 2,
      noLink: true,
    });
    if (answer.response === 2) return null;
    if (answer.response === 1) {
      clipboard.writeText(machine);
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
    fs.mkdirSync(userData, { recursive: true });
    fs.writeFileSync(saved, text, 'utf8');
    return r.licence;
  }
}

export type LocalEdition = { licence: LicenceBody; backend: Backend };

/** Returns null when the person quit at the activation screen. Throws when the data service cannot start. */
export async function prepareLocalEdition(opts: { userData: string; resourcesDir: string; webOrigin: string; testPassword?: string }): Promise<LocalEdition | null> {
  const publicKey = fs.readFileSync(path.join(opts.resourcesDir, 'licence-public.pem'), 'utf8');
  const licence = await ensureLicence(opts.userData, publicKey);
  if (!licence) return null;

  const data = path.join(opts.userData, 'local-data');
  const marker = path.join(data, '.first-run-done');
  const firstRun = !fs.existsSync(marker);
  let password = '';
  if (firstRun) {
    // Nothing worth keeping exists before the first start finished, so a half-made database is simply replaced.
    fs.rmSync(path.join(data, 'ribdigi-local.db'), { force: true });
    password = opts.testPassword || `${crypto.randomBytes(12).toString('base64url')}-9`;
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
    ...(firstRun
      ? {
          RIBDIGI_LOCAL_COMPANY: licence.company,
          RIBDIGI_LOCAL_SLUG: licence.slug,
          RIBDIGI_LOCAL_ADMIN_EMAIL: licence.adminEmail,
          RIBDIGI_LOCAL_ADMIN_PASSWORD: password,
        }
      : {}),
  };
  const backend = await startBackend(realSpawn, python, [path.join(root, 'src', 'local_edition.py')], path.join(root, 'src'), env, BACKEND_PORT);
  if (firstRun && opts.testPassword) {
    fs.writeFileSync(marker, new Date().toISOString(), 'utf8'); // automated tests choose the password, so there is nothing to show
  } else if (firstRun) {
    fs.writeFileSync(marker, new Date().toISOString(), 'utf8');
    const r = await dialog.showMessageBox({
      type: 'info',
      title: TITLE,
      message: 'Your company is ready',
      detail:
        `Sign in with:\nCompany code:  ${licence.slug}\nEmail:  ${licence.adminEmail}\nPassword:  ${password}\n\n` +
        'This password is shown only now. Write it down or copy it, then change it in the ERP under your profile.',
      buttons: ['Copy password and continue', 'Continue'],
      defaultId: 0,
      noLink: true,
    });
    if (r.response === 0) clipboard.writeText(password);
  }
  return { licence, backend };
}
