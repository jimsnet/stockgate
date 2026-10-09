import { describe, expect, it } from "vitest";
import { amountInWords, integerInWords } from "./words";

describe("amountInWords", () => {
  it("uses lakh and crore for rupees, with paise", () => {
    expect(amountInWords("850.00", "INR")).toBe("Rupees Eight Hundred Fifty Only");
    expect(amountInWords("120050.50", "INR")).toBe("Rupees One Lakh Twenty Thousand Fifty and Fifty Paise Only");
    expect(amountInWords("12345678901", "INR")).toBe("Rupees One Thousand Two Hundred Thirty Four Crore Fifty Six Lakh Seventy Eight Thousand Nine Hundred One Only");
  });

  it("uses millions elsewhere, with cents as a fraction", () => {
    expect(amountInWords("1000025.07", "USD")).toBe("USD One Million Twenty Five and 07/100 Only");
    expect(amountInWords("0", "EUR")).toBe("EUR Zero Only");
  });

  it("spells teens and tens", () => {
    expect(integerInWords(19n, false)).toBe("Nineteen");
    expect(integerInWords(90n, true)).toBe("Ninety");
    expect(integerInWords(1_000_000_000n, false)).toBe("One Billion");
  });
});
