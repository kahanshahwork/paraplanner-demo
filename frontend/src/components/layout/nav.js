// The app's places, used by the bottom pill menu.
import { Archive, Gauge, GitBranch, Home, MessageSquare, PenLine, Send, Settings as Cog, ShieldCheck, SlidersHorizontal, User, UserCog, Users } from "lucide-react";

export function headersFor(role) {
  const system = [
    { to: "/backups", label: "Backups", sub: "Keep a copy of your work", icon: Archive },
    { to: "/usage", label: "Usage", sub: "What the work has used", icon: Gauge },
  ];
  if (role === "owner" || role === "team_admin") system.push({ to: "/admin", label: "Teams & users", sub: "Who can sign in", icon: UserCog });
  if (role === "owner") system.push({ to: "/settings", label: "Settings", sub: "Keys and licence", icon: Cog });
  return [
    { label: "Home", icon: Home, to: "/" },
    { label: "Work", icon: PenLine, items: [
      { to: "/drafts", label: "SoA and RoA", sub: "Write and edit advice", icon: PenLine },
      { to: "/strategy", label: "Strategy", sub: "Options and reasons", icon: GitBranch },
      { to: "/compliance", label: "Compliance", sub: "Check a document", icon: ShieldCheck },
      { to: "/chat", label: "Chat", sub: "Ask Orin about a case", icon: MessageSquare },
    ] },
    { label: "Sharing", icon: Send, to: "/sharing" },
    { label: "People", icon: Users, items: [
      { to: "/clients", label: "Clients", sub: "Households and their cases", icon: User },
      { to: "/advisors", label: "Advisors", sub: "Who you prepare advice for", icon: Users },
    ] },
    { label: "System", icon: SlidersHorizontal, items: system },
  ];
}

