import type { Metadata } from "next";
import "./styles.css";

export const metadata: Metadata = { title: "ADLC Accelerator", description: "Intent to verified project, with human approval gates." };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
