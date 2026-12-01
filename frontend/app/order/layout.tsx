/** A company's public page: it keeps its own font, not the ERP's. */
export default function OrderLayout({ children }: { children: React.ReactNode }) {
  return <div className="public-font">{children}</div>;
}
