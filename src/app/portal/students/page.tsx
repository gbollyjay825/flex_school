import {
  archiveGuardianAction,
  archiveGuardianRelationshipAction,
  archiveStudentAction,
  createGuardianAction,
  createStudentAction,
  generateStudentStatementAction,
  linkExistingGuardianAction,
  updateGuardianAction,
  updateStudentAction,
} from "@/app/portal/_actions/domain";
import {
  EmptyState,
  PageNotice,
  PaginationLinks,
  StatusPill,
} from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import {
  firstSearchValue,
  portalReturnTo,
  type PageSearchParams,
} from "@/lib/search-params";
import {
  hasPortalPermission,
  isFamilyOnlyPortalContext,
} from "@/lib/portal-permissions";
import type { CursorCollection } from "@/lib/server/portal-api";
import {
  getGuardians,
  getStudentGuardianRelationships,
  getStudents,
} from "@/lib/server/portal-domain";
import { requirePortalContext } from "@/lib/server/portal-context";

function emptyCollection<T>(): CursorCollection<T> {
  return { has_more: false, items: [], next_cursor: null };
}

export default async function StudentsPage({
  searchParams,
}: {
  searchParams: PageSearchParams;
}) {
  const params = await searchParams;
  const query = firstSearchValue(params, "q");
  const status = firstSearchValue(params, "status");
  const cursor = firstSearchValue(params, "cursor");
  const guardianQuery = firstSearchValue(params, "guardian_q");
  const guardianCursor = firstSearchValue(params, "guardian_cursor");
  const relationshipCursor = firstSearchValue(params, "relationship_cursor");
  const studentOptionQuery = firstSearchValue(params, "student_option_q");
  const studentOptionCursor = firstSearchValue(
    params,
    "student_option_cursor",
  );
  const guardianOptionQuery = firstSearchValue(params, "guardian_option_q");
  const guardianOptionCursor = firstSearchValue(
    params,
    "guardian_option_cursor",
  );
  const context = await requirePortalContext();
  const canManageStudents = hasPortalPermission(
    context,
    "school.students.manage",
  );
  const canReadInvoices = hasPortalPermission(
    context,
    "school.invoices.read",
  );
  const canGenerateStatements =
    canReadInvoices && !isFamilyOnlyPortalContext(context);
  const [
    students,
    guardians,
    relationships,
    studentOptions,
    guardianOptions,
  ] = await Promise.all([
    getStudents({ cursor, query, status }),
    getGuardians({ cursor: guardianCursor, query: guardianQuery }),
    getStudentGuardianRelationships({ cursor: relationshipCursor }),
    canManageStudents
      ? getStudents({
          cursor: studentOptionCursor,
          query: studentOptionQuery,
          status: "active",
        })
      : Promise.resolve(
          emptyCollection<
            Awaited<ReturnType<typeof getStudents>>["items"][number]
          >(),
        ),
    canManageStudents
      ? getGuardians({
          cursor: guardianOptionCursor,
          query: guardianOptionQuery,
        })
      : Promise.resolve(
          emptyCollection<
            Awaited<ReturnType<typeof getGuardians>>["items"][number]
          >(),
        ),
  ]);
  const returnTo = portalReturnTo("/portal/students", params);
  const mutationId = crypto.randomUUID();
  const documentId = firstSearchValue(params, "document_id");
  const guardianNames = new Map(
    [...guardians.items, ...guardianOptions.items].map((guardian) => [
      guardian.id,
      guardian.full_name,
    ]),
  );
  const studentNames = new Map(
    [...students.items, ...studentOptions.items].map((student) => [
      student.id,
      student.full_name,
    ]),
  );

  return (
    <div className={styles.domainStack}>
      <PageNotice
        error={firstSearchValue(params, "error")}
        notice={firstSearchValue(params, "notice")}
        requestId={firstSearchValue(params, "request_id")}
      />
      {documentId && canGenerateStatements ? (
        <div className={styles.domainNotice} role="status">
          <strong>Statement ready</strong>
          <a href={`/portal/downloads/documents/${encodeURIComponent(documentId)}`}>
            Download the immutable student statement
          </a>
        </div>
      ) : null}

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Student directory</h2>
            <p>Search and status filters run on the active school in Django.</p>
          </div>
        </div>
        <form className={styles.domainFilter} method="get">
          <label>Search
            <input name="q" defaultValue={query} placeholder="Name or student number" />
          </label>
          <label>Status
            <select name="status" defaultValue={status ?? ""}>
              <option value="">All statuses</option>
              <option value="active">Active</option>
              <option value="withdrawn">Withdrawn</option>
              <option value="graduated">Graduated</option>
            </select>
          </label>
          <button className={styles.domainButtonSecondary} type="submit">Apply filters</button>
        </form>
        {students.items.length === 0 ? (
          <EmptyState title="No students found">
            {canManageStudents
              ? "Add a student below or change the directory filters."
              : "No students available to your role match the directory filters."}
          </EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead>
                <tr><th>Student</th><th>Number</th><th>Date of birth</th><th>Status</th><th>Action</th></tr>
              </thead>
              <tbody>
                {students.items.map((student) => (
                  <tr key={student.id}>
                    <td>{student.full_name}</td>
                    <td>{student.student_number}</td>
                    <td>{student.date_of_birth ?? "Not recorded"}</td>
                    <td><StatusPill status={student.archived_at ? "archived" : student.status ?? "active"} /></td>
                    <td>
                      {!student.archived_at &&
                      (canManageStudents || canGenerateStatements) ? (
                        <div className={styles.domainInlineActions}>
                          {canManageStudents ? (
                            <>
                              <details>
                                <summary>Edit</summary>
                                <form action={updateStudentAction} className={styles.domainForm}>
                              <input type="hidden" name="mutation_id" value={mutationId} />
                              <input type="hidden" name="return_to" value={returnTo} />
                              <input type="hidden" name="student_id" value={student.id} />
                              <label>Student number<input name="student_number" required defaultValue={student.student_number} /></label>
                              <label>First name<input name="first_name" required defaultValue={student.first_name} /></label>
                              <label>Middle name<input name="middle_name" defaultValue={student.middle_name} /></label>
                              <label>Last name<input name="last_name" required defaultValue={student.last_name} /></label>
                              <label>Date of birth<input name="date_of_birth" type="date" defaultValue={student.date_of_birth ?? ""} /></label>
                              <label>Gender
                                <select name="gender" defaultValue={student.gender ?? "not_specified"}>
                                  <option value="not_specified">Not specified</option><option value="female">Female</option>
                                  <option value="male">Male</option><option value="other">Other</option>
                                </select>
                              </label>
                              <label>Status
                                <select name="status" defaultValue={student.status ?? "active"}>
                                  <option value="active">Active</option><option value="withdrawn">Withdrawn</option>
                                  <option value="graduated">Graduated</option>
                                </select>
                              </label>
                              <div className={styles.domainFormActions}><button className={styles.domainButtonSecondary} type="submit">Save student</button></div>
                                </form>
                              </details>
                              <form action={archiveStudentAction} className={styles.domainInlineActions}>
                                <input type="hidden" name="mutation_id" value={mutationId} />
                                <input type="hidden" name="return_to" value={returnTo} />
                                <input type="hidden" name="student_id" value={student.id} />
                                <input
                                  name="reason"
                                  required
                                  maxLength={1000}
                                  placeholder="Archive reason"
                                  aria-label={`Reason to archive ${student.full_name}`}
                                />
                                <button className={styles.domainDangerButton} type="submit">Archive</button>
                              </form>
                            </>
                          ) : null}
                          {canGenerateStatements ? (
                            <form action={generateStudentStatementAction}>
                              <input type="hidden" name="mutation_id" value={mutationId} />
                              <input type="hidden" name="return_to" value={returnTo} />
                              <input type="hidden" name="student_id" value={student.id} />
                              <button className={styles.domainButtonSecondary} type="submit">Statement PDF</button>
                            </form>
                          ) : null}
                        </div>
                      ) : student.archived_at ? "Archived" : "Read only"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/students"
          hasMore={students.has_more}
          nextCursor={students.next_cursor}
          query={{ q: query, status }}
        />
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Guardian directory</h2>
            <p>Contact details are visible only to authorized school roles.</p>
          </div>
        </div>
        <form className={styles.domainFilter} method="get">
          {query ? <input type="hidden" name="q" value={query} /> : null}
          {status ? <input type="hidden" name="status" value={status} /> : null}
          <label>Search guardians
            <input name="guardian_q" defaultValue={guardianQuery} placeholder="Name, exact email, or phone" />
          </label>
          <button className={styles.domainButtonSecondary} type="submit">Search</button>
        </form>
        {guardians.items.length === 0 ? (
          <EmptyState title="No guardians found">
            {canManageStudents
              ? "Create and link a guardian below."
              : "No guardians are visible for the students assigned to you."}
          </EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Guardian</th><th>Email</th><th>Phone</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>{guardians.items.map((guardian) => (
                <tr key={guardian.id}>
                  <td>{guardian.full_name}</td><td>{guardian.email || "—"}</td><td>{guardian.phone || "—"}</td>
                  <td><StatusPill status={guardian.archived_at ? "archived" : "active"} /></td>
                  <td>{canManageStudents && !guardian.archived_at ? (
                    <div className={styles.domainInlineActions}>
                      <details>
                        <summary>Edit</summary>
                        <form action={updateGuardianAction} className={styles.domainForm}>
                          <input type="hidden" name="mutation_id" value={mutationId} />
                          <input type="hidden" name="return_to" value={returnTo} />
                          <input type="hidden" name="guardian_id" value={guardian.id} />
                          <label>Name<input name="full_name" required defaultValue={guardian.full_name} /></label>
                          <label>Email<input name="email" type="email" defaultValue={guardian.email} /></label>
                          <label>Phone<input name="phone" type="tel" defaultValue={guardian.phone} /></label>
                          <div className={styles.domainFormActions}><button className={styles.domainButtonSecondary} type="submit">Save guardian</button></div>
                        </form>
                      </details>
                      <form action={archiveGuardianAction} className={styles.domainInlineActions}>
                        <input type="hidden" name="mutation_id" value={mutationId} />
                        <input type="hidden" name="return_to" value={returnTo} />
                        <input type="hidden" name="guardian_id" value={guardian.id} />
                        <input name="reason" required maxLength={1000} placeholder="Archive reason" aria-label={`Reason to archive ${guardian.full_name}`} />
                        <button className={styles.domainDangerButton} type="submit">Archive</button>
                      </form>
                    </div>
                  ) : guardian.archived_at ? "Archived" : "Read only"}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/students"
          cursorParam="guardian_cursor"
          hasMore={guardians.has_more}
          nextCursor={guardians.next_cursor}
          query={{ guardian_q: guardianQuery, q: query, status }}
        />
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Student–guardian relationships</h2>
            <p>Link an existing guardian or archive an obsolete relationship.</p>
          </div>
        </div>
        {canManageStudents ? (
          <>
          <form className={styles.domainFilter} method="get">
            <label>
              Find student
              <input
                name="student_option_q"
                defaultValue={studentOptionQuery}
                placeholder="Name or student number"
              />
            </label>
            <label>
              Find guardian
              <input
                name="guardian_option_q"
                defaultValue={guardianOptionQuery}
                placeholder="Name, email, or phone"
              />
            </label>
            <button className={styles.domainButtonSecondary} type="submit">
              Search relationship inputs
            </button>
          </form>
          <form action={linkExistingGuardianAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <input type="hidden" name="return_to" value={returnTo} />
          <label>Student
            <select name="student_id" required defaultValue="">
              <option value="" disabled>Select a student</option>
              {studentOptions.items.filter((student) => !student.archived_at).map((student) => (
                <option key={student.id} value={student.id}>{student.full_name}</option>
              ))}
            </select>
          </label>
          <label>Existing guardian
            <select name="guardian_id" required defaultValue="">
              <option value="" disabled>Select a guardian</option>
              {guardianOptions.items.filter((guardian) => !guardian.archived_at).map((guardian) => (
                <option key={guardian.id} value={guardian.id}>{guardian.full_name}</option>
              ))}
            </select>
          </label>
          <label>Relationship
            <select name="relationship_type" defaultValue="guardian">
              <option value="mother">Mother</option><option value="father">Father</option>
              <option value="guardian">Guardian</option><option value="sibling">Sibling</option>
              <option value="other">Other</option>
            </select>
          </label>
          <label><input name="is_primary_contact" type="checkbox" /> Primary contact</label>
          <label><input name="is_billing_contact" type="checkbox" /> Billing contact</label>
          <label><input name="is_pickup_authorized" type="checkbox" /> Pickup authorized</label>
          <div className={styles.domainFormActions}><button className={styles.domainButtonSecondary} type="submit">Link guardian</button></div>
          </form>
          <PaginationLinks
            basePath="/portal/students"
            cursorParam="student_option_cursor"
            hasMore={studentOptions.has_more}
            nextCursor={studentOptions.next_cursor}
            query={{
              guardian_option_q: guardianOptionQuery,
              student_option_q: studentOptionQuery,
            }}
          />
          <PaginationLinks
            basePath="/portal/students"
            cursorParam="guardian_option_cursor"
            hasMore={guardianOptions.has_more}
            nextCursor={guardianOptions.next_cursor}
            query={{
              guardian_option_q: guardianOptionQuery,
              student_option_q: studentOptionQuery,
            }}
          />
          </>
        ) : null}
        {relationships.items.length > 0 ? (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Student</th><th>Guardian</th><th>Relationship</th><th>Billing</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>{relationships.items.map((relationship) => (
                <tr key={relationship.id}>
                  <td>{studentNames.get(relationship.student_id) ?? relationship.student_id}</td>
                  <td>{guardianNames.get(relationship.guardian_id) ?? relationship.guardian_id}</td>
                  <td>{relationship.relationship_type}</td>
                  <td>{relationship.is_billing_contact ? "Yes" : "No"}</td>
                  <td><StatusPill status={relationship.archived_at ? "archived" : "active"} /></td>
                  <td>{canManageStudents && !relationship.archived_at ? (
                    <form action={archiveGuardianRelationshipAction} className={styles.domainInlineActions}>
                      <input type="hidden" name="mutation_id" value={mutationId} />
                      <input type="hidden" name="return_to" value={returnTo} />
                      <input type="hidden" name="relationship_id" value={relationship.id} />
                      <input name="reason" required maxLength={1000} placeholder="Archive reason" aria-label="Relationship archive reason" />
                      <button className={styles.domainDangerButton} type="submit">Archive</button>
                    </form>
                  ) : relationship.archived_at ? "Archived" : "Read only"}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : null}
        <PaginationLinks
          basePath="/portal/students"
          cursorParam="relationship_cursor"
          hasMore={relationships.has_more}
          nextCursor={relationships.next_cursor}
          query={{ guardian_q: guardianQuery, q: query, status }}
        />
      </section>

      {canManageStudents ? (
        <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Add a student</h2><p>Student numbers are unique inside this school.</p></div>
        </div>
        <form action={createStudentAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <input type="hidden" name="return_to" value={returnTo} />
          <label>Student number<input name="student_number" required maxLength={100} /></label>
          <label>First name<input name="first_name" required maxLength={150} /></label>
          <label>Middle name<input name="middle_name" maxLength={150} /></label>
          <label>Last name<input name="last_name" required maxLength={150} /></label>
          <label>Date of birth<input name="date_of_birth" type="date" /></label>
          <label>Gender
            <select name="gender" defaultValue="not_specified">
              <option value="not_specified">Not specified</option>
              <option value="female">Female</option>
              <option value="male">Male</option>
              <option value="other">Other</option>
            </select>
          </label>
          <div className={styles.domainFormActions}>
            <button className={styles.domainButton} type="submit">Create student</button>
          </div>
        </form>
        </section>
      ) : null}

      {canManageStudents ? (
        <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Add and link a guardian</h2>
            <p>Existing guardians are matched only by exact normalized email or E.164 phone.</p>
          </div>
        </div>
        <form action={createGuardianAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <input type="hidden" name="return_to" value={returnTo} />
          <label>Student
            <select name="student_id" required defaultValue="">
              <option value="" disabled>Select a student</option>
              {studentOptions.items.filter((student) => !student.archived_at).map((student) => (
                <option key={student.id} value={student.id}>{student.full_name}</option>
              ))}
            </select>
          </label>
          <label>Guardian name<input name="full_name" required maxLength={200} /></label>
          <label>Email<input name="email" type="email" maxLength={254} /></label>
          <label>Phone<input name="phone" type="tel" placeholder="+234…" maxLength={32} /></label>
          <label>Relationship
            <select name="relationship_type" defaultValue="guardian">
              <option value="mother">Mother</option>
              <option value="father">Father</option>
              <option value="guardian">Guardian</option>
              <option value="sibling">Sibling</option>
              <option value="other">Other</option>
            </select>
          </label>
          <label><input name="is_primary_contact" type="checkbox" /> Primary contact</label>
          <label><input name="is_billing_contact" type="checkbox" /> Billing contact</label>
          <label><input name="is_pickup_authorized" type="checkbox" /> Pickup authorized</label>
          <div className={styles.domainFormActions}>
            <button className={styles.domainButton} type="submit">Create and link guardian</button>
          </div>
        </form>
        </section>
      ) : null}
    </div>
  );
}
