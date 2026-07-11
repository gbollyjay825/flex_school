"use client";

import { ChevronRight, Plus, Search, Upload } from "lucide-react";
import { useMemo, useState } from "react";

import { StudentDrawer } from "@/components/portal/StudentDrawer";
import {
  Avatar,
  cn,
  StatusPill,
} from "@/components/portal/PortalUi";
import styles from "@/components/portal/portal.module.css";
import { roster } from "@/lib/portal-fixtures";
import { usePortalStore } from "@/store/portal-store";

export default function StudentsPage() {
  const search = usePortalStore((state) => state.studentSearch);
  const setSearch = usePortalStore((state) => state.setStudentSearch);
  const openStudent = usePortalStore((state) => state.openStudentDrawer);
  const [notice, setNotice] = useState<string | null>(null);

  const students = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return roster;
    return roster.filter(
      (student) =>
        student.name.toLowerCase().includes(query) ||
        student.className.toLowerCase().includes(query) ||
        student.guardian.toLowerCase().includes(query) ||
        student.phone.includes(query),
    );
  }, [search]);

  return (
    <>
      <div className={styles.toolbar}>
        <div className={styles.summaryLine}>
          <b>308</b> students · <b>261</b> guardians · 14 classes
        </div>
        <div className={styles.topActions}>
          <button
            type="button"
            className={styles.secondaryButton}
            onClick={() =>
              setNotice("Bulk-upload template prepared. Choose a CSV to continue.")
            }
          >
            <Upload size={15} />
            Bulk upload
          </button>
          <button
            type="button"
            className={styles.primaryButton}
            onClick={() =>
              setNotice("New-student form is ready for demo data entry.")
            }
          >
            <Plus size={15} />
            Add student
          </button>
        </div>
      </div>

      <label className={styles.searchBox} style={{ marginTop: 14 }}>
        <Search size={16} strokeWidth={1.9} />
        <span className="sr-only">Search students</span>
        <input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search student, guardian or class…"
        />
      </label>

      {notice ? (
        <div className={styles.actionNotice} role="status">
          {notice}
        </div>
      ) : null}

      <section className={styles.tableCard} aria-label="Student roster">
        <div className={cn(styles.tableHeader, styles.studentHeader)}>
          <div>STUDENT</div>
          <div>CLASS</div>
          <div>GUARDIAN</div>
          <div>PHONE</div>
          <div className={styles.alignCenter}>TERM STATUS</div>
          <div />
        </div>
        {students.length ? (
          students.map((student) => (
            <button
              key={student.id}
              type="button"
              className={cn(styles.tableRowButton, styles.studentRow)}
              onClick={() => openStudent(student.id)}
              aria-label={`Open ${student.name}'s payment history`}
            >
              <span className={styles.personCell}>
                <Avatar
                  initials={student.initials}
                  color={student.avatarColor}
                />
                <span className={styles.personName}>{student.name}</span>
              </span>
              <span className={styles.mutedCell}>{student.className}</span>
              <span className={styles.mutedCell}>{student.guardian}</span>
              <span className={styles.mutedCell}>{student.phone}</span>
              <span className={styles.alignCenter}>
                <StatusPill status={student.status} />
              </span>
              <span className={styles.chevron}>
                <ChevronRight size={13} strokeWidth={2.5} />
              </span>
            </button>
          ))
        ) : (
          <div className={styles.emptyState}>No students match your search.</div>
        )}
      </section>

      <StudentDrawer source="student" />
    </>
  );
}
