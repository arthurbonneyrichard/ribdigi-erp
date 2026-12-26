'use strict';
/**
 * Owner tool for the lifetime (own-machine) edition. Run on YOUR computer. The private key never goes in the repo or in an installer.
 *
 *   node tools/licence.cjs keygen <folder>                      make a key pair (private key stays in <folder>; public key is copied into the app)
 *   node tools/licence.cjs issue  --key <private.pem> --company "Acme Shop" --slug acme --email boss@acme.com
 *                                  [--industry retail|wholesale|hotel|restaurant|fmcg|bakery|gym|hrm|pharmacy] [--machine ABCD-....] --out acme.ribdigi-licence
 *   node tools/licence.cjs check  --file acme.ribdigi-licence [--machine CODE]
 *
 * With --machine the licence works only on the computer that shows that code. Without it, on any computer.
 * Back up the private key. Anyone who has it can issue licences; if it is lost, no new licence can be issued for installed copies.
 */
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const app = path.resolve(__dirname, '..');
const PUB = path.join(app, 'resources', 'licence-public.pem');
const dist = path.join(app, 'dist', 'electron', 'licence', 'licence.js');
const lib = () => {
  if (!fs.existsSync(dist)) throw new Error('Run "npm run build" first.');
  return require(dist);
};
const arg = (name, fallback) => {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : fallback;
};
const die = (m) => {
  console.error(m);
  process.exit(1);
};

const cmd = process.argv[2];
if (cmd === 'keygen') {
  const dir = process.argv[3];
  if (!dir) die('usage: keygen <folder outside the repo>');
  if (path.resolve(dir).startsWith(path.resolve(app, '..'))) die('Keep the private key outside the project folder.');
  fs.mkdirSync(dir, { recursive: true });
  const priv = path.join(dir, 'ribdigi-licence-private.pem');
  if (fs.existsSync(priv)) die(`${priv} already exists. Not overwriting it.`);
  const { publicKey, privateKey } = crypto.generateKeyPairSync('ed25519');
  fs.writeFileSync(priv, privateKey.export({ type: 'pkcs8', format: 'pem' }), { mode: 0o600 });
  const pub = publicKey.export({ type: 'spki', format: 'pem' });
  fs.writeFileSync(path.join(dir, 'ribdigi-licence-public.pem'), pub);
  fs.writeFileSync(PUB, pub);
  console.log(`private key: ${priv}   (BACK THIS UP, keep it secret)`);
  console.log(`public key copied into the app: ${PUB}`);
} else if (cmd === 'issue') {
  const { signLicence, validFields } = lib();
  const key = arg('key');
  const out = arg('out');
  if (!key || !out) die('usage: issue --key <private.pem> --out <file> --company --slug --email [--industry] [--machine]');
  const body = {
    v: 1,
    edition: 'lifetime-local',
    company: arg('company', ''),
    slug: arg('slug', ''),
    adminEmail: arg('email', ''),
    industry: arg('industry', 'retail'),
    machine: arg('machine', null) || null,
    issuedAt: new Date().toISOString(),
    id: crypto.randomUUID(),
  };
  // Optional plan: --plan starter|business [--extra-branches N]. Without --plan the licence has no limits.
  if (arg('plan', null)) {
    body.plan = arg('plan');
    body.extraBranches = Number(arg('extra-branches', '0'));
  } else if (arg('extra-branches', null)) die('--extra-branches needs --plan');
  if (!validFields(body)) die('Some details are not valid. Industry must be one of retail, wholesale, hotel, restaurant, fmcg, bakery, gym, hrm, pharmacy. Slug: lower-case letters, digits and hyphens. Machine: the code from the activation screen.');
  fs.writeFileSync(out, signLicence(body, fs.readFileSync(key, 'utf8')));
  console.log(`licence written: ${out}`);
  console.log(`  company ${body.company} (${body.slug}), admin ${body.adminEmail}, ${body.machine ? `locked to ${body.machine}` : 'not locked to a computer'}`);
} else if (cmd === 'check') {
  const { checkLicence, REASON_TEXT } = lib();
  const file = arg('file');
  if (!file) die('usage: check --file <licence> [--machine CODE]');
  const r = checkLicence(fs.readFileSync(file, 'utf8'), fs.readFileSync(PUB, 'utf8'), arg('machine', 'AAAA-AAAA-AAAA-AAAA-AAAA'));
  console.log(r.ok ? `valid: ${r.licence.company}` : `NOT valid: ${REASON_TEXT[r.reason]}`);
  process.exit(r.ok ? 0 : 1);
} else die('commands: keygen, issue, check');
