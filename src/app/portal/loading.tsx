import styles from "@/components/portal/portal.module.css";

export default function PortalLoading() {
  return (
    <main className={styles.portalLoading} aria-busy="true" aria-live="polite">
      <span className={styles.portalLoadingMark} />
      <span>Loading your school workspace…</span>
    </main>
  );
}
