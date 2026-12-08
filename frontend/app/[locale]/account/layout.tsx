import { CspGuard } from "../_ui/csp-guard";

export default function AccountLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <CspGuard />
      {children}
    </>
  );
}
