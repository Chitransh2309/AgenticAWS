"use client";

import { useSession } from "next-auth/react";
import { useEffect, useState } from "react";

import { apiFetch } from "@/lib/api-client";

interface AuditLogRow {
  id: string;
  aws_account_id: string | null;
  tool_call_id: string | null;
  phase: string;
  tool_name: string | null;
  result_summary: string | null;
  created_at: string;
}

const PHASE_COLORS: Record<string, string> = {
  requested: "bg-amber-100",
  approved: "bg-emerald-100",
  denied: "bg-red-100",
  executed: "bg-emerald-100",
  failed: "bg-red-100",
};

export default function AuditPage() {
  const { data: session } = useSession();
  const token = (session as { backendAccessToken?: string } | null)?.backendAccessToken;

  const [logs, setLogs] = useState<AuditLogRow[]>([]);
  const [toolName, setToolName] = useState("");
  const [phase, setPhase] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    if (!token) return;
    try {
      const params = new URLSearchParams();
      if (toolName) params.set("tool_name", toolName);
      if (phase) params.set("phase", phase);
      const query = params.toString() ? `?${params.toString()}` : "";
      const data = await apiFetch(`/audit-logs${query}`, {}, token);
      setLogs(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  return (
    <main className="mx-auto flex max-w-4xl flex-col gap-6 p-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">Audit Log</h1>
        <a href="/chat" className="text-sm underline">
          Chat →
        </a>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          refresh();
        }}
        className="flex gap-2"
      >
        <input
          className="rounded border px-3 py-2 text-sm"
          placeholder="Filter by tool name"
          value={toolName}
          onChange={(e) => setToolName(e.target.value)}
        />
        <select className="rounded border px-3 py-2 text-sm" value={phase} onChange={(e) => setPhase(e.target.value)}>
          <option value="">All phases</option>
          <option value="requested">requested</option>
          <option value="approved">approved</option>
          <option value="denied">denied</option>
          <option value="executed">executed</option>
          <option value="failed">failed</option>
        </select>
        <button type="submit" className="rounded bg-black px-3 py-2 text-sm text-white">
          Filter
        </button>
      </form>

      {error && <p className="text-sm text-red-600">{error}</p>}

      <div className="overflow-x-auto rounded border">
        <table className="w-full text-left text-sm">
          <thead className="bg-gray-50">
            <tr>
              <th className="p-2">Time</th>
              <th className="p-2">Phase</th>
              <th className="p-2">Tool</th>
              <th className="p-2">Result</th>
            </tr>
          </thead>
          <tbody>
            {logs.map((log) => (
              <tr key={log.id} className="border-t">
                <td className="p-2 text-gray-500">{new Date(log.created_at).toLocaleString()}</td>
                <td className="p-2">
                  <span className={`rounded px-2 py-1 text-xs ${PHASE_COLORS[log.phase] || "bg-gray-100"}`}>{log.phase}</span>
                </td>
                <td className="p-2">
                  <code>{log.tool_name || "—"}</code>
                </td>
                <td className="p-2 text-gray-600">{log.result_summary || "—"}</td>
              </tr>
            ))}
            {logs.length === 0 && (
              <tr>
                <td className="p-4 text-center text-gray-500" colSpan={4}>
                  No audit log entries found.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </main>
  );
}
