import { redirect } from "next/navigation";
import { DEFAULT_LANDING } from "@/lib/oidc";

export default function AppIndex() {
  redirect(DEFAULT_LANDING);
}
