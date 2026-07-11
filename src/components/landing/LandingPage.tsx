"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  Check,
  FileText,
  Landmark,
  Menu,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";

import {
  FlexFeesMark,
  FlexSchoolLogo,
  SchoolMark,
} from "@/components/brand";

import styles from "./landing.module.css";

const portalHref = "/portal/";

export function LandingPage() {
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    if (!menuOpen) return;

    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenuOpen(false);
    };

    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [menuOpen]);

  const closeMenu = () => setMenuOpen(false);

  return (
    <main className={styles.page} id="top">
      <header className={styles.header}>
        <div className={styles.navShell}>
          <a className={styles.brandLink} href="#top" aria-label="Flex School home">
            <FlexSchoolLogo className={styles.logo} />
          </a>

          <nav className={styles.desktopNav} aria-label="Primary navigation">
            <a href="#features">For schools</a>
            <a href="#flexfees">For parents</a>
            <a href="#flexfees">FlexFees</a>
            <a href="#cta">Pricing</a>
          </nav>

          <div className={styles.navActions}>
            <Link className={styles.signInButton} href={portalHref}>
              Sign in
            </Link>
            <Link className={styles.primaryNavButton} href={portalHref}>
              Get your school on Flex
            </Link>
          </div>

          <button
            className={styles.menuButton}
            type="button"
            aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={menuOpen}
            aria-controls="mobile-navigation"
            onClick={() => setMenuOpen((open) => !open)}
          >
            {menuOpen ? <X aria-hidden="true" /> : <Menu aria-hidden="true" />}
          </button>
        </div>

        {menuOpen ? (
          <nav
            className={styles.mobileNav}
            id="mobile-navigation"
            aria-label="Mobile navigation"
          >
            <a href="#features" onClick={closeMenu}>
              For schools
            </a>
            <a href="#flexfees" onClick={closeMenu}>
              For parents
            </a>
            <a href="#flexfees" onClick={closeMenu}>
              FlexFees
            </a>
            <a href="#cta" onClick={closeMenu}>
              Pricing
            </a>
            <div className={styles.mobileActions}>
              <Link className={styles.signInButton} href={portalHref} onClick={closeMenu}>
                Sign in
              </Link>
              <Link
                className={styles.primaryNavButton}
                href={portalHref}
                onClick={closeMenu}
              >
                Get your school on Flex
              </Link>
            </div>
          </nav>
        ) : null}
      </header>

      <section className={styles.hero} aria-labelledby="hero-title">
        <div className={styles.heroBlueGlow} aria-hidden="true" />
        <div className={styles.heroGreenGlow} aria-hidden="true" />

        <div className={styles.heroInner}>
          <div className={styles.heroCopy}>
            <div className={styles.lenderBadge}>
              <span aria-hidden="true" />
              Backed by FlexFees · Licensed lender inside
            </div>

            <h1 id="hero-title">
              Fees sorted.
              <br />
              <span>Kids in class.</span>
            </h1>

            <p className={styles.heroDescription}>
              Flex School gives every school one place to bill, collect and reconcile
              fees — and when a parent can&apos;t pay it all, FlexFees pays the school in
              full and the parent repays in instalments.
            </p>

            <div className={styles.heroActions}>
              <Link className={styles.primaryButton} href={portalHref}>
                Explore the school portal
                <ArrowRight size={17} aria-hidden="true" />
              </Link>
              <a className={styles.secondaryButton} href="#flexfees">
                See how parents can split fees
              </a>
            </div>

            <dl className={styles.stats}>
              <div>
                <dt>₦120M+</dt>
                <dd>collected monthly</dd>
              </div>
              <div>
                <dt>99.7%</dt>
                <dd>auto-reconciled</dd>
              </div>
              <div>
                <dt>0</dt>
                <dd>kids sent home over fees</dd>
              </div>
            </dl>
          </div>

          <div
            className={styles.heroVisual}
            role="img"
            aria-label="Flex School parent fee dashboard showing invoices and payment status"
          >
            <div className={`${styles.floatCard} ${styles.matchToast}`}>
              <span className={styles.successIcon}>
                <Check size={16} strokeWidth={3} aria-hidden="true" />
              </span>
              <span>
                <strong>₦210,000 matched</strong>
                <small>Adaeze N. · auto-receipted</small>
              </span>
            </div>

            <div className={`${styles.floatCard} ${styles.flexToast}`}>
              <span className={styles.flexToastIcon}>
                <FlexFeesMark size={17} color="#fff" />
              </span>
              <span>
                <strong>FlexFees approved</strong>
                <small>₦120,000 · school paid today</small>
              </span>
            </div>

            <div className={styles.phone}>
              <div className={styles.phoneSpeaker} aria-hidden="true" />
              <div className={styles.phoneScreen}>
                <div className={styles.phoneHeader}>
                  <div>
                    <span>Good morning,</span>
                    <strong>Amara Okafor</strong>
                  </div>
                  <span className={styles.avatar}>AO</span>
                </div>

                <div className={styles.phoneInvoice}>
                  <span>OUTSTANDING · SECOND TERM</span>
                  <strong>₦185,000</strong>
                  <span className={styles.phonePayButton}>Pay Chidi&apos;s fees</span>
                </div>

                <div className={styles.childCard}>
                  <span className={`${styles.childAvatar} ${styles.chidi}`}>CO</span>
                  <span className={styles.childDetails}>
                    <strong>Chidi Okafor</strong>
                    <small>JSS 2 · Blue</small>
                  </span>
                  <span className={styles.duePill}>Due 15 May</span>
                </div>

                <div className={styles.childCard}>
                  <span className={`${styles.childAvatar} ${styles.zainab}`}>ZO</span>
                  <span className={styles.childDetails}>
                    <strong>Zainab Okafor</strong>
                    <small>Primary 4 · Coral</small>
                  </span>
                  <span className={styles.paidPill}>Paid</span>
                </div>

                <div className={styles.phoneHelp}>
                  <FlexFeesMark size={18} color="#2B5CF6" />
                  <span>
                    <strong>Need more time?</strong>
                    <small>Split fees with FlexFees</small>
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className={styles.trustStrip} aria-label="Schools using Flex School">
        <span className={styles.trustLabel}>TRUSTED BY 120+ SCHOOLS</span>
        <span>Greenfield Model College</span>
        <span>Crescent Academy</span>
        <span>St. Agnes Girls&apos;</span>
        <span>Fountainhead Schools</span>
        <span>Royal Palm Int&apos;l</span>
      </section>

      <section className={styles.features} id="features" aria-labelledby="features-title">
        <div className={styles.sectionInner}>
          <p className={styles.eyebrow}>WHY SCHOOLS SWITCH</p>
          <h2 id="features-title">The bursar&apos;s office, minus the chasing</h2>

          <div className={styles.featureGrid}>
            <article className={styles.featureCard}>
              <span className={`${styles.featureIcon} ${styles.blueIcon}`}>
                <FileText size={24} strokeWidth={1.9} aria-hidden="true" />
              </span>
              <h3>One-click term billing</h3>
              <p>
                Generate every student&apos;s invoice from your fee structure in one pass —
                whole school, one class, or one child. Delivered in-app, SMS and WhatsApp.
              </p>
            </article>

            <article className={styles.featureCard}>
              <span className={`${styles.featureIcon} ${styles.greenIcon}`}>
                <RefreshCw size={24} strokeWidth={1.9} aria-hidden="true" />
              </span>
              <h3>Reconciliation that does itself</h3>
              <p>
                Every invoice gets a dedicated virtual account. Transfers, cards, USSD
                and wallets match themselves — 99.7% with zero bursar effort.
              </p>
            </article>

            <article className={`${styles.featureCard} ${styles.darkFeatureCard}`}>
              <span className={`${styles.featureIcon} ${styles.solidBlueIcon}`}>
                <FlexFeesMark size={24} color="#fff" />
              </span>
              <h3>FlexFees, built in</h3>
              <p>
                When a parent can&apos;t pay in full, FlexFees advances the balance — your
                school is settled 100% on day one, the parent repays monthly, the child
                stays in class.
              </p>
              <span className={styles.recoveredPill}>
                ₦4.12M recovered at Greenfield last term
              </span>
            </article>
          </div>
        </div>
      </section>

      <section className={styles.howItWorks} aria-labelledby="how-title">
        <div className={styles.howInner}>
          <div className={styles.howCopy}>
            <p className={styles.eyebrow}>UP AND RUNNING IN A WEEK</p>
            <h2 id="how-title">Three steps to your best collection term ever</h2>

            <ol className={styles.steps}>
              <li>
                <span className={styles.stepNumber}>1</span>
                <span>
                  <strong>Load your roster &amp; fee structure</strong>
                  <small>
                    Bulk-upload students, guardians and per-class fees. We handle KYB and
                    your settlement account.
                  </small>
                </span>
              </li>
              <li>
                <span className={styles.stepNumber}>2</span>
                <span>
                  <strong>Generate the term&apos;s invoices</strong>
                  <small>
                    Every parent gets an itemised invoice with their own payment account —
                    no more &quot;pay and pray&quot; transfers.
                  </small>
                </span>
              </li>
              <li>
                <span className={`${styles.stepNumber} ${styles.activeStep}`}>3</span>
                <span>
                  <strong>Watch money reconcile itself</strong>
                  <small>
                    Live dashboard, automatic receipts, weekly settlements — and FlexFees
                    quietly rescuing the invoices that would have gone unpaid.
                  </small>
                </span>
              </li>
            </ol>
          </div>

          <div className={styles.dashboardPreview}>
            <div className={styles.healthCard}>
              <div className={styles.healthHeading}>
                <strong>Collection health</strong>
                <span>+11% vs last term</span>
              </div>
              <div className={styles.healthValue}>
                <strong>82%</strong>
                <span>of ₦48.25M billed</span>
              </div>
              <div
                className={styles.healthBar}
                role="progressbar"
                aria-label="Collection health"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={82}
              >
                <span className={styles.directBar} />
                <span className={styles.financedBar} />
              </div>
              <div className={styles.legend}>
                <span>
                  <i className={styles.directDot} /> Paid direct
                </span>
                <span>
                  <i className={styles.financedDot} /> Via FlexFees
                </span>
              </div>
            </div>

            <div className={styles.settlementCard}>
              <span className={styles.bankIcon}>
                <Landmark size={20} aria-hidden="true" />
              </span>
              <span className={styles.settlementCopy}>
                <small>NEXT SETTLEMENT · 12 JUL</small>
                <strong>₦2.94M → Providus •••• 4471</strong>
              </span>
              <span className={styles.scheduled}>Scheduled</span>
            </div>

            <div className={styles.miniMetrics} aria-hidden="true">
              <span>
                <small>PAID DIRECT</small>
                <strong>₦35.52M</strong>
              </span>
              <span>
                <small>VIA FLEXFEES</small>
                <strong>₦4.12M</strong>
              </span>
            </div>
          </div>
        </div>
      </section>

      <section className={styles.flexFeesBand} id="flexfees" aria-labelledby="flexfees-title">
        <div className={styles.flexOrbLeft} aria-hidden="true" />
        <div className={styles.flexOrbRight} aria-hidden="true" />
        <div className={styles.flexFeesInner}>
          <div className={styles.flexFeesCopy}>
            <div className={styles.flexFeesBadge}>
              <span>
                <FlexFeesMark size={12} color="#2B5CF6" />
              </span>
              FlexFees · School Fees Advance
            </div>
            <h2 id="flexfees-title">
              No child sent home.
              <br />
              No school left waiting.
            </h2>
            <p>
              Parents split any invoice — pay part now, finance the rest over 1–4 months
              at 5%/month. The school receives 100% the same day. Everyone wins,
              especially the child.
            </p>
            <a className={styles.whiteButton} href="#split-details">
              See how fee splitting works
              <ArrowRight size={17} aria-hidden="true" />
            </a>
          </div>

          <div className={styles.splitCard} id="split-details">
            <p>CHIDI&apos;S INVOICE · ₦185,000</p>
            <div className={styles.splitRow}>
              <div className={styles.parentPays}>
                <span>PARENT PAYS NOW</span>
                <strong>₦65,000</strong>
              </div>
              <div className={styles.flexCovers}>
                <span>FLEXFEES COVERS</span>
                <strong>₦120,000</strong>
              </div>
            </div>
            <div className={styles.schoolReceives}>
              <span>
                <small>SCHOOL RECEIVES TODAY</small>
                <strong>₦185,000 · 100%</strong>
              </span>
              <i>
                <Check size={21} strokeWidth={3} aria-hidden="true" />
              </i>
            </div>
            <p className={styles.repaymentNote}>
              Parent chooses a 1–4 month plan · school is paid today
            </p>
          </div>
        </div>
      </section>

      <section className={styles.cta} id="cta" aria-labelledby="cta-title">
        <div className={styles.ctaInner}>
          <h2 id="cta-title">
            Make this the last term
            <br />
            you chase a school fee.
          </h2>
          <div className={styles.ctaActions}>
            <Link className={styles.primaryButton} href={portalHref}>
              Get your school on Flex
              <ArrowRight size={17} aria-hidden="true" />
            </Link>
            <a className={styles.secondaryButton} href="mailto:hello@flexschool.ng">
              Talk to sales
            </a>
          </div>

          <footer className={styles.footer}>
            <div className={styles.footerBrand}>
              <SchoolMark size={24} />
              <strong>Flex School</strong>
              <span>· © 2026</span>
            </div>
            <div className={styles.footerLinks}>
              <span>Terms</span>
              <span>Privacy</span>
              <span>NDPR</span>
              <span className={styles.licensed}>
                <ShieldCheck size={14} aria-hidden="true" />
                Powered by FlexFees MFB · Licensed by the CBN
              </span>
            </div>
          </footer>
        </div>
      </section>
    </main>
  );
}

export default LandingPage;
