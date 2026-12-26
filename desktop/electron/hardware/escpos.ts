/** ESC/POS bytes. Everything a web page can influence goes through here, so page text can never carry printer commands. */

export const INIT = Buffer.from([0x1b, 0x40]);
export const ALIGN_LEFT = Buffer.from([0x1b, 0x61, 0x00]);
/** Feed five lines, then a full cut. */
export const FEED_AND_CUT = Buffer.from([0x1b, 0x64, 0x05, 0x1d, 0x56, 0x00]);
/** Cash drawer pulse on pin 2 (ESC p 0 25 250), the same bytes the server sends for a network drawer. */
export const DRAWER_KICK = Buffer.from([0x1b, 0x70, 0x00, 0x19, 0xfa]);

export const MAX_TEXT = 12_000;

// Code page 437: the default of nearly every thermal printer. Anything else is shown as "?".
const CP437_HIGH =
  'ÇüéâäàåçêëèïîìÄÅÉæÆôöòûùÿÖÜ¢£¥₧ƒáíóúñÑªº¿⌐¬½¼¡«»░▒▓│┤╡╢╖╕╣║╗╝╜╛┐└┴┬├─┼╞╟╚╔╩╦╠═╬╧╨╤╥╙╘╒╓╫╪┘┌█▄▌▐▀αßΓπΣσµτΦΘΩδ∞φε∩≡±≥≤⌠⌡÷≈°∙·√ⁿ²■\u00a0';

export function toCp437(text: string): Buffer {
  const out: number[] = [];
  for (const ch of text) {
    const code = ch.codePointAt(0) ?? 63;
    if (code === 10 || code === 13 || (code >= 32 && code < 127)) out.push(code);
    else {
      const at = CP437_HIGH.indexOf(ch);
      out.push(at >= 0 ? 128 + at : 63);
    }
  }
  return Buffer.from(out);
}

/** Plain receipt text to printable bytes. Control characters are dropped, so text cannot send commands such as the drawer kick. */
export function receiptBytes(text: string): Buffer {
  const normal = text.replace(/\r\n/g, '\n').replace(/\n/g, '\r\n');
  const clean = Array.from(normal)
    .filter((ch) => ch === '\r' || ch === '\n' || ch >= ' ')
    .filter((ch) => ch.codePointAt(0)! !== 0x7f && !(ch.codePointAt(0)! >= 0x80 && ch.codePointAt(0)! < 0xa0))
    .join('');
  return Buffer.concat([INIT, ALIGN_LEFT, toCp437(clean), FEED_AND_CUT]);
}

export function testSlip(now: Date = new Date()): Buffer {
  const text = `RIBDIGI test print\r\nThis is not a sale.\r\n${now.toISOString().replace('T', ' ').slice(0, 19)}\r\n`;
  return Buffer.concat([INIT, Buffer.from(text, 'ascii'), FEED_AND_CUT]);
}
