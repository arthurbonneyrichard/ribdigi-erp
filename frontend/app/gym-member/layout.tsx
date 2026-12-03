export const metadata = {
  title: 'My gym',
  robots: { index: false, follow: false },
};

export default function GymMemberLayout({ children }: { children: React.ReactNode }) {
  return <div className="public-font">{children}</div>;
}
