import type { Metadata } from "next";
import { createSchoolAction } from "@/app/actions";
import { MutationForm } from "@/components/mutation-form";
import { PageHeader } from "@/components/ui";
import { requirePermission } from "@/lib/auth/session";

export const metadata: Metadata = { title: "Add school" };

export default async function NewSchoolPage() {
  await requirePermission("platform.schools.manage");

  return (
    <>
      <PageHeader
        backHref="/schools"
        eyebrow="School onboarding"
        title="Create a school"
        description="Create the authoritative tenant record. Activation remains blocked until onboarding and payment-account prerequisites are confirmed."
      />
      <section className="paperPanel formPanel">
        <MutationForm action={createSchoolAction} submitLabel="Create school" pendingLabel="Creating…">
          <div className="formGrid">
            <label className="fieldLabel">School name<input name="name" required maxLength={200} autoComplete="organization" /></label>
            <label className="fieldLabel">URL slug<input name="slug" required maxLength={80} pattern="[a-z0-9]+(?:-[a-z0-9]+)*" placeholder="greenfield-academy" /></label>
            <label className="fieldLabel">Legal name<input name="legalName" maxLength={255} /></label>
            <label className="fieldLabel">Registration number<input name="registrationNumber" maxLength={255} /></label>
            <label className="fieldLabel">Contact email<input name="contactEmail" type="email" autoComplete="email" /></label>
            <label className="fieldLabel">Contact phone<input name="contactPhone" type="tel" autoComplete="tel" maxLength={40} /></label>
            <label className="fieldLabel fieldSpan">Address<textarea name="address" rows={3} maxLength={500} autoComplete="street-address" /></label>
            <label className="fieldLabel">City<input name="city" maxLength={120} autoComplete="address-level2" /></label>
            <label className="fieldLabel">State<input name="state" maxLength={120} autoComplete="address-level1" /></label>
            <label className="fieldLabel">Country code<input name="countryCode" defaultValue="NG" required minLength={2} maxLength={2} autoCapitalize="characters" /></label>
            <label className="fieldLabel">Timezone<input name="timezone" defaultValue="Africa/Lagos" required maxLength={80} /></label>
            <label className="fieldLabel">Plan code<input name="planCode" maxLength={80} defaultValue="standard" /></label>
          </div>
          <p className="formFootnote">The new school begins in draft state. This does not create a Paystack account or activate access.</p>
        </MutationForm>
      </section>
    </>
  );
}
