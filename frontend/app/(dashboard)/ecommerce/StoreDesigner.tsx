'use client';

/** Online store design: ready-made templates, colours and layout, with a live view of the shop. */

import { useEffect, useRef, useState } from 'react';
import { api } from '../../../lib/api';
import { STORE_DESIGN_MESSAGE, STORE_READY_MESSAGE, colourWarnings, type StoreDesign } from '../../../lib/storeDesign';
import { COLOUR_THEMES, TEMPLATES, type Look } from './storeTemplates';
import './store-designer.css';

export type SavedTemplate = { id: string; name: string; look: Look };

type ColourKey = 'primary' | 'accent' | 'background' | 'header_color' | 'card_color' | 'text_color' | 'price_color' | 'footer_color';

/** Key, label, help, and the colour shown while nothing is picked. */
const MAIN_COLOURS: [ColourKey, string, string, string][] = [
  ['primary', 'Main colour', 'Header, top of the page and footer', '#003D1F'],
  ['accent', 'Button colour', 'Add to cart and badges', '#4AB012'],
  ['background', 'Page background', 'Behind everything', '#FFFFFF'],
];

const MORE_COLOURS: [ColourKey, string, string, string][] = [
  ['header_color', 'Top bar colour', 'Shop name and menu', '#003D1F'],
  ['card_color', 'Card colour', 'Product cards and boxes', '#FFFFFF'],
  ['text_color', 'Text colour', 'Names, headings and descriptions', '#10211B'],
  ['price_color', 'Price colour', 'Product prices', '#006B2E'],
  ['footer_color', 'Footer colour', 'Bottom of every page', '#001A0E'],
];

const NO_EXTRA_COLOURS = { header_color: null, card_color: null, text_color: null, price_color: null, footer_color: null };

const CHOICES: { key: keyof Look; label: string; options: [string, string][] }[] = [
  { key: 'layout', label: 'Product layout', options: [['grid', 'Grid'], ['large', 'Large cards'], ['list', 'List']] },
  { key: 'image_shape', label: 'Product photos', options: [['square', 'Square'], ['portrait', 'Tall'], ['wide', 'Wide']] },
  { key: 'cards', label: 'Product cards', options: [['shadow', 'Shadow'], ['outline', 'Outline'], ['flat', 'Flat']] },
  { key: 'hero', label: 'Banner', options: [['full', 'Behind title'], ['split', 'Beside title'], ['plain', 'No image']] },
  { key: 'align', label: 'Title position', options: [['left', 'Left'], ['center', 'Centred']] },
  { key: 'header', label: 'Top bar', options: [['solid', 'Main colour'], ['light', 'Light']] },
  { key: 'font', label: 'Font', options: [['sans', 'Clean'], ['modern', 'Modern'], ['serif', 'Classic'], ['elegant', 'Elegant'], ['rounded', 'Friendly']] },
  { key: 'corners', label: 'Corners', options: [['round', 'Round'], ['soft', 'Soft'], ['sharp', 'Sharp']] },
];

const SWITCHES: ['show_stock' | 'show_description' | 'show_whatsapp', string][] = [
  ['show_stock', 'Stock count'],
  ['show_description', 'Descriptions'],
  ['show_whatsapp', 'WhatsApp button'],
];

const WORDS: ['headline' | 'intro', string, number, string][] = [
  ['headline', 'Headline', 80, 'Your shop name'],
  ['intro', 'Welcome text', 240, 'Your tagline'],
];

function Options({
  label,
  caption,
  value,
  options,
  onPick,
}: {
  label: string;
  caption?: string;
  value: string;
  options: [string, string][];
  onPick: (value: string) => void;
}) {
  return (
    <div className="sdz-choice" role="group" aria-label={label}>
      {caption ? <span>{caption}</span> : null}
      <div>
        {options.map(([key, text]) => (
          <button key={key} type="button" className={value === key ? 'is-on' : ''} aria-pressed={value === key} onClick={() => onPick(key)}>
            {text}
          </button>
        ))}
      </div>
    </div>
  );
}

/** A box for typing a colour code such as #0C4A6E. */
function HexBox({ label, value, onSave }: { label: string; value: string | null; onSave: (value: string) => void }) {
  return (
    <input
      key={value || ''}
      className="sdz-hex"
      defaultValue={value || ''}
      placeholder="#000000"
      maxLength={7}
      spellCheck={false}
      aria-label={`Store ${label.toLowerCase()} code`}
      onKeyDown={(e) => {
        if (e.key === 'Enter') e.currentTarget.blur();
      }}
      onBlur={(e) => {
        const typed = e.target.value.trim().replace(/^#?/, '#').toUpperCase();
        if (/^#[0-9A-F]{6}$/.test(typed)) {
          if (typed !== value) onSave(typed);
        } else {
          e.target.value = value || '';
        }
      }}
    />
  );
}

export default function StoreDesigner({
  saved,
  onTemplates,
  design,
  previewToken,
  hasPhone,
  version,
  onSaved,
}: {
  design: StoreDesign;
  saved: SavedTemplate[];
  onTemplates: (templates: SavedTemplate[]) => void;
  previewToken: string;
  hasPhone: boolean;
  /** Changes when shop details or images are saved, so the live view reloads. */
  version: string;
  onSaved: (design: StoreDesign) => void;
}) {
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [device, setDevice] = useState('phone');
  const [picking, setPicking] = useState<Partial<Record<ColourKey, string>>>({});
  const [templateName, setTemplateName] = useState('');
  const [showMore, setShowMore] = useState(() => MORE_COLOURS.some(([key]) => design[key]));
  const queue = useRef<Promise<void>>(Promise.resolve());
  const timers = useRef<Partial<Record<ColourKey, number>>>({});

  /** Saved templates go through the same queue, so they keep the look as it is on screen. */
  function changeTemplates(path: string, init: RequestInit, done: string, after?: () => void) {
    setError('');
    setNotice('');
    queue.current = queue.current.then(async () => {
      try {
        const res = await api(path, init);
        onTemplates(res.data);
        after?.();
        setNotice(done);
      } catch (err: any) {
        setError(err.message || 'Could not change your templates');
      }
    });
  }

  function keepTemplate() {
    const name = templateName.trim();
    if (!name) return;
    changeTemplates('/ecommerce/design/templates', { method: 'POST', body: JSON.stringify({ name }) }, `“${name}” saved to your templates.`, () =>
      setTemplateName(''),
    );
  }

  function apply(look: Partial<StoreDesign>, name: string) {
    (Object.keys(timers.current) as ColourKey[]).forEach(stopTimer);
    setPicking({});
    save(look, `${name} applied. Change anything below.`);
  }

  const matches = (look: Partial<StoreDesign>) =>
    (Object.keys(look) as (keyof StoreDesign)[]).every((k) => design[k] === look[k]);

  /** What is on screen, and what the server last confirmed. */
  const latest = useRef(design);
  const confirmed = useRef(design);
  const pending = useRef(0);
  latest.current = design;

  /** The change shows at once; saving happens behind it. */
  function save(patch: Partial<StoreDesign>, done = 'Design saved.') {
    setError('');
    setNotice('');
    if (!pending.current) confirmed.current = latest.current;
    pending.current += 1;
    latest.current = { ...latest.current, ...patch };
    onSaved(latest.current);
    // One save at a time, in the order clicked.
    queue.current = queue.current.then(async () => {
      let failed = '';
      try {
        const res = await api('/ecommerce/design', { method: 'PATCH', body: JSON.stringify(patch) });
        confirmed.current = res.data;
      } catch (err: any) {
        failed = err.message || 'Could not save the design';
        setError(failed);
      }
      pending.current -= 1;
      // An earlier answer must not undo a newer choice, so only the last one is put on screen.
      if (!pending.current) {
        latest.current = confirmed.current;
        onSaved(confirmed.current);
        if (!failed) setNotice(done);
      }
    });
  }

  function dropPick(key: ColourKey) {
    setPicking((current) => {
      const next = { ...current };
      delete next[key];
      return next;
    });
  }

  function stopTimer(key: ColourKey) {
    window.clearTimeout(timers.current[key]);
    delete timers.current[key];
  }

  /** The colour box reports every drag step: show each one, save once the choice settles. */
  function pickColour(key: ColourKey, value: string) {
    setPicking((current) => ({ ...current, [key]: value }));
    stopTimer(key);
    timers.current[key] = window.setTimeout(() => commitColour(key, value), 600);
  }

  function commitColour(key: ColourKey, value: string) {
    stopTimer(key);
    dropPick(key);
    if (value.toUpperCase() !== (latest.current[key] || '').toUpperCase()) save({ [key]: value.toUpperCase() }, 'Colour saved.');
  }

  // The preview is repainted in place, without reloading the shop.
  const shown: StoreDesign = { ...design, ...picking };
  const shownText = JSON.stringify(shown);
  const frame = useRef<HTMLIFrameElement>(null);
  const shownRef = useRef(shown);
  shownRef.current = shown;

  useEffect(() => {
    const send = () =>
      frame.current?.contentWindow?.postMessage({ type: STORE_DESIGN_MESSAGE, design: shownRef.current }, window.location.origin);
    send();
    // The shop asks for the design as soon as it has loaded.
    const onReady = (e: MessageEvent) => {
      if (e.origin === window.location.origin && e.source === frame.current?.contentWindow && e.data?.type === STORE_READY_MESSAGE) send();
    };
    window.addEventListener('message', onReady);
    return () => window.removeEventListener('message', onReady);
  }, [shownText]);

  const warnings = colourWarnings(shown);

  function colourRow([key, label, help, fallback]: [ColourKey, string, string, string]) {
    const warning = key === 'text_color' || key === 'price_color' ? warnings[key] : undefined;
    return (
      <div key={key} className="sdz-colour">
        <input
          type="color"
          value={picking[key] || design[key] || fallback}
          aria-label={`Store ${label.toLowerCase()}`}
          onChange={(e) => pickColour(key, e.target.value)}
          onBlur={() => {
            const value = picking[key];
            if (value) commitColour(key, value);
          }}
        />
        <span>
          <strong>{label}</strong>
          <small>{help}</small>
        </span>
        <HexBox label={label} value={design[key]} onSave={(value) => save({ [key]: value }, 'Colour saved.')} />
        {design[key] ? (
          <button
            type="button"
            aria-label={`Reset store ${label.toLowerCase()}`}
            onClick={() => {
              stopTimer(key);
              dropPick(key);
              save({ [key]: null }, 'Colour reset.');
            }}
          >
            Reset
          </button>
        ) : (
          <small>Automatic</small>
        )}
        {warning ? <p className="sdz-warn" role="status">{warning}</p> : null}
      </div>
    );
  }

  const shopUrl = `/storefront?preview_token=${encodeURIComponent(previewToken)}`;

  return (
    <section className="card sdz" aria-labelledby="ecom-design">
      <h2 id="ecom-design">Store design</h2>
      <p className="muted">How your online store looks to shoppers. Every change saves at once and shows in the preview.</p>
      {error ? <p className="list-toast err" role="alert">{error}</p> : null}
      {notice ? <p className="list-toast ok" role="status">{notice}</p> : null}
      <div className="sdz-grid">
        <div className="sdz-controls">
          <fieldset>
            <legend>1. Pick a template</legend>
            <div className="sdz-templates">
              {TEMPLATES.map((t) => {
                const on = matches(t.look);
                const main = t.look.primary || '#003D1F';
                const button = t.look.accent || '#4AB012';
                return (
                  <button
                    key={t.name}
                    type="button"
                    className={on ? 'sdz-template is-on' : 'sdz-template'}
                    aria-pressed={on}
                    aria-label={`Use the ${t.name} template`}
                    onClick={() => apply(t.look, t.name)}
                  >
                    <span className={`sdz-mini is-${t.look.layout}`} style={{ background: t.look.background || '#F2F7EC' }} aria-hidden>
                      <i style={{ background: t.look.header === 'light' ? button : main }} />
                      <i style={{ background: main }} />
                      <i style={{ background: button }} />
                      <i style={{ background: button }} />
                      <i style={{ background: button }} />
                    </span>
                    <b>{t.name}</b>
                    <small>{t.use}</small>
                  </button>
                );
              })}
            </div>
          </fieldset>

          <fieldset>
            <legend>2. Colour themes</legend>
            <p className="muted">Changes the colours only. Your layout and font stay as they are.</p>
            <div className="sdz-themes">
              {COLOUR_THEMES.map(([name, primary, accent, background]) => {
                const colours = { primary, accent, background, ...NO_EXTRA_COLOURS };
                const on = matches(colours);
                return (
                  <button
                    key={name}
                    type="button"
                    className={on ? 'sdz-theme is-on' : 'sdz-theme'}
                    aria-pressed={on}
                    aria-label={`Use the ${name} colours`}
                    onClick={() => apply(colours, name)}
                  >
                    <span aria-hidden>
                      <i style={{ background: primary }} />
                      <i style={{ background: accent }} />
                      <i style={{ background }} />
                    </span>
                    <b>{name}</b>
                  </button>
                );
              })}
            </div>
          </fieldset>

          <fieldset>
            <legend>3. Your own colours</legend>
            <p className="muted">Pick a colour, or type its code.</p>
            {MAIN_COLOURS.map(colourRow)}
            <details className="sdz-more" open={showMore} onToggle={(e) => setShowMore(e.currentTarget.open)}>
              <summary>More colours: top bar, cards, text, prices and footer</summary>
              {MORE_COLOURS.map(colourRow)}
            </details>
          </fieldset>

          <fieldset>
            <legend>4. Layout and style</legend>
            {CHOICES.map(({ key, label, options }) => (
              <Options
                key={key}
                label={label}
                caption={label}
                value={String(design[key])}
                options={options}
                onPick={(value) => save({ [key]: value } as Partial<StoreDesign>)}
              />
            ))}
            {SWITCHES.map(([key, label]) => (
              <Options
                key={key}
                label={label}
                caption={label}
                value={design[key] ? 'show' : 'hide'}
                options={[['show', 'Show'], ['hide', 'Hide']]}
                onPick={(value) => save({ [key]: value === 'show' })}
              />
            ))}
            {design.show_whatsapp && !hasPhone ? (
              <p className="muted">Add a support phone under Shop setup and save it, so the WhatsApp button can appear.</p>
            ) : null}
          </fieldset>

          <fieldset>
            <legend>5. Your words</legend>
            {WORDS.map(([key, label, max, hint]) => (
              <label key={key} className="sdz-field">
                {label}
                <input
                  key={`${key}-${design[key] || ''}`}
                  defaultValue={design[key] || ''}
                  maxLength={max}
                  placeholder={hint}
                  aria-label={`Store ${label.toLowerCase()}`}
                  onBlur={(e) => {
                    const next = e.target.value.trim() || null;
                    if (next !== design[key]) save({ [key]: next }, `${label} saved.`);
                  }}
                />
              </label>
            ))}
          </fieldset>

          <fieldset>
            <legend>6. My templates</legend>
            <p className="muted">Happy with the look? Keep its colours and layout under a name, and switch back any time.</p>
            <div className="sdz-keep">
              <input
                value={templateName}
                maxLength={40}
                placeholder="Name, for example Christmas"
                aria-label="Store template name"
                onChange={(e) => setTemplateName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') keepTemplate();
                }}
              />
              <button type="button" aria-label="Save current look as a template" disabled={!templateName.trim()} onClick={keepTemplate}>
                Save current look
              </button>
            </div>
            {saved.length ? (
              <ul className="sdz-mine">
                {saved.map((t) => (
                  <li key={t.id} className={matches(t.look) ? 'is-on' : undefined}>
                    <span aria-hidden>
                      <i style={{ background: t.look.primary || '#003D1F' }} />
                      <i style={{ background: t.look.accent || '#4AB012' }} />
                      <i style={{ background: t.look.background || '#F2F7EC' }} />
                    </span>
                    <b>{t.name}</b>
                    <button type="button" aria-label={`Use my template ${t.name}`} onClick={() => apply(t.look, t.name)}>
                      Use
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete my template ${t.name}`}
                      onClick={() => {
                        if (window.confirm(`Delete the template “${t.name}”?`)) {
                          changeTemplates(`/ecommerce/design/templates/${t.id}`, { method: 'DELETE' }, 'Template deleted.');
                        }
                      }}
                    >
                      Delete
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="muted">No saved templates yet.</p>
            )}
          </fieldset>
        </div>

        <aside className="sdz-preview" aria-label="Store preview">
          <div className="sdz-preview-bar">
            <Options label="Preview size" value={device} options={[['phone', 'Phone'], ['desktop', 'Computer']]} onPick={setDevice} />
            <a href={shopUrl} target="_blank" rel="noreferrer">Open store</a>
          </div>
          <div className={`sdz-device is-${device}`}>
            <iframe key={version} ref={frame} src={shopUrl} title="Online store preview" />
          </div>
        </aside>
      </div>
    </section>
  );
}
