"use client";

import * as Switch from "@radix-ui/react-switch";
import { zodResolver } from "@hookform/resolvers/zod";
import { Check, Pencil, Plus, Trash2, X } from "lucide-react";
import { useForm } from "react-hook-form";
import { useState } from "react";
import { z } from "zod";

import { cn } from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import {
  labelForFeeClass,
  totalForFeeClass,
  type FeeItem,
} from "@/lib/portal-fixtures";
import { formatNaira } from "@/lib/format";
import { usePortalStore } from "@/store/portal-store";

const feeItemSchema = z.object({
  name: z.string().trim().min(2, "Enter a fee item name").max(80),
  amount: z
    .number("Enter a valid amount")
    .finite()
    .min(0, "Amount cannot be negative")
    .max(100_000_000, "Amount is too large"),
});

type FeeItemFormData = z.infer<typeof feeItemSchema>;

function RuleSwitch({
  checked,
  onCheckedChange,
  label,
}: {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  label: string;
}) {
  return (
    <Switch.Root
      className={styles.switchRoot}
      checked={checked}
      onCheckedChange={onCheckedChange}
      aria-label={label}
    >
      <Switch.Thumb className={styles.switchThumb} />
    </Switch.Root>
  );
}

export default function FeesPage() {
  const classes = usePortalStore((state) => state.classes);
  const scheme = usePortalStore((state) => state.nameScheme);
  const selectedClassId = usePortalStore((state) => state.selectedClassId);
  const rules = usePortalStore((state) => state.paymentRules);
  const setScheme = usePortalStore((state) => state.setNameScheme);
  const selectClass = usePortalStore((state) => state.selectClass);
  const addClass = usePortalStore((state) => state.addClass);
  const removeClass = usePortalStore((state) => state.removeClass);
  const addFeeItem = usePortalStore((state) => state.addFeeItem);
  const updateFeeItem = usePortalStore((state) => state.updateFeeItem);
  const removeFeeItem = usePortalStore((state) => state.removeFeeItem);
  const setPaymentRule = usePortalStore((state) => state.setPaymentRule);

  const [editingItemId, setEditingItemId] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<FeeItemFormData>({
    resolver: zodResolver(feeItemSchema),
    defaultValues: { name: "", amount: 0 },
  });

  const selectedClass =
    classes.find((feeClass) => feeClass.id === selectedClassId) ?? classes[0];

  const startEditing = (item: FeeItem) => {
    setEditingItemId(item.id);
    reset({ name: item.name, amount: item.amount });
  };

  const saveItem = (values: FeeItemFormData) => {
    if (!selectedClass || !editingItemId) return;
    updateFeeItem(selectedClass.id, editingItemId, {
      name: values.name,
      amount: values.amount,
    });
    setEditingItemId(null);
  };

  const handleAddItem = () => {
    if (!selectedClass) return;
    const itemId = addFeeItem(selectedClass.id);
    setEditingItemId(itemId);
    reset({ name: "New fee item", amount: 0 });
  };

  return (
    <div className={styles.feesLayout}>
      <aside className={styles.feesSidebar} aria-label="Class fee templates">
        <section className={styles.namingCard}>
          <div className={styles.eyebrow}>Class naming</div>
          <div className={styles.segment}>
            <button
              type="button"
              className={cn(
                styles.segmentButton,
                scheme === "ng" && styles.segmentButtonActive,
              )}
              onClick={() => setScheme("ng")}
              aria-pressed={scheme === "ng"}
            >
              Primary · JSS · SSS
            </button>
            <button
              type="button"
              className={cn(
                styles.segmentButton,
                scheme === "yr" && styles.segmentButtonActive,
              )}
              onClick={() => setScheme("yr")}
              aria-pressed={scheme === "yr"}
            >
              Year 1–12
            </button>
          </div>
          <div className={styles.helpText}>
            Global setting — renames classes across invoices, the parent app
            and reports.
          </div>
        </section>

        <div className={cn(styles.eyebrow, styles.feesSectionLabel)}>
          Fee structure by class
        </div>

        {classes.map((feeClass) => {
          const active = feeClass.id === selectedClass?.id;
          return (
            <div
              key={feeClass.id}
              className={cn(
                styles.classButton,
                active && styles.classButtonActive,
              )}
            >
              <button
                type="button"
                className={styles.classPicker}
                onClick={() => selectClass(feeClass.id)}
                aria-pressed={active}
              >
                <span>
                  <span className={styles.className}>
                    {labelForFeeClass(feeClass, scheme)}
                  </span>
                  <span className={styles.classStudents}>
                    {feeClass.students} students
                  </span>
                </span>
                <span className={styles.classTotal}>
                  {formatNaira(totalForFeeClass(feeClass))}
                </span>
              </button>
              <button
                type="button"
                className={styles.removeClassButton}
                onClick={() => removeClass(feeClass.id)}
                aria-label={`Remove ${labelForFeeClass(feeClass, scheme)}`}
              >
                <X size={11} strokeWidth={2.6} />
              </button>
            </div>
          );
        })}

        <button
          type="button"
          className={styles.addClassButton}
          onClick={addClass}
        >
          + Add a class
        </button>
      </aside>

      <div className={styles.feesMain}>
        {selectedClass ? (
          <section className={cn(styles.card, styles.feeTemplate)}>
            <header className={styles.feeHeader}>
              <div>
                <div className={styles.feeTitle}>
                  {labelForFeeClass(selectedClass, scheme)} · Second Term
                </div>
                <div className={styles.feeSub}>
                  Applies to every student billed in this class
                </div>
              </div>
              <button
                type="button"
                className={styles.secondaryButton}
                onClick={handleAddItem}
              >
                <Plus size={14} />
                Add fee item
              </button>
            </header>

            {selectedClass.items.map((item) => (
              <div className={styles.feeRow} key={item.id}>
                <span className={styles.feeBullet} />
                {editingItemId === item.id ? (
                  <>
                    <div className={styles.editFields}>
                      <label>
                        <span className="sr-only">Fee item name</span>
                        <input
                          className={styles.fieldInput}
                          {...register("name")}
                          aria-invalid={Boolean(errors.name)}
                          autoFocus
                        />
                      </label>
                      <label>
                        <span className="sr-only">Fee item amount</span>
                        <input
                          className={styles.fieldInput}
                          type="number"
                          min="0"
                          step="1000"
                          {...register("amount", { valueAsNumber: true })}
                          aria-invalid={Boolean(errors.amount)}
                        />
                      </label>
                      {errors.name || errors.amount ? (
                        <span className={styles.formError} role="alert">
                          {errors.name?.message ?? errors.amount?.message}
                        </span>
                      ) : null}
                    </div>
                    <div className={styles.inlineActions}>
                      <button
                        type="button"
                        className={cn(
                          styles.smallButton,
                          styles.smallButtonPrimary,
                        )}
                        onClick={handleSubmit(saveItem)}
                      >
                        <Check size={13} />
                        Save
                      </button>
                      <button
                        type="button"
                        className={styles.smallButton}
                        onClick={() => {
                          reset();
                          setEditingItemId(null);
                        }}
                      >
                        Cancel
                      </button>
                    </div>
                  </>
                ) : (
                  <>
                    <div className={styles.feeName}>{item.name}</div>
                    <div className={styles.feeAmount}>
                      {formatNaira(item.amount)}
                    </div>
                    <button
                      type="button"
                      className={styles.editButton}
                      onClick={() => startEditing(item)}
                      aria-label={`Edit ${item.name}`}
                    >
                      <Pencil size={14} strokeWidth={1.8} />
                    </button>
                    <button
                      type="button"
                      className={styles.editButton}
                      onClick={() => removeFeeItem(selectedClass.id, item.id)}
                      aria-label={`Remove ${item.name}`}
                    >
                      <Trash2 size={14} strokeWidth={1.8} />
                    </button>
                  </>
                )}
              </div>
            ))}

            <footer className={styles.feeTotal}>
              <span className={styles.feeTotalLabel}>Per-student total</span>
              <span className={styles.feeTotalValue}>
                {formatNaira(totalForFeeClass(selectedClass))}
              </span>
            </footer>
          </section>
        ) : (
          <section className={cn(styles.card, styles.emptyState)}>
            Add a class to create a fee template.
          </section>
        )}

        <section className={cn(styles.card, styles.rulesCard)}>
          <h2 className={styles.cardTitle}>Payment rules</h2>
          <div className={styles.rulesGrid}>
            <div className={styles.ruleTile}>
              <RuleSwitch
                checked={rules.partialPayments}
                onCheckedChange={(checked) =>
                  setPaymentRule("partialPayments", checked)
                }
                label="Allow partial payments"
              />
              <div>
                <div className={styles.ruleTitle}>Partial payments</div>
                <div className={styles.ruleSub}>
                  Minimum ₦50,000 first payment
                </div>
              </div>
            </div>
            <div className={styles.ruleTile}>
              <RuleSwitch
                checked={rules.flexFees}
                onCheckedChange={(checked) =>
                  setPaymentRule("flexFees", checked)
                }
                label="Allow FlexFees financing"
              />
              <div>
                <div className={styles.ruleTitle}>FlexFees financing</div>
                <div className={styles.ruleSub}>
                  Parents can split any balance
                </div>
              </div>
            </div>
            <div className={styles.ruleTile}>
              <RuleSwitch
                checked={rules.allPaymentMethods}
                onCheckedChange={(checked) =>
                  setPaymentRule("allPaymentMethods", checked)
                }
                label="Allow all payment methods"
              />
              <div>
                <div className={styles.ruleTitle}>All payment methods</div>
                <div className={styles.ruleSub}>
                  Transfer · card · USSD · wallets
                </div>
              </div>
            </div>
            <div className={styles.ruleTile}>
              <div className={styles.dateTile}>15</div>
              <div>
                <div className={styles.ruleTitle}>Due date</div>
                <div className={styles.ruleSub}>
                  15 May · 6 weeks into term
                </div>
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
