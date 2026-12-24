'use client';

/**
 * Owner console: what each package includes, per business type, and one company's exceptions.
 * Prices, billing periods and trial days are set on the Billing page.
 */
import { FormEvent, useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import PageHeader from '../../../../components/PageHeader';
import FormModal from '../../../../components/FormModal';
import { Tag } from '../../../../components/PlatformUi';
import { api } from '../../../../lib/api';
import './packages.css';

type Package = {
  code: string;
  name: string;
  description?: string;
  base_code: string;
  is_custom: boolean;
  is_active: boolean;
};

type Feature = {
  key: string;
  label: string;
  mode: 'block' | 'readonly';
  packages: Record<string, boolean>;
  defaults: Record<string, boolean>;
};

type Catalog = { industry: string; industries: string[]; packages: Package[]; features: Feature[] };

type Company = {
  id: string;
  slug: string;
  company_name: string;
  package_code?: string | null;
  status?: string;
  industry?: string | null;
};

type CompanyFeature = {
  key: string;
  label: string;
  in_package: boolean;
  allowed: boolean;
  override?: { effect: string; source: string; expires_at?: string | null; note?: string | null } | null;
};

type CompanyAccess = { package_name: string; industry: string; features: CompanyFeature[] };

const INDUSTRY_NAMES: Record<string, string> = {
  retail: 'Retail',
  restaurant: 'Restaurant',
  pharmacy: 'Pharmacy',
  wholesale: 'Wholesale',
  hotel: 'Hotel',
  fmcg: 'FMCG',
  bakery: 'Bakery',
  gym: 'Gym',
  hrm: 'HR only',
};

export default function PlatformPackagesPage() {
  const [industry, setIndustry] = useState('retail');
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [removing, setRemoving] = useState<{ pkg: Package; feature: Feature } | null>(null);
  const [newName, setNewName] = useState('');
  const [newBase, setNewBase] = useState('professional');
  const [renaming, setRenaming] = useState<Package | null>(null);
  const [rename, setRename] = useState('');
  const [companies, setCompanies] = useState<Company[]>([]);
  const [companyRef, setCompanyRef] = useState('');

  /** How many companies sit on each package (all business types), split by status. */
  const usage = useMemo(() => {
    const map: Record<string, { total: number; active: number; trial: number; grace: number; suspended: number; inIndustry: number }> = {};
    for (const c of companies) {
      const code = c.package_code || 'trial';
      const row = (map[code] ||= { total: 0, active: 0, trial: 0, grace: 0, suspended: 0, inIndustry: 0 });
      row.total += 1;
      if (c.status === 'active') row.active += 1;
      else if (c.status === 'trial') row.trial += 1;
      else if (c.status === 'grace') row.grace += 1;
      else if (c.status === 'suspended') row.suspended += 1;
      if ((c.industry || '') === industry) row.inIndustry += 1;
    }
    return map;
  }, [companies, industry]);
  const usageMax = Math.max(1, ...Object.values(usage).map((row) => row.total));
  const [access, setAccess] = useState<CompanyAccess | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await api(`/platform/package-catalog?industry=${industry}`);
      setCatalog(res.data);
    } catch (err: any) {
      setError(err.message || 'Could not load the packages');
    }
  }, [industry]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    api('/tenants')
      .then((res) => setCompanies((res.data || []).filter((c: Company) => c.slug !== 'platform')))
      .catch(() => setCompanies([]));
  }, []);

  useEffect(() => {
    setAccess(null);
    if (!companyRef) return;
    api(`/platform/tenants/${encodeURIComponent(companyRef)}/features`)
      .then((res) => setAccess(res.data))
      .catch((err: any) => setError(err.message || 'Could not load that company'));
  }, [companyRef, catalog]);

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await work();
    } catch (err: any) {
      setError(err.message || 'That change could not be saved');
    } finally {
      setBusy(false);
    }
  }

  function setFeature(pkg: Package, feature: Feature, enabled: boolean, existing?: 'keep' | 'remove_at_renewal') {
    return run(async () => {
      const res = await api(`/platform/package-catalog/packages/${pkg.code}/features`, {
        method: 'PUT',
        body: JSON.stringify({ industry, feature: feature.key, enabled, ...(existing ? { existing } : {}) }),
      });
      setCatalog(res.data);
      setRemoving(null);
      const kept = res.data?.companies_protected || 0;
      setMessage(
        `${feature.label} ${enabled ? 'added to' : 'removed from'} ${pkg.name} for ${INDUSTRY_NAMES[industry]}.` +
          (kept ? ` ${kept} compan${kept === 1 ? 'y' : 'ies'} on the package kept it.` : '')
      );
    });
  }

  function addPackage(event: FormEvent) {
    event.preventDefault();
    void run(async () => {
      await api('/platform/package-catalog/packages', {
        method: 'POST',
        body: JSON.stringify({ name: newName.trim(), base_code: newBase }),
      });
      setNewName('');
      setMessage('Package added. Give it a price on the Billing page before assigning it.');
      await load();
    });
  }

  function patchPackage(pkg: Package, body: Record<string, unknown>, done: string) {
    return run(async () => {
      await api(`/platform/package-catalog/packages/${pkg.code}`, { method: 'PATCH', body: JSON.stringify(body) });
      setRenaming(null);
      setMessage(done);
      await load();
    });
  }

  function setOverride(feature: CompanyFeature, effect: 'grant' | 'deny' | 'clear') {
    void run(async () => {
      const res = await api(`/platform/tenants/${encodeURIComponent(companyRef)}/features/${feature.key}`, {
        method: 'PUT',
        body: JSON.stringify({ effect }),
      });
      setAccess(res.data);
      setMessage(`${feature.label}: saved for this company.`);
    });
  }

  const packages = catalog?.packages || [];
  const columns = packages.filter((p) => p.is_active);

  return (
    <div className="plat pkg-admin">
      <PageHeader
        className="plat-hero"
        kicker="Software owner"
        kickerClassName="plat-kicker"
        subtitleClassName="plat-sub"
        icon="tag"
        title="Packages"
        subtitle="Every package is for one store. Choose what each one includes for each business type."
      />
      {error ? (
        <p className="login-error" role="alert">
          {error}
        </p>
      ) : null}
      {message ? (
        <p className="muted" role="status">
          {message}
        </p>
      ) : null}

      <div className="plat-panel">
        <div className="plat-panel-head">
          <h2>Packages</h2>
          <Link href="/platform/billing">Prices, periods and trial days</Link>
        </div>
        <ul className="pkg-list">
          {packages.map((pkg) => (
            <li key={pkg.code}>
              <span>
                <strong>{pkg.name}</strong>{' '}
                {pkg.is_custom ? <Tag tone="info">Added by you, based on {pkg.base_code}</Tag> : null}{' '}
                {!pkg.is_active ? <Tag tone="warn">Not on sale</Tag> : null}
              </span>
              {(() => {
                const u = usage[pkg.code];
                const total = u?.total ?? 0;
                const parts = u
                  ? [
                      u.active ? `${u.active} active` : '',
                      u.trial ? `${u.trial} trial` : '',
                      u.grace ? `${u.grace} grace` : '',
                      u.suspended ? `${u.suspended} suspended` : '',
                    ].filter(Boolean)
                  : [];
                return (
                  <span
                    className="pkg-usage"
                    title={parts.length ? parts.join(' · ') : 'No company is on this package'}
                  >
                    <span className="pkg-usage-bar" aria-hidden="true">
                      <span style={{ width: `${(total / usageMax) * 100}%` }} />
                    </span>
                    <span className="pkg-usage-text">
                      <strong>{total}</strong> {total === 1 ? 'company' : 'companies'}
                      {u && u.inIndustry > 0 ? <em> · {u.inIndustry} in {INDUSTRY_NAMES[industry] || industry}</em> : null}
                    </span>
                  </span>
                );
              })()}
              <span className="pkg-row-actions">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setRenaming(pkg);
                    setRename(pkg.name);
                  }}
                >
                  Rename
                </button>
                {pkg.is_custom ? (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      void patchPackage(
                        pkg,
                        { is_active: !pkg.is_active },
                        pkg.is_active ? 'Package taken off sale. Companies on it keep it.' : 'Package is on sale.'
                      )
                    }
                  >
                    {pkg.is_active ? 'Stop selling' : 'Sell again'}
                  </button>
                ) : null}
              </span>
            </li>
          ))}
        </ul>
        <form className="pkg-add" onSubmit={addPackage}>
          <label>
            <span>New package name</span>
            <input value={newName} onChange={(e) => setNewName(e.target.value)} minLength={2} maxLength={120} required />
          </label>
          <label>
            <span>Starts like</span>
            <select value={newBase} onChange={(e) => setNewBase(e.target.value)}>
              <option value="starter">Bronze</option>
              <option value="professional">Silver</option>
              <option value="enterprise">Gold</option>
            </select>
          </label>
          <button type="submit" disabled={busy || newName.trim().length < 2}>
            Add package
          </button>
        </form>
      </div>

      <div className="plat-panel">
        <div className="plat-panel-head">
          <h2>What each package includes</h2>
          <label className="pkg-industry">
            <span>Business type</span>
            <select value={industry} onChange={(e) => setIndustry(e.target.value)}>
              {(catalog?.industries || ['retail']).map((code) => (
                <option key={code} value={code}>
                  {INDUSTRY_NAMES[code] || code}
                </option>
              ))}
            </select>
          </label>
        </div>
        <p className="muted">
          Everything not listed here is in every package. A tick saves at once. Prices do not change.
        </p>
        <div className="plat-table-wrap">
          <table className="pkg-grid">
            <thead>
              <tr>
                <th scope="col">Feature</th>
                {columns.map((pkg) => (
                  <th scope="col" key={pkg.code}>
                    {pkg.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(catalog?.features || []).map((feature) => (
                <tr key={feature.key}>
                  <th scope="row">{feature.label}</th>
                  {columns.map((pkg) => {
                    const on = Boolean(feature.packages[pkg.code]);
                    const changed = on !== Boolean(feature.defaults[pkg.code]);
                    return (
                      <td key={pkg.code} data-label={pkg.name}>
                        <label className="pkg-tick">
                          <input
                            type="checkbox"
                            checked={on}
                            disabled={busy}
                            aria-label={`${feature.label} in ${pkg.name}`}
                            onChange={(e) => {
                              if (e.target.checked) void setFeature(pkg, feature, true);
                              else setRemoving({ pkg, feature });
                            }}
                          />
                          {changed ? <span className="pkg-changed">changed</span> : null}
                        </label>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="plat-panel">
        <div className="plat-panel-head">
          <h2>One company&apos;s exceptions</h2>
          <label className="pkg-industry">
            <span>Company</span>
            <select value={companyRef} onChange={(e) => setCompanyRef(e.target.value)}>
              <option value="">Choose a company</option>
              {companies.map((c) => (
                <option key={c.id} value={c.slug}>
                  {c.company_name}
                </option>
              ))}
            </select>
          </label>
        </div>
        {!access ? (
          <p className="muted">Give one company a feature outside its package, or switch one off.</p>
        ) : (
          <>
            <p className="muted">
              Package: <strong>{access.package_name}</strong>
            </p>
            <ul className="pkg-list">
              {access.features.map((feature) => (
                <li key={feature.key}>
                  <span>
                    <strong>{feature.label}</strong>{' '}
                    <Tag tone={feature.allowed ? 'ok' : 'none'}>{feature.allowed ? 'On' : 'Off'}</Tag>{' '}
                    {feature.override ? (
                      <Tag tone="info">
                        {feature.override.source === 'grandfathered'
                          ? 'Kept from before'
                          : feature.override.effect === 'grant'
                            ? 'Given by you'
                            : 'Switched off by you'}
                        {feature.override.expires_at ? ` until ${feature.override.expires_at.slice(0, 10)}` : ''}
                      </Tag>
                    ) : null}
                  </span>
                  <span className="pkg-row-actions">
                    {!feature.allowed ? (
                      <button type="button" disabled={busy} onClick={() => setOverride(feature, 'grant')}>
                        Give
                      </button>
                    ) : (
                      <button type="button" disabled={busy} onClick={() => setOverride(feature, 'deny')}>
                        Switch off
                      </button>
                    )}
                    {feature.override ? (
                      <button type="button" disabled={busy} onClick={() => setOverride(feature, 'clear')}>
                        Follow the package
                      </button>
                    ) : null}
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>

      {removing ? (
        <FormModal
          title={`Remove ${removing.feature.label} from ${removing.pkg.name}`}
          onClose={() => setRemoving(null)}
          busy={busy}
          headerClose
        >
          <p>What happens to {INDUSTRY_NAMES[industry]} companies already on this package?</p>
          <div className="pkg-row-actions">
            <button type="button" disabled={busy} onClick={() => void setFeature(removing.pkg, removing.feature, false, 'keep')}>
              They keep it
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void setFeature(removing.pkg, removing.feature, false, 'remove_at_renewal')}
            >
              They lose it at their renewal date
            </button>
          </div>
          <p className="muted">A company with no renewal date ahead keeps it until you switch it off for that company.</p>
        </FormModal>
      ) : null}

      {renaming ? (
        <FormModal title={`Rename ${renaming.name}`} onClose={() => setRenaming(null)} busy={busy} headerClose>
          <form
            className="pkg-add"
            onSubmit={(e) => {
              e.preventDefault();
              void patchPackage(renaming, { name: rename.trim() }, 'Package renamed.');
            }}
          >
            <label>
              <span>Name</span>
              <input value={rename} onChange={(e) => setRename(e.target.value)} minLength={2} maxLength={120} required />
            </label>
            <button type="submit" disabled={busy || rename.trim().length < 2}>
              Save name
            </button>
          </form>
        </FormModal>
      ) : null}
    </div>
  );
}
