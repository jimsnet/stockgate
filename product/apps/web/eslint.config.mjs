import { FlatCompat } from "@eslint/eslintrc";
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

const compat = new FlatCompat({ baseDirectory: dirname(fileURLToPath(import.meta.url)) });

const config = [
  { ignores: [".next/**", "node_modules/**", "coverage/**", "next-env.d.ts"] },
  ...compat.extends("next/core-web-vitals", "next/typescript"),
  {
    rules: {
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_", varsIgnorePattern: "^_" }],
      "no-restricted-syntax": [
        "error",
        {
          // Brand names, logos and colors come from tenant branding, never from source.
          selector: "Literal[value=/#[0-9a-fA-F]{6}\\b/]",
          message: "No hard-coded hex colors in components; use theme tokens (var(--color-*)).",
        },
      ],
    },
  },
  {
    // tests and the validated default theme legitimately contain color literals
    files: ["**/*.test.ts", "**/*.test.tsx", "src/lib/theme.ts"],
    rules: { "no-restricted-syntax": "off" },
  },
];

export default config;
