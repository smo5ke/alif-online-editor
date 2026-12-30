import type { Metadata } from "next";
import "@fontsource/tajawal/400.css";
import "@fontsource/tajawal/500.css";
import "@fontsource/tajawal/700.css";
import "@fontsource/noto-kufi-arabic/400.css";
import "@fontsource/noto-kufi-arabic/500.css";
import "@fontsource/noto-kufi-arabic/700.css";
import "./globals.css";
import "@xyflow/react/dist/style.css";

export const metadata: Metadata = {
  title: "منصة ألف 5.4.0 التفاعلية - الإصدار المرئي الاحترافي",
  description: "محرر لغة ألف التفاعلي",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="ar"
      dir="rtl"
      className="antialiased w-full h-full overflow-hidden"
    >
      <body className="w-full h-full overflow-hidden font-tajawal bg-slate-900 text-slate-200">{children}</body>
    </html>
  );
}
