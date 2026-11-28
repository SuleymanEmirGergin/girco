"use server";
import { revalidatePath } from "next/cache";
import { q } from "@/lib/db";

// Allowed exception to "web only writes human_commands/kv": the panel worker consumes panel_queries(status='new').
export async function submitIdea(fd: FormData) {
  const idea = String(fd.get("idea") ?? "").trim();
  if (idea.length < 5 || idea.length > 1000) return;
  await q(`insert into panel_queries (idea, status) values ($1, 'new')`, [idea]);
  revalidatePath("/panel");
}
