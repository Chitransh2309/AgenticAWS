"use client";

import { useSession } from "next-auth/react";
import { useEffect, useState } from "react";

import { apiFetch } from "@/lib/api-client";

interface ApprovalRow {
  id: string;
  tool_call_id: string;
  status: string;
  decided_by: string | null;
  decided_at: string | null;
  reason: string | null;
  expires_at: string | null;
}

export default function ApprovalsPage() {
  const { data: session } = useSession();
  const token = (session as { backendAccessToken?: string } | null)?.backendAccessToken;

  const [approvals, setApprovals] = useState<ApprovalRow[]>([]);
  const [statusFilter, setStatusFilter] = useState("pending");
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    if (!token) return;
    try {
      const query = statusFilter ? `?status_filter=${statusFilter}` : "";
      const data = await apiFetch(`/approvals${query}`, {}, token);
      setApprovals(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, statusFilter]);

  async function decide(approvalId: string, approved: boolean) {
    setError(null);
    try {
      await apiFetch(`/approvals/${approvalId}/decide`, { method: "POST", body: JSON.stringify({ approved }) }, token);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <main className="mx-auto flex max-w-2xl flex-col gap-6 p-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">Approvals</h1>
        <a href="/chat" className="text-sm underline">
          Chat →
        </a>
      </div>

      <div className="flex gap-2 text-sm">
        {["pending", "approved", "denied", ""].map((s) => (
          <button
            key={s || "all"}
            onClick={() => setStatusFilter(s)}
            className={`rounded px-3 py-1 ${statusFilter === s ? "bg-black text-white" : "bg-gray-100"}`}
          >
            {s || "all"}
          </button>
        ))}
      </div>

      {error && <p className="text-sm text-red-600">{error}</p>}

      <div className="flex flex-col gap-3">
        {approvals.length === 0 && <p className="text-sm text-gray-500">No approvals found.</p>}
        {approvals.map((a) => (
          <div key={a.id} className="flex flex-col gap-2 rounded border p-4">
            <div className="flex items-center justify-between">
              <code className="text-sm">{a.tool_call_id}</code>
              <span
                className={`rounded px-2 py-1 text-xs ${
                  a.status === "approved"
                    ? "bg-emerald-100"
                    : a.status === "denied"
                      ? "bg-red-100"
                      : a.status === "expired"
                        ? "bg-gray-200"
                        : "bg-amber-100"
                }`}
              >
                {a.status}
              </span>
            </div>
            {a.expires_at && <p className="text-xs text-gray-500">Expires: {new Date(a.expires_at).toLocaleString()}</p>}
            {a.reason && <p className="text-sm text-gray-600">Reason: {a.reason}</p>}
            {a.status === "pending" && (
              <div className="flex gap-2">
                <button onClick={() => decide(a.id, true)} className="rounded bg-emerald-600 px-3 py-1 text-sm text-white">
                  Approve
                </button>
                <button onClick={() => decide(a.id, false)} className="rounded bg-red-600 px-3 py-1 text-sm text-white">
                  Deny
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    </main>
  );
}
