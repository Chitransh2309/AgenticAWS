import type { NextAuthOptions } from "next-auth";
import CredentialsProvider from "next-auth/providers/credentials";
import GoogleProvider from "next-auth/providers/google";

// Server-side calls (this file only ever runs in the Next.js server, never
// the browser) reach the backend over the Docker-internal hostname -- the
// browser's own calls go through next.config.js's same-origin rewrite
// instead, since it can't resolve "backend" as a hostname.
const INTERNAL_API_BASE_URL = process.env.INTERNAL_API_BASE_URL || "http://backend:8000";

interface BackendTokens {
  access_token: string;
  refresh_token: string;
}

async function backendLogin(email: string, password: string): Promise<BackendTokens | null> {
  const res = await fetch(`${INTERNAL_API_BASE_URL}/api/v1/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) return null;
  return res.json();
}

async function backendGoogleAuth(
  email: string,
  googleSub: string,
  fullName: string | null
): Promise<BackendTokens | null> {
  const res = await fetch(`${INTERNAL_API_BASE_URL}/api/v1/auth/google`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, google_sub: googleSub, full_name: fullName }),
  });
  if (!res.ok) return null;
  return res.json();
}

export const authOptions: NextAuthOptions = {
  providers: [
    CredentialsProvider({
      name: "Credentials",
      credentials: {
        email: { label: "Email", type: "email" },
        password: { label: "Password", type: "password" },
      },
      async authorize(credentials) {
        if (!credentials?.email || !credentials?.password) return null;
        const tokens = await backendLogin(credentials.email, credentials.password);
        if (!tokens) return null;
        return { id: credentials.email, email: credentials.email, backendTokens: tokens };
      },
    }),
    GoogleProvider({
      clientId: process.env.GOOGLE_CLIENT_ID || "",
      clientSecret: process.env.GOOGLE_CLIENT_SECRET || "",
    }),
  ],
  session: { strategy: "jwt" },
  secret: process.env.NEXTAUTH_SECRET,
  pages: { signIn: "/login" },
  callbacks: {
    // Exchanges whatever the provider verified for a backend session JWT
    // (plan §3A) -- FastAPI stays the sole issuer of the token the app
    // actually uses to call the backend, regardless of login method.
    async jwt({ token, user, account, profile }) {
      const backendTokens = (user as { backendTokens?: BackendTokens } | undefined)?.backendTokens;
      if (backendTokens) {
        token.backendAccessToken = backendTokens.access_token;
        token.backendRefreshToken = backendTokens.refresh_token;
      } else if (account?.provider === "google" && profile) {
        const googleProfile = profile as { email: string; sub: string; name?: string };
        const tokens = await backendGoogleAuth(googleProfile.email, googleProfile.sub, googleProfile.name ?? null);
        if (tokens) {
          token.backendAccessToken = tokens.access_token;
          token.backendRefreshToken = tokens.refresh_token;
        }
      }
      return token;
    },
    async session({ session, token }) {
      return { ...session, backendAccessToken: token.backendAccessToken as string | undefined };
    },
  },
};
