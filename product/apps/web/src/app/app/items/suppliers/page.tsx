import { redirect } from "next/navigation";

/** Suppliers used to be a tab of Items; keep old links and bookmarks working. */
export default function OldSuppliersPage() {
  redirect("/app/suppliers");
}
