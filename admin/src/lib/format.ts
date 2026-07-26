const dateFormatter = new Intl.DateTimeFormat("en-NG", {
  day: "2-digit",
  month: "short",
  year: "numeric",
});

const dateTimeFormatter = new Intl.DateTimeFormat("en-NG", {
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

const numberFormatter = new Intl.NumberFormat("en-NG");

export const formatDate = (value: string) => dateFormatter.format(new Date(value));
export const formatDateTime = (value: string) => dateTimeFormatter.format(new Date(value));
export const formatNumber = (value: number) => numberFormatter.format(value);
