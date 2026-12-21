// Placeholder. Next session: /chat/:conversationId (customer chat) and /console (ops console).
export default function App() {
  const path = window.location.pathname;
  const surface = path.startsWith("/chat/") ? "Customer chat" : path.startsWith("/console") ? "Ops console" : "Home";
  return (
    <main className="min-h-screen bg-slate-50 p-8 text-slate-900">
      <h1 className="text-2xl font-semibold">Dellivery NDR Rescue</h1>
      <p className="mt-2 text-slate-600">{surface}: coming soon.</p>
    </main>
  );
}
