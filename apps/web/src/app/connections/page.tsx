"use client";

import { useSession } from "next-auth/react";
import { type FormEvent, useEffect, useState } from "react";

import { apiFetch } from "@/lib/api-client";

interface Connection {
  id: string;
  alias: string;
  aws_account_id: string | null;
  region_default: string;
  status: string;
  created_via: string;
  last_verified_at: string | null;
  last_error: string | null;
}

interface CreatedConnection {
  id: string;
  external_id: string;
  cfn_launch_url: string;
  manual_arn_note: string;
}

export default function ConnectionsPage() {
  const { data: session } = useSession();
  const token = (session as { backendAccessToken?: string } | null)?.backendAccessToken;

  const [connections, setConnections] = useState<Connection[]>([]);
  const [alias, setAlias] = useState("");
  const [region, setRegion] = useState("us-east-1");
  const [created, setCreated] = useState<CreatedConnection | null>(null);
  const [roleArnInputs, setRoleArnInputs] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    if (!token) return;
    const data = await apiFetch("/connections", {}, token);
    setConnections(data);
  }

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const result = await apiFetch(
        "/connections",
        { method: "POST", body: JSON.stringify({ alias, region_default: region }) },
        token
      );
      setCreated(result);
      setAlias("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleVerify(connectionId: string) {
    setError(null);
    try {
      await apiFetch(
        `/connections/${connectionId}/verify`,
        { method: "POST", body: JSON.stringify({ role_arn: roleArnInputs[connectionId] || "" }) },
        token
      );
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <main className="mx-auto flex max-w-2xl flex-col gap-6 p-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">AWS Connections</h1>
        <a href="/chat" className="text-sm underline">
          Chat →
        </a>
      </div>

      <form onSubmit={handleCreate} className="flex flex-col gap-3 rounded border p-4">
        <h2 className="font-medium">New connection</h2>
        <input
          className="rounded border px-3 py-2"
          placeholder="Alias (e.g. sandbox)"
          value={alias}
          onChange={(e) => setAlias(e.target.value)}
          required
        />
        <input className="rounded border px-3 py-2" placeholder="Region" value={region} onChange={(e) => setRegion(e.target.value)} />
        <button type="submit" className="w-fit rounded bg-black px-3 py-2 text-white">
          Create connection
        </button>
      </form>

      {created && (
        <div className="flex flex-col gap-2 rounded border bg-amber-50 p-4 text-sm">
          <p>
            Launch this CloudFormation stack in your AWS account, or deploy{" "}
            <code>infra/cloudformation/iam-role-template.yaml</code> yourself:
          </p>
          <a className="break-all underline" href={created.cfn_launch_url} target="_blank" rel="noreferrer">
            {created.cfn_launch_url}
          </a>
          <p>
            <strong>External ID:</strong> {created.external_id}
          </p>
          <p>{created.manual_arn_note}</p>
        </div>
      )}

      {error && <p className="text-sm text-red-600">{error}</p>}

      <div className="flex flex-col gap-4">
        {connections.map((c) => (
          <div key={c.id} className="flex flex-col gap-2 rounded border p-4">
            <div className="flex items-center justify-between">
              <span className="font-medium">{c.alias}</span>
              <span
                className={`rounded px-2 py-1 text-xs ${
                  c.status === "verified" ? "bg-emerald-100" : c.status === "error" ? "bg-red-100" : "bg-amber-100"
                }`}
              >
                {c.status}
              </span>
            </div>
            <p className="text-sm text-gray-500">
              Region: {c.region_default}
              {c.aws_account_id ? ` · Account: ${c.aws_account_id}` : ""}
            </p>
            {c.last_error && <p className="text-sm text-red-600">{c.last_error}</p>}
            {c.status !== "verified" && (
              <div className="flex gap-2">
                <input
                  className="flex-1 rounded border px-3 py-2"
                  placeholder="Paste Role ARN"
                  value={roleArnInputs[c.id] || ""}
                  onChange={(e) => setRoleArnInputs({ ...roleArnInputs, [c.id]: e.target.value })}
                />
                <button onClick={() => handleVerify(c.id)} className="rounded bg-black px-3 py-2 text-white">
                  Verify
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    </main>
  );
}
