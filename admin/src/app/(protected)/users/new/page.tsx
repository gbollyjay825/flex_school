import type { Metadata } from "next";
import { createUserAction } from "@/app/actions";
import { MutationForm } from "@/components/mutation-form";
import { PageHeader } from "@/components/ui";
import { requirePermission } from "@/lib/auth/session";

export const metadata: Metadata = { title: "Add user" };

export default async function NewUserPage() {
  await requirePermission("platform.users.manage");

  return (
    <>
      <PageHeader
        backHref="/users"
        eyebrow="Identity onboarding"
        title="Create a user"
        description="Create an invited Django identity. Authentication activation remains authoritative in Auth0 and Django."
      />
      <section className="paperPanel formPanel">
        <MutationForm action={createUserAction} submitLabel="Create invited user" pendingLabel="Creating…">
          <div className="formGrid">
            <label className="fieldLabel">Full name<input name="fullName" required maxLength={200} autoComplete="name" /></label>
            <label className="fieldLabel">Email<input name="email" type="email" required autoComplete="email" /></label>
          </div>
          <p className="formFootnote">This creates the identity in invited state. It does not fabricate an Auth0 subject or grant platform access.</p>
        </MutationForm>
      </section>
    </>
  );
}
