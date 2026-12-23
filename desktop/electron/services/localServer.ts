/**
 * Runs the packaged Next.js standalone server on 127.0.0.1 using Electron's own Node runtime.
 * The server only forwards /api/v1 to the cloud API address that was baked in at build time.
 * It holds no secrets and never connects to PostgreSQL, Redis or RabbitMQ.
 */
import { spawn, type ChildProcess } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';

export type LocalServer = { stop: () => void; exited: Promise<number | null> };

/** serve.cjs removes framework-identifying headers; server.js is the fallback. */
export function resolveEntry(webRoot: string): string {
  for (const name of ['serve.cjs', 'server.js']) {
    const file = path.join(webRoot, name);
    if (fs.existsSync(file)) return file;
  }
  throw new Error(`Bundled web app not found in ${webRoot}. Run "npm run stage-web" first.`);
}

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

export async function startLocalServer(
  execPath: string,
  webRoot: string,
  port: number,
  readyTimeoutMs = 30000,
): Promise<LocalServer> {
  if (await probe(port, 500)) {
    throw new Error(
      `Port ${port} is already in use. Close the other program, or set RIBDIGI_LOCAL_PORT. ` +
        'The port must stay the same between launches so saved sign-in and offline sales are found.',
    );
  }
  const entry = resolveEntry(webRoot);
  const child: ChildProcess = spawn(execPath, [entry], {
    cwd: webRoot,
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
    env: {
      PATH: process.env.PATH,
      SystemRoot: process.env.SystemRoot,
      ELECTRON_RUN_AS_NODE: '1',
      NODE_ENV: 'production',
      NEXT_TELEMETRY_DISABLED: '1',
      HOSTNAME: '127.0.0.1',
      PORT: String(port),
    },
  });
  let tail = '';
  const keep = (b: Buffer) => {
    tail = (tail + b.toString()).slice(-2000);
  };
  child.stdout?.on('data', keep);
  child.stderr?.on('data', keep);
  const exited = new Promise<number | null>((resolve) => child.on('exit', (code) => resolve(code)));

  const deadline = Date.now() + readyTimeoutMs;
  for (;;) {
    if (child.exitCode !== null) throw new Error(`Web server stopped at start (code ${child.exitCode}). ${tail.trim()}`);
    if (await probe(port)) break;
    if (Date.now() > deadline) {
      child.kill();
      throw new Error(`Web server did not start within ${Math.round(readyTimeoutMs / 1000)} s. ${tail.trim()}`);
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  return { stop: () => child.kill(), exited };
}
