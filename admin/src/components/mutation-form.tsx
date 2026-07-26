"use client";

import { useActionState } from "react";
import { CheckCircle2, CircleAlert, LoaderCircle } from "lucide-react";
import type { ActionState } from "@/app/actions";

type MutationAction = (state: ActionState, formData: FormData) => Promise<ActionState>;
const initialActionState: ActionState = { status: "idle", message: "" };

export function MutationForm({
  action,
  children,
  submitLabel,
  pendingLabel = "Saving…",
  className = "mutationForm",
}: {
  action: MutationAction;
  children: React.ReactNode;
  submitLabel: string;
  pendingLabel?: string;
  className?: string;
}) {
  const [state, formAction, pending] = useActionState(action, initialActionState);

  return (
    <form action={formAction} className={className}>
      {children}
      {state.message && (
        <div
          className={state.status === "success" ? "formMessage formMessageSuccess" : "formMessage formMessageError"}
          role={state.status === "error" ? "alert" : "status"}
        >
          {state.status === "success"
            ? <CheckCircle2 aria-hidden="true" size={15} />
            : <CircleAlert aria-hidden="true" size={15} />}
          <span>
            {state.message}
            {state.requestId && <small> Request ID: {state.requestId}</small>}
          </span>
        </div>
      )}
      <button className="primaryButton" disabled={pending} type="submit">
        {pending && <LoaderCircle aria-hidden="true" className="spinIcon" size={15} />}
        {pending ? pendingLabel : submitLabel}
      </button>
    </form>
  );
}
