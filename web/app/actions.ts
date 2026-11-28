"use server";
import { revalidatePath } from "next/cache";
import { q } from "@/lib/db";

export async function setPaused(fd: FormData) {
  const paused = fd.get("paused") === "true";
  await q(
    `insert into kv (key, value) values ('paused', $1::jsonb)
     on conflict (key) do update set value = excluded.value, updated_at = now()`,
    [JSON.stringify(paused)],
  );
  revalidatePath("/");
}
