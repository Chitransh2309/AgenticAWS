"use client";

import { signOut, useSession } from "next-auth/react";
import { useEffect, useState } from "react";

import { apiFetch } from "@/lib/api-client";

interface CreditLedgerEntry {
  id: string;
  delta_paise: number;
  reason: string;
  balance_after_paise: number;
  created_at: string;
}

interface CreditsResponse {
  balance_paise: number;
  recent: CreditLedgerEntry[];
}

export default function SettingsPage() {
  const { data: session } = useSession();
  const token = (session as { backendAccessToken?: string } | null)?.backendAccessToken;
  const email = session?.user?.email;

  const [credits, setCredits] = useState<CreditsResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    apiFetch("/users/me/credits", {}, token)
      .then(setCredits)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, [token]);

  return (
    <main className="mx-auto flex max-w-2xl flex-col gap-6 p-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">Settings</h1>
        <a href="/chat" className="text-sm underline">
          Chat →
        </a>
      </div>

      <section className="flex flex-col gap-2 rounded border p-4">
        <h2 className="font-medium">Account</h2>
        <p className="text-sm text-gray-600">{email || "—"}</p>
        <button onClick={() => signOut()} className="w-fit rounded bg-black px-3 py-2 text-sm text-white">
          Sign out
        </button>
      </section>

      <section className="flex flex-col gap-3 rounded border p-4">
        <h2 className="font-medium">Credits</h2>
        {error && <p className="text-sm text-red-600">{error}</p>}
        {credits && (
          <>
            <p className="text-lg font-semibold">₹{(credits.balance_paise / 100).toFixed(2)}</p>
            <div className="flex flex-col gap-1">
              {credits.recent.map((entry) => (
                <div key={entry.id} className="flex items-center justify-between text-sm">
                  <span className="text-gray-500">
                    {new Date(entry.created_at).toLocaleString()} · {entry.reason}
                  </span>
                  <span className={entry.delta_paise < 0 ? "text-red-600" : "text-emerald-600"}>
                    {entry.delta_paise < 0 ? "" : "+"}
                    {(entry.delta_paise / 100).toFixed(2)}
                  </span>
                </div>
              ))}
              {credits.recent.length === 0 && <p className="text-sm text-gray-500">No ledger activity yet.</p>}
            </div>
          </>
        )}
      </section>

      <nav className="flex flex-col gap-1 rounded border p-4 text-sm">
        <a className="underline" href="/connections">
          Manage AWS connections
        </a>
        <a className="underline" href="/approvals">
          Approvals
        </a>
        <a className="underline" href="/audit">
          Audit log
        </a>
      </nav>
    </main>
  );
}
