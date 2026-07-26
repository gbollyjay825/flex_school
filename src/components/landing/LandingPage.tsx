"use client";

import Image from "next/image";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  BellRing,
  Check,
  CreditCard,
  FileText,
  Landmark,
  LayoutDashboard,
  Menu,
  ReceiptText,
  Send,
  ShieldCheck,
  X,
} from "lucide-react";

import { FlexFeesMark, SchoolMark } from "@/components/brand";
import { authLoginPath } from "@/lib/navigation";

import styles from "./landing.module.css";

const portalHref = authLoginPath("/portal");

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
          <a className={styles.brandLink} href="#top">
            <Image
              className={styles.logo}
              src="/flexschools-logo.png"
              alt="FlexSchools — Bill. Collect. Reconcile. Instantly."
              width={1412}
              height={397}
              priority
            />
          </a>

          <nav className={styles.desktopNav} aria-label="Primary navigation">
            <a href="#features">Product</a>
            <a href="#how-it-works">How it works</a>
            <a href="#why-flexschools">Why FlexSchools</a>
            <a href="#cta">Book a demo</a>
          </nav>

          <div className={styles.navActions}>
            <a className={styles.signInButton} href={portalHref}>
              Sign in
            </a>
            <a className={styles.primaryNavButton} href="#cta">Book a demo</a>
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
              Product
            </a>
            <a href="#how-it-works" onClick={closeMenu}>
              How it works
            </a>
            <a href="#why-flexschools" onClick={closeMenu}>
              Why FlexSchools
            </a>
            <a href="#cta" onClick={closeMenu}>
              Book a demo
            </a>
            <div className={styles.mobileActions}>
              <a className={styles.signInButton} href={portalHref} onClick={closeMenu}>
                Sign in
              </a>
              <a className={styles.primaryNavButton} href="#cta" onClick={closeMenu}>
                Book a demo
              </a>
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
              SCHOOL BILLING &amp; COLLECTIONS
            </div>

            <h1 id="hero-title">
              <span className={styles.heroHeadlineLine}>School Billing. Automated.</span>
              <span className={styles.heroHeadlineLine}>Payments. Simplified.</span>
              <span className={`${styles.heroHeadlineLine} ${styles.heroHeadlineAccent}`}>
                Reconciliation. Verified.
              </span>
            </h1>

            <p className={styles.heroDescription}>
              FlexSchools is an all-in-one school billing and collections platform that
              helps schools set up tuition fees, generate invoices, schedule reminders,
              offer parents flexible payment options, and reconcile provider-confirmed
              payments—all from one dashboard.
            </p>

            <div className={styles.heroActions}>
              <a className={styles.primaryButton} href="mailto:hello@flexschools.ng?subject=Book%20a%20FlexSchools%20demo">
                Book a Demo
                <ArrowRight size={17} aria-hidden="true" />
              </a>
              <a className={styles.secondaryButton} href="mailto:hello@flexschools.ng?subject=Talk%20to%20FlexSchools%20Sales">
                Talk to Sales
              </a>
            </div>

            <dl className={styles.stats}>
              <div>
                <dt>Set up fees</dt>
                <dd>tuition and every school charge</dd>
              </div>
              <div>
                <dt>Share invoices</dt>
                <dd>WhatsApp and email</dd>
              </div>
              <div>
                <dt>Track confirmed data</dt>
                <dd>payments and invoice balances</dd>
              </div>
            </dl>
          </div>

          <div
            className={styles.heroVisual}
            role="img"
            aria-label="Illustrative FlexSchools parent fee dashboard showing invoices and payment status"
          >
            <div className={`${styles.floatCard} ${styles.matchToast}`}>
              <span className={styles.successIcon}>
                <Check size={16} strokeWidth={3} aria-hidden="true" />
              </span>
              <span>
                <strong>Payment confirmed</strong>
                <small>Ledger updated · receipt ready to download</small>
              </span>
            </div>

            <div className={`${styles.floatCard} ${styles.flexToast}`}>
              <span className={styles.flexToastIcon}>
                <FlexFeesMark size={17} color="#fff" />
              </span>
              <span>
                <strong>Continue on FlexFees</strong>
                <small>Application handled by the external provider</small>
              </span>
            </div>

            <div className={styles.phone}>
              <div className={styles.phoneSpeaker} aria-hidden="true" />
              <div className={styles.phoneScreen}>
                <div className={styles.phoneHeader}>
                  <div>
                    <span>Good morning,</span>
                    <strong>Parent</strong>
                  </div>
                  <span className={styles.avatar}>P</span>
                </div>

                <div className={styles.phoneInvoice}>
                  <span>CURRENT SCHOOL INVOICE</span>
                  <strong>Balance shown securely</strong>
                  <span className={styles.phonePayButton}>Pay school fees</span>
                </div>

                <div className={styles.childCard}>
                  <span className={`${styles.childAvatar} ${styles.chidi}`}>A</span>
                  <span className={styles.childDetails}>
                    <strong>Linked learner</strong>
                    <small>Class and invoice details</small>
                  </span>
                  <span className={styles.duePill}>Outstanding</span>
                </div>

                <div className={styles.childCard}>
                  <span className={`${styles.childAvatar} ${styles.zainab}`}>B</span>
                  <span className={styles.childDetails}>
                    <strong>Linked learner</strong>
                    <small>Class and invoice details</small>
                  </span>
                  <span className={styles.paidPill}>Paid</span>
                </div>

                <div className={styles.phoneHelp}>
                  <FlexFeesMark size={18} color="#2B5CF6" />
                  <span>
                    <strong>Need more time?</strong>
                    <small>Explore FlexFees on its secure website</small>
                  </span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className={styles.trustStrip} id="why-flexschools" aria-label="Why schools love FlexSchools">
        <span className={styles.trustLabel}>WHY SCHOOLS LOVE FLEXSCHOOLS</span>
        <span>Save Hours Every Week</span>
        <span>Increase Collections</span>
        <span>Better Cash Flow</span>
        <span>Better Parent Experience</span>
        <span>Complete Visibility</span>
      </section>

      <section className={styles.features} id="features" aria-labelledby="features-title">
        <div className={styles.sectionInner}>
          <p className={styles.eyebrow}>THE BIGGEST PROBLEM WE SOLVE</p>
          <h2 id="features-title">Instant Payment Reconciliation</h2>

          <div className={styles.featureGrid}>
            <article className={styles.featureCard}>
              <span className={`${styles.featureIcon} ${styles.blueIcon}`}>
                <FileText size={24} strokeWidth={1.9} aria-hidden="true" />
              </span>
              <h3>Tuition Fee Setup</h3>
              <p>
                Configure tuition fees once and manage every payment digitally—tuition,
                transport, feeding, uniform, books, activities and custom fees.
              </p>
            </article>

            <article className={styles.featureCard}>
              <span className={`${styles.featureIcon} ${styles.greenIcon}`}>
                <Send size={24} strokeWidth={1.9} aria-hidden="true" />
              </span>
              <h3>Individual &amp; Bulk Invoice Generation</h3>
              <p>
                Generate professional invoices in seconds, whether it&apos;s one student or
                the entire school. Share instantly via WhatsApp or email.
              </p>
            </article>

            <article className={styles.featureCard}>
              <span className={`${styles.featureIcon} ${styles.blueIcon}`}>
                <BellRing size={24} strokeWidth={1.9} aria-hidden="true" />
              </span>
              <h3>Scheduled Payment Reminders</h3>
              <p>
                Staff can choose the audience and schedule due-date reminders through
                supported WhatsApp and email channels, then track delivery.
              </p>
            </article>

            <article className={styles.featureCard}>
              <span className={`${styles.featureIcon} ${styles.greenIcon}`}>
                <ReceiptText size={24} strokeWidth={1.9} aria-hidden="true" />
              </span>
              <h3>Receipt Generation &amp; Downloads</h3>
              <p>
                Staff can generate and securely download a digital receipt from a
                confirmed payment record, without treating browser input as payment proof.
              </p>
            </article>

            <article className={`${styles.featureCard} ${styles.darkFeatureCard}`}>
              <span className={`${styles.featureIcon} ${styles.solidBlueIcon}`}>
                <LayoutDashboard size={24} strokeWidth={1.9} aria-hidden="true" />
              </span>
              <h3>Instant Reconciliation Dashboard</h3>
              <p>
                Provider-confirmed payments update the dashboard. Track paid and
                outstanding invoices, partial payments, payment history and collection
                performance from the persisted ledger.
              </p>
            </article>

            <article className={styles.featureCard}>
              <span className={`${styles.featureIcon} ${styles.blueIcon}`}>
                <CreditCard size={24} strokeWidth={1.9} aria-hidden="true" />
              </span>
              <h3>Flexible Payment Options</h3>
              <p>
                Give parents secure payment options and, when they choose it, a
                privacy-safe handoff to FlexFees for a separate application subject to
                FlexFees terms.
              </p>
            </article>
          </div>
        </div>
      </section>

      <section className={styles.howItWorks} id="how-it-works" aria-labelledby="how-title">
        <div className={styles.howInner}>
          <div className={styles.howCopy}>
            <p className={styles.eyebrow}>HOW IT WORKS</p>
            <h2 id="how-title">Confirmed activity stays current.</h2>

            <ol className={styles.steps}>
              <li>
                <span className={styles.stepNumber}>1</span>
                <span>
                  <strong>Build Tuition Fees</strong>
                  <small>
                    Configure tuition and every school charge once.
                  </small>
                </span>
              </li>
              <li>
                <span className={styles.stepNumber}>2</span>
                <span>
                  <strong>Generate Invoices</strong>
                  <small>
                    Create individual or bulk invoices instantly.
                  </small>
                </span>
              </li>
              <li>
                <span className={styles.stepNumber}>3</span>
                <span>
                  <strong>Share with Parents</strong>
                  <small>
                    Send invoices via WhatsApp or email.
                  </small>
                </span>
              </li>
              <li>
                <span className={styles.stepNumber}>4</span>
                <span>
                  <strong>Get Paid</strong>
                  <small>
                    Parents pay securely or continue to an external FlexFees application.
                  </small>
                </span>
              </li>
              <li>
                <span className={`${styles.stepNumber} ${styles.activeStep}`}>5</span>
                <span>
                  <strong>Track Everything</strong>
                  <small>
                    Review confirmed payments, generate and download receipts, and keep
                    reports current from one dashboard.
                  </small>
                </span>
              </li>
            </ol>
          </div>

          <div className={styles.dashboardPreview}>
            <div className={styles.healthCard}>
              <div className={styles.healthHeading}>
                <strong>Collection health</strong>
                <span>Provider-confirmed data</span>
              </div>
              <div className={styles.healthValue}>
                <strong>Live</strong>
                <span>school-scoped dashboard</span>
              </div>
              <div className={styles.healthBar} aria-hidden="true">
                <span className={styles.directBar} />
                <span className={styles.financedBar} />
              </div>
              <div className={styles.legend}>
                <span>
                  <i className={styles.directDot} /> Paid direct
                </span>
                <span>
                  <i className={styles.financedDot} /> Awaiting payment
                </span>
              </div>
            </div>

            <div className={styles.settlementCard}>
              <span className={styles.bankIcon}>
                <Landmark size={20} aria-hidden="true" />
              </span>
              <span className={styles.settlementCopy}>
                <small>SETTLEMENT DATA</small>
                <strong>Provider-derived · read-only</strong>
              </span>
              <span className={styles.scheduled}>Verified source</span>
            </div>

            <div className={styles.miniMetrics} aria-hidden="true">
              <span>
                <small>CONFIRMED PAYMENTS</small>
                <strong>From Paystack</strong>
              </span>
              <span>
                <small>OUTSTANDING</small>
                <strong>From invoices</strong>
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
              FLEXIBLE PAYMENT OPTIONS FOR PARENTS
            </div>
            <h2 id="flexfees-title">
              Help parents pay.
              <br />
              Help schools collect.
            </h2>
            <p>
              FlexSchools can send a parent to FlexFees without putting student,
              guardian, school, invoice, amount, phone, or payment-token data in the
              destination URL.
            </p>
            <a className={styles.whiteButton} href="#handoff-details">
              How the handoff works
              <ArrowRight size={17} aria-hidden="true" />
            </a>
          </div>

          <div className={styles.splitCard} id="handoff-details">
            <p>EXTERNAL PROVIDER HANDOFF</p>
            <div className={styles.splitRow}>
              <div className={styles.parentPays}>
                <span>FLEXSCHOOLS</span>
                <strong>Records handoff only</strong>
              </div>
              <div className={styles.flexCovers}>
                <span>FLEXFEES</span>
                <strong>Application &amp; servicing</strong>
              </div>
            </div>
            <div className={styles.schoolReceives}>
              <span>
                <small>INVOICE AT HANDOFF</small>
                <strong>Status and balance stay unchanged</strong>
              </span>
              <i>
                <Check size={21} strokeWidth={3} aria-hidden="true" />
              </i>
            </div>
            <p className={styles.repaymentNote}>
              Application, eligibility, approval and servicing occur on FlexFees and
              are subject to its terms.
            </p>
          </div>
        </div>
      </section>

      <section className={styles.cta} id="cta" aria-labelledby="cta-title">
        <div className={styles.ctaInner}>
          <h2 id="cta-title">
            Stop Reconciling Payments Manually.
          </h2>
          <p className={styles.ctaDescription}>
            Automate billing, simplify collections and reconcile provider-confirmed
            payments with FlexSchools.
          </p>
          <div className={styles.ctaActions}>
            <a className={styles.primaryButton} href="mailto:hello@flexschools.ng?subject=Book%20a%20FlexSchools%20demo">
              Book a Demo
              <ArrowRight size={17} aria-hidden="true" />
            </a>
            <a className={styles.secondaryButton} href="mailto:hello@flexschools.ng?subject=Talk%20to%20FlexSchools%20Sales">
              Talk to Sales
            </a>
          </div>

          <footer className={styles.footer}>
            <div className={styles.footerBrand}>
              <SchoolMark size={24} />
              <strong>FlexSchools</strong>
              <span>· © 2026</span>
            </div>
            <div className={styles.footerLinks}>
              <span>Terms</span>
              <span>Privacy</span>
              <span>NDPR</span>
              <span className={styles.licensed}>
                <ShieldCheck size={14} aria-hidden="true" />
                FlexFees applications are handled externally, subject to its terms
              </span>
            </div>
          </footer>
        </div>
      </section>
    </main>
  );
}

export default LandingPage;
