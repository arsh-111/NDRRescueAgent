import Chat from "./Chat";
import Console from "./Console";

export default function App() {
  const path = window.location.pathname;
  const chat = path.match(/^\/chat\/([\w-]+)/);
  if (chat) return <Chat conversationId={chat[1]} />;
  if (path.startsWith("/console")) return <Console />;
  return (
    <main className="grid min-h-dvh place-items-center bg-ink px-6 text-white">
      <div className="max-w-lg">
        <p className="cond text-5xl font-extrabold">Dellivery rescue</p>
        <p className="mt-4 text-lg text-white/70">
          When a cash-on-delivery order fails, we message the customer in their language, agree a fix and update the
          shipment in the TMS.
        </p>
        <div className="mt-8 space-y-4">
          <a href="/console" className="block rounded-lg bg-white p-4 text-ink hover:bg-marigold-soft">
            <span className="font-semibold">Open the rescue desk</span>
            <span className="mt-0.5 block text-sm text-muted">For the NDR desk: live conversations, takeover and metrics.</span>
          </a>
          <p className="px-1 text-sm text-white/55">Customers reach their chat from the link in their delivery message.</p>
        </div>
      </div>
    </main>
  );
}
