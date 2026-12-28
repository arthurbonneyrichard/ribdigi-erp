/**
 * Runs the bundled backend (lifetime, own-machine edition) as a child process on 127.0.0.1.
 * The backend is the same FastAPI code as the cloud, on a local SQLite file. It never uses PostgreSQL, Redis or RabbitMQ.
 * Tests use a plain Node child that serves a health answer, through the same spawn function type.
 */
import { spawn, execFile, type ChildProcess } from 'node:child_process';
import http from 'node:http';

export type BackendSpawn = (cmd: string, args: string[], opts: { cwd: string; env: Record<string, string> }) => ChildProcess;

export type Backend = { stop: () => void; exited: Promise<number | null> };

export const realSpawn: BackendSpawn = (cmd, args, opts) =>
  spawn(cmd, args, { cwd: opts.cwd, env: opts.env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });

/** True when the health address answers 200. */
export function healthy(port: number, timeoutMs = 1500): Promise<boolean> {
  return new Promise((resolve) => {
    const req = http.get({ host: '127.0.0.1', port, path: '/api/v1/health', timeout: timeoutMs }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on('timeout', () => {
      req.destroy();
      resolve(false);
    });
    req.on('error', () => resolve(false));
  });
}

export async function startBackend(
  spawnFn: BackendSpawn,
  cmd: string,
  args: string[],
  cwd: string,
  env: Record<string, string>,
  port: number,
  readyTimeoutMs = 120000,
): Promise<Backend> {
  if (await healthy(port, 500)) {
    throw new Error(`Port ${port} is already in use by another program. Close it and start again.`);
  }
  const child = spawnFn(cmd, args, { cwd, env });
  let tail = '';
  const grab = (b: Buffer) => {
    tail = (tail + b.toString()).slice(-2000);
  };
  child.stdout?.on('data', grab);
  child.stderr?.on('data', grab);
  let code: number | null | undefined;
  const exited = new Promise<number | null>((resolve) =>
    child.on('exit', (c) => {
      code = c;
      resolve(c);
    }),
  );
  child.on('error', (e) => {
    tail += String(e);
    code = -1;
  });
  const deadline = Date.now() + readyTimeoutMs;
  for (;;) {
    if (code !== undefined) throw new Error(`The data service stopped at start (code ${code}). ${tail.trim().slice(-600)}`);
    if (await healthy(port)) break;
    if (Date.now() > deadline) {
      stopChild(child);
      throw new Error(`The data service did not start within ${Math.round(readyTimeoutMs / 1000)} s. ${tail.trim().slice(-600)}`);
    }
    await new Promise((r) => setTimeout(r, 400));
  }
  return { stop: () => stopChild(child), exited };
}

function stopChild(child: ChildProcess): void {
  if (child.exitCode !== null || !child.pid) return;
  if (process.platform === 'win32') execFile('taskkill', ['/pid', String(child.pid), '/t', '/f'], { windowsHide: true }, () => undefined);
  else child.kill();
}
