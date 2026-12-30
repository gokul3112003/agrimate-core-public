import Link from 'next/link';
import { LanguageProvider } from '../i18n/LanguageContext';
import { AuthProvider } from '../lib/auth';
import AuthNav from '../components/AuthNav';
import './globals.css';
import type { Metadata, Viewport } from 'next';
import { connection } from 'next/server';

export const metadata: Metadata = {
  title: 'Agrimate - Smart Farming Platform',
  description: 'The Complete AI-Powered Smart Farming Platform',
  manifest: '/manifest.json',
  appleWebApp: {
    capable: true,
    statusBarStyle: 'default',
    title: 'Agrimate',
  },
};

export const viewport: Viewport = {
  themeColor: '#16a34a',
  width: 'device-width',
  initialScale: 1,
};

export default async function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  // Render each page per request, so src/proxy.ts's CSP nonce reaches every script (ADR-0011).
  await connection();
  return (
    <html lang="en">
      <body className="min-h-screen bg-gray-50 flex flex-col justify-between">
        <LanguageProvider>
        <AuthProvider>

          <header className="bg-green-700 shadow-md p-4 text-white">
            <div className="max-w-7xl mx-auto flex flex-wrap gap-y-2 justify-between items-center">
              <Link href="/" className="text-xl font-extrabold tracking-tight">Agrimate</Link>
              <nav className="space-x-4 text-sm font-medium">
                <Link href="/" className="hover:text-green-200">Profile Check</Link>
                <Link href="/marketplace" className="hover:text-green-200">Sell Crop</Link>
                <Link href="/inputs" className="hover:text-green-200">Buy Inputs</Link>
                <Link href="/soil-report" className="hover:text-green-200">Soil plan</Link>
              </nav>
              <AuthNav />
            </div>
          </header>

          <main className="flex-grow py-8 w-full flex align-top">
            {children}
          </main>

          <footer className="bg-white border-t p-4 text-center text-xs text-gray-500">
            <p>&copy; 2026 Agrimate. <Link href="/privacy" className="underline">Privacy notice</Link> &middot; <a href="/licences.txt" className="underline">Open-source licences</a></p>
          </footer>

        </AuthProvider>
        </LanguageProvider>
      </body>
    </html>
  );
}
