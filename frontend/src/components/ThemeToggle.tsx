// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0
import type { ThemePreference } from "../lib/useTheme.ts";

export interface ThemeToggleProps {
  preference: ThemePreference;
  onPreferenceChange: (preference: ThemePreference) => void;
}

const THEME_ORDER: readonly ThemePreference[] = ["system", "light", "dark"];

const THEME_LABEL: Record<ThemePreference, string> = {
  system: "Match system theme",
  light: "Light theme",
  dark: "Dark theme",
};

const THEME_ICON: Record<ThemePreference, string> = {
  system: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 3v18",
  light: "M12 4V2m0 20v-2m8-8h2M2 12h2m13.7-5.7 1.4-1.4M4.9 19.1l1.4-1.4m0-11.4L4.9 4.9m14.2 14.2-1.4-1.4M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0",
  dark: "M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z",
};

export function ThemeToggle({ preference, onPreferenceChange }: ThemeToggleProps) {
  const nextPreference =
    THEME_ORDER[(THEME_ORDER.indexOf(preference) + 1) % THEME_ORDER.length] ?? "system";

  return (
    <button
      type="button"
      onClick={() => onPreferenceChange(nextPreference)}
      title={THEME_LABEL[preference]}
      aria-label={`${THEME_LABEL[preference]}. Activate to switch to: ${THEME_LABEL[nextPreference]}`}
      className={
        "flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-[10px] border " +
        "border-band-line transition-colors hover:border-band-soft"
      }
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
        className="size-5"
      >
        <path d={THEME_ICON[preference]} />
      </svg>
    </button>
  );
}
