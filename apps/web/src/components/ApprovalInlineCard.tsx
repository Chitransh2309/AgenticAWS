interface Proposal {
  tool_name: string;
  arguments: Record<string, unknown>;
}

export default function ApprovalInlineCard({
  proposal,
  onApprove,
  onDeny,
}: {
  proposal: Proposal;
  onApprove: () => void;
  onDeny: () => void;
}) {
  return (
    <div className="flex w-full flex-col gap-2 self-start rounded border border-amber-300 bg-amber-50 p-3">
      <p className="text-sm font-medium">Approval required</p>
      <p className="text-sm">
        <code>{proposal.tool_name}</code>({JSON.stringify(proposal.arguments)})
      </p>
      <div className="flex gap-2">
        <button onClick={onApprove} className="rounded bg-emerald-600 px-3 py-1 text-sm text-white">
          Approve
        </button>
        <button onClick={onDeny} className="rounded bg-red-600 px-3 py-1 text-sm text-white">
          Deny
        </button>
      </div>
    </div>
  );
}
