"use client";

import { useSession } from "next-auth/react";
import { useParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import ApprovalInlineCard from "@/components/ApprovalInlineCard";
import CreditsBadge from "@/components/CreditsBadge";
import { apiFetch } from "@/lib/api-client";

interface DisplayMessage {
  id: string;
  role: string;
  text: string;
}

interface RawMessage {
  id: string;
  role: string;
  content: { content?: string | null; tool_calls?: unknown[]; tool_call_id?: string };
}

function toDisplayMessages(raw: RawMessage[]): DisplayMessage[] {
  // Mirrors what the live SSE flow already shows as chat bubbles: user
  // messages and final assistant text -- not the intermediate `tool` role
  // rows or assistant rows that only proposed a tool call (content: null),
  // which only ever render as the transient status line during a live turn.
  return raw
    .filter((m) => (m.role === "user" || m.role === "assistant") && typeof m.content?.content === "string")
    .map((m) => ({ id: m.id, role: m.role, text: m.content.content as string }));
}

interface PendingApproval {
  approval_id: string;
  tool_call_id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
}

export default function ChatDetailPage() {
  const { conversationId } = useParams<{ conversationId: string }>();
  const { data: session } = useSession();
  const token = (session as { backendAccessToken?: string } | null)?.backendAccessToken;

  const [messages, setMessages] = useState<DisplayMessage[]>([]);
  const [input, setInput] = useState("");
  const [streamingText, setStreamingText] = useState("");
  const [pendingApproval, setPendingApproval] = useState<PendingApproval | null>(null);
  const [statusLine, setStatusLine] = useState<string | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);

  function finishStream() {
    eventSourceRef.current?.close();
    eventSourceRef.current = null;
  }

  function connectStream() {
    if (!token || eventSourceRef.current) return;
    const es = new EventSource(
      `/api/backend/conversations/${conversationId}/stream?access_token=${encodeURIComponent(token)}`
    );
    eventSourceRef.current = es;

    es.addEventListener("token", (e: MessageEvent) => {
      const data = JSON.parse(e.data);
      setStreamingText((prev) => prev + data.delta);
    });

    es.addEventListener("tool_call_proposed", (e: MessageEvent) => {
      const data = JSON.parse(e.data);
      setStatusLine(`→ ${data.tool_name}(${JSON.stringify(data.arguments)})`);
    });

    es.addEventListener("approval_required", (e: MessageEvent) => {
      setPendingApproval(JSON.parse(e.data));
    });

    es.addEventListener("tool_result", (e: MessageEvent) => {
      const data = JSON.parse(e.data);
      setStatusLine(data.success ? "✓ tool call succeeded" : `✗ tool call failed: ${data.error}`);
      setPendingApproval(null);
    });

    // Fired by a background Celery task (e.g. waiting for a launched EC2
    // instance to reach "running") that keeps running after this turn's own
    // "done" event -- only shown live if this SSE connection happens to
    // still be open when it arrives; the underlying result is always
    // persisted on the tool_call regardless.
    es.addEventListener("job_progress", (e: MessageEvent) => {
      const data = JSON.parse(e.data);
      if (data.status === "succeeded") {
        setStatusLine("✓ instance is now running");
      } else if (data.status === "failed") {
        setStatusLine(`✗ waiting for instance failed: ${data.error}`);
      } else {
        setStatusLine("… waiting for instance to reach running");
      }
    });

    es.addEventListener("error", (e: MessageEvent) => {
      const data = e.data ? JSON.parse(e.data) : { message: "stream error" };
      setStatusLine(`Error: ${data.message}`);
      setStreamingText("");
      finishStream();
    });

    es.addEventListener("done", (e: MessageEvent) => {
      const data = JSON.parse(e.data);
      if (data.final_content) {
        setMessages((prev) => [...prev, { id: crypto.randomUUID(), role: "assistant", text: data.final_content }]);
      }
      setStreamingText("");
      finishStream();
    });
  }

  useEffect(() => {
    connectStream();
    return () => {
      eventSourceRef.current?.close();
      eventSourceRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, conversationId]);

  useEffect(() => {
    if (!token) return;
    // Messages otherwise only ever accumulate in local React state as they
    // stream in live -- reopening/refreshing this page previously started
    // from a blank slate even though the full history was sitting in the DB.
    apiFetch(`/conversations/${conversationId}/messages`, {}, token)
      .then((raw: RawMessage[]) => setMessages(toDisplayMessages(raw)))
      .catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, conversationId]);

  useEffect(() => {
    if (!token) return;
    // The approval card otherwise only ever appears from the live SSE
    // `approval_required` event -- so a page refresh or dropped/reconnected
    // stream while a tool call was awaiting approval left it with no visible
    // way to decide it. Rehydrate it here instead.
    apiFetch(`/conversations/${conversationId}/pending-approval`, {}, token)
      .then((data) => {
        if (data) setPendingApproval(data);
      })
      .catch(() => {});
  }, [token, conversationId]);

  async function sendMessage() {
    if (!input.trim() || !token) return;
    const content = input;
    setInput("");
    setMessages((prev) => [...prev, { id: crypto.randomUUID(), role: "user", text: content }]);
    setStatusLine(null);
    connectStream();
    await apiFetch(`/conversations/${conversationId}/messages`, { method: "POST", body: JSON.stringify({ content }) }, token);
  }

  async function decideApproval(approved: boolean) {
    if (!pendingApproval || !token) return;
    await apiFetch(`/approvals/${pendingApproval.approval_id}/decide`, { method: "POST", body: JSON.stringify({ approved }) }, token);
    setPendingApproval(null);
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col gap-4 p-6">
      <div className="flex items-center justify-between">
        <a href="/chat" className="text-sm underline">
          ← Conversations
        </a>
        <CreditsBadge token={token} />
      </div>

      <div className="flex flex-1 flex-col gap-3 overflow-y-auto">
        {messages.map((m) => (
          <div
            key={m.id}
            className={`max-w-[80%] rounded px-3 py-2 ${m.role === "user" ? "self-end bg-black text-white" : "self-start bg-gray-100"}`}
          >
            {m.text}
          </div>
        ))}
        {streamingText && <div className="max-w-[80%] self-start rounded bg-gray-100 px-3 py-2">{streamingText}</div>}
        {statusLine && <p className="text-xs text-gray-500">{statusLine}</p>}
        {pendingApproval && (
          <ApprovalInlineCard
            proposal={pendingApproval}
            onApprove={() => decideApproval(true)}
            onDeny={() => decideApproval(false)}
          />
        )}
      </div>

      <div className="flex gap-2">
        <input
          className="flex-1 rounded border px-3 py-2"
          placeholder="Ask about your AWS account..."
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") sendMessage();
          }}
        />
        <button onClick={sendMessage} className="rounded bg-black px-3 py-2 text-white">
          Send
        </button>
      </div>
    </main>
  );
}
