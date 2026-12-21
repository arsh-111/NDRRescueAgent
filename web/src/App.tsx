import Chat from "./Chat";
import Console from "./Console";

export default function App() {
  const path = window.location.pathname;
  const chat = path.match(/^\/chat\/([\w-]+)/);
  if (chat) return <Chat conversationId={chat[1]} />;
  if (path.startsWith("/console")) return <Console />;
  return (
    <main className="mx-auto max-w-xl p-10">
      <h1 className="text-2xl font-semibold">Dellivery NDR Rescue</h1>
      <p className="mt-3 text-muted">
        Customers reach their chat from the link in their delivery message. Ops: open{" "}
        <a className="text-ops underline" href="/console">
          the console
        </a>
        .
      </p>
    </main>
  );
}
