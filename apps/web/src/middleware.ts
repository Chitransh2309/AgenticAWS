export { default } from "next-auth/middleware";

export const config = {
  matcher: ["/chat/:path*", "/connections/:path*", "/approvals/:path*", "/audit/:path*", "/settings/:path*"],
};
