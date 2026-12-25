// Barcode lookup rules, kept free of React Native so they can be unit-tested.

export const retailDigits = (value: string) => value.replace(/[\s-]/g, "");
export const isRetail = (value: string) => /^(?:[0-9]{8}|[0-9]{12,14})$/.test(value);

// The last digit of a 12, 13 or 14 digit code is worked out from the others, so a mistyped
// digit usually shows. Eight digits can be UPC-E, which is checked differently: don't judge it.
export function digitsLookWrong(code: string): boolean {
  if (!isRetail(code) || code.length === 8) return false;
  const sum = [...code].reverse().reduce((t, d, i) => t + Number(d) * (i % 2 ? 3 : 1), 0);
  return sum % 10 !== 0;
}

export type LookupIssue = {
  kind: "digits" | "unknown" | "incomplete" | "catalog" | "service" | "slow" | "offline" | "limit" | "signin";
  title: string;
  text: string;
  // What to offer first: send the same code again, or type the label from the package.
  next: "retry" | "label" | "edit";
};

/* Say what a failed lookup means. Only the diary API's own "not listed" answer means the product is
   unknown; any other failure means it was not checked, and must not read as "not found". */
export function lookupIssue(status: number, message: string, timedOut = false, code = ""): LookupIssue {
  if (status === 404 && /\b(label|catalog)\b/i.test(message))
    return {
      kind: "unknown",
      title: "Product not listed",
      text: digitsLookWrong(code)
        ? "No product has this code, and one digit looks wrong. Compare it with the package."
        : "No product was found for this code. Enter its label once and the next scan will find it.",
      next: digitsLookWrong(code) ? "edit" : "label",
    };
  if (status === 422)
    return /digit barcode/i.test(message)
      ? { kind: "digits", title: "Check the digits", text: message, next: "edit" }
      : { kind: "incomplete", title: "Listed, but not enough to log", text: message, next: "label" };
  if (status === 503 && /product catalog/i.test(message))
    return {
      kind: "catalog",
      title: "Product catalogue unavailable",
      text: "FitBuds is working, but the online product catalogue didn’t give a usable answer. This product may still be listed.",
      next: "retry",
    };
  if (status === 429)
    return {
      kind: "limit",
      title: "Too many lookups",
      text: "Wait a minute, then try this code again.",
      next: "retry",
    };
  if (status === 401)
    return { kind: "signin", title: "Sign-in needed", text: message, next: "retry" };
  if (status === 0 && timedOut)
    return {
      kind: "slow",
      title: "The lookup took too long",
      text: "FitBuds didn’t answer in time, so this product wasn’t checked. Your code is still here.",
      next: "retry",
    };
  if (status === 0)
    return {
      kind: "offline",
      title: "Can’t reach FitBuds",
      text: "Check your connection. This product wasn’t checked, and your code is still here.",
      next: "retry",
    };
  return {
    kind: "service",
    title: "FitBuds had a problem",
    text: "Something failed on our side, so this product wasn’t checked. Your code is still here.",
    next: "retry",
  };
}
