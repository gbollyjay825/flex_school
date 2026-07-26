import {
  addFeeItemAction,
  createFeeScheduleAction,
  createFeeScheduleVersionAction,
  publishFeeScheduleAction,
  removeFeeItemAction,
  updateFeeItemAction,
} from "@/app/portal/_actions/domain";
import { MutationSubmitButton } from "@/app/portal/_components/MutationSubmitButton";
import {
  EmptyState,
  PageNotice,
  PaginationLinks,
  StatusPill,
} from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import { formatKobo } from "@/lib/format";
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
  getFeeSchedules,
  getStudents,
  getTerms,
} from "@/lib/server/portal-domain";

function nairaInput(amountKobo: number): string {
  return (amountKobo / 100).toFixed(2);
}

export default async function FeeSchedulesPage({
  searchParams,
}: {
  searchParams: PageSearchParams;
}) {
  const params = await searchParams;
  const cursor = firstSearchValue(params, "cursor");
  const query = firstSearchValue(params, "q");
  const scope = firstSearchValue(params, "scope");
  const status = firstSearchValue(params, "status");
  const referenceQuery = firstSearchValue(params, "reference_q");
  const studentQuery = firstSearchValue(params, "student_q");
  const yearCursor = firstSearchValue(params, "year_cursor");
  const termCursor = firstSearchValue(params, "term_cursor");
  const classCursor = firstSearchValue(params, "class_cursor");
  const studentCursor = firstSearchValue(params, "student_cursor");
  const context = await requirePortalContext();
  const canManageFeeSchedules = hasPortalPermission(
    context,
    "school.fee_schedules.manage",
  );
  const canReadAcademics = hasPortalPermission(
    context,
    "school.academics.read",
  );
  const canReadStudents = hasPortalPermission(
    context,
    "school.students.read",
  );
  const [schedules, years, terms, classes, students] = await Promise.all([
    getFeeSchedules({ cursor, query, scope, status }),
    canReadAcademics
      ? getAcademicYears(yearCursor, referenceQuery)
      : Promise.resolve({ has_more: false, items: [], next_cursor: null }),
    canReadAcademics
      ? getTerms(undefined, termCursor, referenceQuery)
      : Promise.resolve({ has_more: false, items: [], next_cursor: null }),
    canReadAcademics
      ? getClasses(undefined, classCursor, referenceQuery)
      : Promise.resolve({ has_more: false, items: [], next_cursor: null }),
    canReadStudents
      ? getStudents({ cursor: studentCursor, query: studentQuery })
      : Promise.resolve({ has_more: false, items: [], next_cursor: null }),
  ]);
  const returnTo = portalReturnTo("/portal/fees", params);
  const mutationId = crypto.randomUUID();

  return (
    <div className={styles.domainStack}>
      <PageNotice
        error={firstSearchValue(params, "error")}
        notice={firstSearchValue(params, "notice")}
        requestId={firstSearchValue(params, "request_id")}
      />

      <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Fee schedules</h2><p>Published versions become immutable when used for invoices.</p></div>
        </div>
        <form className={styles.domainFilter} method="get">
          <label>Search<input name="q" defaultValue={query} placeholder="Schedule name" /></label>
          <label>Scope
            <select name="scope" defaultValue={scope ?? ""}>
              <option value="">All scopes</option><option value="school">School</option>
              <option value="class">Class</option><option value="student">Student</option>
            </select>
          </label>
          <label>Status
            <select name="status" defaultValue={status ?? ""}>
              <option value="">All statuses</option><option value="draft">Draft</option>
              <option value="published">Published</option><option value="archived">Archived</option>
            </select>
          </label>
          <button className={styles.domainButtonSecondary} type="submit">Apply</button>
        </form>
        {schedules.items.length === 0 ? (
          <EmptyState title="No fee schedules">
            {canManageFeeSchedules
              ? "Create a draft schedule below."
              : "No fee schedules match the current filters."}
          </EmptyState>
        ) : (
          <div className={styles.domainTableWrap}>
            <table className={styles.domainTable}>
              <thead><tr><th>Schedule</th><th>Version</th><th>Scope</th><th>Items</th><th>Total</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>{schedules.items.map((schedule) => (
                <tr key={schedule.id}>
                  <td><strong>{schedule.name}</strong><br /><small>{schedule.description}</small></td>
                  <td>v{schedule.version}</td><td>{schedule.scope}</td>
                  <td>
                    <details>
                      <summary>{schedule.items.length} items</summary>
                      <ul>
                        {schedule.items.map((item) => (
                          <li key={item.id}>
                            {item.name} ({item.code}) · {formatKobo(item.amount_kobo)}
                          </li>
                        ))}
                      </ul>
                    </details>
                  </td>
                  <td>{formatKobo(schedule.total_amount_kobo)}</td>
                  <td><StatusPill status={schedule.status} /></td>
                  <td>
                    <div className={styles.domainInlineActions}>
                      {canManageFeeSchedules && schedule.status === "draft" ? (
                        <>
                          <form action={publishFeeScheduleAction}>
                            <input type="hidden" name="mutation_id" value={mutationId} />
                            <input type="hidden" name="return_to" value={returnTo} />
                            <input type="hidden" name="schedule_id" value={schedule.id} />
                            <button className={styles.domainButton} type="submit">Publish</button>
                          </form>
                          <details>
                            <summary>Add item</summary>
                            <form action={addFeeItemAction} className={styles.domainForm}>
                              <input type="hidden" name="mutation_id" value={mutationId} />
                              <input type="hidden" name="return_to" value={returnTo} />
                              <input type="hidden" name="schedule_id" value={schedule.id} />
                              <label>Code<input name="item_code" required maxLength={50} /></label>
                              <label>Name<input name="item_name" required maxLength={200} /></label>
                              <label>Amount (NGN)<input name="amount_naira" required inputMode="decimal" /></label>
                              <label>Order<input name="sort_order" type="number" min={0} defaultValue={schedule.items.length + 1} /></label>
                              <label><input name="mandatory" type="checkbox" defaultChecked /> Mandatory</label>
                              <div className={styles.domainFormActions}>
                                <MutationSubmitButton
                                  className={styles.domainButtonSecondary}
                                  label="Add item"
                                  pendingLabel="Adding item…"
                                />
                              </div>
                            </form>
                          </details>
                          <details>
                            <summary>Edit or remove items</summary>
                            {schedule.items.map((item) => (
                              <section
                                aria-labelledby={`fee-item-${item.id}`}
                                key={item.id}
                              >
                                <h3 id={`fee-item-${item.id}`}>{item.name}</h3>
                                <form
                                  action={updateFeeItemAction}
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
                                    name="schedule_id"
                                    value={schedule.id}
                                  />
                                  <input
                                    type="hidden"
                                    name="item_id"
                                    value={item.id}
                                  />
                                  <label>
                                    Code
                                    <input
                                      name="item_code"
                                      required
                                      maxLength={50}
                                      defaultValue={item.code}
                                    />
                                  </label>
                                  <label>
                                    Name
                                    <input
                                      name="item_name"
                                      required
                                      maxLength={200}
                                      defaultValue={item.name}
                                    />
                                  </label>
                                  <label>
                                    Description
                                    <textarea
                                      name="item_description"
                                      maxLength={1000}
                                      defaultValue={item.description}
                                    />
                                  </label>
                                  <label>
                                    Amount (NGN)
                                    <input
                                      name="amount_naira"
                                      required
                                      inputMode="decimal"
                                      defaultValue={nairaInput(item.amount_kobo)}
                                    />
                                  </label>
                                  <label>
                                    Order
                                    <input
                                      name="sort_order"
                                      type="number"
                                      min={0}
                                      max={10000}
                                      defaultValue={item.sort_order ?? 0}
                                    />
                                  </label>
                                  <label>
                                    <input
                                      name="mandatory"
                                      type="checkbox"
                                      defaultChecked={item.mandatory}
                                    />
                                    Mandatory
                                  </label>
                                  <div className={styles.domainFormActions}>
                                    <MutationSubmitButton
                                      className={styles.domainButtonSecondary}
                                      label="Save item"
                                      pendingLabel="Saving item…"
                                    />
                                  </div>
                                </form>
                                <form
                                  action={removeFeeItemAction}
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
                                    name="schedule_id"
                                    value={schedule.id}
                                  />
                                  <input
                                    type="hidden"
                                    name="item_id"
                                    value={item.id}
                                  />
                                  <label>
                                    Type REMOVE to confirm
                                    <input
                                      name="confirmation"
                                      required
                                      pattern="REMOVE"
                                      autoComplete="off"
                                      aria-describedby={`remove-help-${item.id}`}
                                    />
                                  </label>
                                  <small id={`remove-help-${item.id}`}>
                                    Removing an item changes this draft only.
                                    Published versions remain immutable.
                                  </small>
                                  <div className={styles.domainFormActions}>
                                    <MutationSubmitButton
                                      className={styles.domainDangerButton}
                                      label="Remove item"
                                      pendingLabel="Removing item…"
                                    />
                                  </div>
                                </form>
                              </section>
                            ))}
                          </details>
                        </>
                      ) : canManageFeeSchedules ? (
                        <form action={createFeeScheduleVersionAction}>
                          <input type="hidden" name="mutation_id" value={mutationId} />
                          <input type="hidden" name="return_to" value={returnTo} />
                          <input type="hidden" name="schedule_id" value={schedule.id} />
                          <button className={styles.domainButtonSecondary} type="submit">Create new version</button>
                        </form>
                      ) : "Read only"}
                    </div>
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        <PaginationLinks
          basePath="/portal/fees"
          hasMore={schedules.has_more}
          nextCursor={schedules.next_cursor}
          query={{ q: query, scope, status }}
        />
      </section>

      {canManageFeeSchedules ? (
        <section className={styles.domainPanel}>
        <div className={styles.domainPanelHeader}>
          <div><h2>Create draft schedule</h2><p>The first immutable fee item is included with the draft.</p></div>
        </div>
        <form className={styles.domainFilter} method="get">
          {canReadAcademics ? (
            <label>
              Find academic target
              <input
                name="reference_q"
                defaultValue={referenceQuery}
                placeholder="Year, term, or class"
              />
            </label>
          ) : null}
          {canReadStudents ? (
            <label>
              Find student target
              <input
                name="student_q"
                defaultValue={studentQuery}
                placeholder="Name or student number"
              />
            </label>
          ) : null}
          <button className={styles.domainButtonSecondary} type="submit">
            Search schedule inputs
          </button>
        </form>
        <form action={createFeeScheduleAction} className={styles.domainForm}>
          <input type="hidden" name="mutation_id" value={mutationId} />
          <input type="hidden" name="return_to" value={returnTo} />
          <label>Name<input name="name" required maxLength={200} /></label>
          <label>Scope
            <select name="scope" defaultValue="school">
              <option value="school">Whole school</option>
              {canReadAcademics ? <option value="class">One class</option> : null}
              {canReadStudents ? <option value="student">One student</option> : null}
            </select>
          </label>
          {canReadAcademics || canReadStudents ? (
            <label>Class or student target
              <select name="target_id" defaultValue="">
                <option value="">None (required only for class/student scope)</option>
                {canReadAcademics ? (
                  <optgroup label="Classes">{classes.items.map((item) => (
                    <option key={item.id} value={item.id}>Class: {item.name}</option>
                  ))}</optgroup>
                ) : null}
                {canReadStudents ? (
                  <optgroup label="Students">{students.items.map((item) => (
                    <option key={item.id} value={item.id}>Student: {item.full_name}</option>
                  ))}</optgroup>
                ) : null}
              </select>
            </label>
          ) : null}
          {canReadAcademics ? (
            <>
              <label>Academic year
                <select name="academic_year_id" defaultValue="">
                  <option value="">Not limited</option>
                  {years.items.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                </select>
              </label>
              <label>Term
                <select name="term_id" defaultValue="">
                  <option value="">Not limited</option>
                  {terms.items.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                </select>
              </label>
            </>
          ) : null}
          <label>Effective from<input name="effective_from" type="date" /></label>
          <label>Effective to<input name="effective_to" type="date" /></label>
          <label className={styles.domainFormWide}>Description<textarea name="description" maxLength={2000} /></label>
          <label>First item code<input name="item_code" required maxLength={50} /></label>
          <label>First item name<input name="item_name" required maxLength={200} /></label>
          <label>Amount (NGN)<input name="amount_naira" required inputMode="decimal" placeholder="25000.00" /></label>
          <label><input name="mandatory" type="checkbox" defaultChecked /> Mandatory fee</label>
          <div className={styles.domainFormActions}>
            <button className={styles.domainButton} type="submit">Create draft schedule</button>
          </div>
        </form>
        <PaginationLinks
          basePath="/portal/fees"
          cursorParam="year_cursor"
          hasMore={years.has_more}
          nextCursor={years.next_cursor}
          query={{ reference_q: referenceQuery, student_q: studentQuery }}
        />
        <PaginationLinks
          basePath="/portal/fees"
          cursorParam="term_cursor"
          hasMore={terms.has_more}
          nextCursor={terms.next_cursor}
          query={{ reference_q: referenceQuery, student_q: studentQuery }}
        />
        <PaginationLinks
          basePath="/portal/fees"
          cursorParam="class_cursor"
          hasMore={classes.has_more}
          nextCursor={classes.next_cursor}
          query={{ reference_q: referenceQuery, student_q: studentQuery }}
        />
        <PaginationLinks
          basePath="/portal/fees"
          cursorParam="student_cursor"
          hasMore={students.has_more}
          nextCursor={students.next_cursor}
          query={{ reference_q: referenceQuery, student_q: studentQuery }}
        />
        </section>
      ) : null}
    </div>
  );
}
