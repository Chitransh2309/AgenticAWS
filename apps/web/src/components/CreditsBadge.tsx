"use client";

import { useEffect, useState } from "react";

import { apiFetch } from "@/lib/api-client";

export default function CreditsBadge({ token }: { token?: string }) {
  const [balancePaise, setBalancePaise] = useState<number | null>(null);

  useEffect(() => {
    if (!token) return;
    apiFetch("/users/me/credits", {}, token)
      .then((data) => setBalancePaise(data.balance_paise))
      .catch(() => {});
  }, [token]);

  if (balancePaise === null) return null;

  return (
    <span
      className={`rounded px-2 py-1 text-xs ${
        balancePaise <= 0 ? "bg-red-100 text-red-700" : "bg-emerald-100 text-emerald-700"
      }`}
    >
      ₹{(balancePaise / 100).toFixed(2)} credits
    </span>
  );
}
