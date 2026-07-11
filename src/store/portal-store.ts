"use client";

import { create } from "zustand";
import {
  createJSONStorage,
  persist,
  type StateStorage,
} from "zustand/middleware";

import {
  feeClasses,
  generationChannels,
  generationFeeItems,
  generationStudents,
  type FeeClass,
  type FeeItem,
  type NameScheme,
} from "@/lib/portal-fixtures";

export type InvoiceFilter = "all" | "overdue" | "financed" | "sent";
export type StudentFilter =
  | "all"
  | "paid"
  | "part-paid"
  | "financed"
  | "overdue"
  | "sent";
export type GenerateScope = "all" | "class" | "student";
export type GenerateStep = 0 | 1 | 2 | 3;
export type PaymentRuleKey =
  | "partialPayments"
  | "flexFees"
  | "allPaymentMethods";

export interface PaymentRules {
  partialPayments: boolean;
  minimumPayment: number;
  flexFees: boolean;
  allPaymentMethods: boolean;
  dueDate: string;
}

export interface PortalState {
  classes: FeeClass[];
  nameScheme: NameScheme;
  selectedClassId: string | null;

  genOpen: boolean;
  genStep: GenerateStep;
  genScope: GenerateScope;
  genClassId: string | null;
  genStudentId: string | null;
  genPartial: boolean;
  genGenerating: boolean;
  genFeeItemIds: string[];
  genChannelIds: string[];

  selectedInvoiceId: string | null;
  selectedStudentId: string | null;
  navDrawerOpen: boolean;

  invoiceSearch: string;
  invoiceFilter: InvoiceFilter;
  studentSearch: string;
  studentFilter: StudentFilter;

  paymentRules: PaymentRules;
  hasHydrated: boolean;
}

export interface PortalActions {
  setNameScheme: (scheme: NameScheme) => void;
  selectClass: (classId: string | null) => void;
  addClass: () => string;
  updateClass: (
    classId: string,
    patch: Partial<Pick<FeeClass, "ng" | "yr" | "students">>,
  ) => void;
  removeClass: (classId: string) => void;
  addFeeItem: (
    classId: string,
    item?: Partial<Pick<FeeItem, "name" | "amount">>,
  ) => string;
  updateFeeItem: (
    classId: string,
    itemId: string,
    patch: Partial<Pick<FeeItem, "name" | "amount">>,
  ) => void;
  removeFeeItem: (classId: string, itemId: string) => void;

  openGenerationModal: () => void;
  closeGenerationModal: () => void;
  setGenStep: (step: GenerateStep) => void;
  nextGenStep: () => void;
  previousGenStep: () => void;
  setGenScope: (scope: GenerateScope) => void;
  setGenClassId: (classId: string | null) => void;
  setGenStudentId: (studentId: string | null) => void;
  setGenPartial: (allowed: boolean) => void;
  toggleGenPartial: () => void;
  setGenGenerating: (generating: boolean) => void;
  completeGeneration: () => void;
  toggleGenFeeItem: (itemId: string) => void;
  toggleGenChannel: (channelId: string) => void;

  openInvoiceDrawer: (invoiceId: string) => void;
  openStudentDrawer: (studentId: string) => void;
  closeDrawers: () => void;
  setNavDrawerOpen: (open: boolean) => void;
  toggleNavDrawer: () => void;

  setInvoiceSearch: (search: string) => void;
  setInvoiceFilter: (filter: InvoiceFilter) => void;
  setStudentSearch: (search: string) => void;
  setStudentFilter: (filter: StudentFilter) => void;

  setPaymentRule: (rule: PaymentRuleKey, enabled: boolean) => void;
  togglePaymentRule: (rule: PaymentRuleKey) => void;
  setMinimumPayment: (amount: number) => void;
  setPaymentDueDate: (date: string) => void;

  setHasHydrated: (hydrated: boolean) => void;
  resetPortalState: () => void;
}

export type PortalStore = PortalState & PortalActions;

export type PortalPersistedState = Omit<PortalState, "hasHydrated">;

const cloneClasses = (): FeeClass[] =>
  feeClasses.map((feeClass) => ({
    ...feeClass,
    items: feeClass.items.map((item) => ({ ...item })),
  }));

const initialEnabledFeeItemIds = generationFeeItems
  .filter((item) => item.enabled)
  .map((item) => item.id);

const initialEnabledChannelIds = generationChannels
  .filter((channel) => channel.enabled)
  .map((channel) => channel.id);

export const createInitialPortalState = (): PortalState => ({
  classes: cloneClasses(),
  nameScheme: "ng",
  selectedClassId: "class-jss-1",

  genOpen: false,
  genStep: 0,
  genScope: "all",
  genClassId: "class-jss-1",
  genStudentId: generationStudents[0]?.id ?? null,
  genPartial: true,
  genGenerating: false,
  genFeeItemIds: [...initialEnabledFeeItemIds],
  genChannelIds: [...initialEnabledChannelIds],

  selectedInvoiceId: null,
  selectedStudentId: null,
  navDrawerOpen: false,

  invoiceSearch: "",
  invoiceFilter: "all",
  studentSearch: "",
  studentFilter: "all",

  paymentRules: {
    partialPayments: true,
    minimumPayment: 50_000,
    flexFees: true,
    allPaymentMethods: true,
    dueDate: "15 May 2026",
  },
  hasHydrated: false,
});

const makeId = (prefix: string) =>
  `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;

const clampMoney = (amount: number) =>
  Number.isFinite(amount) ? Math.max(0, Math.round(amount)) : 0;

const memoryStorage: StateStorage = {
  getItem: () => null,
  setItem: () => undefined,
  removeItem: () => undefined,
};

const portalStorage = createJSONStorage<PortalPersistedState>(() =>
  typeof window === "undefined" ? memoryStorage : window.localStorage,
);

const persistedState = (state: PortalStore): PortalPersistedState => ({
  classes: state.classes,
  nameScheme: state.nameScheme,
  selectedClassId: state.selectedClassId,

  genOpen: false,
  genStep: state.genStep,
  genScope: state.genScope,
  genClassId: state.genClassId,
  genStudentId: state.genStudentId,
  genPartial: state.genPartial,
  genGenerating: false,
  genFeeItemIds: state.genFeeItemIds,
  genChannelIds: state.genChannelIds,

  selectedInvoiceId: null,
  selectedStudentId: null,
  navDrawerOpen: false,

  invoiceSearch: state.invoiceSearch,
  invoiceFilter: state.invoiceFilter,
  studentSearch: state.studentSearch,
  studentFilter: state.studentFilter,

  paymentRules: state.paymentRules,
});

export const usePortalStore = create<PortalStore>()(
  persist<PortalStore, [], [], PortalPersistedState>(
    (set) => ({
      ...createInitialPortalState(),

      setNameScheme: (nameScheme) => set({ nameScheme }),
      selectClass: (selectedClassId) => set({ selectedClassId }),
      addClass: () => {
        const id = makeId("class");
        const nextClass: FeeClass = {
          id,
          ng: "New class",
          yr: "New year group",
          students: 0,
          items: [
            {
              id: makeId("fee-item"),
              name: "Tuition",
              amount: 0,
            },
          ],
        };

        set((state) => ({
          classes: [...state.classes, nextClass],
          selectedClassId: id,
        }));
        return id;
      },
      updateClass: (classId, patch) =>
        set((state) => ({
          classes: state.classes.map((feeClass) =>
            feeClass.id === classId
              ? {
                  ...feeClass,
                  ...patch,
                  students:
                    patch.students === undefined
                      ? feeClass.students
                      : Math.max(0, Math.round(patch.students)),
                }
              : feeClass,
          ),
        })),
      removeClass: (classId) =>
        set((state) => {
          const removedIndex = state.classes.findIndex(
            (feeClass) => feeClass.id === classId,
          );

          if (removedIndex < 0) return state;

          const classes = state.classes.filter(
            (feeClass) => feeClass.id !== classId,
          );
          const replacement =
            classes[Math.min(removedIndex, Math.max(0, classes.length - 1))]
              ?.id ?? null;

          return {
            classes,
            selectedClassId:
              state.selectedClassId === classId
                ? replacement
                : state.selectedClassId,
            genClassId:
              state.genClassId === classId ? replacement : state.genClassId,
          };
        }),
      addFeeItem: (classId, item = {}) => {
        const id = makeId("fee-item");
        const nextItem: FeeItem = {
          id,
          name: item.name?.trim() || "New fee item",
          amount: clampMoney(item.amount ?? 0),
        };

        set((state) => ({
          classes: state.classes.map((feeClass) =>
            feeClass.id === classId
              ? { ...feeClass, items: [...feeClass.items, nextItem] }
              : feeClass,
          ),
        }));
        return id;
      },
      updateFeeItem: (classId, itemId, patch) =>
        set((state) => ({
          classes: state.classes.map((feeClass) =>
            feeClass.id !== classId
              ? feeClass
              : {
                  ...feeClass,
                  items: feeClass.items.map((item) =>
                    item.id === itemId
                      ? {
                          ...item,
                          ...patch,
                          name:
                            patch.name === undefined
                              ? item.name
                              : patch.name.trim(),
                          amount:
                            patch.amount === undefined
                              ? item.amount
                              : clampMoney(patch.amount),
                        }
                      : item,
                  ),
                },
          ),
        })),
      removeFeeItem: (classId, itemId) =>
        set((state) => ({
          classes: state.classes.map((feeClass) =>
            feeClass.id === classId
              ? {
                  ...feeClass,
                  items: feeClass.items.filter((item) => item.id !== itemId),
                }
              : feeClass,
          ),
        })),

      openGenerationModal: () =>
        set({ genOpen: true, genStep: 0, genGenerating: false }),
      closeGenerationModal: () =>
        set({ genOpen: false, genGenerating: false }),
      setGenStep: (genStep) => set({ genStep }),
      nextGenStep: () =>
        set((state) => ({
          genStep: Math.min(3, state.genStep + 1) as GenerateStep,
        })),
      previousGenStep: () =>
        set((state) => ({
          genStep: Math.max(0, state.genStep - 1) as GenerateStep,
        })),
      setGenScope: (genScope) => set({ genScope }),
      setGenClassId: (genClassId) => set({ genClassId, genScope: "class" }),
      setGenStudentId: (genStudentId) =>
        set({ genStudentId, genScope: "student" }),
      setGenPartial: (genPartial) => set({ genPartial }),
      toggleGenPartial: () =>
        set((state) => ({ genPartial: !state.genPartial })),
      setGenGenerating: (genGenerating) => set({ genGenerating }),
      completeGeneration: () => set({ genStep: 3, genGenerating: false }),
      toggleGenFeeItem: (itemId) =>
        set((state) => ({
          genFeeItemIds: state.genFeeItemIds.includes(itemId)
            ? state.genFeeItemIds.filter((id) => id !== itemId)
            : [...state.genFeeItemIds, itemId],
        })),
      toggleGenChannel: (channelId) =>
        set((state) => ({
          genChannelIds: state.genChannelIds.includes(channelId)
            ? state.genChannelIds.filter((id) => id !== channelId)
            : [...state.genChannelIds, channelId],
        })),

      openInvoiceDrawer: (selectedInvoiceId) =>
        set({ selectedInvoiceId, selectedStudentId: null }),
      openStudentDrawer: (selectedStudentId) =>
        set({ selectedStudentId, selectedInvoiceId: null }),
      closeDrawers: () =>
        set({ selectedInvoiceId: null, selectedStudentId: null }),
      setNavDrawerOpen: (navDrawerOpen) => set({ navDrawerOpen }),
      toggleNavDrawer: () =>
        set((state) => ({ navDrawerOpen: !state.navDrawerOpen })),

      setInvoiceSearch: (invoiceSearch) => set({ invoiceSearch }),
      setInvoiceFilter: (invoiceFilter) => set({ invoiceFilter }),
      setStudentSearch: (studentSearch) => set({ studentSearch }),
      setStudentFilter: (studentFilter) => set({ studentFilter }),

      setPaymentRule: (rule, enabled) =>
        set((state) => ({
          paymentRules: { ...state.paymentRules, [rule]: enabled },
        })),
      togglePaymentRule: (rule) =>
        set((state) => ({
          paymentRules: {
            ...state.paymentRules,
            [rule]: !state.paymentRules[rule],
          },
        })),
      setMinimumPayment: (minimumPayment) =>
        set((state) => ({
          paymentRules: {
            ...state.paymentRules,
            minimumPayment: clampMoney(minimumPayment),
          },
        })),
      setPaymentDueDate: (dueDate) =>
        set((state) => ({
          paymentRules: { ...state.paymentRules, dueDate },
        })),

      setHasHydrated: (hasHydrated) => set({ hasHydrated }),
      resetPortalState: () => set(createInitialPortalState()),
    }),
    {
      name: "flex-school-portal-v1",
      version: 1,
      storage: portalStorage,
      partialize: persistedState,
      merge: (persisted, current) => ({
        ...current,
        ...(persisted as PortalPersistedState),
        hasHydrated: current.hasHydrated,
      }),
      onRehydrateStorage: () => (state) => state?.setHasHydrated(true),
    },
  ),
);

export const selectedFeeClass = (state: PortalStore) =>
  state.classes.find((feeClass) => feeClass.id === state.selectedClassId) ??
  null;

export const selectedFeeClassTotal = (state: PortalStore) =>
  selectedFeeClass(state)?.items.reduce(
    (total, item) => total + item.amount,
    0,
  ) ?? 0;

export const selectedClassLabel = (state: PortalStore) => {
  const feeClass = selectedFeeClass(state);
  return feeClass ? feeClass[state.nameScheme] : "—";
};

export const generationRecipientCount = (state: PortalStore) => {
  if (state.genScope === "all") return 308;
  if (state.genScope === "student") return state.genStudentId ? 1 : 0;

  return (
    state.classes.find((feeClass) => feeClass.id === state.genClassId)
      ?.students ?? 0
  );
};

export const generationPerStudentTotal = (state: PortalStore) =>
  generationFeeItems.reduce(
    (total, item) =>
      state.genFeeItemIds.includes(item.id) ? total + item.amount : total,
    0,
  );

export const generationTotal = (state: PortalStore) => {
  if (state.genScope === "student") {
    return (
      generationStudents.find((student) => student.id === state.genStudentId)
        ?.fee ?? 0
    );
  }

  return generationRecipientCount(state) * generationPerStudentTotal(state);
};
