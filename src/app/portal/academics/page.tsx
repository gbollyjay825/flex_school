import {
  archiveAcademicRecordAction,
  archiveEnrolmentAction,
  archiveTeacherAssignmentAction,
  createAcademicYearAction,
  createClassAction,
  createEnrolmentAction,
  createTeacherAssignmentAction,
  createTermAction,
  createYearGroupAction,
  updateAcademicYearAction,
  updateClassAction,
  updateTermAction,
  updateYearGroupAction,
} from "@/app/portal/_actions/domain";
import { MutationSubmitButton } from "@/app/portal/_components/MutationSubmitButton";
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
import { hasPortalPermission } from "@/lib/portal-permissions";
import { requirePortalContext } from "@/lib/server/portal-context";
import {
  getAcademicYears,
  getClasses,
  getEnrolments,
  getSchoolMemberships,
  getStudents,
  getTeacherAssignments,
  getTerms,
  getYearGroups,
} from "@/lib/server/portal-domain";

export default async function AcademicsPage({
  searchParams,
}: {
  searchParams: PageSearchParams;
}) {
  const params = await searchParams;
  const context = await requirePortalContext();
  const structureQuery = firstSearchValue(params, "structure_q");
  const studentQuery = firstSearchValue(params, "student_q");
  const memberQuery = firstSearchValue(params, "member_q");
  const yearCursor = firstSearchValue(params, "year_cursor");
  const termCursor = firstSearchValue(params, "term_cursor");
  const groupCursor = firstSearchValue(params, "group_cursor");
  const classCursor = firstSearchValue(params, "class_cursor");
  const studentCursor = firstSearchValue(params, "student_cursor");
  const enrolmentCursor = firstSearchValue(params, "enrolment_cursor");
  const assignmentCursor = firstSearchValue(params, "assignment_cursor");
  const memberCursor = firstSearchValue(params, "member_cursor");
  const canManageAcademics = hasPortalPermission(
    context,
    "school.academics.manage",
  );
  const canReadMemberships = hasPortalPermission(
    context,
    "school.memberships.read",
  );
  const [
    years,
    terms,
    groups,
    classes,
    students,
    enrolments,
    assignments,
    memberships,
  ] = await Promise.all([
    getAcademicYears(yearCursor, structureQuery),
    getTerms(undefined, termCursor, structureQuery),
    getYearGroups(groupCursor, structureQuery),
    getClasses(undefined, classCursor, structureQuery),
    getStudents({
      cursor: studentCursor,
      query: studentQuery,
      status: "active",
    }),
    getEnrolments({ cursor: enrolmentCursor }),
    getTeacherAssignments({ cursor: assignmentCursor }),
    canReadMemberships
      ? getSchoolMemberships(memberCursor, memberQuery)
      : Promise.resolve({ has_more: false, items: [], next_cursor: null }),
  ]);
  const returnTo = portalReturnTo("/portal/academics", params);
  const mutationId = crypto.randomUUID();
  const studentNames = new Map(
    students.items.map((student) => [student.id, student.full_name]),
  );
  const classNames = new Map(
    classes.items.map((schoolClass) => [schoolClass.id, schoolClass.name]),
  );
  const yearNames = new Map(
    years.items.map((year) => [year.id, year.name]),
  );
  const memberNames = new Map(
    memberships.items.map((membership) => [
      membership.user.id,
      membership.user.full_name,
    ]),
  );

  return (
    <div className={styles.domainStack}>
      <PageNotice
        error={firstSearchValue(params, "error")}
        notice={firstSearchValue(params, "notice")}
        requestId={firstSearchValue(params, "request_id")}
      />
      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Find academic records</h2>
            <p>
              Searches and independent cursors keep large school directories
              bounded on every render.
            </p>
          </div>
        </div>
        <form className={styles.domainFilter} method="get">
          <label>
            Years, terms, groups, or classes
            <input
              name="structure_q"
              defaultValue={structureQuery}
              placeholder="Name or code"
            />
          </label>
          <label>
            Student for enrolment
            <input
              name="student_q"
              defaultValue={studentQuery}
              placeholder="Name or student number"
            />
          </label>
          {canReadMemberships ? (
            <label>
              Member for teacher assignment
              <input
                name="member_q"
                defaultValue={memberQuery}
                placeholder="Name, email, or title"
              />
            </label>
          ) : null}
          <button className={styles.domainButtonSecondary} type="submit">
            Search academic inputs
          </button>
        </form>
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Academic years</h2>
            <p>Dates and status drive terms, classes, enrolments, and fees.</p>
          </div>
        </div>
        {canManageAcademics ? (
          <form action={createAcademicYearAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <label>Name<input name="name" required maxLength={40} /></label>
          <label>Status
            <select name="status" defaultValue="draft">
              <option value="draft">Draft</option>
              <option value="active">Active</option>
              <option value="closed">Closed</option>
            </select>
          </label>
          <label>Starts on<input name="starts_on" type="date" required /></label>
          <label>Ends on<input name="ends_on" type="date" required /></label>
          <div className={styles.domainFormActions}>
            <button className={styles.domainButton} type="submit">Create academic year</button>
          </div>
          </form>
        ) : null}
        {years.items.length === 0 ? (
          <EmptyState title="No academic years">
            {canManageAcademics
              ? "Create the first year above."
              : "No academic years are visible for your assigned classes."}
          </EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Name</th><th>Dates</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {years.items.map((year) => (
                  <tr key={year.id}>
                    <td>{year.name}</td>
                    <td>{year.starts_on} – {year.ends_on}</td>
                    <td><StatusPill status={year.archived_at ? "archived" : year.status ?? "draft"} /></td>
                    <td>
                      {canManageAcademics && !year.archived_at ? (
                        <div className={styles.domainInlineActions}>
                          <details>
                            <summary>Edit</summary>
                            <form
                              action={updateAcademicYearAction}
                              className={styles.domainForm}
                            >
                              <input
                                type="hidden"
                                name="mutation_id"
                                value={mutationId}
                              />
                              <input
                                type="hidden"
                                name="return_to"
                                value={returnTo}
                              />
                              <input
                                type="hidden"
                                name="academic_year_id"
                                value={year.id}
                              />
                              <label>
                                Name
                                <input
                                  name="name"
                                  required
                                  maxLength={40}
                                  defaultValue={year.name}
                                />
                              </label>
                              <label>
                                Status
                                <select
                                  name="status"
                                  defaultValue={year.status ?? "draft"}
                                >
                                  <option value="draft">Draft</option>
                                  <option value="active">Active</option>
                                  <option value="closed">Closed</option>
                                </select>
                              </label>
                              <label>
                                Starts on
                                <input
                                  name="starts_on"
                                  type="date"
                                  required
                                  defaultValue={year.starts_on}
                                />
                              </label>
                              <label>
                                Ends on
                                <input
                                  name="ends_on"
                                  type="date"
                                  required
                                  defaultValue={year.ends_on}
                                />
                              </label>
                              <div className={styles.domainFormActions}>
                                <MutationSubmitButton
                                  className={styles.domainButtonSecondary}
                                  label="Save year"
                                  pendingLabel="Saving year…"
                                />
                              </div>
                            </form>
                          </details>
                          <form
                            action={archiveAcademicRecordAction}
                            className={styles.domainInlineActions}
                          >
                            <input
                              type="hidden"
                              name="mutation_id"
                              value={mutationId}
                            />
                            <input
                              type="hidden"
                              name="return_to"
                              value={returnTo}
                            />
                            <input
                              type="hidden"
                              name="resource"
                              value="academic-years"
                            />
                            <input
                              type="hidden"
                              name="object_id"
                              value={year.id}
                            />
                            <input
                              name="reason"
                              required
                              maxLength={1000}
                              placeholder="Archive reason"
                              aria-label={`Reason to archive ${year.name}`}
                            />
                            <MutationSubmitButton
                              className={styles.domainDangerButton}
                              label="Archive"
                              pendingLabel="Archiving…"
                            />
                          </form>
                        </div>
                      ) : year.archived_at ? "Archived" : "Read only"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/academics"
          cursorParam="year_cursor"
          hasMore={years.has_more}
          nextCursor={years.next_cursor}
          query={{
            member_q: memberQuery,
            structure_q: structureQuery,
            student_q: studentQuery,
          }}
        />
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Terms</h2><p>Terms belong to one academic year.</p></div>
        </div>
        {canManageAcademics ? (
          <form action={createTermAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <label>Academic year
            <select name="academic_year_id" required defaultValue="">
              <option value="" disabled>Select a year</option>
              {years.items.filter((item) => !item.archived_at).map((item) => (
                <option key={item.id} value={item.id}>{item.name}</option>
              ))}
            </select>
          </label>
          <label>Name<input name="name" required maxLength={80} /></label>
          <label>Code<input name="code" required maxLength={40} /></label>
          <label>Sequence<input name="sequence" required type="number" min={1} max={100} defaultValue={1} /></label>
          <label>Starts on<input name="starts_on" type="date" required /></label>
          <label>Ends on<input name="ends_on" type="date" required /></label>
          <div className={styles.domainFormActions}>
            <button className={styles.domainButton} type="submit">Create term</button>
          </div>
          </form>
        ) : null}
        {terms.items.length > 0 ? (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Term</th><th>Code</th><th>Dates</th><th>Sequence</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>{terms.items.map((term) => (
                <tr key={term.id}>
                  <td>{term.name}</td><td>{term.code}</td>
                  <td>{term.starts_on} – {term.ends_on}</td><td>{term.sequence}</td>
                  <td>
                    <StatusPill status={term.archived_at ? "archived" : "active"} />
                  </td>
                  <td>
                    {canManageAcademics && !term.archived_at ? (
                      <div className={styles.domainInlineActions}>
                        <details>
                          <summary>Edit</summary>
                          <form
                            action={updateTermAction}
                            className={styles.domainForm}
                          >
                            <input type="hidden" name="mutation_id" value={mutationId} />
                            <input type="hidden" name="return_to" value={returnTo} />
                            <input type="hidden" name="term_id" value={term.id} />
                            <label>
                              Academic year
                              <select
                                name="academic_year_id"
                                required
                                defaultValue={term.academic_year_id}
                              >
                                {years.items
                                  .filter((item) => !item.archived_at)
                                  .map((item) => (
                                    <option key={item.id} value={item.id}>
                                      {item.name}
                                    </option>
                                  ))}
                              </select>
                            </label>
                            <label>
                              Name
                              <input
                                name="name"
                                required
                                maxLength={80}
                                defaultValue={term.name}
                              />
                            </label>
                            <label>
                              Code
                              <input
                                name="code"
                                required
                                maxLength={40}
                                defaultValue={term.code}
                              />
                            </label>
                            <label>
                              Sequence
                              <input
                                name="sequence"
                                required
                                type="number"
                                min={1}
                                max={100}
                                defaultValue={term.sequence}
                              />
                            </label>
                            <label>
                              Starts on
                              <input
                                name="starts_on"
                                type="date"
                                required
                                defaultValue={term.starts_on}
                              />
                            </label>
                            <label>
                              Ends on
                              <input
                                name="ends_on"
                                type="date"
                                required
                                defaultValue={term.ends_on}
                              />
                            </label>
                            <div className={styles.domainFormActions}>
                              <MutationSubmitButton
                                className={styles.domainButtonSecondary}
                                label="Save term"
                                pendingLabel="Saving term…"
                              />
                            </div>
                          </form>
                        </details>
                        <form
                          action={archiveAcademicRecordAction}
                          className={styles.domainInlineActions}
                        >
                          <input type="hidden" name="mutation_id" value={mutationId} />
                          <input type="hidden" name="return_to" value={returnTo} />
                          <input type="hidden" name="resource" value="terms" />
                          <input type="hidden" name="object_id" value={term.id} />
                          <input
                            name="reason"
                            required
                            maxLength={1000}
                            placeholder="Archive reason"
                            aria-label={`Reason to archive ${term.name}`}
                          />
                          <MutationSubmitButton
                            className={styles.domainDangerButton}
                            label="Archive"
                            pendingLabel="Archiving…"
                          />
                        </form>
                      </div>
                    ) : term.archived_at ? "Archived" : "Read only"}
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : null}
        <PaginationLinks
          basePath="/portal/academics"
          cursorParam="term_cursor"
          hasMore={terms.has_more}
          nextCursor={terms.next_cursor}
          query={{
            member_q: memberQuery,
            structure_q: structureQuery,
            student_q: studentQuery,
          }}
        />
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Year groups and classes</h2><p>Build the teaching structure for an academic year.</p></div>
        </div>
        {canManageAcademics ? (
          <form action={createYearGroupAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <label>Year group name<input name="name" required maxLength={100} /></label>
          <label>Code<input name="code" required maxLength={40} /></label>
          <label>Sequence<input name="sequence" required type="number" min={1} max={1000} /></label>
          <div className={styles.domainFormActions}>
            <button className={styles.domainButtonSecondary} type="submit">Add year group</button>
          </div>
          </form>
        ) : null}
        {canManageAcademics ? (
          <form action={createClassAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <label>Academic year
            <select name="academic_year_id" required defaultValue="">
              <option value="" disabled>Select a year</option>
              {years.items.filter((item) => !item.archived_at).map((item) => (
                <option key={item.id} value={item.id}>{item.name}</option>
              ))}
            </select>
          </label>
          <label>Year group
            <select name="year_group_id" required defaultValue="">
              <option value="" disabled>Select a group</option>
              {groups.items.filter((item) => !item.archived_at).map((item) => (
                <option key={item.id} value={item.id}>{item.name}</option>
              ))}
            </select>
          </label>
          <label>Class name<input name="name" required maxLength={100} /></label>
          <label>Code<input name="code" required maxLength={60} /></label>
          <label>Capacity<input name="capacity" type="number" min={1} max={10000} /></label>
          <div className={styles.domainFormActions}>
            <button className={styles.domainButton} type="submit">Create class</button>
          </div>
          </form>
        ) : null}
        {groups.items.length > 0 ? (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <caption>Year groups</caption>
              <thead>
                <tr>
                  <th>Year group</th>
                  <th>Code</th>
                  <th>Sequence</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {groups.items.map((group) => (
                  <tr key={group.id}>
                    <td>{group.name}</td>
                    <td>{group.code}</td>
                    <td>{group.sequence}</td>
                    <td>
                      <StatusPill
                        status={group.archived_at ? "archived" : "active"}
                      />
                    </td>
                    <td>
                      {canManageAcademics && !group.archived_at ? (
                        <div className={styles.domainInlineActions}>
                          <details>
                            <summary>Edit</summary>
                            <form
                              action={updateYearGroupAction}
                              className={styles.domainForm}
                            >
                              <input
                                type="hidden"
                                name="mutation_id"
                                value={mutationId}
                              />
                              <input
                                type="hidden"
                                name="return_to"
                                value={returnTo}
                              />
                              <input
                                type="hidden"
                                name="year_group_id"
                                value={group.id}
                              />
                              <label>
                                Name
                                <input
                                  name="name"
                                  required
                                  maxLength={100}
                                  defaultValue={group.name}
                                />
                              </label>
                              <label>
                                Code
                                <input
                                  name="code"
                                  required
                                  maxLength={40}
                                  defaultValue={group.code}
                                />
                              </label>
                              <label>
                                Sequence
                                <input
                                  name="sequence"
                                  required
                                  type="number"
                                  min={1}
                                  max={1000}
                                  defaultValue={group.sequence}
                                />
                              </label>
                              <div className={styles.domainFormActions}>
                                <MutationSubmitButton
                                  className={styles.domainButtonSecondary}
                                  label="Save year group"
                                  pendingLabel="Saving year group…"
                                />
                              </div>
                            </form>
                          </details>
                          <form
                            action={archiveAcademicRecordAction}
                            className={styles.domainInlineActions}
                          >
                            <input
                              type="hidden"
                              name="mutation_id"
                              value={mutationId}
                            />
                            <input
                              type="hidden"
                              name="return_to"
                              value={returnTo}
                            />
                            <input
                              type="hidden"
                              name="resource"
                              value="year-groups"
                            />
                            <input
                              type="hidden"
                              name="object_id"
                              value={group.id}
                            />
                            <input
                              name="reason"
                              required
                              maxLength={1000}
                              placeholder="Archive reason"
                              aria-label={`Reason to archive ${group.name}`}
                            />
                            <MutationSubmitButton
                              className={styles.domainDangerButton}
                              label="Archive"
                              pendingLabel="Archiving…"
                            />
                          </form>
                        </div>
                      ) : group.archived_at ? "Archived" : "Read only"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
        {classes.items.length === 0 ? (
          <EmptyState title="No classes">
            {canManageAcademics
              ? "Create a year group and class above."
              : "No classes are visible for your assignment."}
          </EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <caption>Classes</caption>
              <thead><tr><th>Class</th><th>Code</th><th>Capacity</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>{classes.items.map((item) => (
                <tr key={item.id}>
                  <td>{item.name}</td><td>{item.code}</td><td>{item.capacity ?? "Not set"}</td>
                  <td><StatusPill status={item.archived_at ? "archived" : "active"} /></td>
                  <td>
                    {canManageAcademics && !item.archived_at ? (
                      <div className={styles.domainInlineActions}>
                        <details>
                          <summary>Edit</summary>
                          <form
                            action={updateClassAction}
                            className={styles.domainForm}
                          >
                            <input type="hidden" name="mutation_id" value={mutationId} />
                            <input type="hidden" name="return_to" value={returnTo} />
                            <input type="hidden" name="class_id" value={item.id} />
                            <label>
                              Academic year
                              <select
                                name="academic_year_id"
                                required
                                defaultValue={item.academic_year_id}
                              >
                                {years.items
                                  .filter((year) => !year.archived_at)
                                  .map((year) => (
                                    <option key={year.id} value={year.id}>
                                      {year.name}
                                    </option>
                                  ))}
                              </select>
                            </label>
                            <label>
                              Year group
                              <select
                                name="year_group_id"
                                required
                                defaultValue={item.year_group_id}
                              >
                                {groups.items
                                  .filter((group) => !group.archived_at)
                                  .map((group) => (
                                    <option key={group.id} value={group.id}>
                                      {group.name}
                                    </option>
                                  ))}
                              </select>
                            </label>
                            <label>
                              Class name
                              <input
                                name="name"
                                required
                                maxLength={100}
                                defaultValue={item.name}
                              />
                            </label>
                            <label>
                              Code
                              <input
                                name="code"
                                required
                                maxLength={60}
                                defaultValue={item.code}
                              />
                            </label>
                            <label>
                              Capacity
                              <input
                                name="capacity"
                                type="number"
                                min={1}
                                max={10000}
                                defaultValue={item.capacity ?? ""}
                              />
                            </label>
                            <div className={styles.domainFormActions}>
                              <MutationSubmitButton
                                className={styles.domainButtonSecondary}
                                label="Save class"
                                pendingLabel="Saving class…"
                              />
                            </div>
                          </form>
                        </details>
                        <form
                          action={archiveAcademicRecordAction}
                          className={styles.domainInlineActions}
                        >
                          <input type="hidden" name="mutation_id" value={mutationId} />
                          <input type="hidden" name="return_to" value={returnTo} />
                          <input type="hidden" name="resource" value="classes" />
                          <input type="hidden" name="object_id" value={item.id} />
                          <input
                            name="reason"
                            required
                            maxLength={1000}
                            placeholder="Archive reason"
                            aria-label={`Reason to archive ${item.name}`}
                          />
                          <MutationSubmitButton
                            className={styles.domainDangerButton}
                            label="Archive"
                            pendingLabel="Archiving…"
                          />
                        </form>
                      </div>
                    ) : item.archived_at ? "Archived" : "Read only"}
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/academics"
          cursorParam="group_cursor"
          hasMore={groups.has_more}
          nextCursor={groups.next_cursor}
          query={{
            member_q: memberQuery,
            structure_q: structureQuery,
            student_q: studentQuery,
          }}
        />
        <PaginationLinks
          basePath="/portal/academics"
          cursorParam="class_cursor"
          hasMore={classes.has_more}
          nextCursor={classes.next_cursor}
          query={{
            member_q: memberQuery,
            structure_q: structureQuery,
            student_q: studentQuery,
          }}
        />
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Annual enrolments</h2>
            <p>Each student is enrolled into a class for one academic year.</p>
          </div>
        </div>
        {canManageAcademics ? (
          <form action={createEnrolmentAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <label>Student
            <select name="student_id" required defaultValue="">
              <option value="" disabled>Select a student</option>
              {students.items.map((student) => (
                <option key={student.id} value={student.id}>{student.full_name}</option>
              ))}
            </select>
          </label>
          <label>Academic year
            <select name="academic_year_id" required defaultValue="">
              <option value="" disabled>Select a year</option>
              {years.items.filter((year) => !year.archived_at).map((year) => (
                <option key={year.id} value={year.id}>{year.name}</option>
              ))}
            </select>
          </label>
          <label>Class
            <select name="school_class_id" required defaultValue="">
              <option value="" disabled>Select a class</option>
              {classes.items.filter((item) => !item.archived_at).map((item) => (
                <option key={item.id} value={item.id}>{item.name}</option>
              ))}
            </select>
          </label>
          <label>Status
            <select name="status" defaultValue="enrolled">
              <option value="enrolled">Enrolled</option>
              <option value="completed">Completed</option>
              <option value="withdrawn">Withdrawn</option>
            </select>
          </label>
          <label>Enrolled on<input name="enrolled_on" type="date" required /></label>
          <label>Left on<input name="left_on" type="date" /></label>
          <div className={styles.domainFormActions}>
            <button className={styles.domainButton} type="submit">Create enrolment</button>
          </div>
          </form>
        ) : null}
        {enrolments.items.length > 0 ? (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Student</th><th>Year</th><th>Class</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>{enrolments.items.map((enrolment) => (
                <tr key={enrolment.id}>
                  <td>{studentNames.get(enrolment.student_id) ?? enrolment.student_id}</td>
                  <td>{yearNames.get(enrolment.academic_year_id) ?? enrolment.academic_year_id}</td>
                  <td>{classNames.get(enrolment.school_class_id) ?? enrolment.school_class_id}</td>
                  <td><StatusPill status={enrolment.archived_at ? "archived" : enrolment.status ?? "enrolled"} /></td>
                  <td>{canManageAcademics && !enrolment.archived_at ? (
                    <form action={archiveEnrolmentAction} className={styles.domainInlineActions}>
                      <input type="hidden" name="mutation_id" value={mutationId} />
                      <input type="hidden" name="enrolment_id" value={enrolment.id} />
                      <input name="reason" required maxLength={1000} placeholder="Archive reason" aria-label="Enrolment archive reason" />
                      <button className={styles.domainDangerButton} type="submit">Archive</button>
                    </form>
                  ) : enrolment.archived_at ? "Archived" : "Read only"}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : (
          <EmptyState title="No annual enrolments">
            {canManageAcademics
              ? "Create the first enrolment above."
              : "No enrolments are visible for your assigned classes."}
          </EmptyState>
        )}
        <PaginationLinks
          basePath="/portal/academics"
          cursorParam="student_cursor"
          hasMore={students.has_more}
          nextCursor={students.next_cursor}
          query={{
            member_q: memberQuery,
            structure_q: structureQuery,
            student_q: studentQuery,
          }}
        />
        <PaginationLinks
          basePath="/portal/academics"
          cursorParam="enrolment_cursor"
          hasMore={enrolments.has_more}
          nextCursor={enrolments.next_cursor}
          query={{
            member_q: memberQuery,
            structure_q: structureQuery,
            student_q: studentQuery,
          }}
        />
      </section>

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div>
            <h2>Class teachers</h2>
            <p>Only active members with the teacher role can be assigned.</p>
          </div>
        </div>
        {canManageAcademics && canReadMemberships ? (
          <form action={createTeacherAssignmentAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <label>Class
            <select name="school_class_id" required defaultValue="">
              <option value="" disabled>Select a class</option>
              {classes.items.filter((item) => !item.archived_at).map((item) => (
                <option key={item.id} value={item.id}>{item.name}</option>
              ))}
            </select>
          </label>
          <label>Teacher
            <select name="teacher_id" required defaultValue="">
              <option value="" disabled>Select an active member</option>
              {memberships.items.filter((item) => item.status === "active").map((item) => (
                <option key={item.id} value={item.user.id}>
                  {item.user.full_name} · {item.title || "School member"}
                </option>
              ))}
            </select>
          </label>
          <div className={styles.domainFormActions}>
            <button className={styles.domainButton} type="submit">Assign teacher</button>
          </div>
          </form>
        ) : null}
        {assignments.items.length > 0 ? (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Class</th><th>Teacher</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>{assignments.items.map((assignment) => (
                <tr key={assignment.id}>
                  <td>{classNames.get(assignment.school_class_id) ?? assignment.school_class_id}</td>
                  <td>{memberNames.get(assignment.teacher_id) ?? assignment.teacher_id}</td>
                  <td><StatusPill status={assignment.archived_at ? "archived" : "active"} /></td>
                  <td>{canManageAcademics && !assignment.archived_at ? (
                    <form action={archiveTeacherAssignmentAction} className={styles.domainInlineActions}>
                      <input type="hidden" name="mutation_id" value={mutationId} />
                      <input type="hidden" name="assignment_id" value={assignment.id} />
                      <input name="reason" required maxLength={1000} placeholder="Archive reason" aria-label="Teacher assignment archive reason" />
                      <button className={styles.domainDangerButton} type="submit">Archive</button>
                    </form>
                  ) : assignment.archived_at ? "Archived" : "Read only"}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : (
          <EmptyState title="No teacher assignments">
            {canManageAcademics
              ? "Assign a teacher above."
              : "No teacher assignments are visible."}
          </EmptyState>
        )}
        <PaginationLinks
          basePath="/portal/academics"
          cursorParam="member_cursor"
          hasMore={memberships.has_more}
          nextCursor={memberships.next_cursor}
          query={{
            member_q: memberQuery,
            structure_q: structureQuery,
            student_q: studentQuery,
          }}
        />
        <PaginationLinks
          basePath="/portal/academics"
          cursorParam="assignment_cursor"
          hasMore={assignments.has_more}
          nextCursor={assignments.next_cursor}
          query={{
            member_q: memberQuery,
            structure_q: structureQuery,
            student_q: studentQuery,
          }}
        />
      </section>
    </div>
  );
}
