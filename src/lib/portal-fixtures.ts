export type NameScheme = "ng" | "yr";

export type InvoiceStatus =
  | "Paid"
  | "Part paid"
  | "Financed"
  | "Overdue"
  | "Sent";

export type PaymentHistoryKind =
  | "bill"
  | "pay"
  | "finance"
  | "reminder"
  | "overdue";

export interface PaymentHistoryEvent {
  id: string;
  date: string;
  title: string;
  detail: string;
  amount: number | null;
  kind: PaymentHistoryKind;
}

export interface Invoice {
  id: string;
  studentId: string;
  reference: string;
  studentName: string;
  className: string;
  guardian: string;
  initials: string;
  avatarColor: string;
  amount: number;
  status: InvoiceStatus;
  dueDate: string | null;
  virtualAccount: string;
  billed: number;
  paid: number;
  balance: number;
  history: PaymentHistoryEvent[];
}

export interface Student {
  id: string;
  invoiceId: string | null;
  name: string;
  className: string;
  guardian: string;
  phone: string;
  initials: string;
  avatarColor: string;
  status: InvoiceStatus;
  history: PaymentHistoryEvent[];
}

export interface ReconciliationItem {
  id: string;
  studentName: string;
  amount: number;
  method: string;
  reference: string;
  matched: true;
}

export interface ReconciliationException {
  id: string;
  amount: number;
  method: string;
  note: string;
  status: "unmatched";
}

export interface Settlement {
  id: string;
  date: string;
  gross: number;
  fees: number;
  net: number;
  status: "Settled";
}

export interface FeeItem {
  id: string;
  name: string;
  amount: number;
}

export interface FeeClass {
  id: string;
  ng: string;
  yr: string;
  students: number;
  items: FeeItem[];
}

export interface GenerationStudent {
  id: string;
  name: string;
  className: string;
  initials: string;
  avatarColor: string;
  status: InvoiceStatus;
  fee: number;
}

export interface AgingBucket {
  id: string;
  label: string;
  amount: number;
  percentage: number;
  color: string;
}

export const invoiceStatusMeta: Record<
  InvoiceStatus,
  { foreground: string; background: string }
> = {
  Paid: { foreground: "#178A55", background: "#E7F6EE" },
  "Part paid": { foreground: "#9A6612", background: "#FAEDD5" },
  Financed: { foreground: "#1E43C4", background: "#EEF2FE" },
  Overdue: { foreground: "#A23B23", background: "#F6E4DD" },
  Sent: { foreground: "#5B6B62", background: "#ECEAE2" },
};

export const historyKindMeta: Record<
  PaymentHistoryKind,
  { foreground: string; background: string }
> = {
  bill: { foreground: "#2B5CF6", background: "#EEF2FE" },
  pay: { foreground: "#178A55", background: "#E7F6EE" },
  finance: { foreground: "#1E43C4", background: "#EEF2FE" },
  reminder: { foreground: "#9A6612", background: "#FAEDD5" },
  overdue: { foreground: "#A23B23", background: "#F6E4DD" },
};

export const invoices: Invoice[] = [
  {
    id: "invoice-adaeze-nwosu-2026-t2",
    studentId: "student-adaeze-nwosu",
    reference: "INV-GMC-2402-204",
    studentName: "Adaeze Nwosu",
    className: "SSS 1",
    guardian: "Mr. Chuka Nwosu",
    initials: "AN",
    avatarColor: "#2B5CF6",
    amount: 210_000,
    status: "Paid",
    dueDate: null,
    virtualAccount: "9021 3308 12",
    billed: 210_000,
    paid: 210_000,
    balance: 0,
    history: [
      {
        id: "adaeze-issued",
        date: "05 Apr",
        title: "Invoice issued",
        detail: "Second Term · sent in-app + SMS",
        amount: 210_000,
        kind: "bill",
      },
      {
        id: "adaeze-paid",
        date: "09 Apr",
        title: "Payment received",
        detail: "Transfer · Providus VA · auto-matched",
        amount: 210_000,
        kind: "pay",
      },
      {
        id: "adaeze-receipt",
        date: "09 Apr",
        title: "Receipt issued",
        detail: "RCP-2204 · sent to Mr. Chuka Nwosu",
        amount: null,
        kind: "bill",
      },
    ],
  },
  {
    id: "invoice-chidi-okafor-2026-t2",
    studentId: "student-chidi-okafor",
    reference: "INV-GMC-2402-118",
    studentName: "Chidi Okafor",
    className: "JSS 2",
    guardian: "Amara Okafor",
    initials: "CO",
    avatarColor: "#3E7CB1",
    amount: 185_000,
    status: "Part paid",
    dueDate: "15 May",
    virtualAccount: "9021 4455 71",
    billed: 185_000,
    paid: 80_000,
    balance: 105_000,
    history: [
      {
        id: "chidi-issued",
        date: "05 Apr",
        title: "Invoice issued",
        detail: "Second Term · sent in-app + WhatsApp",
        amount: 185_000,
        kind: "bill",
      },
      {
        id: "chidi-payment-one",
        date: "14 Apr",
        title: "Part payment",
        detail: "USSD · *894# · Amara Okafor",
        amount: 50_000,
        kind: "pay",
      },
      {
        id: "chidi-payment-two",
        date: "02 May",
        title: "Part payment",
        detail: "Transfer · Providus VA · auto-matched",
        amount: 30_000,
        kind: "pay",
      },
      {
        id: "chidi-reminder",
        date: "06 May",
        title: "Reminder sent",
        detail: "SMS + WhatsApp · due 15 May",
        amount: null,
        kind: "reminder",
      },
    ],
  },
  {
    id: "invoice-ibrahim-bello-2026-t2",
    studentId: "student-ibrahim-bello",
    reference: "INV-GMC-2402-151",
    studentName: "Ibrahim Bello",
    className: "Primary 5",
    guardian: "Hauwa Bello",
    initials: "IB",
    avatarColor: "#7B5FE4",
    amount: 138_000,
    status: "Financed",
    dueDate: null,
    virtualAccount: "9021 7734 20",
    billed: 138_000,
    paid: 138_000,
    balance: 0,
    history: [
      {
        id: "ibrahim-issued",
        date: "05 Apr",
        title: "Invoice issued",
        detail: "Second Term · sent in-app",
        amount: 138_000,
        kind: "bill",
      },
      {
        id: "ibrahim-part-payment",
        date: "11 Apr",
        title: "Part payment",
        detail: "Card · Verve · Hauwa Bello",
        amount: 48_000,
        kind: "pay",
      },
      {
        id: "ibrahim-flexfees",
        date: "11 Apr",
        title: "FlexFees advance",
        detail: "Balance financed over 3 months",
        amount: 90_000,
        kind: "finance",
      },
      {
        id: "ibrahim-settled",
        date: "11 Apr",
        title: "Settled in full",
        detail: "School received 100% same day",
        amount: null,
        kind: "pay",
      },
    ],
  },
  {
    id: "invoice-funke-adeyemi-2026-t2",
    studentId: "student-funke-adeyemi",
    reference: "INV-GMC-2402-093",
    studentName: "Funke Adeyemi",
    className: "SSS 2",
    guardian: "Mr. Segun Adeyemi",
    initials: "FA",
    avatarColor: "#C1553C",
    amount: 228_000,
    status: "Overdue",
    dueDate: "02 May",
    virtualAccount: "9021 6612 44",
    billed: 228_000,
    paid: 0,
    balance: 228_000,
    history: [
      {
        id: "funke-issued",
        date: "05 Apr",
        title: "Invoice issued",
        detail: "Second Term · sent in-app + email",
        amount: 228_000,
        kind: "bill",
      },
      {
        id: "funke-reminder",
        date: "28 Apr",
        title: "Reminder sent",
        detail: "SMS · due 02 May",
        amount: null,
        kind: "reminder",
      },
      {
        id: "funke-overdue",
        date: "03 May",
        title: "Payment overdue",
        detail: "Escalated · FlexFees offer sent to parent",
        amount: null,
        kind: "overdue",
      },
    ],
  },
  {
    id: "invoice-emeka-obi-2026-t2",
    studentId: "student-emeka-obi",
    reference: "INV-GMC-2402-176",
    studentName: "Emeka Obi",
    className: "JSS 1",
    guardian: "Ngozi Obi",
    initials: "EO",
    avatarColor: "#DE9A33",
    amount: 172_000,
    status: "Sent",
    dueDate: "15 May",
    virtualAccount: "9021 8845 09",
    billed: 172_000,
    paid: 0,
    balance: 172_000,
    history: [
      {
        id: "emeka-issued",
        date: "05 Apr",
        title: "Invoice issued",
        detail: "Second Term · sent in-app + SMS",
        amount: 172_000,
        kind: "bill",
      },
      {
        id: "emeka-viewed",
        date: "06 Apr",
        title: "Viewed by parent",
        detail: "Ngozi Obi · opened in app",
        amount: null,
        kind: "bill",
      },
    ],
  },
  {
    id: "invoice-zainab-okafor-2026-t2",
    studentId: "student-zainab-okafor",
    reference: "INV-GMC-2402-119",
    studentName: "Zainab Okafor",
    className: "Primary 4",
    guardian: "Amara Okafor",
    initials: "ZO",
    avatarColor: "#22B573",
    amount: 142_000,
    status: "Paid",
    dueDate: null,
    virtualAccount: "9021 2210 56",
    billed: 142_000,
    paid: 142_000,
    balance: 0,
    history: [
      {
        id: "zainab-issued",
        date: "05 Apr",
        title: "Invoice issued",
        detail: "Second Term · sent in-app",
        amount: 142_000,
        kind: "bill",
      },
      {
        id: "zainab-paid",
        date: "12 Apr",
        title: "Payment received",
        detail: "USSD · *894# · Amara Okafor",
        amount: 142_000,
        kind: "pay",
      },
      {
        id: "zainab-receipt",
        date: "12 Apr",
        title: "Receipt issued",
        detail: "RCP-2119 · sent to Amara Okafor",
        amount: null,
        kind: "bill",
      },
    ],
  },
  {
    id: "invoice-tunde-balogun-2026-t2",
    studentId: "student-tunde-balogun",
    reference: "INV-GMC-2402-088",
    studentName: "Tunde Balogun",
    className: "SSS 3",
    guardian: "Mrs. Yetunde Balogun",
    initials: "TB",
    avatarColor: "#2F8F6B",
    amount: 245_000,
    status: "Paid",
    dueDate: null,
    virtualAccount: "9021 5527 83",
    billed: 245_000,
    paid: 245_000,
    balance: 0,
    history: [
      {
        id: "tunde-issued",
        date: "05 Apr",
        title: "Invoice issued",
        detail: "Second Term · sent in-app + SMS",
        amount: 245_000,
        kind: "bill",
      },
      {
        id: "tunde-paid",
        date: "07 Apr",
        title: "Payment received",
        detail: "Card · Verve · auto-receipted",
        amount: 245_000,
        kind: "pay",
      },
    ],
  },
  {
    id: "invoice-amaka-eze-2026-t2",
    studentId: "student-amaka-eze",
    reference: "INV-GMC-2402-187",
    studentName: "Amaka Eze",
    className: "JSS 3",
    guardian: "Mr. Ifeanyi Eze",
    initials: "AE",
    avatarColor: "#B0771A",
    amount: 196_000,
    status: "Sent",
    dueDate: "15 May",
    virtualAccount: "9021 9931 37",
    billed: 196_000,
    paid: 0,
    balance: 196_000,
    history: [
      {
        id: "amaka-issued",
        date: "05 Apr",
        title: "Invoice issued",
        detail: "Second Term · sent in-app + SMS",
        amount: 196_000,
        kind: "bill",
      },
    ],
  },
];

export const roster: Student[] = [
  {
    id: "student-adaeze-nwosu",
    invoiceId: "invoice-adaeze-nwosu-2026-t2",
    name: "Adaeze Nwosu",
    className: "SSS 1",
    guardian: "Mr. Chuka Nwosu",
    phone: "0803 411 2210",
    initials: "AN",
    avatarColor: "#2B5CF6",
    status: "Paid",
    history: [
      {
        id: "adaeze-t2-paid",
        date: "09 Apr",
        title: "Second Term paid",
        detail: "₦210,000 · Transfer · RCP-2204",
        amount: 210_000,
        kind: "pay",
      },
      {
        id: "adaeze-t1-paid",
        date: "06 Jan",
        title: "First Term paid",
        detail: "₦205,000 · Card · RCP-1188",
        amount: 205_000,
        kind: "pay",
      },
    ],
  },
  {
    id: "student-chidi-okafor",
    invoiceId: "invoice-chidi-okafor-2026-t2",
    name: "Chidi Okafor",
    className: "JSS 2",
    guardian: "Amara Okafor",
    phone: "0806 220 9014",
    initials: "CO",
    avatarColor: "#3E7CB1",
    status: "Part paid",
    history: [
      {
        id: "chidi-t2-payment-two",
        date: "02 May",
        title: "Part payment",
        detail: "₦30,000 · Transfer · balance ₦105,000",
        amount: 30_000,
        kind: "pay",
      },
      {
        id: "chidi-t2-payment-one",
        date: "14 Apr",
        title: "Part payment",
        detail: "₦50,000 · USSD",
        amount: 50_000,
        kind: "pay",
      },
      {
        id: "chidi-t1-paid",
        date: "06 Jan",
        title: "First Term paid",
        detail: "₦185,000 · Transfer · RCP-1046",
        amount: 185_000,
        kind: "pay",
      },
    ],
  },
  {
    id: "student-ibrahim-bello",
    invoiceId: "invoice-ibrahim-bello-2026-t2",
    name: "Ibrahim Bello",
    className: "Primary 5",
    guardian: "Hauwa Bello",
    phone: "0705 118 7723",
    initials: "IB",
    avatarColor: "#7B5FE4",
    status: "Financed",
    history: [
      {
        id: "ibrahim-t2-flexfees",
        date: "11 Apr",
        title: "FlexFees advance",
        detail: "₦90,000 financed · school settled 100%",
        amount: 90_000,
        kind: "finance",
      },
      {
        id: "ibrahim-t2-part-payment",
        date: "11 Apr",
        title: "Part payment",
        detail: "₦48,000 · Card",
        amount: 48_000,
        kind: "pay",
      },
      {
        id: "ibrahim-t1-paid",
        date: "06 Jan",
        title: "First Term paid",
        detail: "₦132,000 · USSD · RCP-1102",
        amount: 132_000,
        kind: "pay",
      },
    ],
  },
  {
    id: "student-funke-adeyemi",
    invoiceId: "invoice-funke-adeyemi-2026-t2",
    name: "Funke Adeyemi",
    className: "SSS 2",
    guardian: "Mr. Segun Adeyemi",
    phone: "0813 909 4456",
    initials: "FA",
    avatarColor: "#C1553C",
    status: "Overdue",
    history: [
      {
        id: "funke-t2-overdue",
        date: "03 May",
        title: "Payment overdue",
        detail: "Escalated · FlexFees offer sent",
        amount: null,
        kind: "overdue",
      },
      {
        id: "funke-t2-reminder",
        date: "28 Apr",
        title: "Reminder sent",
        detail: "SMS · due 02 May",
        amount: null,
        kind: "reminder",
      },
      {
        id: "funke-t1-paid",
        date: "06 Jan",
        title: "First Term paid",
        detail: "₦221,000 · Transfer · RCP-1031",
        amount: 221_000,
        kind: "pay",
      },
    ],
  },
  {
    id: "student-emeka-obi",
    invoiceId: "invoice-emeka-obi-2026-t2",
    name: "Emeka Obi",
    className: "JSS 1",
    guardian: "Ngozi Obi",
    phone: "0902 771 3380",
    initials: "EO",
    avatarColor: "#DE9A33",
    status: "Sent",
    history: [
      {
        id: "emeka-t2-viewed",
        date: "06 Apr",
        title: "Invoice viewed",
        detail: "Ngozi Obi · opened in app",
        amount: null,
        kind: "bill",
      },
      {
        id: "emeka-t2-invoice",
        date: "05 Apr",
        title: "Second Term invoice",
        detail: "INV-GMC-2402-176 · ₦172,000",
        amount: 172_000,
        kind: "bill",
      },
      {
        id: "emeka-t1-paid",
        date: "06 Jan",
        title: "First Term paid",
        detail: "₦165,000 · Wallet · RCP-1079",
        amount: 165_000,
        kind: "pay",
      },
    ],
  },
];

export const reconFeed: ReconciliationItem[] = [
  {
    id: "recon-inv-2402-204",
    studentName: "Adaeze Nwosu",
    amount: 210_000,
    method: "Transfer · Providus VA",
    reference: "INV-2402-204",
    matched: true,
  },
  {
    id: "recon-inv-2402-151",
    studentName: "Ibrahim Bello",
    amount: 138_000,
    method: "FlexFees disbursement",
    reference: "INV-2402-151",
    matched: true,
  },
  {
    id: "recon-inv-2402-088",
    studentName: "Tunde Balogun",
    amount: 245_000,
    method: "Card · Verve",
    reference: "INV-2402-088",
    matched: true,
  },
  {
    id: "recon-inv-2402-119",
    studentName: "Zainab Okafor",
    amount: 142_000,
    method: "USSD · *894#",
    reference: "INV-2402-119",
    matched: true,
  },
];

export const reconException: ReconciliationException = {
  id: "recon-exception-gtbank-90000",
  amount: 90_000,
  method: "Transfer · GTBank",
  note: "Name mismatch — needs matching",
  status: "unmatched",
};

export const settlements: Settlement[] = [
  {
    id: "settlement-2026-07-05",
    date: "05 Jul 2026",
    gross: 4_860_000,
    fees: 48_600,
    net: 4_811_400,
    status: "Settled",
  },
  {
    id: "settlement-2026-06-28",
    date: "28 Jun 2026",
    gross: 3_210_000,
    fees: 32_100,
    net: 3_177_900,
    status: "Settled",
  },
  {
    id: "settlement-2026-06-21",
    date: "21 Jun 2026",
    gross: 5_040_000,
    fees: 50_400,
    net: 4_989_600,
    status: "Settled",
  },
];

export const nextSettlement = {
  amount: 2_940_000,
  date: "12 Jul 2026",
  destination: "Providus •••• 4471",
  status: "Scheduled" as const,
  breakdown: {
    parentPayments: 2_310_000,
    flexFeesDisbursements: 660_000,
    collectionFee: 29_700,
    net: 2_940_300,
  },
};

export const feeClasses: FeeClass[] = [
  {
    id: "class-primary-4",
    ng: "Primary 4",
    yr: "Year 4",
    students: 36,
    items: [
      { id: "p4-tuition", name: "Tuition", amount: 90_000 },
      { id: "p4-books", name: "Books & materials", amount: 16_000 },
      { id: "p4-exam", name: "Examination", amount: 8_000 },
      { id: "p4-uniform", name: "Uniform & sportswear", amount: 12_000 },
      { id: "p4-pta", name: "PTA levy", amount: 8_000 },
      { id: "p4-care", name: "After-school care", amount: 8_000 },
    ],
  },
  {
    id: "class-jss-1",
    ng: "JSS 1",
    yr: "Year 7",
    students: 34,
    items: [
      { id: "jss1-tuition", name: "Tuition", amount: 110_000 },
      {
        id: "jss1-technology",
        name: "Technology & science lab",
        amount: 15_000,
      },
      { id: "jss1-exam", name: "Examination", amount: 12_000 },
      { id: "jss1-uniform", name: "Uniform & sportswear", amount: 15_000 },
      { id: "jss1-transport", name: "Transport — Zone B", amount: 12_000 },
      { id: "jss1-pta", name: "PTA levy", amount: 8_000 },
    ],
  },
  {
    id: "class-jss-2",
    ng: "JSS 2",
    yr: "Year 8",
    students: 41,
    items: [
      { id: "jss2-tuition", name: "Tuition", amount: 120_000 },
      {
        id: "jss2-technology",
        name: "Technology & science lab",
        amount: 18_000,
      },
      { id: "jss2-exam", name: "Examination", amount: 12_000 },
      { id: "jss2-uniform", name: "Uniform & sportswear", amount: 15_000 },
      { id: "jss2-transport", name: "Transport — Zone B", amount: 12_000 },
      { id: "jss2-pta", name: "PTA levy", amount: 8_000 },
    ],
  },
  {
    id: "class-sss-1",
    ng: "SSS 1",
    yr: "Year 10",
    students: 38,
    items: [
      { id: "sss1-tuition", name: "Tuition", amount: 140_000 },
      { id: "sss1-labs", name: "Science laboratories", amount: 22_000 },
      { id: "sss1-waec", name: "WAEC preparation", amount: 18_000 },
      { id: "sss1-uniform", name: "Uniform & sportswear", amount: 15_000 },
      { id: "sss1-pta", name: "PTA levy", amount: 8_000 },
      { id: "sss1-excursion", name: "Excursion", amount: 7_000 },
    ],
  },
  {
    id: "class-sss-2",
    ng: "SSS 2",
    yr: "Year 11",
    students: 29,
    items: [
      { id: "sss2-tuition", name: "Tuition", amount: 150_000 },
      { id: "sss2-labs", name: "Science laboratories", amount: 24_000 },
      { id: "sss2-waec", name: "WAEC & mock exams", amount: 24_000 },
      { id: "sss2-uniform", name: "Uniform & sportswear", amount: 15_000 },
      { id: "sss2-pta", name: "PTA levy", amount: 8_000 },
      { id: "sss2-camp", name: "Leadership camp", amount: 7_000 },
    ],
  },
];

export const generationStudents: GenerationStudent[] = [
  {
    id: "student-chidi-okafor",
    name: "Chidi Okafor",
    className: "JSS 2 · Blue",
    initials: "CO",
    avatarColor: "#2B5CF6",
    status: "Part paid",
    fee: 185_000,
  },
  {
    id: "student-adaeze-nwosu",
    name: "Adaeze Nwosu",
    className: "SSS 1 · Gold",
    initials: "AN",
    avatarColor: "#7B5FE4",
    status: "Paid",
    fee: 210_000,
  },
  {
    id: "student-emeka-obi",
    name: "Emeka Obi",
    className: "JSS 1 · Green",
    initials: "EO",
    avatarColor: "#DE9A33",
    status: "Sent",
    fee: 168_000,
  },
  {
    id: "student-funke-adeyemi",
    name: "Funke Adeyemi",
    className: "SSS 2 · Coral",
    initials: "FA",
    avatarColor: "#C1553C",
    status: "Overdue",
    fee: 228_000,
  },
];

export const dashboardMetrics = {
  billed: 48_250_000,
  collected: 39_640_000,
  outstanding: 8_610_000,
  financed: 4_120_000,
  invoices: 312,
  openInvoices: 47,
  financedParents: 26,
  collectedPercentage: 82,
  paidDirectPercentage: 74,
  financedPercentage: 8,
  termChangePercentage: 11,
};

export const agingBuckets: AgingBucket[] = [
  {
    id: "aging-not-due",
    label: "Not due yet",
    amount: 5_100_000,
    percentage: 59,
    color: "#2B5CF6",
  },
  {
    id: "aging-1-14",
    label: "1–14 days",
    amount: 1_860_000,
    percentage: 22,
    color: "#DE9A33",
  },
  {
    id: "aging-15-30",
    label: "15–30 days",
    amount: 1_020_000,
    percentage: 12,
    color: "#C77A2A",
  },
  {
    id: "aging-30-plus",
    label: "30+ days",
    amount: 630_000,
    percentage: 7,
    color: "#C1553C",
  },
];

export const invoiceFilterCounts = {
  all: 312,
  overdue: 12,
  financed: 26,
  sent: 47,
} as const;

export const generationFeeItems = [
  { id: "gen-tuition", name: "Tuition", amount: 120_000, enabled: true },
  {
    id: "gen-technology",
    name: "Technology & science lab",
    amount: 18_000,
    enabled: true,
  },
  { id: "gen-exam", name: "Examination", amount: 12_000, enabled: true },
  {
    id: "gen-uniform",
    name: "Uniform & sportswear",
    amount: 15_000,
    enabled: true,
  },
  {
    id: "gen-transport",
    name: "Transport — Zone B",
    amount: 12_000,
    enabled: false,
  },
  { id: "gen-pta", name: "PTA levy", amount: 8_000, enabled: true },
];

export const generationChannels = [
  { id: "in-app", name: "In-app", detail: "Instant push + invoice", enabled: true },
  { id: "sms", name: "SMS", detail: "To +234 806···", enabled: true },
  {
    id: "whatsapp",
    name: "WhatsApp",
    detail: "With payment link",
    enabled: true,
  },
  { id: "email", name: "Email", detail: "PDF attached", enabled: false },
];

export const totalForFeeClass = (feeClass: FeeClass) =>
  feeClass.items.reduce((total, item) => total + item.amount, 0);

export const labelForFeeClass = (feeClass: FeeClass, scheme: NameScheme) =>
  feeClass[scheme];
