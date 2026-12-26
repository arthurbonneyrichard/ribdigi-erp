/**
 * Runs the packaged Next.js standalone server on 127.0.0.1.
 * The server only forwards /api/v1 to the cloud API address that was baked in at build time.
 * It holds no secrets and never connects to PostgreSQL, Redis or RabbitMQ.
 * Every request must carry a per-launch secret (see resources/desktop-entry.cjs).
 *
 * In the app the process is started with Electron's utilityProcess, so the RunAsNode fuse can stay off.
 * Tests use a plain Node child process through the same Launcher interface.
 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';

export type ChildHandle = {
  kill: () => void;
  onExit: (cb: (code: number | null) => void) => void;
  onOutput: (cb: (text: string) => void) => void;
  exitCode: () => number | null;
};

export type Launcher = (entry: string, cwd: string, env: Record<string, string>) => ChildHandle;

export type LocalServer = { stop: () => void; exited: Promise<number | null> };

export const ENTRY_NAME = 'desktop-entry.cjs';

export function resolveEntry(webRoot: string): string {
  const file = path.join(webRoot, ENTRY_NAME);
  if (!fs.existsSync(file)) {
    throw new Error(`Bundled web app not found in ${webRoot}. Run "npm run stage-web" first.`);
  }
  return file;
}

/** True when anything answers HTTP on the port (even 403). */
export function probe(port: number, timeoutMs = 1500): Promise<boolean> {
  return new Promise((resolve) => {
    const req = http.get({ host: '127.0.0.1', port, path: '/', timeout: timeoutMs }, (res) => {
      res.resume();
      resolve(true);
    });
    req.on('timeout', () => {
      req.destroy();
      resolve(false);
    });
    req.on('error', () => resolve(false));
  });
}

/** Plain Node child process, used by tests. */
export function nodeLauncher(execPath: string = process.execPath): Launcher {
  return (entry, cwd, env) => {
    const child = spawn(execPath, [entry], { cwd, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'], env });
    return {
      kill: () => void child.kill(),
      onExit: (cb) => void child.on('exit', (code) => cb(code)),
      onOutput: (cb) => {
        child.stdout?.on('data', (b: Buffer) => cb(b.toString()));
        child.stderr?.on('data', (b: Buffer) => cb(b.toString()));
      },
      exitCode: () => child.exitCode,
    };
  };
}

export async function startLocalServer(
  launch: Launcher,
  webRoot: string,
  port: number,
  secret: string,
  readyTimeoutMs = 30000,
): Promise<LocalServer> {
  if (!/^[0-9a-f]{64}$/.test(secret)) throw new Error('Invalid launch secret');
  if (await probe(port, 500)) {
    throw new Error(
      `Port ${port} is already in use. Close the other program, or set RIBDIGI_LOCAL_PORT. ` +
        'The port must stay the same between launches so saved sign-in and offline sales are found.',
    );
  }
  const entry = resolveEntry(webRoot);
  const child = launch(entry, webRoot, {
    PATH: process.env.PATH ?? '',
    SystemRoot: process.env.SystemRoot ?? '',
    NODE_ENV: 'production',
    NEXT_TELEMETRY_DISABLED: '1',
    HOSTNAME: '127.0.0.1',
    PORT: String(port),
    RIBDIGI_DESKTOP_SECRET: secret,
  });
  let tail = '';
  child.onOutput((t) => {
    tail = (tail + t).slice(-2000);
  });
  let code: number | null | undefined;
  const exited = new Promise<number | null>((resolve) =>
    child.onExit((c) => {
      code = c;
      resolve(c);
    }),
  );

  const deadline = Date.now() + readyTimeoutMs;
  for (;;) {
    if (code !== undefined) throw new Error(`Web server stopped at start (code ${code}). ${tail.trim()}`);
    if (await probe(port)) break;
    if (Date.now() > deadline) {
      child.kill();
      throw new Error(`Web server did not start within ${Math.round(readyTimeoutMs / 1000)} s. ${tail.trim()}`);
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  return { stop: () => child.kill(), exited };
}
