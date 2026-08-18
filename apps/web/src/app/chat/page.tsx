"use client";

import { useSession } from "next-auth/react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { apiFetch } from "@/lib/api-client";
import CreditsBadge from "@/components/CreditsBadge";

interface Connection {
  id: string;
  alias: string;
  status: string;
}

interface Conversation {
  id: string;
  title: string | null;
  status: string;
}

export default function ChatIndexPage() {
  const { data: session } = useSession();
  const token = (session as { backendAccessToken?: string } | null)?.backendAccessToken;
  const router = useRouter();

  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [awsAccountId, setAwsAccountId] = useState("");

  useEffect(() => {
    if (!token) return;
    apiFetch("/conversations", {}, token).then(setConversations).catch(() => {});
    apiFetch("/connections", {}, token).then(setConnections).catch(() => {});
  }, [token]);

  async function createConversation() {
    const conv = await apiFetch(
      "/conversations",
      { method: "POST", body: JSON.stringify({ aws_account_id: awsAccountId || null }) },
      token
    );
    router.push(`/chat/${conv.id}`);
  }

  return (
    <main className="mx-auto flex max-w-2xl flex-col gap-6 p-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">Conversations</h1>
        <div className="flex items-center gap-3">
          <CreditsBadge token={token} />
          <a href="/connections" className="text-sm underline">
            Connections
          </a>
        </div>
      </div>

      <div className="flex gap-2">
        <select
          className="flex-1 rounded border px-3 py-2"
          value={awsAccountId}
          onChange={(e) => setAwsAccountId(e.target.value)}
        >
          <option value="">No AWS account</option>
          {connections.map((c) => (
            <option key={c.id} value={c.id} disabled={c.status !== "verified"}>
              {c.alias} {c.status !== "verified" ? "(not verified)" : ""}
            </option>
          ))}
        </select>
        <button onClick={createConversation} className="rounded bg-black px-3 py-2 text-white">
          New chat
        </button>
      </div>

      <div className="flex flex-col gap-2">
        {conversations.map((c) => (
          <a key={c.id} href={`/chat/${c.id}`} className="rounded border px-3 py-2 hover:bg-gray-50">
            {c.title || "Untitled conversation"}
          </a>
        ))}
      </div>
    </main>
  );
}
