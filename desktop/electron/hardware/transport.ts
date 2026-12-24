/**
 * Sends ready-made ESC/POS bytes to a printer, with no print dialog.
 *   tcp:HOST[:PORT]       LAN or Wi-Fi printer on a private address (port 9100)
 *   windows:PRINTER NAME  any printer installed in Windows (USB, LAN, Bluetooth), sent RAW through the print queue;
 *                         the job is then watched in the queue and a spooler error or a stuck job is reported as a failure
 *   serial:COMn[:BAUD]    a serial or Bluetooth-serial printer on a COM port (default 9600 baud)
 * A function returns only when the bytes were accepted, otherwise it throws PrintError. "Accepted" is not proof that
 * paper came out: a printer that takes the bytes and then jams cannot always be detected from here.
 * File targets of the old Python agent are not supported in the desktop app.
 */
import dns from 'node:dns/promises';
import net from 'node:net';
import { spawn } from 'node:child_process';

export class PrintError extends Error {}

export const TCP_TIMEOUT_MS = 4000;
export const SPOOL_TIMEOUT_MS = 40000;
export const BAUD_RATES = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200];

export type Spooler = (printerName: string, data: Buffer) => Promise<void>;
export type SerialSender = (port: string, baud: number, data: Buffer) => Promise<void>;

export type TransportDeps = {
  lookup?: (host: string) => Promise<string>;
  spool?: Spooler;
  serial?: SerialSender;
  platform?: NodeJS.Platform;
};

export function parseTarget(target: string): { kind: 'tcp' | 'windows' | 'serial'; rest: string } {
  const at = (target || '').indexOf(':');
  const kind = at > 0 ? target.slice(0, at).toLowerCase() : '';
  const rest = at > 0 ? target.slice(at + 1).trim() : '';
  if (!rest) throw new PrintError('No printer is set up for this till');
  if (kind === 'tcp' || kind === 'windows') return { kind, rest };
  if (kind === 'serial') {
    parseSerial(rest);
    return { kind, rest };
  }
  throw new PrintError('This printer setting is not allowed');
}

export function parseSerial(rest: string): { port: string; baud: number } {
  const m = /^(COM\d{1,3})(?::(\d{4,6}))?$/i.exec(rest.trim());
  const baud = m && m[2] ? Number(m[2]) : 9600;
  if (!m || !BAUD_RATES.includes(baud)) throw new PrintError('A serial printer must be written like serial:COM3 or serial:COM3:19200');
  return { port: m[1].toUpperCase(), baud };
}

export function isPrivateAddress(ip: string): boolean {
  const m = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(ip);
  if (!m) return false;
  const [a, b] = [Number(m[1]), Number(m[2])];
  if ([a, b, Number(m[3]), Number(m[4])].some((n) => n > 255)) return false;
  if (a === 169 && b === 254) return false; // link-local
  if (a === 0) return false;
  return a === 10 || a === 127 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
}

async function defaultLookup(host: string): Promise<string> {
  if (net.isIPv4(host)) return host;
  try {
    return (await dns.lookup(host, { family: 4 })).address;
  } catch {
    throw new PrintError('The printer address could not be found');
  }
}

export async function sendToPrinter(target: string, data: Buffer, deps: TransportDeps = {}): Promise<void> {
  if (!data.length) throw new PrintError('There is nothing to print');
  const { kind, rest } = parseTarget(target);
  if (kind === 'tcp') return sendTcp(rest, data, deps.lookup ?? defaultLookup);
  if ((deps.platform ?? process.platform) !== 'win32') throw new PrintError('Windows printer names and COM ports work only on a Windows till');
  if (kind === 'serial') {
    const { port, baud } = parseSerial(rest);
    return (deps.serial ?? sendSerial)(port, baud, data);
  }
  return (deps.spool ?? spoolWindowsRaw)(rest, data);
}

// ---------------------------------------------------------------- network

function readByte(socket: net.Socket, query: number): Promise<number | null> {
  // ESC/POS real-time status (DLE EOT n). Many printers answer; silence is not a fault.
  return new Promise((resolve) => {
    let done = false;
    const finish = (v: number | null) => {
      if (done) return;
      done = true;
      socket.off('data', onData);
      clearTimeout(timer);
      resolve(v);
    };
    const onData = (chunk: Buffer) => {
      const b = chunk[0];
      // A real status byte always has bits 1 and 4 set and bits 0 and 7 clear.
      finish(chunk.length >= 1 && (b & 0x93) === 0x12 ? b : null);
    };
    const timer = setTimeout(() => finish(null), 350);
    socket.on('data', onData);
    socket.write(Buffer.from([0x10, 0x04, query]), (err) => {
      if (err) finish(null);
    });
  });
}

async function checkStatus(socket: net.Socket): Promise<void> {
  const status = await readByte(socket, 1);
  if (status === null) return;
  const paper = await readByte(socket, 4);
  if (paper !== null && (paper & 0x60) !== 0) throw new PrintError('The printer is out of paper');
  if ((status & 0x08) !== 0) throw new PrintError('The printer is offline. Check the cover, paper and error light');
}

async function sendTcp(rest: string, data: Buffer, lookup: (host: string) => Promise<string>): Promise<void> {
  const at = rest.lastIndexOf(':');
  const host = at > 0 && !net.isIPv6(rest) ? rest.slice(0, at) : rest;
  const portText = at > 0 && !net.isIPv6(rest) ? rest.slice(at + 1) : '';
  const port = portText === '' ? 9100 : Number(portText);
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new PrintError('The printer port is not valid');
  if (!host || /[\s/\\@]/.test(host)) throw new PrintError('The printer address is not valid');
  const address = await lookup(host);
  if (!isPrivateAddress(address)) throw new PrintError("The printer must be on this shop's own network");
  await new Promise<void>((resolve, reject) => {
    const socket = net.createConnection({ host: address, port });
    socket.setTimeout(TCP_TIMEOUT_MS);
    const fail = (e: Error) => {
      socket.destroy();
      reject(e instanceof PrintError ? e : new PrintError(`Could not reach the printer at ${host}:${port}`));
    };
    socket.once('error', fail);
    socket.once('timeout', () => fail(new Error('timeout')));
    socket.once('connect', () => {
      checkStatus(socket)
        .then(
          () =>
            new Promise<void>((done, bad) => {
              socket.write(data, (err) => (err ? bad(err) : done()));
            }),
        )
        .then(() => {
          socket.end(() => resolve());
          socket.once('close', () => resolve());
        })
        .catch(fail);
    });
  });
}

// ---------------------------------------------------------------- Windows print queue

const SPOOL_SCRIPT = String.raw`
$ErrorActionPreference = 'Stop'
$name = $env:RIBDIGI_PRINTER_NAME
$bytes = [Convert]::FromBase64String(([Console]::In.ReadToEnd()).Trim())
$p = Get-CimInstance -ClassName Win32_Printer | Where-Object { $_.Name -eq $name } | Select-Object -First 1
if (-not $p) { [Console]::Error.WriteLine('NOT_INSTALLED'); exit 3 }
if ($p.WorkOffline) { [Console]::Error.WriteLine('OFFLINE'); exit 4 }
Add-Type -TypeDefinition @"
using System; using System.Runtime.InteropServices;
public class RawPrint {
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Ansi)] public class DOCINFOA { [MarshalAs(UnmanagedType.LPStr)] public string pDocName; [MarshalAs(UnmanagedType.LPStr)] public string pOutputFile; [MarshalAs(UnmanagedType.LPStr)] public string pDataType; }
  [DllImport("winspool.Drv", EntryPoint="OpenPrinterA", SetLastError=true, CharSet=CharSet.Ansi)] public static extern bool OpenPrinter(string n, out IntPtr h, IntPtr d);
  [DllImport("winspool.Drv", SetLastError=true)] public static extern bool ClosePrinter(IntPtr h);
  [DllImport("winspool.Drv", EntryPoint="StartDocPrinterA", SetLastError=true, CharSet=CharSet.Ansi)] public static extern int StartDocPrinter(IntPtr h, int l, [In, MarshalAs(UnmanagedType.LPStruct)] DOCINFOA di);
  [DllImport("winspool.Drv", SetLastError=true)] public static extern bool EndDocPrinter(IntPtr h);
  [DllImport("winspool.Drv", SetLastError=true)] public static extern bool StartPagePrinter(IntPtr h);
  [DllImport("winspool.Drv", SetLastError=true)] public static extern bool EndPagePrinter(IntPtr h);
  [DllImport("winspool.Drv", SetLastError=true)] public static extern bool WritePrinter(IntPtr h, IntPtr b, int c, out int w);
  public static int JobId = 0;
  public static int Send(string printer, byte[] data) {
    IntPtr h; if (!OpenPrinter(printer, out h, IntPtr.Zero)) return 5;
    try {
      DOCINFOA di = new DOCINFOA(); di.pDocName = "RIBDIGI receipt"; di.pDataType = "RAW";
      JobId = StartDocPrinter(h, 1, di); if (JobId <= 0) return 6;
      try {
        if (!StartPagePrinter(h)) return 6;
        IntPtr p = Marshal.AllocCoTaskMem(data.Length);
        try { Marshal.Copy(data, 0, p, data.Length); int w; if (!WritePrinter(h, p, data.Length, out w) || w != data.Length) return 7; }
        finally { Marshal.FreeCoTaskMem(p); }
        EndPagePrinter(h);
      } finally { EndDocPrinter(h); }
    } finally { ClosePrinter(h); }
    return 0;
  }
}
"@
$code = [RawPrint]::Send($name, $bytes)
if ($code -ne 0) { exit $code }
# Watch the job in the print queue. It leaves the queue when the printer has taken it; a queue error is a failure.
$id = [RawPrint]::JobId
if (-not (Get-Command Get-PrintJob -ErrorAction SilentlyContinue)) { exit 0 }
$deadline = (Get-Date).AddSeconds(25)
while ((Get-Date) -lt $deadline) {
  $job = Get-PrintJob -PrinterName $name -ID $id -ErrorAction SilentlyContinue
  if (-not $job) { exit 0 }
  $st = [string]$job.JobStatus
  if ($st -match 'Error|PaperOut|Offline|UserIntervention|Blocked') {
    Remove-PrintJob -PrinterName $name -ID $id -ErrorAction SilentlyContinue
    exit 8
  }
  Start-Sleep -Milliseconds 400
}
Remove-PrintJob -PrinterName $name -ID $id -ErrorAction SilentlyContinue
exit 9
`;

const SPOOL_ERRORS: Record<number, string> = {
  3: 'That printer is not installed in Windows',
  4: 'The printer is offline. Check the cable, power and paper',
  5: 'Windows could not open the printer',
  6: 'Windows would not start the print job',
  7: 'Windows did not accept all of the receipt',
  8: 'The printer reported an error (paper, cover or connection). The receipt was removed from the queue',
  9: 'The receipt stayed in the print queue and was removed. Check that the printer is on and has paper',
};

export function windowsSpoolMessage(code: number | null): string {
  return (code !== null && SPOOL_ERRORS[code]) || 'Windows could not print the receipt';
}

export function validPrinterName(name: string): boolean {
  return name.length > 0 && name.length <= 120 && !/[\u0000-\u001f]/.test(name);
}

export const spoolWindowsRaw: Spooler = (printerName, data) =>
  new Promise((resolve, reject) => {
    if (!validPrinterName(printerName)) {
      reject(new PrintError('The printer name is not valid'));
      return;
    }
    const encoded = Buffer.from(SPOOL_SCRIPT, 'utf16le').toString('base64');
    const child = spawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', encoded], {
      env: { ...process.env, RIBDIGI_PRINTER_NAME: printerName },
      windowsHide: true,
      stdio: ['pipe', 'ignore', 'ignore'],
    });
    const timer = setTimeout(() => {
      child.kill();
      reject(new PrintError('Windows did not answer in time. Check the printer'));
    }, SPOOL_TIMEOUT_MS);
    child.once('error', () => {
      clearTimeout(timer);
      reject(new PrintError('Windows printing is not available on this computer'));
    });
    child.once('close', (code) => {
      clearTimeout(timer);
      if (code === 0) resolve();
      else reject(new PrintError(windowsSpoolMessage(code)));
    });
    child.stdin.on('error', () => undefined);
    child.stdin.end(data.toString('base64'));
  });

// ---------------------------------------------------------------- serial / Bluetooth COM port

const SERIAL_SCRIPT = String.raw`
$ErrorActionPreference = 'Stop'
$port = $env:RIBDIGI_COM_PORT
$baud = [int]$env:RIBDIGI_COM_BAUD
$bytes = [Convert]::FromBase64String(([Console]::In.ReadToEnd()).Trim())
if ([System.IO.Ports.SerialPort]::GetPortNames() -notcontains $port) { exit 3 }
$sp = New-Object System.IO.Ports.SerialPort $port, $baud, 'None', 8, 'One'
$sp.WriteTimeout = 8000
try {
  try { $sp.Open() } catch { exit 5 }
  try { $sp.Write($bytes, 0, $bytes.Length); $sp.BaseStream.Flush() } catch { exit 7 }
} finally { if ($sp.IsOpen) { $sp.Close() } }
exit 0
`;

const SERIAL_ERRORS: Record<number, string> = {
  3: 'That COM port does not exist on this computer',
  5: 'The COM port could not be opened (in use by another program, or the printer is off)',
  7: 'The printer did not take the receipt from the COM port',
};

export function serialMessage(code: number | null): string {
  return (code !== null && SERIAL_ERRORS[code]) || 'The COM port could not be used';
}

export const sendSerial: SerialSender = (port, baud, data) =>
  new Promise((resolve, reject) => {
    const encoded = Buffer.from(SERIAL_SCRIPT, 'utf16le').toString('base64');
    const child = spawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', encoded], {
      env: { ...process.env, RIBDIGI_COM_PORT: port, RIBDIGI_COM_BAUD: String(baud) },
      windowsHide: true,
      stdio: ['pipe', 'ignore', 'ignore'],
    });
    const timer = setTimeout(() => {
      child.kill();
      reject(new PrintError('The COM port did not answer in time. Check the printer'));
    }, 20000);
    child.once('error', () => {
      clearTimeout(timer);
      reject(new PrintError('Serial printing is not available on this computer'));
    });
    child.once('close', (code) => {
      clearTimeout(timer);
      if (code === 0) resolve();
      else reject(new PrintError(serialMessage(code)));
    });
    child.stdin.on('error', () => undefined);
    child.stdin.end(data.toString('base64'));
  });
