export default function ProtectedLoading() {
  return (
    <section className="loadingState" aria-busy="true" aria-live="polite">
      <span className="loadingBar" />
      <span className="loadingBar loadingBarShort" />
      <span className="loadingPanel" />
      <span className="srOnly">Loading live platform data…</span>
    </section>
  );
}
