// Lets Node's built-in TypeScript support run test files that import "./module" without an extension.
import { register } from 'node:module';

register(
  'data:text/javascript,' +
    encodeURIComponent(`
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
export async function resolve(specifier, context, next) {
  try { return await next(specifier, context); } catch (e) {
    if ((specifier.startsWith('.') || specifier.startsWith('/')) && context.parentURL) {
      for (const ext of ['.ts', '.tsx', '/index.ts']) {
        const u = new URL(specifier + ext, context.parentURL);
        if (fs.existsSync(fileURLToPath(u))) return next(u.href, context);
      }
    }
    throw e;
  }
}`),
);
