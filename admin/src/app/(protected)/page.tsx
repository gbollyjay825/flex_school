import type { Metadata } from "next";
import Link from "next/link";
import {
  ArrowRight,
  Building2,
  CheckCircle2,
  CircleAlert,
  Clock3,
  Mail,
  PlugZap,
  UsersRound,
} from "lucide-react";
import { PageHeader, StatusBadge, TextLink } from "@/components/ui";
import { getAdminApi } from "@/lib/api";
import { hasPermission } from "@/lib/auth/permissions";
import { requirePermission } from "@/lib/auth/session";
import { formatDateTime } from "@/lib/format";

export const metadata: Metadata = { title: "Overview" };

export default async function OverviewPage() {
  const viewer = await requirePermission("platform.dashboard.read");
  const api = await getAdminApi();
  const [snapshot, readiness] = await Promise.all([
    api.getDashboard(),
    hasPermission(viewer.permissions, "platform.providers.read")
      ? api.getProviderReadiness()
      : Promise.resolve(null),
  ]);

  const metrics = [
    { label: "Active schools", value: snapshot.activeSchools, note: `${snapshot.onboardingSchoolsCount} onboarding`, icon: Building2 },
    { label: "Platform users", value: snapshot.totalUsers, note: "Directory total", icon: UsersRound },
    { label: "Pending invites", value: snapshot.pendingInvites, note: "Needs follow-up", icon: Mail },
    { label: "Flagged events", value: snapshot.flaggedEvents, note: "Past 24 hours", icon: CircleAlert },
  ];

  return (
    <>
      <PageHeader
        eyebrow="Platform overview"
        title={`Good morning, ${viewer.name.split(" ")[0]}.`}
        description="Live platform metrics, provider configuration and recent audited activity."
        actions={<span className="asOf"><Clock3 size={14} /> Updated {formatDateTime(snapshot.generatedAt)}</span>}
      />
      <section className="metricLedger" aria-label="Platform metrics">
        {metrics.map((metric, index) => {
          const Icon = metric.icon;
          return (
            <article className="metricCell" key={metric.label}>
              <div className="metricIndex">0{index + 1}</div>
              <Icon size={18} strokeWidth={1.7} />
              <strong>{metric.value}</strong>
              <span>{metric.label}</span>
              <small>{metric.note}</small>
            </article>
          );
        })}
      </section>
      {readiness && (
        <section className="paperPanel providerPanel" aria-labelledby="provider-readiness-heading">
          <div className="panelHeading">
            <div>
              <p className="eyebrow">Activation inventory</p>
              <h2 id="provider-readiness-heading">Integration configuration</h2>
            </div>
            <StatusBadge value={readiness.configurationReady ? "configured" : "attention"} />
          </div>
          <p className="panelNote">
            This view validates configuration only. Provider reachability is verified by the
            gated production probe during activation.
          </p>
          <div className="providerGrid">
            {readiness.providers.map((provider) => (
              <article className="providerCard" key={provider.provider}>
                {provider.configurationReady
                  ? <CheckCircle2 aria-hidden="true" size={18} />
                  : <PlugZap aria-hidden="true" size={18} />}
                <div>
                  <strong>{provider.provider}</strong>
                  <small>{provider.mode} · {provider.reason}</small>
                </div>
                <StatusBadge value={provider.configurationReady ? "configured" : "not configured"} />
              </article>
            ))}
          </div>
        </section>
      )}
      <div className="dashboardGrid">
        <section className="paperPanel dashboardAudit">
          <div className="panelHeading">
            <div><p className="eyebrow">Activity register</p><h2>Recent platform changes</h2></div>
            <TextLink href="/audit">Full history</TextLink>
          </div>
          <div className="activityList">
            {snapshot.recentAudit.map((event) => (
              <div className="activityRow" key={event.id}>
                <span className={`activityMark activityMark-${event.outcome}`} />
                <div className="activityCopy">
                  <strong>{event.action.replaceAll(".", " ")}</strong>
                  <span>{event.resourceLabel} · {event.actorName}</span>
                </div>
                <time>{formatDateTime(event.occurredAt)}</time>
                <StatusBadge value={event.outcome} />
              </div>
            ))}
            {snapshot.recentAudit.length === 0 && <p className="noResults">No recent platform events.</p>}
          </div>
        </section>
        <aside className="paperPanel onboardingPanel">
          <div className="panelHeading">
            <div><p className="eyebrow">Operations queue</p><h2>Onboarding</h2></div>
            <span className="countStamp">{snapshot.onboardingSchools.length}</span>
          </div>
          {snapshot.onboardingSchools.length > 0 ? (
            <>
              <div className="onboardingList">
                {snapshot.onboardingSchools.map((school, index) => (
                  <Link href={`/schools/${school.id}`} className="onboardingItem" key={school.id}>
                    <span className="numberStamp">{String(index + 1).padStart(2, "0")}</span>
                    <span>
                      <strong>{school.name}</strong>
                      <small>{school.location ?? "Location unavailable"} · {school.plan || "Plan unavailable"}</small>
                    </span>
                    <ArrowRight size={15} />
                  </Link>
                ))}
              </div>
              <div className="queueNote">
                <p>Open each record to verify onboarding and payment-account prerequisites before activation.</p>
              </div>
            </>
          ) : <p className="noResults">No schools are currently onboarding.</p>}
        </aside>
      </div>
    </>
  );
}
