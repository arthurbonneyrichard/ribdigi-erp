'use client';

import { useEffect, useState } from 'react';
import { parseSaved, storageKey, withSaved, without, type FilterValues, type SavedFilter } from '../lib/savedFilters';

/**
 * "Saved filters" for one table. `scope` names the table, `values` is what is filtered now
 * (strings only), and `onApply` receives a saved set. Kept on this device for this company.
 */
export default function SavedFilters({
  scope,
  values,
  onApply,
}: {
  scope: string;
  values: FilterValues;
  onApply: (values: FilterValues) => void;
}) {
  const [list, setList] = useState<SavedFilter[]>([]);
  const [picked, setPicked] = useState('');
  const [name, setName] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  // On a phone the filter tools start folded away so the main action stays near the top.
  const [folded, setFolded] = useState(false);
  const key = () => storageKey(typeof window !== 'undefined' ? localStorage.getItem('tenant') || '' : '', scope);

  useEffect(() => {
    setList(parseSaved(localStorage.getItem(key())));
    setFolded(window.matchMedia('(max-width: 600px)').matches);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scope]);

  function persist(next: SavedFilter[]) {
    localStorage.setItem(key(), JSON.stringify(next));
    setList(next);
  }

  function save() {
    try {
      const next = withSaved(list, name, values);
      persist(next);
      setPicked(name.trim());
      setName('');
      setSaving(false);
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save');
    }
  }

  if (folded) {
    return (
      <button type="button" className="saved-filters-toggle" aria-label="Show saved filters" onClick={() => setFolded(false)}>
        Saved filters{list.length ? ` (${list.length})` : ''} ▾
      </button>
    );
  }

  return (
    <div className="saved-filters" style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
      <select
        value={picked}
        aria-label="Saved filters"
        onChange={(e) => {
          const f = list.find((x) => x.name === e.target.value);
          setPicked(e.target.value);
          if (f) onApply(f.values);
        }}
      >
        <option value="">Saved filters</option>
        {list.map((f) => (
          <option key={f.name} value={f.name}>{f.name}</option>
        ))}
      </select>
      {picked ? (
        <button type="button" onClick={() => { persist(without(list, picked)); setPicked(''); }} aria-label={`Delete saved filter ${picked}`}>
          Delete
        </button>
      ) : null}
      {saving ? (
        <>
          <input
            value={name}
            autoFocus
            maxLength={40}
            placeholder="Name this filter"
            aria-label="Saved filter name"
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') save(); }}
          />
          <button type="button" onClick={save} aria-label="Save this filter">Save</button>
          <button type="button" onClick={() => { setSaving(false); setError(''); }} aria-label="Cancel saving filter">Cancel</button>
        </>
      ) : (
        <button type="button" onClick={() => setSaving(true)} aria-label="Save current filter">Save this filter</button>
      )}
      {error ? <span role="alert" style={{ color: 'var(--danger)' }}>{error}</span> : null}
    </div>
  );
}
