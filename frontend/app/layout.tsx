import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Function Music Visualizer",
  description: "Transform music into mathematical functions and synchronized visualizations.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-bg text-slate-200 antialiased">{children}</body>
    </html>
  );
}
