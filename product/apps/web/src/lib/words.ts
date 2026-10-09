const ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"];
const TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];

const one = (n: number) => ONES[n] ?? "";

function belowThousand(n: number): string {
  const parts: string[] = [];
  if (n >= 100) {
    parts.push(`${one(Math.floor(n / 100))} Hundred`);
    n %= 100;
  }
  if (n >= 20) {
    parts.push((TENS[Math.floor(n / 10)] ?? "") + (n % 10 ? ` ${one(n % 10)}` : ""));
  } else if (n > 0) {
    parts.push(one(n));
  }
  return parts.join(" ");
}

/** Whole number in words: Indian grouping (lakh, crore) or international (thousand, million, billion). */
export function integerInWords(value: bigint, indian: boolean): string {
  if (value === 0n) return "Zero";
  const scales: [bigint, string][] = indian
    ? [
        [10_000_000n, "Crore"],
        [100_000n, "Lakh"],
        [1_000n, "Thousand"],
      ]
    : [
        [1_000_000_000n, "Billion"],
        [1_000_000n, "Million"],
        [1_000n, "Thousand"],
      ];
  const parts: string[] = [];
  let rest = value;
  for (const [size, name] of scales) {
    if (rest >= size) {
      const count = rest / size;
      // crores above 99 are themselves grouped ("One Hundred Twenty Crore")
      parts.push(`${count >= 1000n ? integerInWords(count, indian) : belowThousand(Number(count))} ${name}`);
      rest %= size;
    }
  }
  if (rest > 0n) parts.push(belowThousand(Number(rest)));
  return parts.join(" ");
}

/**
 * An invoice total in words, as printed on tax invoices: "Rupees One Lakh Twenty Thousand and Fifty Paise Only"
 * for INR, "USD One Thousand and 25/100 Only" otherwise. English whatever the UI language, like the GST rules ask.
 */
export function amountInWords(amount: string, currency: string): string {
  const negative = amount.trim().startsWith("-");
  const [whole = "0", fraction = ""] = amount.trim().replace(/^-/, "").split(".");
  const units = BigInt(whole.replace(/\D/g, "") || "0");
  const cents = Number((fraction + "00").slice(0, 2));
  const sign = negative ? "Minus " : "";
  if (currency === "INR") {
    const paise = cents ? ` and ${integerInWords(BigInt(cents), true)} Paise` : "";
    return `${sign}Rupees ${integerInWords(units, true)}${paise} Only`;
  }
  const minor = cents ? ` and ${String(cents).padStart(2, "0")}/100` : "";
  return `${sign}${currency} ${integerInWords(units, false)}${minor} Only`;
}
