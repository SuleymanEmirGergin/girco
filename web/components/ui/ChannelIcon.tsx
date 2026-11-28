import { Icon, WhatsAppMark } from "./Icon";

export function ChannelIcon({ channel, size = 18 }: { channel: string; size?: number }) {
  const c = channel.toLowerCase();
  if (c === "whatsapp") return <WhatsAppMark size={size} />;
  if (c === "email") return <Icon name="mail" size={size} title="E-posta" />;
  if (c === "voice" || c === "phone") return <Icon name="phone" size={size} title="Sesli arama" />;
  if (c === "ticket") return <Icon name="ticket" size={size} title="Bilet" />;
  return <Icon name="message-circle" size={size} title={channel} />;
}
