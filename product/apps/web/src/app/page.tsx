import { redirect } from "next/navigation";
import { DEFAULT_LANDING } from "@/lib/oidc";

export default function Home() {
  redirect(DEFAULT_LANDING);
}
