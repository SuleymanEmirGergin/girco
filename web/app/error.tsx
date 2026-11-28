"use client";

import { Card } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";

export default function Error({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <Card className="mx-auto mt-10 max-w-md">
      <div className="flex items-center gap-3">
        <Icon name="alert-triangle" size={20} />
        <p className="t17 font-semibold">Veriye şu an ulaşılamadı.</p>
      </div>
      <button type="button" onClick={reset} className="t14 mt-5 inline-flex items-center gap-2 rounded-full bg-accent px-5 py-2 font-semibold text-ink">
        <Icon name="refresh" size={16} />Yeniden dene
      </button>
    </Card>
  );
}
