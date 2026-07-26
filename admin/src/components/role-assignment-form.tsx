"use client";

import { useActionState, useState } from "react";
import { Check, ShieldCheck } from "lucide-react";
import {
  assignRoleAssignment,
  type RoleAssignmentState,
} from "@/app/actions";
import type { Membership, PlatformRole, PlatformUser } from "@/lib/api/types";

const initialState: RoleAssignmentState = { status: "idle", message: "" };

export function RoleAssignmentForm({
  memberships,
  roles,
  users,
}: {
  memberships: Membership[];
  roles: PlatformRole[];
  users: PlatformUser[];
}) {
  const [state, action, pending] = useActionState(assignRoleAssignment, initialState);
  const [selectedScope, setSelectedScope] = useState("");
  const [selectedRole, setSelectedRole] = useState("");

  const scopeKind = selectedScope.endsWith("|platform") ? "platform" : selectedScope ? "school" : null;
  const availableRoles = roles.filter((role) => role.scope === scopeKind);
  const schoolScopes = memberships.filter((membership) => membership.schoolId !== null && membership.status === "active");

  return (
    <form className="assignmentForm" action={action}>
      <div className="assignmentIntro">
        <span className="featureIcon"><ShieldCheck size={20} /></span>
        <div>
          <h2>Assign a role</h2>
          <p>Changes are permission-checked and should include an audit reason.</p>
        </div>
      </div>
      <label className="fieldLabel">
        Person and scope
        <select name="membershipScope" required value={selectedScope} onChange={(event) => { setSelectedScope(event.target.value); setSelectedRole(""); }}>
          <option value="" disabled>Select a person and scope</option>
          <optgroup label="Platform scope">
            {users.map((user) => <option key={`platform-${user.id}`} value={`${user.id}|platform`}>{user.name} — Platform</option>)}
          </optgroup>
          <optgroup label="School memberships">
            {schoolScopes.map((membership) => {
              const user = users.find((item) => item.id === membership.userId);
              return <option key={membership.id} value={`${membership.userId}|${membership.schoolId}`}>{user?.name ?? membership.userId} — {membership.scopeLabel}</option>;
            })}
          </optgroup>
        </select>
      </label>
      <label className="fieldLabel">
        New role
        <select name="roleCode" required value={selectedRole} disabled={!scopeKind} onChange={(event) => setSelectedRole(event.target.value)}>
          <option value="" disabled>{scopeKind ? `Select a ${scopeKind} role` : "Choose a scope first"}</option>
          {availableRoles.map((role) => <option key={role.id} value={role.code}>{role.name}</option>)}
        </select>
      </label>
      <label className="fieldLabel">
        Reason for change
        <textarea name="reason" required minLength={8} rows={3} placeholder="For example: approved in access review AR-1042" />
      </label>
      <label className="confirmField">
        <input type="checkbox" name="confirmed" required />
        I confirm the selected identity, scope and role.
      </label>
      {state.message && (
        <p className={state.status === "success" ? "formMessage formMessageSuccess" : "formMessage formMessageError"} role="status">
          {state.status === "success" && <Check size={14} />}{state.message}
        </p>
      )}
      <button className="primaryButton" disabled={pending}>
        {pending ? "Recording…" : "Record assignment"}
      </button>
      <p className="formFootnote">The change is complete only after the API persists it and records the audit reason.</p>
    </form>
  );
}
