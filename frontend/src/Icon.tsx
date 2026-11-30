import type { CSSProperties } from "react";

const paths = {
  library: "M4 4h4v16H4zM10 4h4v16h-4zM16 5l3-1 4 15-3 1z",
  plus: "M12 5v14M5 12h14",
  incoming: "M4 4h16v16H4zM8 12l4 4 4-4M12 7v9",
  queue: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  agent: "M12 3l2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5z",
  prompts: "M5 3h10l4 4v14H5zM14 3v5h5M8 12h8M8 16h6",
  settings: "M4 7h16M4 17h16M8 4v6M16 14v6",
  sun: "M12 3v1M12 20v1M3 12h1M20 12h1M5.6 5.6l.7.7M17.7 17.7l.7.7M5.6 18.4l.7-.7M17.7 6.3l.7-.7M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0",
  moon: "M20.8 13.4A9 9 0 0 1 10.6 3.2a9 9 0 1 0 10.2 10.2Z",
  system: "M3 4h18v13H3zM8 21h8M12 17v4",
  language:
    "M3 5h12M9 3v2M12 5c-1 7-4 9-8 11M5 8c1 3 4 6 7 7M14 21l4-11 4 11M15.5 17h5",
  logout: "M9 4H4v16h5M13 8l4 4-4 4M8 12h13",
  chevron: "M9 5l7 7-7 7",
  film: "M4 3h16v18H4zM8 3v18M16 3v18M4 8h4M4 16h4M16 8h4M16 16h4",
  search: "M21 21l-5-5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0",
  check: "M5 12l4 4L19 6",
  activity: "M3 12h4l3-8 4 16 3-8h4",
  arrowLeft: "M19 12H5M12 5l-7 7 7 7",
  menu: "M4 6h16M4 12h16M4 18h16",
  close: "M6 6l12 12M6 18L18 6",
  grip: "M8 5h.01M16 5h.01M8 12h.01M16 12h.01M8 19h.01M16 19h.01",
} as const;

export type IconName = keyof typeof paths;
export function Icon({
  name,
  size = 18,
  style,
}: {
  name: IconName;
  size?: number;
  style?: CSSProperties;
}) {
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={style}
    >
      <path d={paths[name]} />
    </svg>
  );
}
