"use client";

import * as Dialog from "@radix-ui/react-dialog";
import {
  Check,
  Info,
  Monitor,
  Search,
  UserRound,
  UsersRound,
  X,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import {
  generationChannels,
  generationFeeItems,
  generationStudents,
  labelForFeeClass,
} from "@/lib/portal-fixtures";
import { formatNaira } from "@/lib/format";
import {
  generationPerStudentTotal,
  generationRecipientCount,
  usePortalStore,
  type GenerateScope,
} from "@/store/portal-store";

import { Avatar, cn, StatusPill } from "./PortalUi";
import styles from "./portal.module.css";

const generationSteps = ["scope", "fees", "review"] as const;

function Radio({ selected }: { selected: boolean }) {
  return (
    <span
      className={cn(
        styles.radioCircle,
        selected && styles.radioCircleSelected,
      )}
      aria-hidden="true"
    >
      {selected ? <Check size={12} strokeWidth={3.2} /> : null}
    </span>
  );
}

function Checkbox({ checked }: { checked: boolean }) {
  return (
    <span
      className={cn(styles.checkbox, checked && styles.checkboxChecked)}
      aria-hidden="true"
    >
      {checked ? <Check size={12} strokeWidth={3.2} /> : null}
    </span>
  );
}

export function GenerateInvoicesDialog() {
  const router = useRouter();
  const timeoutRef = useRef<number | null>(null);
  const [studentQuery, setStudentQuery] = useState("");

  const open = usePortalStore((state) => state.genOpen);
  const step = usePortalStore((state) => state.genStep);
  const scope = usePortalStore((state) => state.genScope);
  const studentId = usePortalStore((state) => state.genStudentId);
  const classId = usePortalStore((state) => state.genClassId);
  const partial = usePortalStore((state) => state.genPartial);
  const generating = usePortalStore((state) => state.genGenerating);
  const feeItemIds = usePortalStore((state) => state.genFeeItemIds);
  const channelIds = usePortalStore((state) => state.genChannelIds);
  const classes = usePortalStore((state) => state.classes);
  const nameScheme = usePortalStore((state) => state.nameScheme);
  const recipientCount = usePortalStore(generationRecipientCount);
  const perStudentTotal = usePortalStore(generationPerStudentTotal);

  const close = usePortalStore((state) => state.closeGenerationModal);
  const setStep = usePortalStore((state) => state.setGenStep);
  const setScope = usePortalStore((state) => state.setGenScope);
  const setClassId = usePortalStore((state) => state.setGenClassId);
  const setStudentId = usePortalStore((state) => state.setGenStudentId);
  const togglePartial = usePortalStore((state) => state.toggleGenPartial);
  const setGenerating = usePortalStore((state) => state.setGenGenerating);
  const completeGeneration = usePortalStore(
    (state) => state.completeGeneration,
  );
  const toggleFeeItem = usePortalStore((state) => state.toggleGenFeeItem);
  const toggleChannel = usePortalStore((state) => state.toggleGenChannel);

  useEffect(
    () => () => {
      if (timeoutRef.current !== null) window.clearTimeout(timeoutRef.current);
    },
    [],
  );

  const students = useMemo(() => {
    const query = studentQuery.trim().toLowerCase();
    if (!query) return generationStudents;
    return generationStudents.filter(
      (student) =>
        student.name.toLowerCase().includes(query) ||
        student.className.toLowerCase().includes(query),
    );
  }, [studentQuery]);

  const selectedStudent =
    generationStudents.find((student) => student.id === studentId) ??
    generationStudents[0];
  const selectedClass =
    classes.find((feeClass) => feeClass.id === classId) ?? classes[0];

  const scopeLabel =
    scope === "all"
      ? "All students · 14 classes"
      : scope === "class"
        ? `${selectedClass ? labelForFeeClass(selectedClass, nameScheme) : "Class"} only · ${recipientCount} students`
        : `${selectedStudent?.name ?? "Student"} · ${selectedStudent?.className ?? ""}`;

  const totalLabel =
    scope === "all"
      ? "₦52.1M"
      : scope === "class"
        ? "₦6.2M"
        : formatNaira(selectedStudent?.fee ?? perStudentTotal);

  const setSelectedScope = (nextScope: GenerateScope) => {
    setScope(nextScope);
    if (nextScope === "class" && selectedClass) setClassId(selectedClass.id);
    if (nextScope === "student" && selectedStudent)
      setStudentId(selectedStudent.id);
  };

  const handleNext = () => {
    if (step < 2) {
      setStep((step + 1) as 1 | 2);
      return;
    }

    setGenerating(true);
    timeoutRef.current = window.setTimeout(() => {
      completeGeneration();
      timeoutRef.current = null;
    }, 1900);
  };

  const viewInvoices = () => {
    close();
    router.push("/portal/invoices");
  };

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) close();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className={styles.modalOverlay} />
        <Dialog.Content className={styles.modalContent}>
          {generating ? (
            <div className={styles.generating}>
              <Dialog.Title className="sr-only">
                Generating invoices
              </Dialog.Title>
              <Dialog.Description className="sr-only">
                Assigning invoice references and notifying parents.
              </Dialog.Description>
              <div className={styles.spinner} aria-hidden="true" />
              <div className={styles.generatingTitle}>
                Generating {recipientCount} invoices…
              </div>
              <div className={styles.generatingText}>
                Assigning references and virtual accounts, then notifying
                parents.
              </div>
            </div>
          ) : step === 3 ? (
            <div className={styles.successState}>
              <Dialog.Title className="sr-only">
                Invoices generated
              </Dialog.Title>
              <Dialog.Description className="sr-only">
                Invoice generation completed successfully.
              </Dialog.Description>
              <div className={styles.successIconWrap}>
                <span className={styles.successRing} />
                <span className={styles.successIcon}>
                  <Check size={38} strokeWidth={3} />
                </span>
              </div>
              <div className={styles.successTitle}>
                {recipientCount} {recipientCount === 1 ? "invoice" : "invoices"}{" "}
                generated
              </div>
              <div className={styles.successText}>
                Each student now has a Second Term invoice with a unique
                reference and dedicated virtual account. Parents are being
                notified across their chosen channels.
              </div>
              <div className={styles.successStats}>
                <div className={styles.successStat}>
                  <div className={styles.successStatLabel}>TOTAL BILLED</div>
                  <div className={styles.successStatValue}>{totalLabel}</div>
                </div>
                <div className={styles.successStat}>
                  <div className={styles.successStatLabel}>DELIVERED VIA</div>
                  <div className={styles.successStatValue}>
                    {channelIds.length} channels
                  </div>
                </div>
              </div>
              <div className={styles.successActions}>
                <button
                  type="button"
                  className={styles.secondaryButton}
                  onClick={close}
                >
                  Close
                </button>
                <button
                  type="button"
                  className={styles.primaryButton}
                  onClick={viewInvoices}
                >
                  View invoices
                </button>
              </div>
            </div>
          ) : (
            <>
              <header className={styles.modalHeader}>
                <div>
                  <Dialog.Title className={styles.modalTitle}>
                    Generate invoices
                  </Dialog.Title>
                  <Dialog.Description className={styles.modalDescription}>
                    Second Term · 2025/26 · Step {step + 1} of 3
                  </Dialog.Description>
                </div>
                <Dialog.Close className={styles.iconButton}>
                  <X size={15} />
                  <span className="sr-only">Close invoice generator</span>
                </Dialog.Close>
              </header>

              <div className={styles.stepBars} aria-label={`Step ${step + 1} of 3`}>
                {generationSteps.map((stepId, index) => (
                  <span
                    key={stepId}
                    className={cn(
                      styles.stepBar,
                      index <= step && styles.stepBarActive,
                    )}
                  />
                ))}
              </div>

              <div className={styles.modalBody}>
                {step === 0 ? (
                  <>
                    <div className={styles.modalSectionTitle}>
                      Who are you billing?
                    </div>
                    <div className={styles.scopeList}>
                      <button
                        type="button"
                        className={cn(
                          styles.scopeButton,
                          scope === "all" && styles.scopeButtonSelected,
                        )}
                        onClick={() => setSelectedScope("all")}
                        aria-pressed={scope === "all"}
                      >
                        <span className={styles.scopeIcon}>
                          <UsersRound size={21} strokeWidth={1.9} />
                        </span>
                        <span className={styles.scopeMain}>
                          <span className={styles.scopeTitle}>Whole school</span>
                          <span className={styles.scopeSub}>
                            308 students · 14 classes
                          </span>
                        </span>
                        <Radio selected={scope === "all"} />
                      </button>

                      <button
                        type="button"
                        className={cn(
                          styles.scopeButton,
                          scope === "class" && styles.scopeButtonSelected,
                        )}
                        onClick={() => setSelectedScope("class")}
                        aria-pressed={scope === "class"}
                      >
                        <span className={styles.scopeIcon}>
                          <Monitor size={21} strokeWidth={1.9} />
                        </span>
                        <span className={styles.scopeMain}>
                          <span className={styles.scopeTitle}>
                            Specific class
                          </span>
                          <span className={styles.scopeSub}>
                            {selectedClass
                              ? labelForFeeClass(selectedClass, nameScheme)
                              : "JSS 1"}{" "}
                            · {selectedClass?.students ?? 34} students
                          </span>
                        </span>
                        <Radio selected={scope === "class"} />
                      </button>

                      {scope === "class" ? (
                        <label>
                          <span className="sr-only">Choose a class</span>
                          <select
                            className={styles.selectField}
                            value={selectedClass?.id ?? ""}
                            onChange={(event) => setClassId(event.target.value)}
                          >
                            {classes.map((feeClass) => (
                              <option key={feeClass.id} value={feeClass.id}>
                                {labelForFeeClass(feeClass, nameScheme)} ·{" "}
                                {feeClass.students} students
                              </option>
                            ))}
                          </select>
                        </label>
                      ) : null}

                      <button
                        type="button"
                        className={cn(
                          styles.scopeButton,
                          scope === "student" && styles.scopeButtonSelected,
                        )}
                        onClick={() => setSelectedScope("student")}
                        aria-pressed={scope === "student"}
                      >
                        <span className={styles.scopeIcon}>
                          <UserRound size={21} strokeWidth={1.9} />
                        </span>
                        <span className={styles.scopeMain}>
                          <span className={styles.scopeTitle}>
                            Specific student
                          </span>
                          <span className={styles.scopeSub}>
                            Search and bill one child
                          </span>
                        </span>
                        <Radio selected={scope === "student"} />
                      </button>
                    </div>

                    {scope === "student" ? (
                      <div className={styles.studentSearch}>
                        <label className={styles.searchBox}>
                          <Search size={17} strokeWidth={1.9} />
                          <span className="sr-only">Search students</span>
                          <input
                            value={studentQuery}
                            onChange={(event) => setStudentQuery(event.target.value)}
                            placeholder="Search by student or class…"
                          />
                        </label>
                        <div className={styles.studentResults}>
                          {students.map((student) => {
                            const selected = student.id === studentId;
                            return (
                              <button
                                key={student.id}
                                type="button"
                                className={cn(
                                  styles.studentPick,
                                  selected && styles.studentPickSelected,
                                )}
                                onClick={() => setStudentId(student.id)}
                                aria-pressed={selected}
                              >
                                <Avatar
                                  initials={student.initials}
                                  color={student.avatarColor}
                                />
                                <span className={styles.scopeMain}>
                                  <span className={styles.scopeTitle}>
                                    {student.name}
                                  </span>
                                  <span className={styles.scopeSub}>
                                    {student.className}
                                  </span>
                                </span>
                                <StatusPill status={student.status} />
                                <Radio selected={selected} />
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    ) : null}

                    <div className={styles.infoNote}>
                      <Info size={16} strokeWidth={1.8} />
                      <span>
                        Students already invoiced this term are skipped
                        automatically.
                      </span>
                    </div>
                  </>
                ) : null}

                {step === 1 ? (
                  <>
                    <div className={styles.modalSectionTitle}>
                      Fee items for this term
                    </div>
                    <div className={styles.feeSub}>
                      From your Second Term fee template. Toggle what applies.
                    </div>
                    <div className={styles.feeToggleList}>
                      {generationFeeItems.map((item) => {
                        const checked = feeItemIds.includes(item.id);
                        return (
                          <button
                            key={item.id}
                            type="button"
                            className={cn(
                              styles.feeToggle,
                              !checked && styles.feeToggleOff,
                            )}
                            onClick={() => toggleFeeItem(item.id)}
                            aria-pressed={checked}
                          >
                            <Checkbox checked={checked} />
                            <span className={styles.feeToggleName}>
                              {item.name}
                            </span>
                            <span className={styles.money}>
                              {formatNaira(item.amount)}
                            </span>
                          </button>
                        );
                      })}
                      <div className={styles.modalTotal}>
                        <strong>Per-student total</strong>
                        <span className={styles.modalTotalValue}>
                          {formatNaira(perStudentTotal)}
                        </span>
                      </div>
                    </div>
                  </>
                ) : null}

                {step === 2 ? (
                  <>
                    <div className={styles.modalSectionTitle}>
                      Review &amp; send
                    </div>
                    <div className={styles.reviewCard}>
                      <div className={styles.reviewRow}>
                        <span className={styles.reviewLabel}>Recipients</span>
                        <span className={styles.reviewValue}>{scopeLabel}</span>
                      </div>
                      <div className={styles.reviewRow}>
                        <span className={styles.reviewLabel}>
                          Invoices to create
                        </span>
                        <span className={styles.reviewValue}>
                          {recipientCount}
                        </span>
                      </div>
                      <div className={styles.reviewRow}>
                        <span className={styles.reviewLabel}>Per student</span>
                        <span className={styles.reviewValue}>
                          {formatNaira(perStudentTotal)}
                        </span>
                      </div>
                      <div className={styles.reviewRow}>
                        <span className={styles.reviewLabel}>Due date</span>
                        <span className={styles.reviewValue}>15 May 2026</span>
                      </div>
                      <div className={styles.reviewRow}>
                        <strong>Total billed</strong>
                        <span
                          className={cn(
                            styles.reviewValue,
                            styles.reviewTotal,
                          )}
                        >
                          {totalLabel}
                        </span>
                      </div>
                    </div>

                    <button
                      type="button"
                      className={styles.partialButton}
                      onClick={togglePartial}
                      aria-pressed={partial}
                    >
                      <Checkbox checked={partial} />
                      <span>
                        <span className={styles.partialTitle}>
                          Allow partial payment &amp; FlexFees
                        </span>
                        <span className={styles.partialSub}>
                          Parents can pay a minimum first, then split the rest.
                        </span>
                      </span>
                    </button>

                    <div className={styles.channelLabel}>DELIVER VIA</div>
                    <div className={styles.channelsGrid}>
                      {generationChannels.map((channel) => {
                        const selected = channelIds.includes(channel.id);
                        return (
                          <button
                            key={channel.id}
                            type="button"
                            className={cn(
                              styles.channelButton,
                              selected && styles.channelButtonSelected,
                            )}
                            onClick={() => toggleChannel(channel.id)}
                            aria-pressed={selected}
                          >
                            <span className={styles.channelCheck}>
                              {selected ? (
                                <Check size={11} strokeWidth={3} />
                              ) : null}
                            </span>
                            <span>
                              <span className={styles.channelName}>
                                {channel.name}
                              </span>
                              <span className={styles.channelSub}>
                                {channel.detail}
                              </span>
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  </>
                ) : null}
              </div>

              <footer className={styles.modalFooter}>
                {step > 0 ? (
                  <button
                    type="button"
                    className={styles.secondaryButton}
                    onClick={() => setStep((step - 1) as 0 | 1)}
                  >
                    Back
                  </button>
                ) : null}
                <button
                  type="button"
                  className={styles.primaryButton}
                  onClick={handleNext}
                  disabled={
                    (scope === "student" && !studentId) ||
                    (scope === "class" && !classId) ||
                    (step === 1 && feeItemIds.length === 0) ||
                    (step === 2 && channelIds.length === 0)
                  }
                >
                  {step === 2
                    ? `Generate ${recipientCount} ${recipientCount === 1 ? "invoice" : "invoices"}`
                    : "Continue"}
                </button>
              </footer>
            </>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
