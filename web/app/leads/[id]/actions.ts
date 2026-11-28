"use server";
import { revalidatePath } from "next/cache";
import { q } from "@/lib/db";

// The web app never talks to the sandbox. It only queues a command; the agent's gate decides and sends.
const CHANNELS = ["voice", "whatsapp", "email"];

async function push(leadId: string, kind: "take" | "release" | "message", channel: string | null, text: string | null) {
  await q(`insert into human_commands (lead_id, kind, channel, text) values ($1,$2,$3,$4)`, [leadId, kind, channel, text]);
  revalidatePath(`/leads/${leadId}`);
}

export async function takeLead(fd: FormData) {
  await push(String(fd.get("lead_id")), "take", null, null);
}

export async function releaseLead(fd: FormData) {
  await push(String(fd.get("lead_id")), "release", null, null);
}

export async function sendHumanMessage(fd: FormData) {
  const channel = String(fd.get("channel"));
  const text = String(fd.get("text") ?? "").trim();
  const leadId = String(fd.get("lead_id"));
  if (!CHANNELS.includes(channel) || !text || text.length > 2000) return;
  // only queue a message for a lead currently owned by a human
  await q(
    `insert into human_commands (lead_id, kind, channel, text)
     select $1, 'message', $2, $3 where exists (select 1 from leads where lead_id=$1 and owner='human')`,
    [leadId, channel, text],
  );
  revalidatePath(`/leads/${leadId}`);
}
