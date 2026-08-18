import Link from "next/link";

export default function Home() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-4">
      <h1 className="text-3xl font-semibold">Agentic AWS</h1>
      <p className="text-sm text-gray-500">Chat with your AWS account through natural language.</p>
      <div className="flex gap-3">
        <Link href="/login" className="rounded bg-black px-4 py-2 text-white">
          Sign in
        </Link>
        <Link href="/register" className="rounded border px-4 py-2">
          Register
        </Link>
      </div>
    </main>
  );
}
