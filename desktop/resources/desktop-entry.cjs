'use strict';
// Entry point of the bundled web app inside Ribdigi ERP Desktop.
//
// Only the desktop window may talk to this server: every request must carry the per-launch secret
// (added by the desktop's own session) and the exact loopback Host. Anything else gets 403, so other
// programs on the PC, other browser tabs and DNS-rebinding pages cannot use the local server.
// The secret is removed before the request reaches the web app, so it is never forwarded to the cloud API.
const crypto = require('crypto');
const http = require('http');

const SECRET = process.env.RIBDIGI_DESKTOP_SECRET || '';
const PORT = process.env.PORT || '';
const HEADER = 'x-ribdigi-desktop';

if (!/^[0-9a-f]{64}$/.test(SECRET) || !/^\d{4,5}$/.test(PORT)) {
  console.error('desktop-entry: RIBDIGI_DESKTOP_SECRET (64 hex) and PORT are required');
  process.exit(1);
}
delete process.env.RIBDIGI_DESKTOP_SECRET;

const expected = Buffer.from(SECRET);
const allowedHost = `127.0.0.1:${PORT}`;

function authorised(req) {
  const given = req.headers[HEADER];
  if (typeof given !== 'string' || given.length !== expected.length) return false;
  if (!crypto.timingSafeEqual(Buffer.from(given), expected)) return false;
  return req.headers.host === allowedHost;
}

function stripSecret(req) {
  delete req.headers[HEADER];
  const raw = req.rawHeaders;
  for (let i = 0; i + 1 < raw.length; ) {
    if (String(raw[i]).toLowerCase() === HEADER) raw.splice(i, 2);
    else i += 2;
  }
}

const originalEmit = http.Server.prototype.emit;
http.Server.prototype.emit = function emit(event, req, res, ...rest) {
  if (event === 'request' && req && res) {
    if (!authorised(req)) {
      const body = 'Forbidden';
      res.writeHead(403, { 'Content-Type': 'text/plain; charset=utf-8', 'Content-Length': Buffer.byteLength(body) });
      res.end(body);
      return true;
    }
    stripSecret(req);
  }
  return originalEmit.call(this, event, req, res, ...rest);
};

require('./serve.cjs');
