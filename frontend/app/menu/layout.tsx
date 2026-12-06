/** A company's public page: it keeps its own font, not the ERP's. */
export default function MenuLayout({ children }: { children: React.ReactNode }) {
  return <div className="public-font">{children}</div>;
}
